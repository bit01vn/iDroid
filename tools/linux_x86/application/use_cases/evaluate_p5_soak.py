# SPDX-License-Identifier: GPL-3.0-or-later
"""P5 soak-test evaluator and rollback-rehearsal plan builder."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Sequence


@dataclass(frozen=True)
class SoakSample:
    """Single point-in-time resource and health sample during a P5 soak run."""

    elapsed_s: float
    total_pss_mib: float
    total_threads: int
    total_fds: int
    panel_connected: bool
    audio_glitches: int = 0
    visual_defects: int = 0


@dataclass(frozen=True)
class SoakConfig:
    """Thresholds for evaluating a P5 soak run."""

    min_duration_s: float = 1800.0
    max_pss_growth_pct: float = 5.0
    max_thread_growth: int = 20
    max_fd_growth: int = 64


@dataclass(frozen=True)
class SoakReport:
    """Structured outcome of evaluating a sequence of soak samples."""

    passed: bool
    duration_s: float
    sample_count: int
    pss_baseline_mib: float | None
    pss_final_mib: float | None
    pss_growth_pct: float | None
    thread_delta: int | None
    fd_delta: int | None
    disconnect_count: int
    audiovisual_defects: int
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class RollbackPlan:
    """Structured rollback plan for reverting an experimental P5 change."""

    control_head: str
    control_manifest_path: str
    experiment_flag: str
    restore_commands: tuple[str, ...]
    smoke_trials: int = 10


def _compute_pss_growth_pct(baseline_mib: float, final_mib: float) -> float | None:
    """Return percentage PSS growth from baseline to final, or None if undefined."""
    if baseline_mib > 0.0:
        return ((final_mib - baseline_mib) / baseline_mib) * 100.0
    if final_mib == 0.0:
        return 0.0
    return None


def evaluate_soak(
    samples: Sequence[SoakSample],
    config: SoakConfig = SoakConfig(),
) -> SoakReport:
    """Evaluate soak samples against memory, thread, FD, and stability thresholds."""
    if not samples:
        return SoakReport(
            passed=False,
            duration_s=0.0,
            sample_count=0,
            pss_baseline_mib=None,
            pss_final_mib=None,
            pss_growth_pct=None,
            thread_delta=None,
            fd_delta=None,
            disconnect_count=0,
            audiovisual_defects=0,
            reasons=("no soak samples collected",),
        )

    first = samples[0]
    last = samples[-1]
    duration_s = max(0.0, last.elapsed_s - first.elapsed_s)
    pss_baseline = first.total_pss_mib
    pss_final = last.total_pss_mib
    pss_growth_pct = _compute_pss_growth_pct(pss_baseline, pss_final)
    thread_delta = last.total_threads - first.total_threads
    fd_delta = last.total_fds - first.total_fds
    disconnect_count = sum(1 for sample in samples if not sample.panel_connected)
    audiovisual_defects = sum(
        sample.audio_glitches + sample.visual_defects for sample in samples
    )

    reasons: list[str] = []
    if duration_s < config.min_duration_s:
        reasons.append(
            f"duration {duration_s:.1f}s < min {config.min_duration_s:.1f}s"
        )
    if pss_growth_pct is None or pss_growth_pct > config.max_pss_growth_pct:
        growth_str = "undefined" if pss_growth_pct is None else f"{pss_growth_pct:.2f}%"
        reasons.append(
            f"PSS growth {growth_str} > max {config.max_pss_growth_pct:.2f}%"
        )
    if thread_delta > config.max_thread_growth:
        reasons.append(
            f"thread delta {thread_delta} > max {config.max_thread_growth}"
        )
    if fd_delta > config.max_fd_growth:
        reasons.append(f"FD delta {fd_delta} > max {config.max_fd_growth}")
    if audiovisual_defects != 0:
        reasons.append(f"audiovisual defects {audiovisual_defects} != 0")
    if not last.panel_connected:
        reasons.append("panel disconnected at end of soak")

    return SoakReport(
        passed=not reasons,
        duration_s=duration_s,
        sample_count=len(samples),
        pss_baseline_mib=pss_baseline,
        pss_final_mib=pss_final,
        pss_growth_pct=pss_growth_pct,
        thread_delta=thread_delta,
        fd_delta=fd_delta,
        disconnect_count=disconnect_count,
        audiovisual_defects=audiovisual_defects,
        reasons=tuple(reasons),
    )


def build_rollback_plan(
    control_manifest: dict[str, Any],
    experiment_flag: str,
    reason: str,
) -> dict[str, Any]:
    """Build a structured rollback record from a control manifest."""
    control_head = str(control_manifest.get("git_head", "unknown"))
    manifest_path = str(
        control_manifest.get("manifest_path", "control_manifest.json")
    )
    restore_commands = (
        f"git checkout {control_head}",
        f"unset {experiment_flag}",
        "scripts/build.sh",
    )
    plan = RollbackPlan(
        control_head=control_head,
        control_manifest_path=manifest_path,
        experiment_flag=experiment_flag,
        restore_commands=restore_commands,
        smoke_trials=10,
    )
    record = asdict(plan)
    record["control_qemu_sha256"] = control_manifest.get("qemu_sha256", "")
    record["control_ikernel_sha256"] = control_manifest.get("ikernel_sha256", "")
    record["reason"] = reason
    return record
