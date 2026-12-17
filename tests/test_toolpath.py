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


if __name__ == "__main__":
    unittest.main()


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

    def test_unsupported_operation_generation_message(self):
        params = opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool))
        op = camdoc.add_operation(self.doc, "mill_pocket_2d", job=self.job, setup=self.setup, tool=self.tool, parameters=params)
        op.Proxy.set_geometry(op, {"contour": {"refs": [["Placa", self.top_face]]}})
        res = tpv.generate_operation(op)
        self.assertFalse(res["ok"])
        self.assertIn("ainda não foi implementada", res["error"])
        self.assertIn("Furação", res["error"])
