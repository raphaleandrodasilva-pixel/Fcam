import math
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import FreeCAD as App  # noqa: E402
import Part  # noqa: E402

from fcam import document as camdoc  # noqa: E402
from fcam import models  # noqa: E402
from fcam import operation_params as opp  # noqa: E402
from fcam import toolpath as tpv  # noqa: E402
from fcam.mill3d import base as m3base  # noqa: E402


def ramp_mesh(x0=-5.0, x1=5.0, y0=-5.0, y1=5.0, slope=0.5):
    # superfície z = slope * x, triangulada em dois triângulos.
    a = (x0, y0, slope * x0)
    b = (x1, y0, slope * x1)
    c = (x1, y1, slope * x1)
    d = (x0, y1, slope * x0)
    return m3base.Mesh([(a, b, c), (a, c, d)])


class Mill3DBaseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.doc = App.newDocument("FcamMill3DTest")
        self.box = self.doc.addObject("Part::Feature", "Peca")
        self.box.Shape = Part.makeBox(40.0, 30.0, 10.0, App.Vector(-20.0, -15.0, 0.0))
        self.doc.recompute()
        self.job = camdoc.create_job(self.doc)
        self.setup = camdoc.add_setup(self.doc, self.job, model=self.box, stock=(40.0, 30.0, 10.0))
        td = models.empty_tool("ball_end_mill")
        td.update({"name": "Ball D6", "number": 1, "diameter": 6.0, "corner_radius": 3.0})
        self.tool = camdoc.add_tool(self.doc, td, self.job, setup=self.setup)

    def tearDown(self):
        if self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)
        self.tmp.cleanup()

    def test_d1_drop_cutter_ramp_and_tool_allowance(self):
        mesh = ramp_mesh()
        ball = m3base.Cutter("ball", 6.0)
        z_ball = m3base.drop_cutter(mesh, ball, 0.0, 0.0)
        expected = 3.0 * (math.sqrt(1.25) - 1.0)
        self.assertAlmostEqual(z_ball, expected, places=3)
        self.assertAlmostEqual(z_ball, 0.354, places=3)
        flat = m3base.Cutter("flat", 6.0)
        z_flat = m3base.drop_cutter(mesh, flat, 0.0, 0.0)
        self.assertAlmostEqual(z_flat, 1.5, places=3)
        # Regras de sobremetal s (mesmo em XY e Z) e conversão +s.
        tool_ball = {"type": "ball_end_mill", "diameter": 6.0, "corner_radius": 3.0, "flute_length": 20.0}
        cut = m3base.cutter_from_tool(tool_ball, stock_allowance=0.2)
        self.assertEqual(cut.kind, "ball")
        self.assertAlmostEqual(cut.diameter, 6.4, places=6)
        z_eff = m3base.drop_cutter(mesh, cut, 0.0, 0.0)
        z_real = m3base.effective_to_real(z_eff, 0.2)
        self.assertAlmostEqual(z_real, z_eff + 0.2, places=6)
        self.assertGreater(z_real, expected)
        tool_flat = {"type": "flat_end_mill", "diameter": 6.0, "corner_radius": 0.0, "flute_length": 20.0}
        cut_flat = m3base.cutter_from_tool(tool_flat, stock_allowance=0.2)
        self.assertEqual(cut_flat.kind, "bull")
        self.assertAlmostEqual(cut_flat.diameter, 6.4, places=6)
        self.assertAlmostEqual(cut_flat.corner_radius, 0.2, places=6)
        tool_bull = {"type": "bull_nose_end_mill", "diameter": 8.0, "corner_radius": 1.0, "flute_length": 20.0}
        cut_bull = m3base.cutter_from_tool(tool_bull, stock_allowance=0.2)
        self.assertEqual(cut_bull.kind, "bull")
        self.assertAlmostEqual(cut_bull.diameter, 8.4, places=6)
        self.assertAlmostEqual(cut_bull.corner_radius, 1.2, places=6)
        self.assertAlmostEqual(m3base.waterline_z(1.0, 0.2), 0.8, places=6)

    def test_d1_mesh_from_shape_wcs_and_ocl_import_protected(self):
        mesh = m3base.tessellate_shape(self.box.Shape, origin=[0.0, 0.0, 0.0], tolerance=0.2)
        self.assertGreater(len(mesh.triangles), 0)
        self.assertAlmostEqual(mesh.zmin, 0.0, places=3)
        self.assertAlmostEqual(mesh.zmax, 10.0, places=3)
        self.assertAlmostEqual(mesh.xmin, -20.0, places=3)
        self.assertAlmostEqual(mesh.xmax, 20.0, places=3)
        # Deslocamento para o WCS subtrai a origem global.
        mesh2 = m3base.tessellate_shape(self.box.Shape, origin=[-20.0, -15.0, 0.0], tolerance=0.2)
        self.assertAlmostEqual(mesh2.xmin, 0.0, places=3)
        self.assertAlmostEqual(mesh2.xmax, 40.0, places=3)
        self.assertAlmostEqual(mesh2.ymin, 0.0, places=3)
        self.assertAlmostEqual(mesh2.ymax, 30.0, places=3)
        # Drop-cutter em topo plano: z=10 para esférica e reta.
        cut_ball = m3base.Cutter("ball", 6.0)
        self.assertAlmostEqual(m3base.drop_cutter(mesh2, cut_ball, 20.0, 15.0), 10.0, places=2)
        cut_flat = m3base.Cutter("flat", 6.0)
        self.assertAlmostEqual(m3base.drop_cutter(mesh2, cut_flat, 20.0, 15.0), 10.0, places=2)
        self.assertIn("HAS_OCL", dir(__import__("fcam.mill3d", fromlist=["x"])))


if __name__ == "__main__":
    unittest.main()
