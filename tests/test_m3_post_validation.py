import json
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
from fcam import post_validation as pv  # noqa: E402
from fcam import toolpath as tpv  # noqa: E402
from fcam.sim import path as simpath  # noqa: E402


def _tool(dia=10.0):
    t = models.empty_tool("flat_end_mill")
    t.update({
        "name": "Fresa M3", "number": 1, "diameter": dia, "flute_length": 30.0,
        "overall_length": 80.0, "shank_diameter": dia, "flutes": 2,
        "cutting_data": [{"material": "aluminium_6061", "rpm": 6000,
                          "feed_per_tooth": 0.05, "stepdown": 2.0, "stepover": 4.0,
                          "coolant": "flood"}],
    })
    return models.normalize_tool(t)


class M3BaseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.doc = App.newDocument("FcamM3")
        self.box = self.doc.addObject("Part::Feature", "Bloco")
        self.box.Shape = Part.makeBox(60.0, 40.0, 10.0)
        self.doc.recompute()
        self.job = camdoc.create_job(self.doc)
        self.setup = camdoc.add_setup(self.doc, self.job, model=self.box, stock=(64.0, 44.0, 12.0))
        self.setup.StockMode = "RelativeBox"
        self.setup.StockSideOffset = 2.0
        self.setup.StockTopOffset = 1.0
        self.setup.StockBottomOffset = 1.0
        self.doc.recompute()
        self.tool = camdoc.add_tool(self.doc, _tool(), self.job, setup=self.setup)
        refs = []
        for i, edge in enumerate(self.box.Shape.Edges):
            zs = [v.Point.z for v in edge.Vertexes]
            if zs and all(abs(z - 10.0) < 1e-6 for z in zs):
                refs.append(["Bloco", f"Edge{i + 1}"])
        params = opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool),
                                        tpv.stock_context_for_setup(self.setup))
        self.op = camdoc.add_operation(self.doc, "mill_contour_2d", job=self.job,
                                       setup=self.setup, tool=self.tool, parameters=params,
                                       label="Pós M3")
        self.op.Proxy.set_geometry(self.op, {"contour": {"refs": refs}})
        self.assertTrue(tpv.generate_operation(self.op)["ok"])

    def tearDown(self):
        if self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)
        self.tmp.cleanup()

    def _set_moves(self, moves, *, status="Gerada"):
        data = tpv.operation_toolpath(self.op)
        data = dict(data)
        data["moves"] = moves
        data["origin"] = [30.0, 20.0, 11.0]
        self.op.ToolpathJson = json.dumps(data)
        self.op.Status = status
        return data


def _arc(cx, cy, r, a0_deg, a1_deg, *, cw=False, plane="G17", z=0.0, start=None):
    """Cria um movimento de arco válido a partir de um centro/raio/ângulos."""
    a0 = math.radians(a0_deg); a1 = math.radians(a1_deg)
    x0, y0 = cx + r * math.cos(a0), cy + r * math.sin(a0)
    if start is not None:
        x0, y0 = float(start[0]), float(start[1])
    x1, y1 = cx + r * math.cos(a1), cy + r * math.sin(a1)
    mv = {"type": "arc_cw" if cw else "arc_ccw", "x": round(x1, 4), "y": round(y1, 4),
          "z": z, "i": round(cx - x0, 4), "j": round(cy - y0, 4), "plane": plane}
    return mv


