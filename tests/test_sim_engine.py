"""Motor de simulação headless: sobra/invasão em mm contra a peça."""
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
from fcam import operation_params as opp  # noqa: E402
from fcam import toolpath as tpv  # noqa: E402
from fcam.library import ToolCatalog  # noqa: E402
from fcam.sim import engine as simengine  # noqa: E402


class SimEngineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.doc = App.newDocument("FcamSimEngineTest")
        self.catalog = ToolCatalog(user_path=Path(self.tmp.name) / "user.fctools")
        # Bloco 60x40x10 com 1 mm de bruto acima (topo do bruto em z=11).
        self.box = self.doc.addObject("Part::Feature", "Bloco")
        self.box.Shape = Part.makeBox(60.0, 40.0, 10.0)
        self.doc.recompute()
        self.job = camdoc.create_job(self.doc)
        self.setup = camdoc.add_setup(self.doc, self.job, model=self.box, stock=(64.0, 44.0, 12.0), stock_type="Box")
        self.setup.StockMode = "RelativeBox"
        self.setup.StockSideOffset = 2.0
        self.setup.StockTopOffset = 1.0
        self.setup.StockBottomOffset = 1.0
        data = dict(self.catalog.all_tools()[1])
        data.update({"diameter": 10.0, "corner_radius": 0.0, "number": 5, "id": "eng-10"})
        self.tool = camdoc.add_tool(self.doc, data, self.job, setup=self.setup)

    def tearDown(self):
        if self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)
        self.tmp.cleanup()

    def _face(self, axial_stock=0.0):
        params = opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool),
                                        tpv.stock_context_for_setup(self.setup))
        params["passes"].update({"stock_to_leave_axial": axial_stock, "stepover": 6.0})
        op = camdoc.add_operation(self.doc, "mill_face", job=self.job, setup=self.setup, tool=self.tool,
                                  parameters=params)
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        return op

    def test_face_leaves_requested_axial_stock(self):
        # Sem sobremetal: topo usinado até a peça => sobra ~0 e sem invasão.
        r0 = simengine.simulate([self._face(0.0)], resolution=1.0, tolerance=0.05)
        self.assertIsNotNone(r0.material)
        self.assertEqual(r0.family, "milling")
        self.assertLess(r0.max_gouge, 0.05, r0.gouge_points[:3])
        self.assertLess(r0.max_stock, 0.05, r0.stock_points[:3])
        self.assertTrue(r0.ok, r0.summary())
        self.assertGreater(r0.stats["ok_pct"], 50.0)   # laterais do bruto não são faceadas
        # Com 0,5 mm de sobremetal axial: sobra de 0,5 mm sobre o topo da peça.
        r1 = simengine.simulate([self._face(0.5)], resolution=1.0, tolerance=0.05)
        self.assertAlmostEqual(r1.max_stock, 0.5, delta=0.02)
        self.assertLess(r1.max_gouge, 0.05)
        self.assertTrue(r1.stock_points)
        self.assertAlmostEqual(r1.stock_points[0]["value"], 0.5, delta=0.02)
        self.assertIn("sobra máx. 0.5", r1.summary())

    def test_gouge_is_measured_in_mm(self):
        # Faceamento com sobremetal de fundo -0,8 mm: invade 0,8 mm o topo da peça.
        op = self._face(0.0)
        params = op.Proxy.get_parameters(op)
        params["passes"]["floor_stock"] = -0.8
        op.Proxy.set_parameters(op, params)
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        r = simengine.simulate([op], resolution=1.0, tolerance=0.05)
        self.assertAlmostEqual(r.max_gouge, 0.8, delta=0.02)
        self.assertFalse(r.ok)
        g = r.gouge_points[0]
        self.assertAlmostEqual(g["value"], 0.8, delta=0.02)
        self.assertTrue(0.0 <= g["x"] <= 60.0 and 0.0 <= g["y"] <= 40.0, g)

    def test_deviation_with_cached_target(self):
        # Mesmo cálculo que a janela de simulação usa (alvo da peça vindo do cache).
        from fcam.sim import compare as simcompare
        r = simengine.simulate([self._face(0.5)], resolution=1.0, tolerance=0.05)
        target = simcompare.heightmap_target(r.material, self.box.Shape)
        dev = simengine.deviation(r.material, self.box.Shape, 0.05, target=target)
        self.assertAlmostEqual(dev["max_stock"], r.max_stock, places=6)
        self.assertAlmostEqual(dev["max_gouge"], r.max_gouge, places=6)

    def test_empty_and_missing_inputs(self):
        r = simengine.simulate([])
        self.assertIn("Nenhuma operação", r.warnings[0])


if __name__ == "__main__":
    unittest.main()
