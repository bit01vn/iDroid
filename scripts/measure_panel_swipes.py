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


def fetch_image(base):
    with urllib.request.urlopen(base + '/frame.jpg', timeout=4) as response:
        identity = parse_identity(response.headers)
        with Image.open(io.BytesIO(response.read())) as image:
            return image.size, crop_image(image), identity


def send_swipe(base, expected):
    payload = {'x0': .82 if expected else .18, 'y0': .81,
               'x1': .18 if expected else .82, 'y1': .81, 'duration': .6}
    request = urllib.request.Request(base + '/api/swipe', data=json.dumps(payload).encode(),
                                     headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=8) as response:
        if response.status != 204:
            raise RuntimeError(f'swipe returned HTTP {response.status}')


def run(base, references, dimensions, count):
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
            started = time.monotonic_ns()
            failures = []
            def worker():
                try:
                    send_swipe(base, expected)
                except Exception as error:
                    failures.append(str(error))
            thread = threading.Thread(target=worker, daemon=True)
            thread.start()
            first, ready = None, None
            confirmation = SceneConfirmation(expected, identity)
            identity_missing = identity is None
            try:
                while time.monotonic_ns() - started < 8_000_000_000:
                    if failures and not thread.is_alive():
                        break
                    size, frame, frame_identity = fetch_image(base)
                    identity_missing = identity_missing or frame_identity is None
                    if size != dimensions:
                        raise RuntimeError('frame dimensions changed')
                    # A newer revision may still have been published before
                    # dispatch; it cannot establish a response to this input.
                    if published_before_dispatch(frame_identity, started):
                        time.sleep(.1)
                        continue
                    elapsed = (time.monotonic_ns() - started) / 1e9
                    if first is None and distance(frame, before) > 7:
                        first = elapsed
                    confirmed = confirmation.observe(frame_identity, classify(frame, references), elapsed)
                    if not thread.is_alive() and confirmed:
                        ready = elapsed
                        break
                    time.sleep(.1)
            except Exception as error:
                failures.append(str(error))
            finally:
                thread.join(timeout=9)
            if thread.is_alive():
                failures.append('swipe worker did not finish')
            results.append({'iteration': i, 'started_ns': started, 'expected_page': expected + 1,
                            'first_changed_server_s': first, 'scene_first_match_server_s': confirmation.first_match,
                            'scene_ready_server_s': ready,
                            'frame_identity_missing': identity_missing, 'errors': failures})
            if thread.is_alive() or failures or ready is None:
                break
            time.sleep(.7)
    finally:
        ended_run = time.monotonic_ns()
        stop.set()
        collector.join(timeout=4)
    with lock:
        filtered = [v for k, v in frames.items() if started_run <= k <= ended_run]
        metric_errors = list(errors)
    if collector.is_alive():
        metric_errors.append('metrics worker did not finish')
    return {'swipes': results, 'frames': filtered,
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
