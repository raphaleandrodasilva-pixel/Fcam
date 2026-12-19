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
from fcam import drill_templates as dtpl  # noqa: E402
from fcam import models  # noqa: E402
from fcam import operation_params as opp  # noqa: E402
from fcam import toolpath as tpv  # noqa: E402


def pyramid_shape(base=40.0, top=20.0, height=30.0):
    def wire(size, z):
        h = size / 2.0
        pts = [App.Vector(-h, -h, z), App.Vector(h, -h, z), App.Vector(h, h, z),
               App.Vector(-h, h, z), App.Vector(-h, -h, z)]
        return Part.makePolygon(pts)
    return Part.makeLoft([wire(base, -height), wire(top, 0.0)], True)


class E7Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.doc = App.newDocument("FcamE7")

    def tearDown(self):
        if self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)
        self.tmp.cleanup()

    def _base_doc(self):
        box = self.doc.addObject("Part::Feature", "Placa")
        box.Shape = Part.makeBox(60.0, 40.0, 10.0, App.Vector(0.0, 0.0, 0.0))
        self.doc.recompute()
        job = camdoc.create_job(self.doc)
        setup = camdoc.add_setup(self.doc, job, model=box, stock=(64.0, 44.0, 12.0))
        setup.StockMode = "FixedBox"
        td = models.empty_tool("flat_end_mill")
        td.update({"name": "EM D10 E7", "number": 1, "diameter": 10.0, "flute_length": 30.0,
                   "overall_length": 80.0, "shank_diameter": 10.0,
                   "cutting_data": [{"material": "aluminium_6061", "rpm": 4000,
                                     "feed_per_tooth": 0.05, "stepdown": 2.0, "stepover": 5.0,
                                     "coolant": "flood"}]})
        tool = camdoc.add_tool(self.doc, td, job, setup=setup)
        top_face = ["Placa", "Face6"]
        for i, f in enumerate(box.Shape.Faces):
            try:
                if abs(f.CenterOfMass.z - 10.0) < 1e-5 and f.normalAt(0, 0).z > 0.99:
                    top_face = ["Placa", f"Face{i + 1}"]
                    break
            except Exception:
                continue
        return box, job, setup, tool, top_face

    def test_e7_rest2d_boolean_and_predrill_separate(self):
        box, job, setup, tool, top_face = self._base_doc()
        p = opp.default_parameters(tool.Proxy.get_tool_data(tool), tpv.stock_context_for_setup(setup))
        p["passes"].update({"multiple_depths": False, "finish_passes": 1,
                            "rest_machining": True, "rest_tool_diameter": 16.0,
                            "pre_drill_entry": True, "pre_drill_depth": 3.0})
        op = camdoc.add_operation(self.doc, "mill_contour_2d", job=job, setup=setup,
                                  tool=tool, parameters=p)
        op.Proxy.set_geometry(op, {"contour": {"refs": [top_face]}, "side": "inside"})
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        self.assertGreater(res.get("rest_boolean_area", 0.0), 0.0)
        self.assertGreaterEqual(res.get("rest_boolean_loops", 0), 1)
        self.assertTrue(any(m.get("rest_boolean") for m in res["moves"]))
        self.assertGreaterEqual(res.get("rest_corners", 0), 4)
        pd = res.get("pre_drill") or {}
        self.assertTrue(pd.get("separate_operation"), pd)
        child = self.doc.getObject(str(pd.get("operation_name", "")))
        self.assertIsNotNone(child)
        self.assertEqual(child.Kind, "mill_drill")
        self.assertNotEqual(child.Tool, tool)
        self.assertLess(float(child.Tool.Diameter), float(tool.Diameter))
        self.assertEqual(child.Status, "Gerada")
        child_moves = tpv.operation_toolpath(child).get("moves", [])
        self.assertTrue(any(m.get("type") == "plunge" for m in child_moves))
        # Regenerar a mãe reutiliza a operação de pré-furação e a ferramenta.
        ops_before = len(camdoc.job_operations(job))
        tools_before = len(camdoc.job_tools(job))
        res2 = tpv.generate_operation(op)
        self.assertTrue(res2["ok"], res2.get("error"))
        self.assertEqual(len(camdoc.job_operations(job)), ops_before)
        self.assertEqual(len(camdoc.job_tools(job)), tools_before)

    def test_e7_trace_engrave_surface_normal_offset(self):
        # Cunha com topo inclinado: z = 5 + 0.25*x (normal com componente X e Z).
        pts = [App.Vector(0, 0, 0), App.Vector(20, 0, 0), App.Vector(20, 0, 10),
               App.Vector(0, 0, 5), App.Vector(0, 0, 0)]
        face = Part.Face(Part.makePolygon(pts))
        wedge = face.extrude(App.Vector(0, 20, 0))
        model = self.doc.addObject("Part::Feature", "Cunha")
        model.Shape = wedge
        curve = self.doc.addObject("Part::Feature", "Curva")
        curve.Shape = Part.makePolygon([App.Vector(4, 5, 6), App.Vector(16, 5, 9),
                                        App.Vector(16, 10, 9)])
        self.doc.recompute()
        job = camdoc.create_job(self.doc)
        setup = camdoc.add_setup(self.doc, job, model=model, stock=(30.0, 30.0, 20.0))
        td = models.empty_tool("ball_end_mill")
        td.update({"name": "Ball D2 E7", "number": 3, "diameter": 2.0, "corner_radius": 1.0,
                   "flute_length": 20.0, "overall_length": 60.0, "shank_diameter": 2.0})
        tool = camdoc.add_tool(self.doc, td, job, setup=setup)
        refs = [["Curva", f"Edge{i + 1}"] for i in range(len(curve.Shape.Edges))]
        p = opp.default_parameters(tool.Proxy.get_tool_data(tool), tpv.stock_context_for_setup(setup))
        p["passes"].update({"trace_offset": 0.5, "tolerance": 0.01, "smoothing": 0})
        op = camdoc.add_operation(self.doc, "mill_trace", job=job, setup=setup, tool=tool, parameters=p)
        op.Proxy.set_geometry(op, {"contour": {"refs": refs}, "side": "outside"})
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        self.assertTrue(res.get("surface_normal_offset"))
        cuts = [m for m in res["moves"] if m.get("type") == "cut"]
        self.assertTrue(cuts)
        # Ponto original inicial local (4,5,6) menos origem; o offset normal
        # desloca X e Z (não só Z).
        origin = tpv.stock_context_for_setup(setup)
        x0 = 4.0 - float(origin["origin_x"])
        z0 = 6.0 - float(origin["origin_z"])
        self.assertGreater(abs(cuts[0]["x"] - x0), 0.03)
        self.assertGreater(abs(cuts[0]["z"] - z0), 0.1)
        # Engrave: profundidade deslocada pela normal da superfície 3D.
        eng_cuts = {}
        for dep in (0.1, 0.5):
            pe = opp.default_parameters(tool.Proxy.get_tool_data(tool), tpv.stock_context_for_setup(setup))
            pe["passes"].update({"engrave_depth": dep, "engrave_passes": 1, "tolerance": 0.01,
                                 "smoothing": 0})
            oe = camdoc.add_operation(self.doc, "mill_engrave", job=job, setup=setup, tool=tool, parameters=pe)
            oe.Proxy.set_geometry(oe, {"contour": {"refs": refs}, "side": "outside"})
            re = tpv.generate_operation(oe)
            self.assertTrue(re["ok"], re.get("error"))
            self.assertTrue(re.get("surface_normal_offset"))
            ecuts = [m for m in re["moves"] if m.get("type") == "cut"]
            self.assertTrue(ecuts)
            eng_cuts[dep] = ecuts[0]
        # A profundidade segue a normal da superfície (componentes X e Z).
        ddx = eng_cuts[0.1]["x"] - eng_cuts[0.5]["x"]
        ddz = eng_cuts[0.1]["z"] - eng_cuts[0.5]["z"]
        self.assertGreater(abs(ddx), 0.02, (eng_cuts[0.1], eng_cuts[0.5]))
        self.assertGreater(abs(ddz), 0.2, (eng_cuts[0.1], eng_cuts[0.5]))

    def test_e7_pencil_rest3d_metadata_and_wire_tolerance(self):
        model = self.doc.addObject("Part::Feature", "Piramide")
        model.Shape = pyramid_shape()
        self.doc.recompute()
        job = camdoc.create_job(self.doc)
        setup = camdoc.add_setup(self.doc, job, model=model, stock=(50.0, 50.0, 40.0))
        setup.StockMode = "FixedBox"
        setup.StockType = "Box"
        setup.StockLength = 50.0
        setup.StockWidth = 50.0
        setup.StockHeight = 40.0
        td = models.empty_tool("ball_end_mill")
        td.update({"name": "Ball D6 E7", "number": 4, "diameter": 6.0, "corner_radius": 3.0,
                   "flute_length": 20.0, "overall_length": 60.0, "shank_diameter": 6.0})
        tool = camdoc.add_tool(self.doc, td, job, setup=setup)
        base = opp.default_parameters(tool.Proxy.get_tool_data(tool), tpv.stock_context_for_setup(setup))
        base["passes"].update({"stepover": 4.0, "pass_angle": 0.0, "pass_mode": "zigzag",
                               "tolerance": 0.05, "stock_3d": 0.0, "multiple_depths": False})
        base["geometry"].update({"boundary_mode": "stock", "tool_position": "inside"})
        pp = opp.merge_parameters(base)
        pp["passes"].update({"pencil_min_angle": 20.0, "pencil_depth": 0.1})
        op = camdoc.add_operation(self.doc, "mill_3d_pencil", job=job, setup=setup, tool=tool, parameters=pp)
        rp = tpv.generate_operation(op)
        self.assertTrue(rp["ok"], rp.get("error"))
        self.assertGreater(rp.get("feature_edges", 0), 0)
        self.assertEqual(rp.get("feature_edges"), rp.get("convex_edges", 0) + rp.get("concave_edges", 0))
        self.assertIn("closed_chains", rp)
        pr = opp.merge_parameters(base)
        pr["passes"].update({"rest_previous_diameter": 10.0, "rest_threshold": 0.02})
        opr = camdoc.add_operation(self.doc, "mill_3d_rest", job=job, setup=setup, tool=tool, parameters=pr)
        rr = tpv.generate_operation(opr)
        self.assertTrue(rr["ok"], rr.get("error"))
        self.assertEqual(rr.get("rest_algorithm"), "volumetric_heightmap")
        self.assertGreater(rr.get("rest_samples", 0), 0)

    def test_e7_pencil_no_gouge_and_volumetric_rest3d(self):
        from fcam.mill3d import base as b3
        from fcam.mill3d import workspace as ws3
        model = self.doc.addObject("Part::Feature", "BlocoBolso")
        blk = Part.makeBox(40.0, 40.0, 20.0, App.Vector(-20.0, -20.0, -20.0))
        pocket = Part.makeBox(20.0, 20.0, 10.0, App.Vector(-10.0, -10.0, -10.0))
        model.Shape = blk.cut(pocket)
        self.doc.recompute()
        job = camdoc.create_job(self.doc)
        setup = camdoc.add_setup(self.doc, job, model=model, stock=(40.0, 40.0, 20.0))
        td = models.empty_tool("ball_end_mill")
        td.update({"name": "Ball D6 rest", "number": 5, "diameter": 6.0, "corner_radius": 3.0,
                   "flute_length": 20.0, "overall_length": 60.0, "shank_diameter": 6.0})
        tool = camdoc.add_tool(self.doc, td, job, setup=setup)
        base = opp.default_parameters(tool.Proxy.get_tool_data(tool), tpv.stock_context_for_setup(setup))
        base["passes"].update({"stepover": 1.0, "pass_angle": 0.0, "pass_mode": "zigzag",
                               "tolerance": 0.0, "stock_3d": 0.0, "multiple_depths": False})
        base["geometry"].update({"boundary_mode": "stock", "tool_position": "center"})
        pp = opp.merge_parameters(base)
        pp["passes"].update({"pencil_min_angle": 30.0, "pencil_depth": 0.0})
        op = camdoc.add_operation(self.doc, "mill_3d_pencil", job=job, setup=setup, tool=tool, parameters=pp)
        rp = tpv.generate_operation(op)
        self.assertTrue(rp["ok"], rp.get("error"))
        _d, _s, tl, _p, _c, _h, mesh, _o = ws3.prepare(op)
        cut = b3.cutter_from_tool(tl, 0.0)
        cuts = [m for m in rp["moves"] if m["type"] == "cut"]
        self.assertTrue(cuts)
        for m in cuts:
            self.assertGreaterEqual(m["z"], b3.drop_cutter(mesh, cut, m["x"], m["y"]) - 0.02, m)
        # Rest 3D volumétrico: Ø6 depois de Ø10 só nos cantos/paredes do bolso.
        pr = opp.merge_parameters(base)
        pr["passes"].update({"rest_previous_diameter": 10.0, "rest_threshold": 0.05})
        opr = camdoc.add_operation(self.doc, "mill_3d_rest", job=job, setup=setup, tool=tool, parameters=pr)
        rr = tpv.generate_operation(opr)
        self.assertTrue(rr["ok"], rr.get("error"))
        self.assertEqual(rr.get("rest_algorithm"), "volumetric_heightmap")
        rcuts = [m for m in rr["moves"] if m["type"] == "cut"]
        self.assertTrue(rcuts)
        zmin = min(m["z"] for m in rcuts)
        low = [m for m in rcuts if m["z"] < zmin + 0.5]
        self.assertTrue(low)
        # Fundo do bolso (triângulos planos entre o topo e a base da malha).
        zs_all = sorted({round(v[2], 4) for t in mesh.triangles for v in t})
        floor_z = zs_all[1]
        fl = [v for t in mesh.triangles if all(abs(v[2] - floor_z) < 1e-6 for v in t) for v in t]
        fx0, fx1 = min(v[0] for v in fl), max(v[0] for v in fl)
        fy0, fy1 = min(v[1] for v in fl), max(v[1] for v in fl)
        self.assertAlmostEqual(fx1 - fx0, 20.0, delta=0.01)
        for m in low:
            # A Ø10 limpa o centro do fundo: sobra só perto das paredes.
            wall = min(m["x"] - fx0, fx1 - m["x"], m["y"] - fy0, fy1 - m["y"])
            # 5 mm (raio da Ø10) + 1 célula de grade de margem.
            self.assertLess(wall, 5.0 + float(rr.get("rest_grid", 1.0)) + 0.3, m)
        # O centro do fundo (a 10 mm das paredes) não recebe corte.
        self.assertFalse([m for m in low if min(m["x"] - fx0, fx1 - m["x"], m["y"] - fy0, fy1 - m["y"]) > 8.0])

    def test_e7_drill_template_multi_step(self):
        path = Path(self.tmp.name) / "templates.json"
        tpl = dtpl.template_from_rows("Centro + furo + rosca E7", [
            {"role": "spot", "cycle": "drill", "diameter": 3.0, "peck_depth": 1.0, "dwell_time": 0.5},
            {"role": "drill", "cycle": "peck", "diameter": 6.0, "peck_depth": 2.0, "dwell_time": 0.0},
            {"role": "thread", "cycle": "tap", "diameter": 6.0, "peck_depth": 1.5, "dwell_time": 0.0},
        ])
        self.assertEqual(len(tpl["operations"]), 3)
        self.assertEqual([o["role"] for o in tpl["operations"]], ["spot", "drill", "thread"])
        self.assertEqual([o["tool"]["diameter"] for o in tpl["operations"]], [3.0, 6.0, 6.0])
        dtpl.save_drill_template("Centro + furo + rosca E7", tpl, path)
        loaded = dtpl.list_drill_templates(path)
        self.assertIn("Centro + furo + rosca E7", loaded)
        self.assertEqual(len(loaded["Centro + furo + rosca E7"]["operations"]), 3)


if __name__ == "__main__":
    unittest.main()
