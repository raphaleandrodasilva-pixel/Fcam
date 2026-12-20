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
from fcam import op_state  # noqa: E402
from fcam import operation_params as opp  # noqa: E402
from fcam import post  # noqa: E402
from fcam import toolpath as tpv  # noqa: E402
from fcam.library import ToolCatalog  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_toolpath import top_edges  # noqa: E402


class OperationStateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.doc = App.newDocument("FcamOpStateTest")
        self.catalog = ToolCatalog(user_path=Path(self.tmp.name) / "user.fctools")
        self.box = self.doc.addObject("Part::Feature", "Bloco")
        self.box.Shape = Part.makeBox(60.0, 40.0, 10.0)
        self.doc.recompute()
        self.job = camdoc.create_job(self.doc)
        self.setup = camdoc.add_setup(self.doc, self.job, model=self.box, stock=(64.0, 44.0, 12.0), stock_type="Box")
        self.setup.StockMode = "RelativeBox"
        self.setup.StockSideOffset = 2.0
        self.setup.StockTopOffset = 1.0
        self.setup.StockBottomOffset = 1.0
        self.tool = camdoc.add_tool(self.doc, self.catalog.all_tools()[1], self.job, setup=self.setup)

    def tearDown(self):
        if self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)
        self.tmp.cleanup()

    def _op(self, **passes):
        params = opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool),
                                        tpv.stock_context_for_setup(self.setup))
        params["geometry"]["side"] = "outside"
        params["passes"].update(passes)
        op = camdoc.add_operation(self.doc, "mill_contour_2d", job=self.job, setup=self.setup, tool=self.tool,
                                  parameters=params)
        refs = [["Bloco", s] for s in top_edges(self.box.Shape, 10.0)]
        op.Proxy.set_geometry(op, {"contour": {"refs": refs}})
        return op

    def test_model_change_marks_generated_operation_stale(self):
        op = self._op()
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        self.assertEqual(op.Status, "Gerada")
        self.assertTrue(op.SourceSignature)
        self.assertEqual(op_state.refresh_document(self.doc), 0)     # nada mudou
        self.assertIn("G", post.fanuc_gcode(op))
        # Recompute sem mudança de forma não desatualiza.
        self.box.touch()
        self.doc.recompute()
        self.assertFalse(op_state.refresh_status(op))
        self.assertEqual(op.Status, "Gerada")
        # Modelo alterado (bloco mais alto): operação fica desatualizada.
        self.box.Shape = Part.makeBox(60.0, 40.0, 15.0)
        self.doc.recompute()   # o observador do documento confere após o recompute
        op_state.refresh_document(self.doc)
        self.assertEqual(op.Status, "Desatualizada")
        self.assertIn("modelo", op.StatusMessage.lower())

    def test_links_after_model_edit_repaired_or_reported(self):
        op = self._op()
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        self.assertTrue(op.RefFingerprints)
        old = {sub: self.box.Shape.getElement(sub).CenterOfMass for _o, sub in op_state.geometry_refs(op)}
        # 1) Cota alterada (mesmos nomes): regenera sozinho.
        self.box.Shape = Part.makeBox(60.0, 40.0, 15.0)
        self.doc.recompute()
        op_state.refresh_document(self.doc)   # o observador pode já ter marcado no recompute
        self.assertEqual(op.Status, "Desatualizada")
        done = op_state.update_after_model_change([op])
        self.assertEqual(done["regenerated"], [op])
        self.assertEqual(op.Status, "Gerada")
        # 2) Elementos renumerados (mesma geometria, outra ordem): links refeitos.
        self.box.Shape = Part.makeBox(60.0, 40.0, 10.0)
        tpv.generate_operation(op)
        old = {sub: self.box.Shape.getElement(sub).CenterOfMass for _o, sub in op_state.geometry_refs(op)}
        self.box.Shape = Part.makeShell(list(reversed(Part.makeBox(60.0, 40.0, 10.0).Faces)))
        remap, lost = op_state.check_links(op)
        self.assertFalse(lost)
        self.assertTrue(remap)
        self.assertEqual(op_state.repair_links(op), [])
        new_centers = sorted((round(c.x, 3), round(c.y, 3), round(c.z, 3)) for c in
                             (self.box.Shape.getElement(sub).CenterOfMass for _o, sub in op_state.geometry_refs(op)))
        self.assertEqual(new_centers, sorted((round(c.x, 3), round(c.y, 3), round(c.z, 3)) for c in old.values()))
        # 3) Geometria sumiu (peça virou cilindro): fica Desatualizada com a lista.
        self.box.Shape = Part.makeBox(60.0, 40.0, 10.0)
        tpv.generate_operation(op)
        self.box.Shape = Part.makeCylinder(20.0, 10.0)
        done = op_state.update_after_model_change([op])
        self.assertEqual(len(done["lost"]), 1)
        self.assertEqual(op.Status, "Desatualizada")
        self.assertIn("selecione de novo", op.StatusMessage)

    def test_post_refuses_after_model_change(self):
        op = self._op()
        self.assertTrue(tpv.generate_operation(op)["ok"])
        self.box.Shape = Part.makeBox(70.0, 40.0, 10.0)
        with self.assertRaises(post.PostError) as cm:
            post.fanuc_gcode(op)
        self.assertIn("desatualizada", str(cm.exception).lower())

    def test_warning_count_and_tooltip(self):
        op = self._op(multiple_depths=True, max_stepdown=60.0)   # > comprimento de corte => W_PARAM
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        self.assertTrue(any("[W_PARAM]" in w for w in res["warnings"]), res["warnings"])
        self.assertEqual(op.WarningCount, len(res["warnings"]))
        self.assertGreater(op.WarningCount, 0)
        vp = camdoc.FcamOperationViewProvider()
        vp.Object = op
        self.assertEqual(vp._status_icon(), "status_warning")
        self.assertIn("aviso", vp.getToolTip())

    def test_standard_error_messages(self):
        from fcam.toolpath.errors import ToolpathError, error_info
        info = error_info(ToolpathError("A cavidade: a ferramenta não cabe na cavidade selecionada."))
        self.assertEqual(info["code"], "E_TOOL_FIT")
        self.assertTrue(info["text"].startswith("[E_TOOL_FIT] A cavidade"))
        self.assertIn("Como resolver:", info["text"])
        self.assertEqual(error_info("A referência Bloco:Edge9 não existe mais no modelo.")["code"], "E_GEOMETRY")
        g = error_info("[E_GOUGE] A ferramenta invade a peça em 0.2 mm")
        self.assertEqual(g["code"], "E_GOUGE")
        self.assertNotIn("[E_GOUGE] [E_GOUGE]", g["text"])
        self.assertEqual(error_info(ToolpathError("x", code="E_SETUP", field="setup"))["field"], "setup")
        self.assertEqual(error_info(RuntimeError("boom"), internal=True)["code"], "E_INTERNAL")
        # Na geração: parâmetro inválido sai como E_PARAM com o campo de origem.
        op = self._op(stepover=-1.0)
        res = tpv.generate_operation(op)
        self.assertFalse(res["ok"])
        self.assertEqual(res["error_info"]["code"], "E_PARAM")
        self.assertEqual(res["error_info"]["field"], "passes.stepover")
        self.assertTrue(op.StatusMessage.startswith("[E_PARAM] "), op.StatusMessage)


if __name__ == "__main__":
    unittest.main()
