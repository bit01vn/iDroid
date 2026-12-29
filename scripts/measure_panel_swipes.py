#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Measure server-frame responses to Home swipes with local reference images.

This observes JPEGs on the host, not browser display or input-to-glass latency.
"""
import argparse
import io
import json
from pathlib import Path
import threading
import time
import urllib.request

from PIL import Image, ImageChops, ImageStat


def crop_image(image):
    image = image.convert('RGB')
    w, h = image.size
    return image.crop((int(w * .10), int(h * .58), int(w * .90), int(h * .80))).resize((96, 32))


def distance(left, right):
    return sum(ImageStat.Stat(ImageChops.difference(left, right)).mean) / 3


def fetch_image(base):
    with urllib.request.urlopen(base + '/frame.jpg', timeout=4) as response:
        with Image.open(io.BytesIO(response.read())) as image:
            return image.size, crop_image(image)


def classify(frame, references):
    values = [distance(frame, reference) for reference in references]
    winner = 0 if values[0] < values[1] else 1
    return winner if values[winner] < 20 and values[winner] + 6 < values[1 - winner] else None


def send_swipe(base, expected):
    payload = {'x0': .82 if expected else .18, 'y0': .81,
               'x1': .18 if expected else .82, 'y1': .81, 'duration': .6}
    request = urllib.request.Request(base + '/api/swipe', data=json.dumps(payload).encode(),
                                     headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=8) as response:
        if response.status != 204:
            raise RuntimeError(f'swipe returned HTTP {response.status}')


def run(base, references, dimensions, count):
    size, before = fetch_image(base)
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
                size, before = fetch_image(base)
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
            try:
                while time.monotonic_ns() - started < 8_000_000_000:
                    if failures and not thread.is_alive():
                        break
                    size, frame = fetch_image(base)
                    if size != dimensions:
                        raise RuntimeError('frame dimensions changed')
                    elapsed = (time.monotonic_ns() - started) / 1e9
                    if first is None and distance(frame, before) > 7:
                        first = elapsed
                    if not thread.is_alive() and classify(frame, references) == expected:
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
                            'first_changed_server_s': first, 'scene_ready_server_s': ready,
                            'errors': failures})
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
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + '\n')
    if len(result['swipes']) != args.count or any(x['scene_ready_server_s'] is None or x['errors'] for x in result['swipes']):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
