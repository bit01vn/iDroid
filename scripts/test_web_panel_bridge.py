# SPDX-License-Identifier: GPL-3.0-or-later
"""Isolated TCP/HTTP checks for the web panel; no guest or fixed ports required."""
import http.client
import importlib.util
import io
import json
from pathlib import Path
import socket
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import PropertyMock, patch

from PIL import Image

spec = importlib.util.spec_from_file_location(
    "web_panel_bridge", Path(__file__).resolve().parents[1] / "docker/web-panel.py")
panel = importlib.util.module_from_spec(spec)
spec.loader.exec_module(panel)


class PanelBridgeIntegration(unittest.TestCase):
    def setUp(self):
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen()
        self.listener.settimeout(4)
        self.bridge = panel.PanelBridge(*self.listener.getsockname())
        self.server = panel.ThreadingHTTPServer(
            ("127.0.0.1", 0), panel.make_handler(self.bridge))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.peers = []
        self.bridge.start()
        self.peer = self.accept()

    def tearDown(self):
        if hasattr(self.bridge, "stop"):
            self.bridge.stop()
        for peer in self.peers:
            peer.close()
        self.listener.close()
        self.server.shutdown()
        self.server.server_close()

    def accept(self):
        peer, _ = self.listener.accept()
        peer.settimeout(4)
        self.peers.append(peer)
        return peer

    def request(self, path, body=None):
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=4)
        connection.request("GET" if body is None else "POST", path,
                           None if body is None else json.dumps(body),
                           {"Content-Type": "application/json"})
        response = connection.getresponse()
        result = response.status, response.read()
        connection.close()
        return result

    def wait_for(self, predicate):
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(0.01)
        self.fail("panel state did not converge")

    def frame(self, peer, color):
        peer.sendall(struct.pack("<4I", panel.FRAME, 2, 2, 1) + bytes(color) * 4)

    def test_http_page_loads_packaged_controls(self):
        status, body = self.request("/")
        self.assertEqual(status, 200)
        self.assertIn(b"<!doctype html>", body)
        self.assertIn(b"/stream.mjpg", body)
        self.assertIn(b"/api/touch", body)

    def test_control_socket_disables_tcp_packet_coalescing(self):
        self.wait_for(lambda: self.bridge.connected)
        with self.bridge.lock:
            self.assertEqual(self.bridge.sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY), 1)

    def test_http_keepalive_disables_nagle_and_preserves_input_order(self):
        observed = []
        original = self.server.RequestHandlerClass

        class ObservedHandler(original):
            def setup(self):
                super().setup()
                observed.append(self.connection.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY))

        self.server.RequestHandlerClass = ObservedHandler
        self.wait_for(lambda: self.bridge.connected)
        for phases in ((0, 1, 2), (0, 3)):
            connection = http.client.HTTPConnection(*self.server.server_address, timeout=4)
            try:
                connection.request("GET", "/api/status")
                response = connection.getresponse()
                self.assertEqual(response.status, 200)
                response.read()
                for phase in phases:
                    connection.request("POST", "/api/touch", json.dumps({"phase": phase}),
                                       {"Content-Type": "application/json"})
                    response = connection.getresponse()
                    self.assertEqual(response.status, 204)
                    response.read()
                    self.assertEqual(struct.unpack("<IQQ", panel.recv_exact(self.peer, 20))[0],
                                     0x4d544449)
                    self.assertEqual(struct.unpack("<3I2f", panel.recv_exact(self.peer, 20))[2], phase)
            finally:
                connection.close()
        self.assertEqual(observed, [1, 1])

    def test_metrics_report_the_encoder_backend_used_by_status(self):
        with patch.object(type(self.bridge.encoder), "backend", new_callable=PropertyMock,
                          return_value="cpp"):
            status = json.loads(self.request("/api/status")[1])
            metrics = self.bridge.metrics_snapshot()
            http_metrics = json.loads(self.request("/api/metrics")[1])
        self.assertEqual(metrics["encoder"], status["encoder"])
        self.assertTrue(metrics["stream_id"])
        self.assertEqual(metrics["connection_generation"], self.bridge._connection_gen)
        self.assertEqual(http_metrics["stream_id"], metrics["stream_id"])
        self.assertEqual(http_metrics["connection_generation"], metrics["connection_generation"])

    def test_metrics_separate_encode_queue_wait_from_encode_work(self):
        bridge = panel.PanelBridge("unused", 0)
        bridge.connected = True
        bridge._connection_gen = 1
        bridge._pending_frame = (1, 2, 2, bytearray(16), 1.5, 1_000_000)

        class OneFrameEncoder:
            backend = "timed-test"

            def encode(self, width, height, rgba):
                bridge.stopped.set()
                return b"encoded-frame"

        bridge.encoder = OneFrameEncoder()
        with patch.object(time, "monotonic_ns", side_effect=[3_000_000, 8_000_000, 9_000_000]):
            bridge._encode_loop()
        metrics = bridge.metrics_snapshot()
        frame = metrics["recent_frames"][0]
        self.assertEqual(frame["connection_generation"], 1)
        self.assertEqual(metrics["stream_id"], bridge.stream_id)
        self.assertEqual(frame["queue_ms"], 2.0)
        self.assertEqual(frame["encode_ms"], 5.0)
        self.assertEqual(frame["receive_to_encode_done_ms"], 7.0)

    def test_copied_docker_panel_runs_outside_repository(self):
        docker = Path(__file__).resolve().parents[1] / "docker"
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "panel"
            destination.mkdir()
            shutil.copy2(docker / "web-panel.py", destination)
            shutil.copytree(docker / "idroid_web_panel", destination / "idroid_web_panel")
            result = subprocess.run(
                [sys.executable, str(destination / "web-panel.py"), "--help"],
                cwd=temporary, capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("--panel-port", result.stdout)

    def test_frames_and_disconnect_do_not_publish_stale_readiness(self):
        self.frame(self.peer, (255, 0, 0, 255))
        self.wait_for(lambda: self.bridge.frames == 1)
        status, image = self.request("/frame.jpg")
        self.assertEqual(status, 200)
        self.assertEqual(Image.open(io.BytesIO(image)).size, (2, 2))
        self.peer.shutdown(socket.SHUT_RDWR)
        self.peer.close()
        self.wait_for(lambda: not self.bridge.connected)
        self.assertEqual(self.request("/frame.jpg")[0], 503)
        self.peer = self.accept()
        self.wait_for(lambda: self.bridge.connected)
        state = json.loads(self.request("/api/status")[1])
        self.assertEqual((state["frames"], state["width"], state["height"]), (0, 0, 0))
        self.frame(self.peer, (0, 255, 0, 255))
        self.wait_for(lambda: self.bridge.frames == 1)
        image = Image.open(io.BytesIO(self.request("/frame.jpg")[1]))
        self.assertGreater(image.getpixel((0, 0))[1], 240)

    def test_http_controls_deliver_wire_records_and_report_disconnection(self):
        started = time.monotonic_ns()
        self.assertEqual(self.request("/api/touch", {"phase": 0, "x": .25, "y": .5})[0], 204)
        magic, timestamp, reserved = struct.unpack("<IQQ", panel.recv_exact(self.peer, 20))
        self.assertEqual(magic, 0x4d544449)  # IDTM, existing panel clock record.
        self.assertEqual(reserved, 0)
        self.assertGreaterEqual(timestamp, started)
        self.assertLessEqual(timestamp, time.monotonic_ns())
        self.assertEqual(struct.unpack("<3I2f", panel.recv_exact(self.peer, 20)),
                         (panel.TOUCH, 0, 0, .25, .5))
        self.assertEqual(self.request("/api/key", {"name": "home"})[0], 204)
        keys = struct.unpack("<10I", panel.recv_exact(self.peer, 40))
        self.assertEqual(keys, (panel.KEY, 12, 64, 1, 0, panel.KEY, 12, 64, 0, 0))
        self.assertEqual(self.request("/api/swipe", {"duration": .02})[0], 204)
        wire = panel.recv_exact(self.peer, 160)
        records = []
        for offset in range(0, len(wire), 40):
            magic, timestamp, reserved = struct.unpack("<IQQ", wire[offset:offset + 20])
            self.assertEqual((magic, reserved), (0x4d544449, 0))
            self.assertGreater(timestamp, 0)
            records.extend(struct.unpack("<3I2f", wire[offset + 20:offset + 40]))
        self.assertEqual([records[index] for index in (2, 7, 12, 17)], [0, 1, 1, 2])
        self.assertEqual([records[index] for index in (1, 6, 11, 16)], [0, 0, 0, 0])
        self.assertEqual(self.request("/api/touch", {"phase": .5})[0], 400)
        self.peer.shutdown(socket.SHUT_RDWR)
        self.peer.close()
        self.wait_for(lambda: not self.bridge.connected)
        for endpoint, body in (("touch", {}), ("swipe", {}), ("key", {"name": "home"})):
            self.assertEqual(self.request("/api/" + endpoint, body)[0], 503)

    def test_huge_integer_controls_return_http_errors_without_delivering_input(self):
        self.wait_for(lambda: self.bridge.connected)
        for endpoint, field in (("touch", "x"), ("swipe", "duration")):
            with self.subTest(endpoint=endpoint):
                self.assertEqual(self.request("/api/" + endpoint, {field: 10**400})[0], 400)
        self.peer.settimeout(0.1)
        with self.assertRaises(socket.timeout):
            self.peer.recv(1)
        self.peer.settimeout(4)
        self.assertEqual(self.request("/api/key", {"name": "home"})[0], 204)
        self.assertEqual(struct.unpack("<10I", panel.recv_exact(self.peer, 40)),
                         (panel.KEY, 12, 64, 1, 0, panel.KEY, 12, 64, 0, 0))

    def test_every_touch_phase_has_its_own_ordered_timestamp(self):
        self.wait_for(lambda: self.bridge.connected)
        previous = 0
        for phase in (0, 1, 2, 3):
            started = time.monotonic_ns()
            self.assertTrue(self.bridge.touch(phase, .25, .5, finger=1))
            record = panel.recv_exact(self.peer, 40)
            magic, timestamp, reserved = struct.unpack("<IQQ", record[:20])
            self.assertEqual((magic, reserved), (0x4d544449, 0))
            self.assertGreaterEqual(timestamp, max(previous, started))
            self.assertEqual(struct.unpack("<IIIff", record[20:]),
                             (panel.TOUCH, 1, phase, .25, .5))
            previous = timestamp

    def test_malformed_frame_disconnects_without_waiting_for_payload(self):
        self.wait_for(lambda: self.bridge.connected)
        self.peer.sendall(struct.pack("<4I", panel.FRAME, 0xffffffff, 0xffffffff, 1))
        self.wait_for(lambda: not self.bridge.connected)
        self.assertEqual(self.bridge.frames, 0)

    def test_idle_stream_disconnect_releases_handler(self):
        finished = threading.Event()
        original = self.server.RequestHandlerClass

        class ObservedHandler(original):
            def finish(self):
                try:
                    super().finish()
                finally:
                    finished.set()

        self.server.RequestHandlerClass = ObservedHandler
        connection = socket.create_connection(self.server.server_address, timeout=3)
        connection.sendall(b"GET /stream.mjpg HTTP/1.1\r\nHost: localhost\r\n\r\n")
        self.assertIn(b"200", connection.recv(1024))
        connection.shutdown(socket.SHUT_RDWR)
        connection.close()
        self.assertTrue(finished.wait(2), "idle viewer leaked its stream handler")

    def test_mjpeg_updates_when_frame_count_repeats_after_reconnection(self):
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=4)
        connection.request("GET", "/stream.mjpg?retry=123")
        response = connection.getresponse()

        def read_image():
            self.assertEqual(response.readline(), b"--frame\r\n")
            self.assertEqual(response.readline(), b"Content-Type: image/jpeg\r\n")
            length = int(response.readline().split(b":")[1])
            self.assertEqual(response.readline(), b"\r\n")
            image = Image.open(io.BytesIO(response.read(length)))
            self.assertEqual(response.read(2), b"\r\n")
            return image

        try:
            self.frame(self.peer, (255, 0, 0, 255))
            self.assertGreater(read_image().getpixel((0, 0))[0], 240)
            self.peer.shutdown(socket.SHUT_RDWR)
            self.peer.close()
            self.peer = self.accept()
            self.frame(self.peer, (0, 255, 0, 255))
            self.assertGreater(read_image().getpixel((0, 0))[1], 240)
        finally:
            response.close()
            connection.close()

    def test_slow_encoder_drops_intermediate_frame_without_blocking_power(self):
        first_started = threading.Event()
        release_first = threading.Event()
        real_encoder = self.bridge.encoder
        encoded_colors = []

        class BlockingFirstEncoder:
            backend = "blocking-test"
            name = "blocking-test"

            def encode(self, width, height, rgba):
                color = tuple(rgba[:4])
                encoded_colors.append(color)
                if len(encoded_colors) == 1:
                    first_started.set()
                    release_first.wait(timeout=3.0)
                return real_encoder.encode(width, height, rgba)

        self.bridge.encoder = BlockingFirstEncoder()
        self.frame(self.peer, (255, 0, 0, 255))
        self.assertTrue(first_started.wait(2.0), "encoder did not start first frame")
        # While frame 1 is still encoding, send frame 2 (green), frame 3 (blue), and POWER=0.
        self.frame(self.peer, (0, 255, 0, 255))
        self.frame(self.peer, (0, 0, 255, 255))
        self.peer.sendall(struct.pack("<4I", panel.POWER, 0, 60, 0))
        # POWER must be processed immediately by the decoupled TCP reader without waiting for encode().
        self.wait_for(lambda: self.bridge.power is False)
        release_first.set()
        self.wait_for(lambda: self.bridge.frames == 2)
        self.assertEqual(encoded_colors, [(255, 0, 0, 255), (0, 0, 255, 255)])
        metrics = self.bridge.metrics_snapshot()
        self.assertGreaterEqual(metrics.get("dropped_frames", 0), 1)
        self.assertEqual(metrics["received_frames"], 3)
        self.assertEqual(metrics["encode_failures"], 0)

    def test_encode_failures_are_counted_rate_limited_and_reset_on_reconnect(self):
        real_encoder = self.bridge.encoder

        class FailingEncoder:
            backend = "failing-test"

            def encode(self, width, height, rgba):
                if rgba[0] == 255:
                    raise ValueError("test encode failure")
                return real_encoder.encode(width, height, rgba)

        self.bridge.encoder = FailingEncoder()
        with self.assertLogs("idroid_web_panel.panel_bridge", level="ERROR") as logs:
            for count in (1, 2):
                self.frame(self.peer, (255, 0, 0, 255))
                self.wait_for(lambda: self.bridge.metrics_snapshot()["encode_failures"] == count)
        self.assertEqual(len(logs.output), 1)
        self.assertIn("test encode failure", logs.output[0])
        self.frame(self.peer, (0, 255, 0, 255))
        self.wait_for(lambda: self.bridge.metrics_snapshot()["frames"] == 1)
        metrics = self.bridge.metrics_snapshot()
        self.assertEqual((metrics["received_frames"], metrics["encode_failures"]), (3, 2))
        self.peer.shutdown(socket.SHUT_RDWR)
        self.peer.close()
        self.peer = self.accept()
        self.wait_for(lambda: self.bridge.connected)
        metrics = self.bridge.metrics_snapshot()
        self.assertEqual((metrics["received_frames"], metrics["encode_failures"]), (0, 0))

    def test_reconnect_is_atomic_with_encoded_frame_publication(self):
        bridge = panel.PanelBridge("unused", 0)
        bridge.connected = True
        bridge._connection_gen = 1
        bridge._pending_frame = (1, 2, 2, bytearray((255, 0, 0, 255) * 4), 0.0, time.monotonic_ns())
        original = bridge.cond
        entering_publication = threading.Event()
        allow_publication = threading.Event()
        finished_publication = threading.Event()

        class PausedPublication:
            def __enter__(self):
                entering_publication.set()
                if not allow_publication.wait(3):
                    raise TimeoutError("publication was not released")
                return original.__enter__()

            def __exit__(self, *arguments):
                result = original.__exit__(*arguments)
                finished_publication.set()
                return result

            def notify_all(self):
                original.notify_all()

        bridge.cond = PausedPublication()
        worker = threading.Thread(target=bridge._encode_loop)
        worker.start()
        try:
            self.assertTrue(entering_publication.wait(2))
            acquired = bridge._encode_cond.acquire(blocking=False)
            if not acquired:
                # Correct synchronization finishes the old publication before
                # allowing reconnect to clear that connection's state.
                allow_publication.set()
                acquired = bridge._encode_cond.acquire(timeout=2)
            self.assertTrue(acquired)
            try:
                bridge._connection_gen += 1
                with original:
                    bridge.frames = 0
                    bridge.jpeg = None
                    bridge.connected = True
            finally:
                bridge._encode_cond.release()
            allow_publication.set()
            self.assertTrue(finished_publication.wait(2))
            with original:
                self.assertEqual(bridge.frames, 0, "old connection published into the new connection")
                self.assertIsNone(bridge.jpeg)
        finally:
            allow_publication.set()
            bridge.stop()
            worker.join(timeout=3)

    def test_disconnect_discards_pending_unencoded_frame(self):
        first_started = threading.Event()
        release_first = threading.Event()
        real_encoder = self.bridge.encoder
        calls = 0

        class BlockingFirstEncoder:
            backend = "blocking-test"
            name = "blocking-test"

            def encode(self, width, height, rgba):
                nonlocal calls
                calls += 1
                if calls == 1:
                    first_started.set()
                    release_first.wait(timeout=3.0)
                return real_encoder.encode(width, height, rgba)

        self.bridge.encoder = BlockingFirstEncoder()
        self.frame(self.peer, (255, 0, 0, 255))
        self.assertTrue(first_started.wait(2.0))
        self.frame(self.peer, (0, 255, 0, 255))
        # Give TCP reader a moment to queue the pending green frame, then disconnect.
        time.sleep(0.05)
        self.peer.shutdown(socket.SHUT_RDWR)
        self.peer.close()
        self.wait_for(lambda: not self.bridge.connected)
        release_first.set()
        self.peer = self.accept()
        self.wait_for(lambda: self.bridge.connected)
        time.sleep(0.05)
        self.assertEqual(self.bridge.frames, 0)

    def test_mjpeg_slow_client_does_not_stall_fast_client(self):
        """A paused /stream.mjpg client must not stall a concurrent fast client or leak handlers."""
        original = self.server.RequestHandlerClass
        finished_lock = threading.Lock()
        finished_count = 0
        all_finished = threading.Event()

        class ObservedHandler(original):
            def finish(self):
                nonlocal finished_count
                try:
                    super().finish()
                finally:
                    with finished_lock:
                        finished_count += 1
                        if finished_count >= 2:
                            all_finished.set()

        self.server.RequestHandlerClass = ObservedHandler
        slow_conn = socket.create_connection(self.server.server_address, timeout=3)
        fast_conn = http.client.HTTPConnection(*self.server.server_address, timeout=4)
        fast_resp = None

        def read_image(response):
            self.assertEqual(response.readline(), b"--frame\r\n")
            self.assertEqual(response.readline(), b"Content-Type: image/jpeg\r\n")
            length = int(response.readline().split(b":")[1])
            self.assertEqual(response.readline(), b"\r\n")
            image = Image.open(io.BytesIO(response.read(length)))
            self.assertEqual(response.read(2), b"\r\n")
            return image

        try:
            slow_conn.sendall(b"GET /stream.mjpg HTTP/1.1\r\nHost: localhost\r\n\r\n")
            self.assertIn(b"200", slow_conn.recv(1024))

            fast_conn.request("GET", "/stream.mjpg")
            fast_resp = fast_conn.getresponse()
            self.assertEqual(fast_resp.status, 200)

            colors = [
                ((255, 0, 0, 255), 0),
                ((0, 255, 0, 255), 1),
                ((0, 0, 255, 255), 2),
            ]
            for rgba, channel in colors:
                self.frame(self.peer, rgba)
                pixel = read_image(fast_resp).getpixel((0, 0))
                self.assertGreater(pixel[channel], 240)
        finally:
            if fast_resp is not None:
                fast_resp.close()
            fast_conn.close()
            try:
                slow_conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            slow_conn.close()
        self.assertTrue(all_finished.wait(3), f"expected 2 stream handlers to exit, got {finished_count}")


if __name__ == "__main__":
    unittest.main()
