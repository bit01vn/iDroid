#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Interactive HTTP viewer and controls for ikernel's panel link."""
import argparse
import importlib.util
import ipaddress
import json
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

def _host_matches(url_header: str, host_header: str) -> bool:
    parsed = urlparse(url_header)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return False
    return parsed.netloc.lower() == host_header.strip().lower()


def _reject_constant(name: str):
    raise InvalidControl(f"{name} is not a number the panel can use")


def make_handler(bridge: PanelBridge, location=None, network=None):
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
            if self.path == "/api/network":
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
                body = HTML_PAGE.encode("utf-8")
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
            try:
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
    args = ap.parse_args()
    if (args.location_socket or args.network_home) and args.listen_host not in ("127.0.0.1", "::1"):
        ap.error("host peripherals require a literal loopback listen address")

    bridge = PanelBridge(args.panel_host, args.panel_port, FrameEncoder(args.native_encoder))
    bridge.start()
    location = (LocationService(GeoClueLocationSource(), BatteryLocationSink(args.location_socket))
                if args.location_socket else None)
    if location is not None:
        location.start()
    network = FileNetworkStatusReader(args.network_home) if args.network_home else None
    srv = ThreadingHTTPServer((args.listen_host, args.listen_port), make_handler(bridge, location, network))
    print(f"[web-panel] listening on http://{args.listen_host}:{args.listen_port} encoder={bridge.encoder.backend}", flush=True)
    try:
        srv.serve_forever()
    finally:
        srv.server_close()
        if location is not None:
            location.close()


if __name__ == "__main__":
    main()
