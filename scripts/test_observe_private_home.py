# SPDX-License-Identifier: GPL-3.0-or-later
import io
from pathlib import Path
import tempfile
import unittest

from PIL import Image
from scripts import observe_private_home as observer


def jpeg(color):
    out = io.BytesIO()
    Image.new('RGB', (100, 100), color).save(out, format='JPEG')
    return out.getvalue()


class Clock:
    def __init__(self): self.now = 1000
    def __call__(self): return self.now
    def sleep(self, seconds): self.now += int(seconds * 1e9)


class Transport:
    def __init__(self, frames): self.frames, self.swipes = iter(frames), []
    def frame(self):
        value = next(self.frames)
        if isinstance(value, Exception): raise value
        return value
    def swipe(self): self.swipes.append(observer.GESTURE.copy())


def frame(rev, color, stream='s', gen=1, stamp=1000):
    return ({'stream': stream, 'generation': gen, 'revision': rev, 'published_ns': stamp}, jpeg(color))


class ObserveTest(unittest.TestCase):
    def test_stable_scene_can_confirm_static_b_after_input(self):
        frames = [frame(1, 'red')] * 3 + [frame(2, 'blue', stamp=300_001_000)] * 3
        clock = Clock()
        transport = Transport(frames)
        with tempfile.TemporaryDirectory() as temp:
            result = observer.observe(transport, self.refs, (100, 100), Path(temp), 900,
                                      2, .1, swipe=True, stable_scene_seconds=.2,
                                      clock=clock, sleep=clock.sleep)
        self.assertEqual(result['outcome'], 'b_confirmed')
        self.assertEqual(result['confirmation_mode'], 'stable_scene')
        self.assertEqual(result['b']['first']['revision'], result['b']['confirmed']['revision'])
        self.assertGreater(result['b']['readiness_upper_bound_ns'], result['b']['first']['published_ns'])
        self.assertEqual(len(transport.swipes), 1)

    def test_stable_scene_rejects_b_published_before_swipe(self):
        frames = [frame(1, 'red')] * 3 + [frame(2, 'blue', stamp=1001)] * 10
        clock = Clock()
        with tempfile.TemporaryDirectory() as temp:
            result = observer.observe(Transport(frames), self.refs, (100, 100), Path(temp), 900,
                                      .8, .1, swipe=True, stable_scene_seconds=.2,
                                      clock=clock, sleep=clock.sleep)
        self.assertEqual(result['outcome'], 'timeout')
        self.assertIsNone(result['b'])

    def setUp(self):
        self.refs = [observer.features(Image.new('RGB', (100, 100), c)) for c in ('red', 'blue')]

    def run_case(self, frames, swipe=False, timeout=2):
        clock = Clock()
        transport = Transport(frames)
        with tempfile.TemporaryDirectory() as temp:
            result = observer.observe(transport, self.refs, (100, 100), Path(temp), 900,
                                      timeout, .1, swipe=swipe, clock=clock, sleep=clock.sleep)
            files = {p.name for p in Path(temp).iterdir()}
        return result, transport, files

    def test_distinct_frames_confirm_a_and_b_with_source_times(self):
        frames = [frame(1, 'red'), frame(1, 'red'), frame(2, 'red', stamp=1001),
                  frame(3, 'blue', stamp=300000999), frame(4, 'blue', stamp=400000999)]
        result, t, files = self.run_case(frames, swipe=True)
        self.assertEqual(result['outcome'], 'b_confirmed')
        self.assertEqual(result['a']['first']['published_ns'], 1000)
        self.assertEqual(result['b']['confirmed']['revision'], 4)
        self.assertEqual(result['b']['readiness_upper_bound_ns'], result['b']['confirmed']['published_ns'])
        self.assertEqual(t.swipes, [{'x0': .82, 'y0': .585, 'x1': .18, 'y1': .585, 'duration': .6}])
        self.assertEqual(result['duplicate_polls'], 1)
        self.assertTrue({'a-first.jpg', 'a-confirmed.jpg', 'b-first.jpg', 'b-confirmed.jpg'} <= files)

    def test_delayed_retry_requires_two_a_frames_and_then_confirms_b(self):
        frames = [frame(1, 'red'), frame(2, 'red'),
                  frame(3, 'red', stamp=150_000_000), frame(4, 'red', stamp=200_000_000),
                  frame(5, 'red', stamp=250_000_000),
                  frame(6, 'blue', stamp=450_000_000), frame(7, 'blue', stamp=500_000_000)]
        clock = Clock()
        transport = Transport(frames)
        with tempfile.TemporaryDirectory() as temp:
            result = observer.observe(transport, self.refs, (100, 100), Path(temp), 900,
                                      2, .1, swipe=True, retry_swipe_seconds=.15,
                                      clock=clock, sleep=clock.sleep)
        self.assertEqual(result['outcome'], 'b_confirmed')
        self.assertEqual(len(result['swipe_attempts']), 2)
        first, second = result['swipe_attempts']
        self.assertGreaterEqual(second['dispatch_ns'] - first['completed_ns'], 150_000_000)
        self.assertTrue(all(attempt['success'] for attempt in result['swipe_attempts']))
        self.assertIs(result['swipe'], first)

    def test_fresh_frame_retry_does_not_retry_on_frozen_a(self):
        frames = [frame(1, 'red')] * 20
        clock = Clock()
        transport = Transport(frames)
        with tempfile.TemporaryDirectory() as temp:
            result = observer.observe(transport, self.refs, (100, 100), Path(temp), 900,
                                      1.0, .1, swipe=True, retry_swipe_seconds=.15,
                                      stable_scene_seconds=.2, retry_requires_fresh_frame=True,
                                      clock=clock, sleep=clock.sleep)
        self.assertEqual(result['outcome'], 'timeout')
        self.assertEqual(len(transport.swipes), 1)
        first = result['swipe_attempts'][0]
        self.assertEqual(first['frame_baseline']['revision'], 1)
        self.assertTrue(result['config']['retry_requires_fresh_frame'])

    def test_fresh_stable_a_can_retry_and_normal_b_still_confirms(self):
        frames = ([frame(1, 'red')] * 3 +
                  [frame(2, 'red', stamp=300_001_000)] * 4 +
                  [frame(3, 'blue', stamp=700_001_000)] * 4)
        clock = Clock()
        transport = Transport(frames)
        with tempfile.TemporaryDirectory() as temp:
            result = observer.observe(transport, self.refs, (100, 100), Path(temp), 900,
                                      1.5, .1, swipe=True, retry_swipe_seconds=.15,
                                      stable_scene_seconds=.2, retry_requires_fresh_frame=True,
                                      clock=clock, sleep=clock.sleep)
        self.assertEqual(result['outcome'], 'b_confirmed')
        self.assertEqual(len(transport.swipes), 2)
        first, second = result['swipe_attempts']
        self.assertEqual(first['frame_baseline']['revision'], 1)
        self.assertGreater(second['frame_baseline']['revision'], first['frame_baseline']['revision'])
        self.assertGreater(second['dispatch_ns'], first['completed_ns'])
        self.assertEqual(result['b']['first']['revision'], 3)

    def test_wrong_scene_resets_confirmation_and_timeout(self):
        result, t, _ = self.run_case([frame(1, 'red'), frame(2, 'blue', stamp=1001)] +
                                     [frame(2, 'blue', stamp=1001)] * 30, timeout=.5)
        self.assertEqual(result['outcome'], 'timeout')
        self.assertIsNone(result['a'])
        self.assertEqual(t.swipes, [])

    def test_timeout_saves_bounded_last_unmatched_frame_scores_and_config(self):
        clock = Clock()
        frames = [frame(i, 'yellow', stamp=1000 + i) for i in range(1, 4)]
        raw = frames[-1][1]
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp)
            result = observer.observe(Transport(frames), self.refs, (100, 100), output,
                                      900, .25, .1, swipe=True,
                                      retry_swipe_seconds=3.0, stable_scene_seconds=1.0,
                                      clock=clock, sleep=clock.sleep,
                                      reference_sha256=['hash-a', 'hash-b'])
            diagnostic = result['last_unmatched']
            self.assertEqual((output / 'last-unmatched.jpg').read_bytes(), raw)
            self.assertEqual(diagnostic['target'], 'a')
            self.assertIsNone(diagnostic['classified_scene'])
            self.assertEqual(diagnostic['revision'], 3)
            self.assertEqual(len(diagnostic['distances']), 2)
            self.assertEqual(result['config']['reference_sha256'], ['hash-a', 'hash-b'])
            self.assertEqual(result['config']['interval_s'], .1)
            self.assertEqual(result['config']['retry_swipe_seconds'], 3.0)
            self.assertFalse(result['config']['retry_requires_fresh_frame'])
            self.assertEqual(result['config']['stable_scene_seconds'], 1.0)
            saved = __import__('json').loads((output / 'observation.json').read_text())
            self.assertEqual(saved['last_unmatched'], diagnostic)
            config = __import__('json').loads((output / 'config.json').read_text())
            self.assertEqual(config['reference_sha256'], ['hash-a', 'hash-b'])

    def test_timeout_without_unmatched_frame_does_not_write_diagnostic_image(self):
        clock = Clock()
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp)
            result = observer.observe(Transport([frame(1, 'red')] * 10), self.refs,
                                      (100, 100), output, 900, .25, .1,
                                      clock=clock, sleep=clock.sleep)
            self.assertEqual(result['outcome'], 'timeout')
            self.assertNotIn('last_unmatched', result)
            self.assertFalse((output / 'last-unmatched.jpg').exists())

    def test_reconnect_or_error_stops_without_input(self):
        for second in (frame(2, 'red', gen=2, stamp=1001), OSError('unavailable')):
            with self.subTest(second=second):
                result, t, _ = self.run_case([frame(1, 'red'), second], swipe=True)
                self.assertIn(result['outcome'], ('stream_changed_or_revision_regressed', 'observation_interrupted'))
                self.assertEqual(t.swipes, [])

    def test_stale_timestamp_and_duplicate_revision_not_accepted(self):
        result, t, _ = self.run_case([frame(1, 'red', stamp=899)] + [frame(1, 'red')] * 20, timeout=.5)
        self.assertEqual(result['outcome'], 'timeout')
        self.assertIsNone(result['a'])
        self.assertEqual(t.swipes, [])

    def test_single_static_frame_distinct_mode_does_not_confirm(self):
        result, t, _ = self.run_case([frame(1, 'red')] * 10, timeout=.5)
        self.assertEqual(result['outcome'], 'timeout')
        self.assertIsNone(result['a'])
        self.assertEqual(t.swipes, [])

    def test_labeled_image_classification_suite(self):
        from PIL import Image, ImageDraw

        def make_scene(kind, clock_variant=0):
            img = Image.new('RGB', (120, 240), (0, 0, 0))
            draw = ImageDraw.Draw(img)
            if kind == 'black':
                return img
            if kind == 'logo':
                draw.ellipse((45, 95, 75, 125), fill=(245, 245, 245))
                return img
            if kind == 'lock':
                draw.rectangle((0, 0, 120, 240), fill=(15, 25, 55))
                draw.rectangle((30, 30, 90, 55), fill=(230, 230, 230))
                draw.rectangle((50, 180, 70, 200), fill=(200, 200, 200))
                return img
            if kind == 'home_a':
                draw.rectangle((0, 0, 120, 240), fill=(20, 80, 160))
                # Clock/widget region (top) varies with clock_variant
                draw.rectangle((10, 8, 110, 32), fill=(240, 240, 240) if clock_variant == 0 else (40, 40, 40))
                # Stable icon grid + dock
                for x in (15, 50, 85):
                    draw.rectangle((x, 60, x + 22, 82), fill=(220, 60, 60))
                    draw.rectangle((x, 105, x + 22, 127), fill=(60, 220, 60))
                    draw.rectangle((x, 205, x + 22, 227), fill=(230, 230, 90))
                return img
            if kind == 'home_b':
                draw.rectangle((0, 0, 120, 240), fill=(150, 40, 120))
                draw.rectangle((10, 8, 110, 32), fill=(240, 240, 240) if clock_variant == 0 else (30, 30, 30))
                for x in (15, 50, 85):
                    draw.rectangle((x, 60, x + 22, 82), fill=(60, 200, 230))
                    draw.rectangle((x, 105, x + 22, 127), fill=(230, 150, 40))
                    draw.rectangle((x, 205, x + 22, 227), fill=(230, 230, 90))
                return img
            if kind == 'transition':
                return Image.blend(make_scene('home_a', 0), make_scene('home_b', 0), 0.5)
            raise ValueError(kind)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ref_a_path = tmp_path / 'ref_a.png'
            ref_b_path = tmp_path / 'ref_b.png'
            make_scene('home_a', 0).save(ref_a_path)
            make_scene('home_b', 0).save(ref_b_path)
            with Image.open(ref_a_path) as ra, Image.open(ref_b_path) as rb:
                refs = [observer.features(ra), observer.features(rb)]

            for label in ('black', 'logo', 'lock', 'transition'):
                scene, _ = observer.classify(make_scene(label), refs, threshold=20.0, margin=6.0)
                self.assertIsNone(scene, f'{label} should not classify as Home A or B')
            for variant in (0, 1):
                scene_a, _ = observer.classify(make_scene('home_a', variant), refs, threshold=20.0, margin=6.0)
                scene_b, _ = observer.classify(make_scene('home_b', variant), refs, threshold=20.0, margin=6.0)
                self.assertEqual(scene_a, 0)
                self.assertEqual(scene_b, 1)

    def test_boundary_29_99s_vs_30_01s(self):
        refs = [observer.features(Image.new('RGB', (100, 100), c)) for c in ('red', 'blue')]
        # 29.99s confirms within 30.0s timeout
        frames_ok = [
            frame(1, 'red', stamp=1_000_000_000),
            frame(2, 'red', stamp=29_990_000_000),
        ]
        clock_ok = Clock()
        clock_ok.now = 1_000_000_000
        with tempfile.TemporaryDirectory() as tmp:
            t_ok = Transport(frames_ok)
            res_ok = observer.observe(t_ok, refs, (100, 100), Path(tmp), start_ns=900_000_000,
                                      timeout_s=30.0, interval_s=28.99, swipe=False,
                                      clock=clock_ok, sleep=clock_ok.sleep)
        self.assertEqual(res_ok['outcome'], 'a_confirmed')

        # 30.01s exceeds 30.0s timeout before second frame
        frames_late = [
            frame(1, 'red', stamp=1_000_000_000),
            frame(2, 'red', stamp=30_010_000_000),
        ]
        clock_late = Clock()
        clock_late.now = 1_000_000_000
        with tempfile.TemporaryDirectory() as tmp:
            t_late = Transport(frames_late)
            res_late = observer.observe(t_late, refs, (100, 100), Path(tmp), start_ns=900_000_000,
                                        timeout_s=30.0, interval_s=30.01, swipe=False,
                                        clock=clock_late, sleep=clock_late.sleep)
        self.assertEqual(res_late['outcome'], 'timeout')

    def test_observer_on_off_overhead(self):
        import time as real_time
        refs = [observer.features(Image.new('RGB', (100, 100), c)) for c in ('red', 'blue')]
        frames = [frame(i + 1, 'blue', stamp=1000 + i) for i in range(20)]
        t_off = Transport(frames)
        wall_off_0 = real_time.monotonic()
        cpu_off_0 = real_time.process_time()
        for _ in range(20):
            t_off.frame()
        wall_off = real_time.monotonic() - wall_off_0
        cpu_off = real_time.process_time() - cpu_off_0

        clock_on = Clock()
        t_on = Transport(frames)
        with tempfile.TemporaryDirectory() as tmp:
            wall_on_0 = real_time.monotonic()
            cpu_on_0 = real_time.process_time()
            res = observer.observe(t_on, refs, (100, 100), Path(tmp), start_ns=900,
                                   timeout_s=5.0, interval_s=0.1, swipe=False,
                                   clock=clock_on, sleep=clock_on.sleep)
            wall_on = real_time.monotonic() - wall_on_0
            cpu_on = real_time.process_time() - cpu_on_0
        self.assertGreaterEqual(res['polls'], 20)
        self.assertLess((wall_on - wall_off) / 20, 0.05)
        self.assertLess((cpu_on - cpu_off) / 20, 0.05)


if __name__ == '__main__': unittest.main()
