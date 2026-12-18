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

from fcam import coords as coord  # noqa: E402
from fcam import document as camdoc  # noqa: E402
from fcam import models  # noqa: E402
from fcam import operation_params as opp  # noqa: E402
from fcam import post  # noqa: E402
from fcam.sim import stats as simulation  # noqa: E402
from fcam import times  # noqa: E402
from fcam import toolpath as tpv  # noqa: E402
from fcam import units  # noqa: E402
from fcam.sim import path as simpath  # noqa: E402


def flat_tool(dia=10.0, number=1):
    tool = models.empty_tool("flat_end_mill")
    tool.update({
        "name": "EM M1", "number": number, "diameter": dia, "flute_length": 30.0,
        "overall_length": 80.0, "shank_diameter": dia, "flutes": 2,
        "cutting_data": [{"material": "aluminium_6061", "rpm": 6000,
                          "feed_per_tooth": 0.05, "stepdown": 2.0, "stepover": 4.0,
                          "coolant": "flood"}],
    })
    return models.normalize_tool(tool)


class M1BaseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.doc = App.newDocument("FcamM1")
        self.box = self.doc.addObject("Part::Feature", "Bloco")
        self.box.Shape = Part.makeBox(60.0, 40.0, 10.0)
        self.doc.recompute()
        self.job = camdoc.create_job(self.doc)
        self.setup = camdoc.add_setup(self.doc, self.job, model=self.box, stock=(64.0, 44.0, 12.0))
        self.setup.StockMode = "RelativeBox"
        self.setup.StockSideOffset = 2.0
        self.setup.StockTopOffset = 1.0
        self.setup.StockBottomOffset = 1.0
        self.tool = camdoc.add_tool(self.doc, flat_tool(), self.job, setup=self.setup)
        self.refs = []
        for i, edge in enumerate(self.box.Shape.Edges):
            zs = [v.Point.z for v in edge.Vertexes]
            if zs and all(abs(z - 10.0) < 1e-6 for z in zs):
                self.refs.append(["Bloco", f"Edge{i + 1}"])
        params = opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool),
                                        tpv.stock_context_for_setup(self.setup))
        self.op = camdoc.add_operation(self.doc, "mill_contour_2d", job=self.job, setup=self.setup,
                                       tool=self.tool, parameters=params, label="Contorno M1")
        self.op.Proxy.set_geometry(self.op, {"contour": {"refs": self.refs}})
        self.assertTrue(tpv.generate_operation(self.op)["ok"])

    def tearDown(self):
        if self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)
        self.tmp.cleanup()


class M1FeedTest(M1BaseTest):
    def test_surface_speed_feed_matches_effective_rpm_everywhere(self):
        p = self.op.Proxy.get_parameters(self.op)
        p["cutting"].update({"speed_mode": "surface_speed", "surface_speed": 100.0, "rpm": 500})
        self.op.Proxy.set_parameters(self.op, p)
        self.assertTrue(tpv.generate_operation(self.op)["ok"])
        tool_data = self.tool.Proxy.get_tool_data(self.tool)
        rpm = opp.effective_rpm(p, tool_data)
        expected_feed = rpm * int(tool_data["flutes"]) * float(p["cutting"]["feed_per_tooth"])
        self.assertEqual(rpm, int(round(1000.0 * 100.0 / (math.pi * 10.0))))
        self.assertAlmostEqual(opp.effective_feed_rate(p, tool_data), expected_feed, places=6)
        g = post.fanuc_gcode(self.op)
        self.assertIn(f"S{rpm} M03", g)
        cut_lines = [ln for ln in g.splitlines() if ln.startswith("G01 ") and " Z" in ln]
        self.assertTrue(cut_lines)
        self.assertTrue(any(f"F{post._num(expected_feed, 1)}" in ln for ln in cut_lines),
                        cut_lines[:3])
        self.assertFalse(any(" F50" in ln for ln in cut_lines))
        # Simulação e estimativa usam o mesmo avanço efetivo.
        stats = simulation.simulate_operation(self.op)
        self.assertTrue(stats["ok"], stats.get("error"))
        moves = tpv.operation_toolpath(self.op)["moves"]
        cuts = [mv for mv in moves if mv["type"] == "cut"]
        self.assertTrue(cuts)
        self.assertGreater(stats["duration_s"], 0.0)
        self.assertAlmostEqual(times._feed_rates(p, tool_data)["cut"], expected_feed, places=4)
        info = simpath.move_info(self.op, 0, 0, 1)
        self.assertEqual(info["rpm"], rpm)
        self.assertAlmostEqual(info["feed"], expected_feed, places=4)
        # Summary do painel continua coerente.
        self.assertAlmostEqual(opp.computed_summary(p, tool_data)["feed_rate"], expected_feed, places=4)

    def test_units_helpers_roundtrip_and_surface_speed(self):
        self.assertEqual(units.normalize_unit(""), "mm")
        self.assertEqual(units.normalize_unit("in"), "in")
        self.assertEqual(units.unit_code("mm"), "G21")
        self.assertEqual(units.unit_code("in"), "G20")
        self.assertAlmostEqual(units.mm_to_unit(25.4, "in"), 1.0, places=12)
        self.assertAlmostEqual(units.unit_to_mm(units.mm_to_unit(37.25, "in"), "in"), 37.25, places=12)
        self.assertAlmostEqual(units.surface_speed_to_unit(100.0, "in"), 328.0839895, places=5)
        with self.assertRaises(ValueError):
            units.normalize_unit("cm")


