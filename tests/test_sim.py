import math
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import FreeCAD as App  # noqa: E402
import Part  # noqa: E402

from fcam import document as camdoc  # noqa: E402
from fcam import models  # noqa: E402
from fcam import post  # noqa: E402
from fcam import toolpath as tpv  # noqa: E402
from fcam.sim import path as simpath  # noqa: E402
from fcam.sim import collision as simcol  # noqa: E402


class SimPathTest(unittest.TestCase):
    def test_click_middle_of_line_and_arc(self):
        # Reta: (0,0,0) -> (10,0,0). Projeção de teste = XY.
        moves = [
            {"type": "rapid", "x": 0.0, "y": 0.0, "z": 0.0},
            {"type": "cut", "x": 10.0, "y": 0.0, "z": 0.0},
        ]
        path = simpath.build_path(None, moves, origin=[0.0, 0.0, 0.0])
        hit = simpath.nearest_path_point(path, lambda p: (p[0], p[1]), (5.0, 0.0), max_px=8.0)
        self.assertIsNotNone(hit)
        self.assertAlmostEqual(hit["point"][0], 5.0, places=3)
        self.assertAlmostEqual(hit["point"][1], 0.0, places=3)
        self.assertAlmostEqual(hit["wcs"][0], 5.0, places=3)
        # Clique longe do percurso não seleciona.
        self.assertIsNone(simpath.nearest_path_point(path, lambda p: (p[0], p[1]), (5.0, 20.0), max_px=8.0))
        # Arco G3 (CCW) semicircular de (5,0) a (-5,0) com centro em (0,0).
        arc_moves = [
            {"type": "rapid", "x": 5.0, "y": 0.0, "z": 2.0},
            {"type": "arc_ccw", "x": -5.0, "y": 0.0, "z": 2.0, "i": -5.0, "j": 0.0},
        ]
        # Ponto exato no meio do arco: topo (0,5).
        mid = simpath.point_on_move(arc_moves[1], arc_moves[0], 0.5, (0.0, 0.0, 0.0))
        self.assertAlmostEqual(mid[0], 0.0, places=3)
        self.assertAlmostEqual(mid[1], 5.0, places=3)
        arc_path = simpath.build_path(None, arc_moves, origin=[0.0, 0.0, 0.0], arc_steps=64)
        hit2 = simpath.nearest_path_point(arc_path, lambda p: (p[0], p[1]), (0.2, 5.0), max_px=8.0)
        self.assertIsNotNone(hit2)
        self.assertAlmostEqual(hit2["point"][0], 0.2, places=1)
        self.assertAlmostEqual(hit2["point"][1], math.sqrt(25.0 - 0.04), places=1)
        # Hélice/rampa: arco com Z variando.
        helix_moves = [
            {"type": "rapid", "x": 3.0, "y": 0.0, "z": 0.0},
            {"type": "arc_ccw", "x": 3.0, "y": 0.0, "z": -2.0, "i": -3.0, "j": 0.0},
        ]
        hp = simpath.point_on_move(helix_moves[1], helix_moves[0], 0.25, (0.0, 0.0, 0.0))
        self.assertAlmostEqual(hp[2], -0.5, places=3)
        self.assertAlmostEqual(hp[0], 0.0, places=3)
        self.assertAlmostEqual(hp[1], 3.0, places=3)


class SimCollisionTest(unittest.TestCase):
    def setUp(self):
        self.part = Part.makeBox(20.0, 20.0, 10.0, App.Vector(0.0, 0.0, 0.0))
        self.tool = {
            "type": "flat_end_mill", "diameter": 6.0, "corner_radius": 0.0,
            "flute_length": 12.0, "overall_length": 40.0, "shank_diameter": 6.0,
            "neck_diameter": 0.0, "neck_length": 0.0,
            "holder": {"diameter": 0.0, "length": 0.0, "gauge_length": 0.0},
        }

    def test_v1_touching_and_invading_wall(self):
        # Ferr. Ø6 tangente à parede x=0 (centro em x=-3): sem colisão.
        touch = simcol.check_tool_collision(self.part, self.tool, (-3.0, 10.0, 0.0), family="milling")
        self.assertFalse(touch["collision"], touch)
        # Invadindo 0,5 mm: colisão no corte.
        bad = simcol.check_tool_collision(self.part, self.tool, (-2.5, 10.0, 0.0), family="milling")
        self.assertTrue(bad["collision"], bad)
        self.assertIn("cut", bad["colliding"])
        self.assertGreater(bad["volumes"]["cut"], 1e-3)

    def test_v1_tall_wall_collides_shank_or_holder(self):
        tall = Part.makeBox(20.0, 20.0, 60.0, App.Vector(0.0, 0.0, 0.0))
        tool = dict(self.tool)
        tool.update({"flute_length": 10.0, "overall_length": 60.0, "shank_diameter": 12.0})
        res = simcol.check_tool_collision(tall, tool, (-3.0, 10.0, 0.0), family="milling")
        self.assertTrue(res["collision"], res)
        self.assertIn("shank", res["colliding"])
        # Sem suporte na biblioteca: ensure_holder(ask=False) devolve zeros e não bloqueia.
        h = simcol.ensure_holder(tool, ask=False)
        self.assertEqual(h["diameter"], 0.0)

    def test_v1_tool_solids_revolution_and_lathe(self):
        solids = simcol.tool_solids_for_pose(self.tool, (0.0, 0.0, 0.0), family="milling")
        self.assertIn("cut", solids)
        self.assertGreater(solids["cut"].Volume, 100.0)
        lathe = {"type": "lathe_external", "diameter": 12.0, "corner_radius": 0.4, "width": 3.0,
                 "holder": {"diameter": 20.0, "length": 60.0, "gauge_length": 40.0}}
        ls = simcol.tool_solids_for_pose(lathe, (10.0, 0.0, 0.0), family="turning")
        self.assertIn("cut", ls)
        self.assertIn("holder", ls)


if __name__ == "__main__":
    unittest.main()
