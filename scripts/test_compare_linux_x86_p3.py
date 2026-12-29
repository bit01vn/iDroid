# SPDX-License-Identifier: GPL-3.0-or-later
"""End-to-end tests for scripts/compare_linux_x86_p3.py."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts import compare_linux_x86_p3


def _write_boot_dir(
    boot_dir: Path,
    *,
    tb_size_mib: int,
    latencies: list[float],
    pss_values: list[float],
    frame_interval_count: int = 120,
    failures: int = 0,
) -> None:
    boot_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "cohort": "x86_64-linux-p3",
        "scenario": "springboard_idle",
        "guest": {
            "device": "iPhone14,7",
            "firmware_build": "24B156",
            "orientation": "portrait",
            "locale": "en_US",
        },
        "display": {
            "viewer": "sdl2",
            "resolution": "1170x2532",
            "encoder": "h264",
        },
        "control": {
            "transport": "hid",
            "gesture": "tap",
        },
        "runtime": {
            "tb_size_mib": tb_size_mib,
            "shared_tb": True,
            "aslr": True,
        },
    }
    (boot_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (boot_dir / "coverage.json").write_text(
        json.dumps({"frame_interval_count": frame_interval_count}),
        encoding="utf-8",
    )

    trial_lines = [json.dumps({"ok": True, "latency_ms": v}) for v in latencies]
    trial_lines.extend(json.dumps({"ok": False, "latency_ms": None}) for _ in range(failures))
    (boot_dir / "trials.jsonl").write_text("\n".join(trial_lines) + "\n", encoding="utf-8")

    sample_lines = [json.dumps({"pss_mib": p}) for p in pss_values]
    (boot_dir / "samples.jsonl").write_text("\n".join(sample_lines) + "\n", encoding="utf-8")


class TestCompareLinuxX86P3(unittest.TestCase):
    def test_load_boot_observation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            boot_dir = Path(tmp) / "boot_a"
            _write_boot_dir(
                boot_dir,
                tb_size_mib=128,
                latencies=[10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0, 90.0, 100.0],
                pss_values=[500.0, 510.0, 520.0],
                frame_interval_count=200,
                failures=1,
            )
            obs = compare_linux_x86_p3.load_boot_observation(boot_dir, "pair1", "A", "AB")
            self.assertEqual(obs.trial_count, 11)
            self.assertEqual(obs.failure_count, 1)
            self.assertEqual(obs.frame_interval_count, 200)
            self.assertEqual(obs.p50_ms, 50.0)
            self.assertEqual(obs.p95_ms, 100.0)
            self.assertEqual(obs.p99_ms, 100.0)
            self.assertEqual(obs.pss_mib, 510.0)

    def test_main_end_to_end_writes_json_and_markdown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pair_args: list[str] = []
            for idx, order in enumerate(("AB", "BA", "AB"), start=1):
                dir_a = root / f"p{idx}_a"
                dir_b = root / f"p{idx}_b"
                _write_boot_dir(
                    dir_a,
                    tb_size_mib=128,
                    latencies=[20.0, 22.0, 24.0, 26.0, 28.0],
                    pss_values=[600.0, 605.0],
                    frame_interval_count=150,
                )
                _write_boot_dir(
                    dir_b,
                    tb_size_mib=256,
                    latencies=[15.0, 16.0, 17.0, 18.0, 19.0],
                    pss_values=[580.0, 585.0],
                    frame_interval_count=150,
                )
                pair_args.extend(["--pair", f"pair{idx}:{dir_a}:{dir_b}:{order}"])

            out_json = root / "out" / "report.json"
            out_md = root / "out" / "report.md"
            rc = compare_linux_x86_p3.main(
                [
                    *pair_args,
                    "--independent-variable",
                    "runtime.tb_size_mib",
                    "--primary-metric",
                    "p95_ms",
                    "--out-json",
                    str(out_json),
                    "--out-md",
                    str(out_md),
                ]
            )
            self.assertIn(rc, (0, 1))
            self.assertTrue(out_json.exists())
            self.assertTrue(out_md.exists())

            payload = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual(payload["pair_count"], 3)
            self.assertEqual(payload["cohort"], "x86_64-linux-p3")
            md_text = out_md.read_text(encoding="utf-8")
            self.assertIn("# P3 Paired Boot Comparison", md_text)
            self.assertIn("runtime.tb_size_mib", md_text)


if __name__ == "__main__":
    unittest.main()
