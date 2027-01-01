# SPDX-License-Identifier: GPL-3.0-or-later

"""Domain models for Linux x86_64 runtime provenance, registry health, and preflight manifests."""

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class RuntimeComponentRecord:
    """Resolved runtime binary or bundle entry with cryptographic provenance."""

    name: str
    requested_path: str
    resolved_path: str
    sha256: str
    executable: bool
    provenance: str
    compatible: bool
    reason: str = ""


@dataclass(frozen=True)
class RegistryStatus:
    """Compatibility and integrity status of a guest root's IOKit registry."""

    root_path: str
    device_model: str
    version_stamp: str
    expected_stamp: str
    registry_bin_exists: bool
    has_unserved_display_pipe: bool
    valid: bool
    reason: str = ""


@dataclass(frozen=True)
class RuntimeManifest:
    """Complete preflight manifest emitted before guest startup."""

    components: dict[str, RuntimeComponentRecord]
    registry_status: RegistryStatus | None
    gpu_host_preserved: bool
    qemu_tb_foreground_mib: int
    qemu_tb_background_mib: int | None
    diagnostic_flags: dict[str, Any] = field(default_factory=dict)
    resource_envelope: dict[str, Any] = field(default_factory=dict)
    overall_valid: bool = True
    failures: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the manifest to a JSON-compatible dictionary."""
        return asdict(self)
