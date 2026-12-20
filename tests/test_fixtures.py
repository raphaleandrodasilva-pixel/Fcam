"""Fixações do Setup: operações desviam (lateral + Z), validador e simulação as conferem."""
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
from fcam.toolpath import fixtures as fx  # noqa: E402


class FixtureTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.doc = App.newDocument("FcamFixtureTest")
        self.catalog = ToolCatalog(user_path=Path(self.tmp.name) / "user.fctools")
        self.box = self.doc.addObject("Part::Feature", "Bloco")
        self.box.Shape = Part.makeBox(60.0, 40.0, 10.0)
        # Grampo 10x10 apoiado no topo da peça (z 10..14), no centro.
        self.clamp = self.doc.addObject("Part::Feature", "Grampo")
        self.clamp.Shape = Part.makeBox(10.0, 10.0, 4.0, App.Vector(25.0, 15.0, 10.0))
        self.doc.recompute()
        self.job = camdoc.create_job(self.doc)
        self.setup = camdoc.add_setup(self.doc, self.job, model=self.box, stock=(64.0, 44.0, 12.0), stock_type="Box")
        self.setup.StockMode = "RelativeBox"
        self.setup.StockSideOffset = 2.0
        self.setup.StockTopOffset = 1.0
        self.setup.StockBottomOffset = 1.0
        data = dict(self.catalog.all_tools()[1])
        data.update({"diameter": 10.0, "corner_radius": 0.0, "number": 5, "id": "fx-10"})
        self.tool = camdoc.add_tool(self.doc, data, self.job, setup=self.setup)

    def tearDown(self):
        if self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)
        self.tmp.cleanup()

    def _face(self):
        params = opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool),
                                        tpv.stock_context_for_setup(self.setup))
        params["passes"].update({"stepover": 6.0})
        params["heights"]["clearance"] = {"from": "stock_top", "offset": 15.0, "override": True}
        return camdoc.add_operation(self.doc, "mill_face", job=self.job, setup=self.setup, tool=self.tool,
                                    parameters=params)

    def _set(self, **kw):
        item = {"name": "Grampo", "object": "Grampo", "side_offset": 2.0, "z_offset": 2.0}
        item.update(kw)
        fx.save_fixtures(self.setup, [item])

    def test_zone_geometry(self):
        self._set()
        zones = fx.fixture_zones(self.setup)
        self.assertEqual(len(zones), 1)
        z = zones[0]
        # WCS: origem no centro XY do modelo (30,20) e no topo do bruto (z=11).
        self.assertAlmostEqual(z["top"], 3.0)
        xs = [p[0] for lp in z["loops"] for p in lp]
        ys = [p[1] for lp in z["loops"] for p in lp]
        self.assertAlmostEqual(min(xs), -5.0, places=2)
        self.assertAlmostEqual(max(xs), 5.0, places=2)
        self.assertAlmostEqual(min(ys), -5.0, places=2)
        forbidden, safe = fx.forbidden_checker(zones, 5.0)
        self.assertAlmostEqual(safe, 5.0)
        self.assertTrue(forbidden(0.0, 0.0, -1.0))
        self.assertTrue(forbidden(11.9, 0.0, -1.0))     # 5 + raio 5 + offset 2 = 12
        self.assertFalse(forbidden(12.1, 0.0, -1.0))
        self.assertFalse(forbidden(0.0, 0.0, 5.1))       # acima do topo + offset Z

    def test_face_avoids_body_fixture(self):
        op = self._face()
        free = tpv.generate_operation(op)
        self.assertTrue(free["ok"], free.get("error"))
        self._set()
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        self.assertTrue(res["validation"]["ok"], res["validation"])
        self.assertTrue(any(w.startswith("Fixações:") for w in res["warnings"]), res["warnings"])
        self.assertGreater(res["fixture_removed"], 0)
        self.assertEqual(fx.check_fixture_intrusion(op, res["moves"], 5.0), [])
        cuts = [m for m in res["moves"] if m["type"] == "cut"]
        self.assertTrue(cuts)
        # Ainda faceia longe do grampo (cantos da peça).
        self.assertTrue(any(abs(m["x"]) > 20.0 for m in cuts))
        # Simulação: sem colisão com a fixação depois do desvio...
        r = simengine.simulate([op], check_collisions=True, collision_stride=2)
        self.assertFalse([c for c in r.collisions if c.get("target") == "fixação"], r.collisions[:2])

    def test_simulation_flags_path_through_fixture(self):
        op = self._face()
        self.assertTrue(tpv.generate_operation(op)["ok"])   # gerado sem a fixação
        self._set()
        r = simengine.simulate([op], check_collisions=True, collision_stride=2)
        self.assertTrue([c for c in r.collisions if c.get("target") == "fixação"])
        self.assertFalse(r.ok)

    def test_simulation_window_scan_reports_fixture(self):
        # A varredura da janela de simulação (scan_session_path) também acusa a fixação.
        import types
        from fcam.sim import pathcheck
        op = self._face()
        self.assertTrue(tpv.generate_operation(op)["ok"])
        self._set()
        points, contexts = simengine.combined_points([op])
        ctx = contexts[0]
        session = types.SimpleNamespace(
            points=points, operation=op, setup=self.setup, tool=ctx["tool"], part_shape=ctx["part_shape"],
            family="milling", holder=ctx["holder"], material=None, stock_shape=ctx["stock_shape"])
        issues = pathcheck.scan_session_path(session)
        fixture_hits = [it for it in issues if it.get("target") == "fixação"]
        self.assertTrue(fixture_hits)
        self.assertTrue(fixture_hits[0]["label"].startswith("Fixação:"))
        # Sem fixações, nada de fixação na lista.
        fx.save_fixtures(self.setup, [])
        self.assertFalse([it for it in pathcheck.scan_session_path(session) if it.get("target") == "fixação"])

    def test_contour_fixture_and_errors(self):
        wire = Part.makePolygon([App.Vector(25, 15, 10), App.Vector(35, 15, 10), App.Vector(35, 25, 10),
                                 App.Vector(25, 25, 10), App.Vector(25, 15, 10)])
        sk = self.doc.addObject("Part::Feature", "ContornoGrampo")
        sk.Shape = wire
        self.doc.recompute()
        fx.save_fixtures(self.setup, [{"name": "Contorno", "object": "ContornoGrampo", "top": 14.0,
                                       "side_offset": 1.0, "z_offset": 1.0}])
        zones = fx.fixture_zones(self.setup)
        self.assertAlmostEqual(zones[0]["top"], 3.0)
        self.assertIsNotNone(zones[0]["shape"])
        op = self._face()
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        self.assertEqual(fx.check_fixture_intrusion(op, res["moves"], 5.0), [])
        # Fixação mais alta que o clearance: erro claro de altura.
        fx.save_fixtures(self.setup, [{"name": "Alta", "object": "ContornoGrampo", "top": 60.0}])
        bad = tpv.generate_operation(op)
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["error_info"]["code"], "E_HEIGHT")
        self.assertIn("clearance", bad["error"])
        # Objeto apagado: erro de setup.
        fx.save_fixtures(self.setup, [{"name": "X", "object": "NaoExiste"}])
        gone = tpv.generate_operation(op)
        self.assertEqual(gone["error_info"]["code"], "E_SETUP")

    def test_contour_from_edges_and_face_refs(self):
        top_face = next(i for i, f in enumerate(self.clamp.Shape.Faces, 1)
                        if abs(f.CenterOfMass.z - 14.0) < 1e-6)
        face_edges = self.clamp.Shape.Faces[top_face - 1].Edges
        edge_names = []
        for e in face_edges:
            idx = next(i for i, ce in enumerate(self.clamp.Shape.Edges, 1) if ce.isSame(e))
            edge_names.append(["Grampo", f"Edge{idx}"])
        for refs in (edge_names, [["Grampo", f"Face{top_face}"]]):
            self._set(refs=refs)
            self.assertEqual(fx.load_fixtures(self.setup)[0]["refs"], refs)
            zones = fx.fixture_zones(self.setup)
            self.assertEqual(len(zones), 1)
            xs = [p[0] for p in zones[0]["loops"][0]]
            self.assertAlmostEqual(max(xs) - min(xs), 10.0, places=3)
            self.assertIsNotNone(zones[0]["shape"])
        self._set(refs=edge_names[:2])
        with self.assertRaises(tpv.ToolpathError) as cm:
            fx.fixture_zones(self.setup)
        self.assertIn("fechado", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
