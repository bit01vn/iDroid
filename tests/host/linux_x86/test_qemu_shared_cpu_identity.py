# SPDX-License-Identifier: GPL-3.0-or-later
"""Real QEMU CPU-key isolation using one persistent asynchronous store."""
import importlib.util
import os
from pathlib import Path
import re
import subprocess
import time
import unittest

spec = importlib.util.spec_from_file_location('async_support', Path(__file__).with_name('test_qemu_shared_async.py'))
support = importlib.util.module_from_spec(spec)
spec.loader.exec_module(support)


@unittest.skipUnless(os.environ.get('IDROID_ASYNC_QEMU'), 'set IDROID_ASYNC_QEMU')
class CpuIdentityTest(unittest.TestCase):
    def test_realized_models_isolate_warm_records(self):
        fixture = support.AsyncQemuTest('test_reader_reopen_observes_warm_async_records')
        fixture.setUpClass()
        fixture.setUp()
        try:
            fixture.start_writer()
            symbols = subprocess.check_output(['aarch64-linux-gnu-nm', str(fixture.root / 'simple')], text=True)
            yield_pc = int(re.search(r'(?m)^([0-9a-f]+) [A-Za-z] unsupported_conditional$', symbols)[1], 16)
            def run(cpu):
                result = subprocess.run([support.QEMU, '-cpu', cpu, str(fixture.root / 'simple')],
                                        env=fixture.environment(), capture_output=True, text=True, timeout=20)
                self.assertEqual((result.returncode, result.stdout.strip()), (0, 'OK'), result.stderr)
                pcs = {int(pc, 16) for pc in re.findall(r'prehit pc=([0-9a-f]+)', result.stderr)}
                self.assertNotIn(yield_pc, pcs, 'YIELD must remain a private translation')
                hits = re.search(r'summary prehit=(\d+)', result.stderr)
                self.assertIsNotNone(hits, result.stderr)
                return int(hits[1])
            def drain():
                # The fixture has few records; wait for writer quiescence before reopening.
                store = fixture.path / 'shared_core.tb'
                previous, stable = -1, 0
                for _ in range(100):
                    size = store.stat().st_size
                    stable = stable + 1 if size == previous and size > 4096 else 0
                    if stable >= 5:
                        return
                    previous = size
                    time.sleep(.02)
                self.fail('writer did not drain')
            self.assertEqual(run('max,pauth=off'), 0)
            drain()
            self.assertGreater(run('max,pauth=off'), 0)
            self.assertEqual(run('max,pauth=on'), 0)
            drain()
            self.assertGreater(run('max,pauth=on'), 0)
            self.assertEqual(run('cortex-a57'), 0)
            drain()
            self.assertGreater(run('cortex-a57'), 0)
            # SVE limits vary within one model; A64FX has a 256-byte DCZ block.
            for cpu in ('cortex-a53', 'max,sve-max-vq=1', 'max,sve-max-vq=2', 'a64fx'):
                self.assertEqual(run(cpu), 0)
                drain()
                self.assertGreater(run(cpu), 0)
        finally:
            fixture.tearDown()
            fixture.tearDownClass()


if __name__ == '__main__':
    unittest.main()
