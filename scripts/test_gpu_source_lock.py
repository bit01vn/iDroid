# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline regression for source-lock line endings in a Windows checkout."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class GpuSourceLockTest(unittest.TestCase):
    def test_crlf_pin_is_a_valid_git_revision(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            origin = base / 'origin'
            origin.mkdir()
            environment = dict(os.environ, GIT_AUTHOR_NAME='Fixture', GIT_AUTHOR_EMAIL='fixture@localhost',
                               GIT_COMMITTER_NAME='Fixture', GIT_COMMITTER_EMAIL='fixture@localhost')
            def git(*arguments):
                return subprocess.check_output(['git','-C',str(origin),*arguments], env=environment, text=True).strip()
            git('init','-q')
            (origin / 'source.txt').write_text('original fixture\n')
            git('add','source.txt')
            git('commit','-q','-s','-m','fixture')
            revision = git('rev-parse','HEAD')
            for ending in (b'\r\n',b'\n'):
                with self.subTest(ending=ending):
                    project = base / ('crlf' if ending == b'\r\n' else 'lf')
                    (project / 'scripts').mkdir(parents=True)
                    (project / 'gpu').mkdir()
                    shutil.copy2(ROOT / 'scripts/gpu-sources.sh', project / 'scripts/gpu-sources.sh')
                    (project / 'gpu/env.sh').write_text('REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)\nGPU_SRC="$REPO/work/src"\n')
                    (project / 'gpu/sources.lock').write_bytes(
                        f'fixture {origin} {revision}'.encode() + ending)
                    result = subprocess.run(['bash', str(project / 'scripts/gpu-sources.sh'), 'fixture'],
                                            env=environment, capture_output=True, text=True, timeout=15)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertTrue((project / 'work/src/fixture/source.txt').is_file())


if __name__ == '__main__':
    unittest.main()
