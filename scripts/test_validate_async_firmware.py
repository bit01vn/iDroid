# SPDX-License-Identifier: GPL-3.0-or-later
import importlib.util
from pathlib import Path
import tempfile
import time
import unittest

spec = importlib.util.spec_from_file_location('firmware_runner', Path(__file__).with_name('validate_async_firmware.py'))
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class FirmwareRunnerTest(unittest.TestCase):
    def test_paths_reject_overlap_existing_and_overlay_syntax(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            source = base / 'root'
            source.mkdir()
            self.assertEqual(runner.validate_paths(source, base / 'output'), (source, base / 'output'))
            for output in (source / 'child', base, base / 'bad,name'):
                with self.subTest(output=output), self.assertRaises(ValueError):
                    runner.validate_paths(source, output)
            (base / 'occupied').mkdir()
            with self.assertRaises(ValueError):
                runner.validate_paths(source, base / 'occupied')

    def test_mountinfo_requires_readonly_root_and_descendants(self):
        good = ('10 1 1:1 / /source\\040root ro,relatime - ext4 /dev/a ro\n'
                '11 1 1:1 / /lower ro,relatime - ext4 /dev/a ro\n')
        runner.check_readonly_mounts(good, ('/source root', '/lower'))
        with self.assertRaises(RuntimeError):
            runner.check_readonly_mounts(good.replace('/lower ro,', '/lower rw,'), ('/source root', '/lower'))
        with self.assertRaises(RuntimeError):
            runner.check_readonly_mounts(good + '12 10 1:2 / /source\\040root/sub rw - tmpfs tmpfs rw\n',
                                         ('/source root', '/lower'))
        with self.assertRaises(RuntimeError):
            runner.check_readonly_mounts(good, ('/source root', '/missing'))

    def test_proc_identity_rejects_wrong_namespace(self):
        from unittest.mock import patch
        runner.check_proc_identity()
        with patch.object(Path, 'read_text', return_value='999999 (fake) S'):
            with self.assertRaises(RuntimeError):
                runner.check_proc_identity()

    def test_timeout_terminates_process_group(self):
        with tempfile.TemporaryDirectory() as temp:
            started = time.monotonic()
            with self.assertRaises(TimeoutError):
                runner.run_program(['/bin/sh', '-c', 'sleep 30 & wait'], {}, Path(temp) / 'log', .1, 1048576)
            self.assertLess(time.monotonic() - started, 5)

    def test_finished_parent_cannot_leave_background_child(self):
        with tempfile.TemporaryDirectory() as temp:
            marker = Path(temp) / 'marker'
            script = '(sleep .3; printf unsafe > "' + str(marker) + '") & exit 0'
            self.assertEqual(runner.run_program(['/bin/sh', '-c', script], {}, Path(temp) / 'log', 3, 1048576), 0)
            time.sleep(.5)
            self.assertFalse(marker.exists())

    def test_file_limit_causes_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            status = runner.run_program(['/usr/bin/head', '-c', '1000000', '/dev/zero'], {},
                                        Path(temp) / 'log', 5, 4096)
            self.assertNotEqual(status, 0)
            self.assertLessEqual((Path(temp) / 'log').stat().st_size, 4096)

@unittest.skipUnless(__import__('os').environ.get('IDROID_TEST_USERNS'), 'set IDROID_TEST_USERNS for namespace test')
class FirmwareNamespaceTest(unittest.TestCase):
    def test_source_readonly_and_overlay_discarded(self):
        import os
        import subprocess
        with tempfile.TemporaryDirectory(prefix='idroid-overlay-test-') as temp:
            base = Path(temp)
            source = base / 'root'
            source.mkdir()
            (source / 'value').write_text('original')
            fake_qemu = base / 'qemu'
            fake_qemu.write_text('''#!/usr/bin/python3
import os, pathlib, sys
if '-idroid-async-tb-probe' in sys.argv:
 print('idroid-async-tb-v1'); sys.exit(0)
assert int(pathlib.Path('/proc/self/stat').read_text().split(' ', 1)[0]) == os.getpid()
source = pathlib.Path(os.environ['IDROID_TEST_SOURCE'])
try:
 (source / 'value').write_text('unsafe')
 sys.exit(9)
except OSError:
 pass
root = pathlib.Path(sys.argv[sys.argv.index('--root') + 1])
(root / 'value').write_text('overlay')
print('idroid-async-tb pid=1 sent=1 dropped=0 full=0', file=sys.stderr)
print('idroid-shared-tb summary prehit=1 prepublish=0 translate=0', file=sys.stderr)
''')
            fake_writer = base / 'writer'
            fake_writer.write_text('''#!/usr/bin/python3
import pathlib, signal, sys, time
pathlib.Path(sys.argv[2]).write_bytes(b'store')
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
print('ready', file=sys.stderr, flush=True)
while True: time.sleep(1)
''')
            for path in (fake_qemu, fake_writer):
                path.chmod(0o755)
            command = ['/usr/bin/python3', str(Path(runner.__file__)), '--source', str(source),
                       '--output', str(base / 'output'), '--qemu', str(fake_qemu), '--writer', str(fake_writer),
                       '--ikernel', '/bin/true', '--helper', '/bin/true', '--overlay-mib', '64', '--timeout', '5']
            result = subprocess.run(command, env=dict(os.environ, IDROID_TEST_SOURCE=str(source)),
                                    capture_output=True, text=True, timeout=40)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual((source / 'value').read_text(), 'original')
            self.assertTrue((base / 'output/result.json').is_file())
            self.assertFalse((base / 'output/overlay/upper').exists())


if __name__ == "__main__":
    unittest.main()
