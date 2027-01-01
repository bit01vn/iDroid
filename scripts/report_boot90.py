# SPDX-License-Identifier: GPL-3.0-or-later
"""Read boot90 run artifacts and print one CSV row per cold/warm phase."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import sys

LIMIT_NS = 90_000_000_000
FIELDS = ("run", "phase", "connected", "frame_poll", "frame_encode", "A_first",
          "A_confirmed", "B_confirmed", "B_upper", "frame_to_A", "A_to_B", "valid", "reason")
PHASES = ("cold", "warm")


def read_json(path: Path) -> dict:
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise ValueError(f"{path.name} is not a JSON object")
    return value


def seconds(stamp: int | None, t0: int) -> float | None:
    return None if stamp is None else (stamp - t0) / 1_000_000_000


def _stamp(value, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"missing or invalid {label}")
    return value


def validate_snapshot_pair(first, confirmed, label: str) -> tuple[int | None, int]:
    """Validate first/confirmed snapshot identity, revision monotonicity, and timestamps."""
    if not isinstance(confirmed, dict):
        raise ValueError(f"{label} confirmation missing")
    c_stream = confirmed.get("stream")
    c_gen = confirmed.get("generation")
    c_rev = confirmed.get("revision")
    if (not isinstance(c_stream, str) or not c_stream or
            isinstance(c_gen, bool) or not isinstance(c_gen, int) or c_gen < 0 or
            isinstance(c_rev, bool) or not isinstance(c_rev, int) or c_rev < 0):
        raise ValueError(f"{label} confirmed stream/generation/revision invalid")
    c_ns = _stamp(confirmed.get("published_ns"), f"{label} confirmed timestamp")
    if first is None:
        return None, c_ns
    if not isinstance(first, dict):
        raise ValueError(f"{label} first snapshot invalid")
    f_ns = _stamp(first.get("published_ns"), f"{label} first timestamp")
    if f_ns > c_ns:
        raise ValueError(f"{label} first timestamp exceeds confirmed timestamp")
    if "stream" in first and first["stream"] is not None:
        if not isinstance(first["stream"], str) or not first["stream"] or first["stream"] != c_stream:
            raise ValueError(f"{label} first/confirmed stream mismatch")
    if "generation" in first and first["generation"] is not None:
        f_gen = first["generation"]
        if isinstance(f_gen, bool) or not isinstance(f_gen, int) or f_gen < 0 or f_gen != c_gen:
            raise ValueError(f"{label} first/confirmed generation mismatch")
    if "revision" in first and first["revision"] is not None:
        f_rev = first["revision"]
        if isinstance(f_rev, bool) or not isinstance(f_rev, int) or f_rev < 0 or f_rev > c_rev:
            raise ValueError(f"{label} first/confirmed revision regression")
        if f_rev == c_rev and f_ns != c_ns:
            raise ValueError(f"{label} duplicate revision has conflicting timestamp")
    return f_ns, c_ns


def phase_row(run: Path, phase: str) -> dict:
    row = dict.fromkeys(FIELDS, "")
    row.update(run=run.name, phase=phase, valid="no")
    directory = run / phase
    try:
        result = read_json(directory / "result.json")
        observation = read_json(directory / "observation.json")
        summary = read_json(directory / "metrics.jsonl.summary.json")
        t0 = _stamp(result.get("start_ns"), "result start_ns")
        obs_t0 = _stamp(observation.get("start_ns"), "observation start_ns")
        metrics_t0 = _stamp(summary.get("window_monotonic_ns", {}).get("start"), "collector start")
        if t0 != obs_t0 or t0 != metrics_t0:
            raise ValueError("t0 mismatch across result, observation, and collector")
        end = _stamp(result.get("end_ns"), "result end_ns")
        if end < t0:
            raise ValueError("end_ns precedes start_ns")
        if any(result.get(key) != 0 for key in ("start_exit", "collector_exit", "stop_exit")):
            raise ValueError("start/collector/stop exit status is not zero")
        if result.get("soak_completed") is not True:
            raise ValueError("soak did not complete")
        if result.get("error") or result.get("cleanup_error"):
            raise ValueError("run contains error or cleanup_error")

        home = result.get("home_verification")
        if not isinstance(home, dict):
            raise ValueError("home_verification missing")
        a, b = observation.get("a"), observation.get("b")
        if observation.get("outcome") != "b_confirmed" or result.get("home_observation_outcome") != "b_confirmed":
            raise ValueError("B was not confirmed")
        if not isinstance(a, dict) or not isinstance(b, dict):
            raise ValueError("observation A or B missing")
        ac, bc = a.get("confirmed"), b.get("confirmed")
        if not isinstance(ac, dict) or not isinstance(bc, dict):
            raise ValueError("A or B confirmation missing")
        if not isinstance(a.get("first"), dict):
            raise ValueError("A first snapshot missing")
        a_first, a_ns = validate_snapshot_pair(a.get("first"), ac, "A")
        _, b_ns = validate_snapshot_pair(b.get("first"), bc, "B")
        b_upper = _stamp(b.get("readiness_upper_bound_ns", b_ns), "B upper timestamp")
        identity = (ac.get("stream"), ac.get("generation"))
        if (not identity[0] or not isinstance(identity[1], int) or isinstance(identity[1], bool) or
                identity[1] < 0 or
                identity != (bc.get("stream"), bc.get("generation")) or
                identity != (home.get("stream_id"), home.get("connection_generation"))):
            raise ValueError("A/B stream or generation changed")
        if (isinstance(bc.get("generation"), bool) or
                isinstance(home.get("connection_generation"), bool)):
            raise ValueError("A/B stream or generation changed")
        if home.get("outcome") != "b_confirmed":
            raise ValueError("home_verification does not confirm B")
        revisions = (ac.get("revision"), bc.get("revision"))
        if any(isinstance(v, bool) or not isinstance(v, int) for v in revisions) or revisions[1] <= revisions[0]:
            raise ValueError("revision did not increase from A to B")
        stamps = (a_first, a_ns, b_ns, b_upper)
        if any(v < t0 or v > end for v in stamps):
            raise ValueError("Home timestamp outside run bounds")
        if not (a_first <= a_ns <= b_ns <= b_upper):
            raise ValueError("Home timestamps are not increasing")
        if _stamp(home.get("b_confirmed_published_ns"), "home verification B timestamp") != b_ns:
            raise ValueError("home verification B timestamp does not match observation")

        soak_fields = ("soak_started_ns", "soak_ends_at_ns", "soak_ended_ns")
        present = [key in result for key in soak_fields]
        legacy_soak = not any(present)
        if any(present) and not all(present):
            raise ValueError("post-B soak timing is incomplete")
        if not legacy_soak:
            soak_start, soak_scheduled_end, soak_end = (
                _stamp(result.get(key), key) for key in soak_fields)
            if (soak_start < b_upper or soak_scheduled_end < soak_start or
                    soak_end < soak_scheduled_end):
                raise ValueError("post-B soak did not run after B for its scheduled duration")
            if any(stamp > end for stamp in (soak_start, soak_scheduled_end, soak_end)):
                raise ValueError("post-B soak timestamp outside run bounds")

        frame_poll_s = result.get("first_frame_s")
        frame_poll = t0 + round(frame_poll_s * 1e9) if isinstance(frame_poll_s, (int, float)) and not isinstance(frame_poll_s, bool) else None
        frames = summary.get("frames", {})
        frame_encode = frames.get("first_fresh_frame_monotonic_ns") if isinstance(frames, dict) else None
        connected = summary.get("first_connected_observation_after_launch_s_bounds")
        connected_s = connected[0] if isinstance(connected, list) and connected else None
        connected_ns = t0 + round(connected_s * 1e9) if isinstance(connected_s, (int, float)) and not isinstance(connected_s, bool) else None
        if frame_encode is not None:
            frame_encode = _stamp(frame_encode, "collector first frame timestamp")
            if not t0 <= frame_encode <= end:
                raise ValueError("collector frame timestamp outside run bounds")
        for key, stamp in (("connected", connected_ns), ("frame_poll", frame_poll)):
            if stamp is not None and not t0 <= stamp <= end:
                raise ValueError(f"{key} timestamp outside run bounds")
        frame_encode_s = seconds(frame_encode, t0)
        row.update(connected=seconds(connected_ns, t0), frame_poll=seconds(frame_poll, t0),
                   frame_encode=frame_encode_s, A_first=seconds(a_first, t0),
                   A_confirmed=seconds(a_ns, t0), B_confirmed=seconds(b_ns, t0),
                   B_upper=seconds(b_upper, t0),
                   frame_to_A=seconds(a_ns, t0) - frame_encode_s if frame_encode_s is not None else "",
                   A_to_B=seconds(b_ns, t0) - seconds(a_ns, t0))
        row["valid"] = "yes"
        reasons = []
        if legacy_soak:
            reasons.append("legacy run: post-B soak timing unavailable")
        if a_ns - t0 > LIMIT_NS:
            reasons.append("A_confirmed exceeds 90 s")
        elif b_ns - t0 > LIMIT_NS:
            reasons.append("B_confirmed exceeds 90 s")
        row["reason"] = "; ".join(reasons)
    except (OSError, ValueError, TypeError, AttributeError) as error:
        row["reason"] = str(error)
    return row


def report(runs: list[Path], output=sys.stdout) -> None:
    writer = csv.DictWriter(output, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    for run in runs:
        for phase in PHASES:
            writer.writerow(phase_row(run, phase))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", nargs="+", type=Path, help="run output directories")
    args = parser.parse_args(argv)
    report(args.runs)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
