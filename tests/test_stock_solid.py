"""Bruto a partir de corpo sólido: alturas, forma da simulação e estado da operação."""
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

from fcam import coords  # noqa: E402
from fcam import document as camdoc  # noqa: E402
from fcam import operation_params as opp  # noqa: E402
from fcam import toolpath as tpv  # noqa: E402
from fcam.library import ToolCatalog  # noqa: E402
from fcam.sim import engine as simengine  # noqa: E402


class StockSolidTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.doc = App.newDocument("FcamStockSolidTest")
        self.catalog = ToolCatalog(user_path=Path(self.tmp.name) / "user.fctools")
        self.part = self.doc.addObject("Part::Feature", "Peca")
        self.part.Shape = Part.makeBox(60.0, 40.0, 10.0)
        # Bruto: fundido com topo em degrau (z=13 em metade, z=11 na outra), 2 mm de folga lateral.
        blank = Part.makeBox(64.0, 44.0, 12.0, App.Vector(-2.0, -2.0, -1.0))
        blank = blank.fuse(Part.makeBox(32.0, 44.0, 2.0, App.Vector(-2.0, -2.0, 11.0))).removeSplitter()
        self.blank = self.doc.addObject("Part::Feature", "Bruto")
        self.blank.Shape = blank
        self.doc.recompute()
        self.job = camdoc.create_job(self.doc)
        self.setup = camdoc.add_setup(self.doc, self.job, model=self.part, stock=(64.0, 44.0, 12.0), stock_type="Box")
        self.setup.StockMode = "Solid"
        self.setup.StockObject = self.blank
        self.doc.recompute()
        data = dict(self.catalog.all_tools()[1])
        data.update({"diameter": 10.0, "corner_radius": 0.0, "number": 5, "id": "ss-10"})
        self.tool = camdoc.add_tool(self.doc, data, self.job, setup=self.setup)

    def tearDown(self):
        if self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)
        self.tmp.cleanup()

    def test_definition_and_context_from_solid(self):
        self.assertIn("Solid", self.setup.getEnumerationsOfProperty("StockMode"))
        d = coords.stock_definition_for_setup(self.setup)
        self.assertTrue(d["solid_shape"].isSame(self.blank.Shape))
        self.assertAlmostEqual(d["stock_top_global"], 13.0)
        self.assertAlmostEqual(d["stock_bottom_global"], -1.0)
        self.assertAlmostEqual(d["height"], 14.0)
        self.assertAlmostEqual(d["length"], 64.0)
        ctx = tpv.stock_context_for_setup(self.setup)
        # WCS no topo do bruto (z=13): topo da peça a -3, fundo do bruto a -14.
        self.assertAlmostEqual(ctx["model_top"], -3.0)
        self.assertAlmostEqual(ctx["stock_bottom"], -14.0)
        shape = coords.stock_shape_for_setup(self.setup)
        self.assertAlmostEqual(shape.Volume, self.blank.Shape.Volume, places=3)

    def test_face_simulated_against_real_blank(self):
        params = opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool),
                                        tpv.stock_context_for_setup(self.setup))
        params["passes"].update({"stepover": 6.0, "multiple_depths": True, "max_stepdown": 1.5})
        op = camdoc.add_operation(self.doc, "mill_face", job=self.job, setup=self.setup, tool=self.tool,
                                  parameters=params)
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        r = simengine.simulate([op], resolution=1.0, tolerance=0.05)
        self.assertLess(r.max_gouge, 0.05)
        self.assertLess(r.max_stock, 0.05, r.stock_points[:3])
        # Trocar o corpo do bruto desatualiza a operação gerada.
        self.blank.Shape = Part.makeBox(64.0, 44.0, 14.0, App.Vector(-2.0, -2.0, -1.0))
        self.doc.recompute()
        from fcam import op_state
        op_state.refresh_document(self.doc)
        self.assertEqual(op.Status, "Desatualizada")

    def test_missing_body_falls_back_to_box(self):
        self.setup.StockObject = None
        d = coords.stock_definition_for_setup(self.setup)
        self.assertIsNone(d["solid_shape"])
        self.assertIsNotNone(coords.stock_shape_for_setup(self.setup))


if __name__ == "__main__":
    unittest.main()
