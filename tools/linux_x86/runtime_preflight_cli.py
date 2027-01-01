#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later

"""CLI entrypoint for transactional runtime synchronization and preflight validation."""

import argparse
import json
import os
import sys
import time
from pathlib import Path

from tools.linux_x86.application.use_cases.sync_runtime_transaction_use_case import (
    SyncArtifactSpec,
    SyncRuntimeTransactionUseCase,
)
from tools.linux_x86.application.use_cases.validate_runtime_preflight_use_case import (
    ValidateRuntimePreflightUseCase,
)
from tools.linux_x86.infrastructure.adapters.filesystem_runtime_adapter import (
    FilesystemRuntimeAdapter,
)


def _default_qemu_source(repo_root: Path) -> Path:
    qemu_y = repo_root / "build/host-kernel-tools/qemu-native-o3-build/qemu-aarch64"
    if qemu_y.is_file():
        return qemu_y
    return repo_root / "build/host-kernel-tools/qemu-user-build/qemu-aarch64"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="runtime_preflight_cli")
    subparsers = parser.add_subparsers(dest="command", required=True)

    sync_parser = subparsers.add_parser("sync")
    sync_parser.add_argument("--repo-root", required=True)
    sync_parser.add_argument("--runtime-dir", required=True)
    sync_parser.add_argument("--qemu-source", default="")
    sync_parser.add_argument("--ikernel-source", default="")
    sync_parser.add_argument("--fwprep-source", default="")
    sync_parser.add_argument("--helper-source", default="")
    sync_parser.add_argument("--include-gpu", action="store_true")

    preflight_parser = subparsers.add_parser("preflight")
    preflight_parser.add_argument("--repo-root", required=True)
    preflight_parser.add_argument("--runtime-dir", required=True)
    preflight_parser.add_argument("--guest-root", default="")
    preflight_parser.add_argument("--manifest-out", default="")
    preflight_parser.add_argument("--auto-refresh-registry", action="store_true")

    args = parser.parse_args(argv)
    adapter = FilesystemRuntimeAdapter()

    if args.command == "sync":
        repo_root = Path(args.repo_root).resolve()
        runtime_dir = Path(args.runtime_dir).resolve()
        timestamp = time.strftime("%Y%m%d-%H%M%S")
        backup_dir = runtime_dir / "backups" / f"sync-{timestamp}"

        qemu_src = Path(args.qemu_source) if args.qemu_source else _default_qemu_source(repo_root)
        ikernel_src = Path(args.ikernel_source) if args.ikernel_source else (repo_root / "build/linux-arm64/ikernel")
        fwprep_src = Path(args.fwprep_source) if args.fwprep_source else (repo_root / "build/linux-x86_64/fwprep")
        helper_src = Path(args.helper_source) if args.helper_source else (repo_root / "build/native-exec-validation/exec-validation-helper")

        specs = [
            SyncArtifactSpec("qemu-aarch64", qemu_src, runtime_dir / "bin/qemu-aarch64"),
            SyncArtifactSpec("ikernel", ikernel_src, runtime_dir / "bin/ikernel"),
            SyncArtifactSpec("fwprep", fwprep_src, runtime_dir / "bin/fwprep"),
            SyncArtifactSpec("exec-validation-helper", helper_src, runtime_dir / "bin/exec-validation-helper"),
        ]
        preserved = {}
        gpu_host_dst = runtime_dir / "bin/gpu-host"
        gpu_lib_dst = runtime_dir / "lib/libreims_vgpu.so"
        if args.include_gpu:
            specs.extend([
                SyncArtifactSpec("gpu-host", repo_root / "build/linux-gpu/host/bin/gpu-host", gpu_host_dst),
                SyncArtifactSpec("reims-vgpu-compile", repo_root / "build/linux-gpu/host/bin/reims-vgpu-compile", runtime_dir / "bin/reims-vgpu-compile"),
                SyncArtifactSpec("libreims_vgpu.so", repo_root / "build/linux-gpu/host/lib/libreims_vgpu.so", gpu_lib_dst),
            ])
        else:
            if gpu_host_dst.is_file():
                preserved["gpu-host"] = gpu_host_dst
            if gpu_lib_dst.is_file():
                preserved["libreims_vgpu.so"] = gpu_lib_dst

        report = SyncRuntimeTransactionUseCase(adapter, adapter).execute(
            specs=specs,
            backup_dir=backup_dir,
            preserved_paths=preserved,
        )
        manifest_path = runtime_dir / "runtime-sync-manifest.json"
        manifest_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, indent=2))
        return 0

    if args.command == "preflight":
        repo_root = Path(args.repo_root).resolve()
        runtime_dir = Path(args.runtime_dir).resolve()
        guest_root = Path(args.guest_root).resolve() if args.guest_root else None
        use_case = ValidateRuntimePreflightUseCase(adapter, adapter, adapter)
        manifest = use_case.build_manifest(
            repo_root=repo_root,
            runtime_dir=runtime_dir,
            guest_root=guest_root,
            env=os.environ,
            auto_refresh_registry=args.auto_refresh_registry,
        )
        if args.manifest_out:
            out_path = Path(args.manifest_out)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(json.dumps(manifest.to_dict(), indent=2) + "\n", encoding="utf-8")
        if not manifest.overall_valid:
            for failure in manifest.failures:
                print(f"preflight failed: {failure}", file=sys.stderr)
            return 1
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
