# SPDX-License-Identifier: GPL-3.0-or-later
"""Opt-in test of fork-safe diagnostic output using original ARM64 code."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


@unittest.skipUnless(os.environ.get('IDROID_TEST_PROCESS_DIAG_QEMU') and
                     shutil.which('aarch64-linux-gnu-gcc'),
                     'requires the process-diagnostic QEMU candidate and ARM64 compiler')
class ProcessDiagnosticsTest(unittest.TestCase):
    def test_child_records_after_parent_budget_is_exhausted(self):
        qemu = Path(os.environ['IDROID_TEST_PROCESS_DIAG_QEMU']).resolve(strict=True)
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            program = base / 'probe'
            subprocess.run(['aarch64-linux-gnu-gcc', '-O2', '-static',
                            str(Path(__file__).with_name('translated_tcg_process_diag.c')),
                            '-o', str(program)], check=True, capture_output=True)
            env = {k: v for k, v in os.environ.items()
                   if not k.startswith(('QEMU_', 'IDROID_QEMU_'))}
            prefix = base / 'trace'
            env['IDROID_QEMU_TCG_DIAGNOSTICS'] = str(prefix)
            result = subprocess.run([str(qemu), '-tb-size', '128', str(program)],
                                    env=env, check=True, capture_output=True, text=True, timeout=60)
            match = re.search(r'parent=(\d+) child=(\d+)', result.stdout)
            self.assertIsNotNone(match)
            parent, child = match.groups()
            for pid in (parent, child):
                lines = (base / ('trace.' + pid)).read_text().splitlines()
                self.assertGreater(len(lines), 0)
                self.assertLessEqual(len(lines), 512)
                for line in lines:
                    self.assertRegex(line, rf'^pid={pid} tid=\d+ monotonic_ns=\d+ ')
                self.assertTrue(any('type=translation_batch' in line for line in lines))
            self.assertEqual(len((base / ('trace.' + parent)).read_text().splitlines()), 512)
            # Disabled diagnostics preserve execution without creating another output.
            env.pop('IDROID_QEMU_TCG_DIAGNOSTICS')
            before = sorted(p.name for p in base.glob('trace.*'))
            subprocess.run([str(qemu), '-tb-size', '128', str(program), '12000'],
                           env=env, check=True, capture_output=True, timeout=30)
            self.assertEqual(before, sorted(p.name for p in base.glob('trace.*')))


if __name__ == '__main__':
    unittest.main()
