"""Cabeçalho do programa: lista de ferramentas e tempos, configurável por perfil de pós."""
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
from fcam import post_header as ph  # noqa: E402
from fcam import post_profiles as pp  # noqa: E402
from fcam import toolpath as tpv  # noqa: E402
from fcam.library import ToolCatalog  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_toolpath import top_edges  # noqa: E402


class PostHeaderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.doc = App.newDocument("FcamPostHeaderTest")
        self.catalog = ToolCatalog(user_path=Path(self.tmp.name) / "user.fctools")
        self.box = self.doc.addObject("Part::Feature", "Bloco")
        self.box.Shape = Part.makeBox(60.0, 40.0, 10.0)
        self.doc.recompute()
        self.job = camdoc.create_job(self.doc)
        self.setup = camdoc.add_setup(self.doc, self.job, model=self.box, stock=(64.0, 44.0, 12.0), stock_type="Box")
        t1 = dict(self.catalog.all_tools()[1], id="h-10", name="Fresa topo 10", number=3, diameter=10.0,
                  corner_radius=0.5)
        t2 = dict(self.catalog.all_tools()[1], id="h-6", name="Fresa topo 6", number=7, diameter=6.0,
                  corner_radius=0.0)
        self.t1 = camdoc.add_tool(self.doc, t1, self.job, setup=self.setup)
        self.t2 = camdoc.add_tool(self.doc, t2, self.job, setup=self.setup)
        self.ops = [self._op(self.t1, "Contorno A"), self._op(self.t2, "Contorno B"), self._op(self.t1, "Contorno C")]

    def tearDown(self):
        if self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)
        self.tmp.cleanup()

    def _op(self, tool, label):
        params = opp.default_parameters(tool.Proxy.get_tool_data(tool), tpv.stock_context_for_setup(self.setup))
        params["geometry"]["side"] = "outside"
        op = camdoc.add_operation(self.doc, "mill_contour_2d", job=self.job, setup=self.setup, tool=tool,
                                  parameters=params, label=label)
        op.Proxy.set_geometry(op, {"contour": {"refs": [["Bloco", s] for s in top_edges(self.box.Shape, 10.0)]}})
        self.assertTrue(tpv.generate_operation(op)["ok"])
        return op

    def test_default_header_in_program(self):
        text = post.fanuc_program(self.ops, job=self.job)
        lines = text.splitlines()
        i_unit = next(i for i, ln in enumerate(lines) if ln.startswith("G21 "))
        self.assertEqual(lines[i_unit + 1], "(FERRAMENTAS)")
        # Ferramentas únicas, ordenadas pelo número: T3 (usada 2x) e T7.
        self.assertTrue(lines[i_unit + 2].startswith("(T3 D10 R0.5 "), lines[i_unit + 2])
        self.assertIn("Fresa topo 10)", lines[i_unit + 2])
        self.assertTrue(lines[i_unit + 3].startswith("(T7 D6 "), lines[i_unit + 3])
        self.assertEqual(text.count("(T3 D10"), 1)
        self.assertIn("(TEMPOS ESTIMADOS)", text)
        self.assertIn("(Contorno B T7 ", text)
        self.assertRegex(text, r"\(TEMPO TOTAL ESTIMADO \d+m\d\ds\)")
        # Operação isolada também leva o cabeçalho (só a ferramenta dela).
        single = post.fanuc_gcode(self.ops[1])
        self.assertIn("(T7 D6", single)
        self.assertNotIn("(T3 D10", single)

    def test_options_control_the_block(self):
        opts = dict(pp.OPTION_DEFAULTS)
        opts.update({"header_tool_fields": ["number", "diameter", "offsets"], "header_time_mode": "total",
                     "header_comment_style": "semicolon", "header_uppercase": True, "header_comment_max": 11})
        lines = ph.header_lines(self.ops, opts)
        self.assertEqual(lines[0], "; FERRAMENTAS")
        self.assertEqual(lines[1], "; T3 D10 H3 D")          # cortado em 11 caracteres
        self.assertFalse(any("TEMPOS ESTIMADOS" in ln for ln in lines))
        self.assertTrue(lines[-1].startswith("; TEMPO TOTAL"))
        opts.update({"header_tools": False, "header_times": False})
        self.assertEqual(ph.header_lines(self.ops, opts), [])
        # Acentos e parênteses viram ASCII seguro para o comando.
        self.assertEqual(ph.wrap_comment("Peça (teste)", {}), "(Peca [teste])")
        self.assertEqual(ph.format_duration(3725), "1h02m05s")
        self.assertEqual(ph.format_duration(65), "1m05s")

    def test_heidenhain_header(self):
        self.setup.PostProcessor = "heidenhain_klartext"
        text = post.fanuc_program(self.ops, job=self.job)
        self.assertIn("; FERRAMENTAS", text)
        self.assertIn("; T3 D10", text)
        self.assertNotIn("(FERRAMENTAS)", text)


if __name__ == "__main__":
    unittest.main()
