# SPDX-License-Identifier: GPL-3.0-or-later
"""CLI runner for P3 paired AB/BA boot comparison and readiness manifest validation."""

from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import math
from pathlib import Path
import statistics
import sys
from typing import Any, Sequence

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from tools.linux_x86.application.use_cases.compare_paired_boot_runs import (
    BootRunObservation,
    ComparePairedBootRuns,
    PairedComparisonReport,
)
from tools.linux_x86.application.use_cases.validate_p3_readiness import (
    validate_paired_manifests,
)


def _nearest_rank(sorted_values: list[float], percentile: float) -> float | None:
    if not sorted_values:
        return None
    rank = math.ceil((percentile / 100.0) * len(sorted_values))
    idx = max(0, min(len(sorted_values) - 1, rank - 1))
    return float(sorted_values[idx])


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    records: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped:
            records.append(json.loads(stripped))
    return records


def load_manifest(boot_dir: Path) -> dict[str, Any]:
    """Load manifest.json from a boot directory."""
    manifest_path = boot_dir / "manifest.json"
    return json.loads(manifest_path.read_text(encoding="utf-8"))


def load_boot_observation(
    boot_dir: Path,
    boot_pair_id: str,
    variant: str,
    order: str,
) -> BootRunObservation:
    """Load and aggregate one boot directory into a BootRunObservation."""
    manifest = load_manifest(boot_dir)
    trials = _read_jsonl(boot_dir / "trials.jsonl")
    samples = _read_jsonl(boot_dir / "samples.jsonl")

    coverage_path = boot_dir / "coverage.json"
    coverage = json.loads(coverage_path.read_text(encoding="utf-8")) if coverage_path.exists() else {}

    trial_count = len(trials)
    failure_count = 0
    latencies: list[float] = []
    for trial in trials:
        failed = (
            trial.get("ok") is False
            or trial.get("failed") is True
            or trial.get("status") == "failed"
        )
        if failed:
            failure_count += 1
            continue
        latency = trial.get("latency_ms", trial.get("duration_ms"))
        if latency is not None:
            latencies.append(float(latency))

    latencies.sort()
    pss_values = [float(s["pss_mib"]) for s in samples if s.get("pss_mib") is not None]
    pss_mib = float(statistics.median(pss_values)) if pss_values else None

    return BootRunObservation(
        boot_pair_id=boot_pair_id,
        variant=variant,
        order=order,
        cohort=str(manifest.get("cohort", "unknown")),
        scenario=str(manifest.get("scenario", "unknown")),
        trial_count=trial_count,
        failure_count=failure_count,
        frame_interval_count=int(coverage.get("frame_interval_count", 0)),
        p50_ms=_nearest_rank(latencies, 50.0),
        p95_ms=_nearest_rank(latencies, 95.0),
        p99_ms=_nearest_rank(latencies, 99.0),
        pss_mib=pss_mib,
    )


def _fmt_num(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.3f}"


def render_markdown_report(
    report: PairedComparisonReport,
    independent_variable: str,
    primary_metric: str,
) -> str:
    """Render a PairedComparisonReport as a Markdown summary."""
    lines = [
        "# P3 Paired Boot Comparison",
        "",
        f"- **Cohort**: `{report.cohort}`",
        f"- **Scenario**: `{report.scenario}`",
        f"- **Independent variable**: `{independent_variable}`",
        f"- **Primary metric**: `{primary_metric}`",
        f"- **Pairs**: {report.pair_count}",
        f"- **Gate passed**: `{report.gate_passed}`",
        "",
        "| Metric | A Median | B Median | Delta (B-A) | % Change | 95% CI | Pairs |",
        "| --- | ---: | ---: | ---: | ---: | --- | ---: |",
    ]
    for m in report.metrics:
        ci = (
            f"[{_fmt_num(m.ci95_low)}, {_fmt_num(m.ci95_high)}]"
            if m.ci95_low is not None and m.ci95_high is not None
            else "n/a"
        )
        lines.append(
            f"| `{m.metric}` | {_fmt_num(m.a_median)} | {_fmt_num(m.b_median)} | "
            f"{_fmt_num(m.delta_median)} | {_fmt_num(m.pct_change)} | {ci} | {m.paired_count} |"
        )
    if report.gate_reasons:
        lines.extend(["", "## Gate Reasons", ""])
        for reason in report.gate_reasons:
            lines.append(f"- {reason}")
    return "\n".join(lines) + "\n"


def _parse_pair_spec(spec: str) -> tuple[str, Path, Path, str]:
    parts = spec.split(":")
    if len(parts) != 4:
        raise ValueError(f"Invalid --pair spec {spec!r}; expected PAIR_ID:DIR_A:DIR_B:ORDER")
    pair_id, dir_a, dir_b, order = parts
    if order not in ("AB", "BA"):
        raise ValueError(f"Invalid order {order!r} in --pair {spec!r}; expected AB or BA")
    return pair_id, Path(dir_a), Path(dir_b), order


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Compare paired P3 AB/BA boot runs.")
    parser.add_argument(
        "--pair",
        action="append",
        required=True,
        help="Paired boot spec PAIR_ID:DIR_A:DIR_B:ORDER (ORDER in AB/BA).",
    )
    parser.add_argument("--independent-variable", required=True)
    parser.add_argument("--primary-metric", default="p95_ms")
    parser.add_argument("--out-json", type=Path, required=True)
    parser.add_argument("--out-md", type=Path, required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run paired manifest validation, AB/BA comparison, and report generation."""
    args = _build_parser().parse_args(list(argv) if argv is not None else None)
    observations: list[BootRunObservation] = []

    for spec in args.pair:
        pair_id, dir_a, dir_b, order = _parse_pair_spec(spec)
        manifest_a = load_manifest(dir_a)
        manifest_b = load_manifest(dir_b)
        mismatches = validate_paired_manifests(manifest_a, manifest_b, args.independent_variable)
        if mismatches:
            raise ValueError(f"Pair {pair_id} manifest mismatch: {'; '.join(mismatches)}")
        observations.append(load_boot_observation(dir_a, pair_id, "A", order))
        observations.append(load_boot_observation(dir_b, pair_id, "B", order))

    report = ComparePairedBootRuns().execute(observations, primary_metric=args.primary_metric)

    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(asdict(report), indent=2) + "\n", encoding="utf-8")

    args.out_md.parent.mkdir(parents=True, exist_ok=True)
    args.out_md.write_text(
        render_markdown_report(report, args.independent_variable, args.primary_metric),
        encoding="utf-8",
    )
    return 0 if report.gate_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
