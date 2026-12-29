# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic scene and frame freshness regression tests."""
import unittest

from PIL import Image
from scene_recognition import (FrameIdentity, SceneConfirmation, classify,
                               crop_image, parse_identity)


class SceneTests(unittest.TestCase):
    def test_scene_negatives_and_mask(self):
        refs = [crop_image(Image.new('RGB', (400, 600), c)) for c in ('red', 'blue')]
        red = Image.new('RGB', (400, 600), 'red')
        red.paste('white', (0, 0, 400, 200))
        self.assertEqual(classify(crop_image(red), refs), 0)
        self.assertIsNone(classify(crop_image(Image.new('RGB', (400, 600), 'black')), refs))
        self.assertIsNone(classify(crop_image(Image.new('RGB', (400, 600), (127, 0, 127))), refs))
        self.assertEqual(classify(crop_image(Image.new('RGB', (400, 600), 'blue')), refs), 1)

    def test_multiple_scenes_compare_nearest_competitor(self):
        refs = [crop_image(Image.new('RGB', (400, 600), c)) for c in ('red', 'blue', 'green')]
        self.assertEqual(classify(refs[2], refs), 2)
        self.assertIsNone(classify(refs[0], [refs[0], refs[0], refs[2]]))
        with self.assertRaises(ValueError):
            classify(refs[0], [refs[0]])

    def test_only_distinct_matching_frames_confirm(self):
        frame = lambda n: FrameIdentity('s', n, n)
        checker = SceneConfirmation(1, frame(1))
        self.assertFalse(checker.observe(frame(1), 1, .1))
        self.assertFalse(checker.observe(frame(2), 1, .2))
        self.assertFalse(checker.observe(frame(2), 1, .3))
        self.assertTrue(checker.observe(frame(3), 1, .4))
        self.assertTrue(checker.observe(frame(3), 1, .5))
        self.assertEqual(checker.first_match, .2)

    def test_missing_mismatch_and_restart_break_sequence(self):
        checker = SceneConfirmation(1, FrameIdentity('s', 1, 1))
        self.assertFalse(checker.observe(FrameIdentity('s', 2, 2), 1, .1))
        self.assertFalse(checker.observe(None, 1, .2))
        self.assertFalse(checker.observe(FrameIdentity('s', 3, 3), 1, .3))
        self.assertFalse(checker.observe(FrameIdentity('t', 1, 4), 1, .4))
        self.assertFalse(checker.observe(FrameIdentity('t', 2, 5), 0, .5))
        self.assertFalse(checker.observe(FrameIdentity('t', 3, 6), 1, .6))
        self.assertTrue(checker.observe(FrameIdentity('t', 4, 7), 1, .7))

    def test_invalid_headers_are_unknown(self):
        for h in ({}, {'X-Frame-Stream':'x', 'X-Frame-Revision':'0', 'X-Frame-Monotonic-Ns':'1'},
                  {'X-Frame-Stream':'x', 'X-Frame-Revision':'nan', 'X-Frame-Monotonic-Ns':'1'}):
            self.assertIsNone(parse_identity(h))


if __name__ == '__main__':
    unittest.main()
