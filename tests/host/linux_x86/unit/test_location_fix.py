# SPDX-License-Identifier: GPL-3.0-or-later
"""Location domain boundaries are independent of any host service."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "docker"))
from idroid_web_panel.location_fix import LocationFix


class LocationFixTest(unittest.TestCase):
    def test_valid_edges(self):
        for latitude, longitude in ((-90, -180), (0, 0), (90, 180)):
            self.assertEqual(LocationFix(latitude, longitude, 10, 1).latitude, latitude)

    def test_invalid_numeric_fields(self):
        for field in range(3):
            for invalid in (True, False, None, "1", [], float("nan"), float("inf"), 10**1000):
                values = [1, 2, 10, 1]
                values[field] = invalid
                with self.subTest(field=field, invalid=str(invalid)[:20]):
                    with self.assertRaises(ValueError):
                        LocationFix(*values)

    def test_invalid_ranges_and_timestamps(self):
        for values in ((91, 0, 1, 1), (0, -181, 1, 1), (0, 0, 0, 1),
                       (0, 0, -1, 1), (0, 0, 1, 0), (0, 0, 1, 2**63),
                       (0, 0, 1, True), (0, 0, 1, 1.5)):
            with self.subTest(values=values):
                with self.assertRaises(ValueError):
                    LocationFix(*values)
