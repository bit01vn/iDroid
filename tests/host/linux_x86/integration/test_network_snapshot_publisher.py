# SPDX-License-Identifier: GPL-3.0-or-later
"""Atomic network records and real interprocess POSIX leases."""
import fcntl
import os
from pathlib import Path
import select
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "docker"))
from idroid_web_panel.network_snapshot import NetworkSnapshot
from idroid_web_panel.network_snapshot_publisher import NetworkSnapshotPublisher


class NetworkSnapshotPublisherTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.publisher = NetworkSnapshotPublisher(self.directory, clock=lambda: 100)
        self.addCleanup(self.publisher.close)
        self.snapshot = NetworkSnapshot("192.0.2.2", 24, "192.0.2.1", "eth0", 3,
                                        "ethernet", ("127.0.0.53",))

    def test_wire_records_and_duplicate_suppression(self):
        self.publisher.publish(self.snapshot, "routed")
        path = self.directory / "network-v4"
        self.assertEqual(struct.unpack("!4I", path.read_bytes()), (0xC0000202, 0xFFFFFF00, 0xC0000201, 0x315))
        self.assertEqual((self.directory / "network-dns").read_text(), "127.0.0.53\n")
        inode = path.stat().st_ino
        dns_inode = (self.directory / "network-dns").stat().st_ino
        self.publisher.publish(self.snapshot, "routed")
        self.assertEqual(path.stat().st_ino, inode)
        self.assertEqual((self.directory / "network-dns").stat().st_ino, dns_inode)
        self.publisher.publish(NetworkSnapshot("192.0.2.2", 24, None, "wlan0", 4, "wifi"), "routed")
        self.assertEqual(struct.unpack("!4I", path.read_bytes())[-2:], (0, 0x407))

    def test_failed_handover_does_not_leave_old_dns_next_to_new_route(self):
        self.publisher.publish(self.snapshot, "routed")
        original = self.publisher._replace
        def fail_after_route(name, data):
            original(name, data)
            if name == "network-v4":
                raise OSError("simulated interrupted handover")
        with patch.object(self.publisher, "_replace", side_effect=fail_after_route):
            with self.assertRaises(OSError):
                self.publisher.publish(NetworkSnapshot("198.51.100.2", 24, None, "wlan0", 4,
                                                       "wifi", ("198.51.100.1",)), "routed")
        self.assertEqual((self.directory / "network-dns").read_bytes(), b"")

    def test_second_process_cannot_publish_and_kernel_style_getlk_sees_owner(self):
        self.publisher.publish(self.snapshot, "routed")
        code = """
import fcntl, os, struct, sys
from idroid_web_panel.network_snapshot_publisher import NetworkSnapshotPublisher
with open(sys.argv[1] + '/network-dns.lock', 'rb') as lease:
    request = struct.pack('@hhqqi4x', fcntl.F_RDLCK, os.SEEK_SET, 0, 0, 0)
    kind, origin, start, length, owner = struct.unpack('@hhqqi4x', fcntl.fcntl(lease, fcntl.F_GETLK, request))
    assert kind == fcntl.F_WRLCK and owner == os.getppid()
try:
    NetworkSnapshotPublisher(sys.argv[1])
except BlockingIOError:
    sys.exit(0)
sys.exit(2)
"""
        result = subprocess.run([sys.executable, "-c", code, str(self.directory)],
                                env=dict(os.environ, PYTHONPATH=str(ROOT / "docker")),
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_close_withdraws_snapshots_but_keeps_the_lock_path(self):
        self.publisher.publish(self.snapshot, "routed")
        self.publisher.close()
        self.assertEqual((self.directory / "network-v4").read_bytes(), b"")
        self.assertEqual((self.directory / "network-dns").read_bytes(), b"")
        self.assertTrue((self.directory / "network-dns.lock").exists())

    def test_process_crash_releases_the_lease(self):
        self.publisher.close()
        code = """
import sys, time
from idroid_web_panel.network_snapshot_publisher import NetworkSnapshotPublisher
publisher = NetworkSnapshotPublisher(sys.argv[1])
print('ready', flush=True)
time.sleep(30)
"""
        child = subprocess.Popen([sys.executable, "-c", code, str(self.directory)],
                                 env=dict(os.environ, PYTHONPATH=str(ROOT / "docker")),
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            self.assertTrue(select.select([child.stdout], [], [], 3)[0])
            self.assertEqual(child.stdout.readline().strip(), "ready")
            child.kill()
            child.wait(3)
            replacement = NetworkSnapshotPublisher(self.directory)
            replacement.close()
        finally:
            if child.poll() is None:
                child.kill()
            child.communicate(timeout=3)
