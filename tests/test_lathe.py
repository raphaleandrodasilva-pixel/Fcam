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
from fcam.lathe import geo as lgeo  # noqa: E402
from fcam.lathe import post as lpost  # noqa: E402
from fcam.lathe import toolpath as ltp  # noqa: E402


def lathe_tool_data(kind="lathe_external", number=1, nose=0.0, **extra):
    tool = models.empty_tool(kind)
    tool.update({
        "name": f"Torno T{number}", "number": number, "corner_radius": nose,
        "flute_length": 60.0, "overall_length": 120.0, "shank_diameter": 20.0,
        "flutes": 1,
        "cutting_data": [{
            "material": "mild_steel", "rpm": 1200, "feed_per_tooth": 0.05,
            "stepdown": 2.0, "stepover": 0.0, "coolant": "flood",
            "surface_speed": 180.0, "feed_per_rev": 0.2, "max_rpm": 2500,
            "depth_of_cut": 2.0, "speed_mode": "css",
        }],
    })
    tool.update(extra)
    return models.normalize_tool(tool)


class LatheBaseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.doc = App.newDocument("FcamLatheTest")
        # Eixo escalonado: Ø40 de z=-30..0 e Ø20 de z=-50..-30.
        c1 = Part.makeCylinder(20.0, 30.0, App.Vector(0, 0, -30.0))
        c2 = Part.makeCylinder(10.0, 20.0, App.Vector(0, 0, -50.0))
        self.model = self.doc.addObject("Part::Feature", "Eixo")
        self.model.Shape = c1.fuse(c2)
        self.doc.recompute()
        self.job = camdoc.create_job(self.doc)
        self.setup = camdoc.add_setup(self.doc, self.job, model=self.model, stock=(50.0, 50.0, 60.0))
        self.setup.OperationType = "Turning"
        self.setup.StockDiameter = 45.0
        self.setup.StockLength = 55.0
        self.setup.StockFaceOffset = 2.0
        self.setup.ChuckPlane = -60.0
        self.setup.SafeZ = 5.0
        self.setup.SafeX = 26.0
        self.doc.recompute()
        self.tool = camdoc.add_tool(self.doc, lathe_tool_data("lathe_external", 1, nose=0.0), self.job, setup=self.setup)

    def tearDown(self):
        if self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)
        self.tmp.cleanup()

    def _op(self, kind="lathe_profile", tool=None, passes=None, linking=None):
        params = opp.default_parameters(tool.Proxy.get_tool_data(tool) if tool else self.tool.Proxy.get_tool_data(self.tool))
        if passes:
            params["passes"].update(passes)
        if linking:
            params["linking"].update(linking)
        op = camdoc.add_operation(self.doc, kind, job=self.job, setup=self.setup, tool=tool or self.tool, parameters=params)
        return op

    # ------------------------------------------------------------ T1 base
    def test_t1_setup_axis_tools_and_profile(self):
        ctx = lgeo.setup_context(self.setup, self.doc)
        self.assertEqual((ctx["cx"], ctx["cy"], ctx["face_z"]), (0.0, 0.0, 0.0))
        self.assertAlmostEqual(ctx["stock_radius"], 22.5)
        self.assertAlmostEqual(ctx["stock_top"], 2.0)
        self.assertAlmostEqual(ctx["stock_bottom"], -53.0)
        prims, warnings = lgeo.extract_profile(self.model.Shape, ctx)
        self.assertTrue(prims)
        self.assertTrue(all(p["type"] in ("line", "arc") for p in prims))
        pts = lgeo.primitives_points(prims)
        # Perfil externo do eixo escalonado começa em (r=20,z=0) e termina em (r=10,z=-50).
        self.assertAlmostEqual(pts[0][0], 20.0, places=2)
        self.assertAlmostEqual(pts[0][1], 0.0, places=2)
        self.assertAlmostEqual(pts[-1][0], 10.0, places=2)
        self.assertAlmostEqual(pts[-1][1], -50.0, places=2)
        self.assertTrue(any(abs(p[0] - 20.0) < 1e-3 and abs(p[1] + 30.0) < 1e-3 for p in pts))
        self.assertFalse(warnings)
        # Eixo não paralelo ao Z deve falhar com mensagem clara.
        bad = self.doc.addObject("Part::Feature", "EixoX")
        bad.Shape = Part.makeCylinder(10.0, 40.0, App.Vector(0, 0, 0), App.Vector(1, 0, 0))
        self.doc.recompute()
        old = self.setup.Model
        self.setup.Model = bad
        with self.assertRaises(lgeo.LatheError):
            lgeo.setup_context(self.setup, self.doc)
        self.setup.Model = old
        # Setup de fresamento falha no torneamento.
        self.setup.OperationType = "Milling"
        with self.assertRaises(lgeo.LatheError):
            lgeo.setup_context(self.setup, self.doc)
        self.setup.OperationType = "Turning"
        # Tipos de ferramenta de torno existem, validam e mantêm os campos.
        for kind in ("lathe_external", "lathe_internal", "lathe_groove_tool", "lathe_thread_tool", "lathe_center_drill"):
            t = lathe_tool_data(kind, 5, nose=0.4)
            self.assertEqual(models.validate_tool(t), [], kind)
            self.assertEqual(models.tool_category(t), "turning")
            self.assertAlmostEqual(t["corner_radius"], 0.4)
            self.assertIn("tip_orientation", t)
            self.assertIn("min_bore_diameter", t)
            self.assertIn("feed_per_rev", t["cutting_data"][0])
        self.assertEqual(models.validate_tool(lathe_tool_data("lathe_groove_tool", width=0.0)), [
            "A ferramenta de canal/corte precisa de largura maior que zero."
        ])

    def test_t1_lathe_face_and_post_header(self):
        op = self._op("lathe_face", passes={"multiple_depths": True, "max_stepdown": 1.0})
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        self.assertEqual(op.Status, "Gerada")
        self.assertEqual(res["kind"], "lathe_face")
        self.assertAlmostEqual(res["levels"][-1], 0.0, places=3)
        self.assertAlmostEqual(res["levels"][0], 1.0, places=3)  # 2 níveis de 1 mm (2 -> 1 -> 0)
        cuts = [m for m in res["moves"] if m["type"] == "cut"]
        self.assertTrue(cuts)
        # Faceia do diâmetro do bruto até abaixo do centro (raio de ponta no mínimo).
        self.assertLess(min(m["x"] for m in cuts), -0.1)
        text = lpost.fanuc_lathe_gcode(op)
        self.assertIn("%\nO", text)
        self.assertIn("G21 G18 G40 G80 G99", text)
        self.assertIn("G28 U0 W0", text)
        self.assertIn("T0101", text)
        self.assertIn("G50 S2500", text)
        self.assertIn("G96 S180 M03", text)
        self.assertIn("M08", text)
        self.assertIn("M09", text)
        self.assertIn("M30", text)
        # X do G-code em diâmetro = 2 x raio do primeiro corte.
        first_cut = cuts[0]
        self.assertIn(f"X{first_cut['x'] * 2:.3f}".rstrip("0").rstrip("."), text)

    # ------------------------------------------------------------ T2 perfil
    def test_t2_external_profile_no_gouge_and_diameter_post(self):
        op = self._op("lathe_profile", passes={
            "max_stepdown": 2.0, "stock_to_leave_radial": 0.5, "stock_to_leave_axial": 0.0,
            "finish_passes": 1,
        }, linking={"lead_in_type": "line", "lead_in_size": 1.0,
                    "lead_out_type": "line", "lead_out_size": 1.0})
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        moves = res["moves"]
        self.assertTrue(any(m["type"] == "arc_cw" or m["type"] == "arc_ccw" for m in moves) is False)
        self.assertTrue(len(moves) > 10)
        # Limite do perfil + sobremetal radial: R=20.5 até z=-30; R=10.5 depois.
        for m in moves:
            if m["type"] in ("rapid", "retract"):
                continue
            x, z = float(m["x"]), float(m["z"])
            if -50.0 - 1e-2 <= z <= 1e-2:
                limit = 20.5 if z >= -30.0 else 10.5
                self.assertGreaterEqual(x, limit - 0.02, (m, limit))
        # G-code de perfil: X sempre em diâmetro (2x raio).
        text = lpost.fanuc_lathe_gcode(op)
        self.assertIn("G01 ", text)
        # Confere um movimento linear de corte do resultado contra a linha G-code.
        linear = next(m for m in moves if m["type"] == "cut" and abs(m["x"]) > 1.0)
        self.assertIn(f"X{linear['x'] * 2:.3f}".rstrip("0").rstrip("."), text)
        self.assertIn(f"Z{linear['z']:.3f}".rstrip("0").rstrip("."), text)

    def test_t5_thread_g76_example_internal_and_spring(self):
        thread_tool = camdoc.add_tool(self.doc, lathe_tool_data("lathe_thread_tool", 8, nose=0.1, pitch=1.5), self.job, setup=self.setup)
        op = self._op("lathe_thread", tool=thread_tool, passes={
            "thread_mode": "external", "thread_diameter": 10.0, "thread_pitch": 1.5,
            "lathe_thread_length": 20.0, "thread_starts": 1, "lathe_thread_finish_passes": 1,
            "lathe_thread_chamfer": 0, "lathe_thread_spring_passes": 0,
            "lathe_thread_clearance": 2.0,
        }, linking={"lead_in_type": "none", "lead_out_type": "none"})
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        # Altura ISO externa 0,6134 x P => P920 e Ø menor 8,16 para M10x1,5.
        self.assertAlmostEqual(res["thread_height"], 0.6134 * 1.5, places=4)
        self.assertAlmostEqual(res["x_final_diameter"], 10.0 - 2 * 0.6134 * 1.5, places=4)
        text = lpost.fanuc_lathe_gcode(op)
        self.assertIn("G76 P010060 Q100 R0.05", text)
        self.assertIn("G76 X8.16 Z-20.0 P920 Q300 F1.5", text)
        self.assertIn("G97 S", text)
        self.assertNotIn("G96", text)
        # Interna usa 0,5413 x P e X final no diâmetro nominal.
        p2 = opp.merge_parameters(op.Proxy.get_parameters(op))
        p2["passes"].update({"thread_mode": "internal", "thread_diameter": 10.0, "thread_pitch": 1.5})
        op.Proxy.set_parameters(op, p2)
        ri = tpv.generate_operation(op)
        self.assertTrue(ri["ok"], ri.get("error"))
        self.assertAlmostEqual(ri["thread_height"], 0.5413 * 1.5, places=4)
        self.assertAlmostEqual(ri["x_final_diameter"], 10.0, places=4)
        ti = lpost.fanuc_lathe_gcode(op)
        self.assertIn(f"G76 X10.00 Z-20.0 P{int(round(0.5413 * 1.5 * 1000))} Q300 F1.5", ti)
        self.assertIn("G97 S", ti)
        self.assertNotIn("G96", ti)
        # Passo, comprimento, entradas e passadas vazias afetam a trajetória/saída.
        p2 = opp.merge_parameters(op.Proxy.get_parameters(op))
        p2["passes"].update({"thread_mode": "external", "thread_pitch": 2.0, "lathe_thread_length": 25.0,
                             "thread_starts": 2, "lathe_thread_spring_passes": 1})
        op.Proxy.set_parameters(op, p2)
        r2 = tpv.generate_operation(op)
        self.assertTrue(r2["ok"], r2.get("error"))
        self.assertEqual(r2["passes"], 3)  # 2 entradas + 1 passada vazia
        t2 = lpost.fanuc_lathe_gcode(op)
        self.assertEqual(t2.count("G76 P"), 3)
        self.assertIn("Z-25.0", t2)
        self.assertIn("F2", t2)
        # Ferramenta de rosca: campos de identificação e RPM fixo preservados.
        self.assertIn("G50 S", t2)

    def test_t4_groove_and_partoff(self):
        # Canal no Ø40: largura 9, ferramenta 3, sobreposição, quebra-cavaco e temporização.
        groove = camdoc.add_tool(self.doc, lathe_tool_data("lathe_groove_tool", 7, nose=0.2, width=3.0), self.job, setup=self.setup)
        op = self._op("lathe_groove", tool=groove, passes={
            "lathe_groove_z": -10.0, "lathe_groove_width": 9.0, "lathe_groove_depth": 4.0,
            "lathe_groove_overlap": 0.25, "lathe_groove_peck_depth": 1.0,
            "lathe_groove_finish": True, "dwell_time": 0.25,
        }, linking={"lead_in_type": "none", "lead_out_type": "none"})
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        self.assertGreaterEqual(res["plunges"], 2)
        moves = res["moves"]
        cuts = [m for m in moves if m["type"] == "cut"]
        self.assertTrue(cuts)
        self.assertAlmostEqual(min(m["x"] for m in cuts), 16.0, places=2)
        self.assertTrue(any(m["type"] == "dwell" and abs(m["seconds"] - 0.25) < 1e-9 for m in moves))
        self.assertEqual(sum(1 for m in moves if m["type"] == "dwell"), res["plunges"])
        text = lpost.fanuc_lathe_gcode(op)
        self.assertIn("G04 P250", text)
        # Sobreposição menor reduz a quantidade de mergulhos.
        p2 = opp.merge_parameters(op.Proxy.get_parameters(op))
        p2["passes"]["lathe_groove_overlap"] = 0.0
        op.Proxy.set_parameters(op, p2)
        r2 = tpv.generate_operation(op)
        self.assertTrue(r2["ok"], r2.get("error"))
        self.assertLess(r2["plunges"], res["plunges"])
        self.assertNotEqual(len(r2["moves"]), len(moves))
        # Ferramenta mais larga que o canal é erro claro.
        p2 = opp.merge_parameters(op.Proxy.get_parameters(op))
        p2["passes"]["lathe_groove_width"] = 2.0
        op.Proxy.set_parameters(op, p2)
        rbad = tpv.generate_operation(op)
        self.assertFalse(rbad["ok"])
        self.assertIn("menor que a largura da ferramenta", rbad["error"])
        # Sem acabamento: menos movimentos.
        p2 = opp.merge_parameters(op.Proxy.get_parameters(op))
        p2["passes"].update({"lathe_groove_width": 9.0, "lathe_groove_finish": False})
        op.Proxy.set_parameters(op, p2)
        r3 = tpv.generate_operation(op)
        self.assertTrue(r3["ok"], r3.get("error"))
        self.assertLess(len(r3["moves"]), len(moves))

        # Corte (partoff): posição Z, passa do centro e reduz avanço no final.
        opc = self._op("lathe_partoff", tool=groove, passes={
            "lathe_partoff_z": -10.0, "lathe_partoff_feed_reduction": 0.5,
        }, linking={"lead_in_type": "none", "lead_out_type": "none"})
        rc = tpv.generate_operation(opc)
        self.assertTrue(rc["ok"], rc.get("error"))
        mc = rc["moves"]
        self.assertLess(min(m["x"] for m in mc), -1.0)  # passou do centro além de metade da largura
        cut_feeds = [float(m.get("feed", 0.2)) for m in mc if m["type"] == "cut"]
        self.assertLess(min(cut_feeds), max(cut_feeds) - 1e-3)
        txt = lpost.fanuc_lathe_gcode(opc)
        self.assertIn("Z-10.0", txt)
        self.assertIn("F0.1", txt)
        # Posição Z diferente altera a trajetória/G-code.
        p2 = opp.merge_parameters(opc.Proxy.get_parameters(opc))
        p2["passes"]["lathe_partoff_z"] = -18.0
        opc.Proxy.set_parameters(opc, p2)
        rc2 = tpv.generate_operation(opc)
        self.assertTrue(rc2["ok"], rc2.get("error"))
        self.assertIn("Z-18.0", lpost.fanuc_lathe_gcode(opc))

    def test_p2_profile_trim_norev_undercut_and_rough_exit(self):
        # Escolher início e fim do trecho no perfil + extensões.
        op = self._op("lathe_profile", passes={
            "max_stepdown": 5.0, "stock_to_leave_radial": 0.0, "stock_to_leave_axial": 0.0,
            "finish_passes": 1, "lathe_profile_start_ext": 0.0, "lathe_profile_end_ext": 0.0,
        }, linking={"lead_in_type": "none", "lead_out_type": "none"})
        op.Proxy.set_geometry(op, {"contour": {"refs": []}, "lathe_profile_trim": {
            "start": {"r": 20.0, "z": -10.0}, "end": {"r": 10.0, "z": -40.0},
        }})
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        prof = res["profile"]
        pts = lgeo.primitives_points(prof)
        self.assertAlmostEqual(pts[0][1], -10.0, places=2)
        self.assertAlmostEqual(pts[-1][1], -40.0, places=2)
        # Extensão em cada ponta encurta/estende o trecho.
        op.Proxy.set_geometry(op, {"contour": {"refs": []}, "lathe_profile_trim": {
            "start": {"r": 20.0, "z": -10.0}, "end": {"r": 10.0, "z": -40.0},
        }})
        p2 = opp.merge_parameters(op.Proxy.get_parameters(op))
        p2["passes"]["lathe_profile_start_ext"] = 5.0
        p2["passes"]["lathe_profile_end_ext"] = 3.0
        op.Proxy.set_parameters(op, p2)
        res2 = tpv.generate_operation(op)
        self.assertTrue(res2["ok"], res2.get("error"))
        pts2 = lgeo.primitives_points(res2["profile"])
        self.assertAlmostEqual(pts2[0][1], -5.0, places=2)
        self.assertAlmostEqual(pts2[-1][1], -43.0, places=2)
        # Revisão da saída a 45°: existe lead_out diagonal com |dx| == |dz|.
        diagonal = None
        moves = res["moves"]
        for i, m in enumerate(moves):
            if m["type"] == "lead_out" and i > 0:
                dx = m["x"] - moves[i - 1]["x"]
                dz = m["z"] - moves[i - 1]["z"]
                if abs(dx) > 0.1 and abs(dz) > 0.1 and abs(abs(dx) - abs(dz)) < 1e-3:
                    diagonal = (dx, dz)
                    break
        self.assertIsNotNone(diagonal, moves)
        self.assertGreater(diagonal[0], 0.0)
        self.assertLess(diagonal[1], 0.0)

        # Detecta peça não-revolução: furo transversal (sem confundir com eixo errado).
        shaft = Part.makeCylinder(20.0, 40.0, App.Vector(0, 0, -40.0))
        cross = Part.makeCylinder(3.0, 50.0, App.Vector(-25.0, 0, -20.0), App.Vector(1, 0, 0))
        self.model.Shape = shaft.cut(cross)
        self.doc.recompute()
        ctx = lgeo.setup_context(self.setup, self.doc)
        prims_nr, warn_nr = lgeo.extract_profile(self.model.Shape, ctx)
        self.assertTrue(prims_nr)
        self.assertTrue(any("revolução" in w and "transversal" in w for w in warn_nr), warn_nr)
        # Faces planas radiais (rasgo/bloco) também avisam.
        box_shape = Part.makeBox(20.0, 20.0, 40.0, App.Vector(-10.0, -10.0, -40.0))
        _, warn_box = lgeo.extract_profile(box_shape, ctx)
        self.assertTrue(any("revolução" in w for w in warn_box), warn_box)

        # Rebaixo radial no perfil: avisa e é removido do percurso.
        outer = Part.makeCylinder(20.0, 40.0, App.Vector(0, 0, -40.0))
        ring_outer = Part.makeCylinder(21.0, 2.0, App.Vector(0, 0, -21.0))
        ring_inner = Part.makeCylinder(18.0, 2.0, App.Vector(0, 0, -21.0))
        grooved = outer.cut(ring_outer.cut(ring_inner))
        self.model.Shape = grooved
        self.doc.recompute()
        prims_g, warn_g = lgeo.extract_profile(self.model.Shape, ctx)
        self.assertTrue(any("Rebaixo" in w for w in warn_g), warn_g)
        pts_g = lgeo.primitives_points(prims_g)
        self.assertFalse(any(abs(p[0] - 18.0) < 0.2 and -21.0 < p[1] < -19.0 for p in pts_g), pts_g)

    def test_t3_internal_bore_and_center_drill(self):
        # Tubo com furo axial Ø16 (raio 8) e parede externa Ø40, z=-40..0.
        outer = Part.makeCylinder(20.0, 40.0, App.Vector(0, 0, -40.0))
        inner = Part.makeCylinder(8.0, 40.0, App.Vector(0, 0, -40.0))
        self.model.Shape = outer.cut(inner)
        self.doc.recompute()
        # Perfil interno extraído separa a parede do furo.
        ctx = lgeo.setup_context(self.setup, self.doc)
        prims, _w = lgeo.extract_profile(self.model.Shape, ctx, inner=True)
        pts = lgeo.primitives_points(prims)
        self.assertTrue(pts)
        self.assertTrue(all(abs(p[0] - 8.0) < 1e-2 for p in pts), pts)
        self.assertAlmostEqual(pts[0][1], 0.0, places=2)
        self.assertAlmostEqual(pts[-1][1], -40.0, places=2)
        bar = camdoc.add_tool(self.doc, lathe_tool_data("lathe_internal", 3, nose=0.0,
                              diameter=8.0, min_bore_diameter=14.0, flute_length=60.0), self.job, setup=self.setup)
        op = self._op("lathe_bore", tool=bar, passes={
            "stock_to_leave_radial": 0.0, "stock_to_leave_axial": 0.0, "finish_passes": 1,
        }, linking={"lead_in_type": "none", "lead_out_type": "none"})
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        moves = res["moves"]
        cuts = [m for m in moves if m["type"] == "cut"]
        self.assertTrue(cuts)
        self.assertTrue(all(m["x"] <= 8.0 + 1e-2 for m in cuts))
        self.assertTrue(any(abs(m["z"] + 40.0) < 1e-2 for m in cuts))
        text = lpost.fanuc_lathe_gcode(op)
        self.assertIn("X16.0", text)
        # Valida diâmetro mínimo da barra contra o furo existente.
        bad_bar = camdoc.add_tool(self.doc, lathe_tool_data("lathe_internal", 4, nose=0.0,
                                  diameter=8.0, min_bore_diameter=18.0, flute_length=60.0), self.job, setup=self.setup)
        bad_op = self._op("lathe_bore", tool=bad_bar, passes={"stock_to_leave_radial": 0.0, "stock_to_leave_axial": 0.0})
        rbad = tpv.generate_operation(bad_op)
        self.assertFalse(rbad["ok"])
        self.assertIn("maior que o furo existente", rbad["error"])
        # Valida balanço/comprimento de corte da barra contra a profundidade do furo.
        short_bar = camdoc.add_tool(self.doc, lathe_tool_data("lathe_internal", 5, nose=0.0,
                                    diameter=8.0, min_bore_diameter=14.0, flute_length=30.0), self.job, setup=self.setup)
        short_op = self._op("lathe_bore", tool=short_bar, passes={"stock_to_leave_radial": 0.0, "stock_to_leave_axial": 0.0})
        rshort = tpv.generate_operation(short_op)
        self.assertFalse(rshort["ok"])
        self.assertIn("insuficiente", rshort["error"])

        # Furação no centro do eixo (lathe_drill): furo cego com temporização.
        self.model.Shape = Part.makeCylinder(20.0, 40.0, App.Vector(0, 0, -40.0))
        self.doc.recompute()
        cd = camdoc.add_tool(self.doc, lathe_tool_data("lathe_center_drill", 6, nose=0.0,
                              diameter=4.0, flute_length=25.0), self.job, setup=self.setup)
        opd = self._op("lathe_drill", tool=cd, passes={"lathe_hole_depth": 15.0, "dwell_time": 0.5},
                       linking={"lead_in_type": "none", "lead_out_type": "none"})
        rd = tpv.generate_operation(opd)
        self.assertTrue(rd["ok"], rd.get("error"))
        md = rd["moves"]
        self.assertTrue(all(abs(m["x"]) < 1e-9 for m in md))
        plunges = [m for m in md if m["type"] == "plunge"]
        self.assertTrue(plunges)
        # topo do bruto = 2.0; profundidade 15 => fundo -13.0.
        self.assertAlmostEqual(min(m["z"] for m in plunges), -13.0, places=2)
        self.assertTrue(any(m["type"] == "dwell" and abs(m["seconds"] - 0.5) < 1e-9 for m in md))
        txtd = lpost.fanuc_lathe_gcode(opd)
        self.assertIn("G04 P500", txtd)
        # Sem profundidade explícita usa a altura do fundo do setup.
        opd2 = self._op("lathe_drill", tool=cd, passes={"lathe_hole_depth": 0.0},
                        linking={"lead_in_type": "none", "lead_out_type": "none"})
        rd2 = tpv.generate_operation(opd2)
        self.assertTrue(rd2["ok"], rd2.get("error"))
        self.assertLess(min(m["z"] for m in rd2["moves"] if m["type"] == "plunge"), -30.0)

    def test_t2_nose_radius_cone_arc_manual_and_program(self):
        # Cone: perfil (20,0) -> (10,-30). Nose 0.4, orientação 3 externa.
        cone = self.doc.addObject("Part::Feature", "Cone")
        cone.Shape = Part.makeCone(10.0, 20.0, 30.0, App.Vector(0, 0, -30.0))
        self.doc.recompute()
        self.setup.Model = cone
        self.tool2 = camdoc.add_tool(self.doc, lathe_tool_data("lathe_external", 2, nose=0.4), self.job, setup=self.setup)
        op = self._op("lathe_profile", tool=self.tool2, passes={"multiple_depths": False,
                      "max_stepdown": 5.0, "stock_to_leave_radial": 0.0, "stock_to_leave_axial": 0.0,
                      "finish_passes": 1}, linking={"lead_in_type": "none", "lead_out_type": "none"})
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        # Cálculo manual da compensação de ponta sobre a reta do cone.
        dr, dz = 10.0 - 20.0, -30.0 - 0.0
        L = math.hypot(dr, dz)
        nr, nz = -dz / L, dr / L  # normal à esquerda (externa)
        nose = 0.4
        # centro = perfil + nose*n ; ponta = centro + (-nose, -nose)
        exp_r0 = 20.0 + nr * nose - nose
        exp_z0 = 0.0 + nz * nose - nose
        exp_r1 = 10.0 + nr * nose - nose
        exp_z1 = -30.0 + nz * nose - nose
        prof = res["profile"]
        line_prims = [p for p in prof if p["type"] == "line"]
        target = min(line_prims, key=lambda p: abs((p["r1"] - p["r0"]) - (10.0 - 20.0)) + abs((p["z1"] - p["z0"]) + 30.0))
        self.assertAlmostEqual(target["r0"], exp_r0, places=3)
        self.assertAlmostEqual(target["z0"], exp_z0, places=3)
        self.assertAlmostEqual(target["r1"], exp_r1, places=3)
        self.assertAlmostEqual(target["z1"], exp_z1, places=3)

        # Arco: esfera Ø40 cortada pelo meio-plano => arco no perfil.
        sphere = self.doc.addObject("Part::Feature", "Esfera")
        sphere.Shape = Part.makeSphere(20.0)
        self.doc.recompute()
        self.setup.Model = sphere
        ctx = lgeo.setup_context(self.setup, self.doc)
        prims, _w = lgeo.extract_profile(sphere.Shape, ctx)
        arcs = [p for p in prims if p["type"] == "arc"]
        self.assertTrue(arcs, prims)
        arc = arcs[0]
        # Compensação manual de arco: raio externo aumenta com o raio de ponta e sofre shift da ponta.
        out = lgeo.offset_primitives(prims, nose, internal=False)
        out_arc = [p for p in out if p["type"] == "arc"][0]
        self.assertAlmostEqual(out_arc["radius"], arc["radius"] + nose, places=3)
        tipped = lgeo.shift_primitives(out, -nose, -nose)
        tap = [p for p in tipped if p["type"] == "arc"][0]
        self.assertAlmostEqual(tap["radius"], out_arc["radius"], places=3)
        self.assertAlmostEqual(tap["cr"], arc["cr"] - nose, places=3)
        self.assertAlmostEqual(tap["cz"], arc["cz"] - nose, places=3)

        # Programa composto de torno e validação de status.
        self.setup.Model = cone
        op2 = self._op("lathe_face", tool=self.tool2, passes={"multiple_depths": False},
                       linking={"lead_in_type": "none", "lead_out_type": "none"})
        self.assertTrue(tpv.generate_operation(op2)["ok"])
        prog = lpost.fanuc_lathe_program([op, op2], job=self.job)
        self.assertIn("G21 G18 G40 G80 G99", prog)
        self.assertIn("(1.", prog)
        self.assertIn("(2.", prog)
        op2.Status = "Desatualizada"
        with self.assertRaises(lpost.LathePostError):
            lpost.fanuc_lathe_program([op, op2], job=self.job)


if __name__ == "__main__":
    unittest.main()