def lathe_tool_data(kind="lathe_external", number=1, nose=0.0):
    tool = models.empty_tool(kind)
    tool.update({
        "name": f"Torno M1 T{number}", "number": number, "corner_radius": nose,
        "flute_length": 60.0, "overall_length": 120.0, "shank_diameter": 20.0,
        "flutes": 1,
        "cutting_data": [{
            "material": "mild_steel", "rpm": 1200, "feed_per_tooth": 0.05,
            "stepdown": 2.0, "stepover": 0.0, "coolant": "flood",
            "surface_speed": 180.0, "feed_per_rev": 0.2, "max_rpm": 2500,
            "depth_of_cut": 2.0, "speed_mode": "css",
        }],
    })
    return models.normalize_tool(tool)


class M1UnitsTest(M1BaseTest):
    @staticmethod
    def _word_values(line):
        import re
        return [(m.group(1), float(m.group(2)))
                for m in re.finditer(r"([XYZIJKQRUF])(-?\d+(?:\.\d+)?)", line)]

    def test_mill_inch_scales_coordinates_feed_safe_z_and_comment(self):
        p = self.op.Proxy.get_parameters(self.op)
        p["cutting"].update({"speed_mode": "surface_speed", "surface_speed": 100.0, "rpm": 500})
        self.op.Proxy.set_parameters(self.op, p)
        self.assertTrue(tpv.generate_operation(self.op)["ok"])
        mm = post.fanuc_gcode(self.op, unit="mm", safe_z=25.4)
        inch = post.fanuc_gcode(self.op, unit="in", safe_z=25.4)
        self.assertIn("G20 G17", inch)
        self.assertIn("G00 Z1", inch)
        self.assertIn(" in)", inch)
        mm_lines = [ln for ln in mm.splitlines() if ln.startswith(("G00 ", "G01 "))]
        in_lines = [ln for ln in inch.splitlines() if ln.startswith(("G00 ", "G01 "))]
        self.assertEqual(len(mm_lines), len(in_lines))
        checked = 0
        for a, b in zip(mm_lines, in_lines):
            wa, wb = self._word_values(a), self._word_values(b)
            self.assertEqual([w[0] for w in wa], [w[0] for w in wb])
            for (word, va), (_word, vb) in zip(wa, wb):
                if word == "F":
                    expected = post._num(va / 25.4, 1)
                    self.assertEqual(post._num(vb, 1), expected, (a, b))
                else:
                    expected = post._num(va / 25.4, 3)
                    self.assertEqual(post._num(vb), expected, (a, b))
                checked += 1
        self.assertGreater(checked, 20)
        compound = post.fanuc_program([self.op], job=self.job, unit="in", safe_z=25.4)
        self.assertIn("G20 G17", compound)
        self.assertIn(" in)", compound)
        self.assertNotIn(" D0.394 mm)", compound)

    def test_mill_drill_inch_scales_cycle_parameters(self):
        doc = App.newDocument("FcamM1Drill")
        try:
            plate_shape = Part.makeBox(60.0, 40.0, 10.0).cut(
                Part.makeCylinder(3.0, 12.0, App.Vector(15.0, 20.0, -1.0))
            )
            box = doc.addObject("Part::Feature", "Placa")
            box.Shape = plate_shape
            doc.recompute()
            job = camdoc.create_job(doc)
            setup = camdoc.add_setup(doc, job, model=box, stock=(64.0, 44.0, 12.0))
            td = models.empty_tool("drill")
            td.update({"name": "Broca M1", "number": 6, "diameter": 6.0, "tip_angle": 118.0,
                       "flute_length": 30.0, "overall_length": 80.0, "shank_diameter": 6.0,
                       "cutting_data": [{"material": "mild_steel", "rpm": 1800,
                                         "feed_per_tooth": 0.05, "coolant": "flood"}]})
            tool = camdoc.add_tool(doc, td, job, setup=setup)
            params = opp.default_parameters(tool.Proxy.get_tool_data(tool),
                                            tpv.stock_context_for_setup(setup))
            params["passes"].update({"drill_cycle": "peck", "peck_depth": 2.0,
                                     "drill_return_plane": "G99", "drill_tip_through": True})
            op = camdoc.add_operation(doc, "mill_drill", job=job, setup=setup,
                                      tool=tool, parameters=params)
            cyl = None
            for i, face in enumerate(plate_shape.Faces):
                surf = getattr(face, "Surface", None)
                if surf is not None and hasattr(surf, "Radius") and abs(float(surf.Radius) - 3.0) < 1e-6:
                    cyl = ["Placa", f"Face{i + 1}"]
                    break
            self.assertIsNotNone(cyl)
            op.Proxy.set_geometry(op, {
                "holes_source": {"refs": [cyl]},
                "holes": tpv.detect_holes(doc, [cyl]),
                "diameter_min": 0.0, "diameter_max": 1000.0,
            })
            self.assertTrue(tpv.generate_operation(op)["ok"])
            mm = post.fanuc_gcode(op, unit="mm", safe_z=10.0)
            inch = post.fanuc_gcode(op, unit="in", safe_z=25.4)
            cyc_mm = next(ln for ln in mm.splitlines() if ln.startswith("G83 "))
            cyc_in = next(ln for ln in inch.splitlines() if ln.startswith("G83 "))
            for word, mm_val in self._word_values(cyc_mm):
                if word == "F":
                    expect = post._num(mm_val / 25.4, 1)
                    got = post._num(dict(self._word_values(cyc_in))[word], 1)
                else:
                    expect = post._num(mm_val / 25.4)
                    got = post._num(dict(self._word_values(cyc_in))[word])
                self.assertEqual(got, expect, (word, cyc_mm, cyc_in))
            self.assertIn("G98", mm) if "G98" in mm else None
            self.assertIn("G99", inch)
        finally:
            App.closeDocument(doc.Name)

    def _lathe_doc(self, name):
        doc = App.newDocument(name)
        c1 = Part.makeCylinder(20.0, 30.0, App.Vector(0, 0, -30.0))
        c2 = Part.makeCylinder(10.0, 20.0, App.Vector(0, 0, -50.0))
        model = doc.addObject("Part::Feature", "Eixo")
        model.Shape = c1.fuse(c2)
        doc.recompute()
        job = camdoc.create_job(doc)
        setup = camdoc.add_setup(doc, job, model=model, stock=(50.0, 50.0, 60.0))
        setup.OperationType = "Turning"
        setup.StockDiameter = 45.0
        setup.StockLength = 55.0
        setup.StockFaceOffset = 2.0
        setup.ChuckPlane = -60.0
        setup.SafeZ = 5.0
        setup.SafeX = 26.0
        doc.recompute()
        return doc, job, setup

    def test_lathe_inch_scales_coordinates_feed_and_surface_speed(self):
        doc, job, setup = self._lathe_doc("FcamM1Lathe")
        try:
            tool = camdoc.add_tool(doc, lathe_tool_data(), job, setup=setup)
            params = opp.default_parameters(tool.Proxy.get_tool_data(tool))
            op = camdoc.add_operation(doc, "lathe_face", job=job, setup=setup,
                                      tool=tool, parameters=params)
            self.assertTrue(tpv.generate_operation(op)["ok"])
            mm = post.fanuc_gcode(op, unit="mm")
            inch = post.fanuc_gcode(op, unit="in")
            self.assertIn("G21 G18", mm)
            self.assertIn("G20 G18", inch)
            self.assertIn("G96 S180 M03", mm)
            self.assertIn("G96 S591 M03", inch)
            mm_lines = [ln for ln in mm.splitlines() if ln.startswith(("G00 ", "G01 "))]
            in_lines = [ln for ln in inch.splitlines() if ln.startswith(("G00 ", "G01 "))]
            self.assertTrue(mm_lines)
            self.assertEqual(len(mm_lines), len(in_lines))
            checked = 0
            for a, b in zip(mm_lines, in_lines):
                wa, wb = self._word_values(a), self._word_values(b)
                self.assertEqual([w[0] for w in wa], [w[0] for w in wb])
                for (word, va), (_w, vb) in zip(wa, wb):
                    self.assertAlmostEqual(vb * 25.4, va, delta=0.03, msg=(word, a, b))
                    checked += 1
            self.assertGreater(checked, 10)
            # Linha G01 de corte e avanço também escalam; não é só cabeçalho.
            self.assertNotEqual(mm_lines, in_lines)
        finally:
            App.closeDocument(doc.Name)

    def test_lathe_thread_inch_blocked_with_clear_error(self):
        doc, job, setup = self._lathe_doc("FcamM1Thread")
        try:
            tool = camdoc.add_tool(doc, lathe_tool_data("lathe_thread_tool", 8, nose=0.1),
                                   job, setup=setup)
            params = opp.default_parameters(tool.Proxy.get_tool_data(tool))
            params["passes"].update({
                "thread_mode": "external", "thread_diameter": 10.0, "thread_pitch": 1.5,
                "lathe_thread_length": 20.0, "thread_starts": 1,
                "lathe_thread_finish_passes": 1, "lathe_thread_chamfer": 0,
                "lathe_thread_spring_passes": 0, "lathe_thread_clearance": 2.0,
            })
            op = camdoc.add_operation(doc, "lathe_thread", job=job, setup=setup,
                                      tool=tool, parameters=params)
            self.assertTrue(tpv.generate_operation(op)["ok"])
            from fcam.lathe import post as lpost
            with self.assertRaises(lpost.LathePostError) as ctx:
                lpost.fanuc_lathe_gcode(op, unit="in")
            self.assertIn("polegadas", str(ctx.exception).lower())
            self.assertIn("G21", str(ctx.exception))
            with self.assertRaises(post.PostError):
                post.fanuc_gcode(op, unit="in")
        finally:
            App.closeDocument(doc.Name)

    def test_wire_inch_scales_coordinates_feed_and_metadata(self):
        doc = App.newDocument("FcamM1Wire")
        try:
            plate = doc.addObject("Part::Feature", "Placa")
            plate.Shape = Part.makeBox(20.0, 20.0, 20.0, App.Vector(-10.0, -10.0, -10.0))
            doc.recompute()
            job = camdoc.create_job(doc)
            setup = camdoc.add_setup(doc, job, model=plate, stock=(20.0, 20.0, 20.0),
                                     operation_type="Wire")
            setup.WireThickness = 20.0
            setup.WireZeroZ = 0.0
            setup.WireGuideUpperZ = 30.0
            setup.WireGuideLowerZ = -25.0
            doc.recompute()
            tw = models.empty_tool("wire")
            tw.update({"name": "Fio M1", "number": 9, "diameter": 0.25})
            tool = camdoc.add_tool(doc, tw, job, setup=setup)
            top_face = None
            for i, face in enumerate(plate.Shape.Faces):
                if (abs(face.CenterOfMass.z - 10.0) < 1e-5
                        and face.normalAt(0, 0).z > 0.99):
                    top_face = ["Placa", f"Face{i + 1}"]
                    break
            params = opp.default_parameters(tool.Proxy.get_tool_data(tool),
                                            tpv.stock_context_for_setup(setup))
            params["passes"].update({"wire_skim_passes": 0, "wire_entry_type": "arc",
                                     "wire_entry_radius": 5.0})
            op = camdoc.add_operation(doc, "wire_contour", job=job, setup=setup,
                                      tool=tool, parameters=params)
            op.Proxy.set_geometry(op, {"contour": {"refs": [top_face]}, "side": "inside",
                                       "direction": "climb", "start_hole": {"x": 0.0, "y": 0.0}})
            self.assertTrue(tpv.generate_operation(op)["ok"])
            mm = post.fanuc_gcode(op, unit="mm")
            inch = post.fanuc_gcode(op, unit="in")
            self.assertIn("G21 G17", mm)
            self.assertIn("G20 G17", inch)
            self.assertIn("(FIO D0.25", mm)
            self.assertIn("(FIO D0.01", inch)
            mm_lines = [ln for ln in mm.splitlines() if ln.startswith(("G00 ", "G01 ", "G02 ", "G03 ", "G92 "))]
            in_lines = [ln for ln in inch.splitlines() if ln.startswith(("G00 ", "G01 ", "G02 ", "G03 ", "G92 "))]
            self.assertTrue(mm_lines)
            self.assertEqual(len(mm_lines), len(in_lines))
            for a, b in zip(mm_lines, in_lines):
                wa, wb = self._word_values(a), self._word_values(b)
                self.assertEqual([w[0] for w in wa], [w[0] for w in wb])
                for (word, va), (_w, vb) in zip(wa, wb):
                    if word == "F":
                        self.assertEqual(post._num(vb, 2), post._num(va / 25.4, 2), (a, b))
                    else:
                        self.assertEqual(post._num(vb), post._num(va / 25.4), (a, b))
        finally:
            App.closeDocument(doc.Name)


