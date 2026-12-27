# SPDX-License-Identifier: GPL-3.0-or-later
"""Bound the receive allocation independently of firmware and viewer processes."""
from pathlib import Path
import socket
import sys
import threading
import tracemalloc
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "docker"))
from idroid_web_panel.panel_bridge import recv_exact


class PanelReceiveTest(unittest.TestCase):
    def test_large_fragmented_frame_uses_one_receive_buffer(self):
        payload = bytes(range(256)) * 16384
        sender, receiver = socket.socketpair()
        receiver.settimeout(3)
        def send():
            with sender:
                for offset in range(0, len(payload), 65536):
                    sender.sendall(memoryview(payload)[offset:offset + 65536])
        worker = threading.Thread(target=send)
        worker.start()
        try:
            tracemalloc.start()
            result = recv_exact(receiver, len(payload))
            _, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            self.assertEqual(result, payload)
            self.assertLess(peak, len(payload) * 1.6, f"receive peak={peak}")
            print(f"FRAME_RECEIVE payload_bytes={len(payload)} peak_bytes={peak}")
        finally:
            tracemalloc.stop()
            receiver.close()
            worker.join(timeout=3)

    def test_truncated_payload_raises_eof(self):
        sender, receiver = socket.socketpair()
        with sender, receiver:
            sender.sendall(b"short")
            sender.shutdown(socket.SHUT_WR)
            with self.assertRaises(EOFError):
                recv_exact(receiver, 16)


if __name__ == "__main__":
    unittest.main()
