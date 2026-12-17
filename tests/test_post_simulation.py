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
from fcam import simulation  # noqa: E402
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
        self.assertIn("ainda não foi implementada", tpv.generate_operation(camdoc.add_operation(
            self.doc, "lathe_face", job=self.job, setup=self.setup, tool=self.tool))["error"])


if __name__ == "__main__":
    unittest.main()
