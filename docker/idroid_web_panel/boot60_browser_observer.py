# SPDX-License-Identifier: GPL-3.0-or-later
"""Opt-in bounded browser observation records for the private web panel."""
from __future__ import annotations

import json
from pathlib import Path
import math
import threading
import time


class InvalidObservation(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


class BrowserObserver:
    MAX_REFERENCE_BYTES = 8 * 1024 * 1024
    MAX_OUTPUT_BYTES = 16 * 1024
    EVENTS = ("home_a_stable", "trusted_next_click", "home_b_stable")

    def __init__(self, output_dir: Path, reference_a: Path, reference_b: Path,
                 run_id: str, phase: str):
        output_dir = Path(output_dir)
        if output_dir.is_symlink() or not output_dir.is_dir():
            raise ValueError("browser observation output must be an existing directory")
        self.output_dir = output_dir.resolve()
        self.output = self.output_dir / "browser-observation.jsonl"
        if self.output.is_symlink():
            raise ValueError("browser observation output must not be a symlink")
        if self.output.exists() and self.output.stat().st_size:
            raise ValueError("browser observation output already contains data")
        self.references = {}
        for name, path in (("a", reference_a), ("b", reference_b)):
            path = Path(path)
            if path.is_symlink() or not path.is_file():
                raise ValueError(f"browser reference {name} must be a regular file")
            if path.stat().st_size <= 0 or path.stat().st_size > self.MAX_REFERENCE_BYTES:
                raise ValueError(f"browser reference {name} size is outside limits")
            data = path.read_bytes()
            if not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9"):
                raise ValueError(f"browser reference {name} must be a complete JPEG")
            self.references[name] = data
        if not isinstance(run_id, str) or not run_id or len(run_id) > 128:
            raise ValueError("invalid browser observation run ID")
        if phase not in ("cold", "warm"):
            raise ValueError("invalid browser observation phase")
        self.run_id = run_id
        self.phase = phase
        self._lock = threading.Lock()
        self._next_event = 0
        self._identity = None

    @staticmethod
    def _integer(value):
        return isinstance(value, int) and not isinstance(value, bool) and value >= 0

    def reference(self, name):
        return self.references[name]

    def record(self, data, bridge):
        if not isinstance(data, dict) or set(data) - {"event", "stream_id", "generation", "score", "stable_ms"}:
            raise InvalidObservation("invalid browser observation fields")
        event = data.get("event")
        if event not in self.EVENTS:
            raise InvalidObservation("unknown browser observation event")
        stream = data.get("stream_id")
        generation = data.get("generation")
        if not isinstance(stream, str) or not stream or not self._integer(generation):
            raise InvalidObservation("invalid browser stream identity")
        if event == "trusted_next_click":
            score = stable_ms = None
        else:
            score, stable_ms = data.get("score"), data.get("stable_ms")
            if (isinstance(score, bool) or not isinstance(score, (int, float)) or
                    not math.isfinite(score) or not 0 <= score <= 255 or
                    not self._integer(stable_ms) or stable_ms < 1000):
                raise InvalidObservation("stable browser scene needs score and 1000 ms evidence")
        with self._lock:
            expected = self.EVENTS[self._next_event] if self._next_event < len(self.EVENTS) else None
            if event != expected:
                raise InvalidObservation("browser observation events are out of order", 409)
            metrics = bridge.metrics_snapshot()
            if (not isinstance(metrics, dict) or metrics.get("connected") is not True or
                    metrics.get("stream_id") != stream or metrics.get("connection_generation") != generation):
                raise InvalidObservation("browser stream identity changed", 409)
            if self._identity is not None and self._identity != (stream, generation):
                raise InvalidObservation("browser stream identity changed during observation", 409)
            received = time.monotonic_ns()
            record = {"schema": "boot60_browser_observation.v1", "run_id": self.run_id,
                      "phase": self.phase, "event": event,
                      "host_received_monotonic_ns": received,
                      "stream_id": stream, "connection_generation": generation,
                      "score": score, "stable_ms": stable_ms,
                      "timing_semantics": "host receipt is an upper bound after browser-side event; no JS/host clock subtraction",
                      "image_semantics": "browser sampled decoded img pixels; no compositor or exact frame revision claim"}
            encoded = (json.dumps(record, separators=(",", ":"), sort_keys=True) + "\n").encode()
            current_size = self.output.stat().st_size if self.output.exists() else 0
            if current_size + len(encoded) > self.MAX_OUTPUT_BYTES:
                raise InvalidObservation("browser observation output limit reached", 413)
            with self.output.open("ab") as target:
                target.write(encoded)
                target.flush()
            self._identity = (stream, generation)
            self._next_event += 1
            return record

    @staticmethod
    def javascript_path():
        return Path(__file__).with_name("boot60_browser_observer.js")
