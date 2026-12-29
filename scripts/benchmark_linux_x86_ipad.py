#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Measure live iPadOS transitions, app launch latency, and sampled host resource usage (not input-to-glass latency)."""
import argparse
from dataclasses import asdict
import io
import json
import math
import os
from pathlib import Path
import subprocess
import time
import urllib.request
from PIL import Image
from process_identity import classify_role_transitions, snapshot_roles
from scene_recognition import ScenarioSpec, frame_diff_rms
import measure_panel_swipes as swipe_probe


def api_get_json(base_url: str, path: str) -> dict:
    with urllib.request.urlopen(f"{base_url}{path}", timeout=5) as resp:
        return json.loads(resp.read().decode("utf-8"))


def api_get_frame(base_url: str) -> tuple[bytes, Image.Image]:
    with urllib.request.urlopen(f"{base_url}/frame.jpg", timeout=5) as resp:
        raw = resp.read()
    img = Image.open(io.BytesIO(raw)).convert("RGB")
    return raw, img


def api_post(base_url: str, path: str, payload: dict) -> None:
    req = urllib.request.Request(
        f"{base_url}{path}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=8) as resp:
        if resp.status not in (200, 204):
            raise RuntimeError(f"{path} returned HTTP {resp.status}")


def api_tap(base_url: str, x: float, y: float) -> None:
    api_post(base_url, "/api/touch", {"phase": 0, "x": x, "y": y})
    time.sleep(0.05)
    api_post(base_url, "/api/touch", {"phase": 2, "x": x, "y": y})


def measure_transition(base_url: str, action_fn, window_s: float = 4.0) -> dict:
    _, baseline = api_get_frame(base_url)
    start_status = api_get_json(base_url, "/api/status")
    start_frames = start_status.get("frames", 0)
    t0 = time.monotonic()
    action_fn()
    action_elapsed_ms = (time.monotonic() - t0) * 1000.0

    first_change_ms = None
    last_change_ms = None
    prev_img = baseline
    cur = baseline
    samples = 0
    changed_samples = 0
    deadline = t0 + window_s
    while time.monotonic() < deadline:
        _, cur = api_get_frame(base_url)
        now_ms = (time.monotonic() - t0) * 1000.0
        samples += 1
        if frame_diff_rms(cur, baseline) > 3.0 and first_change_ms is None:
            first_change_ms = now_ms
        if frame_diff_rms(cur, prev_img) > 1.5:
            last_change_ms = now_ms
            changed_samples += 1
            prev_img = cur
        time.sleep(0.025)

    end_status = api_get_json(base_url, "/api/status")
    end_frames = end_status.get("frames", 0)
    return {
        "first_change_ms": round(first_change_ms, 1) if first_change_ms is not None else None,
        "last_observed_change_ms": round(last_change_ms, 1) if last_change_ms is not None else None,
        "action_elapsed_ms": round(action_elapsed_ms, 1),
        "destination_verified": False,
        "measurement_kind": "server_jpeg_observation_after_blocking_action",
        "server_frames_delta": end_frames - start_frames,
        "polled_samples": samples,
        "changed_samples": changed_samples,
        "final_diff_from_start": round(frame_diff_rms(cur, baseline), 2),
    }


def collect_process_resources(state_dir: Path) -> dict:
    pids = []
    proc_names = {}
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        pid = int(entry)
        try:
            cmdline = Path(f"/proc/{pid}/cmdline").read_bytes()
            if b"ikernel" in cmdline or b"gpu-host" in cmdline or b"web-panel.py" in cmdline or b"host-network.py" in cmdline or b"host-audio.py" in cmdline:
                comm = Path(f"/proc/{pid}/comm").read_text().strip()
                pids.append(pid)
                proc_names[pid] = comm
        except OSError:
            continue

    totals = {"pss_kb": 0, "rss_kb": 0, "shared_clean_kb": 0, "shared_dirty_kb": 0, "swap_pss_kb": 0, "threads": 0}
    by_role = {"qemu_guest_pss_kb": 0, "gpu_host_pss_kb": 0, "panel_bridge_pss_kb": 0}
    shared_tb_mapped_procs = 0

    for pid in pids:
        try:
            smaps = Path(f"/proc/{pid}/smaps_rollup").read_text()
            vals = {}
            for line in smaps.splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    vals[k.strip()] = int(v.strip().split()[0])
            pss = vals.get("Pss", 0)
            totals["pss_kb"] += pss
            totals["rss_kb"] += vals.get("Rss", 0)
            totals["shared_clean_kb"] += vals.get("Shared_Clean", 0)
            totals["shared_dirty_kb"] += vals.get("Shared_Dirty", 0)
            totals["swap_pss_kb"] += vals.get("SwapPss", 0)

            status = Path(f"/proc/{pid}/status").read_text()
            for line in status.splitlines():
                if line.startswith("Threads:"):
                    totals["threads"] += int(line.split(":", 1)[1].strip())
                    break

            name = proc_names[pid]
            if "gpu-host" in name:
                by_role["gpu_host_pss_kb"] += pss
            elif "python3" in name:
                by_role["panel_bridge_pss_kb"] += pss
            else:
                by_role["qemu_guest_pss_kb"] += pss

            maps = Path(f"/proc/{pid}/maps").read_text()
            if "shared_tb.pool" in maps:
                shared_tb_mapped_procs += 1
        except OSError:
            continue

    gpu_vram_mib = None
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-compute-apps=pid,used_gpu_memory", "--format=csv,noheader,nounits"],
            text=True,
            timeout=3,
        )
        vram = 0
        for line in out.splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) == 2 and parts[0].isdigit() and int(parts[0]) in pids:
                vram += int(parts[1])
        gpu_vram_mib = vram
    except Exception:
        pass

    try:
        state = json.loads((state_dir / "session.json").read_text())
        pool_path = Path(state.get("shared_tb_store", state_dir / "shared_tb.pool"))
        pool_bytes = pool_path.stat().st_size
    except (OSError, ValueError, TypeError):
        pool_bytes = None

    return {
        "process_count": len(pids),
        "thread_count": totals["threads"],
        "total_pss_mib": round(totals["pss_kb"] / 1024.0, 1),
        "total_rss_mib": round(totals["rss_kb"] / 1024.0, 1),
        "shared_clean_mib": round(totals["shared_clean_kb"] / 1024.0, 1),
        "shared_dirty_mib": round(totals["shared_dirty_kb"] / 1024.0, 1),
        "swap_pss_mib": round(totals["swap_pss_kb"] / 1024.0, 1),
        "qemu_guest_pss_mib": round(by_role["qemu_guest_pss_kb"] / 1024.0, 1),
        "gpu_host_pss_mib": round(by_role["gpu_host_pss_kb"] / 1024.0, 1),
        "panel_bridge_pss_mib": round(by_role["panel_bridge_pss_kb"] / 1024.0, 1),
        "gpu_vram_mib": gpu_vram_mib,
        "shared_tb_pool_mib": round(pool_bytes / (1024.0 * 1024.0), 1) if pool_bytes is not None else None,
        "shared_tb_mapped_procs": shared_tb_mapped_procs,
    }


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    idx = min(len(s) - 1, max(0, math.ceil((p / 100.0) * len(s)) - 1))
    return round(s[idx], 1)


