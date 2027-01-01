# SPDX-License-Identifier: GPL-3.0-or-later

"""Use case for validating runtime provenance, registry compatibility, and emitting startup manifests."""

import os
from pathlib import Path
from typing import Mapping

from tools.linux_x86.domain.ports.runtime_ports import (
    ArtifactHasherPort,
    RegistryInspectorPort,
    RegistryRefresherPort,
)
from tools.linux_x86.domain.runtime_manifest import (
    RegistryStatus,
    RuntimeComponentRecord,
    RuntimeManifest,
)


class ValidateRuntimePreflightUseCase:
    """Validates runtime binaries and guest registry state before launching a guest session."""

    def __init__(
        self,
        hasher: ArtifactHasherPort,
        registry_inspector: RegistryInspectorPort,
        registry_refresher: RegistryRefresherPort,
    ) -> None:
        self._hasher = hasher
        self._registry_inspector = registry_inspector
        self._registry_refresher = registry_refresher

    def inspect_registry(self, guest_root: Path) -> RegistryStatus:
        """Inspect registry status for guest_root without modifying it."""
        return self._registry_inspector.inspect_registry(guest_root)

    def validate_and_refresh_registry(
        self,
        guest_root: Path,
        fwprep_path: Path,
        auto_refresh: bool = False,
        backup_dir: Path | None = None,
    ) -> RegistryStatus:
        """Validate registry and optionally refresh it via fwprep with post-refresh verification."""
        status = self._registry_inspector.inspect_registry(guest_root)
        if status.valid:
            return status
        if not auto_refresh:
            raise RuntimeError(f"stale or invalid registry at {guest_root}: {status.reason}")
        if not fwprep_path.is_file() or not os.access(fwprep_path, os.X_OK):
            raise RuntimeError(f"fwprep executable missing or not executable: {fwprep_path}")

        exit_code, output = self._registry_refresher.refresh_registry(
            guest_root=guest_root,
            fwprep_path=fwprep_path,
            backup_dir=backup_dir,
        )
        if exit_code != 0:
            raise RuntimeError(f"fwprep registry refresh failed (exit {exit_code}): {output.strip()}")

        after = self._registry_inspector.inspect_registry(guest_root)
        if not after.valid:
            raise RuntimeError(
                f"stale registry after fwprep exit 0 (model={after.device_model!r}, "
                f"stamp={after.version_stamp.strip()!r}, unserved_display_pipe={after.has_unserved_display_pipe}): "
                f"{after.reason}"
            )
        return after

    def build_manifest(
        self,
        repo_root: Path,
        runtime_dir: Path,
        guest_root: Path | None,
        env: Mapping[str, str],
        expected_build_paths: Mapping[str, Path] | None = None,
        require_installed_sync: bool = False,
        auto_refresh_registry: bool = False,
        backup_dir: Path | None = None,
    ) -> RuntimeManifest:
        """Resolve all runtime components, verify compatibility, and build a RuntimeManifest."""
        failures: list[str] = []
        components: dict[str, RuntimeComponentRecord] = {}

        resolved_specs = self._resolve_component_specs(repo_root, runtime_dir, env)
        for name, (requested, resolved, provenance, required) in resolved_specs.items():
            record = self._inspect_component(
                name=name,
                requested=requested,
                resolved=resolved,
                provenance=provenance,
                required=required,
                expected_build=(expected_build_paths or {}).get(name),
                require_installed_sync=require_installed_sync,
            )
            components[name] = record
            if not record.compatible:
                failures.append(f"{name}: {record.reason}")

        registry_status: RegistryStatus | None = None
        if guest_root is not None:
            fwprep_path = Path(components["fwprep"].resolved_path) if "fwprep" in components else Path()
            try:
                registry_status = self.validate_and_refresh_registry(
                    guest_root=guest_root,
                    fwprep_path=fwprep_path,
                    auto_refresh=auto_refresh_registry,
                    backup_dir=backup_dir,
                )
            except RuntimeError as exc:
                registry_status = self._registry_inspector.inspect_registry(guest_root)
                failures.append(f"registry: {exc}")

        fg_tb = self._parse_int(env.get("QEMU_TB_SIZE"), default=64)
        bg_tb_raw = env.get("IDROID_QEMU_BG_TB_MIB")
        bg_tb = self._parse_int(bg_tb_raw, default=None) if bg_tb_raw else None

        gpu_host_rec = components.get("gpu-host")
        gpu_host_preserved = bool(gpu_host_rec and str(runtime_dir) in gpu_host_rec.resolved_path)

        return RuntimeManifest(
            components=components,
            registry_status=registry_status,
            gpu_host_preserved=gpu_host_preserved,
            qemu_tb_foreground_mib=fg_tb,
            qemu_tb_background_mib=bg_tb,
            diagnostic_flags={
                "trace_timeline": env.get("IDROID_SESSION_TRACE_TIMELINE") == "1",
                "syscall_profile": env.get("IDROID_IKERNEL_SYSCALL_PROFILE") == "1",
                "diag_args": env.get("IDROID_SESSION_IKERNEL_DIAG_ARGS", ""),
            },
            resource_envelope={
                "qemu_tb_foreground_mib": fg_tb,
                "qemu_tb_background_mib": bg_tb,
            },
            overall_valid=len(failures) == 0,
            failures=failures,
        )

    def _resolve_component_specs(
        self,
        repo_root: Path,
        runtime_dir: Path,
        env: Mapping[str, str],
    ) -> dict[str, tuple[Path, Path, str, bool]]:
        ikernel_req = Path(
            env.get("IDROID_SESSION_IKERNEL")
            or env.get("IDROID_IKERNEL")
            or str(repo_root / "build/linux-arm64/ikernel")
        )
        translator_req = Path(
            env.get("IDROID_SESSION_TRANSLATOR")
            or env.get("IDROID_QEMU_AARCH64")
            or str(repo_root / "build/host-kernel-tools/qemu-user-build/qemu-aarch64")
        )
        helper_req = Path(
            env.get("IDROID_SESSION_HELPER")
            or env.get("IDROID_EXEC_HELPER")
            or str(repo_root / "build/native-exec-validation/exec-validation-helper")
        )
        fwprep_req = Path(
            env.get("IDROID_FWPREP")
            or str(repo_root / "build/linux-x86_64/fwprep")
        )
        gpu_host_req = Path(
            env.get("IDROID_SESSION_GPU_HOST")
            or env.get("IDROID_GPU_HOST")
            or str(runtime_dir / "bin/gpu-host")
        )
        return {
            "ikernel": (ikernel_req, ikernel_req, self._label_provenance(ikernel_req, env, ("IDROID_SESSION_IKERNEL", "IDROID_IKERNEL"), runtime_dir), True),
            "qemu-aarch64": (translator_req, translator_req, self._label_provenance(translator_req, env, ("IDROID_SESSION_TRANSLATOR", "IDROID_QEMU_AARCH64"), runtime_dir), True),
            "exec-validation-helper": (helper_req, helper_req, self._label_provenance(helper_req, env, ("IDROID_SESSION_HELPER", "IDROID_EXEC_HELPER"), runtime_dir), True),
            "fwprep": (fwprep_req, fwprep_req, self._label_provenance(fwprep_req, env, ("IDROID_FWPREP",), runtime_dir), True),
            "gpu-host": (gpu_host_req, gpu_host_req, self._label_provenance(gpu_host_req, env, ("IDROID_SESSION_GPU_HOST", "IDROID_GPU_HOST"), runtime_dir), False),
        }

    def _inspect_component(
        self,
        name: str,
        requested: Path,
        resolved: Path,
        provenance: str,
        required: bool,
        expected_build: Path | None,
        require_installed_sync: bool,
    ) -> RuntimeComponentRecord:
        if not resolved.exists():
            return RuntimeComponentRecord(
                name=name,
                requested_path=str(requested),
                resolved_path=str(resolved),
                sha256="",
                executable=False,
                provenance=provenance,
                compatible=not required,
                reason=f"missing component at {resolved}" if required else "optional component absent",
            )
        is_exec = os.access(resolved, os.X_OK)
        if not is_exec:
            return RuntimeComponentRecord(
                name=name,
                requested_path=str(requested),
                resolved_path=str(resolved),
                sha256="",
                executable=False,
                provenance=provenance,
                compatible=False,
                reason=f"component is not executable: {resolved}",
            )
        digest = self._hasher.sha256_file(resolved)
        if require_installed_sync and expected_build is not None and expected_build.is_file():
            expected_digest = self._hasher.sha256_file(expected_build)
            if digest != expected_digest:
                return RuntimeComponentRecord(
                    name=name,
                    requested_path=str(requested),
                    resolved_path=str(resolved),
                    sha256=digest,
                    executable=True,
                    provenance=provenance,
                    compatible=False,
                    reason=(
                        f"stale {name}: resolved sha256 {digest[:12]} differs from "
                        f"build {expected_build} ({expected_digest[:12]})"
                    ),
                )
        return RuntimeComponentRecord(
            name=name,
            requested_path=str(requested),
            resolved_path=str(resolved),
            sha256=digest,
            executable=True,
            provenance=provenance,
            compatible=True,
        )

    @staticmethod
    def _label_provenance(path: Path, env: Mapping[str, str], keys: tuple[str, ...], runtime_dir: Path) -> str:
        for key in keys:
            if env.get(key):
                return f"env:{key}"
        if str(path).startswith(str(runtime_dir)):
            return "installed-runtime"
        return "workspace-build"

    @staticmethod
    def _parse_int(raw: str | None, default: int | None) -> int | None:
        if raw is None or raw == "":
            return default
        try:
            return int(raw)
        except ValueError:
            return default