class M3CapabilitiesTest(M3BaseTest):
    def test_each_post_declares_capabilities(self):
        required = ("id", "units", "decimal_precision", "arc_format", "planes", "cycles",
                    "return_planes", "axis_limits", "start", "end")
        for family in ("milling", "turning", "wire"):
            caps = pv.capabilities_for(family)
            for key in required:
                self.assertIn(key, caps, (family, key))
            self.assertEqual(set(caps["units"]), {"mm", "in"})
            self.assertIsInstance(caps["decimal_precision"], int)
            self.assertTrue(caps["planes"])
        self.assertEqual(set(pv.CAPABILITIES["milling"]["planes"]), {"G17", "G18", "G19"})
        self.assertEqual(pv.CAPABILITIES["turning"]["planes"], ("G18",))
        self.assertIn("G76", pv.CAPABILITIES["turning"]["cycles"])

    def test_invalid_tool_and_unsupported_move_block_emission(self):
        with self.assertRaises(pv.PostValidationError):
            pv.validate_tool(self.op, "milling", {"name": "", "type": "flat_end_mill"})
        # Tipo de movimento desconhecido não cai em G01 silencioso.
        self._set_moves([{"type": "bogus", "x": 0.0, "y": 0.0, "z": 0.0}])
        with self.assertRaises(post.PostError) as ctx:
            post.fanuc_gcode(self.op)
        self.assertIn("não suportado", str(ctx.exception).lower())

    def test_unsupported_cycle_and_return_plane_block(self):
        class Dummy:
            Kind = "mill_drill"
        data = {"cycle": "cycle_inventado", "kind": "mill_drill", "hole_list": []}
        params = {"passes": {"drill_cycle": "cycle_inventado", "drill_return_plane": "G99"}}
        with self.assertRaises(pv.PostValidationError) as ctx:
            pv.validate_cycles(Dummy(), data, params, "milling")
        self.assertIn("ciclo", str(ctx.exception).lower())
        data2 = {"cycle": "drill", "kind": "mill_drill", "hole_list": []}
        params2 = {"passes": {"drill_cycle": "drill", "drill_return_plane": "G98"}}
        pv.validate_cycles(Dummy(), data2, params2, "milling")  # G98 suportado

    def test_axis_limits_configured_block_out_of_range_and_bad_json(self):
        self.setup.AxisLimitsJson = json.dumps({"X": [-10.0, 10.0], "Y": [-10.0, 10.0]})
        with self.assertRaises(post.PostError) as ctx:
            post.fanuc_gcode(self.op)
        self.assertIn("limite", str(ctx.exception).lower())
        self.setup.AxisLimitsJson = json.dumps({"X": [-500.0, 500.0], "Y": [-500.0, 500.0],
                                                "Z": [-500.0, 500.0]})
        text = post.fanuc_gcode(self.op)
        self.assertIn("G21", text)
        self.setup.AxisLimitsJson = "{invalido"
        with self.assertRaises(post.PostError) as ctx2:
            post.fanuc_gcode(self.op)
        self.assertIn("axislimitsjson", str(ctx2.exception).lower())


