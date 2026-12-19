"""Cadastro de máquinas CNC e checagens no pós."""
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
from fcam import machines  # noqa: E402
from fcam import operation_params as opp  # noqa: E402
from fcam import post  # noqa: E402
from fcam import post_validation as pv  # noqa: E402
from fcam import toolpath as tpv  # noqa: E402
from fcam.library import ToolCatalog  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_toolpath import top_edges  # noqa: E402

VMC = {
    "name": "VMC 850", "type": "mill", "axes": 3,
    "travel": {"X": [-400, 400], "Y": [-250, 250], "Z": [-500, 100]},
    "max_rpm": 8000, "max_feed": 10000, "rapid_feed": 24000,
    "tool_changer": {"type": "magazine", "capacity": 20, "change_time": 4.5},
    "wcs": ["G54", "G55"], "post_profile": "fanuc",
    "safety": {"max_tool_length": 200, "max_tool_diameter": 63},
}


class MachineRegistryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "machines.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_normalize_save_load_find(self):
        m = machines.normalize_machine(VMC)
        self.assertEqual(m["id"], "vmc_850")
        self.assertEqual(m["travel"]["X"], [-400.0, 400.0])
        self.assertEqual(m["tool_changer"]["capacity"], 20)
        self.assertEqual(machines.validate_machine(m), [])
        lathe = machines.normalize_machine({"name": "Torno T1", "type": "lathe"})
        self.assertEqual(lathe["tool_changer"]["type"], "turret")
        machines.save_machines([m, lathe], path=self.path)
        items = machines.load_machines(path=self.path)
        self.assertEqual([i["id"] for i in items], ["vmc_850", "torno_t1"])
        self.assertEqual(machines.find_machine("vmc 850", items)["id"], "vmc_850")
        self.assertEqual(machines.find_machine("TORNO_T1", items)["name"], "Torno T1")
        self.assertIsNone(machines.find_machine("Outra", items))

    def test_validation_errors(self):
        bad = dict(VMC, name="", travel={"X": [10, -10]}, wcs=["G54", "H1"], post_profile="nao_existe")
        errs = machines.validate_machine(bad)
        joined = " ".join(errs)
        self.assertIn("nome", joined)
        self.assertIn("eixo X", joined)
        self.assertIn("H1", joined)
        self.assertIn("nao_existe", joined)
        with self.assertRaises(machines.MachineError):
            machines.save_machines([bad], path=self.path)
        with self.assertRaises(machines.MachineError):
            machines.save_machines([VMC, VMC], path=self.path)   # id repetido

    def test_check_operation(self):
        tool = {"number": 25, "diameter": 80.0, "overall_length": 250.0}
        errs, warns = machines.check_operation(VMC, family="milling", rpm=12000, feed=15000,
                                               tool=tool, wcs="G56")
        joined = " ".join(errs)
        for word in ("12000 rpm", "T25", "250 mm", "Ø80", "G56"):
            self.assertIn(word, joined)
        self.assertTrue(warns and "15000" in warns[0])
        errs2, _ = machines.check_operation(VMC, family="turning")
        self.assertIn("torno", errs2[0].lower())
        self.assertEqual(machines.check_operation(None, family="milling"), ([], []))
        self.assertEqual(machines.travel_limits(VMC)["Z"], (-500.0, 100.0))
        self.assertNotIn("X", machines.travel_limits({"name": "x"}))   # [0,0] = sem limite


class MachinePostTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.doc = App.newDocument("FcamMachineTest")
        self.catalog = ToolCatalog(user_path=Path(self.tmp.name) / "user.fctools")
        self.box = self.doc.addObject("Part::Feature", "Bloco")
        self.box.Shape = Part.makeBox(60.0, 40.0, 10.0)
        self.doc.recompute()
        self.job = camdoc.create_job(self.doc)
        self.setup = camdoc.add_setup(self.doc, self.job, model=self.box, stock=(64.0, 44.0, 12.0), stock_type="Box")
        self.tool = camdoc.add_tool(self.doc, self.catalog.all_tools()[1], self.job, setup=self.setup)
        self._saved_cache = machines._CACHE

    def tearDown(self):
        machines._CACHE = self._saved_cache
        if self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)
        self.tmp.cleanup()

    def _op(self):
        params = opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool),
                                        tpv.stock_context_for_setup(self.setup))
        params["geometry"]["side"] = "outside"
        op = camdoc.add_operation(self.doc, "mill_contour_2d", job=self.job, setup=self.setup, tool=self.tool,
                                  parameters=params)
        op.Proxy.set_geometry(op, {"contour": {"refs": [["Bloco", s] for s in top_edges(self.box.Shape, 10.0)]}})
        self.assertTrue(tpv.generate_operation(op)["ok"])
        return op

    def test_post_uses_registered_machine(self):
        # Cache em memória no lugar do arquivo do usuário (não toca a configuração real).
        small = dict(VMC, name="Mini", travel={"X": [-20, 20], "Y": [-250, 250], "Z": [-500, 100]})
        machines._CACHE = [machines.normalize_machine(VMC), machines.normalize_machine(small)]
        op = self._op()
        self.setup.Machine = "VMC 850"
        self.assertIn("G", post.fanuc_gcode(op))
        self.assertEqual(pv.axis_limits(self.setup)["X"], (-400.0, 400.0))
        # Curso X de ±20 mm: o contorno (±35 mm) sai do curso.
        self.setup.Machine = "Mini"
        with self.assertRaises(post.PostError) as cm:
            post.fanuc_gcode(op)
        self.assertIn("fora do limite", str(cm.exception))
        # Rotação acima do máximo da máquina bloqueia o pós.
        self.setup.Machine = "VMC 850"
        params = op.Proxy.get_parameters(op)
        params["cutting"]["speed_mode"] = "rpm"
        params["cutting"]["rpm"] = 9000
        op.Proxy.set_parameters(op, params)
        self.assertTrue(tpv.generate_operation(op)["ok"])
        with self.assertRaises(post.PostError) as cm:
            post.fanuc_gcode(op)
        self.assertIn("9000 rpm", str(cm.exception))
        # Texto livre que não é máquina cadastrada continua aceito.
        self.setup.Machine = "Centro de usinagem qualquer"
        self.assertIn("G", post.fanuc_gcode(op))


if __name__ == "__main__":
    unittest.main()
