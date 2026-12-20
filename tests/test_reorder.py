"""Reordenar o programa: mover operação antes/depois de outra, soltar no Setup, início/fim."""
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
from fcam import toolpath as tpv  # noqa: E402
from fcam.library import ToolCatalog  # noqa: E402


class ReorderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.doc = App.newDocument("FcamReorderTest")
        catalog = ToolCatalog(user_path=Path(self.tmp.name) / "user.fctools")
        box = self.doc.addObject("Part::Feature", "Bloco")
        box.Shape = Part.makeBox(60.0, 40.0, 10.0)
        self.doc.recompute()
        self.job = camdoc.create_job(self.doc)
        self.setup = camdoc.add_setup(self.doc, self.job, model=box, stock=(64.0, 44.0, 12.0), stock_type="Box")
        self.tool = camdoc.add_tool(self.doc, catalog.all_tools()[1], self.job, setup=self.setup)
        self.ops = []
        for i in range(3):
            params = opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool),
                                            tpv.stock_context_for_setup(self.setup))
            op = camdoc.add_operation(self.doc, "mill_face", job=self.job, setup=self.setup, tool=self.tool,
                                      parameters=params)
            op.Label = f"Op{i + 1}"
            self.ops.append(op)

    def tearDown(self):
        if self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)
        self.tmp.cleanup()

    def order(self):
        return [o.Label for o in camdoc.job_operations(self.job) if getattr(o, "Setup", None) is self.setup]

    def test_move_relative_and_edges(self):
        op1, op2, op3 = self.ops
        self.assertEqual(self.order(), ["Op1", "Op2", "Op3"])
        # Arrastar a última para cima da primeira (solta antes).
        self.assertTrue(camdoc.move_operation_relative(op3, op1, after=False))
        self.assertEqual(self.order(), ["Op3", "Op1", "Op2"])
        self.assertTrue(camdoc.move_operation_relative(op3, op2, after=True))
        self.assertEqual(self.order(), ["Op1", "Op2", "Op3"])
        self.assertFalse(camdoc.move_operation_relative(op1, op1))
        self.assertTrue(camdoc.move_operation_to_program_edge(op1, to_end=True))
        self.assertEqual(self.order(), ["Op2", "Op3", "Op1"])
        self.assertTrue(camdoc.move_operation_to_program_edge(op1, to_end=False))
        self.assertEqual(self.order(), ["Op1", "Op2", "Op3"])

    def test_drop_callbacks(self):
        op1, op2, op3 = self.ops
        # Soltar sobre outra operação (sem GUI o cursor não está na metade de baixo: antes).
        self.assertTrue(camdoc._can_reorder_drop(op1, op3))
        self.assertTrue(camdoc._drop_operation_onto(op1, (op3,)))
        self.assertEqual(self.order(), ["Op3", "Op1", "Op2"])
        # Soltar no Setup: vai para o começo do programa.
        self.assertTrue(camdoc._drop_operation_onto(self.setup, (op2,)))
        self.assertEqual(self.order(), ["Op2", "Op3", "Op1"])
        # Outro setup não aceita.
        other = camdoc.add_setup(self.doc, self.job, model=self.setup.Model, stock=(64.0, 44.0, 12.0),
                                 stock_type="Box")
        self.assertFalse(camdoc._can_reorder_drop(other, op1))


if __name__ == "__main__":
    unittest.main()
