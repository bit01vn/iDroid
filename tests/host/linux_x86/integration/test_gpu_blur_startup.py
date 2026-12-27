# SPDX-License-Identifier: GPL-3.0-or-later
"""Firmware-free checks of the actual GPU session command line."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


REPOSITORY = Path(__file__).resolve().parents[4]
BLUR_ENVIRONMENT = (
    "CA_DISABLE_COMPUTE_BLUR=1",
    "CA_DISABLE_BACKDROP_COMPUTE=1",
    "CA_DISABLE_COMPUTE_COPY_BASE_MIP=1",
    "CA_DISABLE_COMPUTE_DOWNSAMPLE_BLUR=1",
)


class GpuBlurStartupTest(unittest.TestCase):
    def launch_arguments(self, gpu):
        with tempfile.TemporaryDirectory(prefix="idroid-blur-startup-") as temporary:
            directory = Path(temporary)
            translator = directory / "translator"
            translator.write_text(
                '#!/bin/sh\n'
                '# SPDX-License-Identifier: GPL-3.0-or-later\n'
                'printf "%s\\n" "$@"\n'
            )
            translator.chmod(0o755)
            environment = dict(os.environ)
            for name in ("IDROID_GPU_SOCKET", "IDROID_SESSION_GPU_BUNDLE"):
                environment.pop(name, None)
            environment.update(
                IDROID_SESSION_TRANSLATOR=str(translator),
                IDROID_SESSION_IKERNEL="/bin/true",
                IDROID_SESSION_HELPER="/bin/true",
            )
            if gpu:
                environment["IDROID_GPU_SOCKET"] = str(directory / "gpu.sock")
            result = subprocess.run(
                ["sh", str(REPOSITORY / "scripts/idroid-x86"), "_session-run",
                 str(directory / "root"), str(directory / "scratch"), "0", "/sbin/launchd"],
                env=environment, capture_output=True, text=True, timeout=5,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            return result.stdout.splitlines()

    def test_gpu_startup_routes_blur_through_render_passes_for_all_guest_processes(self):
        arguments = self.launch_arguments(gpu=True)
        for value in BLUR_ENVIRONMENT:
            with self.subTest(environment=value):
                self.assertIn(value, arguments)
                self.assertEqual(arguments[arguments.index(value) - 1], "--system-env")
                self.assertEqual(arguments.count(value), 1)
        self.assertIn("--gpu", arguments)
        self.assertEqual(arguments[-1], "/sbin/launchd")

    def test_software_startup_keeps_its_existing_environment(self):
        arguments = self.launch_arguments(gpu=False)
        self.assertNotIn("--gpu", arguments)
        self.assertIn("CA_DISABLE_ASYNCHRONOUS=1", arguments)
        for value in BLUR_ENVIRONMENT:
            self.assertNotIn(value, arguments)

    def test_gpu_startup_preserves_shader_pipeline_and_renderbox_choices(self):
        arguments = self.launch_arguments(gpu=True)
        for value in ("RB_DISABLE_GPU=1", "CA_DISABLE_PRECOMPILED_PIPELINES=1",
                      "CA_DISABLE_COMPRESSED_CG_IMAGES=1", "CA_VIBRANT_CLAMP_LIMIT=1"):
            self.assertNotIn(value, arguments)


if __name__ == "__main__":
    unittest.main()
