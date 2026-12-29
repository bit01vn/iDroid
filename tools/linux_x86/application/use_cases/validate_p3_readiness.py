# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure readiness and paired-manifest validation for P3 boot runs."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any


_MANIFEST_SECTIONS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("guest", ("device", "firmware_build", "orientation", "locale")),
    ("display", ("viewer", "resolution", "encoder")),
    ("control", ("transport", "gesture")),
    ("runtime", ("tb_size_mib", "shared_tb", "aslr")),
)


@dataclass(frozen=True)
class ReadinessConfig:
    """Thresholds for P3 boot readiness validation."""

    min_stable_seconds: float = 30.0
    max_cpu_pct_spread: float = 15.0
    min_margin: float = 6.0


@dataclass(frozen=True)
class ReadinessResult:
    """Outcome of P3 readiness validation."""

    ready: bool
    reasons: tuple[str, ...]
    stable_duration_s: float
    cpu_spread_pct: float | None


def _check_scene(
    scene_winner: int | None,
    scene_margin: float | None,
    expected_scene: int,
    min_margin: float,
) -> list[str]:
    reasons: list[str] = []
    if scene_winner is None:
        reasons.append("scene_winner is missing")
    elif scene_winner != expected_scene:
        reasons.append(f"scene_winner {scene_winner} != expected_scene {expected_scene}")

    if scene_margin is None:
        reasons.append("scene_margin is missing")
    elif scene_margin < min_margin:
        reasons.append(f"scene_margin {scene_margin:.2f} < min_margin {min_margin:.2f}")
    return reasons


def _check_cpu_samples(
    cpu_samples: Sequence[tuple[float, float]],
    config: ReadinessConfig,
) -> tuple[float, float | None, list[str]]:
    if not cpu_samples:
        return 0.0, None, ["cpu_samples is empty"]

    timestamps = [t for t, _ in cpu_samples]
    cpu_values = [c for _, c in cpu_samples]
    stable_duration_s = max(0.0, max(timestamps) - min(timestamps))
    cpu_spread_pct = max(cpu_values) - min(cpu_values)

    reasons: list[str] = []
    if stable_duration_s < config.min_stable_seconds:
        reasons.append(
            f"stable_duration_s {stable_duration_s:.2f} < min_stable_seconds {config.min_stable_seconds:.2f}"
        )
    if cpu_spread_pct > config.max_cpu_pct_spread:
        reasons.append(
            f"cpu_spread_pct {cpu_spread_pct:.2f} > max_cpu_pct_spread {config.max_cpu_pct_spread:.2f}"
        )
    return stable_duration_s, cpu_spread_pct, reasons


def validate_readiness(
    cpu_samples: Sequence[tuple[float, float]],
    scene_winner: int | None,
    scene_margin: float | None,
    expected_scene: int,
    config: ReadinessConfig = ReadinessConfig(),
) -> ReadinessResult:
    """Validate that the guest reached the expected scene and CPU usage stabilized."""
    reasons = _check_scene(scene_winner, scene_margin, expected_scene, config.min_margin)
    stable_duration_s, cpu_spread_pct, cpu_reasons = _check_cpu_samples(cpu_samples, config)
    reasons.extend(cpu_reasons)
    return ReadinessResult(
        ready=len(reasons) == 0,
        reasons=tuple(reasons),
        stable_duration_s=stable_duration_s,
        cpu_spread_pct=cpu_spread_pct,
    )


def _is_allowed_difference(field_path: str, independent_variable: str) -> bool:
    leaf = field_path.rsplit(".", maxsplit=1)[-1]
    return field_path == independent_variable or leaf == independent_variable


def _compare_field(
    field_path: str,
    val_a: Any,
    val_b: Any,
    independent_variable: str,
    mismatches: list[str],
) -> None:
    if val_a != val_b and not _is_allowed_difference(field_path, independent_variable):
        mismatches.append(f"{field_path} mismatch: A={val_a!r} != B={val_b!r}")


def validate_paired_manifests(
    manifest_a: dict[str, Any],
    manifest_b: dict[str, Any],
    independent_variable: str,
) -> tuple[str, ...]:
    """Ensure paired manifests match on all invariants except independent_variable."""
    mismatches: list[str] = []
    _compare_field(
        "cohort",
        manifest_a.get("cohort"),
        manifest_b.get("cohort"),
        independent_variable,
        mismatches,
    )
    for section, fields in _MANIFEST_SECTIONS:
        sec_a = manifest_a.get(section) or {}
        sec_b = manifest_b.get(section) or {}
        for field in fields:
            _compare_field(
                f"{section}.{field}",
                sec_a.get(field),
                sec_b.get(field),
                independent_variable,
                mismatches,
            )
    return tuple(mismatches)
