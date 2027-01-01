#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later

import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _make_executable(path: Path, content: bytes = b"#!/bin/sh\nexit 0\n") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    path.chmod(0o755)
    return path


def _make_synthetic_root(base: Path, model: str = "iPad14,1", stamp: str = "pad-13\n",
                         registry_bytes: bytes = b"synthetic-registry-ok",
                         include_tree: bool = True, include_bin: bool = True) -> Path:
    cache_dir = base / "System/Library/Caches/idroid"
    cache_dir.mkdir(parents=True, exist_ok=True)
    if stamp is not None:
        (cache_dir / "registry.version").write_text(stamp, encoding="utf-8")
    if include_bin:
        (cache_dir / "registry.bin").write_bytes(registry_bytes)
    if include_tree:
        # Minimal synthetic DeviceTree containing model string for model detection.
        (cache_dir / "DeviceTree").write_bytes(b"DT\x00model\x00" + model.encode("utf-8") + b"\x00")
    return base


class RuntimePreflightAndSyncTests(unittest.TestCase):
    def test_stale_fwprep_exit_zero_leaves_unserved_display_pipe_rejected(self):
        from tools.linux_x86.application.use_cases.validate_runtime_preflight_use_case import (
            ValidateRuntimePreflightUseCase,
        )
        from tools.linux_x86.infrastructure.adapters.filesystem_runtime_adapter import (
            FilesystemRuntimeAdapter,
        )

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            root = _make_synthetic_root(
                tmp_path / "guest_root",
                model="iPad14,1",
                stamp="pad-12\n",
                registry_bytes=b"hdr\x00ext-display-subsystem\x00tail",
            )
            stale_fwprep = _make_executable(tmp_path / "fwprep", b"#!/bin/sh\nexit 0\n")
            adapter = FilesystemRuntimeAdapter()
            use_case = ValidateRuntimePreflightUseCase(adapter, adapter, adapter)

            with self.assertRaisesRegex(RuntimeError, "unserved display pipe|stale"):
                use_case.validate_and_refresh_registry(
                    guest_root=root,
                    fwprep_path=stale_fwprep,
                    auto_refresh=True,
                )

    def test_wrong_registry_stamp_detected_and_refreshed_with_backup(self):
        from tools.linux_x86.application.use_cases.validate_runtime_preflight_use_case import (
            ValidateRuntimePreflightUseCase,
        )
        from tools.linux_x86.infrastructure.adapters.filesystem_runtime_adapter import (
            FilesystemRuntimeAdapter,
        )

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            root = _make_synthetic_root(
                tmp_path / "guest_root",
                model="iPad14,1",
                stamp="pad-12\n",
                registry_bytes=b"hdr\x00ext-display-subsystem\x00tail",
            )
            good_fwprep = _make_executable(
                tmp_path / "fwprep",
                (
                    "#!/bin/sh\n"
                    "root=''\n"
                    "while [ $# -gt 0 ]; do\n"
                    "  if [ \"$1\" = \"-root\" ]; then root=\"$2\"; shift 2; else shift; fi\n"
                    "done\n"
                    "printf 'pad-13\\n' > \"$root/System/Library/Caches/idroid/registry.version\"\n"
                    "printf 'clean-ipad-registry' > \"$root/System/Library/Caches/idroid/registry.bin\"\n"
                ).encode("utf-8"),
            )
            adapter = FilesystemRuntimeAdapter()
            use_case = ValidateRuntimePreflightUseCase(adapter, adapter, adapter)
            status = use_case.validate_and_refresh_registry(
                guest_root=root,
                fwprep_path=good_fwprep,
                auto_refresh=True,
                backup_dir=tmp_path / "backup",
            )
            self.assertTrue(status.valid)
            self.assertEqual(status.version_stamp, "pad-13\n")
            self.assertFalse(status.has_unserved_display_pipe)
            self.assertTrue((tmp_path / "backup/registry.version").exists())

    def test_missing_registry_bin_fails_clearly(self):
        from tools.linux_x86.application.use_cases.validate_runtime_preflight_use_case import (
            ValidateRuntimePreflightUseCase,
        )
        from tools.linux_x86.infrastructure.adapters.filesystem_runtime_adapter import (
            FilesystemRuntimeAdapter,
        )

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            root = _make_synthetic_root(tmp_path / "guest_root", include_bin=False)
            adapter = FilesystemRuntimeAdapter()
            use_case = ValidateRuntimePreflightUseCase(adapter, adapter, adapter)
            status = use_case.inspect_registry(root)
            self.assertFalse(status.valid)
            self.assertIn("missing", status.reason)

    def test_noop_registry_refresh_when_already_valid_and_non_ipad_not_hardcoded(self):
        from tools.linux_x86.application.use_cases.validate_runtime_preflight_use_case import (
            ValidateRuntimePreflightUseCase,
        )
        from tools.linux_x86.infrastructure.adapters.filesystem_runtime_adapter import (
            FilesystemRuntimeAdapter,
        )

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            root = _make_synthetic_root(
                tmp_path / "iphone_root",
                model="iPhone14,7",
                stamp="22\n",
                registry_bytes=b"clean-iphone-registry",
            )
            # fwprep should not even be invoked when stamp matches and no unserved pipe exists
            failing_fwprep = _make_executable(tmp_path / "fwprep", b"#!/bin/sh\nexit 99\n")
            adapter = FilesystemRuntimeAdapter()
            use_case = ValidateRuntimePreflightUseCase(adapter, adapter, adapter)
            status = use_case.validate_and_refresh_registry(
                guest_root=root,
                fwprep_path=failing_fwprep,
                auto_refresh=True,
            )
            self.assertTrue(status.valid)
            self.assertEqual(status.version_stamp, "22\n")

    def test_sync_missing_source_binary_fails_instead_of_skipping(self):
        from tools.linux_x86.application.use_cases.sync_runtime_transaction_use_case import (
            SyncArtifactSpec,
            SyncRuntimeTransactionUseCase,
        )
        from tools.linux_x86.infrastructure.adapters.filesystem_runtime_adapter import (
            FilesystemRuntimeAdapter,
        )

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            runtime_dir = tmp_path / "runtime"
            old_ikernel = _make_executable(runtime_dir / "bin/ikernel", b"old-ikernel")
            adapter = FilesystemRuntimeAdapter()
            use_case = SyncRuntimeTransactionUseCase(adapter, adapter)

            with self.assertRaisesRegex(RuntimeError, "missing source"):
                use_case.execute(
                    specs=[
                        SyncArtifactSpec(
                            name="ikernel",
                            source=tmp_path / "does-not-exist/ikernel",
                            destination=old_ikernel,
                        )
                    ],
                    backup_dir=tmp_path / "backup",
                )
            self.assertEqual(old_ikernel.read_bytes(), b"old-ikernel")

    def test_sync_preserves_gpu_host_and_verifies_hashes_with_rollback(self):
        from tools.linux_x86.application.use_cases.sync_runtime_transaction_use_case import (
            SyncArtifactSpec,
            SyncRuntimeTransactionUseCase,
        )
        from tools.linux_x86.infrastructure.adapters.filesystem_runtime_adapter import (
            FilesystemRuntimeAdapter,
        )

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            runtime_dir = tmp_path / "runtime"
            dst_ikernel = _make_executable(runtime_dir / "bin/ikernel", b"old-ikernel")
            dst_fwprep = _make_executable(runtime_dir / "bin/fwprep", b"old-fwprep")
            dst_gpu = _make_executable(runtime_dir / "bin/gpu-host", b"known-good-gpu-host")
            src_ikernel = _make_executable(tmp_path / "build/ikernel", b"new-ikernel")
            src_fwprep = _make_executable(tmp_path / "build/fwprep", b"new-fwprep")

            adapter = FilesystemRuntimeAdapter()
            use_case = SyncRuntimeTransactionUseCase(adapter, adapter)
            report = use_case.execute(
                specs=[
                    SyncArtifactSpec("ikernel", src_ikernel, dst_ikernel),
                    SyncArtifactSpec("fwprep", src_fwprep, dst_fwprep),
                ],
                backup_dir=tmp_path / "backup",
                preserved_paths={"gpu-host": dst_gpu},
            )
            self.assertTrue(report["synchronized"])
            self.assertEqual(dst_ikernel.read_bytes(), b"new-ikernel")
            self.assertEqual(dst_fwprep.read_bytes(), b"new-fwprep")
            self.assertEqual(dst_gpu.read_bytes(), b"known-good-gpu-host")

            # Already synchronized -> no-op
            report_noop = use_case.execute(
                specs=[
                    SyncArtifactSpec("ikernel", src_ikernel, dst_ikernel),
                    SyncArtifactSpec("fwprep", src_fwprep, dst_fwprep),
                ],
                backup_dir=tmp_path / "backup2",
                preserved_paths={"gpu-host": dst_gpu},
            )
            self.assertTrue(report_noop["already_synchronized"])

    def test_sync_transaction_rollback_on_hash_verification_failure(self):
        from tools.linux_x86.application.use_cases.sync_runtime_transaction_use_case import (
            SyncArtifactSpec,
            SyncRuntimeTransactionUseCase,
        )
        from tools.linux_x86.infrastructure.adapters.filesystem_runtime_adapter import (
            FilesystemRuntimeAdapter,
        )

        class BadVerifyAdapter(FilesystemRuntimeAdapter):
            def __init__(self):
                self.calls = 0

            def sha256_file(self, path: Path) -> str:
                self.calls += 1
                if path.name == "fwprep" and "runtime" in str(path):
                    return "0" * 64
                return super().sha256_file(path)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            runtime_dir = tmp_path / "runtime"
            dst_ikernel = _make_executable(runtime_dir / "bin/ikernel", b"old-ikernel")
            dst_fwprep = _make_executable(runtime_dir / "bin/fwprep", b"old-fwprep")
            src_ikernel = _make_executable(tmp_path / "build/ikernel", b"new-ikernel")
            src_fwprep = _make_executable(tmp_path / "build/fwprep", b"new-fwprep")

            adapter = BadVerifyAdapter()
            use_case = SyncRuntimeTransactionUseCase(adapter, adapter)
            with self.assertRaisesRegex(RuntimeError, "hash mismatch"):
                use_case.execute(
                    specs=[
                        SyncArtifactSpec("ikernel", src_ikernel, dst_ikernel),
                        SyncArtifactSpec("fwprep", src_fwprep, dst_fwprep),
                    ],
                    backup_dir=tmp_path / "backup",
                )
            # Both files must be rolled back to old content
            self.assertEqual(dst_ikernel.read_bytes(), b"old-ikernel")
            self.assertEqual(dst_fwprep.read_bytes(), b"old-fwprep")

    def test_override_precedence_and_stale_installed_ikernel_rejected(self):
        from tools.linux_x86.application.use_cases.validate_runtime_preflight_use_case import (
            ValidateRuntimePreflightUseCase,
        )
        from tools.linux_x86.infrastructure.adapters.filesystem_runtime_adapter import (
            FilesystemRuntimeAdapter,
        )

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            build_ikernel = _make_executable(tmp_path / "build/linux-arm64/ikernel", b"good-ikernel")
            runtime_ikernel = _make_executable(tmp_path / "runtime/bin/ikernel", b"stale-ikernel")
            override_ikernel = _make_executable(tmp_path / "override/ikernel", b"override-ikernel")
            fwprep = _make_executable(tmp_path / "build/linux-x86_64/fwprep", b"good-fwprep")
            qemu = _make_executable(tmp_path / "build/qemu-aarch64", b"good-qemu")
            helper = _make_executable(tmp_path / "build/helper", b"good-helper")
            gpu_host = _make_executable(tmp_path / "runtime/bin/gpu-host", b"good-gpu-host")
            guest_root = _make_synthetic_root(tmp_path / "guest_root")

            adapter = FilesystemRuntimeAdapter()
            use_case = ValidateRuntimePreflightUseCase(adapter, adapter, adapter)

            # Explicit IDROID_SESSION_IKERNEL override wins
            manifest = use_case.build_manifest(
                repo_root=tmp_path,
                runtime_dir=tmp_path / "runtime",
                guest_root=guest_root,
                env={
                    "IDROID_SESSION_IKERNEL": str(override_ikernel),
                    "IDROID_SESSION_TRANSLATOR": str(qemu),
                    "IDROID_SESSION_HELPER": str(helper),
                    "IDROID_SESSION_GPU_HOST": str(gpu_host),
                    "IDROID_FWPREP": str(fwprep),
                },
                require_installed_sync=False,
            )
            self.assertTrue(manifest.overall_valid)
            self.assertEqual(manifest.components["ikernel"].resolved_path, str(override_ikernel))

            # Stale installed ikernel vs build ikernel fails when require_installed_sync=True
            manifest_stale = use_case.build_manifest(
                repo_root=tmp_path,
                runtime_dir=tmp_path / "runtime",
                guest_root=guest_root,
                env={
                    "IDROID_SESSION_IKERNEL": str(runtime_ikernel),
                    "IDROID_SESSION_TRANSLATOR": str(qemu),
                    "IDROID_SESSION_HELPER": str(helper),
                    "IDROID_SESSION_GPU_HOST": str(gpu_host),
                    "IDROID_FWPREP": str(fwprep),
                },
                expected_build_paths={"ikernel": build_ikernel},
                require_installed_sync=True,
            )
            self.assertFalse(manifest_stale.overall_valid)
            self.assertTrue(any("ikernel" in f for f in manifest_stale.failures))


if __name__ == "__main__":
    unittest.main()
