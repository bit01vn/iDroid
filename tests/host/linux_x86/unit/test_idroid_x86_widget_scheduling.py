# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for Phase P3b widget scheduling defaults in scripts/idroid-x86."""

from pathlib import Path
import re
import unittest

REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
IDROID_X86_SCRIPT = REPOSITORY_ROOT / "scripts" / "idroid-x86"


class TestIdroidX86WidgetScheduling(unittest.TestCase):
    """Verify _session-run scheduling defaults do not throttle widgets."""

    @classmethod
    def setUpClass(cls) -> None:
        script_text = IDROID_X86_SCRIPT.read_text(encoding="utf-8")
        match = re.search(
            r"_session-run\)(.*?)^\s*;;",
            script_text,
            flags=re.MULTILINE | re.DOTALL,
        )
        if not match:
            raise AssertionError("Could not locate _session-run block in scripts/idroid-x86")
        cls.session_run_block = match.group(1)

    def test_chronod_not_in_default_e_cores(self) -> None:
        match = re.search(r'E_CORES="\$\{IDROID_E_CORES:-([^}]*)\}"', self.session_run_block)
        self.assertIsNotNone(match, "Could not find default IDROID_E_CORES assignment")
        e_cores = [entry.strip() for entry in match.group(1).split(",") if entry.strip()]
        self.assertNotIn("chronod", e_cores)

    def test_e_cores_widgets_flag_not_passed(self) -> None:
        self.assertNotIn("--e-cores-widgets", self.session_run_block)

    def test_other_scheduling_flags_preserved(self) -> None:
        self.assertIn("--home-cores", self.session_run_block)
        self.assertIn("--p-cores-apps", self.session_run_block)
        self.assertIn("--launch-readahead-ms", self.session_run_block)


if __name__ == "__main__":
    unittest.main()