class M1ThreadG76Test(M1UnitsTest):
    def _thread_op(self, doc, job, setup):
        tool = camdoc.add_tool(doc, lathe_tool_data("lathe_thread_tool", 8, nose=0.1),
                               job, setup=setup)
        params = opp.default_parameters(tool.Proxy.get_tool_data(tool))
        params["passes"].update({
            "thread_mode": "external", "thread_diameter": 10.0, "thread_pitch": 1.5,
            "lathe_thread_length": 20.0, "thread_starts": 1,
            "lathe_thread_finish_passes": 1, "lathe_thread_chamfer": 0,
            "lathe_thread_spring_passes": 0, "lathe_thread_clearance": 2.0,
        })
        op = camdoc.add_operation(doc, "lathe_thread", job=job, setup=setup,
                                  tool=tool, parameters=params)
        self.assertTrue(tpv.generate_operation(op)["ok"])
        return op

    def test_g76_built_by_post_from_neutral_radius_move(self):
        doc, job, setup = self._lathe_doc("FcamM1G76")
        try:
            op = self._thread_op(doc, job, setup)
            data = tpv.operation_toolpath(op)
            passes = [m for m in data["moves"] if m["type"] == "thread_pass"]
            self.assertTrue(passes)
            mv = passes[0]
            # Percurso neutro: x em raio; sem strings G76 prontas no gerador.
            self.assertAlmostEqual(float(mv["x"]), float(data["x_final_diameter"]) / 2.0, places=4)
            self.assertAlmostEqual(float(mv["thread_height"]), 0.6134 * 1.5, places=5)
            self.assertNotIn("g76_line1", mv)
            self.assertNotIn("g76_line2", mv)
            text = post.fanuc_gcode(op, unit="mm")
            self.assertIn("G76 P010060 Q100 R0.05", text)
            self.assertIn("G76 X8.16 Z-20.0 P920 Q300 F1.5", text)
            # Documento antigo com linhas G76 prontas continua pós-processando.
            import json
            data2 = json.loads(op.ToolpathJson)
            for item in data2["moves"]:
                if item["type"] == "thread_pass":
                    item.pop("thread_height", None)
                    item.pop("thread_finish_passes", None)
                    item.pop("thread_chamfer", None)
                    item.pop("thread_angle", None)
                    item["g76_line1"] = "G76 P010060 Q100 R0.05"
                    item["g76_line2"] = "G76 X8.16 Z-20.0 P920 Q300 F1.5"
            op.ToolpathJson = json.dumps(data2)
            legacy = post.fanuc_gcode(op, unit="mm")
            self.assertIn("G76 X8.16 Z-20.0 P920 Q300 F1.5", legacy)
        finally:
            App.closeDocument(doc.Name)