def summarize_swipes(swipes: list[dict]) -> dict:
    firsts = [s["first_change_ms"] for s in swipes if s["first_change_ms"] is not None]
    settles = [s["last_observed_change_ms"] for s in swipes if s["last_observed_change_ms"] is not None]
    deltas = [s["server_frames_delta"] for s in swipes]
    return {
        "count": len(swipes),
        "changed_count": len(firsts),
        "no_change_count": len(swipes) - len(firsts),
        "destination_verified_count": sum(bool(s.get("destination_verified")) for s in swipes),
        "percentiles_condition": "only samples with observed changes; not successful transitions",
        "first_change_p50_ms": percentile(firsts, 50),
        "first_change_p95_ms": percentile(firsts, 95),
        "last_change_p50_ms": percentile(settles, 50),
        "last_change_p95_ms": percentile(settles, 95),
        "avg_server_frames_delta": round(sum(deltas) / len(deltas), 2) if deltas else 0.0,
    }


def default_p1c_scenarios() -> list[ScenarioSpec]:
    """Return default P1c scenario specifications with normalized coordinates."""
    return [
        ScenarioSpec(
            name="home_ab",
            start_scene="home_page1",
            target_scene="home_page2",
            action_kind="swipe",
            action_payload={"x1": 0.80, "y1": 0.50, "x2": 0.20, "y2": 0.50, "duration_ms": 200},
        ),
        ScenarioSpec(
            name="home_ba",
            start_scene="home_page2",
            target_scene="home_page1",
            action_kind="swipe",
            action_payload={"x1": 0.20, "y1": 0.50, "x2": 0.80, "y2": 0.50, "duration_ms": 200},
        ),
        ScenarioSpec(
            name="settings_scroll",
            start_scene="settings_top",
            target_scene="settings_scrolled",
            action_kind="swipe",
            action_payload={
                "x1": 0.50,
                "y1": 0.75,
                "x2": 0.50,
                "y2": 0.25,
                "duration_ms": 250,
                "unavailable_reason": "no verified settings reference images",
            },
            crop_box=(0.25, 0.15, 0.95, 0.85),
        ),
        ScenarioSpec(
            name="files_recents",
            start_scene="files_browse",
            target_scene="files_recents",
            action_kind="tap",
            action_payload={
                "x": 0.12,
                "y": 0.22,
                "unavailable_reason": "no verified files reference images",
            },
            crop_box=(0.20, 0.15, 0.95, 0.85),
        ),
        ScenarioSpec(
            name="switcher_toggle",
            start_scene="home_page1",
            target_scene="app_switcher",
            action_kind="swipe",
            action_payload={
                "x1": 0.50,
                "y1": 0.98,
                "x2": 0.50,
                "y2": 0.55,
                "duration_ms": 300,
                "unavailable_reason": "no verified switcher reference images",
            },
            crop_box=(0.10, 0.20, 0.90, 0.80),
        ),
    ]


