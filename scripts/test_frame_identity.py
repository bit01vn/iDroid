# SPDX-License-Identifier: GPL-3.0-or-later
"""HTTP frame identity integration checks."""
import http.client
import socket
import threading
import time
import unittest

import test_web_panel_bridge as integration


class FrameIdentity(unittest.TestCase):
    setUp = integration.PanelBridgeIntegration.setUp
    tearDown = integration.PanelBridgeIntegration.tearDown
    accept = integration.PanelBridgeIntegration.accept
    wait_for = integration.PanelBridgeIntegration.wait_for
    frame = integration.PanelBridgeIntegration.frame
    def fetch(self):
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=4)
        connection.request("GET", "/frame.jpg")
        response = connection.getresponse()
        result = response.status, dict(response.getheaders()), response.read()
        connection.close()
        return result

    def test_identity_tracks_publications_and_reconnect(self):
        self.assertEqual(self.fetch()[0], 503)
        self.frame(self.peer, (40, 50, 60, 255))
        self.wait_for(lambda: self.bridge.frame_revision == 1)
        status, first, image = self.fetch()
        self.assertEqual(status, 200)
        self.assertTrue(image)
        self.assertEqual(first["X-Frame-Revision"], "1")
        self.assertGreater(int(first["X-Frame-Monotonic-Ns"]), 0)
        self.assertEqual(self.fetch()[1]["X-Frame-Revision"], "1")
        self.frame(self.peer, (40, 50, 60, 255))
        self.wait_for(lambda: self.bridge.frame_revision == 2)
        _, second, image2 = self.fetch()
        self.assertEqual(image, image2)
        self.assertEqual(first["X-Frame-Stream"], second["X-Frame-Stream"])
        self.assertEqual(second["X-Frame-Revision"], "2")
        self.peer.close()
        self.wait_for(lambda: not self.bridge.connected)
        self.assertEqual(self.fetch()[0], 503)
        peer = self.accept()
        self.frame(peer, (60, 50, 40, 255))
        self.wait_for(lambda: self.bridge.frame_revision == 3)
        _, third, _ = self.fetch()
        self.assertEqual(third["X-Frame-Stream"], first["X-Frame-Stream"])
        self.assertEqual(third["X-Frame-Revision"], "3")

    def test_concurrent_publication_keeps_metadata_with_bytes(self):
        stop = threading.Event()

        def publish():
            for revision in range(1, 301):
                with self.bridge.lock:
                    self.bridge.jpeg = str(revision).encode()
                    self.bridge.frame_revision = revision
                    self.bridge.frame_published_ns = revision
                time.sleep(.001)
            stop.set()

        thread = threading.Thread(target=publish)
        thread.start()
        try:
            while not stop.is_set():
                status, headers, body = self.fetch()
                if status == 200:
                    self.assertEqual(int(body), int(headers["X-Frame-Revision"]))
                    self.assertEqual(int(body), int(headers["X-Frame-Monotonic-Ns"]))
        finally:
            thread.join()

    def test_slow_reader_does_not_hold_bridge_lock(self):
        with self.bridge.lock:
            self.bridge.jpeg = b"x" * (8 * 1024 * 1024)
            self.bridge.frame_revision = 1
            self.bridge.frame_published_ns = 1
        client = socket.create_connection(self.server.server_address, timeout=4)
        client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        try:
            client.sendall(b"GET /frame.jpg HTTP/1.1\r\nHost: localhost\r\n\r\n")
            self.assertIn(b"200", client.recv(512))
            acquired = self.bridge.lock.acquire(timeout=1)
            self.assertTrue(acquired)
            if acquired:
                self.bridge.lock.release()
        finally:
            client.close()


if __name__ == "__main__":
    unittest.main()
