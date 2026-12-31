# SPDX-License-Identifier: GPL-3.0-or-later
"""Panel runtime stages browser assets together with the Python package."""
from pathlib import Path
import tempfile
import unittest

from tools.linux_x86.panel_runtime import PanelRuntime


class PanelRuntimeTest(unittest.TestCase):
    def test_stages_boot60_javascript_asset(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            package = root / "repo/docker/idroid_web_panel"
            package.mkdir(parents=True)
            (root / "repo/docker/web-panel.py").write_text("panel\n")
            (root / "repo/docker/host-network.py").write_text("network\n")
            (package / "__init__.py").write_text("package\n")
            (package / "boot60_browser_observer.js").write_text("observer\n")
            destination = root / "runtime"
            PanelRuntime().stage(root / "repo", destination)
            self.assertEqual((destination / "bin/idroid_web_panel/boot60_browser_observer.js").read_text(),
                             "observer\n")


if __name__ == "__main__":
    unittest.main()
