#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare synthetic localhost HTTP and WebSocket touch transport throughput."""

from __future__ import annotations

import argparse
import http.client
import importlib.util
import json
from pathlib import Path
import socket
import statistics
import threading
import time
from http.server import ThreadingHTTPServer


ROOT = Path(__file__).resolve().parents[1]
TEST_HELPERS = ROOT / "tests/host/linux_x86/integration/test_web_panel_input.py"
_spec = importlib.util.spec_from_file_location("web_panel_input_test_helpers", TEST_HELPERS)
_helpers = importlib.util.module_from_spec(_spec)
assert _spec is not None and _spec.loader is not None
_spec.loader.exec_module(_helpers)


def _events(moves: int) -> list[tuple[int, float, float]]:
    events = [(0, 0.1, 0.5)]
    for index in range(moves):
        events.append((1, (index + 1) / (moves + 1), 0.5))
    events.append((2, 0.9, 0.5))
    return events


def _json_event(event: tuple[int, float, float]) -> bytes:
    phase, x, y = event
    return json.dumps({"phase": phase, "x": x, "y": y}, separators=(",", ":")).encode("ascii")


def _http_workload(connection: http.client.HTTPConnection, events) -> None:
    headers = {
        "Content-Type": "application/json",
        "Origin": f"http://127.0.0.1:{connection.port}",
        "Connection": "keep-alive",
    }
    for event in events:
        connection.request("POST", "/api/touch", _json_event(event), headers)
        response = connection.getresponse()
        response.read()
        if response.status != 204:
            raise RuntimeError(f"HTTP touch failed with status {response.status}")


def _websocket_workload(client, events) -> None:
    for event in events:
        client.send_frame(1, _json_event(event))
    opcode, payload = client.recv_frame()
    if opcode != 1 or json.loads(payload) != {"phase": 2, "ok": True}:
        raise RuntimeError("WebSocket release acknowledgement missing or invalid")


def _measure(run, bridge, expected) -> dict[str, float]:
    with bridge.lock:
        bridge.events.clear()
    wall_start = time.perf_counter_ns()
    cpu_start = time.process_time_ns()
    run()
    cpu_ms = (time.process_time_ns() - cpu_start) / 1_000_000
    wall_ms = (time.perf_counter_ns() - wall_start) / 1_000_000
    with bridge.lock:
        actual = list(bridge.events)
    if actual != expected:
        raise RuntimeError(f"event mismatch: expected {len(expected)}, received {len(actual)}")
    return {"wall_ms": wall_ms, "process_time_ms": cpu_ms}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--moves", type=int, default=60,
                        help="move events per touch (0..10000; default 60)")
    parser.add_argument("--trials", type=int, default=5,
                        help="ABBA blocks (1..100; default 5)")
    arguments = parser.parse_args()
    if not 0 <= arguments.moves <= 10_000:
        parser.error("--moves must be between 0 and 10000")
    if not 1 <= arguments.trials <= 100:
        parser.error("--trials must be between 1 and 100")

    bridge = _helpers.FakeBridge()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _helpers.panel.make_handler(bridge))
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    port = server.server_port
    http_connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    websocket = _helpers.WebSocketClient(port)
    if websocket.status != b"101":
        server.shutdown()
        server.server_close()
        raise RuntimeError(f"WebSocket handshake failed: HTTP {websocket.status.decode('ascii')}")
    http_connection.connect()
    for client_socket in (http_connection.sock, websocket.sock):
        client_socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

    expected = _events(arguments.moves)
    measurements = {"http": [], "websocket": []}
    try:
        # Persistent connections are established before timing. Repeating ABBA
        # controls for simple warm-up and order effects without adding delays.
        for _ in range(arguments.trials):
            for transport in ("http", "websocket", "websocket", "http"):
                if transport == "http":
                    result = _measure(lambda: _http_workload(http_connection, expected),
                                      bridge, expected)
                else:
                    result = _measure(lambda: _websocket_workload(websocket, expected),
                                      bridge, expected)
                measurements[transport].append(result)
    finally:
        http_connection.close()
        websocket.close()
        server.shutdown()
        server.server_close()
        server_thread.join(timeout=2)

    def summarize(rows):
        return {
            "runs": len(rows),
            "wall_ms_total": sum(row["wall_ms"] for row in rows),
            "wall_ms_median": statistics.median(row["wall_ms"] for row in rows),
            "process_time_ms_total": sum(row["process_time_ms"] for row in rows),
            "process_time_ms_median": statistics.median(row["process_time_ms"] for row in rows),
            "per_run": rows,
        }

    print(json.dumps({
        "scope": "synthetic localhost transport throughput; not browser/input-to-glass latency",
        "cpu_scope": "client and HTTP server combined process CPU time",
        "connection_setup_timed": False,
        "tcp_nodelay": True,
        "workload": {"moves_per_touch": arguments.moves,
                     "events_per_touch": len(expected), "abba_blocks": arguments.trials},
        "event_counts_identical": True,
        "http_persistent_post": summarize(measurements["http"]),
        "websocket_ordered_release_ack": summarize(measurements["websocket"]),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
