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


def _make_face(doc, name, x0, x1, y0, y1, z=10.0):
    obj = doc.addObject("Part::Feature", name)
    obj.Shape = Part.Face(Part.makePolygon([
        App.Vector(x0, y0, z), App.Vector(x1, y0, z),
        App.Vector(x1, y1, z), App.Vector(x0, y1, z),
        App.Vector(x0, y0, z),
    ]))
    doc.recompute()
    return [name, "Face1"]


class NXExtraGeometryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.doc = App.newDocument("FcamNXExtra")
        self.box = self.doc.addObject("Part::Feature", "Bloco")
        self.box.Shape = Part.makeBox(60.0, 40.0, 10.0, App.Vector(-30.0, -20.0, 0.0))
        self.doc.recompute()
        self.job = camdoc.create_job(self.doc)
        self.setup = camdoc.add_setup(self.doc, self.job, model=self.box, stock=(64.0, 44.0, 12.0))
        self.setup.StockMode = "RelativeBox"
        self.setup.StockTopOffset = 1.0
        self.setup.StockSideOffset = 2.0
        self.setup.StockBottomOffset = 1.0
        td = models.empty_tool("flat_end_mill")
        td.update({"name": "EM D6", "number": 1, "diameter": 6.0, "flute_length": 30.0,
                   "overall_length": 80.0, "shank_diameter": 6.0})
        self.tool = camdoc.add_tool(self.doc, td, self.job, setup=self.setup)
        self.base = opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool),
                                           tpv.stock_context_for_setup(self.setup))
        self.top_face = None
        for i, f in enumerate(self.box.Shape.Faces):
            if abs(f.CenterOfMass.z - 10.0) < 1e-5 and f.normalAt(0, 0).z > 0.99:
                self.top_face = ["Bloco", f"Face{i + 1}"]
                break
        self.area = _make_face(self.doc, "AreaCorte", -10.0, 10.0, -10.0, 10.0)
        self.trim = _make_face(self.doc, "Trim", -15.0, 15.0, -15.0, 15.0)
        self.check = _make_face(self.doc, "Check", -4.0, 4.0, -4.0, 4.0)

    def tearDown(self):
        if self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)
        self.tmp.cleanup()

    def _face_op(self, passes=None, geometry=None):
        p = opp.merge_parameters(self.base)
        p["passes"].update({"stepover": 4.0, "multiple_depths": False, "pass_direction": "x",
                            "pass_mode": "zigzag"})
        for k, v in (passes or {}).items():
            p["passes"][k] = v
        geom = {"boundary_mode": "stock", "tool_position": "inside", "direction": "climb"}
        if geometry:
            geom.update(geometry)
        op = camdoc.add_operation(self.doc, "mill_face", job=self.job, setup=self.setup,
                                  tool=self.tool, parameters=p)
        op.Proxy.set_geometry(op, geom)
        return tpv.generate_operation(op)

    def _cuts(self, res):
        return [m for m in res["moves"] if m["type"] == "cut"]

    def test_face_cut_area_trim_check_and_walls_stock(self):
        # Cut Area limita os passes à região selecionada (menos raio da ferramenta).
        r_cut = self._face_op(geometry={"cut_area": {"refs": [self.area]}})
        self.assertTrue(r_cut["ok"], r_cut.get("error"))
        self.assertTrue(r_cut.get("cut_area"))
        cuts = self._cuts(r_cut)
        self.assertTrue(cuts)
        self.assertLessEqual(max(abs(m["x"]) for m in cuts), 7.2)
        self.assertLessEqual(max(abs(m["y"]) for m in cuts), 7.2)
        # Sem Cut Area o Facear usa o bruto inteiro.
        r_all = self._face_op()
        self.assertTrue(r_all["ok"], r_all.get("error"))
        self.assertGreater(max(abs(m["x"]) for m in self._cuts(r_all)), 25.0)

        # Trim Boundary restringe a região usinável (face ±15 menos raio 3 => ±12).
        r_trim = self._face_op(geometry={"trim_boundary": {"refs": [self.trim]}})
        self.assertTrue(r_trim["ok"], r_trim.get("error"))
        self.assertTrue(r_trim.get("trim_boundary"))
        cuts_t = self._cuts(r_trim)
        self.assertTrue(cuts_t)
        self.assertLessEqual(max(abs(m["x"]) for m in cuts_t), 12.2)
        self.assertLessEqual(max(abs(m["y"]) for m in cuts_t), 12.2)

        # Check/Evitar remove a área (expandida pelo raio da ferramenta) dos passes.
        r_chk = self._face_op(geometry={"check": {"refs": [self.check]}})
        self.assertTrue(r_chk["ok"], r_chk.get("error"))
        self.assertTrue(r_chk.get("check"))
        cuts_c = self._cuts(r_chk)
        self.assertTrue(cuts_c)
        for m in cuts_c:
            self.assertFalse(abs(m["x"]) < 6.2 and abs(m["y"]) < 6.2, m)

        # Walls automáticas: faces laterais adjacentes à face de Cut Area.
        found = tpv.auto_wall_refs(self.doc, [self.top_face])
        self.assertEqual(len(found), 4, found)
        # Wall Stock extra contrai os passes dentro da Cut Area.
        r_w0 = self._face_op(geometry={"cut_area": {"refs": [self.top_face]}})
        r_w1 = self._face_op(passes={"wall_stock": 1.0},
                             geometry={"cut_area": {"refs": [self.top_face]},
                                       "wall_geometry": {"refs": [], "auto": True}})
        self.assertTrue(r_w0["ok"] and r_w1["ok"], (r_w0.get("error"), r_w1.get("error")))
        self.assertTrue(r_w1.get("wall_refs", 0) >= 4, r_w1)
        b0 = max(abs(m["x"]) for m in self._cuts(r_w0))
        b1 = max(abs(m["x"]) for m in self._cuts(r_w1))
        self.assertLess(b1, b0 - 0.8)

    def test_face_floor_stock_and_blank_distance(self):
        r0 = self._face_op()
        self.assertTrue(r0["ok"], r0.get("error"))
        z0 = min(m["z"] for m in self._cuts(r0))
        self.assertAlmostEqual(z0, -1.0, places=2)
        r_floor = self._face_op(passes={"floor_stock": 0.5})
        self.assertTrue(r_floor["ok"], r_floor.get("error"))
        zf = min(m["z"] for m in self._cuts(r_floor))
        self.assertAlmostEqual(zf, -0.5, places=2)
        r_neg = self._face_op(passes={"floor_stock": -0.5})
        self.assertTrue(r_neg["ok"], r_neg.get("error"))
        self.assertAlmostEqual(min(m["z"] for m in self._cuts(r_neg)), -1.5, places=2)
        # Blank Distance limita a profundidade a partir do topo do bruto.
        r_blank = self._face_op(passes={"blank_distance": 0.4})
        self.assertTrue(r_blank["ok"], r_blank.get("error"))
        self.assertAlmostEqual(min(m["z"] for m in self._cuts(r_blank)), -0.4, places=2)

    def test_3d_trim_and_check_limit_toolpath(self):
        # Modelo 20x20x10, bruto 50x50x20; trim ±12 e check ±3.
        doc2 = App.newDocument("FcamNXExtra3D")
        try:
            part = doc2.addObject("Part::Feature", "Peca3D")
            part.Shape = Part.makeBox(20.0, 20.0, 10.0, App.Vector(-10.0, -10.0, 0.0))
            doc2.recompute()
            area = _make_face(doc2, "Trim3D", -12.0, 12.0, -12.0, 12.0, z=10.0)
            chk = _make_face(doc2, "Check3D", -3.0, 3.0, -3.0, 3.0, z=10.0)
            job = camdoc.create_job(doc2)
            setup = camdoc.add_setup(doc2, job, model=part, stock=(50.0, 50.0, 20.0))
            setup.StockMode = "FixedBox"
            setup.StockType = "Box"
            setup.StockLength = 50.0
            setup.StockWidth = 50.0
            setup.StockHeight = 20.0
            td = models.empty_tool("ball_end_mill")
            td.update({"name": "Ball D6", "number": 2, "diameter": 6.0, "corner_radius": 3.0})
            tool = camdoc.add_tool(doc2, td, job, setup=setup)
            p = opp.default_parameters(tool.Proxy.get_tool_data(tool), tpv.stock_context_for_setup(setup))
            p["passes"].update({"stepover": 4.0, "pass_angle": 0.0, "pass_mode": "zigzag",
                                "tolerance": 0.08, "stock_3d": 0.0, "multiple_depths": False})
            p["geometry"].update({"boundary_mode": "stock", "tool_position": "inside"})
            op = camdoc.add_operation(doc2, "mill_3d_parallel", job=job, setup=setup, tool=tool, parameters=p)
            op.Proxy.set_geometry(op, {"trim_boundary": {"refs": [area]}, "check": {"refs": [chk]}})
            res = tpv.generate_operation(op)
            self.assertTrue(res["ok"], res.get("error"))
            cuts = [m for m in res["moves"] if m["type"] == "cut"]
            self.assertTrue(cuts)
            for m in cuts:
                self.assertLessEqual(abs(m["x"]), 9.3, m)
                self.assertLessEqual(abs(m["y"]), 9.3, m)
                self.assertFalse(abs(m["x"]) < 5.6 and abs(m["y"]) < 5.6, m)
        finally:
            if doc2.Name in App.listDocuments():
                App.closeDocument(doc2.Name)


if __name__ == "__main__":
    unittest.main()
