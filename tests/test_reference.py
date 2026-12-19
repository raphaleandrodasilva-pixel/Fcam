"""Testes de referência: geometrias conhecidas com valores numéricos esperados.

Cada caso confere a trajetória gerada contra a geometria (distância exata ao
perfil, ilha preservada, limites do canal, colisão de haste) em vez de apenas
"gerou sem erro". Furação e rosca já têm valores conferidos em test_toolpath
(Z final dos ciclos) e test_lathe (passo/altura ISO, G76).
"""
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
from fcam import operation_params as opp  # noqa: E402
from fcam import toolpath as tpv  # noqa: E402
from fcam.library import ToolCatalog  # noqa: E402
from fcam.sim import pathcheck as simcheck  # noqa: E402

import test_lathe  # noqa: E402
from test_lathe import lathe_tool_data  # noqa: E402
from test_toolpath import top_edges  # noqa: E402

TOL = 1e-3


def rect_dist(x, y, xmin, xmax, ymin, ymax):
    """Distância de um ponto à borda de um retângulo (positiva dentro e fora)."""
    dx = max(xmin - x, 0.0, x - xmax)
    dy = max(ymin - y, 0.0, y - ymax)
    if dx > 0.0 or dy > 0.0:
        return math.hypot(dx, dy)
    return min(x - xmin, xmax - x, y - ymin, ymax - y)


def inside_rect(x, y, xmin, xmax, ymin, ymax):
    return xmin < x < xmax and ymin < y < ymax


def xy_samples(moves, step=0.5):
    """Pontos XY ao longo dos movimentos de corte (retas e arcos discretizados)."""
    pts = []
    prev = None
    for mv in moves:
        t = mv.get("type")
        if prev is not None and t in ("cut", "ramp", "plunge", "lead_in", "lead_out", "arc_cw", "arc_ccw"):
            x0, y0 = float(prev["x"]), float(prev["y"])
            x1, y1 = float(mv["x"]), float(mv["y"])
            if t in ("arc_cw", "arc_ccw") and ("i" in mv or "j" in mv):
                cx, cy = x0 + float(mv.get("i", 0.0)), y0 + float(mv.get("j", 0.0))
                r = math.hypot(x0 - cx, y0 - cy)
                a0 = math.atan2(y0 - cy, x0 - cx)
                a1 = math.atan2(y1 - cy, x1 - cx)
                sweep = a1 - a0
                if t == "arc_ccw" and sweep <= 0.0:
                    sweep += 2.0 * math.pi
                if t == "arc_cw" and sweep >= 0.0:
                    sweep -= 2.0 * math.pi
                n = max(2, int(abs(sweep) * r / step) + 1)
                for k in range(n + 1):
                    a = a0 + sweep * k / n
                    pts.append((cx + r * math.cos(a), cy + r * math.sin(a), float(mv["z"])))
            else:
                n = max(1, int(math.hypot(x1 - x0, y1 - y0) / step) + 1)
                for k in range(n + 1):
                    f = k / n
                    pts.append((x0 + (x1 - x0) * f, y0 + (y1 - y0) * f, float(mv["z"])))
        prev = mv
    return pts


class MillReferenceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.doc = App.newDocument("FcamReferenceTest")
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

    def tearDown(self):
        if self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)
        self.tmp.cleanup()

    def _tool(self, diameter, number, **extra):
        data = dict(self.catalog.all_tools()[1])
        data.update({"id": f"ref-{number}", "name": f"Ref Ø{diameter}", "number": number,
                     "diameter": diameter, "corner_radius": 0.0})
        data.update(extra)
        return camdoc.add_tool(self.doc, data, self.job, setup=self.setup)

    def _params(self, tool):
        return opp.default_parameters(tool.Proxy.get_tool_data(tool), tpv.stock_context_for_setup(self.setup))

    def _contour(self, tool, **groups):
        params = self._params(tool)
        params["geometry"]["side"] = "outside"
        params["passes"].update({"multiple_depths": False, "stock_to_leave_radial": 0.0,
                                 "stock_to_leave_axial": 0.0})
        params["linking"].update({"lead_in_type": "none", "lead_out_type": "none", "ramp_type": "none"})
        for group, values in groups.items():
            params[group].update(values)
        op = camdoc.add_operation(self.doc, "mill_contour_2d", job=self.job, setup=self.setup, tool=tool,
                                  parameters=params)
        refs = [["Bloco", sub] for sub in top_edges(self.box.Shape, self.box.Shape.BoundBox.ZMax)]
        op.Proxy.set_geometry(op, {"contour": {"refs": refs}})
        return op

    # ------------------------------------------------------------------ contorno externo
    def test_external_contour_offset_equals_radius_and_closed_loop(self):
        tool = self._tool(10.0, 31)
        op = self._contour(tool)
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        self.assertTrue(res["validation"]["ok"], res["validation"])
        self.assertFalse(res["validation"]["errors"])
        moves = res["moves"]
        cuts = [m for m in moves if m["type"] in ("cut", "arc_cw", "arc_ccw")]
        self.assertTrue(cuts)
        # Bloco 60x40 no WCS: x ±30, y ±20. Centro da ferramenta Ø10 a exatamente 5 mm.
        for x, y, _z in xy_samples(moves):
            if not any(abs(_z - m["z"]) < 1e-6 for m in cuts):
                continue
            d = rect_dist(x, y, -30.0, 30.0, -20.0, 20.0)
            self.assertFalse(inside_rect(x, y, -30.0, 30.0, -20.0, 20.0), (x, y))
            self.assertGreaterEqual(d, 5.0 - TOL, (x, y))
            if abs(x) <= 30.0 or abs(y) <= 20.0:
                # Nos lados o centro fica exatamente a um raio da parede.
                self.assertAlmostEqual(d, 5.0, delta=TOL, msg=(x, y))
        # Cantos externos vivos (junção por interseção): quina do offset em (±35, ±25).
        corners = {(round(m["x"], 3), round(m["y"], 3)) for m in cuts}
        for c in ((35.0, 25.0), (-35.0, 25.0), (-35.0, -25.0), (35.0, -25.0)):
            self.assertIn(c, corners)
        self.assertAlmostEqual(max(abs(m["x"]) for m in cuts), 35.0, places=3)
        self.assertAlmostEqual(max(abs(m["y"]) for m in cuts), 25.0, places=3)
        # Laço fechado: fim coincide com o início marcado.
        starts = [m for m in moves if "loop_start" in m]
        ends = [m for m in moves if m.get("loop_end")]
        self.assertTrue(starts)
        self.assertEqual(len(starts), len(ends))
        sx, sy = starts[0]["loop_start"]
        self.assertLessEqual(math.hypot(ends[0]["x"] - sx, ends[0]["y"] - sy), 1e-3)
        # Perímetro do offset com cantos vivos: 2*(70+50) = 240 (+ descida/subida).
        expected = 2.0 * (70.0 + 50.0)
        self.assertAlmostEqual(tpv.operation_toolpath(op)["cut_length"], expected, delta=12.0)

    def test_external_contour_radial_stock_shifts_offset(self):
        tool = self._tool(10.0, 32)
        res = tpv.generate_operation(self._contour(tool, passes={"stock_to_leave_radial": 0.3}))
        self.assertTrue(res["ok"], res.get("error"))
        cuts = [m for m in res["moves"] if m["type"] == "cut"]
        xs = {round(abs(m["x"]), 3) for m in cuts}
        ys = {round(abs(m["y"]), 3) for m in cuts}
        self.assertEqual(max(xs), 35.3)
        self.assertEqual(max(ys), 25.3)
        for m in cuts:
            self.assertGreaterEqual(rect_dist(m["x"], m["y"], -30.0, 30.0, -20.0, 20.0), 5.3 - TOL, m)

    # ------------------------------------------------------------------ cavidade com ilha
    def test_pocket_island_untouched_and_floor_cleared(self):
        base = Part.makeBox(60.0, 40.0, 10.0)
        shape = base.cut(Part.makeBox(40.0, 20.0, 5.0, App.Vector(10.0, 10.0, 5.0)))
        shape = shape.fuse(Part.makeBox(8.0, 6.0, 5.0, App.Vector(26.0, 17.0, 5.0)))
        self.box.Shape = shape.removeSplitter()
        self.doc.recompute()
        floor = None
        for i, face in enumerate(self.box.Shape.Faces):
            if (abs(face.CenterOfMass.z - 5.0) < 1e-6 and abs(face.normalAt(0, 0).z - 1.0) < 1e-6
                    and len(face.Wires) >= 2):
                floor = ["Bloco", f"Face{i + 1}"]
        self.assertIsNotNone(floor)
        tool = self._tool(6.0, 33)
        params = self._params(tool)
        params["passes"].update({"multiple_depths": True, "max_stepdown": 2.5, "stepover": 3.0,
                                 "stock_to_leave_radial": 0.0, "stock_to_leave_axial": 0.0})
        op = camdoc.add_operation(self.doc, "mill_pocket_2d", job=self.job, setup=self.setup, tool=tool,
                                  parameters=params)
        op.Proxy.set_geometry(op, {"contour": {"refs": [floor]}})
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        self.assertTrue(res["validation"]["ok"], res["validation"])
        self.assertGreaterEqual(res["islands"], 1)
        # Fundo da cavidade: modelo z=5 => WCS 5 - 11 = -6.
        self.assertAlmostEqual(res["levels"][-1], -6.0, places=3)
        pts = xy_samples(res["moves"], step=0.25)
        cut_pts = [p for p in pts if p[2] < -1.0 + 1e-6]
        self.assertTrue(cut_pts)
        for x, y, _z in cut_pts:
            # Parede 40x20 (WCS ±20, ±10): centro >= 3 mm dentro.
            self.assertTrue(inside_rect(x, y, -20.0, 20.0, -10.0, 10.0), (x, y))
            self.assertGreaterEqual(rect_dist(x, y, -20.0, 20.0, -10.0, 10.0), 3.0 - TOL, (x, y))
            # Ilha 8x6 (WCS ±4, ±3) intacta: centro >= 3 mm fora dela.
            self.assertFalse(inside_rect(x, y, -4.0, 4.0, -3.0, 3.0), (x, y))
            self.assertGreaterEqual(rect_dist(x, y, -4.0, 4.0, -3.0, 3.0), 3.0 - TOL, (x, y))
        # Fundo limpo: todo ponto alcançável (a >= 3 mm das paredes e da ilha) fica a
        # menos de um raio de algum ponto de corte no último nível.
        bottom = [(x, y) for x, y, z in cut_pts if abs(z + 6.0) < 1e-3]
        self.assertTrue(bottom)
        gy = -6.9
        while gy <= 6.9:
            gx = -16.9
            while gx <= 16.9:
                if rect_dist(gx, gy, -4.0, 4.0, -3.0, 3.0) >= 3.2 and not inside_rect(gx, gy, -4.0, 4.0, -3.0, 3.0):
                    near = min(math.hypot(gx - x, gy - y) for x, y in bottom)
                    self.assertLess(near, 3.0, (gx, gy))
                gx += 1.3
            gy += 1.3

    # ------------------------------------------------------------------ colisão de haste
    def test_short_flute_on_tall_wall_detects_shank(self):
        # Bloco 60x40x30, ferramenta Ø10 com 8 mm de corte e haste Ø12: contornar 20 mm
        # de altura encosta a haste na parede; com 40 mm de corte não há colisão.
        self.box.Shape = Part.makeBox(60.0, 40.0, 30.0)
        self.doc.recompute()
        self.setup.StockMode = "RelativeBox"

        def scan(flute):
            tool = self._tool(10.0, 34 if flute < 20 else 35, flute_length=flute, shank_diameter=12.0,
                              overall_length=80.0)
            op = self._contour(tool)
            params = op.Proxy.get_parameters(op)
            params["passes"]["multiple_depths"] = True
            params["passes"]["max_stepdown"] = 5.0
            params["heights"]["bottom"] = {"from": "model_top", "offset": -20.0}
            op.Proxy.set_parameters(op, params)
            res = tpv.generate_operation(op)
            self.assertTrue(res["ok"], res.get("error"))
            data = tpv.operation_toolpath(op)
            ox, oy, oz = data["origin"]
            points = []
            for i, m in enumerate(data["moves"]):
                if m["type"] not in ("cut", "plunge", "ramp"):
                    continue
                g = (m["x"] + ox, m["y"] + oy, m["z"] + oz)
                points.append({"index": len(points), "move": i, "type": m["type"], "global": g,
                               "x": m["x"], "y": m["y"], "z": m["z"]})
            tdata = tool.Proxy.get_tool_data(tool)
            holder = {"diameter": 0.0, "length": 0.0, "gauge_length": 0.0}
            ctx = {"tool": tdata, "family": "milling", "part_shape": self.box.Shape, "holder": holder}
            scanner = simcheck.PathCollisionScanner(points, lambda i: ctx, part_shape=self.box.Shape,
                                                    stride=1)
            return scanner.scan()

        short = scan(8.0)
        self.assertIn("shank", [it["kind"] for it in short], short[:3])
        self.assertFalse([it for it in short if it["kind"] == "cut"], short[:3])
        long_ = scan(40.0)
        self.assertFalse([it for it in long_ if it["kind"] in ("shank", "cut")], long_[:3])