class M1FeedModesTest(unittest.TestCase):
    def test_lathe_g99_g96_g97_modes_and_invalid_speed_clear_error(self):
        doc = App.newDocument("FcamM1LatheModes")
        try:
            c1 = Part.makeCylinder(20.0, 30.0, App.Vector(0, 0, -30.0))
            model = doc.addObject("Part::Feature", "Eixo")
            model.Shape = c1
            doc.recompute()
            job = camdoc.create_job(doc)
            setup = camdoc.add_setup(doc, job, model=model, stock=(50.0, 50.0, 60.0))
            setup.OperationType = "Turning"
            setup.StockDiameter = 45.0
            setup.StockLength = 55.0
            setup.StockFaceOffset = 2.0
            setup.ChuckPlane = -60.0
            setup.SafeZ = 5.0
            setup.SafeX = 26.0
            doc.recompute()
            tool = camdoc.add_tool(doc, lathe_tool_data(), job, setup=setup)
            params = opp.default_parameters(tool.Proxy.get_tool_data(tool))
            op = camdoc.add_operation(doc, "lathe_face", job=job, setup=setup,
                                      tool=tool, parameters=params)
            self.assertTrue(tpv.generate_operation(op)["ok"])
            text = post.fanuc_gcode(op)
            self.assertIn("G21 G18 G40 G80 G99", text)
            self.assertIn("G96 S180 M03", text)
            self.assertIn("F0.2", text)
            # Em Turning o Setup manda: preset RPM na ferramenta não muda para G97.
            td = tool.Proxy.get_tool_data(tool)
            td["cutting_data"][0]["speed_mode"] = "rpm"
            td["cutting_data"][0]["rpm"] = 1200
            tool.Proxy.apply_tool_data(tool, td)
            self.assertTrue(tpv.generate_operation(op)["ok"])
            forced_css = post.fanuc_gcode(op)
            self.assertIn("G99", forced_css)
            self.assertIn("G96 S180 M03", forced_css)
            self.assertNotIn("G97", forced_css)
            # Avanço por rotação continua em mm/rev (G99), e escala em G20.
            td["cutting_data"][0]["feed_per_rev"] = 0.1
            tool.Proxy.apply_tool_data(tool, td)
            self.assertTrue(tpv.generate_operation(op)["ok"])
            mm = post.fanuc_gcode(op, unit="mm")
            inch = post.fanuc_gcode(op, unit="in")
            self.assertIn("F0.1", mm)
            self.assertIn("F0.004", inch)
            # Modo inválido no dado de corte da ferramenta é bloqueado com mensagem clara.
            td["cutting_data"][0]["speed_mode"] = "invalido"
            td["cutting_data"][0]["rpm"] = 1000
            tool.Proxy.apply_tool_data(tool, td)
            self.assertTrue(tpv.generate_operation(op)["ok"])
            from fcam.lathe import post as lpost
            with self.assertRaises(lpost.LathePostError) as ctx2:
                lpost.fanuc_lathe_gcode(op)
            self.assertIn("modo de velocidade", str(ctx2.exception).lower())
            # Em MillTurn a operação escolhe o modo; RPM fixo (G97) é válido.
            td["cutting_data"][0]["speed_mode"] = "rpm"
            td["cutting_data"][0]["rpm"] = 1200
            tool.Proxy.apply_tool_data(tool, td)
            setup.OperationType = "MillTurn"
            params.setdefault("cutting", {})["speed_mode"] = "rpm"
            op.Proxy.set_parameters(op, params)
            self.assertTrue(tpv.generate_operation(op)["ok"])
            rpm_text = post.fanuc_gcode(op)
            self.assertIn("G99", rpm_text)
            self.assertIn("G97 S1200 M03", rpm_text)
            self.assertNotIn("G96", rpm_text)
            # RPM fixo zerado não vira G96 silenciosamente.
            td["cutting_data"][0]["rpm"] = 0
            tool.Proxy.apply_tool_data(tool, td)
            self.assertTrue(tpv.generate_operation(op)["ok"])
            with self.assertRaises(lpost.LathePostError) as ctx:
                lpost.fanuc_lathe_gcode(op)
            self.assertIn("G97", str(ctx.exception))
        finally:
            App.closeDocument(doc.Name)

    def test_mill_g94_feed_per_minute_and_wire_g94_consistency(self):
        doc = App.newDocument("FcamM1MillModes")
        try:
            box = doc.addObject("Part::Feature", "Bloco")
            box.Shape = Part.makeBox(60.0, 40.0, 10.0)
            doc.recompute()
            job = camdoc.create_job(doc)
            setup = camdoc.add_setup(doc, job, model=box, stock=(64.0, 44.0, 12.0))
            tool = camdoc.add_tool(doc, flat_tool(), job, setup=setup)
            refs = []
            for i, edge in enumerate(box.Shape.Edges):
                zs = [v.Point.z for v in edge.Vertexes]
                if zs and all(abs(z - 10.0) < 1e-6 for z in zs):
                    refs.append(["Bloco", f"Edge{i + 1}"])
            params = opp.default_parameters(tool.Proxy.get_tool_data(tool),
                                            tpv.stock_context_for_setup(setup))
            op = camdoc.add_operation(doc, "mill_contour_2d", job=job, setup=setup,
                                      tool=tool, parameters=params)
            op.Proxy.set_geometry(op, {"contour": {"refs": refs}})
            self.assertTrue(tpv.generate_operation(op)["ok"])
            g = post.fanuc_gcode(op)
            self.assertIn("G94", g)
            self.assertNotIn("G95", g)
            self.assertIn("F600", g)  # 6000 RPM * 2 canais * 0,05 mm/dente
        finally:
            App.closeDocument(doc.Name)


