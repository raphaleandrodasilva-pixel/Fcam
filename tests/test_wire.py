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
from fcam.sim import path as simpath  # noqa: E402
from fcam.wire import geo as wgeo  # noqa: E402


class WireTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.doc = App.newDocument("FcamWireTest")
        # Placa 20x20 centrada na origem (origem do WCS em 0,0)
        self.plate = self.doc.addObject("Part::Feature", "Placa")
        self.plate.Shape = Part.makeBox(20.0, 20.0, 20.0, App.Vector(-10.0, -10.0, -10.0))
        self.doc.recompute()
        self.job = camdoc.create_job(self.doc)
        self.setup = camdoc.add_setup(self.doc, self.job, model=self.plate, stock=(20.0, 20.0, 20.0),
                                      operation_type="Wire")
        self.setup.WireThickness = 20.0
        self.setup.WireZeroZ = 0.0
        self.setup.WireGuideUpperZ = 30.0
        self.setup.WireGuideLowerZ = -25.0
        self.doc.recompute()
        tw = models.empty_tool("wire")
        tw.update({"name": "Fio 0,25", "number": 9, "diameter": 0.25})
        self.tool = camdoc.add_tool(self.doc, tw, self.job, setup=self.setup)
        top_face = None
        for i, face in enumerate(self.plate.Shape.Faces):
            c = face.CenterOfMass
            if abs(c.z - 10.0) < 1e-5 and face.normalAt(0, 0).z > 0.99:
                top_face = ["Placa", f"Face{i + 1}"]
                break
        self.refs = [top_face]

    def tearDown(self):
        if self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)
        self.tmp.cleanup()

    def _params(self, **passes):
        p = opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool),
                                   tpv.stock_context_for_setup(self.setup))
        for k, v in passes.items():
            p["passes"][k] = v
        return p

    def _op(self, kind, passes=None, geometry=None, linking=None):
        p = self._params(**(passes or {}))
        if linking:
            p["linking"].update(linking)
        geom = {"contour": {"refs": self.refs}, "side": "inside", "direction": "climb"}
        if geometry:
            geom.update(geometry)
        op = camdoc.add_operation(self.doc, kind, job=self.job, setup=self.setup,
                                  tool=self.tool, parameters=p)
        op.Proxy.set_geometry(op, geom)
        return op

    def test_w1_square20_offsets_corners_passes_bridge_entry_and_comp(self):
        # Offset = raio + gap + sobremetal; 3 passadas com D diferentes e skims alternados.
        op = self._op("wire_contour", {"wire_diameter": 0.25, "wire_gap": 0.03, "wire_stock": 0.1,
                                       "wire_skim_passes": 2, "wire_alternate_skim": True,
                                       "wire_compensation": "control"})
        r = tpv.generate_operation(op)
        self.assertTrue(r["ok"], r.get("error"))
        self.assertEqual(r["kind"], "wire_contour")
        self.assertAlmostEqual(r["wire"]["offset_base"], 0.155, places=4)
        self.assertAlmostEqual(r["wire_passes"][0]["offset"], 0.255, places=4)
        self.assertEqual(len(r["wire_passes"]), 3)
        ds = [p["d_number"] for p in r["wire_passes"]]
        self.assertEqual(len(set(ds)), 3, ds)
        self.assertEqual([p["direction"] for p in r["wire_passes"]], ["ccw", "cw", "ccw"])
        self.assertGreater(r["wire_passes"][0]["offset"], r["wire_passes"][-1]["offset"])
        self.assertAlmostEqual(r["wire_passes"][-1]["offset"], 0.155, places=4)
        # No controle, o caminho programado é nominal (±10) e o pós aplica G41/G42 D.
        cuts = [m for m in r["wire_passes"][0]["moves"] if m["type"] == "cut"]
        self.assertAlmostEqual(max(abs(m["x"]) for m in cuts), 10.0, places=2)
        self.assertAlmostEqual(max(abs(m["y"]) for m in cuts), 10.0, places=2)
        gcode = post.fanuc_gcode(op)
        self.assertIn("G41", gcode)
        self.assertIn("D01", gcode)
        self.assertIn("G40", gcode)
        self.assertIn("G92", gcode)
        self.assertIn("M60", gcode)
        self.assertIn("M50", gcode)
        # No CAM, o offset é calculado no percurso e o pós NÃO emite G41/G42/D.
        op_cam = self._op("wire_contour", {"wire_skim_passes": 0, "wire_compensation": "cam"})
        rcam = tpv.generate_operation(op_cam)
        self.assertTrue(rcam["ok"], rcam.get("error"))
        cuts_cam = [m for m in rcam["wire_passes"][0]["moves"] if m["type"] == "cut"]
        self.assertAlmostEqual(max(abs(m["x"]) for m in cuts_cam), 10.0 - 0.255, places=2)
        self.assertAlmostEqual(max(abs(m["y"]) for m in cuts_cam), 10.0 - 0.255, places=2)
        gcam = post.fanuc_gcode(op_cam)
        self.assertNotIn("G41", gcam)
        self.assertNotIn("G42", gcam)
        self.assertNotIn("G40", gcam)
        # Nunca os dois: o modo CAM não pode carregar código de compensação.
        self.assertEqual(rcam["wire_passes"][0].get("compensation_code"), "")

        # Entrada/saída reta e em arco a partir do furo de passagem.
        op_entry = self._op("wire_contour", {"wire_skim_passes": 0, "wire_entry_type": "arc",
                                             "wire_entry_radius": 5.0},
                            geometry={"start_hole": {"x": 0.0, "y": 0.0}})
        re = tpv.generate_operation(op_entry)
        self.assertTrue(re["ok"], re.get("error"))
        leads = [m for m in re["moves"] if m["type"] in ("lead_in", "lead_out")]
        self.assertGreaterEqual(len(leads), 2)
        self.assertTrue(any(m.get("arc") in ("cw", "ccw") for m in leads))
        # o rápido posiciona no furo escolhido antes do lead-in; o lead-out volta ao furo
        self.assertEqual(re["moves"][0]["type"], "rapid")
        self.assertAlmostEqual(re["moves"][0]["x"], 0.0, places=3)
        self.assertAlmostEqual(re["moves"][0]["y"], 0.0, places=3)
        lead_outs = [m for m in leads if m["type"] == "lead_out"]
        self.assertTrue(lead_outs)
        self.assertAlmostEqual(lead_outs[-1]["x"], 0.0, places=3)
        self.assertAlmostEqual(lead_outs[-1]["y"], 0.0, places=3)
        ge = post.fanuc_gcode(op_entry)
        self.assertTrue("G02" in ge or "G03" in ge)
        self.assertIn("I", ge)
        self.assertIn("J", ge)

        # Ponte de retenção: comprimento, parada programada e corte final separado.
        op_br = self._op("wire_contour", {"wire_skim_passes": 0, "wire_bridge": True,
                                          "wire_bridge_length": 4.0, "wire_bridge_stop": "M00"})
        rb = tpv.generate_operation(op_br)
        self.assertTrue(rb["ok"], rb.get("error"))
        self.assertIsNotNone(rb.get("bridge"))
        self.assertAlmostEqual(rb["bridge"]["length"], 4.0, places=3)
        self.assertEqual(rb["bridge"]["stop"], "M00")
        self.assertEqual(rb["wire_passes"][-1]["kind"], "bridge")
        self.assertEqual(rb["wire_passes"][0]["kind"], "rough")
        brg_cuts = [m for m in rb["wire_passes"][-1]["moves"] if m["type"] == "cut"]
        brg_len = sum(math.hypot(brg_cuts[i + 1]["x"] - brg_cuts[i]["x"],
                                 brg_cuts[i + 1]["y"] - brg_cuts[i]["y"])
                      for i in range(len(brg_cuts) - 1))
        self.assertAlmostEqual(brg_len, 4.0, delta=0.05)
        self.assertTrue(any(m.get("type") == "program_stop" and m.get("code") == "M00" for m in rb["moves"]))
        gb = post.fanuc_gcode(op_br)
        self.assertIn("M00", gb)
        self.assertIn("G40", gb)

        # Canto: aviso quando o raio do contorno é menor que o offset do fio.
        cyl = self.doc.addObject("Part::Feature", "Pino")
        cyl.Shape = Part.makeCylinder(0.3, 20.0, App.Vector(0, 0, -10.0))
        self.doc.recompute()
        cface = None
        for i, face in enumerate(cyl.Shape.Faces):
            if abs(face.CenterOfMass.z - 10.0) < 1e-5 and face.normalAt(0, 0).z > 0.99:
                cface = ["Pino", f"Face{i + 1}"]
                break
        p = self._params(wire_diameter=0.5, wire_gap=0.05, wire_stock=0.1, wire_skim_passes=0)
        oc = camdoc.add_operation(self.doc, "wire_contour", job=self.job, setup=self.setup,
                                  tool=self.tool, parameters=p)
        oc.Proxy.set_geometry(oc, {"contour": {"refs": [cface]}, "side": "outside"})
        rc = tpv.generate_operation(oc)
        self.assertTrue(rc["ok"], rc.get("error"))
        self.assertTrue(any("Raio interno" in w and "offset" in w for w in rc["warnings"]), rc["warnings"])
        # E6: canto menor que o offset é localizado (para marcar no viewport).
        marks = rc.get("corner_marks") or []
        self.assertTrue(marks, rc)
        self.assertLess(float(marks[0]["radius"]), float(marks[0]["offset"]))
        self.assertTrue("x" in marks[0] and "y" in marks[0] and "z" in marks[0])

    def test_w2_taper_2deg_difference_between_planes(self):
        angle = 2.0
        thickness = 20.0
        expected = thickness * math.tan(math.radians(angle))
        op = self._op("wire_taper", {"wire_skim_passes": 0, "wire_taper_angle": angle,
                                     "wire_taper_mode": "inward", "wire_taper_reference": "upper",
                                     "wire_corner_treatment": "conical"})
        r = tpv.generate_operation(op)
        self.assertTrue(r["ok"], r.get("error"))
        self.assertEqual(r["kind"], "wire_taper")
        self.assertAlmostEqual(r["taper_angle"], angle, places=4)
        self.assertEqual(r["taper_reference"], "upper")
        self.assertEqual(r["corner_treatment"], "conical")
        # E6: compensação geométrica de canto cônico (cantos arredondados).
        comp = r.get("corner_compensation") or {}
        self.assertTrue(comp.get("applied"), comp)
        self.assertGreaterEqual(int(comp.get("corners", 0)), 4)
        self.assertGreater(float(comp.get("radius", 0.0)), 0.0)
        op_sharp = self._op("wire_taper", {"wire_skim_passes": 0, "wire_taper_angle": angle,
                                           "wire_taper_mode": "inward", "wire_taper_reference": "upper",
                                           "wire_corner_treatment": "sharp"})
        r_sharp = tpv.generate_operation(op_sharp)
        self.assertTrue(r_sharp["ok"], r_sharp.get("error"))
        self.assertGreater(len(r["moves"]), len(r_sharp["moves"]))
        cuts = [m for m in r["moves"] if m["type"] == "cut"]
        self.assertTrue(cuts)
        for m in cuts:
            tx, ty = m["top_xy"]
            bx, by = m["bottom_xy"]
            self.assertAlmostEqual(math.hypot(tx - bx, ty - by), expected, places=3)
        # Planos dos guias são extrapolados da mesma reta cônica.
        m0 = cuts[0]
        gu, gl = m0["guide_upper"], m0["guide_lower"]
        self.assertGreater(math.hypot(gu[0] - gl[0], gu[1] - gl[1]), expected)
        g = post.fanuc_gcode(op)
        self.assertTrue("G51" in g or "G52" in g)
        self.assertIn("G50", g)
        # ângulo acima do máximo da máquina é recusado
        op_bad = self._op("wire_taper", {"wire_skim_passes": 0, "wire_taper_angle": 40.0,
                                         "wire_max_angle": 30.0})
        rb = tpv.generate_operation(op_bad)
        self.assertFalse(rb["ok"])
        self.assertIn("excede", rb["error"])
        # para fora / referência inferior também gera
        op2 = self._op("wire_taper", {"wire_skim_passes": 0, "wire_taper_angle": 2.0,
                                      "wire_taper_mode": "outward", "wire_taper_reference": "lower"})
        r2 = tpv.generate_operation(op2)
        self.assertTrue(r2["ok"], r2.get("error"))
        self.assertEqual(r2["taper_mode"], "outward")
        self.assertEqual(r2["taper_reference"], "lower")

    def test_w3_4axis_profiles_sync_and_max_angle(self):
        low = self.doc.addObject("Part::Feature", "PerfilInferior")
        low.Shape = Part.Face(Part.makePolygon([App.Vector(-10, -10, 0), App.Vector(10, -10, 0),
                                                App.Vector(10, 10, 0), App.Vector(-10, 10, 0),
                                                App.Vector(-10, -10, 0)]))
        up = self.doc.addObject("Part::Feature", "PerfilSuperior")
        up.Shape = Part.Face(Part.makePolygon([App.Vector(-12, -10, 20), App.Vector(12, -10, 20),
                                               App.Vector(12, 10, 20), App.Vector(-12, 10, 20),
                                               App.Vector(-12, -10, 20)]))
        self.doc.recompute()
        geom = {
            "lower_refs": [["PerfilInferior", "Face1"]],
            "upper_refs": [["PerfilSuperior", "Face1"]],
            "side": "outside", "direction": "climb",
            "sync_point": [10.0, 0.0],
        }
        op = self._op("wire_4axis", {"wire_skim_passes": 0, "wire_max_angle": 30.0}, geometry=geom)
        r = tpv.generate_operation(op)
        self.assertTrue(r["ok"], r.get("error"))
        self.assertEqual(r["kind"], "wire_4axis")
        self.assertEqual(r["sync"]["mode"], "sync_point")
        # maior diferença horizontal = 2 mm (x de ±10 para ±12) em 20 mm => atan(2/20)
        expected_angle = math.degrees(math.atan2(2.0, 20.0))
        self.assertAlmostEqual(r["max_angle_deg"], expected_angle, places=2)
        cuts = [m for m in r["moves"] if m["type"] == "cut"]
        self.assertTrue(cuts)
        self.assertTrue(all("u" in m and "v" in m for m in cuts))
        g = post.fanuc_gcode(op)
        self.assertIn("U", g)
        self.assertIn("V", g)
        self.assertIn("G01", g)
        # limite máximo da máquina menor que o ângulo real => erro claro
        op_tight = self._op("wire_4axis", {"wire_skim_passes": 0, "wire_max_angle": 4.0}, geometry=geom)
        rt = tpv.generate_operation(op_tight)
        self.assertFalse(rt["ok"])
        self.assertIn("excede", rt["error"])

    def test_w4_nocore_offsets_consume_core(self):
        op = self._op("wire_nocore", {"wire_skim_passes": 0, "wire_compensation": "cam",
                                      "wire_nocore_stepover": 2.0, "wire_nocore_max_passes": 80})
        r = tpv.generate_operation(op)
        self.assertTrue(r["ok"], r.get("error"))
        self.assertEqual(r["kind"], "wire_nocore")
        self.assertTrue(r["core_consumed"])
        self.assertGreaterEqual(r["passes"], 5)
        self.assertEqual(r["wire_passes"][-1]["kind"], "core")
        # offsets concêntricos: extensão XY diminui a cada passada regular
        exts = []
        for p in r["wire_passes"]:
            if p["kind"] != "nocore":
                continue
            cuts = [m for m in p["moves"] if m["type"] == "cut"]
            exts.append(max(abs(m["x"]) for m in cuts))
        self.assertGreater(len(exts), 4)
        for a, b in zip(exts, exts[1:]):
            self.assertGreater(a, b - 1e-6)
        self.assertLess(exts[-1], 2.0)
        g = post.fanuc_gcode(op)
        self.assertNotIn("G41", g)
        self.assertIn("G01", g)

    def test_e6_nocore_incomplete_and_gcode_warning(self):
        from fcam.wire import post as wirepost
        op = self._op("wire_nocore", {"wire_skim_passes": 0, "wire_compensation": "cam",
                                      "wire_nocore_stepover": 2.0, "wire_nocore_max_passes": 1})
        r = tpv.generate_operation(op)
        self.assertTrue(r["ok"], r.get("error"))
        self.assertTrue(r.get("incomplete"))
        self.assertFalse(r.get("core_consumed"))
        self.assertTrue(r.get("incomplete_reason"))
        self.assertTrue(any("limite" in w.lower() for w in r["warnings"]), r["warnings"])
        reason = wirepost.incomplete_gcode_reason(op)
        self.assertTrue(reason)
        g = post.fanuc_gcode(op)
        self.assertIn("AVISO", g)
        self.assertIn("miolo", g.lower())
        # G-code completo (core consumido) não pede confirmação.
        op_ok = self._op("wire_nocore", {"wire_skim_passes": 0, "wire_compensation": "cam",
                                         "wire_nocore_stepover": 2.0, "wire_nocore_max_passes": 80})
        r_ok = tpv.generate_operation(op_ok)
        self.assertTrue(r_ok["ok"], r_ok.get("error"))
        self.assertFalse(r_ok.get("incomplete"))
        self.assertEqual(wirepost.incomplete_gcode_reason(op_ok), "")

    def test_wire_setup_and_generated_op_persist(self):
        op = self._op("wire_contour", {"wire_skim_passes": 0, "wire_taper_angle": 1.5,
                                       "wire_bridge": True, "wire_bridge_length": 2.0})
        r = tpv.generate_operation(op)
        self.assertTrue(r["ok"], r.get("error"))
        fcstd = Path(self.tmp.name) / "wire.FCStd"
        self.doc.saveAs(str(fcstd))
        App.closeDocument(self.doc.Name)
        self.doc = App.openDocument(str(fcstd))
        job = camdoc.find_job(self.doc)
        setups = camdoc.job_setups(job)
        self.assertEqual(len(setups), 1)
        ws = setups[0]
        self.assertEqual(ws.OperationType, "Wire")
        self.assertAlmostEqual(float(ws.WireThickness), 20.0, places=3)
        self.assertAlmostEqual(float(ws.WireZeroZ), 0.0, places=3)
        self.assertAlmostEqual(float(ws.WireGuideUpperZ), 30.0, places=3)
        self.assertAlmostEqual(float(ws.WireGuideLowerZ), -25.0, places=3)
        ops = camdoc.job_operations(job)
        self.assertEqual(len(ops), 1)
        self.assertEqual(ops[0].Status, "Gerada")
        text = post.fanuc_gcode(ops[0])
        self.assertIn("G51", text)
        self.assertIn("G50", text)
        self.assertIn("M00", text)

    def test_wire_sim_path_and_post_errors(self):
        op = self._op("wire_contour", {"wire_skim_passes": 0, "wire_taper_angle": 1.0})
        r = tpv.generate_operation(op)
        self.assertTrue(r["ok"], r.get("error"))
        path = simpath.build_path(op)
        self.assertTrue(path["points"])
        self.assertTrue(path["segments"])
        pts = [p for p in path["points"] if "guide_upper" in p and "guide_lower" in p]
        self.assertTrue(pts)
        # clique no percurso devolve ponto e guias (mesmo mecanismo da Parte 2)
        seg = path["segments"][len(path["segments"]) // 2]
        mid = tuple((seg["a"][k] + seg["b"][k]) / 2.0 for k in range(3))
        hit = simpath.nearest_path_point(path, lambda p: (p[0], p[1]), (mid[0], mid[1]), max_px=500.0)
        self.assertIsNotNone(hit)
        # erros claros de pós: operação não gerada
        op2 = self._op("wire_contour")
        with self.assertRaises(post.PostError):
            post.fanuc_gcode(op2)
        # programa composto de fio
        from fcam.wire import post as wpost
        prog = wpost.fanuc_wire_program([op])
        self.assertIn("G92", prog)
        self.assertIn("M60", prog)
        self.assertIn("M50", prog)
        # Simulação: fio desenhado entre os guias (cena CoIn registra cilindros e linha).
        from fcam.sim import playback
        class FakeScene:
            def __init__(self):
                self.shapes = {}
                self.lines = {}
            def available(self): return True
            def set_shape(self, name, shape, color, transparency=0.0, tolerance=0.5, visible=True):
                self.shapes[name] = shape
                return True
            def set_polyline(self, name, segments, color, width=2.0, visible=True):
                self.lines[name] = list(segments)
                return True
            def set_visible(self, name, visible): return True
            def set_empty(self, name, visible=False): return True
        sess = playback.Simulation3DSession(op, view=None, install_ui=False, install_events=False)
        try:
            fake = FakeScene()
            sess.scene = fake
            sess.origin = tuple(r["origin"])
            sess._refresh_wire_scene()
            self.assertIn("wire_line", fake.lines)
            self.assertEqual(len(fake.lines["wire_line"]), 1)
            p0, p1 = fake.lines["wire_line"][0]
            self.assertAlmostEqual(p0[2], -25.0, places=3)
            self.assertAlmostEqual(p1[2], 30.0, places=3)
            self.assertIn("wire_guide_upper", fake.shapes)
            self.assertIn("wire_guide_lower", fake.shapes)
            self.assertTrue(sess.points)
        finally:
            try:
                sess.close()
            except Exception:
                pass


if __name__ == "__main__":
    unittest.main()
