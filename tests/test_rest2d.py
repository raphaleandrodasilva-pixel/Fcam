"""Rest 2D por booleana de áreas (Cavidade/Adaptive)."""

import math
import os
import sys
import unittest

ROOT = os.environ.get("FCAM_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from fcam.toolpath import rest2d  # noqa: E402

SQ = [(0.0, 0.0), (40.0, 0.0), (40.0, 40.0), (0.0, 40.0)]


class Rest2DTest(unittest.TestCase):
    def test_square_corners_only(self):
        r = rest2d.rest_chains(SQ, [], 1.5, 5.0, 1.5, 1.0)
        # 4 cantos: (R² − πR²/4) cada, R = 5.
        self.assertAlmostEqual(r["rest_area"], 4 * (25.0 - math.pi * 25.0 / 4.0), delta=0.2)
        pts = [p for ch, _c in r["chains"] for p in ch]
        self.assertTrue(pts)
        far = max(min(math.hypot(x - cx, y - cy) for cx, cy in SQ) for x, y in pts)
        self.assertLess(far, 5.0 + 1e-6)  # só perto dos cantos

    def test_island_outside_corners_have_no_rest(self):
        isl = [(15.0, 15.0), (25.0, 15.0), (25.0, 25.0), (15.0, 25.0)]
        r = rest2d.rest_chains(SQ, [isl], 1.5, 5.0, 1.5, 1.0)
        self.assertAlmostEqual(r["rest_area"], 4 * (25.0 - math.pi * 25.0 / 4.0), delta=0.2)

    def test_narrow_gap_between_islands(self):
        i1 = [(12.0, 12.0), (17.0, 12.0), (17.0, 28.0), (12.0, 28.0)]
        i2 = [(23.0, 12.0), (28.0, 12.0), (28.0, 28.0), (23.0, 28.0)]
        r = rest2d.rest_chains(SQ, [i1, i2], 1.5, 5.0, 1.5, 1.0)
        # Vão de 6 mm (Ø10 não entra) + cantos; Ø10 entra só ~1 mm nas pontas.
        self.assertGreater(r["rest_area"], 96.0)
        self.assertLess(r["rest_area"], 96.0 + 22.0)
        inside_gap = [p for ch, _c in r["chains"] for p in ch if 17.0 < p[0] < 23.0 and 14.0 < p[1] < 26.0]
        self.assertTrue(inside_gap)

    def test_no_rest_when_previous_tool_reaches_everything(self):
        circle = [(20.0 + 15.0 * math.cos(a * math.pi / 90), 20.0 + 15.0 * math.sin(a * math.pi / 90))
                  for a in range(180)]
        r = rest2d.rest_chains(circle, [], 1.5, 5.0, 1.5, 1.0)
        self.assertEqual(r["chains"], [])


if __name__ == "__main__":
    unittest.main()
