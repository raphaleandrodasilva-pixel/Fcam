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
from fcam import operation_params as opp  # noqa: E402
from fcam import toolpath as tpv  # noqa: E402
from fcam.library import ToolCatalog  # noqa: E402


def top_edges(shape, z):
    refs = []
    for i, edge in enumerate(shape.Edges):
        zs = [v.Point.z for v in edge.Vertexes]
        if zs and all(abs(q - z) < 1e-6 for q in zs):
            refs.append(f"Edge{i + 1}")
    return refs


def polyline_to_rect_distance(x: float, y: float, xmin: float, xmax: float, ymin: float, ymax: float) -> float:
    dx = max(xmin - x, 0.0, x - xmax)
    dy = max(ymin - y, 0.0, y - ymax)
    if dx > 0.0 or dy > 0.0:
        return math.hypot(dx, dy)
    return min(x - xmin, xmax - x, y - ymin, ymax - y)


def point_in_rect(x: float, y: float, xmin: float, xmax: float, ymin: float, ymax: float) -> bool:
    return xmin <= x <= xmax and ymin <= y <= ymax



def min_dist_to_segments(px: float, py: float, segments):
    best = float("inf")
    for (x1, y1), (x2, y2) in segments:
        dx, dy = x2 - x1, y2 - y1
        L2 = dx * dx + dy * dy
        if L2 <= 1e-18:
            t = 0.0
        else:
            t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / L2))
        qx, qy = x1 + t * dx, y1 + t * dy
        best = min(best, math.hypot(px - qx, py - qy))
    return best


def cut_segments(moves):
    segs = []
    prev = None
    for mv in moves:
        if prev is not None and mv.get("type") in ("cut", "ramp"):
            if abs(float(prev["z"]) - float(mv["z"])) < 1e-4:
                segs.append(((float(prev["x"]), float(prev["y"])), (float(mv["x"]), float(mv["y"]))))
        prev = mv
    return segs

class ToolpathTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.doc = App.newDocument("FcamToolpathTest")
        self.catalog = ToolCatalog(user_path=Path(self.tmp.name) / "user.fctools")
        self.box = self.doc.addObject("Part::Feature", "Bloco")
        self.box.Shape = Part.makeBox(60.0, 40.0, 10.0)
        self.doc.recompute()
        self.job = camdoc.create_job(self.doc)
        self.setup = camdoc.add_setup(
            self.doc, self.job, model=self.box, stock=(64.0, 44.0, 12.0),
            stock_type="Box",
        )
        self.setup.StockMode = "RelativeBox"
        self.setup.StockSideOffset = 2.0
        self.setup.StockTopOffset = 1.0
        self.setup.StockBottomOffset = 1.0
        self.tool = camdoc.add_tool(self.doc, self.catalog.all_tools()[1], self.job, setup=self.setup)
        self.refs = [["Bloco", sub] for sub in top_edges(self.box.Shape, 10.0)]
        self.assertEqual(len(self.refs), 4)

    def tearDown(self):
        if self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)
        self.tmp.cleanup()

    def _new_op(self, **overrides):
        params = opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool), tpv.stock_context_for_setup(self.setup))
        for group, values in overrides.items():
            if isinstance(values, dict):
                params[group].update(values)
            else:
                raise TypeError(group)
        op = camdoc.add_operation(self.doc, "mill_contour_2d", job=self.job, setup=self.setup, tool=self.tool, parameters=params)
        op.Proxy.set_geometry(op, {"contour": {"refs": self.refs}})
        return op

    def test_stock_context_and_heights(self):
        ctx = tpv.stock_context_for_setup(self.setup)
        self.assertEqual(ctx["stock_top"], 0.0)
        self.assertEqual(ctx["stock_bottom"], -12.0)
        self.assertEqual(ctx["model_top"], -1.0)
        self.assertEqual(ctx["model_bottom"], -11.0)
        self.assertEqual(ctx["center_x"], 30.0)
        self.assertEqual(ctx["center_y"], 20.0)
        # Zero do WCS em coordenadas globais: centro XY do modelo e topo do estoque = 10 + 1.
        self.assertEqual((ctx["origin_x"], ctx["origin_y"], ctx["origin_z"]), (30.0, 20.0, 11.0))
        params = opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool), ctx)
        self.assertEqual(params["heights"]["top"], {"from": "model_top", "offset": 0.0, "override": False})
        self.assertEqual(params["heights"]["bottom"], {"from": "model_bottom", "offset": 0.0, "override": False})
        levels = opp.resolved_heights(params, ctx)
        self.assertEqual((levels["top"], levels["bottom"]), (-1.0, -11.0))
        # WCS deslocado para o canto superior direito do estoque (32, 22, 0)
        self.setup.WCSOrigin = App.Vector(32.0, 22.0, 0.0)
        ctx2 = tpv.stock_context_for_setup(self.setup)
        self.assertEqual(ctx2["center_x"], 62.0)
        self.assertEqual(ctx2["center_y"], 42.0)
        self.assertEqual(ctx2["model_top"], -1.0)
        self.assertEqual((ctx2["origin_x"], ctx2["origin_y"], ctx2["origin_z"]), (62.0, 42.0, 11.0))

    def test_resolve_contour_and_offset(self):
        pts = tpv.resolve_contour(self.doc, self.refs)
        self.assertEqual(len(pts), 4)
        self.assertAlmostEqual(tpv._signed_area(pts), 2400.0, places=4)
        xs = sorted({round(p[0], 3) for p in pts})
        ys = sorted({round(p[1], 3) for p in pts})
        self.assertEqual(xs, [0.0, 60.0])
        self.assertEqual(ys, [0.0, 40.0])
        outer = tpv.offset_contour(pts, 5.0)
        self.assertAlmostEqual(abs(tpv._signed_area(outer)), 70.0 * 50.0, places=2)
        inner = tpv.offset_contour(pts, -5.0)
        self.assertAlmostEqual(abs(tpv._signed_area(inner)), 50.0 * 30.0, places=2)
        with self.assertRaises(tpv.ToolpathError):
            tpv.offset_contour(pts, -25.0)  # esvazia o contorno (60x40 -> -20x-10)
        with self.assertRaises(tpv.ToolpathError):
            tpv.resolve_contour(self.doc, [["Bloco", "Edge999"]])
        with self.assertRaises(tpv.ToolpathError):
            tpv.resolve_contour(self.doc, [["Bloco", "Vertex1"]])
        with self.assertRaises(tpv.ToolpathError):
            tpv.resolve_contour(self.doc, [])
        # Face do topo do bloco (z=10) também serve como contorno externo.
        top_face = None
        for i, face in enumerate(self.box.Shape.Faces):
            if abs(face.CenterOfMass.z - 10.0) < 1e-6 and abs(face.normalAt(0, 0).z - 1.0) < 1e-6:
                top_face = f"Face{i + 1}"
                break
        self.assertIsNotNone(top_face)
        face_pts = tpv.resolve_contour(self.doc, [["Bloco", top_face]])
        self.assertEqual(len(face_pts), 4)
        self.assertAlmostEqual(tpv._signed_area(face_pts), 2400.0, places=3)
        # Misturar face com arestas é recusado com mensagem clara.
        with self.assertRaises(tpv.ToolpathError):
            tpv.resolve_contour(self.doc, [["Bloco", top_face], self.refs[0]])
        # Um sketch fechado também pode ser o contorno.
        import Sketcher
        sk = self.doc.addObject("Sketcher::SketchObject", "ContornoSK")
        corners = [(0.0, 0.0), (30.0, 0.0), (30.0, 20.0), (0.0, 20.0)]
        for i in range(4):
            x1, y1 = corners[i]
            x2, y2 = corners[(i + 1) % 4]
            sk.addGeometry(Part.LineSegment(App.Vector(x1, y1, 0), App.Vector(x2, y2, 0)), False)
        self.doc.recompute()
        sketch_pts = tpv.resolve_contour(self.doc, [[sk.Name, "Sketch"]])
        self.assertEqual(len(sketch_pts), 4)
        self.assertAlmostEqual(tpv._signed_area(sketch_pts), 600.0, places=3)
        # Também aceita o sketch referenciado pelo nome interno (sem subelemento).
        self.assertEqual(len(tpv.resolve_contour(self.doc, [[sk.Name, ""]])), 4)

    def test_generate_outside_contour_with_arc_leads_and_linear_ramp(self):
        op = self._new_op(
            geometry={"side": "outside"},
            passes={"multiple_depths": True, "max_stepdown": 5.0, "stock_to_leave_radial": 0.5},
            linking={"lead_in_type": "arc", "lead_in_size": 2.0, "lead_out_type": "arc", "lead_out_size": 2.0,
                     "ramp_type": "linear", "ramp_angle": 3.0, "overlap": 0.0},
        )
        op.Proxy.set_parameters(op, {**op.Proxy.get_parameters(op), "heights": opp.default_parameters()["heights"]})
        params = op.Proxy.get_parameters(op)
        params["heights"]["top"] = {"from": "model_top", "offset": -1.0}
        params["heights"]["bottom"] = {"from": "model_bottom", "offset": 1.0}
        op.Proxy.set_parameters(op, params)
        result = tpv.generate_operation(op)
        self.assertTrue(result["ok"], result.get("error"))
        self.assertEqual(op.Status, "Gerada", op.StatusMessage)
        self.assertEqual(result["passes"], 2)  # topo -2 até fundo -10 => 8 mm / 5 => 2 passes
        data = tpv.operation_toolpath(op)
        moves = data["moves"]
        types = [m["type"] for m in moves]
        self.assertIn("ramp", types)
        self.assertIn("lead_in", types)
        self.assertIn("lead_out", types)
        self.assertIn("cut", types)
        self.assertEqual(moves[0]["type"], "rapid")
        self.assertAlmostEqual(moves[0]["z"], 10.0)  # clearance
        # 2 passes: o corte termina no fundo -10 (offset axial +1 => -10) e começa em -6
        cut_z = sorted({m["z"] for m in moves if m["type"] == "cut"})
        self.assertEqual(cut_z, [-10.0, -6.0])
        # contorno externo: offset = raio 5 + sobremetal 0.5 = 5.5; bloco 60x40 centrado => x ±35.5, y ±25.5
        cut_moves = [m for m in moves if m["type"] == "cut"]
        self.assertAlmostEqual(max(abs(m["x"]) for m in cut_moves), 35.5, places=3)
        self.assertAlmostEqual(max(abs(m["y"]) for m in cut_moves), 25.5, places=3)
        self.assertGreater(data["cut_length"], 0.0)
        # Origem global da prévia: movimentos + origin ficam sobre o modelo 3D.
        self.assertEqual(data["origin"], [30.0, 20.0, 11.0])
        global_x = [m["x"] + data["origin"][0] for m in cut_moves]
        global_y = [m["y"] + data["origin"][1] for m in cut_moves]
        self.assertAlmostEqual(min(global_x), -5.5, places=3)
        self.assertAlmostEqual(max(global_x), 65.5, places=3)
        self.assertAlmostEqual(min(global_y), -5.5, places=3)
        self.assertAlmostEqual(max(global_y), 45.5, places=3)
        # altura de corte e retração coerentes
        self.assertEqual(moves[-1]["type"], "rapid")
        self.assertAlmostEqual(moves[-1]["z"], 10.0)
        self.assertTrue(any(m["type"] == "retract" and abs(m["z"] - 5.0) < 1e-9 for m in moves))

    def test_generate_inside_and_plunge(self):
        op = self._new_op(
            geometry={"side": "inside"},
            passes={"multiple_depths": False},
            linking={"lead_in_type": "none", "lead_out_type": "none", "ramp_type": "none", "overlap": 0.0},
        )
        params = op.Proxy.get_parameters(op)
        params["heights"]["top"] = {"from": "model_top", "offset": 0.0}
        params["heights"]["bottom"] = {"from": "model_bottom", "offset": 0.0}
        op.Proxy.set_parameters(op, params)
        result = tpv.generate_operation(op)
        self.assertTrue(result["ok"], result.get("error"))
        self.assertEqual(result["passes"], 1)
        moves = result["moves"]
        self.assertIn("plunge", [m["type"] for m in moves])
        self.assertNotIn("ramp", [m["type"] for m in moves])
        cut_z = {m["z"] for m in moves if m["type"] == "cut"}
        self.assertEqual(cut_z, {-11.0})
        # contorno interno: offset = -(5) => 50x30 centrado => x ±25, y ±15
        cut_moves = [m for m in moves if m["type"] == "cut"]
        self.assertAlmostEqual(max(abs(m["x"]) for m in cut_moves), 25.0, places=3)
        self.assertAlmostEqual(max(abs(m["y"]) for m in cut_moves), 15.0, places=3)
        # Em coordenadas globais, o contorno interno fica 5 mm dentro do bloco 60×40.
        origin = result["origin"]
        gx = [m["x"] + origin[0] for m in cut_moves]
        gy = [m["y"] + origin[1] for m in cut_moves]
        self.assertAlmostEqual(min(gx), 5.0, places=3)
        self.assertAlmostEqual(max(gx), 55.0, places=3)
        self.assertAlmostEqual(min(gy), 5.0, places=3)
        self.assertAlmostEqual(max(gy), 35.0, places=3)

    def test_stage0_no_rapid_below_retract_and_ramp_every_pass(self):
        op = self._new_op(
            geometry={"side": "outside", "direction": "climb"},
            passes={"multiple_depths": True, "max_stepdown": 3.0, "finish_passes": 1,
                    "stock_to_leave_radial": 0.0, "stock_to_leave_axial": 0.0},
            linking={"lead_in_type": "arc", "lead_in_size": 2.0, "lead_out_type": "arc", "lead_out_size": 2.0,
                     "ramp_type": "linear", "ramp_angle": 5.0, "ramp_length": 5.0, "overlap": 0.0,
                     "every_pass": True},
        )
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        moves = res["moves"]
        ctx = tpv.stock_context_for_setup(self.setup)
        params = opp.merge_parameters(op.Proxy.get_parameters(op))
        heights = opp.resolved_heights(params, ctx, setup=self.setup)
        retract = heights["retract"]
        # Nenhum rápido abaixo do plano de retração.
        self.assertTrue(all(m["z"] >= retract - 1e-6 for m in moves if m["type"] == "rapid"), moves)
        # Rampa desce gradualmente em todos os passes (pelo menos 3 movimentos de rampa por nível).
        levels = res["levels"]
        self.assertGreaterEqual(len(levels), 3)
        ramp_moves = [m for m in moves if m["type"] == "ramp"]
        self.assertGreaterEqual(len(ramp_moves), len(levels) * 3, len(ramp_moves))
        # Cada passe tem rampa terminando exatamente no nível e com z monotonicamente decrescente.
        for idx, z in enumerate(levels):
            self.assertTrue(any(abs(m["z"] - z) < 1e-4 for m in ramp_moves if m["type"] == "ramp"), z)
        # O primeiro movimento de rampa do primeiro passe parte da altura feed (não do topo em rápido).
        first_ramp_idx = next(i for i, m in enumerate(moves) if m["type"] == "ramp")
        prev_move = moves[first_ramp_idx - 1] if first_ramp_idx > 0 else moves[first_ramp_idx]
        self.assertAlmostEqual(max(ramp_moves[0]["z"], prev_move["z"]), heights["feed"], places=3)
        # Nunca há rápido abaixo da retração nem no primeiro passe em cima do topo.
        self.assertNotEqual(moves[0]["z"], heights["top"])
        self.assertAlmostEqual(moves[0]["z"], heights["clearance"], places=3)

    def test_direction_changes_cut_order(self):
        def area_for(side, direction):
            op = self._new_op(
                geometry={"side": side, "direction": direction},
                passes={"multiple_depths": False, "finish_passes": 1, "stock_to_leave_radial": 0.0,
                        "stock_to_leave_axial": 0.0},
                linking={"lead_in_type": "none", "lead_out_type": "none", "ramp_type": "none",
                         "overlap": 0.0},
            )
            res = tpv.generate_operation(op)
            self.assertTrue(res["ok"], res.get("error"))
            cut = [(m["x"], m["y"]) for m in res["moves"] if m["type"] == "cut"]
            # remove repetição final do ponto inicial para calcular a área
            if len(cut) > 1 and math.hypot(cut[0][0] - cut[-1][0], cut[0][1] - cut[-1][1]) < 1e-4:
                cut = cut[:-1]
            return tpv._signed_area(cut)
        # M3, concordante: externo horário (área negativa), interno anti-horário (positiva).
        self.assertLess(area_for("outside", "climb"), 0.0)
        self.assertGreater(area_for("inside", "climb"), 0.0)
        # Discordante inverte.
        self.assertGreater(area_for("outside", "conventional"), 0.0)
        self.assertLess(area_for("inside", "conventional"), 0.0)

    def test_facear_automatic_and_stock_to_leave_axial(self):
        params = opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool),
                                        tpv.stock_context_for_setup(self.setup))
        params["passes"].update({
            "multiple_depths": True, "max_stepdown": 0.4, "stepover": 8.0,
            "pass_direction": "x", "pass_mode": "zigzag", "stock_to_leave_axial": 0.0,
        })
        op = camdoc.add_operation(self.doc, "mill_face", job=self.job, setup=self.setup, tool=self.tool,
                                  parameters=params)
        # Geometria automática: nenhuma seleção obrigatória.
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        self.assertEqual(op.Status, "Gerada")
        self.assertEqual(res["region"], [-32.0, 32.0, -22.0, 22.0])
        self.assertEqual(res["passes"], 3)
        cut_z = sorted({round(m["z"], 3) for m in res["moves"] if m["type"] == "cut"})
        self.assertEqual(cut_z, [-1.0, -0.667, -0.333])
        # Entrada e saída por fora do bruto (X além de ±32 nas extremidades do corte).
        cut_moves = [m for m in res["moves"] if m["type"] == "cut"]
        self.assertTrue(cut_moves)
        self.assertTrue(all(abs(m["x"]) > 32.0 for m in cut_moves), cut_moves[:4])
        self.assertTrue(all(-22.0 <= m["y"] <= 22.0 for m in cut_moves))
        # Nenhum rápido abaixo da retração.
        ctx = tpv.stock_context_for_setup(self.setup)
        heights = opp.resolved_heights(opp.merge_parameters(params), ctx, setup=self.setup)
        self.assertTrue(all(m["z"] >= heights["retract"] - 1e-6 for m in res["moves"] if m["type"] == "rapid"))
        # Direção do passe em Y e sobremetal axial (deixa material no topo do modelo).
        params["passes"]["pass_direction"] = "y"
        params["passes"]["stock_to_leave_axial"] = 0.3
        params["passes"]["pass_mode"] = "one_way"
        op.Proxy.set_parameters(op, params)
        res2 = tpv.generate_operation(op)
        self.assertTrue(res2["ok"], res2.get("error"))
        cut2 = [m for m in res2["moves"] if m["type"] == "cut"]
        self.assertTrue(all(abs(m["y"]) > 22.0 for m in cut2))
        self.assertTrue(all(m["z"] >= -0.7 - 1e-6 for m in cut2), sorted({m["z"] for m in cut2}))
        self.assertAlmostEqual(min(m["z"] for m in cut2), -0.7, places=3)

    def _make_tool(self, diameter: float, name: str, number: int):
        data = dict(self.catalog.all_tools()[1])
        data["id"] = f"test-{name}"
        data["name"] = name
        data["number"] = number
        data["diameter"] = diameter
        data["corner_radius"] = 0.0
        return camdoc.add_tool(self.doc, data, self.job, setup=self.setup)

    def test_pocket_simple_island_and_tool_too_big(self):
        # Cavidade 30x20 com fundo em z=5 dentro do bloco 60x40x10.
        base = Part.makeBox(60.0, 40.0, 10.0)
        pocket = Part.makeBox(30.0, 20.0, 5.0, App.Vector(15.0, 10.0, 5.0))
        shape = base.cut(pocket)
        self.box.Shape = shape
        self.doc.recompute()
        floor_ref = None
        for i, face in enumerate(shape.Faces):
            c = face.CenterOfMass
            if abs(c.z - 5.0) < 1e-6 and abs(face.normalAt(0, 0).z - 1.0) < 1e-6 and face.Area > 100.0:
                floor_ref = ["Bloco", f"Face{i + 1}"]
                break
        self.assertIsNotNone(floor_ref)
        tool6 = self._make_tool(6.0, "EM-0600 teste", 20)
        params = opp.default_parameters(tool6.Proxy.get_tool_data(tool6), tpv.stock_context_for_setup(self.setup))
        params["passes"].update({"multiple_depths": True, "max_stepdown": 2.0, "stepover": 4.0})
        params["linking"].update({"ramp_type": "linear", "ramp_angle": 10.0})
        op = camdoc.add_operation(self.doc, "mill_pocket_2d", job=self.job, setup=self.setup, tool=tool6,
                                  parameters=params)
        op.Proxy.set_geometry(op, {"contour": {"refs": [floor_ref]}})
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        self.assertEqual(op.Status, "Gerada")
        self.assertGreaterEqual(res["loops"], 1)
        self.assertAlmostEqual(res["levels"][-1], -6.0, places=3)  # fundo da cavidade no WCS
        cut_like = [m for m in res["moves"] if m["type"] in ("cut", "ramp", "plunge")]
        # Paredes da cavidade no WCS: x ±15, y ±10; ferramenta Ø6 => centro >= 3 mm da parede.
        for m in cut_like:
            self.assertGreaterEqual(polyline_to_rect_distance(m["x"], m["y"], -15.0, 15.0, -10.0, 10.0), 3.0 - 1e-3, m)
            self.assertTrue(point_in_rect(m["x"], m["y"], -15.0, 15.0, -10.0, 10.0), m)
        ctx = tpv.stock_context_for_setup(self.setup)
        heights = opp.resolved_heights(opp.merge_parameters(params), ctx, setup=self.setup)
        self.assertTrue(all(m["z"] >= heights["retract"] - 1e-6 for m in res["moves"] if m["type"] == "rapid"))

        # Com ilha central 8x6: ilha no WCS x ±4, y ±3; folga entre parede e ilha 7 mm > Ø6.
        base = Part.makeBox(60.0, 40.0, 10.0)
        pocket = Part.makeBox(40.0, 20.0, 5.0, App.Vector(10.0, 10.0, 5.0))
        shape = base.cut(pocket)
        island = Part.makeBox(8.0, 6.0, 5.0, App.Vector(26.0, 17.0, 5.0))
        shape = shape.fuse(island)
        self.box.Shape = shape
        self.doc.recompute()
        island_floor = None
        for i, face in enumerate(shape.Faces):
            c = face.CenterOfMass
            if abs(c.z - 5.0) < 1e-6 and abs(face.normalAt(0, 0).z - 1.0) < 1e-6 and len(face.Wires) >= 2:
                island_floor = ["Bloco", f"Face{i + 1}"]
                break
        self.assertIsNotNone(island_floor)
        op2 = camdoc.add_operation(self.doc, "mill_pocket_2d", job=self.job, setup=self.setup, tool=tool6,
                                   parameters=params)
        op2.Proxy.set_geometry(op2, {"contour": {"refs": [island_floor]}})
        res2 = tpv.generate_operation(op2)
        self.assertTrue(res2["ok"], res2.get("error"))
        self.assertGreaterEqual(res2["islands"], 1)
        cut2 = [m for m in res2["moves"] if m["type"] in ("cut", "ramp", "plunge")]
        for m in cut2:
            # Parede da cavidade 40x20 => WCS x ±20, y ±10, distância >= 3.
            self.assertGreaterEqual(polyline_to_rect_distance(m["x"], m["y"], -20.0, 20.0, -10.0, 10.0), 3.0 - 1e-3, m)
            # Ilha 8x6 => WCS x ±4, y ±3; ferramenta não pode invadir raio 3 ao redor da ilha.
            inside_island = point_in_rect(m["x"], m["y"], -4.0, 4.0, -3.0, 3.0)
            self.assertFalse(inside_island, m)
            self.assertGreaterEqual(polyline_to_rect_distance(m["x"], m["y"], -4.0, 4.0, -3.0, 3.0), 3.0 - 1e-3, m)

        # Ferramenta grande demais (Ø20) não cabe na cavidade 30x20: erro, não trajetória.
        tool20 = self._make_tool(20.0, "EM-2000 teste", 21)
        op3 = camdoc.add_operation(self.doc, "mill_pocket_2d", job=self.job, setup=self.setup, tool=tool20,
                                   parameters=opp.default_parameters(
                                       tool20.Proxy.get_tool_data(tool20), tpv.stock_context_for_setup(self.setup)))
        op3.Proxy.set_geometry(op3, {"contour": {"refs": [floor_ref]}})
        res3 = tpv.generate_operation(op3)
        self.assertFalse(res3["ok"])
        self.assertIn("não cabe", res3["error"].lower())
        self.assertEqual(op3.Status, "Erro")
        self.assertEqual(op3.ToolpathJson, "[]")

    def test_contour_chain_click_multi_z_open_and_chamfer(self):
        # Clicar em uma aresta sozinha completa o laço planar de 4 arestas.
        self.assertEqual(len(tpv.expand_chain_refs(self.doc, [self.refs[0]])), 4)
        op = camdoc.add_operation(self.doc, "mill_contour_2d", job=self.job, setup=self.setup, tool=self.tool,
                                  parameters=opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool),
                                                                    tpv.stock_context_for_setup(self.setup)))
        op.Proxy.set_geometry(op, {"contour": {"refs": [self.refs[0]]}})
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        self.assertEqual(res.get("chains"), 1)

        # Duas cadeias em níveis Z diferentes (blocos em z=10 e z=5).
        b1 = Part.makeBox(20.0, 20.0, 10.0)
        b2 = Part.makeBox(20.0, 20.0, 5.0, App.Vector(40.0, 0.0, 0.0))
        multi = self.doc.addObject("Part::Feature", "Multi")
        multi.Shape = Part.makeCompound([b1, b2])
        self.doc.recompute()
        refs_a = []
        refs_b = []
        for idx, edge in enumerate(multi.Shape.Edges):
            zs = [float(v.Point.z) for v in edge.Vertexes]
            if len(zs) >= 2 and all(abs(z - 10.0) < 1e-6 for z in zs):
                refs_a.append(["Multi", f"Edge{idx + 1}"])
            elif len(zs) >= 2 and all(abs(z - 5.0) < 1e-6 for z in zs):
                refs_b.append(["Multi", f"Edge{idx + 1}"])
        self.assertEqual((len(refs_a), len(refs_b)), (4, 4))
        chains = tpv.resolve_chains(self.doc, refs_a + refs_b, origin_z=11.0)
        closed_chains = [c for c in chains if c["closed"]]
        self.assertEqual(len(closed_chains), 2)
        self.assertEqual(sorted(round(c["z_wcs"], 3) for c in closed_chains), [-6.0, -1.0])
        # Gera duas cadeias na mesma operação, cada uma no seu nível Z (delta de 5 mm).
        self.setup.Model = multi
        op_multi = camdoc.add_operation(self.doc, "mill_contour_2d", job=self.job, setup=self.setup, tool=self.tool,
                                        parameters=opp.default_parameters(
                                            self.tool.Proxy.get_tool_data(self.tool),
                                            tpv.stock_context_for_setup(self.setup)))
        op_multi.Proxy.set_geometry(op_multi, {"contour": {"refs": refs_a + refs_b}})
        res_multi = tpv.generate_operation(op_multi)
        self.assertTrue(res_multi["ok"], res_multi.get("error"))
        self.assertEqual(res_multi.get("chains"), 2)
        cut_zs = {round(m["z"], 3) for m in res_multi["moves"] if m["type"] == "cut"}
        self.assertIn(-6.0, cut_zs)
        self.assertIn(-11.0, cut_zs)
        self.assertIn(-16.0, cut_zs)
        self.setup.Model = self.box

        # Contorno aberto (duas arestas adjacentes do topo).
        pair = None
        # Encontra duas arestas do topo que compartilham um vértice.
        edge_ends = {}
        for ref in self.refs:
            edge = self.box.Shape.getElement(ref[1])
            pts = [(round(v.Point.x, 4), round(v.Point.y, 4), round(v.Point.z, 4)) for v in edge.Vertexes]
            edge_ends[tuple(ref)] = pts
        keys = list(edge_ends)
        for i in range(len(keys)):
            for j in range(i + 1, len(keys)):
                if set(edge_ends[keys[i]]) & set(edge_ends[keys[j]]):
                    pair = [list(keys[i]), list(keys[j])]
                    break
            if pair:
                break
        if pair is None:
            pair = self.refs[:2]
        # Só usa as duas arestas escolhidas (sem expandir) para manter o contorno aberto.
        open_chains = tpv.resolve_chains(self.doc, pair, origin_z=11.0, expand=False)
        self.assertEqual(len(open_chains), 1)
        self.assertFalse(open_chains[0]["closed"])
        op_open = camdoc.add_operation(self.doc, "mill_contour_2d", job=self.job, setup=self.setup, tool=self.tool,
                                       parameters=opp.default_parameters(
                                           self.tool.Proxy.get_tool_data(self.tool),
                                           tpv.stock_context_for_setup(self.setup)))
        op_open.Proxy.set_geometry(op_open, {"contour": {"refs": pair}})
        res_open = tpv.generate_operation(op_open)
        self.assertTrue(res_open["ok"], res_open.get("error"))
        self.assertTrue(any(m["type"] == "cut" for m in res_open["moves"]))

        # Chanfro 2D usa a mesma base com offset da ponta da ferramenta.
        op_ch = camdoc.add_operation(self.doc, "mill_chamfer_2d", job=self.job, setup=self.setup, tool=self.tool,
                                     parameters=opp.default_parameters(
                                         self.tool.Proxy.get_tool_data(self.tool),
                                         tpv.stock_context_for_setup(self.setup)))
        op_ch.Proxy.set_geometry(op_ch, {"contour": {"refs": self.refs}})
        res_ch = tpv.generate_operation(op_ch)
        self.assertTrue(res_ch["ok"], res_ch.get("error"))
        self.assertEqual(res_ch["kind"], "mill_chamfer_2d")
        self.assertTrue(any(m["type"] == "cut" for m in res_ch["moves"]))

    def test_entry_and_exit_points_define_approach_and_retreat(self):
        op = self._new_op(
            geometry={"side": "outside"},
            passes={"multiple_depths": False},
            linking={
                "lead_in_type": "none", "lead_in_size": 0.0,
                "lead_out_type": "none", "lead_out_size": 0.0,
                "ramp_type": "none", "overlap": 0.0,
                "entry": {"mode": "absolute", "x": 10.0, "y": 12.0, "z": 0.0},
                "exit": {"mode": "absolute", "x": -10.0, "y": -12.0, "z": 0.0},
            },
        )
        result = tpv.generate_operation(op)
        self.assertTrue(result["ok"], result.get("error"))
        moves = result["moves"]
        # Primeiro rápido vai ao ponto de entrada no plano de clearance (WCS).
        self.assertEqual((moves[0]["x"], moves[0]["y"]), (10.0, 12.0))
        # Mesmo com lead-in "none", sai do ponto escolhido até o início do contorno.
        lead_ins = [m for m in moves if m["type"] == "lead_in"]
        self.assertEqual(len(lead_ins), 1)
        # O contorno externo fica em x=±35, y=±25 no WCS (raio 5); o vértice mais próximo de (10,12) é (35,25).
        self.assertAlmostEqual(lead_ins[0]["x"], 35.0, places=3)
        self.assertAlmostEqual(lead_ins[0]["y"], 25.0, places=3)
        # Saída escolhida a partir do último ponto do contorno (o mesmo início).
        lead_outs = [m for m in moves if m["type"] == "lead_out"]
        self.assertGreaterEqual(len(lead_outs), 1)
        self.assertEqual((lead_outs[-1]["x"], lead_outs[-1]["y"]), (-10.0, -12.0))
        # Último rápido (no plano de clearance) termina no ponto de saída.
        self.assertEqual((moves[-1]["x"], moves[-1]["y"]), (-10.0, -12.0))

    def test_point_mode_requires_picked_reference(self):
        op = self._new_op(
            linking={
                "entry": {"mode": "point", "x": 10.0, "y": 12.0, "z": 0.0},
                "exit": {"mode": "auto", "x": 0.0, "y": 0.0, "z": 0.0},
            },
        )
        result = tpv.generate_operation(op)
        self.assertFalse(result["ok"])
        self.assertIn("ponto de entrada", result["error"].lower())
        self.assertEqual(op.Status, "Erro")

    def test_generate_errors(self):
        # sem contorno
        op = self._new_op()
        op.Proxy.set_geometry(op, {})
        res = tpv.generate_operation(op)
        self.assertFalse(res["ok"])
        self.assertIn("Nenhum contorno", res["error"])
        self.assertEqual(op.Status, "Erro")
        self.assertEqual(op.ToolpathJson, "[]")
        # referência perdida
        op2 = self._new_op()
        op2.Proxy.set_geometry(op2, {"contour": {"refs": [["Bloco", "Edge999"]]}})
        res2 = tpv.generate_operation(op2)
        self.assertFalse(res2["ok"])
        self.assertIn("não existe mais", res2["error"])
        self.assertEqual(op2.Status, "Erro")
        # ferramenta grande demais para offset interno
        big = dict(self.catalog.all_tools()[1])
        big["diameter"] = 60.0
        big["name"] = "Fresa gigante"
        big["number"] = 50
        big_tool = camdoc.add_tool(self.doc, big, self.job, setup=self.setup)
        op3 = camdoc.add_operation(self.doc, "mill_contour_2d", job=self.job, setup=self.setup, tool=big_tool,
                                   parameters=opp.default_parameters(big, tpv.stock_context_for_setup(self.setup)))
        params = op3.Proxy.get_parameters(op3)
        params["geometry"]["side"] = "inside"
        op3.Proxy.set_parameters(op3, params)
        op3.Proxy.set_geometry(op3, {"contour": {"refs": self.refs}})
        res3 = tpv.generate_operation(op3)
        self.assertFalse(res3["ok"])
        self.assertIn("offset", res3["error"].lower())

    def test_generation_inherits_setup_heights_and_operation_override(self):
        # O setup define padrões próprios de alturas; a operação sem override segue esses valores.
        setup_heights = {
            "clearance": {"from": "clearance_plane", "offset": 18.0},
            "retract": {"from": "stock_top", "offset": 6.0},
            "feed": {"from": "stock_top", "offset": -1.0},
            "top": {"from": "model_top", "offset": -2.0},
            "bottom": {"from": "model_bottom", "offset": 1.0},
        }
        self.setup.DefaultHeightsJson = opp.heights_to_setup_json(setup_heights)
        op = self._new_op(passes={"multiple_depths": True, "max_stepdown": 5.0})
        params = op.Proxy.get_parameters(op)
        self.assertFalse(params["heights"]["clearance"]["override"])
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        moves = res["moves"]
        self.assertAlmostEqual(moves[0]["z"], 18.0)  # clearance do setup
        self.assertTrue(any(m["type"] == "retract" and abs(m["z"] - 6.0) < 1e-9 for m in moves))
        cut_z = sorted({round(m["z"], 3) for m in moves if m["type"] == "cut"})
        # topo = model_top(-1) + offset(-2) = -3; fundo = model_bottom(-11) + 1 = -10; passo 5 -> 2 passes
        self.assertEqual(cut_z, [-10.0, -6.5], cut_z)
        self.assertEqual(res["passes"], 2)
        # Override só desta operação: clearance 22 e topo próprio; o resto continua vindo do setup.
        params["heights"]["clearance"] = {"from": "clearance_plane", "offset": 22.0, "override": True}
        params["heights"]["top"] = {"from": "model_top", "offset": -0.5, "override": True}
        op.Proxy.set_parameters(op, params)
        res2 = tpv.generate_operation(op)
        self.assertTrue(res2["ok"], res2.get("error"))
        self.assertAlmostEqual(res2["moves"][0]["z"], 22.0)
        cut_z2 = sorted({round(m["z"], 3) for m in res2["moves"] if m["type"] == "cut"})
        # topo -1.5, fundo -10, passo 5 -> 2 passes [-10, -5.75]
        self.assertEqual(cut_z2, [-10.0, -5.75], cut_z2)
        self.assertTrue(any(m["type"] == "retract" and abs(m["z"] - 6.0) < 1e-9 for m in res2["moves"]))
        # Mudar o default do setup depois afeta só as alturas ainda herdadas (retração 9).
        setup_heights["retract"]["offset"] = 9.0
        self.setup.DefaultHeightsJson = opp.heights_to_setup_json(setup_heights)
        res3 = tpv.generate_operation(op)
        self.assertTrue(res3["ok"], res3.get("error"))
        self.assertAlmostEqual(res3["moves"][0]["z"], 22.0)  # override preservado
        self.assertTrue(any(m["type"] == "retract" and abs(m["z"] - 9.0) < 1e-9 for m in res3["moves"]))
        # Voltar ao setup (override False) volta a usar o valor do setup.
        params["heights"]["clearance"] = {"from": "clearance_plane", "offset": 22.0, "override": False}
        op.Proxy.set_parameters(op, params)
        res4 = tpv.generate_operation(op)
        self.assertAlmostEqual(res4["moves"][0]["z"], 18.0)

    def test_toolpath_persists_in_document(self):
        op = self._new_op(passes={"multiple_depths": False})
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        path = str(Path(self.tmp.name) / "op.FCStd")
        self.doc.saveAs(path)
        App.closeDocument(self.doc.Name)
        self.doc = App.openDocument(path)
        job = camdoc.find_job(self.doc)
        ops = camdoc.job_operations(job)
        self.assertEqual(len(ops), 1)
        self.assertEqual(ops[0].Status, "Gerada")
        data = json.loads(ops[0].ToolpathJson)
        self.assertGreater(len(data["moves"]), 10)
        self.assertEqual(data["passes"], 1)

    def test_lote0_two_cavities_and_area_coverage(self):
        base = Part.makeBox(60.0, 40.0, 10.0)
        p1 = Part.makeBox(20.0, 20.0, 5.0, App.Vector(5.0, 10.0, 5.0))
        p2 = Part.makeBox(20.0, 20.0, 5.0, App.Vector(35.0, 10.0, 5.0))
        shape = base.cut(p1).cut(p2)
        self.box.Shape = shape
        self.doc.recompute()
        floors = []
        for i, face in enumerate(shape.Faces):
            c = face.CenterOfMass
            if (abs(c.z - 5.0) < 1e-6 and abs(face.normalAt(0, 0).z - 1.0) < 1e-6
                    and abs(face.Area - 400.0) < 1e-3):
                floors.append(["Bloco", f"Face{i + 1}"])
        self.assertEqual(len(floors), 2, floors)
        tool6 = self._make_tool(6.0, "EM-0600 duas", 21)
        params = opp.default_parameters(tool6.Proxy.get_tool_data(tool6), tpv.stock_context_for_setup(self.setup))
        params["passes"].update({"multiple_depths": True, "max_stepdown": 2.0, "stepover": 4.0})
        op = camdoc.add_operation(self.doc, "mill_pocket_2d", job=self.job, setup=self.setup, tool=tool6,
                                  parameters=params)
        op.Proxy.set_geometry(op, {"contour": {"refs": floors}})
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        self.assertEqual(res["cavities"], 2)
        self.assertEqual(len(res["boundaries"]), 2)
        self.assertAlmostEqual(res["levels"][-1], -6.0, places=3)
        segs = cut_segments(res["moves"])
        # Cobertura: amostras no interior das duas cavidades ficam sob o raio da ferramenta.
        for (xmin, xmax) in ((-25.0, -5.0), (5.0, 25.0)):
            for ix in range(6):
                for iy in range(6):
                    x = xmin + (xmax - xmin) * (ix + 0.5) / 6.0
                    y = -10.0 + 20.0 * (iy + 0.5) / 6.0
                    self.assertLessEqual(min_dist_to_segments(x, y, segs), 3.0 + 0.08,
                                         f"sobra em ({x}, {y})")
        # Nada do centro da ferramenta cruza a parede entre as cavidades (x=0).
        for (a, b) in segs:
            self.assertFalse(a[0] < 0.0 < b[0] or b[0] < 0.0 < a[0], (a, b))

    def test_lote0_facear_selection_boundary_and_coverage(self):
        area = self.doc.addObject("Part::Feature", "RegiaoFacear")
        area.Shape = Part.makePlane(20.0, 10.0, App.Vector(20.0, 15.0, 10.0))
        self.doc.recompute()
        tool6 = self._make_tool(6.0, "EM-0600 face", 22)
        ctx = tpv.stock_context_for_setup(self.setup)
        params = opp.default_parameters(tool6.Proxy.get_tool_data(tool6), ctx)
        params["passes"].update({"stepover": 4.0, "multiple_depths": True, "max_stepdown": 2.0})
        params["geometry"].update({"boundary_mode": "selection", "tool_position": "inside", "boundary_offset": 0.0})
        op = camdoc.add_operation(self.doc, "mill_face", job=self.job, setup=self.setup, tool=tool6,
                                  parameters=params)
        op.Proxy.set_geometry(op, {"contour": {"refs": [["RegiaoFacear", "Face1"]]}})
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        self.assertTrue(res.get("boundaries"))
        # Região no WCS: x -10..10, y -5..5, topo do bruto WCS 0 -> modelo -1.
        self.assertAlmostEqual(res["levels"][-1], -1.0, places=3)
        segs = cut_segments(res["moves"])
        self.assertTrue(segs)
        cut_moves = [m for m in res["moves"] if m["type"] in ("cut", "ramp")]
        for m in cut_moves:
            self.assertGreaterEqual(m["x"], -10.0 - 1e-3)
            self.assertLessEqual(m["x"], 10.0 + 1e-3)
            self.assertGreaterEqual(m["y"], -5.0 - 1e-3)
            self.assertLessEqual(m["y"], 5.0 + 1e-3)
        # Cobertura da área selecionada pela ferramenta Ø6.
        for ix in range(8):
            for iy in range(4):
                x = -10.0 + 20.0 * (ix + 0.5) / 8.0
                y = -5.0 + 10.0 * (iy + 0.5) / 4.0
                self.assertLessEqual(min_dist_to_segments(x, y, segs), 3.0 + 0.08,
                                     f"sobra no facear em ({x}, {y})")

    def test_lote0_facear_cylindrical_stock_respected(self):
        # Bruto cilíndrico: passes do Facear não saem do círculo do bruto.
        self.setup.StockType = "Cylinder"
        self.setup.StockMode = "Cylinder"
        self.setup.StockDiameter = 40.0
        self.setup.StockHeight = 12.0
        self.doc.recompute()
        tool6 = self._make_tool(6.0, "EM-0600 cyl", 23)
        ctx = tpv.stock_context_for_setup(self.setup)
        params = opp.default_parameters(tool6.Proxy.get_tool_data(tool6), ctx)
        params["passes"].update({"stepover": 4.0})
        params["geometry"].update({"boundary_mode": "stock", "tool_position": "inside"})
        op = camdoc.add_operation(self.doc, "mill_face", job=self.job, setup=self.setup, tool=tool6,
                                  parameters=params)
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        segs = cut_segments(res["moves"])
        self.assertTrue(segs)
        for (a, b) in segs:
            self.assertLessEqual(math.hypot(*a), 20.0 + 1e-3, a)
            self.assertLessEqual(math.hypot(*b), 20.0 + 1e-3, b)

    def _params(self, op, passes=None, linking=None, geometry=None):
        params = op.Proxy.get_parameters(op)
        if passes:
            params["passes"].update(passes)
        if linking:
            params["linking"].update(linking)
        if geometry:
            params["geometry"].update(geometry)
        op.Proxy.set_parameters(op, params)
        return tpv.generate_operation(op)

    def test_loteA_radial_bottom_spring_keepdown_and_ramp_entry(self):
        base_p = {"multiple_depths": False, "finish_passes": 1, "radial_rough_passes": 1,
                  "radial_rough_stepover": 0.0, "bottom_finish_passes": 0, "spring_pass": False,
                  "stock_to_leave_radial": 0.0, "stock_to_leave_axial": 0.0, "tolerance": 0.0,
                  "smoothing": 0}
        link_p = {"lead_in_type": "none", "lead_out_type": "none", "ramp_type": "none",
                  "overlap": 0.0, "keep_down": False, "lead_vertical": True,
                  "lead_in_sweep_angle": 90.0, "lead_out_sweep_angle": 90.0}
        op = self._new_op(passes=base_p, linking=link_p)
        res0 = self._params(op)
        self.assertTrue(res0["ok"], res0.get("error"))
        cut0 = [m for m in res0["moves"] if m["type"] == "cut"]
        max_x0 = max(abs(m["x"]) for m in cut0)
        # Passes radiais de desbaste + passo alteram a extensão radial.
        res_rad = self._params(op, passes={"radial_rough_passes": 3, "radial_rough_stepover": 2.0})
        self.assertTrue(res_rad["ok"], res_rad.get("error"))
        cut_r = [m for m in res_rad["moves"] if m["type"] == "cut"]
        self.assertGreater(max(abs(m["x"]) for m in cut_r), max_x0 + 3.5)
        self.assertEqual(res_rad["passes"], res0["passes"])
        # Acabamento no fundo e passe de mola acrescentam passes no fundo.
        res_fin = self._params(op, passes={"radial_rough_passes": 1, "bottom_finish_passes": 2})
        cut_f = [m for m in res_fin["moves"] if m["type"] == "cut"]
        self.assertGreater(len(cut_f), len(cut0) + 2)
        res_spring = self._params(op, passes={"radial_rough_passes": 1, "bottom_finish_passes": 0, "spring_pass": True})
        cut_s = [m for m in res_spring["moves"] if m["type"] == "cut"]
        self.assertGreater(len(cut_s), len(cut0))
        # Suavização altera a trajetória (mais pontos no contorno).
        res_smooth = self._params(op, passes={"smoothing": 2, "tolerance": 0.0})
        self.assertTrue(res_smooth["ok"], res_smooth.get("error"))
        self.assertGreater(len([m for m in res_smooth["moves"] if m["type"] == "cut"]), len(cut0))
        # Lead vertical: desligado leva o lead na altura de retração.
        res_arc = self._params(op, linking={"lead_in_type": "arc", "lead_in_size": 2.0,
                                             "lead_in_sweep_angle": 90.0, "lead_vertical": True})
        res_novert = self._params(op, linking={"lead_in_type": "arc", "lead_in_size": 2.0,
                                                "lead_in_sweep_angle": 90.0, "lead_vertical": False})
        self.assertTrue(res_novert["ok"], res_novert.get("error"))
        ctx = tpv.stock_context_for_setup(self.setup)
        h = opp.resolved_heights(opp.merge_parameters(op.Proxy.get_parameters(op)), ctx, setup=self.setup)
        li_vert = [m for m in res_arc["moves"] if m["type"] == "lead_in"]
        li_no = [m for m in res_novert["moves"] if m["type"] == "lead_in"]
        self.assertTrue(li_vert and li_no)
        self.assertAlmostEqual(li_no[0]["z"], h["retract"], places=3)
        self.assertLess(li_vert[0]["z"], h["retract"] - 1e-3)
        # Lead-in em arco sai como arco de verdade (G02/G03), tangente ao corte.
        mv_list = res_arc["moves"]
        k = next(i for i, m in enumerate(mv_list) if m["type"] == "lead_in")
        li = mv_list[k]
        self.assertIn(li.get("arc"), ("arc_cw", "arc_ccw"))
        st = mv_list[k - 1]
        cx, cy = st["x"] + li["i"], st["y"] + li["j"]
        self.assertAlmostEqual(math.hypot(st["x"] - cx, st["y"] - cy), 2.0, places=2)
        self.assertAlmostEqual(math.hypot(li["x"] - cx, li["y"] - cy), 2.0, places=2)
        nxt = next(m for m in mv_list[k + 1:] if m["type"] in ("cut", "arc_cw", "arc_ccw"))
        rx, ry = li["x"] - cx, li["y"] - cy
        dx, dy = nxt["x"] - li["x"], nxt["y"] - li["y"]
        self.assertLess(abs(rx * dx + ry * dy) / (math.hypot(rx, ry) * math.hypot(dx, dy)), 0.02)
        # Sentido do arco = sentido do corte (sem bico): produto vetorial raio x avanço.
        cross = rx * dy - ry * dx
        self.assertEqual(cross > 0, li["arc"] == "arc_ccw")

    def test_loteA_arc_leadout_g2_g3_and_keepdown_depth_order(self):
        from fcam import post
        op = self._new_op(
            passes={"multiple_depths": False, "finish_passes": 1, "stock_to_leave_radial": 0.0,
                    "stock_to_leave_axial": 0.0},
            linking={"lead_in_type": "none", "lead_out_type": "arc", "lead_out_size": 2.0,
                     "lead_out_sweep_angle": 90.0, "ramp_type": "none", "overlap": 0.0},
        )
        res90 = self._params(op)
        self.assertTrue(res90["ok"], res90.get("error"))
        arcs90 = [m for m in res90["moves"] if m["type"] == "lead_out" and m.get("arc")]
        self.assertTrue(arcs90, res90["moves"][-6:])
        self.assertIn("i", arcs90[-1])
        text = post.fanuc_gcode(op)
        self.assertTrue("G02" in text or "G03" in text, text)
        self.assertRegex(text, r"G0[23] X[-0-9.]+ Y[-0-9.]+ Z[-0-9.]+ I[-0-9.]+ J[-0-9.]+")
        res180 = self._params(op, linking={"lead_out_sweep_angle": 180.0})
        arcs180 = [m for m in res180["moves"] if m["type"] == "lead_out" and m.get("arc")]
        self.assertNotAlmostEqual(arcs90[-1]["x"], arcs180[-1]["x"], places=2)

        # Cavidade com um laço: keep tool down usa link e reduz retrações.
        base = Part.makeBox(60.0, 40.0, 10.0)
        pocket = Part.makeBox(30.0, 20.0, 5.0, App.Vector(15.0, 10.0, 5.0))
        shape = base.cut(pocket)
        self.box.Shape = shape
        self.doc.recompute()
        floor = None
        for i, face in enumerate(shape.Faces):
            c = face.CenterOfMass
            if abs(c.z - 5.0) < 1e-6 and abs(face.normalAt(0, 0).z - 1.0) < 1e-6:
                floor = ["Bloco", f"Face{i + 1}"]
        tool6 = self._make_tool(6.0, "EM-0600 A", 30)
        p = opp.default_parameters(tool6.Proxy.get_tool_data(tool6), tpv.stock_context_for_setup(self.setup))
        p["passes"].update({"multiple_depths": False, "stepover": 4.0, "bottom_finish_passes": 0})
        for keep in (False, True):
            pp = opp.merge_parameters(p)
            pp["linking"].update({"keep_down": keep, "keep_down_distance": 100.0, "keep_down_lift": 0.5})
            o = camdoc.add_operation(self.doc, "mill_pocket_2d", job=self.job, setup=self.setup, tool=tool6, parameters=pp)
            o.Proxy.set_geometry(o, {"contour": {"refs": [floor]}})
            rr = tpv.generate_operation(o)
            self.assertTrue(rr["ok"], rr.get("error"))
            if not keep:
                base_res = rr
            else:
                self.assertTrue(any(m["type"] == "link" for m in rr["moves"]), rr["moves"][:10])
                self.assertLess(
                    sum(1 for m in rr["moves"] if m["type"] == "retract"),
                    sum(1 for m in base_res["moves"] if m["type"] == "retract"),
                )
            # Ponto de entrada desloca o início da rampa/laço.
            pp["linking"]["entry"] = {"mode": "absolute", "x": 30.0 + 9.0, "y": 20.0, "z": 0.0}
            pp["linking"]["ramp_type"] = "linear"
            o.Proxy.set_parameters(o, pp)
            re = tpv.generate_operation(o)
            self.assertTrue(re["ok"], re.get("error"))
            first_cut = next((m for m in re["moves"] if m["type"] in ("cut", "ramp")), None)
            self.assertIsNotNone(first_cut)
            self.assertGreater(abs(first_cut["x"]), 5.0, first_cut)

    def test_loteA_depth_order_changes_sequence(self):
        base = Part.makeBox(60.0, 40.0, 10.0)
        p1 = Part.makeBox(20.0, 20.0, 5.0, App.Vector(5.0, 10.0, 5.0))
        p2 = Part.makeBox(20.0, 20.0, 5.0, App.Vector(35.0, 10.0, 5.0))
        shape = base.cut(p1).cut(p2)
        self.box.Shape = shape
        self.doc.recompute()
        floors = []
        for i, face in enumerate(shape.Faces):
            c = face.CenterOfMass
            if (abs(c.z - 5.0) < 1e-6 and abs(face.normalAt(0, 0).z - 1.0) < 1e-6
                    and abs(face.Area - 400.0) < 1e-3):
                floors.append(["Bloco", f"Face{i + 1}"])
        tool6 = self._make_tool(6.0, "EM-0600 ord", 31)
        p = opp.default_parameters(tool6.Proxy.get_tool_data(tool6), tpv.stock_context_for_setup(self.setup))
        p["passes"].update({"multiple_depths": True, "max_stepdown": 2.0, "stepover": 4.0})
        seqs = {}
        for order in ("by_region", "by_depth"):
            pp = opp.merge_parameters(p)
            pp["passes"]["depth_order"] = order
            o = camdoc.add_operation(self.doc, "mill_pocket_2d", job=self.job, setup=self.setup, tool=tool6, parameters=pp)
            o.Proxy.set_geometry(o, {"contour": {"refs": floors}})
            rr = tpv.generate_operation(o)
            self.assertTrue(rr["ok"], rr.get("error"))
            seq = [(round(m["z"], 2), "L" if m["x"] < 0 else "R")
                   for m in rr["moves"] if m["type"] == "cut"]
            # comprime sequência de símbolos
            comp = []
            for item in seq:
                if not comp or comp[-1][0] != item[0]:
                    comp.append([item[0], item[1]])
                elif comp[-1][1] != item[1]:
                    comp[-1][1] += item[1]
            seqs[order] = [tuple(c) for c in comp]
        self.assertNotEqual(seqs["by_region"], seqs["by_depth"])
        # Simplificação remove pontos colineares além da tolerância.
        line = [(float(i), 0.0) for i in range(11)]
        self.assertLess(len(tpv._simplify_path(line, 0.01, False)), 11)

    def test_loteB_tabs_taper_extensions_and_rest(self):
        base_link = {"lead_in_type": "none", "lead_out_type": "none", "ramp_type": "none", "overlap": 0.0}
        base_pass = {"multiple_depths": False, "finish_passes": 1, "stock_to_leave_radial": 0.0,
                     "stock_to_leave_axial": 0.0, "tolerance": 0.0, "smoothing": 0,
                     "radial_rough_passes": 1, "bottom_finish_passes": 0, "spring_pass": False}
        # Abas: altura e forma alteram levantamentos; quantidade/posição alteram onde levanta.
        shapes = {}
        for shape, count, height in (("rect", 2, 2.0), ("round", 2, 2.0), ("triangular", 2, 2.0),
                                     ("rect", 4, 2.0), ("rect", 2, 4.0)):
            op = self._new_op(passes=dict(base_pass), linking=dict(base_link))
            rp = {"tabs": True, "tab_mode": "count", "tab_count": count, "tab_width": 4.0,
                  "tab_height": height, "tab_shape": shape, "tab_angle": 0.0}
            res = self._params(op, passes=rp)
            self.assertTrue(res["ok"], res.get("error"))
            shapes[(shape, count, height)] = [(m["type"], round(m["x"], 2), round(m["y"], 2), round(m["z"], 2))
                                              for m in res["moves"] if m["type"] in ("cut", "plunge", "ramp")]
            if shape == "rect" and count == 2 and height == 2.0:
                # Levanta até z = fundo (-11) + altura (2) = -9.
                self.assertTrue(any(abs(m["z"] - (-9.0)) < 1e-3 for m in res["moves"]), res["levels"])
        self.assertNotEqual(shapes[("rect", 2, 2.0)], shapes[("round", 2, 2.0)])
        self.assertNotEqual(shapes[("rect", 2, 2.0)], shapes[("triangular", 2, 2.0)])
        self.assertNotEqual(len(shapes[("rect", 2, 2.0)]), len(shapes[("rect", 4, 2.0)]))
        self.assertNotEqual(shapes[("rect", 2, 2.0)], shapes[("rect", 2, 4.0)])
        # Modo posições e aviso de posição inválida.
        op = self._new_op(passes=dict(base_pass), linking=dict(base_link))
        r_pos = self._params(op, passes={"tabs": True, "tab_mode": "positions",
                                         "tab_positions": "0, 180, xyz", "tab_width": 5.0, "tab_height": 2.0})
        self.assertTrue(r_pos["ok"], r_pos.get("error"))
        self.assertTrue(any("aba inválida" in w for w in r_pos["warnings"]), r_pos["warnings"])
        # Taper: níveis mais fundos ficam com offset menor (parede inclinada).
        op = self._new_op(passes={"multiple_depths": True, "max_stepdown": 4.0, "taper_angle": 10.0,
                                  "finish_passes": 1, "stock_to_leave_radial": 0.0, "stock_to_leave_axial": 0.0},
                          linking=dict(base_link))
        rt = self._params(op)
        self.assertTrue(rt["ok"], rt.get("error"))
        xs_by_z = {}
        for m in rt["moves"]:
            if m["type"] == "cut":
                xs_by_z.setdefault(round(m["z"], 2), []).append(abs(m["x"]))
        zs = sorted(xs_by_z, reverse=True)
        self.assertGreaterEqual(len(zs), 2)
        self.assertGreater(max(xs_by_z[zs[0]]), max(xs_by_z[zs[-1]]) + 0.5)
        # Rest machining: passe extra mais afastado com a ferramenta anterior maior.
        op = self._new_op(passes=dict(base_pass), linking=dict(base_link))
        r0 = self._params(op)
        max0 = max(abs(m["x"]) for m in r0["moves"] if m["type"] == "cut")
        r_rest = self._params(op, passes={"rest_machining": True, "rest_tool_diameter": 16.0})
        self.assertTrue(r_rest["ok"], r_rest.get("error"))
        maxr = max(abs(m["x"]) for m in r_rest["moves"] if m["type"] == "cut")
        self.assertGreater(maxr, max0 + 2.5)
        # Extensão tangencial em contorno aberto.
        opath = self.doc.addObject("Part::Feature", "CaminhoAberto")
        opath.Shape = Part.makePolygon([App.Vector(10.0, 5.0, 10.0), App.Vector(40.0, 5.0, 10.0),
                                        App.Vector(40.0, 25.0, 10.0)])
        self.doc.recompute()
        refs = [["CaminhoAberto", f"Edge{i + 1}"] for i in range(len(opath.Shape.Edges))]
        op = self._new_op(passes=dict(base_pass), linking=dict(base_link))
        op.Proxy.set_geometry(op, {"contour": {"refs": refs}})
        r_ext0 = self._params(op)
        self.assertTrue(r_ext0["ok"], r_ext0.get("error"))
        r_ext = self._params(op, passes={"open_extension_start": 3.0, "open_extension_end": 4.0})
        self.assertTrue(r_ext["ok"], r_ext.get("error"))
        def bounds(res):
            pts = [(m["x"], m["y"]) for m in res["moves"] if m["type"] == "cut"]
            return (min(p[0] for p in pts), max(p[0] for p in pts),
                    min(p[1] for p in pts), max(p[1] for p in pts))
        b0, b1 = bounds(r_ext0), bounds(r_ext)
        self.assertLess(b1[0], b0[0] - 1.0, (b0, b1))
        self.assertGreater(b1[3], b0[3] + 1.0, (b0, b1))

    def test_loteC_pocket_patterns_stepover_bounds_stock_boundary_and_facear(self):
        # Cavidade 30x20 no bloco com ferramenta Ø6.
        base = Part.makeBox(60.0, 40.0, 10.0)
        pocket = Part.makeBox(30.0, 20.0, 5.0, App.Vector(15.0, 10.0, 5.0))
        shape = base.cut(pocket)
        self.box.Shape = shape
        self.doc.recompute()
        floor = None
        for i, face in enumerate(shape.Faces):
            c = face.CenterOfMass
            if abs(c.z - 5.0) < 1e-6 and abs(face.normalAt(0, 0).z - 1.0) < 1e-6:
                floor = ["Bloco", f"Face{i + 1}"]
        tool6 = self._make_tool(6.0, "EM-0600 C", 40)
        p = opp.default_parameters(tool6.Proxy.get_tool_data(tool6), tpv.stock_context_for_setup(self.setup))
        p["passes"].update({"multiple_depths": False, "stepover": 4.0, "bottom_finish_passes": 0})

        def make(extra_pass=None, extra_geom=None):
            pp = opp.merge_parameters(p)
            if extra_pass:
                pp["passes"].update(extra_pass)
            o = camdoc.add_operation(self.doc, "mill_pocket_2d", job=self.job, setup=self.setup, tool=tool6, parameters=pp)
            geom = {"contour": {"refs": [floor]}}
            if extra_geom:
                geom.update(extra_geom)
            o.Proxy.set_geometry(o, geom)
            rr = tpv.generate_operation(o)
            return o, rr

        _, base_r = make()
        self.assertTrue(base_r["ok"], base_r.get("error"))
        # Limites de passo lateral (mín/máx) afetam a trajetória.
        _, max_r = make({"stepover_max": 2.0})
        self.assertTrue(max_r["ok"], max_r.get("error"))
        self.assertGreater(max_r["loops"], base_r["loops"])
        _, s2_r = make({"stepover": 2.0})
        _, min_r = make({"stepover": 2.0, "stepover_min": 3.5})
        self.assertTrue(min_r["ok"], min_r.get("error"))
        self.assertLess(min_r["loops"], s2_r["loops"])
        self.assertAlmostEqual(min_r["cut_length"], make({"stepover": 3.5})[1]["cut_length"], places=2)
        # Padrões: espiral/morph diferem do deslocamento e entre si.
        _, spiral_r = make({"pocket_pattern": "spiral"})
        _, morph_r = make({"pocket_pattern": "morph"})
        self.assertTrue(spiral_r["ok"] and morph_r["ok"], (spiral_r.get("error"), morph_r.get("error")))
        self.assertTrue(any(m["type"] == "link" for m in spiral_r["moves"]), spiral_r["moves"][:8])
        self.assertNotEqual(base_r["moves"], spiral_r["moves"])
        self.assertNotEqual(spiral_r["moves"], morph_r["moves"])
        # Contorno do bruto (Fusion "Stock contours"): usina a interseção cavidade ∩ contorno.
        # Contorno 20x12 (WCS) dentro da cavidade 30x20: o centro da ferramenta chega até o
        # contorno (sem sobrar material) e nenhum laço é descartado.
        area = self.doc.addObject("Part::Feature", "BrutoCavidade")
        area.Shape = Part.makePlane(20.0, 12.0, App.Vector(20.0, 14.0, 10.0))
        self.doc.recompute()
        _, sb_r = make(extra_geom={"stock_boundary": {"refs": [["BrutoCavidade", "Face1"]]}})
        self.assertTrue(sb_r["ok"], sb_r.get("error"))
        self.assertFalse(any("omitido" in w for w in sb_r["warnings"]), sb_r["warnings"])
        cuts = [m for m in sb_r["moves"] if m["type"] in ("cut", "ramp", "plunge")]
        for m in cuts:
            self.assertTrue(-10.0 - 1e-3 <= m["x"] <= 10.0 + 1e-3, m)
            self.assertTrue(-6.0 - 1e-3 <= m["y"] <= 6.0 + 1e-3, m)
        self.assertAlmostEqual(max(m["x"] for m in cuts), 10.0, places=2)
        self.assertAlmostEqual(min(m["y"] for m in cuts), -6.0, places=2)
        # Contorno do bruto cruzando a parede da cavidade (x de 0 a 25 no WCS, além da parede x=15):
        # do lado da parede a ferramenta respeita a parede (x <= 12); do lado aberto vai até x=0.
        area2 = self.doc.addObject("Part::Feature", "BrutoCavidade2")
        area2.Shape = Part.makePlane(25.0, 40.0, App.Vector(30.0, 0.0, 10.0))
        self.doc.recompute()
        _, sb2 = make(extra_geom={"stock_boundary": {"refs": [["BrutoCavidade2", "Face1"]]}})
        self.assertTrue(sb2["ok"], sb2.get("error"))
        cuts2 = [m for m in sb2["moves"] if m["type"] in ("cut", "ramp", "plunge")]
        self.assertTrue(cuts2)
        self.assertAlmostEqual(max(m["x"] for m in cuts2), 12.0, places=2)
        self.assertAlmostEqual(min(m["x"] for m in cuts2), 0.0, places=2)
        self.assertAlmostEqual(max(m["y"] for m in cuts2), 7.0, places=2)

        # Facear: ângulo do passe e extensão além do bruto.
        params = opp.default_parameters(tool6.Proxy.get_tool_data(tool6), tpv.stock_context_for_setup(self.setup))
        params["passes"].update({"stepover": 4.0, "multiple_depths": True, "max_stepdown": 2.0,
                                 "pass_angle": 0.0, "stock_extension": 2.0})
        o = camdoc.add_operation(self.doc, "mill_face", job=self.job, setup=self.setup, tool=tool6, parameters=params)
        r0 = tpv.generate_operation(o)
        self.assertTrue(r0["ok"], r0.get("error"))
        max_x0 = max(abs(m["x"]) for m in r0["moves"] if m["type"] == "cut")
        pp = opp.merge_parameters(params)
        pp["passes"]["stock_extension"] = 10.0
        o.Proxy.set_parameters(o, pp)
        r_ext = tpv.generate_operation(o)
        self.assertGreater(max(abs(m["x"]) for m in r_ext["moves"] if m["type"] == "cut"), max_x0 + 7.0)
        pp["passes"]["stock_extension"] = 2.0
        pp["passes"]["pass_angle"] = 45.0
        o.Proxy.set_parameters(o, pp)
        r_ang = tpv.generate_operation(o)
        self.assertTrue(r_ang["ok"], r_ang.get("error"))
        cuts = [m for m in r_ang["moves"] if m["type"] == "cut"]
        self.assertTrue(cuts)
        # Com 45°, os passes têm componente X e Y variando (não são apenas horizontais).
        slopes = []
        all_moves = r_ang["moves"]
        for i, m in enumerate(all_moves):
            if m["type"] != "cut":
                continue
            for j in range(i - 1, max(-1, i - 6), -1):
                a = all_moves[j]
                if abs(a["z"] - m["z"]) < 1e-6 and a["type"] in ("plunge", "link", "cut"):
                    dx, dy = m["x"] - a["x"], m["y"] - a["y"]
                    if abs(dx) + abs(dy) > 1e-3:
                        slopes.append(abs(dy) / max(abs(dx), 1e-9))
                    break
        self.assertTrue(slopes and any(0.5 < sl < 2.0 for sl in slopes), slopes[:5])

    def test_loteE_trace_engrave_and_adaptive(self):
        curve = self.doc.addObject("Part::Feature", "Curva3D")
        curve.Shape = Part.makePolygon([App.Vector(10.0, 5.0, 5.0), App.Vector(20.0, 8.0, 7.0),
                                        App.Vector(35.0, 5.0, 5.0)])
        self.doc.recompute()
        refs = [["Curva3D", f"Edge{i + 1}"] for i in range(len(curve.Shape.Edges))]
        base_params = opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool),
                                             tpv.stock_context_for_setup(self.setup))
        # Trace 3D segue a curva com offset em Z.
        p = opp.merge_parameters(base_params)
        p["passes"]["trace_offset"] = 1.0
        ot = camdoc.add_operation(self.doc, "mill_trace", job=self.job, setup=self.setup, tool=self.tool, parameters=p)
        ot.Proxy.set_geometry(ot, {"contour": {"refs": refs}})
        rt = tpv.generate_operation(ot)
        self.assertTrue(rt["ok"], rt.get("error"))
        cut_zs = sorted({round(m["z"], 2) for m in rt["moves"] if m["type"] == "cut"})
        # Pontos globais z=5/7 -> WCS -6/-4, + offset 1 => -5/-3.
        self.assertEqual(cut_zs, [-5.0, -3.0])
        p["passes"]["trace_offset"] = -1.0
        ot.Proxy.set_parameters(ot, p)
        rt2 = tpv.generate_operation(ot)
        self.assertEqual(sorted({round(m["z"], 2) for m in rt2["moves"] if m["type"] == "cut"}), [-7.0, -5.0])

        # Engrave: profundidade, passes e largura (limite da ponta) afetam Z.
        pe = opp.merge_parameters(base_params)
        pe["passes"].update({"engrave_depth": 0.4, "engrave_passes": 2, "engrave_width": 0.0})
        oe = camdoc.add_operation(self.doc, "mill_engrave", job=self.job, setup=self.setup, tool=self.tool, parameters=pe)
        oe.Proxy.set_geometry(oe, {"contour": {"refs": refs}})
        re = tpv.generate_operation(oe)
        self.assertTrue(re["ok"], re.get("error"))
        self.assertEqual(len(re["levels"]), 2)
        # Topo do modelo no WCS = -1; 2 passes => -1.2 e -1.4.
        self.assertAlmostEqual(re["levels"][0], -1.2, places=3)
        self.assertAlmostEqual(re["levels"][1], -1.4, places=3)
        pe["passes"].update({"engrave_depth": 1.0, "engrave_passes": 1, "engrave_width": 0.6})
        oe.Proxy.set_parameters(oe, pe)
        rew = tpv.generate_operation(oe)
        self.assertTrue(rew["ok"], rew.get("error"))
        # Largura 0.6 com ponta 90° limita a profundidade a 0.3 mm.
        self.assertAlmostEqual(rew["levels"][0], -1.3, places=3)
        self.assertTrue(any("limitada" in w for w in rew["warnings"]), rew["warnings"])

        # Adaptive 2D em cavidade: carga radial controla passo/laços e há ligação contínua.
        base = Part.makeBox(60.0, 40.0, 10.0)
        pocket = Part.makeBox(30.0, 20.0, 5.0, App.Vector(15.0, 10.0, 5.0))
        shape = base.cut(pocket)
        self.box.Shape = shape
        self.doc.recompute()
        floor = None
        for i, face in enumerate(shape.Faces):
            c = face.CenterOfMass
            if abs(c.z - 5.0) < 1e-6 and abs(face.normalAt(0, 0).z - 1.0) < 1e-6:
                floor = ["Bloco", f"Face{i + 1}"]
        tool6 = self._make_tool(6.0, "EM-0600 adapt", 50)
        pa = opp.default_parameters(tool6.Proxy.get_tool_data(tool6), tpv.stock_context_for_setup(self.setup))
        pa["passes"].update({"adaptive_load": 40.0, "multiple_depths": False, "stock_to_leave_radial": 0.0})
        oa = camdoc.add_operation(self.doc, "mill_adaptive", job=self.job, setup=self.setup, tool=tool6, parameters=pa)
        oa.Proxy.set_geometry(oa, {"contour": {"refs": [floor]}})
        ra = tpv.generate_operation(oa)
        self.assertTrue(ra["ok"], ra.get("error"))
        self.assertAlmostEqual(ra["adaptive_spacing"], 2.4, places=3)
        self.assertGreaterEqual(ra["loops"], 2)
        self.assertTrue(any(m["type"] == "link" for m in ra["moves"]))
        self.assertTrue(all(m["z"] >= -1e3 for m in ra["moves"]))
        pa["passes"]["adaptive_load"] = 20.0
        oa.Proxy.set_parameters(oa, pa)
        ra2 = tpv.generate_operation(oa)
        self.assertTrue(ra2["ok"], ra2.get("error"))
        self.assertAlmostEqual(ra2["adaptive_spacing"], 1.2, places=3)
        self.assertGreater(ra2["loops"], ra["loops"])
        pa["passes"]["adaptive_load"] = 95.0
        oa.Proxy.set_parameters(oa, pa)
        rb = tpv.generate_operation(oa)
        self.assertFalse(rb["ok"])


    def test_p5_adaptive_area_multiple_regions_islands_and_fallback(self):
        from fcam import area_adaptive as aa
        # Duas cavidades, uma delas com ilha no fundo.
        base = Part.makeBox(80.0, 40.0, 10.0)
        p1 = Part.makeBox(24.0, 24.0, 5.0, App.Vector(8.0, 8.0, 5.0))
        p2 = Part.makeBox(24.0, 24.0, 5.0, App.Vector(48.0, 8.0, 5.0))
        isl = Part.makeBox(6.0, 6.0, 5.0, App.Vector(17.0, 17.0, 5.0))
        shape = base.cut(p1).cut(p2).fuse(isl)
        self.box.Shape = shape
        self.doc.recompute()
        floors = []
        for i, face in enumerate(shape.Faces):
            c = face.CenterOfMass
            if abs(c.z - 5.0) < 1e-5 and face.normalAt(0, 0).z > 0.99:
                floors.append(["Bloco", f"Face{i + 1}"])
        self.assertGreaterEqual(len(floors), 2, floors)
        tool6 = self._make_tool(6.0, "EM-0600 area", 60)
        pa = opp.default_parameters(tool6.Proxy.get_tool_data(tool6), tpv.stock_context_for_setup(self.setup))
        pa["passes"].update({"adaptive_load": 40.0, "multiple_depths": False,
                             "stock_to_leave_radial": 0.0, "tolerance": 0.05})
        pa["geometry"]["direction"] = "climb"
        oa = camdoc.add_operation(self.doc, "mill_adaptive", job=self.job, setup=self.setup,
                                  tool=tool6, parameters=pa)
        oa.Proxy.set_geometry(oa, {"contour": {"refs": floors}})
        ra = tpv.generate_operation(oa)
        self.assertTrue(ra["ok"], ra.get("error"))
        self.assertEqual(ra["cavities"], 2, ra)
        self.assertEqual(ra["islands"], 1, ra)
        cuts = [m for m in ra["moves"] if m["type"] == "cut"]
        self.assertTrue(cuts)
        # Cobre as duas regiões (WCS centrado em x=40, y=20).
        self.assertLess(min(m["x"] for m in cuts), -12.0)
        self.assertGreater(max(m["x"] for m in cuts), 12.0)
        if aa.available():
            self.assertEqual(ra.get("adaptive_backend"), "area", ra)
            self.assertGreater(ra.get("links", 0), 0)
            # Nenhum corte invade a ilha (x global 17..23, y 17..23 -> WCS -23..-17, -3..3)
            # com o raio da ferramenta (3 mm), tolerância de 0,1 mm.
            ix0, ix1, iy0, iy1 = -23.0, -17.0, -3.0, 3.0
            for m in cuts:
                x, y = m["x"], m["y"]
                dx = max(ix0 - x, 0.0, x - ix1)
                dy = max(iy0 - y, 0.0, y - iy1)
                self.assertGreaterEqual(math.hypot(dx, dy), 2.9, (m, math.hypot(dx, dy)))
        else:
            self.assertEqual(ra.get("adaptive_backend"), "offset_fallback")
            self.assertTrue(any("indisponível" in w for w in ra["warnings"]), ra["warnings"])
        # Fallback forçado (sem area) avisa e ainda gera percursos.
        orig = aa.available
        try:
            aa.available = lambda: False  # type: ignore
            rb = tpv.generate_operation(oa)
            self.assertTrue(rb["ok"], rb.get("error"))
            self.assertEqual(rb.get("adaptive_backend"), "offset_fallback")
            self.assertTrue(any("indisponível" in w for w in rb["warnings"]), rb["warnings"])
        finally:
            aa.available = orig


class DrillToolpathTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.doc = App.newDocument("FcamDrillTest")
        self.catalog = ToolCatalog(user_path=Path(self.tmp.name) / "user.fctools")
        box = Part.makeBox(60.0, 40.0, 10.0)
        hole1 = Part.makeCylinder(3.0, 12.0, App.Vector(15.0, 20.0, -1.0))
        hole2 = Part.makeCylinder(5.0, 12.0, App.Vector(42.0, 20.0, -1.0))
        plate = box.cut(hole1.fuse(hole2))
        self.plate = self.doc.addObject("Part::Feature", "Placa")
        self.plate.Shape = plate
        self.doc.recompute()
        self.job = camdoc.create_job(self.doc)
        self.setup = camdoc.add_setup(self.doc, self.job, model=self.plate, stock=(64.0, 44.0, 12.0))
        self.setup.StockMode = "RelativeBox"
        self.setup.StockTopOffset = 1.0
        self.setup.StockSideOffset = 2.0
        self.setup.StockBottomOffset = 1.0
        self.catalog_tool = self.catalog.all_tools()[10]  # DR-0600, T11
        self.tool = camdoc.add_tool(self.doc, self.catalog_tool, self.job)
        top_face = None
        for i, face in enumerate(plate.Faces):
            if abs(face.CenterOfMass.z - 10.0) < 1e-6 and abs(face.normalAt(0, 0).z - 1.0) < 1e-6:
                top_face = f"Face{i + 1}"
                break
        self.top_face = top_face

    def tearDown(self):
        if self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)
        self.tmp.cleanup()

    def test_detect_holes_from_face_and_circular_edge(self):
        holes = tpv.detect_holes(self.doc, [["Placa", self.top_face]])
        self.assertEqual([h["diameter"] for h in holes], [6.0, 10.0], holes)
        self.assertEqual([(h["x"], h["y"]) for h in holes], [(15.0, 20.0), (42.0, 20.0)])
        self.assertTrue(all(abs(h["top_z"] - 10.0) < 1e-6 for h in holes))
        # Aresta circular de um dos furos também identifica o furo.
        edge_ref = None
        for i, edge in enumerate(self.plate.Shape.Edges):
            curve = getattr(edge, "Curve", None)
            if curve is not None and hasattr(curve, "Radius") and abs(curve.Radius - 3.0) < 1e-6:
                edge_ref = f"Edge{i + 1}"
                break
        self.assertIsNotNone(edge_ref)
        single = tpv.detect_holes(self.doc, [["Placa", edge_ref]])
        self.assertEqual(len(single), 1)
        self.assertAlmostEqual(single[0]["diameter"], 6.0, places=3)
        # Sem faces/arestas circulares não há furos.
        self.assertEqual(tpv.detect_holes(self.doc, []), [])
        self.assertEqual(tpv.detect_holes(self.doc, [["Placa", "Face999"]]), [])

    def _drill_op(self, d_min=0.0, d_max=1000.0):
        params = opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool),
                                        tpv.stock_context_for_setup(self.setup))
        op = camdoc.add_operation(self.doc, "mill_drill", job=self.job, setup=self.setup, tool=self.tool, parameters=params)
        holes = tpv.detect_holes(self.doc, [["Placa", self.top_face]])
        op.Proxy.set_geometry(op, {
            "holes_source": {"refs": [["Placa", self.top_face]]},
            "holes": holes, "diameter_min": d_min, "diameter_max": d_max,
        })
        return op

    def test_generate_drill_with_diameter_filter(self):
        op = self._drill_op(5.0, 8.0)  # pega só o furo Ø6
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        self.assertEqual(op.Status, "Gerada")
        self.assertEqual(res["kind"], "mill_drill")
        self.assertEqual(res["holes"], 1)
        self.assertEqual([h["diameter"] for h in res["hole_list"]], [6.0])
        moves = res["moves"]
        self.assertEqual([m["type"] for m in moves[:4]], ["rapid", "rapid", "plunge", "plunge"])
        self.assertEqual(res["origin"], [30.0, 20.0, 11.0])
        # Furo em (15,20) => WCS (-15, 0); movimento de furação vai do topo (-1) ao fundo (-11)
        drill_moves = [m for m in moves if m["type"] == "plunge"]
        self.assertEqual([(m["x"], m["y"]) for m in drill_moves], [(-15.0, 0.0), (-15.0, 0.0)])
        self.assertEqual([m["z"] for m in drill_moves], [-1.0, -11.0])
        # Sem filtro: os dois furos (Ø6 e Ø10)
        op2 = self._drill_op(0.0, 1000.0)
        res2 = tpv.generate_operation(op2)
        self.assertTrue(res2["ok"], res2.get("error"))
        self.assertEqual(res2["holes"], 2)
        self.assertEqual(sorted(h["diameter"] for h in res2["hole_list"]), [6.0, 10.0])
        # Faixa que não contém nenhum furo => erro claro, sem trajetória.
        op3 = self._drill_op(7.0, 9.0)
        res3 = tpv.generate_operation(op3)
        self.assertFalse(res3["ok"])
        self.assertIn("faixa de diâmetro", res3["error"].lower())
        self.assertEqual(op3.Status, "Erro")
        self.assertEqual(op3.ToolpathJson, "[]")
        # Sem seleção => erro claro.
        op4 = camdoc.add_operation(self.doc, "mill_drill", job=self.job, setup=self.setup, tool=self.tool)
        res4 = tpv.generate_operation(op4)
        self.assertFalse(res4["ok"])
        self.assertIn("furação", res4["error"].lower())

    def test_generate_drill_with_entry_and_exit_points(self):
        op = self._drill_op(5.0, 8.0)
        params = op.Proxy.get_parameters(op)
        params["linking"]["entry"] = {"mode": "absolute", "x": -20.0, "y": 3.5, "z": 0.0}
        params["linking"]["exit"] = {
            "mode": "point", "x": 18.0, "y": 4.0, "z": 0.0,
            "ref": ["Placa", "Vertex1"], "label": "Placa · canto",
        }
        op.Proxy.set_parameters(op, params)
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        moves = res["moves"]
        clearance = opp.resolved_heights(opp.merge_parameters(params),
                                         tpv.stock_context_for_setup(self.setup))["clearance"]
        # Entrada: rápido no plano de clearance antes do primeiro furo.
        self.assertEqual((moves[0]["type"], moves[0]["x"], moves[0]["y"], moves[0]["z"]),
                         ("rapid", -20.0, 3.5, clearance))
        # Furo Ø6 em WCS (-15, 0): continua sendo furado.
        plunges = [m for m in moves if m["type"] == "plunge"]
        self.assertEqual(len(plunges), 2)
        self.assertEqual((plunges[0]["x"], plunges[0]["y"]), (-15.0, 0.0))
        # Saída: termina no ponto escolhido no plano de clearance.
        self.assertEqual((moves[-1]["type"], moves[-1]["x"], moves[-1]["y"], moves[-1]["z"]),
                         ("rapid", 18.0, 4.0, clearance))

    def test_unsupported_family_generation_message(self):
        # Estratégia de fio exige setup de fio (Wire); em setup de fresamento falha claro.
        params = opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool))
        op = camdoc.add_operation(self.doc, "wire_contour", job=self.job, setup=self.setup, tool=self.tool, parameters=params)
        res = tpv.generate_operation(op)
        self.assertFalse(res["ok"])
        self.assertIn("Setup do tipo Fio", res["error"])

    def test_cylindrical_face_detection_same_diameter_and_depth(self):
        # Face cilíndrica do furo Ø6 detecta o furo com topo e fundo pela geometria.
        cyl_ref = None
        for i, face in enumerate(self.plate.Shape.Faces):
            surf = getattr(face, "Surface", None)
            if surf is not None and hasattr(surf, "Radius") and abs(float(surf.Radius) - 3.0) < 1e-6:
                cyl_ref = ["Placa", f"Face{i + 1}"]
                break
        self.assertIsNotNone(cyl_ref)
        holes = tpv.detect_holes(self.doc, [cyl_ref])
        self.assertEqual(len(holes), 1)
        self.assertAlmostEqual(holes[0]["diameter"], 6.0, places=3)
        self.assertAlmostEqual(holes[0]["top_z"], 10.0, places=3)
        self.assertAlmostEqual(holes[0]["bottom_z"], 0.0, places=3)
        # "Selecionar mesmo diâmetro": cria uma segunda placa com dois furos Ø6 e um Ø10.
        doc2 = App.newDocument("FcamSameDiamTest")
        try:
            box = Part.makeBox(70.0, 40.0, 10.0)
            h1 = Part.makeCylinder(3.0, 12.0, App.Vector(15.0, 20.0, -1.0))
            h2 = Part.makeCylinder(3.0, 12.0, App.Vector(35.0, 20.0, -1.0))
            h3 = Part.makeCylinder(5.0, 12.0, App.Vector(55.0, 20.0, -1.0))
            plate = doc2.addObject("Part::Feature", "Placa2")
            plate.Shape = box.cut(h1.fuse(h2).fuse(h3))
            doc2.recompute()
            same = tpv.detect_same_diameter_holes(doc2, 6.0)
            self.assertEqual(len(same), 2)
            self.assertEqual(sorted((round(h["x"]), round(h["y"])) for h in same), [(15, 20), (35, 20)])
            self.assertTrue(all(abs(h["bottom_z"] - 0.0) < 1e-6 for h in same))
        finally:
            if doc2.Name in App.listDocuments():
                App.closeDocument(doc2.Name)

    def _as_tap(self):
        """Troca a ferramenta do teste por um macho (G84 exige tipo tap + passo)."""
        td = dict(self.tool.Proxy.get_tool_data(self.tool))
        td.update({"type": "tap", "pitch": 1.0})
        self.tool.Proxy.apply_tool_data(self.tool, td)

    def test_drill_cycles_and_tip_through(self):
        ctx = tpv.stock_context_for_setup(self.setup)
        heights = opp.resolved_heights(opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool), ctx), ctx, setup=self.setup)
        retract = heights["retract"]

        def gen(cycle, **extra):
            op = self._drill_op(5.0, 8.0)  # apenas Ø6
            params = op.Proxy.get_parameters(op)
            params["passes"]["drill_cycle"] = cycle
            params["passes"]["peck_depth"] = 2.0
            params["passes"]["chip_break_retract"] = 1.0
            params["passes"].update(extra)
            op.Proxy.set_parameters(op, params)
            res = tpv.generate_operation(op)
            self.assertTrue(res["ok"], res.get("error"))
            self.assertTrue(all(m["z"] >= retract - 1e-6 for m in res["moves"] if m["type"] == "rapid"))
            return res, params

        base_res, _ = gen("drill")
        self.assertEqual(base_res["cycle"], "drill")
        base_plunges = [m for m in base_res["moves"] if m["type"] == "plunge"]
        self.assertEqual([round(m["z"], 3) for m in base_plunges], [-1.0, -11.0])

        chip_res, _ = gen("chip_break")
        self.assertEqual(chip_res["cycle"], "chip_break")
        chip_plunges = [m for m in chip_res["moves"] if m["type"] == "plunge"]
        self.assertGreater(len(chip_plunges), len(base_plunges))
        # Quebra-cavaco: pequenas retrações entre os piques (abaixo do plano de retração).
        small_retracts = [m for m in chip_res["moves"] if m["type"] == "retract" and m["z"] < retract - 1e-6]
        self.assertTrue(small_retracts)

        peck_res, _ = gen("peck")
        self.assertEqual(peck_res["cycle"], "peck")
        peck_plunges = [m for m in peck_res["moves"] if m["type"] == "plunge"]
        self.assertGreater(len(peck_plunges), len(base_plunges))
        peck_rets = [m for m in peck_res["moves"] if m["type"] == "retract" and abs(m["z"] - retract) < 1e-6]
        self.assertGreaterEqual(len(peck_rets), 3)
        self.assertAlmostEqual(min(m["z"] for m in peck_plunges), -11.0, places=3)

        original = dict(self.tool.Proxy.get_tool_data(self.tool))
        self._as_tap()
        try:
            tap_res, _ = gen("tap")
        finally:
            self.tool.Proxy.apply_tool_data(self.tool, original)
        self.assertEqual(tap_res["cycle"], "tap")
        self.assertTrue(any(m["type"] == "tap" for m in tap_res["moves"]))
        tap_ups = [m for m in tap_res["moves"] if m["type"] == "tap"]
        self.assertTrue(tap_ups and abs(tap_ups[-1]["z"] - (-1.0)) < 1e-6)

        # Ponta atravessa o fundo: acrescenta comprimento da ponta (raio/tan(118°/2)) além de z=0 (WCS -11).
        tip_res, _ = gen("drill", drill_tip_through=True)
        tip_plunges = [m for m in tip_res["moves"] if m["type"] == "plunge"]
        tip_bottom = min(m["z"] for m in tip_plunges)
        expected_extra = 3.0 / math.tan(math.radians(118.0 / 2.0))
        self.assertAlmostEqual(tip_bottom, -11.0 - expected_extra, places=3)


    def test_loteD_dwell_order_cycles_and_templates(self):
        from fcam import post
        op = self._drill_op()
        params = op.Proxy.get_parameters(op)
        params["passes"].update({"dwell_time": 0.5, "drill_order": "shortest"})
        params["linking"]["entry"] = {"mode": "absolute", "x": 12.0, "y": 0.0, "z": 0.0}
        op.Proxy.set_parameters(op, params)
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        self.assertEqual(res["holes"], 2)
        self.assertEqual([round(h["x"], 2) for h in res["hole_list"]], [12.0, -15.0])
        self.assertTrue(any(m["type"] == "dwell" and abs(m["z"] - (-11.0)) < 1e-3 for m in res["moves"]))
        text = post.fanuc_gcode(op)
        self.assertIn("P500", text)
        # Modelo spot_drill aplica ciclo furar + temporização mesmo com dwell 0.
        params["passes"]["dwell_time"] = 0.0
        params["passes"]["drill_template"] = "spot_drill"
        op.Proxy.set_parameters(op, params)
        res_spot = tpv.generate_operation(op)
        self.assertTrue(res_spot["ok"], res_spot.get("error"))
        self.assertTrue(any(m["type"] == "dwell" for m in res_spot["moves"]))
        self.assertIn("P500", post.fanuc_gcode(op))
        # Ciclos alargar/mandrilar/escarear e seus parâmetros.
        params["passes"]["drill_template"] = "custom"
        for cycle, code, dwell in (("ream", "G85", 0.0), ("bore", "G86", 0.0), ("bore", "G89", 0.25),
                                   ("counterbore", "G82", 0.25), ("tap", "G84", 0.0)):
            params["passes"].update({"drill_cycle": cycle, "dwell_time": dwell})
            op.Proxy.set_parameters(op, params)
            original = dict(self.tool.Proxy.get_tool_data(self.tool))
            if cycle == "tap":
                self._as_tap()
            try:
                rr = tpv.generate_operation(op)
                self.assertTrue(rr["ok"], (cycle, rr.get("error")))
                txt = post.fanuc_gcode(op)
            finally:
                self.tool.Proxy.apply_tool_data(self.tool, original)
            if cycle == "tap":
                self.assertIn("M29 S", txt)
            self.assertIn(code, txt, (cycle, code))
        # Sobremetal de alargamento não altera a profundidade final.
        params["passes"].update({"drill_cycle": "ream", "ream_allowance": 0.0, "dwell_time": 0.0})
        op.Proxy.set_parameters(op, params)
        r0 = tpv.generate_operation(op)
        z0 = min(m["z"] for m in r0["moves"] if m["type"] == "plunge")
        params["passes"]["ream_allowance"] = 1.0
        op.Proxy.set_parameters(op, params)
        r1 = tpv.generate_operation(op)
        z1 = min(m["z"] for m in r1["moves"] if m["type"] == "plunge")
        self.assertAlmostEqual(z0, z1, places=3)  # sobremetal não aprofunda o furo
        # Escareamento: profundidade e diâmetro afetam trajetória/avisos.
        params["passes"].update({"drill_cycle": "counterbore", "ream_allowance": 0.0,
                                 "counterbore_depth": 0.0, "counterbore_diameter": 0.0, "dwell_time": 0.0})
        op.Proxy.set_parameters(op, params)
        rc0 = tpv.generate_operation(op)
        zc0 = min(m["z"] for m in rc0["moves"] if m["type"] == "plunge")
        params["passes"].update({"counterbore_depth": 2.0, "counterbore_diameter": 9.0})
        op.Proxy.set_parameters(op, params)
        rc1 = tpv.generate_operation(op)
        self.assertTrue(rc1["ok"], rc1.get("error"))
        zc1 = min(m["z"] for m in rc1["moves"] if m["type"] == "plunge")
        self.assertGreater(zc1, zc0 + 1.0)
        self.assertTrue(any("rebaixo" in w for w in rc1["warnings"]), rc1["warnings"])

    def test_drill_same_diameter_geometry_flag(self):
        # Usa uma placa com dois furos Ø6 e um Ø10; salvar uma única face Ø6 com same_diameter gera 2 furos.
        doc2 = App.newDocument("FcamDrillSameUi")
        try:
            box = Part.makeBox(70.0, 40.0, 10.0)
            h1 = Part.makeCylinder(3.0, 12.0, App.Vector(15.0, 20.0, -1.0))
            h2 = Part.makeCylinder(3.0, 12.0, App.Vector(35.0, 20.0, -1.0))
            h3 = Part.makeCylinder(5.0, 12.0, App.Vector(55.0, 20.0, -1.0))
            plate = doc2.addObject("Part::Feature", "Placa2")
            plate.Shape = box.cut(h1.fuse(h2).fuse(h3))
            doc2.recompute()
            job = camdoc.create_job(doc2)
            setup = camdoc.add_setup(doc2, job, model=plate, stock=(74.0, 44.0, 12.0))
            setup.StockMode = "RelativeBox"
            setup.StockTopOffset = 1.0
            setup.StockSideOffset = 2.0
            setup.StockBottomOffset = 1.0
            tool = camdoc.add_tool(doc2, self.catalog_tool, job, setup=setup)
            cyl_ref = None
            for i, face in enumerate(plate.Shape.Faces):
                surf = getattr(face, "Surface", None)
                if surf is not None and hasattr(surf, "Radius") and abs(float(surf.Radius) - 3.0) < 1e-6:
                    cyl_ref = ["Placa2", f"Face{i + 1}"]
                    break
            self.assertIsNotNone(cyl_ref)
            params = opp.default_parameters(tool.Proxy.get_tool_data(tool), tpv.stock_context_for_setup(setup))
            op = camdoc.add_operation(doc2, "mill_drill", job=job, setup=setup, tool=tool, parameters=params)
            op.Proxy.set_geometry(op, {
                "holes_source": {"refs": [cyl_ref]},
                "holes": tpv.detect_holes(doc2, [cyl_ref]),
                "diameter_min": 0.0, "diameter_max": 1000.0,
                "same_diameter": True,
            })
            res = tpv.generate_operation(op)
            self.assertTrue(res["ok"], res.get("error"))
            self.assertEqual(res["holes"], 2)
        finally:
            if doc2.Name in App.listDocuments():
                App.closeDocument(doc2.Name)

    def test_loteE_bore_circle_and_thread(self):
        ctx = tpv.stock_context_for_setup(self.setup)
        base = opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool), ctx)
        refs = [["Placa", self.top_face]]

        def make(kind, extra, geom=None):
            pp = opp.merge_parameters(base)
            pp["passes"].update(extra)
            o = camdoc.add_operation(self.doc, kind, job=self.job, setup=self.setup, tool=self.tool, parameters=pp)
            o.Proxy.set_geometry(o, geom or {"contour": {"refs": refs}})
            return o, tpv.generate_operation(o)

        # Bore helicoidal: diâmetro, passo e profundidade afetam a trajetória.
        o, r = make("mill_bore", {"bore_diameter": 12.0, "bore_pitch": 1.5, "bore_depth": 4.0})
        self.assertTrue(r["ok"], r.get("error"))
        self.assertEqual(r["holes"], 2)
        self.assertTrue(all(abs(z + 5.0) < 1e-3 for z in r["levels"]), r["levels"])
        moves1 = len([m for m in r["moves"] if m["type"] == "cut"])
        _, r2 = make("mill_bore", {"bore_diameter": 12.0, "bore_pitch": 0.75, "bore_depth": 4.0})
        self.assertGreater(len([m for m in r2["moves"] if m["type"] == "cut"]), moves1)
        _, r3 = make("mill_bore", {"bore_diameter": 16.0, "bore_pitch": 1.5, "bore_depth": 4.0})
        maxx3 = max(m["x"] for m in r3["moves"] if m["type"] == "cut")
        maxx1 = max(m["x"] for m in r["moves"] if m["type"] == "cut")
        self.assertGreater(maxx3, maxx1 + 1.0)
        _, bad = make("mill_bore", {"bore_diameter": 4.0, "bore_pitch": 1.0, "bore_depth": 4.0})
        self.assertFalse(bad["ok"])
        self.assertIn("menor que a ferramenta", bad["error"])

        # Circular (furo e pino): diâmetro, modo e offset afetam o raio do caminho.
        _, rc = make("mill_circle", {"circle_mode": "hole", "circle_diameter": 12.0, "circle_offset": 0.0},
                     geom={"contour": {"refs": [refs[0]]}})
        self.assertTrue(rc["ok"], rc.get("error"))
        self.assertAlmostEqual(rc["path_radius"], 3.0, places=3)
        center = rc["center"]
        radii = [math.hypot(m["x"] - center[0], m["y"] - center[1])
                 for m in rc["moves"] if m["type"] == "cut"]
        self.assertTrue(radii and all(abs(rr - 3.0) < 1e-2 for rr in radii), radii[:4])
        _, rc2 = make("mill_circle", {"circle_mode": "hole", "circle_diameter": 14.0, "circle_offset": 1.0},
                      geom={"contour": {"refs": [refs[0]]}})
        self.assertAlmostEqual(rc2["path_radius"], 5.0, places=3)
        _, rb = make("mill_circle", {"circle_mode": "boss", "circle_diameter": 12.0, "circle_offset": 0.0},
                     geom={"contour": {"refs": [refs[0]]}})
        self.assertAlmostEqual(rb["path_radius"], 9.0, places=3)
        self.assertNotEqual([m["type"] for m in rc["moves"]], [])
        self.assertEqual(rc.get("circle_descent"), "levels")
        # Circular com descida helicoidal (substitui a antiga Interpolação helicoidal).
        _, rh = make("mill_circle", {"circle_mode": "hole", "circle_diameter": 12.0, "circle_offset": 0.0,
                                     "circle_descent": "helix", "bore_pitch": 1.5, "bore_pitch_mode": "pitch",
                                     "bore_bottom_pass": True},
                     geom={"contour": {"refs": [refs[0]]}})
        self.assertTrue(rh["ok"], rh.get("error"))
        self.assertEqual(rh["circle_descent"], "helix")
        # Toda operação sai com o relatório do validador central (arcos conferidos).
        self.assertTrue(rh["validation"]["ok"], rh["validation"])
        self.assertIn("E_ARC", rh["validation"]["checked"])
        self.assertAlmostEqual(rh["helix_pitch"], 1.5, places=4)
        c = rh["center"]
        arcs = [m for m in rh["moves"] if m.get("arc")]
        self.assertTrue(arcs)
        for m in arcs:  # todos os arcos no raio do caminho (Ø12 − Ø6)/2 = 3
            self.assertAlmostEqual(math.hypot(m["x"] - c[0], m["y"] - c[1]), 3.0, places=3)
        zs = [m["z"] for m in arcs]
        self.assertTrue(all(b <= a + 1e-9 for a, b in zip(zs, zs[1:])), "hélice tem que só descer")
        self.assertAlmostEqual(zs[-1], rh["levels"][0], places=3)
        top = rh["boundary_z"]
        # Descida por volta = passo: voltas = profundidade / passo.
        self.assertAlmostEqual(rh["helix_turns"], (top - rh["levels"][0]) / 1.5, delta=0.02)
        lo = [m for m in rh["moves"] if m["type"] == "lead_out"][-1]
        self.assertAlmostEqual(math.hypot(lo["x"] - c[0], lo["y"] - c[1]), 0.0, places=3)  # sai pelo centro
        _, rhb = make("mill_circle", {"circle_mode": "boss", "circle_diameter": 12.0, "circle_offset": 0.0,
                                      "circle_descent": "helix", "bore_pitch_mode": "angle",
                                      "bore_ramp_angle": 3.0},
                      geom={"contour": {"refs": [refs[0]]}})
        self.assertTrue(rhb["ok"], rhb.get("error"))
        self.assertAlmostEqual(rhb["path_radius"], 9.0, places=3)
        self.assertAlmostEqual(rhb["helix_pitch"], 2 * math.pi * 9.0 * math.tan(math.radians(3.0)), places=3)
        lob = [m for m in rhb["moves"] if m["type"] == "lead_out"][-1]
        self.assertAlmostEqual(math.hypot(lob["x"] - rhb["center"][0], lob["y"] - rhb["center"][1]), 12.0, places=3)

        # Roscar: passo, diâmetro, entradas e modo externo/interno.
        _, rt = make("mill_thread", {"thread_mode": "internal", "thread_diameter": 10.0,
                                     "thread_pitch": 1.5, "thread_starts": 1},
                     geom={"contour": {"refs": [refs[0]]}})
        self.assertTrue(rt["ok"], rt.get("error"))
        cuts_t = [m for m in rt["moves"] if m["type"] == "cut"]
        self.assertTrue(cuts_t)
        # Em uma volta completa, Z desce aproximadamente o passo.
        # (verifica monotonicidade e queda total >= profundidade)
        self.assertTrue(all(cuts_t[i + 1]["z"] <= cuts_t[i]["z"] + 1e-6 for i in range(len(cuts_t) - 1)))
        self.assertAlmostEqual(min(m["z"] for m in cuts_t), -11.0, places=2)
        _, rt2 = make("mill_thread", {"thread_mode": "internal", "thread_diameter": 10.0,
                                      "thread_pitch": 2.0, "thread_starts": 1},
                      geom={"contour": {"refs": [refs[0]]}})
        self.assertLess(len([m for m in rt2["moves"] if m["type"] == "cut"]), len(cuts_t))
        _, rt3 = make("mill_thread", {"thread_mode": "internal", "thread_diameter": 10.0,
                                      "thread_pitch": 1.5, "thread_starts": 2},
                      geom={"contour": {"refs": [refs[0]]}})
        self.assertGreater(len([m for m in rt3["moves"] if m["type"] == "cut"]), len(cuts_t))
        _, rte = make("mill_thread", {"thread_mode": "external", "thread_diameter": 10.0,
                                      "thread_pitch": 1.5, "thread_starts": 1},
                      geom={"contour": {"refs": [refs[0]]}})
        self.assertTrue(rte["ok"], rte.get("error"))
        cc = rte["center"]
        radii_e = [math.hypot(m["x"] - cc[0], m["y"] - cc[1]) for m in rte["moves"] if m["type"] == "cut"]
        self.assertTrue(radii_e and all(abs(rr - 8.0) < 1e-2 for rr in radii_e), radii_e[:4])
        # Pós-processa sem erro (rosca como movimentos G1).
        op_t, _ = make("mill_thread", {"thread_mode": "internal", "thread_diameter": 10.0,
                                       "thread_pitch": 1.5, "thread_starts": 1},
                       geom={"contour": {"refs": [refs[0]]}})
        from fcam import post
        self.assertIn("G01", post.fanuc_gcode(op_t))

