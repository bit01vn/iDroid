#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Opt-in, server-frame template observer for a Private Home boot trial.

Template matching is provisional evidence, not browser presentation or P3 acceptance.
"""
import argparse
import hashlib
import io
import json
from pathlib import Path
import time
import urllib.request

from PIL import Image, ImageChops, ImageStat

# Stable icons and dock only; exclude status bar, clock, and dynamic widgets.
REGIONS = ((.54, .35, .84, .55), (.15, .59, .84, .79), (.03, .93, .96, .985))
# Match the web panel's pageSwipe control. The lower .81 track can overlap
# Home's bottom-edge gesture region and does not reproduce the manual page swipe.
GESTURE = {'x0': .82, 'y0': .585, 'x1': .18, 'y1': .585, 'duration': .6}


def sha256_files(paths):
    """Return SHA256 digests for the reference files in their given order."""
    return [hashlib.sha256(Path(path).read_bytes()).hexdigest() for path in paths]


def features(image):
    image = image.convert('RGB')
    w, h = image.size
    return [image.crop((int(l*w), int(t*h), int(r*w), int(b*h))).resize((160, 48))
            for l, t, r, b in REGIONS]


def score(a, b):
    return sum(sum(ImageStat.Stat(ImageChops.difference(x, y)).mean) / 3
               for x, y in zip(a, b)) / len(a)


def classify(image, refs, threshold, margin):
    f = features(image)
    scores = [score(f, r) for r in refs]
    order = sorted(range(2), key=lambda i: scores[i])
    return (order[0] if scores[order[0]] < threshold and
            scores[order[0]] + margin < scores[order[1]] else None), scores


class HttpTransport:
    def __init__(self, base):
        self.base = base.rstrip('/')

    def metrics(self):
        with urllib.request.urlopen(self.base + '/api/metrics', timeout=2) as r:
            data = json.loads(r.read(262145))
        return data.get('panel', data)

    def frame(self):
        # Bracket the image to reject a connection generation change during fetch.
        before = self.metrics()
        with urllib.request.urlopen(self.base + '/frame.jpg', timeout=2) as r:
            raw = r.read(8 * 1024 * 1024 + 1)
            headers = r.headers
        after = self.metrics()
        if len(raw) > 8 * 1024 * 1024:
            raise ValueError('frame too large')
        identity = {'stream': headers['X-Frame-Stream'],
                    'revision': int(headers['X-Frame-Revision']),
                    'published_ns': int(headers['X-Frame-Monotonic-Ns'])}
        generation = before.get('connection_generation')
        if (before.get('connected') is not True or after.get('connected') is not True or
                before.get('stream_id') != identity['stream'] or
                after.get('stream_id') != identity['stream'] or
                not isinstance(generation, int) or isinstance(generation, bool) or generation < 0 or
                after.get('connection_generation') != generation):
            raise RuntimeError('panel connection changed during fetch')
        identity['generation'] = generation
        return identity, raw

    def swipe(self):
        request = urllib.request.Request(self.base + '/api/swipe',
            data=json.dumps(GESTURE).encode(), headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(request, timeout=4) as response:
            if response.status != 204:
                raise RuntimeError('swipe delivery failed')


def observe(transport, refs, dimensions, output, start_ns, timeout_s, interval_s,
            swipe=False, threshold=20.0, margin=6.0, retry_swipe_seconds=0.0,
            stable_scene_seconds=0.0,
            clock=time.monotonic_ns,
            sleep=time.sleep, reference_sha256=None,
            retry_requires_fresh_frame=False):
    result = {'start_ns': start_ns, 'observer_start_ns': clock(), 'outcome': 'timeout',
              'a': None, 'b': None, 'swipe': None, 'swipe_attempts': [],
              'polls': 0, 'duplicate_polls': 0,
              'poll_errors': 0, 'browser_presentation_ns': None,
              'confirmation_mode': 'stable_scene' if stable_scene_seconds else 'distinct_frames',
              'stable_scene_seconds': stable_scene_seconds,
              'config': {'reference_sha256': reference_sha256,
                         'dimensions': list(dimensions), 'regions': REGIONS,
                         'threshold': threshold, 'margin': margin,
                         'interval_s': interval_s, 'timeout_s': timeout_s,
                         'swipe': swipe, 'retry_swipe_seconds': retry_swipe_seconds,
                         'retry_requires_fresh_frame': retry_requires_fresh_frame,
                         'stable_scene_seconds': stable_scene_seconds},
              'notes': ('Readiness is bounded by the first and confirmed matching server frame publication times; '
                        'polling can miss earlier frames. This is not browser presentation. Swipe HTTP success '
                        'records delivery only, not Home response. Template matches require human validation.')}
    (output / 'config.json').write_text(json.dumps(result['config'], indent=2) + '\n')
    deadline = result['observer_start_ns'] + int(timeout_s * 1e9)
    epoch = None
    last_rev = 0
    last_stamp = 0
    pending = []
    target = 0
    last_unmatched = None
    last_unmatched_raw = None

    def dispatch_swipe():
        attempt = {'dispatch_ns': clock(), 'completed_ns': None, 'success': False,
                   'gesture': GESTURE, 'attempt': len(result['swipe_attempts']) + 1}
        attempt['frame_baseline'] = ({
            'stream': epoch[0], 'generation': epoch[1],
            'revision': last_rev, 'published_ns': last_stamp,
        } if epoch is not None and last_rev > 0 else None)
        result['swipe_attempts'].append(attempt)
        if result['swipe'] is None:
            result['swipe'] = attempt
        try:
            transport.swipe()
            attempt['success'] = True
        finally:
            attempt['completed_ns'] = clock()

    try:
        while clock() < deadline:
            try:
                identity, raw = transport.frame()
                now = clock()
                result['polls'] += 1
                stream, gen, rev, stamp = (identity[k] for k in ('stream', 'generation', 'revision', 'published_ns'))
                if (not isinstance(stream, str) or not stream or not isinstance(gen, int) or isinstance(gen, bool) or gen < 0 or
                    not isinstance(rev, int) or isinstance(rev, bool) or rev <= 0 or
                    not isinstance(stamp, int) or isinstance(stamp, bool) or not start_ns <= stamp <= now):
                    raise ValueError('invalid or stale frame identity')
                if epoch is None:
                    epoch = (stream, gen)
                if epoch != (stream, gen) or rev < last_rev or (rev > last_rev and stamp < last_stamp):
                    result['outcome'] = 'stream_changed_or_revision_regressed'
                    break
                if rev == last_rev:
                    if stamp != last_stamp:
                        result['outcome'] = 'inconsistent_revision'
                        break
                    result['duplicate_polls'] += 1
                    if stable_scene_seconds <= 0:
                        sleep(interval_s)
                        continue
                last_rev, last_stamp = rev, stamp
                with Image.open(io.BytesIO(raw)) as image:
                    if image.size != dimensions:
                        raise ValueError('frame dimensions changed')
                    scene, distances = classify(image, refs, threshold, margin)
                if scene != target:
                    last_unmatched = {
                        'target': 'a' if target == 0 else 'b',
                        'classified_scene': None if scene is None else ('a' if scene == 0 else 'b'),
                        'stream': stream, 'generation': gen, 'revision': rev,
                        'published_ns': stamp, 'observed_ns': now,
                        'distances': [float(value) for value in distances],
                        'image': 'last-unmatched.jpg',
                    }
                    last_unmatched_raw = raw
                if (target == 1 and stamp <= result['swipe_attempts'][-1]['dispatch_ns'] and
                        not (stable_scene_seconds > 0 and scene == 0)):
                    sleep(interval_s)
                    continue
                if target == 1 and scene == 0:
                    attempt = result['swipe_attempts'][-1]
                    baseline = attempt.get('frame_baseline')
                    fresh_for_retry = (not retry_requires_fresh_frame or
                                       (attempt['completed_ns'] is not None and
                                        isinstance(baseline, dict) and
                                        baseline.get('stream') == stream and
                                        baseline.get('generation') == gen and
                                        rev > baseline.get('revision', 0) and
                                        stamp > attempt['completed_ns']))
                    retry_ready = (retry_swipe_seconds > 0 and attempt['success'] and
                                   attempt['completed_ns'] is not None and
                                   now - attempt['completed_ns'] >= int(retry_swipe_seconds * 1e9) and
                                   fresh_for_retry)
                    pending = pending + [(dict(identity, poll_end_ns=now, distances=distances), raw)] if retry_ready else []
                    if (retry_ready and len(pending) >= 2 and
                            (stable_scene_seconds <= 0 or
                             now - pending[0][0]['poll_end_ns'] >= int(stable_scene_seconds * 1e9))):
                        dispatch_swipe()
                        pending = []
                    sleep(interval_s)
                    continue
                if scene != target:
                    pending = []
                else:
                    name = 'a' if target == 0 else 'b'
                    entry = dict(identity, poll_end_ns=now, distances=distances)
                    pending.append((entry, raw))
                    confirmed = (len(pending) >= 2 and
                                 (now - pending[0][0]['poll_end_ns'] >= int(stable_scene_seconds * 1e9)
                                  if stable_scene_seconds else len(pending) == 2))
                    if confirmed:
                        result[name] = {'first': pending[0][0], 'confirmed': pending[-1][0],
                                        'confirmation_observed_ns': now}
                        if target == 1:
                            result[name]['readiness_upper_bound_ns'] = (
                                now if stable_scene_seconds else pending[-1][0]['published_ns'])
                        (output / (name + '-first.jpg')).write_bytes(pending[0][1])
                        (output / (name + '-confirmed.jpg')).write_bytes(pending[-1][1])
                        if target == 1 or not swipe:
                            result['outcome'] = 'b_confirmed' if target else 'a_confirmed'
                            break
                        dispatch_swipe()
                        target, pending = 1, []
            except Exception as exc:
                result['poll_errors'] += 1
                result['last_error'] = str(exc)
                # An unknown connection interval cannot prove stream continuity.
                if epoch is not None:
                    result['outcome'] = 'observation_interrupted'
                    break
            sleep(interval_s)
    finally:
        result['observer_end_ns'] = clock()
        if result['outcome'] == 'timeout' and last_unmatched is not None:
            (output / 'last-unmatched.jpg').write_bytes(last_unmatched_raw)
            result['last_unmatched'] = last_unmatched
        (output / 'observation.json').write_text(json.dumps(result, indent=2) + '\n')
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--url', required=True)
    p.add_argument('--reference-a', type=Path, required=True)
    p.add_argument('--reference-b', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--start-ns', type=int, required=True, help='boot T0, host CLOCK_MONOTONIC ns')
    p.add_argument('--timeout-s', type=float, default=420)
    p.add_argument('--interval-s', type=float, default=.2)
    p.add_argument('--threshold', type=float, default=20)
    p.add_argument('--margin', type=float, default=6)
    p.add_argument('--retry-swipe-seconds', type=float, default=0,
                   help='retry after this delay while A remains confirmed; 0 disables retries')
    p.add_argument('--retry-requires-fresh-frame', action='store_true',
                   help='only retry after a newer A frame published after the previous swipe completed')
    p.add_argument('--swipe', action='store_true', help='send a 600 ms A-to-B swipe after confirming A')
    p.add_argument('--stable-scene-seconds', type=float, default=0,
                   help='confirm a matching scene held for this interval, allowing a static published frame')
    args = p.parse_args()
    if (args.start_ns <= 0 or not 0 < args.timeout_s <= 900 or not .05 <= args.interval_s <= 10 or
            args.threshold <= 0 or args.margin <= 0 or args.retry_swipe_seconds < 0 or
            not 0 <= args.stable_scene_seconds <= 30):
        p.error('invalid timing or classifier arguments')
    if args.retry_swipe_seconds and not args.swipe:
        p.error('--retry-swipe-seconds requires --swipe')
    refs, dimensions, hashes = [], None, []
    for path in (args.reference_a, args.reference_b):
        raw = path.read_bytes()
        hashes.append(hashlib.sha256(raw).hexdigest())
        with Image.open(io.BytesIO(raw)) as image:
            if dimensions is not None and image.size != dimensions:
                p.error('reference dimensions differ')
            dimensions = image.size
            refs.append(features(image))
    if score(*refs) <= args.margin:
        p.error('references are not sufficiently distinct')
    args.output.mkdir(mode=0o700, parents=True, exist_ok=False)
    (args.output / 'config.json').write_text(json.dumps({'reference_sha256': hashes, 'dimensions': dimensions,
        'regions': REGIONS, 'threshold': args.threshold, 'margin': args.margin,
        'interval_s': args.interval_s, 'timeout_s': args.timeout_s, 'swipe': args.swipe,
        'retry_swipe_seconds': args.retry_swipe_seconds,
        'retry_requires_fresh_frame': args.retry_requires_fresh_frame,
        'stable_scene_seconds': args.stable_scene_seconds}, indent=2) + '\n')
    result = observe(HttpTransport(args.url), refs, dimensions, args.output, args.start_ns,
                     args.timeout_s, args.interval_s, args.swipe, args.threshold, args.margin,
                     args.retry_swipe_seconds, args.stable_scene_seconds,
                     reference_sha256=hashes,
                     retry_requires_fresh_frame=args.retry_requires_fresh_frame)
    print(json.dumps(result, indent=2))
    return 0 if result['outcome'] in ('a_confirmed', 'b_confirmed') else 1


if __name__ == '__main__':
    raise SystemExit(main())
