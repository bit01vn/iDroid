# SPDX-License-Identifier: GPL-3.0-or-later
"""Immutable domain value object describing the selected Linux Vulkan ICD."""

from __future__ import annotations

from dataclasses import dataclass

VALID_DRIVER_KINDS: frozenset[str] = frozenset(
    {
        "explicit",
        "nvidia",
        "hardware",
        "software_fallback",
        "system_default",
    }
)


@dataclass(frozen=True)
class VulkanIcdSelectionResult:
    """Represents the resolved Vulkan ICD manifest path and driver classification."""

    manifest_path: str | None
    driver_kind: str
    is_hardware_accelerated: bool

    def __post_init__(self) -> None:
        if self.driver_kind not in VALID_DRIVER_KINDS:
            raise ValueError(
                f"Unsupported Vulkan driver_kind: {self.driver_kind!r}"
            )
        if self.driver_kind == "system_default":
            if self.manifest_path is not None:
                raise ValueError(
                    "system_default selection must not specify a manifest_path"
                )
        else:
            if not self.manifest_path or not self.manifest_path.strip():
                raise ValueError(
                    f"{self.driver_kind} selection requires a non-empty manifest_path"
                )
        if self.driver_kind == "software_fallback" and self.is_hardware_accelerated:
            raise ValueError(
                "software_fallback selection cannot be marked hardware accelerated"
            )
        if self.driver_kind in ("nvidia", "hardware") and not self.is_hardware_accelerated:
            raise ValueError(
                f"{self.driver_kind} selection must be marked hardware accelerated"
            )
