# SPDX-License-Identifier: GPL-3.0-or-later
import argparse
import io
import json
import plistlib
import socket
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import validate_async_ui as runner


class UiRunnerTest(unittest.TestCase):
    def test_gpu_bundle_requires_bundle_itself_and_declared_executable(self):
        with tempfile.TemporaryDirectory() as temp:
            parent = Path(temp)
            bundle = parent / 'reims-graphics.bundle'
            bundle.mkdir()
            (bundle / 'Info.plist').write_bytes(plistlib.dumps({'CFBundleExecutable': 'reims-graphics'}))
            with self.assertRaisesRegex(ValueError, 'Info.plist'):
                runner.validate_gpu_bundle(parent)
            with self.assertRaisesRegex(ValueError, 'CFBundleExecutable'):
                runner.validate_gpu_bundle(bundle)
            (bundle / 'reims-graphics').write_bytes(b'fixture')
            self.assertEqual(runner.validate_gpu_bundle(bundle), bundle.resolve())
            (bundle / 'Info.plist').write_bytes(b'not a property list')
            with self.assertRaises(ValueError):
                runner.validate_gpu_bundle(bundle)

    def test_cgroup_uses_stricter_ancestor_and_requires_caps(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            leaf = root / 'user' / 'scope'
            leaf.mkdir(parents=True)
            (root / 'memory.max').write_text('max')
            (root / 'cpu.max').write_text('max 100000')
            (leaf.parent / 'memory.max').write_text('10737418240')
            (leaf.parent / 'cpu.max').write_text('800000 100000')
            (leaf / 'memory.max').write_text('5368709120')
            (leaf / 'cpu.max').write_text('max 100000')
            self.assertEqual(runner.effective_cgroup_limits('/user/scope', root), (5368709120, 8))
            (leaf / 'memory.max').write_text('max')
            (leaf.parent / 'memory.max').write_text('max')
            with self.assertRaises(RuntimeError):
                runner.effective_cgroup_limits('/user/scope', root)

    def test_session_socket_path_length_is_checked(self):
        runner.validate_socket_paths(Path('/tmp/short'))
        with self.assertRaises(ValueError):
            runner.validate_socket_paths(Path('/tmp') / ('x' * 100))

    def test_port_probe_rejects_live_listener(self):
        with socket.socket() as listener, socket.socket() as spare:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(('127.0.0.1', 0))
            listener.listen()
            spare.bind(('127.0.0.1', 0))
            port, other = listener.getsockname()[1], spare.getsockname()[1]
            spare.close()
            with self.assertRaises(OSError):
                runner.available_ports(port, other)
            listener.close()
            runner.available_ports(port, other)

    def test_web_port_cannot_overlap_panel_audio_port(self):
        with self.assertRaisesRegex(ValueError, 'panel audio'):
            runner.available_ports(19601, 19602)
        with self.assertRaisesRegex(ValueError, 'panel audio'):
            runner.available_ports(65535, 19603)

    def test_args_use_isolated_cache_only_for_async(self):
        with tempfile.TemporaryDirectory() as temp:
            args = argparse.Namespace(output=Path(temp), surface_mib=128, panel_port=32100,
                                      web_port=32101, tb_mib=64, mode='async')
            with patch.object(runner, 'run_command', return_value=0) as call:
                runner.execute_session('start', {}, args, Path(temp), Path(temp) / 'log')
                command = call.call_args.args[0]
                self.assertIn('--shared-tb-async', command)
                self.assertEqual(command[command.index('--shared-tb-dir') + 1], str(Path(temp) / 'cache'))
                self.assertIn('--no-host-network', command)
                args.mode = 'private'
                runner.execute_session('start', {}, args, Path(temp), Path(temp) / 'log')
                self.assertNotIn('--shared-tb-async', call.call_args.args[0])

    def test_full_host_services_is_opt_in(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            args = argparse.Namespace(output=base, surface_mib=128, panel_port=32100,
                                      web_port=32101, tb_mib=64, mode='private')
            with patch.object(runner, 'run_command', return_value=0) as call:
                runner.execute_session('start', {}, args, base, base / 'log')
                default = call.call_args.args[0]
                self.assertIn('--no-host-network', default)
                self.assertIn('--no-host-audio', default)
                args.full_host_services = True
                runner.execute_session('start', {}, args, base, base / 'log')
                full = call.call_args.args[0]
                self.assertNotIn('--no-host-network', full)
                self.assertNotIn('--no-host-audio', full)

    def test_full_run_start_precedes_root_setup_and_phase_references_are_explicit(self):
        args = argparse.Namespace(source=Path('/source'), overlay_mib=64, full_run_start_ns=1)
        with patch.object(runner.safety, 'check_proc_identity'), \
             patch.object(runner.os, 'getpid', return_value=1), \
             patch.object(runner, 'disk_source', side_effect=RuntimeError('stop at source')) as source:
            with self.assertRaisesRegex(RuntimeError, 'stop at source'):
                runner.inner(args)
        self.assertLessEqual(args.full_run_start_ns, args.root_setup_start_ns)
        self.assertGreaterEqual(source.call_count, 1)

        cold = runner.phase_start_reference('cold', 10, 20)
        warm = runner.phase_start_reference('warm', 10, 30)
        self.assertEqual(cold, {'kind': 'full_run_start_ns', 'monotonic_ns': 10})
        self.assertEqual(warm, {'kind': 'phase_setup_start_ns', 'monotonic_ns': 30})
        aggregate = runner.aggregate_result(
            argparse.Namespace(full_run_start_ns=10, root_setup_start_ns=11, mode='private',
                               cache_mib=16, overlay_mib=64, log_mib=1),
            [{'phase': 'cold', 'readiness_start_reference': cold},
             {'phase': 'warm', 'readiness_start_reference': warm}])
        self.assertEqual(aggregate['full_run_start_ns'], 10)
        self.assertEqual(aggregate['phase_start_references'], {'cold': cold, 'warm': warm})

    def test_full_host_bridge_evidence_uses_session_identity_check(self):
        snapshot = {'host-network': {'pid': 2, 'start': 'n:20'},
                    'host-audio': {'pid': 3, 'start': 'n:30'}}
        session = unittest.mock.Mock()
        session.alive.side_effect = lambda process: process in snapshot.values()
        evidence = runner.host_service_evidence(session, snapshot, True)
        self.assertTrue(all(row['requested'] and row['in_snapshot'] and row['alive_before_stop']
                            for row in evidence.values()))
        self.assertEqual(session.alive.call_count, 2)
        session.alive.side_effect = lambda process: process is snapshot['host-network']
        evidence = runner.host_service_evidence(session, snapshot, True)
        self.assertTrue(evidence['host-network']['alive_before_stop'])
        self.assertFalse(evidence['host-audio']['alive_before_stop'])

    def test_missing_frames_aborts_without_soak_and_stops(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            state = base / 'state'
            state.mkdir()
            args = argparse.Namespace(output=base, boot_seconds=1, soak_seconds=30, web_port=32101, log_mib=1, mode='private', require_home_marker=False)
            fake_session = unittest.mock.Mock()
            fake_session.load.return_value = {'ikernel': {'pid': 2}, 'gpu-host': {'pid': 3}, 'web-panel': {'pid': 4}}
            fake_session.alive.side_effect = lambda value: value is not None and not (base / 'cold/session-before-stop.json').exists()
            collector = unittest.mock.Mock(returncode=0)
            collector.poll.return_value = None
            with patch.object(runner, 'LinuxSession', return_value=fake_session), \
                 patch.object(runner, 'panel_status', return_value=None), \
                 patch.object(runner, 'start_collector', return_value=collector), \
                 patch.object(runner.safety, 'terminate'), \
                 patch.object(runner, 'execute_session', return_value=0) as execute:
                with self.assertRaisesRegex(RuntimeError, 'no observed frame'):
                    runner.observe_boot(args, {}, state, 'cold')
            self.assertEqual([call.args[0] for call in execute.call_args_list], ['start', 'stop'])
            result = json.loads((base / 'cold/result.json').read_text())
            self.assertIsNone(result['first_frame_s'])
            self.assertFalse(result['soak_completed'])
            self.assertIn('no observed frame', result['error'])

    def test_source_frames_and_stagnation_are_scoped_to_connection(self):
        result = {'start_ns': 100, 'frame_observations': []}
        status = {'connected': True, 'stream_id': 'stream', 'connection_generation': 1,
                  'frames': 1, 'recent_frames': [
                      {'frame': 1, 'connection_generation': 1, 'monotonic_ns': 110}]}
        runner.record_frame_observation(result, status, 120)
        runner.record_frame_observation(result, status, 150)
        first = result['frame_observations'][0]
        self.assertEqual(first['source_frames']['1'], {'encode_done_ns': 110, 'observed_poll_ns': 120})
        self.assertEqual(first['unchanged_counter_since_poll_ns'], 120)
        self.assertEqual(first['last_poll_ns'], 150)
        # Old history and impossible future records cannot be attributed to a reconnect.
        status.update(connection_generation=2, recent_frames=status['recent_frames'] + [
            {'frame': 1, 'connection_generation': 2, 'monotonic_ns': 201}])
        runner.record_frame_observation(result, status, 200)
        self.assertEqual(result['frame_observations'][1]['source_frames'], {})
        status['recent_frames'].append({'frame': 1, 'connection_generation': 2, 'monotonic_ns': 190})
        runner.record_frame_observation(result, status, 210)
        self.assertEqual(result['frame_observations'][1]['source_frames']['1']['encode_done_ns'], 201)
        status.update(frames=2, recent_frames=[{'frame': 2, 'connection_generation': 2, 'monotonic_ns': 220}])
        runner.record_frame_observation(result, status, 230)
        self.assertEqual(result['frame_observations'][1]['unchanged_counter_since_poll_ns'], 230)
        self.assertEqual(result['frame_observations'][1]['source_frames']['2']['encode_done_ns'], 220)

    def test_home_marker_checks_run_phase_timestamp_and_frame(self):
        with tempfile.TemporaryDirectory() as temp:
            artifact = Path(temp)
            (artifact / 'home.jpg').write_bytes(b'image')
            marker = artifact / 'home-verified.json'
            valid = {'run_id': 'run', 'phase': 'cold', 'image': 'home.jpg',
                     'frame_count': 4, 'stream_id': 'stream-a', 'connection_generation': 3,
                     'verification_monotonic_ns': 110}
            def check(data):
                marker.write_text(json.dumps(data))
                return runner.read_home_marker(artifact, 'run', 'cold', 100, 120, 5, 'stream-a', 3)
            self.assertIsNotNone(check(valid))
            for change in ({'run_id': 'other'}, {'phase': 'warm'}, {'verification_monotonic_ns': 99},
                           {'verification_monotonic_ns': 121}, {'frame_count': 6}, {'stream_id': 'stream-b'}, {'connection_generation': 2},
                           {'image': '../outside.jpg'}, {'image': 'missing.jpg'}):
                with self.subTest(change=change):
                    self.assertIsNone(check({**valid, **change}))

    def test_home_gate_waits_for_matching_marker_after_first_frame(self):
        import time
        for provide_marker in (False, True, 'reconnect'):
            with self.subTest(provide_marker=provide_marker), tempfile.TemporaryDirectory() as temp:
                base = Path(temp); state = base / 'state'; state.mkdir()
                args = argparse.Namespace(output=base, boot_seconds=1, soak_seconds=.05,
                                          web_port=32101, log_mib=1, mode='private', require_home_marker=True)
                fake_session = unittest.mock.Mock()
                fake_session.load.return_value = {'ikernel': {'pid': 2}, 'gpu-host': {'pid': 3}, 'web-panel': {'pid': 4}}
                fake_session.alive.side_effect = lambda value: value is not None and not (base / 'cold/session-before-stop.json').exists()
                collector = unittest.mock.Mock(returncode=0)
                collector.poll.return_value = None
                def ready(_args, _state, artifact, name, _start):
                    if provide_marker:
                        (artifact / 'home.jpg').write_bytes(b'image')
                        (artifact / 'home-verified.json').write_text(json.dumps({
                            'run_id': base.name, 'phase': name, 'image': 'home.jpg',
                            'frame_count': 1, 'stream_id': 'stream-a', 'connection_generation': 3,
                            'verification_monotonic_ns': time.monotonic_ns()}))
                    return collector
                panel = {'connected': True, 'frames': 1, 'encoder': 'cpp',
                         'stream_id': 'stream-a', 'connection_generation': 3}
                observations = 0
                def poll(_port):
                    nonlocal observations
                    observations += 1
                    return dict(panel, stream_id='stream-b') if provide_marker == 'reconnect' and observations > 1 else panel
                with patch.object(runner, 'LinuxSession', return_value=fake_session), \
                     patch.object(runner, 'panel_status', side_effect=poll), \
                     patch.object(runner, 'start_collector', side_effect=ready), \
                     patch.object(runner.safety, 'terminate'), \
                     patch.object(runner, 'execute_session', return_value=0), \
                     patch.object(runner.time, 'sleep', side_effect=lambda _: None):
                    if provide_marker == 'reconnect':
                        with self.assertRaisesRegex(RuntimeError, 'Home stream disconnected or changed'):
                            runner.observe_boot(args, {}, state, 'cold')
                    elif provide_marker:
                        result = runner.observe_boot(args, {}, state, 'cold')
                        self.assertTrue(result['soak_completed'])
                        self.assertEqual(result['home_verification']['frame_count'], 1)
                    else:
                        with self.assertRaisesRegex(RuntimeError, 'Home verification marker missing or invalid'):
                            runner.observe_boot(args, {}, state, 'cold')
                        result = json.loads((base / 'cold/result.json').read_text())
                        self.assertIsNotNone(result['first_frame_s'])
                        self.assertFalse(result['soak_completed'])

    def test_collector_readiness_and_graceful_shutdown_without_panel(self):
        import time
        with tempfile.TemporaryDirectory(prefix='idroid-ui-collector-') as temp:
            base = Path(temp)
            state, artifact = base / 'state', base / 'cold'
            state.mkdir(); artifact.mkdir()
            args = argparse.Namespace(mode='private', output=base, web_port=65534,
                                      boot_seconds=2, soak_seconds=1)
            process = runner.start_collector(args, state, artifact, 'cold', time.monotonic_ns())
            try:
                self.assertTrue((artifact / 'metrics.jsonl').read_bytes().endswith(b'\n'))
            finally:
                runner.safety.terminate(process)
            self.assertEqual(process.returncode, 0)
            self.assertTrue((artifact / 'metrics.jsonl.summary.json').is_file())

    def test_home_observer_receives_reference_hashes(self):
        from PIL import Image
        with tempfile.TemporaryDirectory(prefix='idroid-home-reference-hash-') as temp:
            base = Path(temp)
            ref_a, ref_b = base / 'a.png', base / 'b.png'
            Image.new('RGB', (16, 16), 'red').save(ref_a)
            Image.new('RGB', (16, 16), 'blue').save(ref_b)
            artifact = base / 'phase'
            artifact.mkdir()
            args = argparse.Namespace(reference_a=ref_a, reference_b=ref_b, web_port=65432,
                                      output=base)
            sentinel = ['sha-a', 'sha-b']
            with patch.object(runner.observe_private_home, 'sha256_files', return_value=sentinel), \
                 patch.object(runner.observe_private_home, 'observe', return_value={'outcome': 'timeout'}) as observe:
                runner.run_home_observer(args, artifact, 'cold', 100, 200)
            self.assertEqual(observe.call_args.kwargs['reference_sha256'], sentinel)

    def test_boot90_profile_flag_is_forwarded(self):
        import time
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory(prefix='idroid-ui-collector-profile-') as temp:
            base = Path(temp)
            state, artifact = base / 'state', base / 'cold'
            state.mkdir(); artifact.mkdir()
            args = argparse.Namespace(mode='private', output=base, web_port=65534,
                                      boot_seconds=2, soak_seconds=1, boot90_profile=True)
            captured = {}
            def fake_popen(command, **kwargs):
                captured['command'] = command
                target = Path(command[command.index('--out') + 1])
                target.write_bytes(b'{"ready":true}\n')
                process = Mock()
                process.poll.return_value = None
                return process
            with patch.object(runner.subprocess, 'Popen', side_effect=fake_popen):
                process = runner.start_collector(args, state, artifact, 'cold', time.monotonic_ns())
            self.assertIn('--boot90-profile', captured['command'])
            self.assertEqual(captured['command'][captured['command'].index('--boot90-profile-interval-s') + 1], '1.0')
            self.assertIsNotNone(process)

    def test_boot90_profile_interval_is_forwarded_only_with_profile(self):
        import time
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory(prefix='idroid-ui-collector-interval-') as temp:
            base = Path(temp)
            state, artifact = base / 'state', base / 'cold'
            state.mkdir(); artifact.mkdir()
            args = argparse.Namespace(mode='private', output=base, web_port=65534,
                                      boot_seconds=2, soak_seconds=1, boot90_profile=True,
                                      boot90_profile_interval_s=2.0)
            captured = {}
            def fake_popen(command, **kwargs):
                captured['command'] = command
                target = Path(command[command.index('--out') + 1])
                target.write_bytes(b'{"ready":true}\n')
                process = Mock(); process.poll.return_value = None
                return process
            with patch.object(runner.subprocess, 'Popen', side_effect=fake_popen):
                runner.start_collector(args, state, artifact, 'cold', time.monotonic_ns())
            index = captured['command'].index('--boot90-profile-interval-s')
            self.assertEqual(captured['command'][index + 1], '2.0')

    def test_registry_refresh_targets_merged_root_and_records_hash_proof(self):
        import subprocess
        with tempfile.TemporaryDirectory(prefix='idroid-ui-registry-refresh-') as temp:
            base = Path(temp)
            source, merged = base / 'source', base / 'merged'
            output = base / 'output'
            for root in (source, merged):
                registry = root / runner.REGISTRY_RELATIVE
                registry.mkdir(parents=True)
                (registry / 'registry.version').write_text('pad-12\n')
                (registry / 'registry.bin').write_bytes(b'old registry with ext-display-subsystem')
                (registry / 'DeviceTree').write_bytes(b'device tree')
            fwprep = base / 'fwprep'
            fwprep.write_bytes(b'fixture')
            args = argparse.Namespace(source=source, output=output, fwprep=fwprep)
            def refresh(command, **kwargs):
                self.assertEqual(command, [str(fwprep), 'registry', '-root', str(merged)])
                self.assertEqual(kwargs['timeout'], 120)
                registry = merged / runner.REGISTRY_RELATIVE
                (registry / 'registry.version').write_text('pad-13\n')
                (registry / 'registry.bin').write_bytes(b'refreshed registry pruned')
                return subprocess.CompletedProcess(command, 0, b'registry: made again\n', b'')
            with patch.object(runner.subprocess, 'run', side_effect=refresh):
                result = runner.refresh_registry_overlay(args, merged)
            self.assertTrue(result['verified'])
            self.assertEqual(result['source_before'], result['source_after'])
            self.assertEqual(result['source_after']['registry.version']['stamp'], 'pad-12\n')
            self.assertEqual(result['merged_after']['registry.version']['stamp'], 'pad-13\n')
            self.assertNotEqual(result['merged_before']['registry.bin']['sha256'],
                                result['merged_after']['registry.bin']['sha256'])
            self.assertTrue(result['unserved_display_pipe']['source_before'])
            self.assertFalse(result['unserved_display_pipe']['merged_after'])
            saved = json.loads((output / 'registry-refresh.json').read_text())
            self.assertEqual(saved, result)
            self.assertEqual((output / 'registry-refresh.log').read_bytes(), b'registry: made again\n')

    def test_registry_refresh_rejects_source_root_mutation(self):
        import subprocess
        with tempfile.TemporaryDirectory(prefix='idroid-ui-registry-source-guard-') as temp:
            base = Path(temp)
            source, merged, output = base / 'source', base / 'merged', base / 'output'
            for root in (source, merged):
                registry = root / runner.REGISTRY_RELATIVE
                registry.mkdir(parents=True)
                (registry / 'registry.version').write_text('pad-12\n')
                (registry / 'registry.bin').write_bytes(b'registry')
            args = argparse.Namespace(source=source, output=output, fwprep=base / 'fwprep')
            def mutate_source(command, **_kwargs):
                (source / runner.REGISTRY_RELATIVE / 'registry.bin').write_bytes(b'changed lower')
                return subprocess.CompletedProcess(command, 0, b'', b'')
            with patch.object(runner.subprocess, 'run', side_effect=mutate_source):
                with self.assertRaisesRegex(RuntimeError, 'protected source root'):
                    runner.refresh_registry_overlay(args, merged)
            saved = json.loads((output / 'registry-refresh.json').read_text())
            self.assertFalse(saved['verified'])
            self.assertNotEqual(saved['source_before'], saved['source_after'])

    def test_registry_refresh_rejects_unserved_display_pipe_remaining(self):
        import subprocess
        with tempfile.TemporaryDirectory(prefix='idroid-ui-registry-unserved-') as temp:
            base = Path(temp)
            source, merged, output = base / 'source', base / 'merged', base / 'output'
            for root in (source, merged):
                registry = root / runner.REGISTRY_RELATIVE
                registry.mkdir(parents=True)
                (registry / 'registry.version').write_text('pad-12\n')
                (registry / 'registry.bin').write_bytes(b'prefix ' + runner.UNSERVED_DISPLAY_PIPE + b' suffix')
            args = argparse.Namespace(source=source, output=output, fwprep=base / 'fwprep')
            def stale_fwprep(command, **_kwargs):
                return subprocess.CompletedProcess(command, 0, b'', b'')
            with patch.object(runner.subprocess, 'run', side_effect=stale_fwprep):
                with self.assertRaisesRegex(RuntimeError, 'unserved display pipe'):
                    runner.refresh_registry_overlay(args, merged)
            saved = json.loads((output / 'registry-refresh.json').read_text())
            self.assertFalse(saved['verified'])
            self.assertTrue(saved['unserved_display_pipe']['merged_after'])

    def test_refresh_registry_and_fwprep_must_be_paired(self):
        import sys
        required = ['--source', '/source', '--output', '/output', '--qemu', '/qemu',
                    '--ikernel', '/ikernel', '--helper', '/helper', '--gpu-host', '/gpu-host',
                    '--gpu-bundle', '/bundle', '--panel-encoder', '/panel', '--writer', '/writer',
                    '--mode', 'private', '--panel-port', '19601', '--web-port', '19603']
        for extra in (['--refresh-registry'], ['--fwprep', '/fwprep']):
            with self.subTest(extra=extra), patch.object(sys, 'argv', ['validate_async_ui.py', *required, *extra]):
                with self.assertRaises(SystemExit) as raised:
                    runner.main()
                self.assertEqual(raised.exception.code, 2)

    def test_log_pump_caps_each_stream(self):
        import os
        import time
        with tempfile.TemporaryDirectory() as temp:
            state, output = Path(temp) / 'state', Path(temp) / 'out'
            state.mkdir(); output.mkdir()
            pump = runner.LogPump(state, output, 10)
            pump.start()
            with (state / 'ikernel.log').open('wb', buffering=0) as sink:
                sink.write(b'x' * 100)
            for _ in range(50):
                if pump.overflow:
                    break
                time.sleep(.01)
            pump.close()
            self.assertTrue(pump.overflow)
            self.assertEqual((output / 'ikernel.log').stat().st_size, 10)

    def test_small_log_record_is_visible_before_pump_shutdown(self):
        import time
        with tempfile.TemporaryDirectory() as temp:
            state, output = Path(temp) / 'state', Path(temp) / 'out'
            state.mkdir(); output.mkdir()
            pump = runner.LogPump(state, output, 1024)
            pump.start()
            try:
                with (state / 'ikernel.log').open('wb', buffering=0) as sink:
                    sink.write(b'timeline: queued=1\n')
                deadline = time.monotonic() + 2
                while time.monotonic() < deadline:
                    if (output / 'ikernel.log').read_bytes():
                        break
                    time.sleep(.01)
                self.assertEqual((output / 'ikernel.log').read_bytes(), b'timeline: queued=1\n')
                self.assertTrue(pump.thread.is_alive())
                self.assertFalse(pump.overflow)
            finally:
                pump.close()

    def test_protected_artifacts_are_bounded(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            (base / 'x.log').write_bytes(b'x' * 40)
            runner.bounded_artifacts(base, base / 'out', 10)
            self.assertEqual((base / 'out/x.log').stat().st_size, 10)

    def test_tcg_diagnostics_flag_is_opt_in_and_filters_inherited_overrides(self):
        env = runner.filtered_session_environment({
            'PATH': '/usr/bin', 'IDROID_QEMU_TCG_DIAGNOSTICS': '/unsafe/inherited',
            'IDROID_OTHER': 'unsafe', 'QEMU_LOG': 'unsafe'})
        self.assertEqual(env, {'PATH': '/usr/bin'})
        state = Path('/phase/state')
        self.assertNotIn(runner.TCG_DIAGNOSTICS_ENV,
                         runner.session_environment(env, state, False))
        enabled = runner.session_environment(env, state, True)
        self.assertEqual(enabled[runner.TCG_DIAGNOSTICS_ENV], '/phase/state/tcg-diagnostics')
        self.assertEqual(set(enabled), {'PATH', runner.TCG_DIAGNOSTICS_ENV})

    def test_gpu_host_any_core_flag_opts_out_of_default_p_core_pinning(self):
        environment = runner.filtered_session_environment({
            'PATH': '/usr/bin', runner.GPU_HOST_P_CORES_ENV: '0'})
        default = runner.gpu_host_affinity_environment(environment, False)
        self.assertEqual(default, {'PATH': '/usr/bin'})
        enabled = runner.gpu_host_affinity_environment(environment, True)
        self.assertEqual(enabled, {'PATH': '/usr/bin', runner.GPU_HOST_P_CORES_ENV: '0'})
        # linux_session.py treats only the literal "0" as no P-core pin.
        self.assertEqual(enabled[runner.GPU_HOST_P_CORES_ENV], '0')

    def test_tcg_diagnostics_aggregate_limit_and_artifact_copy_are_bounded(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            (base / 'tcg-diagnostics.101').write_bytes(b'a' * 7)
            (base / 'tcg-diagnostics.202').write_bytes(b'b' * 7)
            self.assertEqual(runner.tcg_diagnostics_size(base), 14)
            runner.bounded_artifacts(base, base / 'out', 10)
            copied = list((base / 'out/tcg-diagnostics').iterdir())
            self.assertEqual(sum(path.stat().st_size for path in copied), 10)

    def test_observe_home_populates_result_and_saves_phase_outputs(self):
        from PIL import Image
        import io
        import time

        def make_jpg(color):
            buf = io.BytesIO()
            Image.new('RGB', (32, 32), color).save(buf, format='JPEG')
            return buf.getvalue()

        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            output = base / 'run-obs'
            output.mkdir()
            state = base / 'state'
            state.mkdir()
            ref_a = base / 'ref_a.jpg'
            ref_b = base / 'ref_b.jpg'
            ref_a.write_bytes(make_jpg((220, 20, 20)))
            ref_b.write_bytes(make_jpg((20, 20, 220)))

            class FakeTransport:
                def __init__(self, _url):
                    self.calls = 0
                    self.swiped = False

                def frame(self):
                    self.calls += 1
                    now = time.monotonic_ns()
                    if not self.swiped:
                        return ({'stream': 's-obs', 'generation': 2, 'revision': self.calls,
                                 'published_ns': now}, make_jpg((220, 20, 20)))
                    return ({'stream': 's-obs', 'generation': 2, 'revision': self.calls,
                             'published_ns': now}, make_jpg((20, 20, 220)))

                def swipe(self):
                    self.swiped = True

            args = argparse.Namespace(
                output=output, mode='async', web_port=1, boot_seconds=5, soak_seconds=0.05,
                log_mib=16, require_home_marker=False, observe_home=True,
                reference_a=ref_a, reference_b=ref_b,
            )

            class FakeCollector:
                returncode = 0
                def poll(self): return None

            with patch.object(runner, 'LogPump') as pump_cls, \
                 patch.object(runner, 'start_collector', return_value=FakeCollector()), \
                 patch.object(runner, 'execute_session', return_value=0), \
                 patch.object(runner, 'LinuxSession') as sess_cls, \
                 patch.object(runner, 'panel_status', return_value={
                     'encoder': 'cpp', 'connected': True, 'frames': 3,
                     'stream_id': 's-obs', 'connection_generation': 2,
                 }), \
                 patch.object(runner.observe_private_home, 'HttpTransport', FakeTransport), \
                 patch.object(runner.time, 'sleep'):
                pump_cls.return_value.overflow = False
                sess_cls.return_value.load.return_value = {
                    'ikernel': {'pid': 1}, 'gpu-host': {'pid': 2},
                    'web-panel': {'pid': 3}, 'shared_tb_async_writer': {'pid': 4, 'ready': True},
                }
                sess_cls.return_value.alive.side_effect = [True] * 4 + [False] * 4
                result = runner.observe_boot(args, {}, state, 'cold')

            phase_dir = output / 'cold'
            self.assertTrue((phase_dir / 'observation.json').is_file())
            self.assertTrue((phase_dir / 'a-first.jpg').is_file())
            self.assertTrue((phase_dir / 'a-confirmed.jpg').is_file())
            self.assertTrue((phase_dir / 'b-first.jpg').is_file())
            self.assertTrue((phase_dir / 'b-confirmed.jpg').is_file())
            self.assertIsNotNone(result['home_appearance_ns'])
            self.assertIsNotNone(result['home_response_ns'])
            self.assertIsNotNone(result['home_verification'])
            self.assertEqual(result['home_verification']['run_id'], 'run-obs')
            self.assertEqual(result['home_verification']['phase'], 'cold')
            self.assertEqual(result['home_verification']['stream'], 's-obs')
            self.assertEqual(result['home_verification']['connection_generation'], 2)
            self.assertGreaterEqual(result['home_response_ns'], result['home_appearance_ns'])
            saved = json.loads((phase_dir / 'result.json').read_text())
            self.assertLessEqual(saved['host_start_ns'], saved['host_stop_ns'])
            self.assertLessEqual(saved['host_stop_ns'], saved['host_stop_complete_ns'])
            self.assertFalse(saved['host_services_enabled'])

    def test_home_observer_preserves_retry_poll_and_stability_settings(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            reference_a, reference_b = base / 'a.jpg', base / 'b.jpg'
            Image.new('RGB', (8, 8), 'red').save(reference_a)
            Image.new('RGB', (8, 8), 'blue').save(reference_b)
            args = argparse.Namespace(reference_a=reference_a, reference_b=reference_b,
                                      web_port=12345, output=base,
                                      home_retry_fresh_frame=True)
            expected = {'outcome': 'timeout'}
            with patch.object(runner.observe_private_home, 'HttpTransport') as transport, \
                 patch.object(runner.observe_private_home, 'observe', return_value=expected) as observe, \
                 patch.object(runner.time, 'monotonic', return_value=10.0):
                transport.return_value = object()
                result = runner.run_home_observer(args, base, 'cold', 100, 20)
            self.assertEqual(result, (expected, None, None, None))
            self.assertEqual(observe.call_args.kwargs, {
                'timeout_s': 10.0, 'interval_s': 0.5, 'swipe': True,
                'retry_swipe_seconds': 3.0, 'stable_scene_seconds': 1.0,
                'retry_requires_fresh_frame': True,
                'reference_sha256': runner.observe_private_home.sha256_files((reference_a, reference_b)),
            })

    def test_home_retry_fresh_frame_requires_observe_home(self):
        argv = ['validate_async_ui.py', '--source', 'source', '--output', 'output',
                '--qemu', 'qemu', '--ikernel', 'ikernel', '--helper', 'helper',
                '--gpu-host', 'gpu-host', '--gpu-bundle', 'gpu.bundle',
                '--panel-encoder', 'encoder', '--writer', 'writer',
                '--mode', 'private', '--panel-port', '1', '--web-port', '2',
                '--home-retry-fresh-frame']
        errors = io.StringIO()
        with patch.object(sys, 'argv', argv), patch.object(sys, 'stderr', errors):
            with self.assertRaises(SystemExit) as error:
                runner.main()
        self.assertEqual(error.exception.code, 2)
        self.assertIn('--home-retry-fresh-frame requires --observe-home', errors.getvalue())

    def test_home_observer_rejects_missing_reference_image(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            args = argparse.Namespace(reference_a=base / 'missing-a.jpg',
                                      reference_b=base / 'missing-b.jpg',
                                      web_port=12345, output=base)
            with self.assertRaises(FileNotFoundError):
                runner.run_home_observer(args, base, 'cold', 100, 20)

    def test_browser_observation_reader_requires_order_identity_and_host_receipt(self):
        with tempfile.TemporaryDirectory() as temp:
            phase = Path(temp) / 'cold'
            phase.mkdir()
            self.assertIsNone(runner.read_browser_observation(phase, 'run-1', 'cold'))
            events = ('home_a_stable', 'trusted_next_click', 'home_b_stable')
            rows = [{'schema': 'boot60_browser_observation.v1', 'run_id': 'run-1',
                     'phase': 'cold', 'event': event,
                     'host_received_monotonic_ns': 100 + index,
                     'stream_id': 's1', 'connection_generation': 4,
                     'score': None if event == 'trusted_next_click' else 1.0,
                     'stable_ms': None if event == 'trusted_next_click' else 1000}
                    for index, event in enumerate(events)]
            path = phase / 'browser-observation.jsonl'
            path.write_text(''.join(json.dumps(row) + '\n' for row in rows))
            result = runner.read_browser_observation(phase, 'run-1', 'cold', 100, 102)
            self.assertEqual(result['home_b_host_received_monotonic_ns'], 102)
            self.assertEqual(result['connection_generation'], 4)
            self.assertIsNone(runner.read_browser_observation(phase, 'run-1', 'cold', 103, 104))
            self.assertIsNone(runner.read_browser_observation(phase, 'wrong-run', 'cold', 100, 102))
            self.assertIsNone(runner.read_browser_observation(phase, 'run-1', 'warm', 100, 102))
            rows[2]['stream_id'] = 's2'
            path.write_text(''.join(json.dumps(row) + '\n' for row in rows))
            self.assertIsNone(runner.read_browser_observation(phase, 'run-1', 'cold', 100, 102))

    def test_soak_after_b_runs_full_duration_after_confirmation(self):
        self._run_soak_after_b_case('confirmed')

    def test_soak_after_b_timeout_fails_and_cleans_up(self):
        self._run_soak_after_b_case('timeout', expected_error='Home B was not confirmed')

    def test_soak_after_b_rejects_stream_change_during_soak(self):
        self._run_soak_after_b_case('stream-change', expected_error='stream disconnected or changed')

    def test_soak_after_b_rejects_dead_process_and_cleans_up(self):
        self._run_soak_after_b_case('process-dead', expected_error='exited before observation completed')

    def test_browser_mode_waits_for_ordered_b_then_runs_full_soak(self):
        class Clock:
            now = 0.0
            def monotonic(self): return self.now
            def monotonic_ns(self): return int(self.now * 1_000_000_000)
            def sleep(self, duration): self.now += duration

        clock = Clock()
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            state = base / 'state'; state.mkdir()
            args = argparse.Namespace(output=base, boot_seconds=20, soak_seconds=30,
                                      web_port=32101, log_mib=1, mode='private',
                                      require_home_marker=False, observe_home=False,
                                      browser_observe=True, soak_after_b=True,
                                      reference_a=base / 'a.jpg', reference_b=base / 'b.jpg')
            session = unittest.mock.Mock()
            session.load.return_value = {'ikernel': {'pid': 2}, 'gpu-host': {'pid': 3},
                                         'web-panel': {'pid': 4}}
            session.alive.side_effect = lambda _proc: not (base / 'cold/session-before-stop.json').exists()
            collector = unittest.mock.Mock(returncode=0); collector.poll.return_value = None
            status = {'connected': True, 'encoder': 'cpp', 'frames': 1,
                      'stream_id': 'stream-a', 'connection_generation': 2}
            browser = {'events': [], 'stream_id': 'stream-a', 'connection_generation': 2,
                       'home_b_host_received_monotonic_ns': 3_000_000_000,
                       'timing_semantics': 'host receipt upper bound'}
            def execute(action, *_args):
                if action == 'stop':
                    (base / 'cold/session-before-stop.json').write_text('{}')
                return 0
            def alive(_process):
                return not (base / 'cold/session-before-stop.json').exists()
            with patch.object(runner, 'LogPump') as pump_cls, \
                 patch.object(runner, 'start_collector', return_value=collector), \
                 patch.object(runner, 'execute_session', side_effect=execute), \
                 patch.object(runner, 'LinuxSession', return_value=session), \
                 patch.object(session, 'alive', side_effect=alive), \
                 patch.object(runner, 'panel_status', return_value=status), \
                 patch.object(runner, 'read_browser_observation',
                              side_effect=lambda *_args: browser if clock.now >= 3 else None), \
                 patch.object(runner.safety, 'terminate'), \
                 patch.object(runner.time, 'monotonic', side_effect=clock.monotonic), \
                 patch.object(runner.time, 'monotonic_ns', side_effect=clock.monotonic_ns), \
                 patch.object(runner.time, 'sleep', side_effect=clock.sleep):
                pump_cls.return_value.overflow = False
                result = runner.observe_boot(args, {}, state, 'cold')
            self.assertIsNone(result['home_response_ns'])
            self.assertEqual(result['browser_home_response_ns'], 3_000_000_000)
            self.assertEqual(result['soak_started_ns'], 3_000_000_000)
            self.assertEqual(result['soak_ends_at_ns'], 33_000_000_000)
            self.assertEqual(result['browser_observation'], browser)

    def _run_soak_after_b_case(self, scenario, expected_error=None):
        class Clock:
            now = 0.0
            def monotonic(self): return self.now
            def monotonic_ns(self): return int(self.now * 1_000_000_000)
            def sleep(self, duration): self.now += duration

        clock = Clock()
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            state = base / 'state'; state.mkdir()
            args = argparse.Namespace(output=base, boot_seconds=300, soak_seconds=30,
                                      web_port=32101, log_mib=1, mode='private',
                                      require_home_marker=False, observe_home=True, soak_after_b=True)
            session = unittest.mock.Mock()
            session.load.return_value = {'ikernel': {'pid': 2}, 'gpu-host': {'pid': 3},
                                         'web-panel': {'pid': 4}}
            session.alive.side_effect = lambda _proc: not (base / 'cold/session-before-stop.json').exists()
            collector = unittest.mock.Mock(returncode=0)
            collector.poll.return_value = None
            status = {'connected': True, 'encoder': 'cpp', 'frames': 1,
                      'stream_id': 'stream-a', 'connection_generation': 2}
            def panel(_port):
                if clock.now < 45:
                    return None
                if scenario == 'stream-change' and clock.now > 140:
                    return {**status, 'stream_id': 'stream-b', 'connection_generation': 3}
                return status
            def observe(*_args):
                clock.now = 140.0
                if scenario == 'timeout':
                    return {'outcome': 'timeout'}, None, None, None
                a = {'confirmed': {'stream': 'stream-a', 'generation': 2, 'revision': 10}}
                b = {'confirmed': {'stream': 'stream-a', 'generation': 2, 'revision': 11}}
                return {'outcome': 'b_confirmed', 'a': a, 'b': b}, {'stream_id': 'stream-a',
                        'connection_generation': 2}, 45, 140
            def execute(action, *_args):
                if action == 'stop':
                    (base / 'cold/session-before-stop.json').write_text('{}')
                return 0
            alive_checks = 0
            def alive(proc):
                nonlocal alive_checks
                alive_checks += 1
                if scenario == 'process-dead' and clock.now >= 140 and alive_checks > 3:
                    return False
                return not (base / 'cold/session-before-stop.json').exists()

            with patch.object(runner, 'LogPump') as pump_cls, \
                 patch.object(runner, 'start_collector', return_value=collector), \
                 patch.object(runner, 'execute_session', side_effect=execute) as execute_mock, \
                 patch.object(runner, 'LinuxSession', return_value=session), \
                 patch.object(session, 'alive', side_effect=alive), \
                 patch.object(runner, 'panel_status', side_effect=panel), \
                 patch.object(runner, 'run_home_observer', side_effect=observe), \
                 patch.object(runner.safety, 'terminate'), \
                 patch.object(runner.time, 'monotonic', side_effect=clock.monotonic), \
                 patch.object(runner.time, 'monotonic_ns', side_effect=clock.monotonic_ns), \
                 patch.object(runner.time, 'sleep', side_effect=clock.sleep):
                pump_cls.return_value.overflow = False
                if expected_error:
                    with self.assertRaisesRegex(RuntimeError, expected_error):
                        runner.observe_boot(args, {}, state, 'cold')
                else:
                    result = runner.observe_boot(args, {}, state, 'cold')
                    self.assertEqual(result['soak_started_ns'], 140_000_000_000)
                    self.assertEqual(result['soak_ends_at_ns'], 170_000_000_000)
                    self.assertEqual(result['soak_ended_ns'], 170_000_000_000)
                    self.assertTrue(result['soak_completed'])
            self.assertEqual([call.args[0] for call in execute_mock.call_args_list],
                             ['start', 'stop'])


@unittest.skipUnless(__import__('os').environ.get('IDROID_TEST_USERNS'), 'set IDROID_TEST_USERNS for namespace test')
class UiNamespaceTest(unittest.TestCase):
    def test_two_boots_share_overlay_source_stays_readonly(self):
        import os
        import subprocess
        with tempfile.TemporaryDirectory(prefix='idroid-ui-overlay-') as temp:
            base = Path(temp)
            source, output = base / 'source', base / 'output'
            source.mkdir(); output.mkdir(); (output / 'cache').mkdir()
            (base / 'disks').mkdir()
            (base / 'disks/disk0s1').write_bytes(b'original disk')
            (source / 'value').write_text('original')
            test = base / 'test_namespace.py'
            test.write_text("""import argparse, os, pathlib, sys
sys.path.insert(0, sys.argv[1])
from scripts import validate_async_ui as r
source, output = pathlib.Path(sys.argv[2]), pathlib.Path(sys.argv[3])
args = argparse.Namespace(source=source, output=output, overlay_mib=64,
 qemu=pathlib.Path('/bin/true'), ikernel=pathlib.Path('/bin/true'), helper=pathlib.Path('/bin/true'),
 gpu_host=pathlib.Path('/bin/true'), gpu_bundle=source, panel_encoder=pathlib.Path('/bin/true'), writer=pathlib.Path('/bin/true'),
 cache_mib=16, log_mib=1, boots=2, panel_port=31000, web_port=31001, mode='async')
def boot(args, env, state, name):
 assert int(pathlib.Path('/proc/self/stat').read_text().split(' ', 1)[0]) == os.getpid() == 1
 try:
  (source / 'value').write_text('bad')
  raise AssertionError('source writable')
 except OSError:
  pass
 value = output / 'merged/value'
 if name == 'cold':
  assert value.read_text() == 'original'
  value.write_text('changed')
  disk = output / 'disks/disk0s1'
  assert disk.read_bytes() == b'original disk'
  disk.write_bytes(b'private disk')
 else:
  assert value.read_text() == 'changed'
  assert (output / 'disks/disk0s1').read_bytes() == b'private disk'
 assert env['IDROID_SESSION_TB_WRITER'].endswith('writer-wrapper')
 return {'phase': name}
r.observe_boot = boot
r.available_ports = lambda *a: None
r.inner(args)
""")
            cmd = ['unshare', '--user', '--map-root-user', '--mount', '--pid', '--fork',
                   '--kill-child', '--mount-proc', '/usr/bin/python3', str(test),
                   str(runner.ROOT), str(source), str(output)]
            completed = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            self.assertEqual((source / 'value').read_text(), 'original')
            self.assertEqual((base / 'disks/disk0s1').read_bytes(), b'original disk')
            result = json.loads((output / 'result.json').read_text())
            self.assertEqual([x['phase'] for x in result['boots']], ['cold', 'warm'])
            self.assertFalse((output / 'overlay/upper').exists())

    def test_ikernel_diag_args_flag_validates_and_sets_env_only_when_non_empty(self):
        env = {}
        runner.apply_ikernel_diag_args_env(env, None)
        self.assertNotIn('IDROID_SESSION_IKERNEL_DIAG_ARGS', env)
        runner.apply_ikernel_diag_args_env(env, '   ')
        self.assertNotIn('IDROID_SESSION_IKERNEL_DIAG_ARGS', env)
        runner.apply_ikernel_diag_args_env(env, '--only asd --log missing,path,caller')
        self.assertEqual(
            env['IDROID_SESSION_IKERNEL_DIAG_ARGS'],
            '--only asd --log missing,path,caller',
        )
        with self.assertRaises(ValueError):
            runner.apply_ikernel_diag_args_env(env, '--gpu /tmp/sock')

    def test_exec_page_cache_env_filtering_and_activation_evidence(self):
        parent_env = {
            'PATH': '/usr/bin',
            'IDROID_QEMU_EXEC_PAGE_CACHE': '1',
            'IDROID_QEMU_ACTIVATION_LOG': '/tmp/inherited.log',
            'QEMU_AUDIO_DRV': 'none',
        }
        filtered = runner.filtered_session_environment(parent_env)
        self.assertEqual(filtered, {'PATH': '/usr/bin'})

        with tempfile.TemporaryDirectory() as temp:
            state = Path(temp)
            default_env = runner.session_environment(filtered, state, False, exec_page_cache=False)
            self.assertNotIn('IDROID_QEMU_EXEC_PAGE_CACHE', default_env)
            self.assertNotIn('IDROID_QEMU_ACTIVATION_LOG', default_env)

            enabled_env = runner.session_environment(filtered, state, False, exec_page_cache=True)
            self.assertEqual(enabled_env['IDROID_QEMU_EXEC_PAGE_CACHE'], '1')
            self.assertEqual(enabled_env['IDROID_QEMU_ACTIVATION_LOG'], str(state / 'qemu-activation.log'))

            missing = runner.read_activation_evidence(state)
            self.assertFalse(missing['log_present'])
            self.assertFalse(missing['exec_page_cache_confirmed'])

            (state / 'qemu-activation.log').write_text('exec_page_cache=0\n', encoding='utf-8')
            unconfirmed = runner.read_activation_evidence(state)
            self.assertTrue(unconfirmed['log_present'])
            self.assertFalse(unconfirmed['exec_page_cache_confirmed'])

            (state / 'qemu-activation.log').write_text('exec_page_cache=1\n', encoding='utf-8')
            confirmed = runner.read_activation_evidence(state)
            self.assertTrue(confirmed['log_present'])
            self.assertTrue(confirmed['exec_page_cache_confirmed'])

    def test_hybrid_shared_jit_env_filtering_and_activation_evidence(self):
        parent_env = {
            'PATH': '/usr/bin',
            'IDROID_QEMU_HYBRID_SHARED_JIT': '/tmp/inherited-jit',
            'IDROID_QEMU_ACTIVATION_LOG': '/tmp/inherited.log',
            'QEMU_AUDIO_DRV': 'none',
        }
        filtered = runner.filtered_session_environment(parent_env)
        self.assertEqual(filtered, {'PATH': '/usr/bin'})

        with tempfile.TemporaryDirectory() as temp:
            state = Path(temp)
            default_env = runner.session_environment(filtered, state, False, hybrid_shared_jit=False)
            self.assertNotIn('IDROID_QEMU_HYBRID_SHARED_JIT', default_env)
            self.assertNotIn('IDROID_QEMU_ACTIVATION_LOG', default_env)

            enabled_env = runner.session_environment(filtered, state, False, hybrid_shared_jit=True)
            jit_dir = state / 'hybrid-shared-jit'
            self.assertTrue(jit_dir.is_dir())
            self.assertEqual(jit_dir.stat().st_mode & 0o777, 0o700)
            self.assertEqual(enabled_env['IDROID_QEMU_HYBRID_SHARED_JIT'], str(jit_dir))
            self.assertEqual(enabled_env['IDROID_QEMU_ACTIVATION_LOG'], str(state / 'qemu-activation.log'))

            missing = runner.read_activation_evidence(state)
            self.assertFalse(missing['log_present'])
            self.assertFalse(missing['hybrid_shared_jit_confirmed'])

            (state / 'qemu-activation.log').write_text('hybrid_shared_jit=0\n', encoding='utf-8')
            unconfirmed = runner.read_activation_evidence(state)
            self.assertTrue(unconfirmed['log_present'])
            self.assertFalse(unconfirmed['hybrid_shared_jit_confirmed'])

            (state / 'qemu-activation.log').write_text('hybrid_shared_jit=1\n', encoding='utf-8')
            confirmed = runner.read_activation_evidence(state)
            self.assertTrue(confirmed['log_present'])
            self.assertTrue(confirmed['hybrid_shared_jit_confirmed'])


if __name__ == '__main__':
    unittest.main()
