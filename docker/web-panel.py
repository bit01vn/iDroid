#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Interactive HTTP viewer and controls for ikernel's panel link."""
import argparse
import base64
import hashlib
import importlib.util
import ipaddress
import json
import struct
import select
from pathlib import Path
import sys
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

# importlib callers need not add docker/ to sys.path. Register a normal package
# with an explicit sibling path so its relative imports also work from any cwd.
_package_name = "idroid_web_panel"
if _package_name not in sys.modules:
    _package_spec = importlib.util.spec_from_file_location(
        _package_name, Path(__file__).with_name(_package_name) / "__init__.py")
    _package = importlib.util.module_from_spec(_package_spec)
    sys.modules[_package_name] = _package
    _package_spec.loader.exec_module(_package)

from idroid_web_panel import (
    FRAME, POWER, TOUCH, KEY, KEY_CODES, HTML_PAGE, MAX_CONTROL_BODY,
    ContentTooLarge, InvalidContentLength, InvalidControl, PanelBridge,
    control_number, parse_content_length, recv_exact,
)
from idroid_web_panel.frame_encoder import FrameEncoder
from idroid_web_panel.location_fix import LocationFix
from idroid_web_panel.location_service import LocationService
from idroid_web_panel.geoclue_location_source import GeoClueLocationSource
from idroid_web_panel.battery_location_sink import BatteryLocationSink
from idroid_web_panel.file_network_status_reader import FileNetworkStatusReader
from idroid_web_panel.peripheral_device import DeviceType
from idroid_web_panel.peripheral_manager import PeripheralManager
from idroid_web_panel.boot60_browser_observer import BrowserObserver, InvalidObservation

def _host_matches(url_header: str, host_header: str) -> bool:
    parsed = urlparse(url_header)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return False
    return parsed.netloc.lower() == host_header.strip().lower()


def _reject_constant(name: str):
    raise InvalidControl(f"{name} is not a number the panel can use")


def _websocket_frame(sock, opcode: int, payload: bytes) -> None:
    """Write one unmasked server-to-client WebSocket frame."""
    size = len(payload)
    if size < 126:
        header = bytes((0x80 | opcode, size))
    elif size <= 0xffff:
        header = bytes((0x80 | opcode, 126)) + struct.pack("!H", size)
    else:
        header = bytes((0x80 | opcode, 127)) + struct.pack("!Q", size)
    sock.sendall(header + payload)


def _read_websocket_frame(rfile):
    """Read one bounded masked client frame; return its opcode and payload."""
    first = rfile.read(2)
    if len(first) != 2:
        raise EOFError("WebSocket closed")
    a, b = first
    fin, opcode = bool(a & 0x80), a & 0x0f
    if a & 0x70 or not fin or not b & 0x80:
        raise ValueError("fragmented, reserved, or unmasked WebSocket frame")
    length = b & 0x7f
    if length == 126:
        raw = rfile.read(2)
        if len(raw) != 2:
            raise EOFError("short WebSocket frame")
        length = struct.unpack("!H", raw)[0]
        if length < 126:
            raise ValueError("non-canonical WebSocket length")
    elif length == 127:
        raw = rfile.read(8)
        if len(raw) != 8:
            raise EOFError("short WebSocket frame")
        length = struct.unpack("!Q", raw)[0]
        if length < 65536 or length >> 63:
            raise ValueError("invalid WebSocket length")
    if opcode >= 8 and (length > 125 or not fin):
        raise ValueError("invalid WebSocket control frame")
    if opcode not in (1, 2, 8, 9, 10):
        raise ValueError("unsupported WebSocket opcode")
    if opcode == 1 and length > MAX_CONTROL_BODY:
        raise ValueError("WebSocket input too large")
    if opcode == 2 and length > (4 << 20):
        raise ValueError("WebSocket binary input too large")
    mask = rfile.read(4)
    payload = rfile.read(length)
    if len(mask) != 4 or len(payload) != length:
        raise EOFError("short WebSocket frame")
    return opcode, bytes(value ^ mask[i & 3] for i, value in enumerate(payload))