def _new_mill_contour(doc, model_obj, *, stock=(64.0, 44.0, 12.0), wcs=(0.0, 0.0, 0.0),
                      wcs_name="G54", unit="mm"):
    job = camdoc.create_job(doc)
    setup = camdoc.add_setup(doc, job, model=model_obj, stock=stock,
                             wcs_origin=wcs, wcs_name=wcs_name)
    setup.StockMode = "RelativeBox"
    setup.StockSideOffset = 2.0
    setup.StockTopOffset = 1.0
    setup.StockBottomOffset = 1.0
    if hasattr(setup, "ProgramUnit"):
        setup.ProgramUnit = unit
    doc.recompute()
    tool = camdoc.add_tool(doc, flat_tool(), job, setup=setup)
    refs = []
    shape = model_obj.Shape
    for i, edge in enumerate(shape.Edges):
        zs = [v.Point.z for v in edge.Vertexes]
        if zs and all(abs(z - 10.0) < 1e-6 for z in zs):
            refs.append([model_obj.Name, f"Edge{i + 1}"])
    params = opp.default_parameters(tool.Proxy.get_tool_data(tool),
                                    tpv.stock_context_for_setup(setup))
    op = camdoc.add_operation(doc, "mill_contour_2d", job=job, setup=setup, tool=tool,
                              parameters=params, label="Contorno WCS")
    op.Proxy.set_geometry(op, {"contour": {"refs": refs}})
    res = tpv.generate_operation(op)
    return doc, job, setup, tool, op, res


