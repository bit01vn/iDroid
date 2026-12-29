#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Measure live iPadOS transitions, app launch latency, and exact host resource usage."""
import argparse
import io
import json
import os
from pathlib import Path
import subprocess
import time
import urllib.request
from PIL import Image, ImageChops, ImageStat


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


def frame_diff_rms(a: Image.Image, b: Image.Image) -> float:
    # Crop out top status bar (clock) to avoid false diffs from minute ticks.
    w, h = a.size
    box = (0, int(h * 0.05), w, h)
    diff = ImageChops.difference(a.crop(box), b.crop(box))
    rms = ImageStat.Stat(diff).rms
    return sum(rms) / len(rms)


def measure_transition(base_url: str, action_fn, window_s: float = 4.0) -> dict:
    _, baseline = api_get_frame(base_url)
    start_status = api_get_json(base_url, "/api/status")
    start_frames = start_status.get("frames", 0)
    t0 = time.monotonic()
    action_fn()

    first_change_ms = None
    last_change_ms = None
    prev_img = baseline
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
        time.sleep(0.05)

    end_status = api_get_json(base_url, "/api/status")
    end_frames = end_status.get("frames", 0)
    return {
        "first_change_ms": round(first_change_ms, 1) if first_change_ms is not None else None,
        "settle_ms": round(last_change_ms, 1) if last_change_ms is not None else None,
        "server_frames_delta": end_frames - start_frames,
        "polled_samples": samples,
        "changed_samples": changed_samples,
        "final_diff_from_start": round(frame_diff_rms(prev_img, baseline), 2),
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

    pool_path = state_dir / "shared_tb.pool"
    pool_bytes = pool_path.stat().st_size if pool_path.exists() else 0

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
        "shared_tb_pool_mib": round(pool_bytes / (1024.0 * 1024.0), 1),
        "shared_tb_mapped_procs": shared_tb_mapped_procs,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--panel-url", default="http://127.0.0.1:8080")
    parser.add_argument("--state-dir", type=Path, default=Path("/tmp/idroid-x86-session"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    base = args.panel_url.rstrip("/")
    resources_idle = collect_process_resources(args.state_dir)

    swipe_left = measure_transition(
        base,
        lambda: api_post(base, "/api/swipe", {"x0": 0.82, "y0": 0.81, "x1": 0.18, "y1": 0.81, "duration": 0.45}),
        window_s=3.0,
    )
    swipe_right = measure_transition(
        base,
        lambda: api_post(base, "/api/swipe", {"x0": 0.18, "y0": 0.81, "x1": 0.82, "y1": 0.81, "duration": 0.45}),
        window_s=3.0,
    )
    # Tap Settings ("Cài đặt") at (0.59, 0.75) on iPad Home
    open_settings = measure_transition(
        base,
        lambda: api_tap(base, 0.59, 0.75),
        window_s=5.0,
    )
    resources_active = collect_process_resources(args.state_dir)

    report = {
        "swipe_left_home": swipe_left,
        "swipe_right_home": swipe_right,
        "open_settings_app": open_settings,
        "resources_idle": resources_idle,
        "resources_active": resources_active,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