def make_handler(bridge: PanelBridge, location=None, network=None,
                 peripherals: PeripheralManager | None = None,
                 boot60: BrowserObserver | None = None):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        # Small JSON headers and bodies are separate writes. On keep-alive
        # connections Nagle plus delayed ACK can otherwise stall a response,
        # delaying the next serialized input request on that connection.
        disable_nagle_algorithm = True

        def log_message(self, fmt, *args):
            pass

        def _host_access_allowed(self, enabled):
            if not enabled:
                return False
            try:
                host = urlparse("//" + self.headers.get("Host", ""))
                return (ipaddress.ip_address(self.client_address[0]).is_loopback
                        and host.hostname in ("localhost", "127.0.0.1", "::1")
                        and host.username is None and not host.path and not host.fragment
                        and not host.query
                        and host.port == self.server.server_port
                        and self.headers.get("Sec-Fetch-Site", "same-origin") == "same-origin")
            except ValueError:
                return False

        def _location_allowed(self):
            return self._host_access_allowed(location is not None)

        def _same_origin_ok(self) -> bool:
            host = self.headers.get("Host", "").strip()
            if not host:
                return False
            sec_fetch_site = self.headers.get("Sec-Fetch-Site")
            if sec_fetch_site is not None and sec_fetch_site.strip().lower() != "same-origin":
                return False
            origin = self.headers.get("Origin")
            if origin is not None:
                if origin.strip().lower() == "null" or not _host_matches(origin, host):
                    return False
            else:
                referer = self.headers.get("Referer")
                if referer is not None and not _host_matches(referer, host):
                    return False
            ctype = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
            if ctype != "application/json":
                return False
            return True

        def do_GET(self):
            if self.path == "/input":
                self._input_websocket()
            elif self.path in ("/api/boot60/reference/a", "/api/boot60/reference/b"):
                if boot60 is None or not self._host_access_allowed(True):
                    self.send_error(HTTPStatus.FORBIDDEN, "browser observation references are unavailable")
                    return
                name = self.path.rsplit("/", 1)[-1]
                body = boot60.reference(name)
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/boot60-browser-observer.js":
                if boot60 is None or not self._host_access_allowed(True):
                    self.send_error(HTTPStatus.NOT_FOUND)
                    return
                body = boot60.javascript_path().read_bytes()
                if len(body) > 64 * 1024:
                    self.send_error(HTTPStatus.INTERNAL_SERVER_ERROR, "browser observer script exceeds limit")
                    return
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/javascript; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/api/peripherals":
                if peripherals is None:
                    self.send_error(HTTPStatus.SERVICE_UNAVAILABLE, "peripherals are unavailable")
                    return
                body = json.dumps(peripherals.get_all_statuses()).encode()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/api/network":
                if not self._host_access_allowed(network is not None):
                    self.send_error(HTTPStatus.FORBIDDEN, "host network status is unavailable for this viewer")
                    return
                body = json.dumps(network.read()).encode()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/api/location":
                if not self._location_allowed():
                    self.send_error(HTTPStatus.FORBIDDEN, "host location is unavailable for this viewer")
                    return
                body = json.dumps(location.snapshot()).encode()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path in ("/", "/index.html"):
                page = HTML_PAGE
                if boot60 is not None:
                    page = page.replace("</head>",
                        '<script src="/boot60-browser-observer.js" defer></script>\n</head>', 1)
                body = page.encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/api/status":
                with bridge.lock:
                    payload = json.dumps(
                        {
                            "connected": bridge.connected,
                            "power": bridge.power,
                            "width": bridge.width,
                            "height": bridge.height,
                            "frames": bridge.frames,
                            "encoder": bridge.encoder.backend,
                        }
                    ).encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            elif self.path == "/api/metrics":
                payload = json.dumps(bridge.metrics_snapshot()).encode()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            elif self.path == "/frame.jpg":
                with bridge.lock:
                    jpg = bridge.jpeg
                    stream_id = bridge.stream_id
                    revision = bridge.frame_revision
                    published_ns = bridge.frame_published_ns
                if not jpg:
                    self.send_error(HTTPStatus.SERVICE_UNAVAILABLE, "no frame yet")
                    return
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("X-Frame-Stream", stream_id)
                self.send_header("X-Frame-Revision", str(revision))
                self.send_header("X-Frame-Monotonic-Ns", str(published_ns))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(jpg)))
                self.end_headers()
                self.wfile.write(jpg)
            elif urlparse(self.path).path == "/stream.mjpg":
                self.close_connection = True
                self.connection.settimeout(5)
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "close")
                self.end_headers()
                last_seq = -1
                try:
                    while not bridge.stopped.is_set():
                        # A closed viewer remains readable (EOF). Check even
                        # when no new guest frame arrives to trigger a write.
                        if select.select([self.connection], [], [], 0)[0]:
                            break
                        with bridge.cond:
                            if bridge.frame_revision == last_seq or bridge.jpeg is None:
                                bridge.cond.wait(timeout=0.5)
                                continue
                            jpg = bridge.jpeg
                            last_seq = bridge.frame_revision
                        self.wfile.write(
                            b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                            + str(len(jpg)).encode()
                            + b"\r\n\r\n"
                            + jpg
                            + b"\r\n"
                        )
                        self.wfile.flush()
                except Exception:
                    pass
            else:
                self.send_error(HTTPStatus.NOT_FOUND)

        def _input_websocket(self):
            """Serve ordered touch input without a browser RTT per pointer move."""
            host = self.headers.get("Host", "").strip()
            origin = self.headers.get("Origin")
            key = self.headers.get("Sec-WebSocket-Key", "").strip()
            try:
                decoded_key = base64.b64decode(key, validate=True)
            except (ValueError, UnicodeError, base64.binascii.Error):
                decoded_key = b""
            connection_tokens = {token.strip().lower() for token in
                                 self.headers.get("Connection", "").split(",")}
            upgrade_tokens = {token.strip().lower() for token in
                              self.headers.get("Upgrade", "").split(",")}
            valid = (
                bool(host) and origin is not None and _host_matches(origin, host)
                and self.headers.get("Sec-Fetch-Site", "same-origin").strip().lower() == "same-origin"
                and "upgrade" in connection_tokens and "websocket" in upgrade_tokens
                and self.headers.get("Sec-WebSocket-Version", "") == "13"
                and len(decoded_key) == 16
            )
            if not valid:
                self.send_error(HTTPStatus.FORBIDDEN, "invalid WebSocket origin or handshake")
                return
            accept = base64.b64encode(hashlib.sha1(
                key.encode("ascii") + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
            ).digest()).decode("ascii")
            self.send_response(HTTPStatus.SWITCHING_PROTOCOLS, "Switching Protocols")
            self.send_header("Upgrade", "websocket")
            self.send_header("Connection", "Upgrade")
            self.send_header("Sec-WebSocket-Accept", accept)
            self.end_headers()
            self.wfile.flush()
            self.close_connection = True
            self.connection.settimeout(30.0)
            active = False
            x = y = 0.5
            try:
                while True:
                    opcode, payload = _read_websocket_frame(self.rfile)
                    if opcode == 8:
                        if len(payload) == 1:
                            raise ValueError("invalid close frame")
                        if len(payload) >= 2:
                            code = struct.unpack("!H", payload[:2])[0]
                            if not (code in (1000, 1001, 1002, 1003, 1007, 1008, 1009,
                                             1010, 1011, 1012, 1013, 1014)
                                    or 3000 <= code <= 4999):
                                raise ValueError("invalid close status")
                            payload[2:].decode("utf-8")
                        _websocket_frame(self.connection, 8, payload[:125])
                        break
                    if opcode == 9:
                        _websocket_frame(self.connection, 10, payload)
                        continue
                    if opcode == 10:
                        continue
                    if opcode == 2:
                        if peripherals is not None and len(payload) >= 1:
                            tag = payload[0]
                            if tag == 0x01:
                                peripherals.write_mic_pcm(payload[1:])
                            elif tag == 0x02 and len(payload) >= 9:
                                width, height = struct.unpack("<II", payload[1:9])
                                peripherals.write_camera_frame(width, height, payload[9:])
                        continue
                    try:
                        data = json.loads(payload.decode("utf-8"), parse_constant=_reject_constant)
                        if not isinstance(data, dict):
                            raise InvalidControl("input must be a JSON object")
                        msg_type = data.get("type")
                        if msg_type is not None:
                            if peripherals is None:
                                continue
                            if msg_type == "peripheral_control":
                                dev = DeviceType(data["device"])
                                action = data["action"]
                                if action == "connect":
                                    st = peripherals.connect(dev)
                                elif action == "disconnect":
                                    st = peripherals.disconnect(dev)
                                else:
                                    raise InvalidControl("invalid peripheral action")
                                _websocket_frame(
                                    self.connection,
                                    1,
                                    json.dumps(
                                        {"type": "peripheral_status", **st.to_dict()},
                                        separators=(",", ":"),
                                    ).encode("utf-8"),
                                )
                            elif msg_type == "hid_key":
                                peripherals.send_key(
                                    int(data["page"]),
                                    int(data["usage"]),
                                    bool(data["down"]),
                                )
                            elif msg_type == "hid_pointer":
                                peripherals.send_pointer(
                                    int(data["buttons"]),
                                    float(data["x"]),
                                    float(data["y"]),
                                )
                            elif msg_type == "hid_wheel":
                                peripherals.send_wheel(
                                    float(data["dx"]),
                                    float(data["dy"]),
                                )
                            else:
                                raise InvalidControl("unknown message type")
                            continue
                        if set(data) != {"phase", "x", "y"}:
                            raise InvalidControl("input needs exactly phase, x and y")
                        phase = control_number(data, "phase", 0, 0, 3)
                        if phase != int(phase):
                            raise InvalidControl("phase must be an integer")
                        x = control_number(data, "x", 0.5, 0.0, 1.0)
                        y = control_number(data, "y", 0.5, 0.0, 1.0)
                    except (InvalidControl, UnicodeDecodeError, ValueError, TypeError):
                        _websocket_frame(self.connection, 8, struct.pack("!H", 1008))
                        break
                    phase = int(phase)
                    if (phase == 0 and active) or (phase in (1, 2, 3) and not active):
                        _websocket_frame(self.connection, 8, struct.pack("!H", 1002))
                        break
                    if not bridge.touch(phase, x, y):
                        _websocket_frame(self.connection, 8, struct.pack("!H", 1011))
                        break
                    if phase == 0:
                        active = True
                    elif phase in (2, 3):
                        active = False
                        # Only releases are acknowledged; moves remain one-way.
                        _websocket_frame(self.connection, 1, json.dumps(
                            {"phase": phase, "ok": True}, separators=(",", ":")
                        ).encode("ascii"))
            except ValueError:
                try:
                    _websocket_frame(self.connection, 8, struct.pack("!H", 1002))
                except OSError:
                    pass
            except (EOFError, OSError, UnicodeDecodeError):
                pass
            finally:
                if active:
                    bridge.touch(3, x, y)
                if peripherals is not None:
                    peripherals.disconnect_all()

        def do_POST(self):
            if self.path == "/api/location" and not self._location_allowed():
                self.send_error(HTTPStatus.FORBIDDEN, "host location is unavailable for this viewer")
                return
            if not self._same_origin_ok():
                self.send_error(HTTPStatus.FORBIDDEN, "cross-origin or non-JSON control request rejected")
                return
            try:
                n = parse_content_length(self.headers.get("Content-Length"))
            except ContentTooLarge as e:
                self.send_error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, str(e))
                return
            except InvalidContentLength as e:
                self.send_error(HTTPStatus.BAD_REQUEST, str(e))
                return
            raw = self.rfile.read(n) if n > 0 else b""
            try:
                # NaN and Infinity are not JSON, and the panel cannot use them.
                data = json.loads(raw.decode("utf-8"), parse_constant=_reject_constant)
            except InvalidControl as e:
                self.send_error(HTTPStatus.BAD_REQUEST, str(e))
                return
            except Exception:
                self.send_error(HTTPStatus.BAD_REQUEST, "control body is not JSON")
                return
            if not isinstance(data, dict):
                self.send_error(HTTPStatus.BAD_REQUEST, "control body is not a JSON object")
                return
            if self.path == "/api/boot60/observation":
                if boot60 is None or not self._host_access_allowed(True):
                    self.send_error(HTTPStatus.FORBIDDEN, "browser observation is unavailable")
                    return
                try:
                    record = boot60.record(data, bridge)
                except InvalidObservation as error:
                    self.send_error(error.status, str(error))
                    return
                body = json.dumps(record).encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            try:
                if self.path == "/api/peripherals":
                    if peripherals is None:
                        self.send_error(HTTPStatus.SERVICE_UNAVAILABLE, "peripherals are unavailable")
                        return
                    try:
                        dev = DeviceType(data["device"])
                        action = data["action"]
                        if action == "connect":
                            st = peripherals.connect(dev)
                        elif action == "disconnect":
                            st = peripherals.disconnect(dev)
                        else:
                            raise InvalidControl("action must be connect or disconnect")
                    except (InvalidControl, KeyError, ValueError, TypeError) as exc:
                        self.send_error(HTTPStatus.BAD_REQUEST, str(exc))
                        return
                    body = json.dumps(st.to_dict()).encode()
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if self.path == "/api/location":
                    mode = data.get("source")
                    if mode == "manual":
                        if set(data) != {"source", "latitude", "longitude", "accuracy"}:
                            raise InvalidControl("manual location needs latitude, longitude and accuracy")
                        try:
                            fix = LocationFix(data["latitude"], data["longitude"], data["accuracy"],
                                              time.clock_gettime_ns(time.CLOCK_BOOTTIME))
                        except (ValueError, OverflowError) as error:
                            raise InvalidControl(str(error)) from error
                    else:
                        if set(data) != {"source"} or mode not in ("linux", "off"):
                            raise InvalidControl("location source must be linux, manual or off")
                        fix = None
                    location.configure(mode, fix)
                    delivered = True
                elif self.path == "/api/touch":
                    phase = control_number(data, "phase", 0, 0, 3)
                    if phase != int(phase):
                        raise InvalidControl("phase must be an integer")
                    delivered = bridge.touch(int(phase), control_number(data, "x", 0.5, 0.0, 1.0),
                                 control_number(data, "y", 0.5, 0.0, 1.0))
                elif self.path == "/api/key":
                    name = data.get("name", "")
                    if not isinstance(name, str) or name not in KEY_CODES:
                        raise InvalidControl(f"unknown key: {name!r}")
                    delivered = bridge.key(name)
                elif self.path == "/api/swipe":
                    delivered = bridge.swipe(
                        control_number(data, "x0", 0.5, 0.0, 1.0),
                        control_number(data, "y0", 0.99, 0.0, 1.0),
                        control_number(data, "x1", 0.5, 0.0, 1.0),
                        control_number(data, "y1", 0.4, 0.0, 1.0),
                        control_number(data, "duration", 0.25, 0.0, 60.0),
                    )
                else:
                    self.send_error(HTTPStatus.NOT_FOUND)
                    return
            except InvalidControl as e:
                self.send_error(HTTPStatus.BAD_REQUEST, str(e))
                return
            if not delivered:
                self.send_error(HTTPStatus.SERVICE_UNAVAILABLE, "panel input could not be delivered")
                return
            self.send_response(HTTPStatus.NO_CONTENT)
            self.send_header("Content-Length", "0")
            self.end_headers()

    return Handler


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--panel-host", default="127.0.0.1")
    ap.add_argument("--panel-port", type=int, default=27042)
    ap.add_argument("--listen-host", default="0.0.0.0")
    ap.add_argument("--listen-port", type=int, default=8080)
    ap.add_argument("--native-encoder", help="path to the optional C++ JPEG encoder library")
    ap.add_argument("--location-socket", help="opt-in same-user battery/location Unix link (loopback viewer only)")
    ap.add_argument("--network-home", type=Path, help="read local Linux network status (loopback viewer only)")
    ap.add_argument("--peripheral-home", type=Path, help="host directory for mic/camera peripheral links (loopback viewer only)")
    ap.add_argument("--boot60-observe-dir", type=Path,
                    help="enable bounded browser Home observation records in this existing directory")
    ap.add_argument("--boot60-reference-a", type=Path, help="Home A JPEG reference for browser observation")
    ap.add_argument("--boot60-reference-b", type=Path, help="Home B JPEG reference for browser observation")
    ap.add_argument("--boot60-run-id", help="run ID recorded with browser observations")
    ap.add_argument("--boot60-phase", choices=("cold", "warm"), help="phase recorded with browser observations")
    args = ap.parse_args()
    if (args.location_socket or args.network_home or args.peripheral_home) and args.listen_host not in ("127.0.0.1", "::1"):
        ap.error("host peripherals require a literal loopback listen address")
    observer_values = (args.boot60_observe_dir, args.boot60_reference_a,
                       args.boot60_reference_b, args.boot60_run_id, args.boot60_phase)
    if any(value is not None for value in observer_values) and not all(value is not None for value in observer_values):
        ap.error("browser observation requires output dir, both references, run ID, and phase")

    bridge = PanelBridge(args.panel_host, args.panel_port, FrameEncoder(args.native_encoder))
    bridge.start()
    peripherals = PeripheralManager.from_panel_bridge(bridge, args.peripheral_home)
    location = (LocationService(GeoClueLocationSource(), BatteryLocationSink(args.location_socket))
                if args.location_socket else None)
    if location is not None:
        location.start()
    network = FileNetworkStatusReader(args.network_home) if args.network_home else None
    boot60 = None
    if args.boot60_observe_dir is not None:
        try:
            boot60 = BrowserObserver(args.boot60_observe_dir, args.boot60_reference_a,
                                     args.boot60_reference_b, args.boot60_run_id, args.boot60_phase)
        except (OSError, ValueError) as error:
            ap.error(str(error))
    srv = ThreadingHTTPServer((args.listen_host, args.listen_port),
                              make_handler(bridge, location, network, peripherals, boot60))
    print(f"[web-panel] listening on http://{args.listen_host}:{args.listen_port} encoder={bridge.encoder.backend}", flush=True)
    try:
        srv.serve_forever()
    finally:
        srv.server_close()
        if location is not None:
            location.close()


if __name__ == "__main__":
    main()