class M1CoordsTest(M1BaseTest):
    def test_roundtrip_tolerance_and_rotation_block(self):
        ctx = {"origin_x": 12.5, "origin_y": -7.25, "origin_z": 3.1}
        self.assertAlmostEqual(coord.to_wcs_xyz(37.2, -12.8, 5.4, ctx)[0], 24.7, places=9)
        self.assertLessEqual(coord.roundtrip_error(37.2, -12.8, 5.4, ctx), coord.WCS_ROUNDTRIP_TOL)
        # WCS rotacionado em fresamento é aceito e expõe a matriz de rotação.
        import types
        rot_setup = types.SimpleNamespace(WCSRotation=(0.0, 0.0, 90.0), OperationType="Milling")
        ctx_rot = tpv.stock_context_for_setup(rot_setup)
        self.assertFalse(ctx_rot["rotation_identity"])
        self.assertAlmostEqual(ctx_rot["rotation"][0], 0.0, places=9)
        self.assertAlmostEqual(ctx_rot["rotation"][1], -1.0, places=9)
        # Setup de torneamento/fio continua exigindo frame alinhado.
        lathe_rot = types.SimpleNamespace(WCSRotation=(0.0, 0.0, 90.0), OperationType="Turning")
        with self.assertRaises(coord.CoordinateError) as ctx_err:
            tpv.stock_context_for_setup(lathe_rot)
        self.assertIn("rotacionado", str(ctx_err.exception).lower())
        # Rotação nula não bloqueia.
        ok_setup = types.SimpleNamespace(WCSRotation=(0.0, 0.0, 360.0), OperationType="Milling")
        self.assertIn("origin_x", coord.context_for_setup(ok_setup))

    def test_wcs_origin_changes_path_and_displaced_model_is_consistent(self):
        base = tpv.operation_toolpath(self.op)
        base_moves = [dict(m) for m in base["moves"]]
        self.assertEqual(base["origin"], [30.0, 20.0, 11.0])
        # Deslocar WCSOrigin desloca o percurso (mesma geometria, outro zero).
        self.setup.WCSOrigin = App.Vector(10.0, 5.0, 2.0)
        self.assertTrue(tpv.generate_operation(self.op)["ok"])
        shifted = tpv.operation_toolpath(self.op)
        self.assertEqual(shifted["origin"], [40.0, 25.0, 13.0])
        base_cut = next(m for m in base_moves if m["type"] == "cut")
        shift_cut = next(m for m in shifted["moves"] if m["type"] == "cut")
        self.assertAlmostEqual(shift_cut["x"], base_cut["x"] - 10.0, places=3)
        self.assertAlmostEqual(shift_cut["y"], base_cut["y"] - 5.0, places=3)
        self.assertAlmostEqual(shift_cut["z"], base_cut["z"] - 2.0, places=3)
        # Peça fora da origem (Placement) mantém o mesmo percurso físico no WCS.
        doc2 = App.newDocument("FcamM1Displaced")
        try:
            box2 = doc2.addObject("Part::Feature", "Bloco")
            box2.Shape = Part.makeBox(60.0, 40.0, 10.0)
            box2.Placement = App.Placement(App.Vector(100.0, 50.0, 0.0), App.Rotation())
            doc2.recompute()
            _d, _j, _s, _t, _op, res2 = _new_mill_contour(doc2, box2)
            self.assertTrue(res2["ok"], res2.get("error"))
            self.assertEqual(res2["origin"], [130.0, 70.0, 11.0])
            cut2 = next(m for m in res2["moves"] if m["type"] == "cut")
            self.assertAlmostEqual(cut2["x"], base_cut["x"], places=3)
            self.assertAlmostEqual(cut2["y"], base_cut["y"], places=3)
            self.assertAlmostEqual(cut2["z"], base_cut["z"], places=3)
        finally:
            App.closeDocument(doc2.Name)

    def test_rotated_model_around_z_keeps_wcs_center_and_rotates_path(self):
        doc = App.newDocument("FcamM1Rotated")
        try:
            box = doc.addObject("Part::Feature", "Bloco")
            box.Shape = Part.makeBox(60.0, 40.0, 10.0)
            center = App.Vector(30.0, 20.0, 0.0)
            rot = App.Rotation(App.Vector(0.0, 0.0, 1.0), 90.0)
            pos = center - rot.multVec(center)
            box.Placement = App.Placement(pos, rot)
            doc.recompute()
            _d, _j, _s, _t, _op, res = _new_mill_contour(doc, box)
            self.assertTrue(res["ok"], res.get("error"))
            self.assertAlmostEqual(res["origin"][0], 30.0, places=3)
            self.assertAlmostEqual(res["origin"][1], 20.0, places=3)
            cuts = [m for m in res["moves"] if m["type"] == "cut"]
            self.assertTrue(cuts)
            # 60x40 rotacionado 90° => extensões trocam (25 em X, 35 em Y).
            self.assertAlmostEqual(max(abs(m["x"]) for m in cuts), 25.0, places=2)
            self.assertAlmostEqual(max(abs(m["y"]) for m in cuts), 35.0, places=2)
        finally:
            App.closeDocument(doc.Name)

    def test_lathe_wcs_origin_blocked_and_wcs_name_emitted(self):
        doc, job, setup = _new_lathe_doc("FcamM1LatheWCS")
        try:
            tool = camdoc.add_tool(doc, lathe_tool_data(), job, setup=setup)
            params = opp.default_parameters(tool.Proxy.get_tool_data(tool))
            op = camdoc.add_operation(doc, "lathe_face", job=job, setup=setup,
                                      tool=tool, parameters=params)
            setup.WCSOrigin = App.Vector(0.0, 0.0, 5.0)
            bad = tpv.generate_operation(op)
            self.assertFalse(bad["ok"])
            self.assertIn("wcsorigin", bad["error"].lower())
            setup.WCSOrigin = App.Vector(0.0, 0.0, 0.0)
            setup.WCSName = "G55"
            self.assertTrue(tpv.generate_operation(op)["ok"])
            mm = post.fanuc_gcode(op)
            self.assertIn("G55", mm)
            override = post.fanuc_gcode(op, wcs="G57")
            self.assertIn("G57", override)
            self.assertNotIn("G55", override)
        finally:
            App.closeDocument(doc.Name)

    def test_multisetup_program_uses_per_setup_wcs_and_blocks_conflicts(self):
        doc = App.newDocument("FcamM1MultiSetup")
        try:
            box = doc.addObject("Part::Feature", "Bloco")
            box.Shape = Part.makeBox(60.0, 40.0, 10.0)
            doc.recompute()
            job = camdoc.create_job(doc)
            ops = []
            setups = []
            for idx, wcs_name in enumerate(("G54", "G55")):
                setup = camdoc.add_setup(doc, job, model=box, stock=(64.0, 44.0, 12.0),
                                         wcs_name=wcs_name)
                setup.StockMode = "RelativeBox"
                setup.StockSideOffset = 2.0
                setup.StockTopOffset = 1.0
                setup.StockBottomOffset = 1.0
                doc.recompute()
                td = flat_tool(number=idx + 1)
                tool = camdoc.add_tool(doc, td, job, setup=setup)
                refs = []
                for i, edge in enumerate(box.Shape.Edges):
                    zs = [v.Point.z for v in edge.Vertexes]
                    if zs and all(abs(z - 10.0) < 1e-6 for z in zs):
                        refs.append(["Bloco", f"Edge{i + 1}"])
                params = opp.default_parameters(tool.Proxy.get_tool_data(tool),
                                                tpv.stock_context_for_setup(setup))
                op = camdoc.add_operation(doc, "mill_contour_2d", job=job, setup=setup,
                                          tool=tool, parameters=params, label=f"Op {idx + 1}")
                op.Proxy.set_geometry(op, {"contour": {"refs": refs}})
                self.assertTrue(tpv.generate_operation(op)["ok"])
                ops.append(op)
                setups.append(setup)
            prog = post.fanuc_program(ops, job=job)
            self.assertIn("G54", prog)
            self.assertIn("G55", prog)
            self.assertEqual(prog.count("G55"), 1)
            # Override explícito só é aceito se as origens forem iguais.
            override = post.fanuc_program(ops, job=job, wcs="G57")
            self.assertEqual(override.count("G57"), 2)
            self.assertNotIn("G54", override)
            self.assertNotIn("G55", override)
            setups[1].WCSOrigin = App.Vector(0.0, 0.0, 5.0)
            with self.assertRaises(post.PostError) as ctx:
                post.fanuc_program(ops, job=job, wcs="G57")
            self.assertIn("wcsorigin", str(ctx.exception).lower())
            # Mesmo código G54 com origens diferentes não pode ser juntado.
            setups[1].WCSName = "G54"
            with self.assertRaises(post.PostError) as ctx2:
                post.fanuc_program(ops, job=job)
            self.assertIn("g54", str(ctx2.exception).lower())
            # Unidades divergentes entre setups são bloqueadas sem override.
            setups[1].WCSOrigin = App.Vector(0.0, 0.0, 0.0)
            setups[1].WCSName = "G55"
            setups[1].ProgramUnit = "in"
            with self.assertRaises(post.PostError) as ctx3:
                post.fanuc_program(ops, job=job)
            self.assertIn("unidades diferentes", str(ctx3.exception).lower())
        finally:
            App.closeDocument(doc.Name)



def _new_lathe_doc(name):
    doc = App.newDocument(name)
    c1 = Part.makeCylinder(20.0, 30.0, App.Vector(0, 0, -30.0))
    c2 = Part.makeCylinder(10.0, 20.0, App.Vector(0, 0, -50.0))
    model = doc.addObject("Part::Feature", "Eixo")
    model.Shape = c1.fuse(c2)
    doc.recompute()
    job = camdoc.create_job(doc)
    setup = camdoc.add_setup(doc, job, model=model, stock=(50.0, 50.0, 60.0))
    setup.OperationType = "Turning"
    setup.StockDiameter = 45.0
    setup.StockLength = 55.0
    setup.StockFaceOffset = 2.0
    setup.ChuckPlane = -60.0
    setup.SafeZ = 5.0
    setup.SafeX = 26.0
    doc.recompute()
    return doc, job, setup
