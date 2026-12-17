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
from fcam import simulation  # noqa: E402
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
