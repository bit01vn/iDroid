# SPDX-License-Identifier: GPL-3.0-or-later

"""Filesystem adapter implementing hashing, registry inspection/refresh, and atomic transactions."""

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from tools.linux_x86.domain.ports.runtime_ports import (
    ArtifactHasherPort,
    AtomicFileTransactionPort,
    RegistryInspectorPort,
    RegistryRefresherPort,
)
from tools.linux_x86.domain.runtime_manifest import RegistryStatus

UNSERVED_DISPLAY_PIPE_MARKER = b"ext-display-subsystem"
_MODEL_PATTERN = re.compile(rb"(iPad\d+,\d+|iPhone\d+,\d+|Mac\w*\d+,\d+|Watch\d+,\d+|AppleTV\d+,\d+|HomeAccessory\d+,\d+|RealityDevice\d+,\d+)")


class FilesystemRuntimeAdapter(
    ArtifactHasherPort,
    RegistryInspectorPort,
    RegistryRefresherPort,
    AtomicFileTransactionPort,
):
    """Concrete POSIX filesystem implementation for runtime preflight and sync ports."""

    def sha256_file(self, path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            while True:
                chunk = handle.read(1024 * 1024)
                if not chunk:
                    break
                digest.update(chunk)
        return digest.hexdigest()

    def inspect_registry(self, guest_root: Path) -> RegistryStatus:
        cache_dir = guest_root / "System/Library/Caches/idroid"
        stamp_path = cache_dir / "registry.version"
        bin_path = cache_dir / "registry.bin"
        tree_path = cache_dir / "DeviceTree"

        stamp = stamp_path.read_text(encoding="utf-8", errors="replace") if stamp_path.is_file() else ""
        model = self._detect_device_model(tree_path)
        expected_stamp = self._expected_stamp_for_model(model)
        bin_exists = bin_path.is_file() and bin_path.stat().st_size > 0
        unserved_pipe = self._contains_marker(bin_path, UNSERVED_DISPLAY_PIPE_MARKER) if bin_exists else False

        reasons: list[str] = []
        if not bin_exists:
            reasons.append("registry.bin is missing or empty")
        if not stamp:
            reasons.append("registry.version is missing or empty")
        if expected_stamp and stamp and stamp != expected_stamp:
            reasons.append(f"registry stamp {stamp.strip()!r} != expected {expected_stamp.strip()!r} for {model}")
        if unserved_pipe:
            reasons.append("registry.bin contains unserved display pipe (ext-display-subsystem)")

        return RegistryStatus(
            root_path=str(guest_root),
            device_model=model,
            version_stamp=stamp,
            expected_stamp=expected_stamp,
            registry_bin_exists=bin_exists,
            has_unserved_display_pipe=unserved_pipe,
            valid=len(reasons) == 0,
            reason="; ".join(reasons),
        )

    def refresh_registry(
        self,
        guest_root: Path,
        fwprep_path: Path,
        backup_dir: Path | None = None,
    ) -> tuple[int, str]:
        cache_dir = guest_root / "System/Library/Caches/idroid"
        tracked = [cache_dir / "registry.version", cache_dir / "registry.bin"]
        backups: list[tuple[Path | None, Path]] = []
        if backup_dir is not None:
            backup_dir.mkdir(parents=True, exist_ok=True)
            for item in tracked:
                backups.append((self.backup_file(item, backup_dir), item))

        completed = subprocess.run(
            [str(fwprep_path), "registry", "-root", str(guest_root)],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=120,
            check=False,
        )
        output = (completed.stdout + completed.stderr).decode("utf-8", errors="replace")
        if completed.returncode != 0 and backups:
            for backup_path, destination in reversed(backups):
                self.restore_backup(backup_path, destination)
        return completed.returncode, output

    def backup_file(self, target: Path, backup_dir: Path) -> Path | None:
        if not target.exists():
            return None
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup_path = backup_dir / target.name
        shutil.copy2(target, backup_path)
        return backup_path

    def ensure_disk_space(self, target_dir: Path, required_bytes: int) -> None:
        probe = target_dir
        while not probe.exists() and probe != probe.parent:
            probe = probe.parent
        usage = shutil.disk_usage(probe)
        if usage.free < required_bytes:
            raise RuntimeError(
                f"insufficient disk space in {probe}: need {required_bytes} bytes, have {usage.free}"
            )

    def atomic_install(self, source: Path, destination: Path, mode: int = 0o755) -> None:
        destination.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=f".{destination.name}.", dir=str(destination.parent))
        tmp_path = Path(tmp_name)
        try:
            with source.open("rb") as src_handle, os.fdopen(fd, "wb") as dst_handle:
                shutil.copyfileobj(src_handle, dst_handle, length=1024 * 1024)
                dst_handle.flush()
                os.fsync(dst_handle.fileno())
            os.chmod(tmp_path, mode)
            os.replace(tmp_path, destination)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise

    def restore_backup(self, backup_path: Path | None, destination: Path) -> None:
        if backup_path is None:
            destination.unlink(missing_ok=True)
            return
        if backup_path.exists():
            self.atomic_install(backup_path, destination, mode=backup_path.stat().st_mode & 0o777)

    @staticmethod
    def _detect_device_model(tree_path: Path) -> str:
        if not tree_path.is_file():
            return "unknown"
        data = tree_path.read_bytes()
        match = _MODEL_PATTERN.search(data)
        if match:
            return match.group(1).decode("ascii", errors="replace")
        return "unknown"

    @staticmethod
    def _expected_stamp_for_model(model: str) -> str:
        # Only enforce iPad stamp where fwprep's pad-13 fix is required; other models
        # remain governed by fwprep's own stampFor() without hardcoding pad-13.
        if model.startswith("iPad"):
            return "pad-13\n"
        if model.startswith("Mac"):
            return "mac-13\n"
        if model == "HomeAccessory17,1":
            return "homeview-3\n"
        if model == "AppleTV14,1":
            return "tv-3\n"
        return ""

    @staticmethod
    def _contains_marker(path: Path, marker: bytes) -> bool:
        overlap = b""
        with path.open("rb") as handle:
            while True:
                chunk = handle.read(256 * 1024)
                if not chunk:
                    return False
                window = overlap + chunk
                if marker in window:
                    return True
                overlap = window[-(len(marker) - 1):]