class LatheReferenceTest(unittest.TestCase):
    # Reaproveita o eixo escalonado do test_lathe sem herdar (e repetir) os testes dele.
    setUp = test_lathe.LatheBaseTest.setUp
    tearDown = test_lathe.LatheBaseTest.tearDown
    _op = test_lathe.LatheBaseTest._op

    def test_groove_stays_inside_limits(self):
        # Canal no Ø40 centrado em Z-10, largura 9, profundidade 4, ferramenta de 3 mm:
        # centros da ferramenta em Z ∈ [-13, -7], raio final 20 - 4 = 16.
        groove = camdoc.add_tool(self.doc, lathe_tool_data("lathe_groove_tool", 7, nose=0.0, width=3.0),
                                 self.job, setup=self.setup)
        op = self._op("lathe_groove", tool=groove, passes={
            "lathe_groove_z": -10.0, "lathe_groove_width": 9.0, "lathe_groove_depth": 4.0,
            "lathe_groove_overlap": 0.25, "lathe_groove_peck_depth": 0.0, "lathe_groove_finish": True,
        }, linking={"lead_in_type": "none", "lead_out_type": "none"})
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        inside = [m for m in res["moves"] if m["type"] in ("cut", "plunge", "lead_out") and m["x"] < 20.0 + TOL]
        self.assertTrue(inside)
        for m in inside:
            self.assertGreaterEqual(m["z"], -13.0 - TOL, m)
            self.assertLessEqual(m["z"], -7.0 + TOL, m)
            self.assertGreaterEqual(m["x"], 16.0 - TOL, m)
        zs = [m["z"] for m in inside]
        self.assertAlmostEqual(min(zs), -13.0, places=3)
        self.assertAlmostEqual(max(zs), -7.0, places=3)
        self.assertAlmostEqual(min(m["x"] for m in inside), 16.0, places=3)


if __name__ == "__main__":
    unittest.main()
