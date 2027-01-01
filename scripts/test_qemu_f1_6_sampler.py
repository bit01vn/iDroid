# SPDX-License-Identifier: GPL-3.0-or-later
"""Firmware-free integration checks for sampler thread epochs and fork reset."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'scripts'))
import analyze_f1_6_sampled_profile as analyzer


class SamplerQemuTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qemu=ROOT/'build/phase-f1.6-fork/qemu-plugin-build/qemu-aarch64'
        cls.plugin=ROOT/'build/phase-f-followup/f1_6_sampled_profile.so'
        if not cls.qemu.is_file() or not cls.plugin.is_file():
            raise unittest.SkipTest('isolated repaired QEMU and sampler module not built')

    def run_checked(self,command):
        return subprocess.run([str(x) for x in command],capture_output=True,text=True,
                              check=True,timeout=20)

    def capture(self,folder,guest):
        output=folder/'samples'
        result=self.run_checked([self.qemu,'-plugin',f'{self.plugin},out={output},period=32,seed=8',guest])
        paths=list(folder.glob('samples.*.jsonl'))
        self.assertTrue(paths,'no finalized profiles; activation unproven')
        analyzer.analyze(paths)
        return result,paths

    def test_parallel_threads_and_reused_vcpu_epochs(self):
        with tempfile.TemporaryDirectory(prefix='f1-parallel-') as temp:
            folder=Path(temp);native=folder/'native';guest=folder/'guest'
            source=ROOT/'tests/host/linux_x86/f1_6_sampler_parallel.c'
            self.run_checked(['gcc','-O2','-pthread','-Wall','-Wextra','-Werror',source,'-o',native])
            self.run_checked(['aarch64-linux-gnu-gcc','-O2','-static','-pthread','-Wall','-Wextra','-Werror',source,'-o',guest])
            expected=self.run_checked([native]).stdout
            result,paths=self.capture(folder,guest)
            self.assertEqual(result.stdout,expected)
            self.assertEqual(len(paths),1)
            meta,rows=analyzer.read_jsonl(paths[0])
            threads=[x for x in rows if x['type']=='thread']
            self.assertEqual(len(threads),9)
            self.assertEqual(len({x['thread_epoch'] for x in threads}),9)
            observed={x['comm'] for x in rows if x['type']=='sample'}
            for worker in range(8):self.assertIn(f'f1-worker{worker}',observed)
            self.assertFalse(meta['unsafe_inherited_state'])

    def test_nested_and_worker_fork_profiles_do_not_inherit_counts(self):
        with tempfile.TemporaryDirectory(prefix='f1-fork-') as temp:
            folder=Path(temp);guest=folder/'guest'
            self.run_checked(['aarch64-linux-gnu-gcc','-O2','-static','-pthread','-Wall','-Wextra','-Werror',
                              ROOT/'tests/host/linux_x86/f1_6_plugin_fixture.c','-o',guest])
            expected=self.run_checked([self.qemu,guest]).stdout
            result,paths=self.capture(folder,guest)
            self.assertEqual(result.stdout,expected)
            self.assertEqual(len(paths),7)
            metas=[analyzer.read_jsonl(p)[0] for p in paths]
            self.assertEqual(len({m['pid'] for m in metas}),7)
            self.assertEqual(sorted(m['fork_generation'] for m in metas),[0,1,1,1,1,1,2])
            for p in paths:
                meta,rows=analyzer.read_jsonl(p)
                self.assertTrue(meta['fork_hook'])
                self.assertFalse(meta['unsafe_inherited_state'])
                self.assertTrue(any(x['type']=='thread' and x['tid']==meta['pid'] for x in rows))
                for row in rows:
                    if row['type']=='sample':self.assertGreaterEqual(row['time_ns'],meta['start_ns'])


if __name__=='__main__':
    unittest.main()
