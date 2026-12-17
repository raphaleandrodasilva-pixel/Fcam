import os
import sys
import tempfile
import types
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
from fcam.post_dialog import apply_post_options, post_options_from_setup  # noqa: E402


def flat_tool(dia=10.0, number=1):
    tool = models.empty_tool("flat_end_mill")
    tool.update({
        "name": "EM Teste", "number": number, "diameter": dia, "flute_length": 30.0,
        "overall_length": 80.0, "shank_diameter": dia, "flutes": 2,
        "cutting_data": [{"material": "aluminium_6061", "rpm": 6000,
                          "feed_per_tooth": 0.05, "stepdown": 2.0, "stepover": 4.0,
                          "coolant": "flood"}],
    })
    return models.normalize_tool(tool)


class P1Stage1Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.doc = App.newDocument("FcamP1S1")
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
        refs = []
        for i, edge in enumerate(self.box.Shape.Edges):
            zs = [v.Point.z for v in edge.Vertexes]
            if zs and all(abs(z - 10.0) < 1e-6 for z in zs):
                refs.append(["Bloco", f"Edge{i + 1}"])
        params = opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool),
                                        tpv.stock_context_for_setup(self.setup))
        self.op = camdoc.add_operation(self.doc, "mill_contour_2d", job=self.job, setup=self.setup,
                                       tool=self.tool, parameters=params, label="Contorno P1")
        self.op.Proxy.set_geometry(self.op, {"contour": {"refs": refs}})
        res = tpv.generate_operation(self.op)
        self.assertTrue(res["ok"], res.get("error"))

    def tearDown(self):
        if self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)
        self.tmp.cleanup()

    def test_post_dialog_options_change_gcode(self):
        base = post.fanuc_gcode(self.op)
        self.assertIn("G21", base)
        self.assertIn("G54", base)
        opt = {"program_number": 4321, "comment": "Face superior P1",
               "wcs": "G57", "unit": "mm", "safe_z": 33.5}
        text = post.fanuc_gcode(self.op, **opt)
        self.assertIn("O4321 (Face superior P1)", text)
        self.assertIn("G57", text)
        self.assertNotIn("G54", text)
        self.assertIn("G21 G17", text)
        self.assertIn("G00 Z33.5", text)
        # Unidade polegadas: G20 e coordenadas/ferramenta convertidas.
        inch = post.fanuc_gcode(self.op, program_number=42, comment="Polegadas",
                                wcs="G56", unit="in", safe_z=25.4)
        self.assertIn("G20 G17", inch)
        self.assertIn("G56", inch)
        self.assertIn("G00 Z1", inch)
        self.assertIn("D0.394 in", inch)
        cut = next(m for m in tpv.operation_toolpath(self.op)["moves"] if m["type"] == "cut")
        self.assertIn(f"X{post._num(float(cut['x']) / 25.4)}", inch)
        # Opções persistem no Setup e alimentam o pós sem argumentos.
        dial = post_options_from_setup(self.setup, label=self.op.Label)
        self.assertEqual(dial["program_number"], 1001)
        apply_post_options(self.setup, opt)
        self.assertEqual(self.setup.ProgramNumber, 4321)
        self.assertEqual(self.setup.ProgramComment, "Face superior P1")
        self.assertEqual(self.setup.WCSName, "G57")
        self.assertEqual(self.setup.ProgramUnit, "mm")
        self.assertAlmostEqual(self.setup.SafeZ, 33.5, places=4)
        persisted = post.fanuc_gcode(self.op)
        self.assertIn("O4321 (Face superior P1)", persisted)
        self.assertIn("G57", persisted)
        self.assertIn("G00 Z33.5", persisted)

    def test_suppress_operation_state_icon_and_program(self):
        # Estado e ícone na árvore.
        vp = camdoc.FcamOperationViewProvider(None)
        base = types.SimpleNamespace(Label="Op", Kind="mill_face", StatusMessage="", Suppressed=False)
        for status, icon in (("Gerada", "status_ok.svg"), ("Desatualizada", "status_stale.svg"),
                             ("Erro", "status_error.svg")):
            vp.Object = types.SimpleNamespace(**{**base.__dict__, "Status": status})
            self.assertTrue(vp.getIcon().endswith(icon), (status, vp.getIcon()))
        vp.Object = types.SimpleNamespace(**{**base.__dict__, "Status": "Gerada", "Suppressed": True})
        self.assertTrue(vp.getIcon().endswith("status_warning.svg"))
        self.assertIn("SUPRIMIDA", vp.getToolTip())
        # Suprimir exclui do G-code da operação e do programa, sem apagar.
        self.assertTrue(camdoc.set_operation_suppressed(self.op, True))
        self.assertTrue(camdoc.operation_is_suppressed(self.op))
        self.assertIs(self.doc.getObject(self.op.Name), self.op)
        with self.assertRaises(post.PostError) as ctx:
            post.fanuc_gcode(self.op)
        self.assertIn("suprimida", str(ctx.exception).lower())
        params = opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool),
                                        tpv.stock_context_for_setup(self.setup))
        face = camdoc.add_operation(self.doc, "mill_face", job=self.job, setup=self.setup,
                                    tool=self.tool, parameters=params, label="Face ativa")
        self.assertTrue(tpv.generate_operation(face)["ok"])
        prog = post.fanuc_program([self.op, face], job=self.job)
        self.assertNotIn("Contorno P1", prog)
        self.assertIn("Face ativa", prog)
        self.assertTrue(camdoc.set_operation_suppressed(self.op, False))
        prog2 = post.fanuc_program([self.op, face], job=self.job)
        self.assertIn("Contorno P1", prog2)
        self.assertIn("Face ativa", prog2)
        # Reativar e regenerar devolve o estado Gerada.
        self.assertEqual(self.op.Status, "Gerada")
        changed = self.op.Proxy.get_parameters(self.op)
        changed["cutting"]["rpm"] = 6500
        self.op.Proxy.set_parameters(self.op, changed)
        self.assertEqual(self.op.Status, "Desatualizada")
        self.assertTrue(camdoc.regenerate_operation(self.op)["ok"])
        self.assertEqual(self.op.Status, "Gerada")


if __name__ == "__main__":
    unittest.main()
