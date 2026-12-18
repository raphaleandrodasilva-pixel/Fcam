import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import FreeCAD as App  # noqa: E402
import Part  # noqa: E402

from fcam import document as camdoc  # noqa: E402
from fcam import operation_params as opp  # noqa: E402
from fcam import toolpath as tpv  # noqa: E402


def flat_tool(dia=6.0, number=1):
    from fcam import models
    t = models.empty_tool("flat_end_mill")
    t.update({
        "name": f"Fresa P3 T{number}", "number": number, "diameter": dia,
        "flute_length": 20.0, "overall_length": 60.0, "shank_diameter": dia, "flutes": 4,
        "cutting_data": [{"material": "aluminium_6061", "rpm": 7000,
                          "feed_per_tooth": 0.05, "stepdown": 2.0, "stepover": 3.0,
                          "coolant": "flood"}],
    })
    return models.normalize_tool(t)


class Phase3Test(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("FcamP3")
        self.box = self.doc.addObject("Part::Feature", "Placa")
        self.box.Shape = Part.makeBox(60.0, 40.0, 10.0)
        self.doc.recompute()
        self.job = camdoc.create_job(self.doc)
        self.setup = camdoc.add_setup(self.doc, self.job, model=self.box, stock=(64.0, 44.0, 12.0))
        self.tool = camdoc.add_tool(self.doc, flat_tool(), self.job, setup=self.setup)
        params = opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool),
                                        tpv.stock_context_for_setup(self.setup))
        self.op = camdoc.add_operation(self.doc, "mill_contour_2d", job=self.job,
                                       setup=self.setup, tool=self.tool, parameters=params)
        refs = [["Placa", f"Edge{i + 1}"] for i, e in enumerate(self.box.Shape.Edges)
                if all(abs(v.Point.z - 10.0) < 1e-6 for v in e.Vertexes)]
        self.op.Proxy.set_geometry(self.op, {"contour": {"refs": refs}})
        self.assertTrue(tpv.generate_operation(self.op)["ok"])
        self.doc.recompute()

    def tearDown(self):
        if self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)

    def test_derive_operation_same_family_copies_geometry_and_parameters(self):
        derived = camdoc.derive_operation(self.doc, self.op, "mill_face")
        self.assertNotEqual(derived.Name, self.op.Name)
        self.assertEqual(derived.Kind, "mill_face")
        self.assertIs(derived.Setup, self.setup)
        self.assertIs(derived.Tool, self.tool)
        self.assertEqual(derived.Proxy.get_geometry(derived), self.op.Proxy.get_geometry(self.op))
        self.assertIn("→", derived.Label)
        self.assertEqual(derived.Status, "Gerada")
        with self.assertRaises(ValueError):
            camdoc.derive_operation(self.doc, self.op, "lathe_face")

    def test_reorder_operations_and_log_and_last_tool(self):
        op2 = camdoc.add_operation(self.doc, "mill_face", job=self.job,
                                   setup=self.setup, tool=self.tool)
        self.assertEqual([o.Name for o in camdoc.job_operations(self.job)[:2]],
                         [self.op.Name, op2.Name])
        self.assertTrue(camdoc.move_operation_order(op2, -1))
        self.assertEqual(camdoc.job_operations(self.job)[0].Name, op2.Name)
        self.assertTrue(camdoc.move_operation_order(op2, 1))
        self.assertEqual(camdoc.job_operations(self.job)[0].Name, self.op.Name)
        self.assertFalse(camdoc.move_operation_order(self.op, -1))
        self.assertEqual(self.job.LastTool, self.tool.Name)
        vp = camdoc.FcamOperationViewProvider()
        vp.Object = self.op
        self.op.Status = "Gerada"
        self.op.StatusMessage = "Gerada com aviso de teste"
        log_text = vp._operation_log_text()
        self.assertIn("Gerada com aviso de teste", log_text)
        self.assertIn("Estado: Gerada", log_text)


if __name__ == "__main__":
    unittest.main()