def _find_role_pids(proc_root: Path = Path("/proc")) -> dict[str, int | None]:
    """Discover PIDs for key iDroid host roles under proc_root."""
    roles: dict[str, int | None] = {"ikernel": None, "gpu_host": None, "panel_bridge": None}
    try:
        entries = os.listdir(proc_root)
    except OSError:
        return roles
    for entry in entries:
        if not entry.isdigit():
            continue
        pid = int(entry)
        try:
            cmdline = (proc_root / entry / "cmdline").read_bytes()
        except OSError:
            continue
        if b"ikernel" in cmdline and roles["ikernel"] is None:
            roles["ikernel"] = pid
        elif b"gpu-host" in cmdline and roles["gpu_host"] is None:
            roles["gpu_host"] = pid
        elif b"web-panel.py" in cmdline and roles["panel_bridge"] is None:
            roles["panel_bridge"] = pid
    return roles


def main(process_snapshotter=snapshot_roles):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--panel-url", default="http://127.0.0.1:8080")
    parser.add_argument("--state-dir", type=Path, default=Path("/tmp/idroid-x86-session"))
    parser.add_argument("--swipes", type=int, default=6)
    parser.add_argument("--reference-page1", type=Path, required=True)
    parser.add_argument("--reference-page2", type=Path, required=True)
    parser.add_argument("--reference-locale", default="unknown")
    parser.add_argument("--reference-layout", default="unknown")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not 1 <= args.swipes <= 100:
        parser.error('swipes must be between 1 and 100')
    try:
        references, dimensions, metadata = swipe_probe.load_references(
            (args.reference_page1, args.reference_page2), args.reference_locale, args.reference_layout)
    except ValueError as error:
        parser.error(str(error))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    journal = args.output.with_suffix(args.output.suffix + '.trials.jsonl')
    # Keep each attempt on disk before the probe can dispatch the next action.
    role_pids = _find_role_pids()
    identity_before = process_snapshotter(role_pids)
    with swipe_probe.open_journal(journal) as file:
        write = swipe_probe.journal_writer(file)
        resources_idle = collect_process_resources(args.state_dir)
        result = swipe_probe.run(args.panel_url.rstrip('/'), references, dimensions, args.swipes,
                                 record_attempt=lambda attempt: write(
                                     {'record_type': 'terminal', 'schema_version': 4, 'reference_set': metadata, **attempt}),
                                 record_intent=lambda intent: write(
                                     {'record_type': 'armed', 'schema_version': 4, 'reference_set': metadata, **intent}))
        resources_active = collect_process_resources(args.state_dir)
    identity_after = process_snapshotter(role_pids)
    process_transition = classify_role_transitions(identity_before, identity_after)
    swipes = result['swipes']
    report = {
        'schema_version': 4, 'reference_set': metadata, 'trial_journal': str(journal),
        'open_settings_app': None,
        'settings_unavailable_reason': 'no verified reference or interactivity probe',
        'process_identity_before': {role: asdict(ident) for role, ident in identity_before.items()},
        'process_identity_after': {role: asdict(ident) for role, ident in identity_after.items()},
        'process_transition': process_transition,
        'swipes': swipes, 'swipes_summary': {
            'count': len(swipes), 'confirmed_scene_count': sum(x['outcome'] == 'confirmed' for x in swipes),
            'interactive_verified_count': 0,
            'measurement_kind': 'server_jpeg_observation_concurrent_with_input',
        },
        'frames': result['frames'], 'metrics_errors': result['metrics_errors'],
        'metrics_available': result['metrics_available'], 'metrics_coverage': result['metrics_coverage'],
        'resources_idle': resources_idle, 'resources_active': resources_active,
    }
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    if len(swipes) != args.swipes or any(x['outcome'] != 'confirmed' for x in swipes):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
