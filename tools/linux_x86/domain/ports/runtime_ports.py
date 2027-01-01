# SPDX-License-Identifier: GPL-3.0-or-later

"""Narrow domain ports for runtime artifact hashing, registry lifecycle, and atomic file sync."""

from abc import ABC, abstractmethod
from pathlib import Path

from tools.linux_x86.domain.runtime_manifest import RegistryStatus


class ArtifactHasherPort(ABC):
    """Computes cryptographic digests for individual runtime artifacts."""

    @abstractmethod
    def sha256_file(self, path: Path) -> str:
        """Return lowercase hex SHA-256 of a single file."""


class RegistryInspectorPort(ABC):
    """Inspects a guest root's registry files without mutating them."""

    @abstractmethod
    def inspect_registry(self, guest_root: Path) -> RegistryStatus:
        """Return the current RegistryStatus for guest_root."""


class RegistryRefresherPort(ABC):
    """Refreshes a guest root's registry via the fwprep single source of truth."""

    @abstractmethod
    def refresh_registry(self, guest_root: Path, fwprep_path: Path, backup_dir: Path | None = None) -> tuple[int, str]:
        """Run fwprep registry refresh, optionally backing up first, returning (exit_code, output)."""


class AtomicFileTransactionPort(ABC):
    """Provides atomic file backup, staging, replacement, and rollback."""

    @abstractmethod
    def backup_file(self, target: Path, backup_dir: Path) -> Path | None:
        """Copy target into backup_dir if target exists, returning backup path or None."""

    @abstractmethod
    def ensure_disk_space(self, target_dir: Path, required_bytes: int) -> None:
        """Raise RuntimeError if target_dir lacks required_bytes of free space."""

    @abstractmethod
    def atomic_install(self, source: Path, destination: Path, mode: int = 0o755) -> None:
        """Stage source on destination's filesystem, chmod, and atomically replace destination."""

    @abstractmethod
    def restore_backup(self, backup_path: Path | None, destination: Path) -> None:
        """Restore destination from backup_path, or remove destination if backup_path is None."""
