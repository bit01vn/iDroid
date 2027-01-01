# SPDX-License-Identifier: GPL-3.0-or-later
"""Run the actual renewal sampler against an independent manual TB tick count."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parent.parent


class SamplerStateTest(unittest.TestCase):
    def test_actual_sampler_with_gcc_and_clang_sanitizers(self):
        header=ROOT/'build/phase-f1.6-fork/qemu-plugin-build/qemu-bundle/usr/local/include'
        if not (header/'qemu-plugin.h').is_file():
            self.skipTest('isolated QEMU public plugin header not built')
        if not shutil.which('pkg-config'):
            self.skipTest('pkg-config unavailable')
        flags=subprocess.run(['pkg-config','--cflags','--libs','glib-2.0'],capture_output=True,text=True)
        if flags.returncode:self.skipTest('glib development files unavailable')
        env=os.environ.copy()
        if 'detect_leaks=' not in env.get('ASAN_OPTIONS',''):
            env['ASAN_OPTIONS']=env.get('ASAN_OPTIONS','')+':detect_leaks=0'
        with tempfile.TemporaryDirectory(prefix='f1-sampler-state-') as temp:
            for cc in ('gcc','clang'):
                with self.subTest(compiler=cc):
                    if not shutil.which(cc):self.fail(f'{cc} required for this verification')
                    output=Path(temp)/cc
                    command=[cc,'-O1','-g','-Wall','-Wextra','-Werror',
                             '-fsanitize=address,undefined','-fno-omit-frame-pointer',
                             '-ffunction-sections','-fdata-sections',f'-I{header}',
                             str(ROOT/'tests/host/linux_x86/test_f1_6_sampler_state.c'),
                             '-Wl,--gc-sections','-o',str(output),*flags.stdout.split()]
                    subprocess.run(command,check=True,capture_output=True,text=True,timeout=30)
                    result=subprocess.run([str(output)],check=True,capture_output=True,
                                          text=True,timeout=10,env=env)
                    self.assertIn('F1_6_SAMPLER_STATE_ALL_PASS',result.stdout)


if __name__=='__main__':
    unittest.main()