class M3ArcTest(M3BaseTest):
    def test_arcs_quadrants_negative_near_180_360_and_three_planes_emit(self):
        moves = [
            {"type": "cut", "x": 10.0, "y": 0.0, "z": 0.0},
            # G17: quatro quadrantes com coordenadas negativas.
            {"type": "arc_ccw", "x": 0.0, "y": 10.0, "z": 0.0, "i": -10.0, "j": 0.0},
            {"type": "arc_ccw", "x": -10.0, "y": 0.0, "z": 0.0, "i": 0.0, "j": -10.0},
            {"type": "arc_ccw", "x": 0.0, "y": -10.0, "z": 0.0, "i": 10.0, "j": 0.0},
            {"type": "arc_cw", "x": 10.0, "y": 0.0, "z": 0.0, "i": 0.0, "j": 10.0},
            # Perto de 180°: centro (5,0), início (10,0), fim em 179,9°.
            {"type": "arc_ccw", "x": round(5.0 - 5.0 * math.cos(math.radians(0.1)), 4),
             "y": round(5.0 * math.sin(math.radians(0.1)), 4), "z": 0.0,
             "i": -5.0, "j": 0.0},
        ]
        cx, cy = moves[-1]["x"], moves[-1]["y"]
        # Círculo completo (start=end) com centro a 5 mm.
        moves.append({"type": "arc_ccw", "x": cx, "y": cy, "z": 0.0, "i": 5.0, "j": 0.0})
        # G18 (X/Z): centro a 5 mm em X, arco de 90° mantendo K=0.
        moves.append({"type": "arc_ccw", "x": round(cx - 5.0, 4), "y": cy, "z": 5.0,
                      "plane": "G18", "i": -5.0, "k": 0.0})
        cx2 = moves[-1]["x"]
        # G19 (Y/Z): centro a 5 mm em Y, arco de 90° com J=-5, K=0.
        moves.append({"type": "arc_ccw", "x": cx2, "y": round(cy - 5.0, 4), "z": 10.0,
                      "plane": "G19", "j": -5.0, "k": 0.0})
        self._set_moves(moves)
        text = post.fanuc_gcode(self.op)
        self.assertIn("G02", text)
        self.assertIn("G03", text)
        self.assertIn("I", text)
        self.assertIn("J", text)
        self.assertIn("G18 G03", text)
        self.assertIn("G19 G03", text)
        self.assertIn("K", text)
        # Interpolador: arco G18 (X/Z) com K=0 mantém o plano correto.
        prev = {"type": "rapid", "x": 10.0, "y": 0.0, "z": 0.0}
        arc = {"type": "arc_ccw", "x": -10.0, "y": 0.0, "z": 0.0,
               "i": -10.0, "k": 0.0, "plane": "G18"}
        mid = simpath.point_on_move(arc, prev, 0.5, (0.0, 0.0, 0.0))
        self.assertAlmostEqual(mid[0], 0.0, places=4)
        self.assertAlmostEqual(mid[1], 0.0, places=4)
        self.assertAlmostEqual(mid[2], 10.0, places=4)
        # Sem metadado de plano, i/k identifica arco do torno (G18) mesmo K=0.
        lathe_arc = {"type": "arc_ccw", "x": -10.0, "y": 0.0, "z": 0.0,
                     "i": -10.0, "k": 0.0}
        mid2 = simpath.point_on_move(lathe_arc, prev, 0.5, (0.0, 0.0, 0.0))
        self.assertAlmostEqual(mid2[2], 10.0, places=4)

    def test_degenerate_and_mismatched_arcs_raise_clear_error(self):
        bad_radius = [
            {"type": "cut", "x": 0.0, "y": 0.0, "z": 0.0},
            {"type": "arc_ccw", "x": 5.0, "y": 0.0, "z": 0.0, "i": -10.0, "j": 0.0},
        ]
        with self.assertRaises(pv.PostValidationError) as ctx:
            pv.validate_arcs(bad_radius, "milling", tolerance=0.01)
        self.assertIn("raio", str(ctx.exception).lower())
        zero_radius = [
            {"type": "cut", "x": 0.0, "y": 0.0, "z": 0.0},
            {"type": "arc_ccw", "x": 1.0, "y": 0.0, "z": 0.0, "i": 0.0, "j": 0.0},
        ]
        with self.assertRaises(pv.PostValidationError) as ctx2:
            pv.validate_arcs(zero_radius, "milling", tolerance=0.01)
        self.assertIn("raio nulo", str(ctx2.exception).lower())
        # Post bloqueia arco inválido no documento.
        self._set_moves(bad_radius)
        with self.assertRaises(post.PostError) as ctx3:
            post.fanuc_gcode(self.op)
        self.assertIn("arco", str(ctx3.exception).lower())
        # Plano G19 não suportado no fio: erro claro (sem G-code duvidoso).
        wire_arc = [
            {"type": "cut", "x": 0.0, "y": 0.0, "z": 0.0},
            {"type": "arc_ccw", "x": 0.0, "y": 0.0, "z": 0.0, "plane": "G19",
             "j": 5.0, "k": 5.0},
        ]
        with self.assertRaises(pv.PostValidationError) as ctx4:
            pv.validate_arcs(wire_arc, "wire", tolerance=0.01)
        self.assertIn("plano", str(ctx4.exception).lower())
        # Torno só declara G18; G17 não é aceito pelo pós de torneamento.
        with self.assertRaises(pv.PostValidationError) as ctx5:
            pv.validate_arcs(
                [{"type": "cut", "x": 0.0, "y": 0.0, "z": 0.0},
                 {"type": "arc_ccw", "x": 0.0, "y": 0.0, "z": 0.0, "plane": "G17",
                  "i": -5.0, "j": 0.0}], "turning", tolerance=0.01)
        self.assertIn("plano", str(ctx5.exception).lower())
