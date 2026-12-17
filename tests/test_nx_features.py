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


    def test_pocket_boundary_side_outside_and_open_chain(self):
        # Peça 80x60x10 com cavidade 20x20x4 (fundo Z=6) e bruto 100x80x12.
        doc2 = App.newDocument("FcamNXBoundary")
        try:
            base = Part.makeBox(80.0, 60.0, 10.0, App.Vector(-40.0, -30.0, 0.0))
            pocket = Part.makeBox(20.0, 20.0, 4.0, App.Vector(-10.0, -10.0, 6.0))
            shape = base.cut(pocket)
            obj = doc2.addObject("Part::Feature", "Peca")
            obj.Shape = shape
            doc2.recompute()
            floor_ref = None
            for i, face in enumerate(shape.Faces):
                if abs(face.CenterOfMass.z - 6.0) < 1e-5 and face.normalAt(0, 0).z > 0.99 and face.Area < 500.0:
                    floor_ref = ["Peca", f"Face{i + 1}"]
                    break
            self.assertIsNotNone(floor_ref)
            job = camdoc.create_job(doc2)
            setup = camdoc.add_setup(doc2, job, model=obj, stock=(100.0, 80.0, 12.0))
            setup.StockMode = "RelativeBox"
            setup.StockTopOffset = 1.0
            setup.StockSideOffset = 10.0
            setup.StockBottomOffset = 1.0
            td = models.empty_tool("flat_end_mill")
            td.update({"name": "EM D6", "number": 1, "diameter": 6.0, "flute_length": 30.0,
                       "overall_length": 80.0, "shank_diameter": 6.0})
            tool = camdoc.add_tool(doc2, td, job, setup=setup)
            p = opp.default_parameters(tool.Proxy.get_tool_data(tool), tpv.stock_context_for_setup(setup))
            p["passes"].update({"stepover": 4.0, "multiple_depths": True, "max_stepdown": 5.0})
            res = {}
            for side in ("inside", "outside"):
                op = camdoc.add_operation(doc2, "mill_pocket_2d", job=job, setup=setup, tool=tool, parameters=p)
                op.Proxy.set_geometry(op, {"contour": {"refs": [floor_ref]}, "direction": "climb",
                                           "boundary_side": side})
                res[side] = tpv.generate_operation(op)
                self.assertTrue(res[side]["ok"], res[side].get("error"))
            in_cuts = [m for m in res["inside"]["moves"] if m.get("type") == "cut"]
            out_cuts = [m for m in res["outside"]["moves"] if m.get("type") == "cut"]
            self.assertTrue(in_cuts and out_cuts)
            # Dentro: usina a cavidade 20x20 (limite ±10 menos raio 3 => ±7).
            self.assertLessEqual(max(abs(m["x"]) for m in in_cuts), 7.2)
            self.assertLessEqual(max(abs(m["y"]) for m in in_cuts), 7.2)
            # Fora: a face vira ilha protegida e a usinagem vai ao redor no bruto.
            self.assertGreater(max(abs(m["x"]) for m in out_cuts), 25.0)
            self.assertGreater(len(out_cuts), len(in_cuts))
            self.assertEqual(res["outside"].get("islands"), 1)
            # Cadeia aberta x fechada: uma aresta sozinha só fecha quando expand=True.
            edge_ref = None
            for i, edge in enumerate(shape.Edges):
                if abs(edge.CenterOfMass.z - 10.0) < 1e-5 and abs(edge.BoundBox.ZLength) < 1e-5:
                    edge_ref = ["Peca", f"Edge{i + 1}"]
                    break
            self.assertIsNotNone(edge_ref)
            open_chain = tpv.resolve_chains(doc2, [edge_ref], expand=False)
            closed_chain = tpv.resolve_chains(doc2, [edge_ref], expand=True)
            self.assertFalse(open_chain[0]["closed"])
            self.assertTrue(closed_chain[0]["closed"])
        finally:
            if doc2.Name in App.listDocuments():
                App.closeDocument(doc2.Name)

    def test_e2_extra_geometry_pocket_masks(self):
        # Cavidade 20x20 com Cut Area; Check/Avoid e Trim Boundary restringem o percurso.
        doc2 = App.newDocument("FcamE2Masks")
        try:
            base = Part.makeBox(80.0, 60.0, 10.0, App.Vector(-40.0, -30.0, 0.0))
            pocket = Part.makeBox(20.0, 20.0, 4.0, App.Vector(-10.0, -10.0, 6.0))
            shape = base.cut(pocket)
            obj = doc2.addObject("Part::Feature", "Peca")
            obj.Shape = shape
            doc2.recompute()
            floor_ref = None
            for i, face in enumerate(shape.Faces):
                if abs(face.CenterOfMass.z - 6.0) < 1e-5 and face.normalAt(0, 0).z > 0.99 and face.Area < 500.0:
                    floor_ref = ["Peca", f"Face{i + 1}"]
                    break
            self.assertIsNotNone(floor_ref)
            job = camdoc.create_job(doc2)
            setup = camdoc.add_setup(doc2, job, model=obj, stock=(100.0, 80.0, 12.0))
            setup.StockMode = "RelativeBox"
            setup.StockTopOffset = 1.0
            setup.StockSideOffset = 10.0
            setup.StockBottomOffset = 1.0
            td = models.empty_tool("flat_end_mill")
            td.update({"name": "EM D6", "number": 1, "diameter": 6.0, "flute_length": 30.0,
                       "overall_length": 80.0, "shank_diameter": 6.0})
            tool = camdoc.add_tool(doc2, td, job, setup=setup)
            p = opp.default_parameters(tool.Proxy.get_tool_data(tool), tpv.stock_context_for_setup(setup))
            p["passes"].update({"stepover": 4.0, "multiple_depths": True, "max_stepdown": 5.0})
            check_ref = _make_face(doc2, "CheckCentro", -2.0, 2.0, -2.0, 2.0, z=6.0)
            trim_ref = _make_face(doc2, "Trim16", -8.0, 8.0, -8.0, 8.0, z=6.0)

            def make_pocket(geometry):
                op = camdoc.add_operation(doc2, "mill_pocket_2d", job=job, setup=setup,
                                          tool=tool, parameters=p)
                op.Proxy.set_geometry(op, geometry)
                return tpv.generate_operation(op)

            base_geom = {"cut_area": {"refs": [floor_ref]}, "direction": "climb",
                         "boundary_side": "inside"}
            res0 = make_pocket(base_geom)
            self.assertTrue(res0["ok"], res0.get("error"))
            cuts0 = [m for m in res0["moves"] if m.get("type") == "cut"]
            self.assertTrue(cuts0)
            # Check no centro evita o miolo da cavidade.
            geom_check = {"cut_area": {"refs": [floor_ref]}, "check": {"refs": [check_ref]},
                          "direction": "climb", "boundary_side": "inside"}
            res_check = make_pocket(geom_check)
            self.assertTrue(res_check["ok"], res_check.get("error"))
            cuts_check = [m for m in res_check["moves"] if m.get("type") == "cut"]
            self.assertLess(len(cuts_check), len(cuts0))
            self.assertFalse(any(abs(m["x"]) < 5.0 and abs(m["y"]) < 5.0 for m in cuts_check))
            # Trim Boundary restringe o percurso para dentro do limite.
            geom_trim = {"cut_area": {"refs": [floor_ref]}, "trim_boundary": {"refs": [trim_ref]},
                         "direction": "climb", "boundary_side": "inside"}
            res_trim = make_pocket(geom_trim)
            self.assertTrue(res_trim["ok"], res_trim.get("error"))
            cuts_trim = [m for m in res_trim["moves"] if m.get("type") == "cut"]
            self.assertTrue(cuts_trim)
            self.assertLessEqual(max(max(abs(m["x"]), abs(m["y"])) for m in cuts_trim), 5.2)
            self.assertLess(float(res_trim["cut_length"]), float(res0["cut_length"]))
            # Fora da área com ilhas aninhadas: o laço interno vira furo
            # usinável dentro da ilha externa (região própria).
            outer_isl = _make_face(doc2, "IlhaExterna", -15.0, 15.0, -15.0, 15.0, z=6.0)
            inner_hole = _make_face(doc2, "FuroInterno", -6.0, 6.0, -6.0, 6.0, z=6.0)
            geom_nested = {"contour": {"refs": [outer_isl, inner_hole]}, "direction": "climb",
                           "boundary_side": "outside"}
            res_nested = make_pocket(geom_nested)
            self.assertTrue(res_nested["ok"], res_nested.get("error"))
            self.assertEqual(res_nested.get("cavities"), 2, res_nested)
            cuts_n = [m for m in res_nested["moves"] if m.get("type") == "cut"]
            self.assertTrue(any(abs(m["x"]) > 20.0 for m in cuts_n))
            self.assertTrue(any(abs(m["x"]) < 3.5 and abs(m["y"]) < 3.5 for m in cuts_n))
        finally:
            if doc2.Name in App.listDocuments():
                App.closeDocument(doc2.Name)

    def test_setup_tolerances_and_progress_callback(self):
        # Padrões do setup: acabamento 0,03? Não: 0,01 acabamento / 0,03 desbaste.
        self.assertAlmostEqual(self.setup.DefaultTolerance, 0.01, places=6)
        self.assertAlmostEqual(self.setup.RoughingTolerance, 0.03, places=6)
        self.assertAlmostEqual(opp.tolerance_for_kind("mill_contour_2d", self.setup), 0.01, places=6)
        self.assertAlmostEqual(opp.tolerance_for_kind("mill_adaptive", self.setup), 0.03, places=6)
        self.assertAlmostEqual(opp.tolerance_for_kind("mill_pocket_2d", self.setup), 0.03, places=6)
        self.setup.DefaultTolerance = 0.02
        self.assertAlmostEqual(opp.tolerance_for_kind("mill_face", self.setup), 0.02, places=6)
        # Callback de progresso da geração recebe marcos e termina em 100%.
        p = opp.merge_parameters(self.base)
        p["passes"].update({"stepover": 4.0, "multiple_depths": False, "pass_direction": "x",
                            "pass_mode": "zigzag"})
        op = camdoc.add_operation(self.doc, "mill_face", job=self.job, setup=self.setup,
                                  tool=self.tool, parameters=p)
        op.Proxy.set_geometry(op, {"boundary_mode": "stock", "tool_position": "inside", "direction": "climb"})
        events = []
        tpv.set_progress_callback(lambda pct, msg: events.append((pct, msg)))
        try:
            res = tpv.generate_operation(op)
        finally:
            tpv.set_progress_callback(None)
        self.assertTrue(res["ok"], res.get("error"))
        self.assertTrue(events)
        self.assertEqual(events[-1][0], 100)
        self.assertGreaterEqual(len(events), 3)
        self.assertTrue(any(0 < pct < 100 for pct, _ in events))
        # Cancelar a geração: callback levanta GenerationCancelled e a operação
        # fica como rascunho, sem trajetória.
        def cancel_cb(pct, _msg):
            if pct >= 5:
                raise tpv.GenerationCancelled("Geração cancelada pelo usuário.")
        tpv.set_progress_callback(cancel_cb)
        try:
            res_cancel = tpv.generate_operation(op)
        finally:
            tpv.set_progress_callback(None)
        self.assertFalse(res_cancel["ok"])
        self.assertTrue(res_cancel.get("cancelled"))
        self.assertEqual(op.Status, "Rascunho")
        self.assertIn("cancelada", op.StatusMessage.lower())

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
