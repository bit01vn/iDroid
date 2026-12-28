# SPDX-License-Identifier: GPL-3.0-or-later
"""Installed panel completeness and atomic replacement, without firmware."""
import mmap
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))
from tools.linux_x86.panel_runtime import PanelRuntime


class PanelRuntimeTest(unittest.TestCase):
    def test_cli_installs_importable_viewer(self):
        with tempfile.TemporaryDirectory() as directory:
            environment = dict(os.environ, IDROID_QEMU_AARCH64='/bin/true',
                IDROID_IKERNEL='/bin/true', IDROID_EXEC_HELPER='/bin/true',
                IDROID_FWPREP='/bin/true', IDROID_X86_RUNTIME_DIR=directory)
            install = subprocess.run(['sh', str(ROOT / 'scripts/idroid-x86'), 'install-runtime',
                                      '--dir', directory], env=environment,
                                     capture_output=True, text=True, timeout=15)
            self.assertEqual(install.returncode, 0, install.stderr)
            result = subprocess.run([sys.executable, str(Path(directory) / 'bin/web-panel.py'), '--help'],
                                    cwd='/', capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_staged_panel_runs_from_an_unrelated_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            entrypoint, native = PanelRuntime().stage(ROOT, Path(directory))
            self.assertTrue((entrypoint.parent / 'idroid_web_panel/page.html').is_file())
            result = subprocess.run([sys.executable, str(entrypoint), '--help'],
                                    cwd='/', capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('--native-encoder', result.stdout)
            if (ROOT / 'build/panel-native/libidroid-panel-encoder.so').is_file():
                self.assertTrue(native.is_file())

    def test_network_cli_runs_without_imaging_dependencies(self):
        with tempfile.TemporaryDirectory() as directory:
            entrypoint, _ = PanelRuntime().stage(ROOT, Path(directory))
            result = subprocess.run([sys.executable, "-S", str(entrypoint.with_name("host-network.py")), "--help"],
                                    cwd="/", capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_stage_without_encoder_removes_old_library_but_preserves_mapping(self):
        with tempfile.TemporaryDirectory() as directory:
            repository = Path(directory) / "repository"
            shutil.copytree(ROOT / "docker", repository / "docker",
                            ignore=shutil.ignore_patterns("__pycache__"))
            source = repository / "build/panel-native/libidroid-panel-encoder.so"
            source.parent.mkdir(parents=True)
            source.write_bytes(b"old-library")
            runtime = Path(directory) / "runtime"
            _, native = PanelRuntime().stage(repository, runtime)
            with native.open("rb") as original, mmap.mmap(
                    original.fileno(), 0, access=mmap.ACCESS_READ) as mapping:
                source.unlink()
                _, installed = PanelRuntime().stage(repository, runtime)
                self.assertIsNone(installed)
                self.assertFalse(native.exists())
                self.assertEqual(mapping[:], b"old-library")
                PanelRuntime().stage(repository, runtime)

    def test_replace_does_not_truncate_mapped_library(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'source'
            destination = Path(directory) / 'destination'
            source.write_bytes(b'new-library')
            destination.write_bytes(b'old-library')
            with destination.open('rb') as original, mmap.mmap(original.fileno(), 0, access=mmap.ACCESS_READ) as mapping:
                PanelRuntime().install(source, destination)
                self.assertEqual(mapping[:], b'old-library')
                self.assertEqual(destination.read_bytes(), b'new-library')
                self.assertNotEqual(os.fstat(original.fileno()).st_ino, destination.stat().st_ino)


if __name__ == '__main__':
    unittest.main()
