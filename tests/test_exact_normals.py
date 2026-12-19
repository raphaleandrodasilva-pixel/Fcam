"""Trace/Engrave: normal exata da superfície (não a da malha tesselada)."""

import math
import os
import sys
import unittest

ROOT = os.environ.get("FCAM_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import FreeCAD as App  # noqa: E402
import Part  # noqa: E402

from fcam import strategies_extra as se  # noqa: E402


class ExactNormalTest(unittest.TestCase):
    def test_sphere_normal_is_radial(self):
        R = 20.0
        sphere = Part.makeSphere(R)
        cache: dict = {}
        worst = 0.0
        for th, ph in ((0.3, 0.4), (1.1, 0.9), (2.5, 0.2), (4.0, 1.2), (5.5, 0.7)):
            p = (R * math.cos(ph) * math.cos(th), R * math.cos(ph) * math.sin(th), R * math.sin(ph))
            n = se._surface_normal_at(sphere, p, cache)
            exact = (p[0] / R, p[1] / R, p[2] / R)
            dot = max(-1.0, min(1.0, sum(a * b for a, b in zip(n, exact))))
            worst = max(worst, math.degrees(math.acos(dot)))
        # Antes (normal da malha com tolerância 0,5 mm) o erro chegava a alguns graus.
        self.assertLess(worst, 0.05, worst)

    def test_box_top_normal_up(self):
        box = Part.makeBox(10, 10, 5)
        n = se._surface_normal_at(box, (5.0, 5.0, 5.0), {})
        self.assertAlmostEqual(n[2], 1.0, places=6)


if __name__ == "__main__":
    unittest.main()
