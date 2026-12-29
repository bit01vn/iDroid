#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Measure server-frame responses to Home swipes with local reference images.

This observes JPEGs on the host, not browser display or input-to-glass latency.
"""
import argparse
import io
import hashlib
import json
from pathlib import Path
import threading
import time
import urllib.request

from PIL import Image
from scene_recognition import crop_image, distance, classify, parse_identity, SceneConfirmation


def published_before_dispatch(identity, dispatch_ns):
    return identity is not None and identity.published_ns < dispatch_ns


def fetch_image(base, timeout=4):
    with urllib.request.urlopen(base + '/frame.jpg', timeout=timeout) as response:
        identity = parse_identity(response.headers)
        with Image.open(io.BytesIO(response.read())) as image:
            return image.size, crop_image(image), identity


def send_swipe(base, expected, timeout=8):
    payload = {'x0': .82 if expected else .18, 'y0': .81,
               'x1': .18 if expected else .82, 'y1': .81, 'duration': .6}
    request = urllib.request.Request(base + '/api/swipe', data=json.dumps(payload).encode(),
                                     headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        if response.status != 204:
            raise RuntimeError(f'swipe returned HTTP {response.status}')


def run(base, references, dimensions, count, trial_budget_s=8):
    size, before, identity = fetch_image(base)
    if size != dimensions or classify(before, references) != 0:
        raise RuntimeError('guest is not on reference page 1')
    stop = threading.Event()
    frames, errors, results = {}, [], []
    lock = threading.Lock()
    def collect():
        while not stop.is_set():
            try:
                with urllib.request.urlopen(base + '/api/metrics', timeout=3) as response:
                    received = json.load(response)['recent_frames']
                    with lock:
                        for frame in received:
                            frames[frame['monotonic_ns']] = frame
            except Exception as error:
                with lock:
                    errors.append(str(error))
            stop.wait(.2)
    collector = threading.Thread(target=collect, daemon=True)
    collector.start()
    started_run = time.monotonic_ns()
    try:
        for i in range(count):
            expected = (i + 1) % 2
            try:
                size, before, identity = fetch_image(base)
                if size != dimensions or classify(before, references) != 1 - expected:
                    raise RuntimeError(f'unexpected starting scene at swipe {i}')
            except Exception as error:
                results.append({'iteration': i, 'started_ns': time.monotonic_ns(),
                                'expected_page': expected + 1, 'first_changed_server_s': None,
                                'scene_ready_server_s': None, 'errors': [str(error)]})
                break
            # The observer is armed before input dispatch. Both workers share one
            # deadline; a timed-out worker makes the action state uncertain, so
            # this run must stop even if the remote endpoint later completes it.
            armed, dispatched, stop_observer = threading.Event(), threading.Event(), threading.Event()
            action_done, observation_done = threading.Event(), threading.Event()
            failures = []
            confirmation = SceneConfirmation(expected, identity)
            observation = {'first': None, 'ready': None, 'identity_missing': identity is None}
            action = {'completed_ns': None, 'success': False}
            started = None
            deadline = None

            def observe():
                armed.set()
                dispatched.wait()
                try:
                    while not stop_observer.is_set():
                        remaining = (deadline - time.monotonic_ns()) / 1e9
                        if remaining <= 0:
                            break
                        size, frame, frame_identity = fetch_image(base, timeout=remaining)
                        now = time.monotonic_ns()
                        if now >= deadline or stop_observer.is_set():
                            break
                        observation['identity_missing'] |= frame_identity is None
                        if size != dimensions:
                            raise RuntimeError('frame dimensions changed')
                        if not published_before_dispatch(frame_identity, started):
                            elapsed = (now - started) / 1e9
                            if observation['first'] is None and distance(frame, before) > 7:
                                observation['first'] = elapsed
                            if confirmation.observe(frame_identity, classify(frame, references), elapsed):
                                observation['ready'] = elapsed
                                break
                        stop_observer.wait(min(.1, max(0, (deadline - time.monotonic_ns()) / 1e9)))
                except Exception as error:
                    failures.append(str(error))
                finally:
                    observation_done.set()

            def worker():
                try:
                    send_swipe(base, expected, timeout=max(.001, (deadline - time.monotonic_ns()) / 1e9))
                    action['success'] = True
                except Exception as error:
                    failures.append(str(error))
                finally:
                    action['completed_ns'] = time.monotonic_ns()
                    action_done.set()

            started = time.monotonic_ns()
            deadline = started + int(trial_budget_s * 1e9)
            observer = threading.Thread(target=observe, daemon=True)
            observer.start()
            if (not armed.wait(max(0, (deadline - time.monotonic_ns()) / 1e9))
                    or time.monotonic_ns() >= deadline):
                stop_observer.set()
                dispatched.set()
                results.append({'iteration': i, 'started_ns': started, 'dispatch_ns': None,
                                'action_completed_ns': None, 'action_success': False,
                                'expected_page': expected + 1, 'first_changed_server_s': None,
                                'scene_first_match_server_s': None, 'scene_ready_server_s': None,
                                'errors': ['observer failed to arm before deadline']})
                break
            started = time.monotonic_ns()
            thread = threading.Thread(target=worker, daemon=True)
            dispatched.set()
            thread.start()
            while time.monotonic_ns() < deadline:
                if action_done.is_set() and (not action['success'] or observation_done.is_set()):
                    break
                stop_observer.wait(min(.01, max(0, (deadline - time.monotonic_ns()) / 1e9)))
            stop_observer.set()
            remaining = max(0, (deadline - time.monotonic_ns()) / 1e9)
            observer.join(timeout=remaining)
            remaining = max(0, (deadline - time.monotonic_ns()) / 1e9)
            thread.join(timeout=remaining)
            if thread.is_alive():
                failures.append('swipe worker did not finish; action state uncertain')
            if observer.is_alive():
                failures.append('observation worker did not finish')
            ready = (observation['ready'] if action['success'] and action['completed_ns'] is not None
                     and action['completed_ns'] <= deadline else None)
            results.append({'iteration': i, 'started_ns': started, 'dispatch_ns': started,
                            'action_completed_ns': action['completed_ns'], 'action_success': action['success'],
                            'expected_page': expected + 1,
                            'first_changed_server_s': observation['first'],
                            'scene_first_match_server_s': confirmation.first_match,
                            'scene_ready_server_s': ready,
                            'frame_identity_missing': observation['identity_missing'], 'errors': list(failures)})
            if thread.is_alive() or observer.is_alive() or failures or ready is None:
                break
            time.sleep(.7)
    finally:
        ended_run = time.monotonic_ns()
        stop.set()
        collector.join(timeout=.1)
    with lock:
        filtered = [v for k, v in frames.items() if started_run <= k <= ended_run]
        metric_errors = list(errors)
    if collector.is_alive():
        metric_errors.append('metrics worker did not finish')
    return {'schema_version': 2, 'swipes': results, 'frames': filtered,
            'metrics_errors': metric_errors, 'metrics_available': bool(filtered)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference-page1', type=Path, required=True)
    parser.add_argument('--reference-page2', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--panel-url', default='http://127.0.0.1:8080')
    parser.add_argument('--count', type=int, default=20)
    parser.add_argument('--reference-locale', default='unknown')
    parser.add_argument('--reference-layout', default='unknown')
    args = parser.parse_args()
    if not 1 <= args.count <= 100:
        parser.error('count must be between 1 and 100')
    references, sizes = [], []
    for path in (args.reference_page1, args.reference_page2):
        with Image.open(path) as image:
            sizes.append(image.size)
            references.append(crop_image(image))
    if sizes[0] != sizes[1] or min(sizes[0]) < 96 or distance(*references) <= 12:
        parser.error('reference images must have matching dimensions and distinct scenes')
    result = run(args.panel_url.rstrip('/'), references, sizes[0], args.count)
    result['reference_set'] = {
        'version': 1, 'dimensions': sizes[0], 'locale': args.reference_locale,
        'layout': args.reference_layout, 'crop': [0.10, 0.58, 0.90, 0.80],
        'resize': [96, 32], 'threshold': 20, 'margin': 6,
        'sha256': [hashlib.sha256(path.read_bytes()).hexdigest()
                   for path in (args.reference_page1, args.reference_page2)],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + '\n')
    if len(result['swipes']) != args.count or any(x['scene_ready_server_s'] is None or x['errors'] for x in result['swipes']):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
