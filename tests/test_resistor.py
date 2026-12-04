"""Unit checks for the torch-free parts of the resistor reader.

    python -m unittest discover -s tests -q
"""
import unittest

import cv2
import numpy as np

from resistor_reader.board import find_corners
from resistor_reader.catalog import C, NONE, SLOTS, format_code, nearest_power, ohms, valid_codes
from resistor_reader.decode import best_code
from resistor_reader.measure import MASK_PX, body_geometry


class Catalog(unittest.TestCase):
    def test_known_codes(self):
        self.assertEqual(format_code(["yellow", "violet", "red", "gold"]), "4.7kΩ ±5%")
        self.assertEqual(format_code(["brown", "black", "black", "red", "brown"]), "10kΩ ±1%")
        self.assertAlmostEqual(ohms(["brown", "black", "gold", "gold"]), 1.0)

    def test_codes_are_stocked_values(self):
        codes = valid_codes()
        self.assertAlmostEqual(sum(p for _, p in codes), 1.0)
        for slots, _ in codes:
            names = [n for n in slots if n != NONE]
            self.assertIn(len(names), (4, 5))
            self.assertEqual(len(slots), SLOTS)

    def test_power_from_size(self):
        self.assertEqual(nearest_power(6.2, 2.3)[0]["name"], "1/4 W")
        self.assertEqual(nearest_power(11.0, 4.4)[0]["name"], "1 W")


class Decode(unittest.TestCase):
    def logits_for(self, names):
        z = np.full((SLOTS, NONE + 1), -6.0)
        for k, n in enumerate(names + ["none"] * (SLOTS - len(names))):
            z[k, NONE if n == "none" else C[n]] = 6.0
        return z

    def test_clear_bands_give_that_code(self):
        r = best_code(self.logits_for(["red", "red", "brown", "gold"]))
        self.assertEqual(r["text"], "220Ω ±5%")
        self.assertGreater(r["code_conf"], 0.9)

    def test_invalid_reading_snaps_to_a_stocked_code(self):
        # 29 is not an E24 value, so red-white-red-gold must not come back verbatim
        r = best_code(self.logits_for(["red", "white", "red", "gold"]))
        self.assertNotEqual(r["bands"], ["red", "white", "red", "gold"])
        self.assertIn(tuple(r["slots"]), {s for s, _ in valid_codes()})


class Measure(unittest.TestCase):
    def test_body_length_and_diameter(self):
        prob = np.zeros((3, MASK_PX, MASK_PX), np.float32)
        # 6.4 mm x 2.4 mm body (0.4 mm per mask pixel) rotated 30 degrees, drawn
        # 8x finer and area-averaged so edge pixels carry partial coverage
        fine = np.zeros((MASK_PX * 8, MASK_PX * 8), np.float32)
        box = cv2.boxPoints(((64 * 8 + 3.5, 64 * 8 + 3.5), (16 * 8, 6 * 8), 30))
        cv2.fillPoly(fine, [np.round(box).astype(np.int32)], 1.0)
        body = cv2.resize(fine, (MASK_PX, MASK_PX), interpolation=cv2.INTER_AREA)
        prob[1], prob[0] = body, 1 - body
        g = body_geometry(prob)
        self.assertIsNotNone(g)
        self.assertAlmostEqual(g["length_mm"], 6.4, delta=0.4)
        self.assertAlmostEqual(g["diameter_mm"], 2.4, delta=0.4)


class Board(unittest.TestCase):
    def test_board_found_in_camera_photo(self):
        gray = cv2.imread("tests/fixtures/checkerboard_camera.jpg", cv2.IMREAD_GRAYSCALE)
        self.assertIsNotNone(gray)
        plane, corners = find_corners(gray)
        self.assertGreaterEqual(len(corners), 25)


if __name__ == "__main__":
    unittest.main()
