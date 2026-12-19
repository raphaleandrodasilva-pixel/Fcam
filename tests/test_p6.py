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
from fcam import post  # noqa: E402
from fcam import toolpath as tpv  # noqa: E402


def _pyramid_shape(base=40.0, top=20.0, height=30.0):
    def wire(size, z):
        h = size / 2.0
        pts = [App.Vector(-h, -h, z), App.Vector(h, -h, z), App.Vector(h, h, z),
               App.Vector(-h, h, z), App.Vector(-h, -h, z)]
        return Part.makePolygon(pts)
    return Part.makeLoft([wire(base, -height), wire(top, 0.0)], True)


class P6Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.doc = App.newDocument("FcamP6Test")
        self.plate = self.doc.addObject("Part::Feature", "Placa")
        self.plate.Shape = Part.makeBox(60.0, 40.0, 10.0)
        self.doc.recompute()
        self.job = camdoc.create_job(self.doc)
        self.setup = camdoc.add_setup(self.doc, self.job, model=self.plate, stock=(64.0, 44.0, 12.0))
        self.setup.StockMode = "RelativeBox"
        self.setup.StockTopOffset = 1.0
        self.setup.StockSideOffset = 2.0
        self.setup.StockBottomOffset = 1.0
        self.setup.StockMode = "RelativeBox"
        self.setup.StockSideOffset = 2.0
        self.setup.StockTopOffset = 1.0
        self.setup.StockBottomOffset = 1.0
        td = models.empty_tool("flat_end_mill")
        td.update({"name": "EM D6", "number": 1, "diameter": 6.0, "flute_length": 30.0,
                   "overall_length": 80.0, "shank_diameter": 6.0})
        self.tool = camdoc.add_tool(self.doc, td, self.job, setup=self.setup)
        self.ctx = tpv.stock_context_for_setup(self.setup)
        self.base_params = opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool), self.ctx)
        self.top_face = None
        for i, face in enumerate(self.plate.Shape.Faces):
            if abs(face.CenterOfMass.z - 10.0) < 1e-5 and face.normalAt(0, 0).z > 0.99:
                self.top_face = ["Placa", f"Face{i + 1}"]
                break

    def tearDown(self):
        if self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)
        self.tmp.cleanup()

    def _op(self, kind, passes=None, geometry=None, linking=None, tool=None):
        p = opp.merge_parameters(self.base_params)
        for k, v in (passes or {}).items():
            p["passes"][k] = v
        for k, v in (linking or {}).items():
            p["linking"][k] = v
        op = camdoc.add_operation(self.doc, kind, job=self.job, setup=self.setup,
                                  tool=tool or self.tool, parameters=p)
        if geometry is not None:
            op.Proxy.set_geometry(op, geometry)
        return op

    def test_p6_predrill_entry_and_tolerance_smoothing(self):
        # Contorno quadrado simples para pré-furação no ponto de entrada escolhido.
        p = opp.merge_parameters(self.base_params)
        p["passes"].update({"multiple_depths": False, "pre_drill_entry": True, "pre_drill_depth": 3.0})
        p["linking"]["entry"] = {"mode": "absolute", "x": 25.0, "y": 22.0, "z": 0.0}
        op = camdoc.add_operation(self.doc, "mill_contour_2d", job=self.job, setup=self.setup,
                                  tool=self.tool, parameters=p)
        refs = [["Placa", f"Edge{i+1}"] for i, e in enumerate(self.plate.Shape.Edges)
                if abs(e.CenterOfMass.z - 10.0) < 1e-5]
        op.Proxy.set_geometry(op, {"contour": {"refs": refs}})
        r = tpv.generate_operation(op)
        self.assertTrue(r["ok"], r.get("error"))
        self.assertIn("pre_drill", r)
        pd = r["pre_drill"]
        # O ponto de entrada é gravado no WCS (como no editor e no Contorno).
        self.assertAlmostEqual(pd["x"], 25.0, places=3)
        self.assertAlmostEqual(pd["y"], 22.0, places=3)
        self.assertAlmostEqual(pd["bottom"], pd["top"] - 3.0, places=3)
        # E7: pré-furação é uma operação separada de furação com ferramenta própria.
        self.assertTrue(pd.get("separate_operation"), pd)
        child = self.doc.getObject(str(pd.get("operation_name", "")))
        self.assertIsNotNone(child)
        self.assertEqual(child.Kind, "mill_drill")
        self.assertNotEqual(child.Tool, self.tool)
        child_moves = tpv.operation_toolpath(child).get("moves", [])
        plunges = [m for m in child_moves if m["type"] == "plunge" and
                   abs(m["x"] - pd["x"]) < 1e-4 and abs(m["y"] - pd["y"]) < 1e-4]
        self.assertTrue(plunges)
        self.assertAlmostEqual(min(m["z"] for m in plunges), pd["bottom"], places=2)
        # Mais de um mergulho (picadas) até o fundo pedido.
        self.assertGreaterEqual(len([m for m in plunges if m["z"] < pd["top"] - 1e-6]), 2)
        # Tolerância/suavização em Circular (antes só contorno/cavidade).
        def circle_op(tol, smooth):
            pp = opp.merge_parameters(self.base_params)
            pp["passes"].update({"circle_mode": "hole", "circle_diameter": 20.0,
                                 "circle_offset": 0.0, "tolerance": tol, "smoothing": smooth,
                                 "multiple_depths": False})
            o = camdoc.add_operation(self.doc, "mill_circle", job=self.job, setup=self.setup,
                                     tool=self.tool, parameters=pp)
            o.Proxy.set_geometry(o, {"contour": {"refs": [self.top_face]}})
            return tpv.generate_operation(o)
        r0 = circle_op(0.0, 0)
        r1 = circle_op(0.8, 1)
        self.assertTrue(r0["ok"] and r1["ok"], (r0.get("error"), r1.get("error")))
        self.assertNotEqual(len([m for m in r0["moves"] if m["type"] == "cut"]),
                            len([m for m in r1["moves"] if m["type"] == "cut"]))
        # Tolerância na interface visível para estratégias (verificado também no UI test).
        ui_src = "\n".join(f.read_text(encoding="utf-8") for f in
                           [Path(ROOT) / "fcam" / "operation_editor.py", *sorted((Path(ROOT) / "fcam" / "opeditor").glob("*.py"))])
        self.assertIn('getattr(self, "tolerance_spin", None), True', ui_src)
        self.assertIn('getattr(self, "smoothing_spin", None), True', ui_src)

    def test_p6_rest_corners_arcs_and_trace_engrave_compensation(self):
        # Contorno com rest machining: identifica cantos e gera laços locais.
        p = opp.merge_parameters(self.base_params)
        p["passes"].update({"rest_machining": True, "rest_tool_diameter": 16.0,
                            "multiple_depths": False, "finish_passes": 1})
        op = camdoc.add_operation(self.doc, "mill_contour_2d", job=self.job, setup=self.setup,
                                  tool=self.tool, parameters=p)
        refs = [["Placa", f"Edge{i+1}"] for i, e in enumerate(self.plate.Shape.Edges)
                if abs(e.CenterOfMass.z - 10.0) < 1e-5]
        op.Proxy.set_geometry(op, {"contour": {"refs": refs}})
        r = tpv.generate_operation(op)
        self.assertTrue(r["ok"], r.get("error"))
        self.assertGreaterEqual(r.get("rest_corners", 0), 4, r)
        corner_moves = [m for m in r["moves"] if m.get("corner_rest")]
        self.assertGreaterEqual(len(corner_moves), 8)
        # Os passes de canto ficam perto dos cantos do contorno (±30, ±20 no WCS).
        xs = [m["x"] for m in corner_moves]
        ys = [m["y"] for m in corner_moves]
        self.assertTrue(any(abs(abs(x) - 30.0) < 8.0 for x in xs), xs[:10])
        self.assertTrue(any(abs(abs(y) - 20.0) < 8.0 for y in ys), ys[:10])

        # Placa com furo central Ø12 para Bore/Rosca em arcos.
        plate = self.doc.addObject("Part::Feature", "PlacaFuro")
        box = Part.makeBox(60.0, 40.0, 10.0)
        hole = Part.makeCylinder(6.0, 12.0, App.Vector(30.0, 20.0, -1.0))
        plate.Shape = box.cut(hole)
        self.doc.recompute()
        top_f = None
        for i, face in enumerate(plate.Shape.Faces):
            if abs(face.CenterOfMass.z - 10.0) < 1e-5 and face.normalAt(0, 0).z > 0.99:
                top_f = ["PlacaFuro", f"Face{i + 1}"]
                break
        refs_h = [top_f]
        bore = self._op("mill_bore", {"bore_diameter": 12.0, "bore_pitch": 1.5, "bore_depth": 4.0},
                        {"contour": {"refs": refs_h}})
        rb = tpv.generate_operation(bore)
        self.assertTrue(rb["ok"], rb.get("error"))
        arcs_b = [m for m in rb["moves"] if m.get("arc") in ("cw", "ccw")]
        self.assertTrue(arcs_b)
        self.assertTrue(all("i" in m and "j" in m for m in arcs_b))
        self.assertIn("G03", post.fanuc_gcode(bore))
        thr = self._op("mill_thread", {"thread_mode": "internal", "thread_diameter": 12.0,
                                        "thread_pitch": 1.5, "thread_starts": 1},
                       {"contour": {"refs": refs_h}})
        rt = tpv.generate_operation(thr)
        self.assertTrue(rt["ok"], rt.get("error"))
        arcs_t = [m for m in rt["moves"] if m.get("arc") in ("cw", "ccw")]
        self.assertTrue(arcs_t)
        self.assertTrue('arc' in arcs_t[0] and 'i' in arcs_t[0] and 'j' in arcs_t[0])
        gc_t = post.fanuc_gcode(thr)
        self.assertIn("G03", gc_t)
        self.assertIn("I", gc_t)
        self.assertIn("J", gc_t)

        # Trace/Engrave com compensação no CAM (offset XY) e no controle (G41/G42).
        curve = self.doc.addObject("Part::Feature", "Linha")
        curve.Shape = Part.makePolygon([App.Vector(15.0, 20.0, 10.0), App.Vector(45.0, 20.0, 10.0),
                                       App.Vector(45.0, 25.0, 10.0)])
        self.doc.recompute()
        cref = [["Linha", f"Edge{i+1}"] for i in range(len(curve.Shape.Edges))]

        def trace(comp, smooth=0, tol=0.0):
            p = opp.merge_parameters(self.base_params)
            p["passes"].update({"trace_offset": -0.5, "smoothing": smooth, "tolerance": tol})
            p["geometry"]["compensation"] = comp
            o = camdoc.add_operation(self.doc, "mill_trace", job=self.job, setup=self.setup,
                                     tool=self.tool, parameters=p)
            o.Proxy.set_geometry(o, {"contour": {"refs": cref}})
            return o, tpv.generate_operation(o)
        o_off, r_off = trace("off")
        o_cam, r_cam = trace("in_computer")
        o_ctl, r_ctl = trace("in_control")
        for rr in (r_off, r_cam, r_ctl):
            self.assertTrue(rr["ok"], rr.get("error"))
        pts_off = [(m["x"], m["y"]) for m in r_off["moves"] if m["type"] == "cut"]
        pts_cam = [(m["x"], m["y"]) for m in r_cam["moves"] if m["type"] == "cut"]
        pts_ctl = [(m["x"], m["y"]) for m in r_ctl["moves"] if m["type"] == "cut"]
        self.assertEqual(len(pts_ctl), len(pts_off))
        # no controle o caminho nominal é preservado (G41 no pós) e há G40 no fim.
        self.assertEqual(len(pts_ctl), len(pts_off))
        self.assertAlmostEqual(pts_ctl[0][1], pts_off[0][1], places=4)
        gc_ctl = post.fanuc_gcode(o_ctl)
        self.assertIn("G41", gc_ctl)
        self.assertIn("G40", gc_ctl)
        # no CAM desloca pela normal em distância igual ao raio (3 mm) nos
        # trechos retos (na curva o join usa a média das normais).
        self.assertEqual(len(pts_cam), len(pts_off))
        diffs = [abs(a[1] - b[1]) for a, b in zip(pts_cam, pts_off)]
        self.assertGreater(max(diffs), 2.9)
        self.assertLessEqual(max(diffs), 3.0 + 1e-4)
        self.assertGreater(max(diffs), 0.0)

        eng = self._op("mill_engrave", {"engrave_depth": 0.3, "engrave_passes": 1},
                       {"contour": {"refs": cref}})
        eng.Proxy.set_parameters(eng, {**opp.merge_parameters(eng.Proxy.get_parameters(eng)),
                                       "geometry": {**eng.Proxy.get_parameters(eng)["geometry"],
                                                    "compensation": "in_computer"}})
        re = tpv.generate_operation(eng)
        self.assertTrue(re["ok"], re.get("error"))
        self.assertEqual(re.get("compensation_active"), False)

    def test_p6_scallop_real_variable_step(self):
        older = self.doc.getObject("Placa")
        older.Shape = _pyramid_shape()
        self.setup.StockMode = "FixedBox"
        self.setup.StockType = "Box"
        self.setup.StockLength = 50.0
        self.setup.StockWidth = 50.0
        self.setup.StockHeight = 40.0
        self.doc.recompute()
        td = models.empty_tool("ball_end_mill")
        td.update({"name": "Ball D6", "number": 2, "diameter": 6.0, "corner_radius": 3.0,
                   "flute_length": 30.0, "overall_length": 80.0})
        ball = camdoc.add_tool(self.doc, td, self.job, setup=self.setup)
        p = opp.default_parameters(ball.Proxy.get_tool_data(ball), tpv.stock_context_for_setup(self.setup))
        p["passes"].update({"stepover": 4.0, "pass_angle": 0.0, "pass_mode": "zigzag",
                            "tolerance": 0.08, "stock_3d": 0.0, "multiple_depths": False,
                            "scallop_height": 0.1})
        p["geometry"].update({"boundary_mode": "stock", "tool_position": "inside"})
        op = camdoc.add_operation(self.doc, "mill_3d_scallop", job=self.job, setup=self.setup,
                                  tool=ball, parameters=p)
        r = tpv.generate_operation(op)
        self.assertTrue(r["ok"], r.get("error"))
        self.assertTrue(r.get("variable_step"))
        self.assertEqual(r["kind"], "mill_3d_scallop")
        self.assertAlmostEqual(r["stepover"], 2.0 * math.sqrt(2.0 * 3.0 * 0.1 - 0.1 ** 2), places=3)
        self.assertGreater(r["passes"], 0)
        steps = r.get("scallop_steps") or []
        self.assertTrue(steps)
        self.assertLessEqual(max(steps), r["stepover"] + 1e-6)
        self.assertLess(min(steps), r["stepover"] * 0.99)  # encolhe em trechos inclinados
        # muda a altura de crista -> muda o número de linhas/passes
        p2 = opp.merge_parameters(p); p2["passes"]["scallop_height"] = 0.25
        op.Proxy.set_parameters(op, p2)
        r2 = tpv.generate_operation(op)
        self.assertTrue(r2["ok"], r2.get("error"))
        self.assertLessEqual(r2["scan_lines"], r["scan_lines"])


if __name__ == "__main__":
    unittest.main()
