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
from fcam import post  # noqa: E402
from fcam.sim import stats as simulation  # noqa: E402
from fcam import toolpath as tpv  # noqa: E402
from fcam.library import ToolCatalog  # noqa: E402


class PostSimulationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.doc = App.newDocument("FcamPostTest")
        self.catalog = ToolCatalog(user_path=Path(self.tmp.name) / "user.fctools")
        self.box = self.doc.addObject("Part::Feature", "Bloco")
        self.box.Shape = Part.makeBox(60.0, 40.0, 10.0)
        self.doc.recompute()
        self.job = camdoc.create_job(self.doc)
        self.setup = camdoc.add_setup(self.doc, self.job, model=self.box, stock=(64.0, 44.0, 12.0))
        self.setup.StockMode = "RelativeBox"
        self.setup.StockSideOffset = 2.0
        self.setup.StockTopOffset = 1.0
        self.setup.StockBottomOffset = 1.0
        self.tool = camdoc.add_tool(self.doc, self.catalog.all_tools()[1], self.job, setup=self.setup)
        self.refs = []
        for i, edge in enumerate(self.box.Shape.Edges):
            zs = [v.Point.z for v in edge.Vertexes]
            if zs and all(abs(z - 10.0) < 1e-6 for z in zs):
                self.refs.append(["Bloco", f"Edge{i + 1}"])
        params = opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool), tpv.stock_context_for_setup(self.setup))
        self.op = camdoc.add_operation(self.doc, "mill_contour_2d", job=self.job, setup=self.setup,
                                       tool=self.tool, parameters=params, label="Contorno teste")
        self.op.Proxy.set_geometry(self.op, {"contour": {"refs": self.refs}})
        res = tpv.generate_operation(self.op)
        self.assertTrue(res["ok"], res.get("error"))

    def tearDown(self):
        if self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)
        self.tmp.cleanup()

    def test_fanuc_post_only_for_generated_operation(self):
        text = post.fanuc_gcode(self.op)
        self.assertIn("%", text)
        self.assertIn("Contorno teste", text)
        self.assertIn("G21", text)
        self.assertIn("G54", text)
        self.assertIn("M06", text)
        self.assertIn("G43 H02", text)
        self.assertIn("M03", text)
        self.assertIn("M30", text)
        self.assertIn("G01", text)
        self.assertIn("G00", text)
        # Operação desatualizada não gera G-code.
        params = self.op.Proxy.get_parameters(self.op)
        params["cutting"]["rpm"] = 7000
        self.op.Proxy.set_parameters(self.op, params)
        self.assertEqual(self.op.Status, "Desatualizada")
        self.assertIn("regenere", self.op.StatusMessage.lower())
        with self.assertRaises(post.PostError) as ctx:
            post.fanuc_gcode(self.op)
        self.assertIn("desatualizada", str(ctx.exception).lower())
        # Regenerar volta a Gerada e libera o pós.
        self.assertTrue(camdoc.regenerate_operation(self.op)["ok"])
        self.assertEqual(self.op.Status, "Gerada")
        self.assertIn("S7000 M03", post.fanuc_gcode(self.op))
        # Operação com erro também é recusada.
        self.op.Status = "Erro"
        self.op.StatusMessage = "Ferramenta não cabe"
        with self.assertRaises(post.PostError) as ctx2:
            post.fanuc_gcode(self.op)
        self.assertIn("erro", str(ctx2.exception).lower())
        # Rascunho não sai.
        self.op.Status = "Rascunho"
        with self.assertRaises(post.PostError):
            post.fanuc_gcode(self.op)

    def test_fanuc_post_compensation_and_drill_cycles(self):
        # Compensação no controle emite G41/G40.
        self.op.Status = "Gerada"
        params = self.op.Proxy.get_parameters(self.op)
        params["geometry"]["compensation"] = "in_control"
        self.op.Proxy.set_parameters(self.op, params)
        tpv.generate_operation(self.op)
        text = post.fanuc_gcode(self.op)
        self.assertIn("G41", text)
        self.assertIn("G40", text)
        # Sem compensação dupla: com G41 no controle o caminho programado é o
        # contorno nominal (x ±30), não o centro da ferramenta (x ±35).
        data = tpv.operation_toolpath(self.op)
        cuts = [m for m in data["moves"] if m["type"] == "cut"]
        self.assertAlmostEqual(max(abs(m["x"]) for m in cuts), 30.0, places=3)
        self.assertAlmostEqual(max(abs(m["y"]) for m in cuts), 20.0, places=3)
        self.assertIn("G43 H02", text)
        # Em compensação no CAM (off/padrão), o caminho é o centro da ferramenta (x ±35).
        params["geometry"]["compensation"] = "off"
        self.op.Proxy.set_parameters(self.op, params)
        tpv.generate_operation(self.op)
        data_off = tpv.operation_toolpath(self.op)
        cuts_off = [m for m in data_off["moves"] if m["type"] == "cut"]
        self.assertAlmostEqual(max(abs(m["x"]) for m in cuts_off), 35.0, places=3)
        text_off = post.fanuc_gcode(self.op)
        self.assertNotIn("G41", text_off)
        self.assertIn("G43 H02", text_off)
        # Furação com ciclo G81/G83.
        plate_shape = Part.makeBox(60.0, 40.0, 10.0).cut(
            Part.makeCylinder(3.0, 12.0, App.Vector(15.0, 20.0, -1.0))
        )
        plate = self.doc.addObject("Part::Feature", "PlacaFuro")
        plate.Shape = plate_shape
        self.doc.recompute()
        drill_tool = camdoc.add_tool(self.doc, self.catalog.all_tools()[10], self.job, setup=self.setup)
        params = opp.default_parameters(drill_tool.Proxy.get_tool_data(drill_tool), tpv.stock_context_for_setup(self.setup))
        params["passes"]["drill_cycle"] = "peck"
        params["passes"]["peck_depth"] = 2.0
        op_d = camdoc.add_operation(self.doc, "mill_drill", job=self.job, setup=self.setup,
                                    tool=drill_tool, parameters=params)
        cyl = None
        for i, face in enumerate(plate_shape.Faces):
            surf = getattr(face, "Surface", None)
            if surf is not None and hasattr(surf, "Radius") and abs(float(surf.Radius) - 3.0) < 1e-6:
                cyl = ["PlacaFuro", f"Face{i + 1}"]
                break
        self.assertIsNotNone(cyl)
        op_d.Proxy.set_geometry(op_d, {
            "holes_source": {"refs": [cyl]},
            "holes": tpv.detect_holes(self.doc, [cyl]),
            "diameter_min": 0.0, "diameter_max": 1000.0,
        })
        res = tpv.generate_operation(op_d)
        self.assertTrue(res["ok"], res.get("error"))
        g = post.fanuc_gcode(op_d)
        self.assertIn("G83", g)
        self.assertIn("G80", g)
        self.assertIn("Q2", g)

    def test_fanuc_program_whole_and_multiple_operations(self):
        # Segunda operação (Facear) no mesmo trabalho.
        params = opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool), tpv.stock_context_for_setup(self.setup))
        face = camdoc.add_operation(self.doc, "mill_face", job=self.job, setup=self.setup,
                                    tool=self.tool, parameters=params, label="Facear teste")
        res = tpv.generate_operation(face)
        self.assertTrue(res["ok"], res.get("error"))
        program = post.fanuc_program([self.op, face], job=self.job, program_number=1234)
        self.assertTrue(program.startswith("%\n"))
        self.assertTrue(program.rstrip().endswith("%"))
        self.assertEqual(program.count("\n%\n") + (1 if program.endswith("%\n") else 0), 2)
        self.assertIn("O1234 (Trabalho CAM)", program)
        self.assertIn("2 OPERACAO(OES)", program)
        self.assertIn("Contorno teste", program)
        self.assertIn("Facear teste", program)
        self.assertIn("G21 G17 G40 G49 G80 G90 G94", program)
        self.assertIn("G54", program)
        self.assertIn("M30", program)
        self.assertGreaterEqual(program.count("M06"), 2)
        self.assertGreaterEqual(program.count("M03"), 2)
        self.assertTrue(program.count("G01") > 5)
        path = str(Path(self.tmp.name) / "programa.nc")
        written = post.write_program([self.op, face], path, job=self.job)
        self.assertEqual(Path(path).read_text(encoding="utf-8"), written)

        # Qualquer operação desatualizada/erro/rascunho impede o programa inteiro.
        face.Status = "Desatualizada"
        with self.assertRaises(post.PostError) as ctx:
            post.fanuc_program([self.op, face], job=self.job)
        self.assertIn("Facear teste", str(ctx.exception))
        self.assertIn("desatualizada", str(ctx.exception).lower())
        face.Status = "Erro"
        face.StatusMessage = "Falha de teste"
        with self.assertRaises(post.PostError) as ctx2:
            post.fanuc_program([self.op, face], job=self.job)
        self.assertIn("erro", str(ctx2.exception).lower())
        with self.assertRaises(post.PostError):
            post.fanuc_program([], job=self.job)

    def test_simulation_stats_and_progress(self):
        stats = simulation.simulate_operation(self.op)
        self.assertTrue(stats["ok"], stats.get("error"))
        self.assertFalse(stats["rapid_below_retract"])
        self.assertGreater(stats["move_count"], 10)
        self.assertGreater(stats["cut_length"], 0.0)
        self.assertGreater(stats["duration_s"], 0.0)
        self.assertEqual(stats["tool"]["diameter"], 10.0)
        # Rascunho sem trajetória reporta erro claro.
        empty = camdoc.add_operation(self.doc, "mill_face", job=self.job, setup=self.setup, tool=self.tool)
        stats2 = simulation.simulate_operation(empty)
        self.assertFalse(stats2["ok"])
        self.assertIn("trajetória", stats2["error"].lower())

    def test_duplicate_regenerate_delete_operation(self):
        dup = camdoc.duplicate_operation(self.doc, self.op)
        self.assertIsNotNone(dup)
        self.assertNotEqual(dup.Name, self.op.Name)
        self.assertIn("cópia", dup.Label.lower())
        self.assertEqual(dup.Kind, self.op.Kind)
        self.assertEqual(dup.Proxy.get_geometry(dup), self.op.Proxy.get_geometry(self.op))
        self.assertEqual(dup.Proxy.get_parameters(dup)["cutting"], self.op.Proxy.get_parameters(self.op)["cutting"])
        self.assertEqual(dup.Status, "Gerada")
        # Trocar só a geometria e regenerar na cópia funciona.
        dup.Proxy.set_geometry(dup, {"contour": {"refs": self.refs}})
        res = camdoc.regenerate_operation(dup)
        self.assertTrue(res["ok"], res.get("error"))
        self.assertEqual(dup.Status, "Gerada")
        # Excluir remove do documento.
        name = dup.Name
        self.assertTrue(camdoc.delete_operation(dup))
        self.assertIsNone(self.doc.getObject(name))
        self.assertIn("Setup do tipo Fio", tpv.generate_operation(camdoc.add_operation(
            self.doc, "wire_contour", job=self.job, setup=self.setup, tool=self.tool))["error"])


if __name__ == "__main__":
    unittest.main()
