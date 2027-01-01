# SPDX-License-Identifier: GPL-3.0-or-later

"""Transactional runtime binary synchronization use case with backup and atomic rollback."""

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from tools.linux_x86.domain.ports.runtime_ports import (
    ArtifactHasherPort,
    AtomicFileTransactionPort,
)


@dataclass(frozen=True)
class SyncArtifactSpec:
    """One runtime artifact to synchronize from source to destination."""

    name: str
    source: Path
    destination: Path
    mode: int = 0o755


class SyncRuntimeTransactionUseCase:
    """Atomically synchronizes runtime binaries with backup, hash verification, and rollback."""

    def __init__(
        self,
        hasher: ArtifactHasherPort,
        transaction_port: AtomicFileTransactionPort,
    ) -> None:
        self._hasher = hasher
        self._tx = transaction_port

    def execute(
        self,
        specs: list[SyncArtifactSpec],
        backup_dir: Path,
        preserved_paths: Mapping[str, Path] | None = None,
    ) -> dict[str, Any]:
        """Synchronize specs atomically; roll back all modified destinations on any failure."""
        if not specs:
            raise ValueError("specs must not be empty")

        source_digests: dict[str, str] = {}
        pending: list[SyncArtifactSpec] = []
        total_bytes = 0

        for spec in specs:
            if not spec.source.is_file():
                raise RuntimeError(f"missing source binary for {spec.name}: {spec.source}")
            if not os.access(spec.source, os.X_OK):
                raise RuntimeError(f"source binary is not executable for {spec.name}: {spec.source}")
            src_hash = self._hasher.sha256_file(spec.source)
            source_digests[spec.name] = src_hash
            if spec.destination.is_file() and os.access(spec.destination, os.X_OK):
                dst_hash = self._hasher.sha256_file(spec.destination)
                if dst_hash == src_hash:
                    continue
            pending.append(spec)
            total_bytes += spec.source.stat().st_size

        preserved_hashes: dict[str, str] = {}
        for name, path in (preserved_paths or {}).items():
            if path.is_file():
                preserved_hashes[name] = self._hasher.sha256_file(path)

        if not pending:
            return {
                "synchronized": True,
                "already_synchronized": True,
                "updated": [],
                "preserved": preserved_hashes,
                "digests": source_digests,
                "backup_dir": str(backup_dir),
            }

        for spec in pending:
            self._tx.ensure_disk_space(spec.destination.parent, total_bytes)

        backups: list[tuple[Path | None, Path]] = []
        try:
            for spec in pending:
                backup_path = self._tx.backup_file(spec.destination, backup_dir)
                backups.append((backup_path, spec.destination))
                self._tx.atomic_install(spec.source, spec.destination, mode=spec.mode)
                if not spec.destination.is_file() or not os.access(spec.destination, os.X_OK):
                    raise RuntimeError(f"installed destination not executable: {spec.destination}")
                actual_hash = self._hasher.sha256_file(spec.destination)
                if actual_hash != source_digests[spec.name]:
                    raise RuntimeError(
                        f"post-deploy hash mismatch for {spec.name}: "
                        f"expected {source_digests[spec.name]}, got {actual_hash}"
                    )
        except Exception:
            for backup_path, destination in reversed(backups):
                self._tx.restore_backup(backup_path, destination)
            raise

        return {
            "synchronized": True,
            "already_synchronized": False,
            "updated": [spec.name for spec in pending],
            "preserved": preserved_hashes,
            "digests": source_digests,
            "backup_dir": str(backup_dir),
        }
