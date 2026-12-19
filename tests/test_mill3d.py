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
from fcam import toolpath as tpv  # noqa: E402
from fcam.mill3d import base as m3base  # noqa: E402
from fcam.mill3d import toolpath as m3tp  # noqa: E402


def ramp_mesh(x0=-5.0, x1=5.0, y0=-5.0, y1=5.0, slope=0.5):
    # superfície z = slope * x, triangulada em dois triângulos.
    a = (x0, y0, slope * x0)
    b = (x1, y0, slope * x1)
    c = (x1, y1, slope * x1)
    d = (x0, y1, slope * x0)
    return m3base.Mesh([(a, b, c), (a, c, d)])



def pyramid_shape(base=40.0, top=20.0, height=30.0):
    def wire(size, z):
        h = size / 2.0
        pts = [App.Vector(-h, -h, z), App.Vector(h, -h, z), App.Vector(h, h, z),
               App.Vector(-h, h, z), App.Vector(-h, -h, z)]
        return Part.makePolygon(pts)
    return Part.makeLoft([wire(base, -height), wire(top, 0.0)], True)


class Mill3DBaseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.doc = App.newDocument("FcamMill3DTest")
        self.box = self.doc.addObject("Part::Feature", "Peca")
        self.box.Shape = Part.makeBox(40.0, 30.0, 10.0, App.Vector(-20.0, -15.0, 0.0))
        self.doc.recompute()
        self.job = camdoc.create_job(self.doc)
        self.setup = camdoc.add_setup(self.doc, self.job, model=self.box, stock=(40.0, 30.0, 10.0))
        td = models.empty_tool("ball_end_mill")
        td.update({"name": "Ball D6", "number": 1, "diameter": 6.0, "corner_radius": 3.0})
        self.tool = camdoc.add_tool(self.doc, td, self.job, setup=self.setup)

    def tearDown(self):
        if self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)
        self.tmp.cleanup()

    def test_d1_drop_cutter_ramp_and_tool_allowance(self):
        mesh = ramp_mesh()
        ball = m3base.Cutter("ball", 6.0)
        z_ball = m3base.drop_cutter(mesh, ball, 0.0, 0.0)
        expected = 3.0 * (math.sqrt(1.25) - 1.0)
        self.assertAlmostEqual(z_ball, expected, places=3)
        self.assertAlmostEqual(z_ball, 0.354, places=3)
        flat = m3base.Cutter("flat", 6.0)
        z_flat = m3base.drop_cutter(mesh, flat, 0.0, 0.0)
        self.assertAlmostEqual(z_flat, 1.5, places=3)
        # Regras de sobremetal s (mesmo em XY e Z) e conversão +s.
        tool_ball = {"type": "ball_end_mill", "diameter": 6.0, "corner_radius": 3.0, "flute_length": 20.0}
        cut = m3base.cutter_from_tool(tool_ball, stock_allowance=0.2)
        self.assertEqual(cut.kind, "ball")
        self.assertAlmostEqual(cut.diameter, 6.4, places=6)
        z_eff = m3base.drop_cutter(mesh, cut, 0.0, 0.0)
        z_real = m3base.effective_to_real(z_eff, 0.2)
        self.assertAlmostEqual(z_real, z_eff + 0.2, places=6)
        self.assertGreater(z_real, expected)
        tool_flat = {"type": "flat_end_mill", "diameter": 6.0, "corner_radius": 0.0, "flute_length": 20.0}
        cut_flat = m3base.cutter_from_tool(tool_flat, stock_allowance=0.2)
        self.assertEqual(cut_flat.kind, "bull")
        self.assertAlmostEqual(cut_flat.diameter, 6.4, places=6)
        self.assertAlmostEqual(cut_flat.corner_radius, 0.2, places=6)
        tool_bull = {"type": "bull_nose_end_mill", "diameter": 8.0, "corner_radius": 1.0, "flute_length": 20.0}
        cut_bull = m3base.cutter_from_tool(tool_bull, stock_allowance=0.2)
        self.assertEqual(cut_bull.kind, "bull")
        self.assertAlmostEqual(cut_bull.diameter, 8.4, places=6)
        self.assertAlmostEqual(cut_bull.corner_radius, 1.2, places=6)
        self.assertAlmostEqual(m3base.waterline_z(1.0, 0.2), 0.8, places=6)

    def test_d1_mesh_from_shape_wcs_and_ocl_import_protected(self):
        mesh = m3base.tessellate_shape(self.box.Shape, origin=[0.0, 0.0, 0.0], tolerance=0.2)
        self.assertGreater(len(mesh.triangles), 0)
        self.assertAlmostEqual(mesh.zmin, 0.0, places=3)
        self.assertAlmostEqual(mesh.zmax, 10.0, places=3)
        self.assertAlmostEqual(mesh.xmin, -20.0, places=3)
        self.assertAlmostEqual(mesh.xmax, 20.0, places=3)
        # Deslocamento para o WCS subtrai a origem global.
        mesh2 = m3base.tessellate_shape(self.box.Shape, origin=[-20.0, -15.0, 0.0], tolerance=0.2)
        self.assertAlmostEqual(mesh2.xmin, 0.0, places=3)
        self.assertAlmostEqual(mesh2.xmax, 40.0, places=3)
        self.assertAlmostEqual(mesh2.ymin, 0.0, places=3)
        self.assertAlmostEqual(mesh2.ymax, 30.0, places=3)
        # Drop-cutter em topo plano: z=10 para esférica e reta.
        cut_ball = m3base.Cutter("ball", 6.0)
        self.assertAlmostEqual(m3base.drop_cutter(mesh2, cut_ball, 20.0, 15.0), 10.0, places=2)
        cut_flat = m3base.Cutter("flat", 6.0)
        self.assertAlmostEqual(m3base.drop_cutter(mesh2, cut_flat, 20.0, 15.0), 10.0, places=2)
        self.assertIn("HAS_OCL", dir(__import__("fcam.mill3d", fromlist=["x"])))


    def _make_pyramid_setup(self):
        self.box.Shape = pyramid_shape()
        self.setup.StockMode = "FixedBox"
        self.setup.StockLength = 50.0
        self.setup.StockWidth = 50.0
        self.setup.StockHeight = 40.0
        self.doc.recompute()
        params = opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool), tpv.stock_context_for_setup(self.setup))
        return params

    def test_d2_parallel_no_invasion_and_parameters(self):
        params = self._make_pyramid_setup()
        params["passes"].update({"stepover": 4.0, "pass_angle": 0.0, "pass_mode": "zigzag",
                                 "tolerance": 0.05, "stock_3d": 0.0, "multiple_depths": False})
        params["geometry"].update({"boundary_mode": "stock", "tool_position": "inside"})
        op = camdoc.add_operation(self.doc, "mill_3d_parallel", job=self.job, setup=self.setup,
                                  tool=self.tool, parameters=params)
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        moves = res["moves"]
        cuts = [m for m in moves if m["type"] == "cut"]
        self.assertTrue(cuts)
        mesh = m3base.tessellate_shape(self.box.Shape, origin=tpv.stock_context_for_setup(self.setup)["origin"] if False else [
            tpv.stock_context_for_setup(self.setup).get(k, 0.0) for k in ("origin_x", "origin_y", "origin_z")], tolerance=0.25)
        cutter = m3base.cutter_from_tool(self.tool.Proxy.get_tool_data(self.tool), 0.0)
        # Sem invasão: ponta em z >= contato do drop-cutter (com folga numérica).
        for m in cuts[:120]:
            z_touch = m3base.drop_cutter(mesh, cutter, m["x"], m["y"])
            self.assertGreaterEqual(m["z"], z_touch - 2e-3, (m, z_touch))
        # Entre amostras também: o validador confere o percurso inteiro (pontos
        # intermediários) e o refino 3D subdivide trechos que cortariam quinas.
        self.assertIn("E_GOUGE", res["validation"]["checked"])
        self.assertFalse([w for w in res["validation"]["errors"] if w["code"] == "E_GOUGE"])
        # Parâmetros afetam trajetória: passo, ângulo, modo e tolerância.
        p2 = opp.merge_parameters(params)
        p2["passes"]["stepover"] = 5.5
        op.Proxy.set_parameters(op, p2)
        r2 = tpv.generate_operation(op)
        self.assertTrue(r2["ok"], r2.get("error"))
        self.assertLessEqual(r2["passes"], res["passes"])
        self.assertNotAlmostEqual(r2["cut_length"], res["cut_length"], places=3)
        p2 = opp.merge_parameters(params)
        p2["passes"]["pass_angle"] = 45.0
        op.Proxy.set_parameters(op, p2)
        r3 = tpv.generate_operation(op)
        self.assertTrue(r3["ok"], r3.get("error"))
        self.assertNotEqual(r3["moves"][:10], res["moves"][:10])
        p2 = opp.merge_parameters(params)
        p2["passes"]["pass_mode"] = "one_way"
        op.Proxy.set_parameters(op, p2)
        r4 = tpv.generate_operation(op)
        self.assertTrue(r4["ok"], r4.get("error"))
        self.assertEqual(r4["passes"], res["passes"])
        # Setas de direção mudam ordem dos pontos.
        p2 = opp.merge_parameters(params)
        p2["geometry"]["direction"] = "conventional"
        op.Proxy.set_parameters(op, p2)
        r5 = tpv.generate_operation(op)
        self.assertTrue(r5["ok"], r5.get("error"))
        self.assertNotEqual(r5["moves"][:10], res["moves"][:10])
        # Tolerância maior reduz pontos amostrados.
        p2 = opp.merge_parameters(params)
        p2["passes"]["tolerance"] = 0.5
        op.Proxy.set_parameters(op, p2)
        r6 = tpv.generate_operation(op)
        self.assertTrue(r6["ok"], r6.get("error"))
        self.assertLess(len(r6["moves"]), len(moves))
        # Permanecer abaixo (keep tool down) cria ligações sem retração quando seguro.
        p2 = opp.merge_parameters(params)
        p2["linking"].update({"keep_down": True, "keep_down_distance": 100.0, "keep_down_lift": 2.0})
        op.Proxy.set_parameters(op, p2)
        r7 = tpv.generate_operation(op)
        self.assertTrue(r7["ok"], r7.get("error"))
        self.assertTrue(any(m["type"] == "link" for m in r7["moves"]), r7["moves"][:15])
        # Sem biblioteca OCL continua funcionando (fallback próprio).
        self.assertIn("HAS_OCL", dir(__import__("fcam.mill3d", fromlist=["x"])))

    def test_d3_waterline_pyramid_closed_loops_no_invasion_and_slopes(self):
        params = self._make_pyramid_setup()
        params["passes"].update({"max_stepdown": 10.0, "multiple_depths": True,
                                 "waterline_min_slope": 30.0, "waterline_max_slope": 90.0,
                                 "stock_3d": 0.0})
        params["geometry"]["direction"] = "climb"
        op = camdoc.add_operation(self.doc, "mill_3d_waterline", job=self.job, setup=self.setup,
                                  tool=self.tool, parameters=params)
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        self.assertGreaterEqual(res["loops"], 2)
        moves = res["moves"]
        cuts = [m for m in moves if m["type"] == "cut"]
        self.assertTrue(cuts)
        # Cada sequência de corte por nível fecha no ponto inicial (laços fechados).
        sequences = []
        cur = []
        for m in moves:
            if m["type"] == "cut":
                cur.append((m["x"], m["y"], m["z"]))
            elif cur:
                sequences.append(cur)
                cur = []
        if cur:
            sequences.append(cur)
        self.assertTrue(sequences)
        for seq in sequences:
            self.assertGreaterEqual(len(seq), 4)
            self.assertAlmostEqual(seq[0][0], seq[-1][0], places=3)
            self.assertAlmostEqual(seq[0][1], seq[-1][1], places=3)
        # Tronco de pirâmide: sem invasão do sólido; ferramenta deslocada para fora.
        ctx = tpv.stock_context_for_setup(self.setup)
        ox, oy, oz = ctx["origin_x"], ctx["origin_y"], ctx["origin_z"]
        center = (ctx.get("center_x", 0.0), ctx.get("center_y", 0.0))
        for seq in sequences:
            z_wcs = seq[0][2]
            z_global = z_wcs + oz
            # seção quadrada do tronco no Z global: metade de 20 (base) a 10 (topo)
            half = 20.0 - (z_global + 30.0) / 30.0 * 10.0
            for x, y, _z in seq:
                gx, gy = x + ox - center[0] + center[0], y + oy
                # no centro do modelo (0,0): checa que o centro da ferramenta fica fora da seção
                inside = abs(gx) < half - 1e-3 and abs(gy) < half - 1e-3
                self.assertFalse(inside, (x, y, z_global, half))
        # Faixa de inclinação limita paredes: acima da inclinação da parede não há laços (erro claro).
        p2 = opp.merge_parameters(params)
        p2["passes"]["waterline_min_slope"] = 85.0
        op.Proxy.set_parameters(op, p2)
        r_hi = tpv.generate_operation(op)
        self.assertFalse(r_hi["ok"])
        # Direção discordante muda a ordem dos laços.
        p2 = opp.merge_parameters(params)
        p2["geometry"]["direction"] = "conventional"
        op.Proxy.set_parameters(op, p2)
        r_conv = tpv.generate_operation(op)
        self.assertTrue(r_conv["ok"], r_conv.get("error"))
        self.assertNotEqual(r_conv["moves"][:8], res["moves"][:8])

    def test_d4_level_roughing_cavity_with_island(self):
        # Bloco 40x30x20 com cavidade 30x20x10 (fundo z=-10) e ilha central 6x6.
        base = Part.makeBox(40.0, 30.0, 20.0, App.Vector(-20.0, -15.0, -20.0))
        pocket = Part.makeBox(30.0, 22.0, 10.0, App.Vector(-15.0, -11.0, -10.0))
        island = Part.makeBox(6.0, 6.0, 10.1, App.Vector(-3.0, -3.0, -10.1))
        shape = base.cut(pocket).fuse(island)
        self.box.Shape = shape
        self.setup.StockMode = "FixedBox"
        self.setup.StockLength = 40.0
        self.setup.StockWidth = 30.0
        self.setup.StockHeight = 20.0
        self.doc.recompute()
        tool_d = {"type": "flat_end_mill", "diameter": 6.0, "corner_radius": 0.0, "flute_length": 30.0,
                  "overall_length": 80.0, "shank_diameter": 6.0, "flutes": 4, "number": 2, "name": "EM-6 3D"}
        tool_data = models.normalize_tool(tool_d)
        tool3 = camdoc.add_tool(self.doc, tool_data, self.job, setup=self.setup)
        params = opp.default_parameters(tool3.Proxy.get_tool_data(tool3), tpv.stock_context_for_setup(self.setup))
        params["passes"].update({"rough_stepover": 40.0, "max_stepdown": 4.0, "multiple_depths": True,
                                 "stock_3d": 0.5, "tolerance": 0.05})
        params["geometry"].update({"boundary_mode": "stock", "tool_position": "inside"})
        op = camdoc.add_operation(self.doc, "mill_3d_roughing", job=self.job, setup=self.setup,
                                  tool=tool3, parameters=params)
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        moves = res["moves"]
        cuts = [m for m in moves if m["type"] == "cut"]
        self.assertTrue(cuts)
        self.assertTrue(any(m["type"] == "ramp" for m in moves), moves[:30])
        # Rampa helicoidal desce até o nível de corte.
        ramp = [m for m in moves if m["type"] == "ramp"]
        self.assertLess(min(m["z"] for m in ramp), max(m["z"] for m in ramp) - 0.5)
        # Sem invasão: usando a ferramenta efetiva com sobremetal, z >= contato real.
        ctx = tpv.stock_context_for_setup(self.setup)
        origin = [ctx["origin_x"], ctx["origin_y"], ctx["origin_z"]]
        mesh = m3base.tessellate_shape(self.box.Shape, origin=origin, tolerance=0.25)
        cutter = m3base.cutter_from_tool(tool3.Proxy.get_tool_data(tool3), 0.5)
        for m in cuts[:400]:
            z_touch = m3base.effective_to_real(m3base.drop_cutter(mesh, cutter, m["x"], m["y"]), 0.5)
            self.assertGreaterEqual(m["z"], z_touch - 0.02, (m, z_touch))
        # Sem sobra acima do sobremetal: pontos válidos no interior da cavidade (longe de
        # paredes e da ilha) cobertos por algum corte em nível <= z, com passo radial.
        cut_xy = [(m["x"], m["y"], m["z"]) for m in cuts]
        # amostra no plano médio da cavidade em z=-2 (deve ser removido pelo nível -3.9 ou abaixo)
        # e verifica cobertura XY por cortes com z <= -1.0.
        low_xy = [(x, y) for x, y, z in cut_xy if z <= -1.0]
        self.assertTrue(low_xy)
        for ix in range(-5, 6):
            for iy in range(-3, 4):
                x = ix * 2.2
                y = iy * 2.2
                if abs(x) <= 6.5 and abs(y) <= 6.5:
                    continue  # ilha expandida (raio 3 + sobremetal 0.5)
                if not (-11.0 <= x <= 11.0 and -7.0 <= y <= 7.0):
                    continue  # dentro da região segura da cavidade (parede em ±15/±11)
                d = min(math.hypot(x - px, y - py) for px, py in low_xy)
                self.assertLessEqual(d, 3.2, (x, y, d))
        # O fundo não é cortado abaixo de fundo + sobremetal (-9.5).
        self.assertGreaterEqual(min(m["z"] for m in cuts), -9.5 - 0.05)
        # Parâmetros afetam a trajetória: stepover (%) e sobremetal mudam níveis/percursos.
        p2 = opp.merge_parameters(params)
        p2["passes"]["rough_stepover"] = 20.0
        op.Proxy.set_parameters(op, p2)
        r2 = tpv.generate_operation(op)
        self.assertTrue(r2["ok"], r2.get("error"))
        self.assertNotEqual(len(r2["moves"]), len(moves))
        p2 = opp.merge_parameters(params)
        p2["passes"]["stock_3d"] = 0.0
        op.Proxy.set_parameters(op, p2)
        r0 = tpv.generate_operation(op)
        self.assertTrue(r0["ok"], r0.get("error"))
        self.assertLess(min(m["z"] for m in r0["moves"] if m["type"] == "cut"), -9.5)
        p2 = opp.merge_parameters(params)
        p2["passes"]["max_stepdown"] = 2.0
        op.Proxy.set_parameters(op, p2)
        r3 = tpv.generate_operation(op)
        self.assertTrue(r3["ok"], r3.get("error"))
        self.assertGreater(r3["passes"], res["passes"])

    def test_d5_horizontal_scallop_pencil_and_rest(self):
        # Horizontal na face plana do topo (bloco original 40x30x10): z=0 no WCS.
        params = opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool), tpv.stock_context_for_setup(self.setup))
        params["passes"].update({"stepover": 4.0, "pass_angle": 0.0, "pass_mode": "zigzag",
                                 "stock_3d": 0.0, "tolerance": 0.05, "multiple_depths": False})
        params["geometry"].update({"boundary_mode": "stock", "tool_position": "inside"})
        op = camdoc.add_operation(self.doc, "mill_3d_horizontal", job=self.job, setup=self.setup,
                                  tool=self.tool, parameters=params)
        r = tpv.generate_operation(op)
        self.assertTrue(r["ok"], r.get("error"))
        cuts = [m for m in r["moves"] if m["type"] == "cut"]
        self.assertTrue(cuts)
        self.assertTrue(all(any(abs(m["z"] - lz) < 1e-6 for lz in r["levels"]) for m in cuts))
        self.assertGreaterEqual(r["faces"], 1)
        # Parâmetros afetam: passo, ângulo, sobremetal e sentido.
        p2 = opp.merge_parameters(params); p2["passes"]["stepover"] = 6.0
        op.Proxy.set_parameters(op, p2); r2 = tpv.generate_operation(op)
        self.assertTrue(r2["ok"], r2.get("error"))
        self.assertLess(r2["passes"], r["passes"])
        p2 = opp.merge_parameters(params); p2["passes"]["pass_angle"] = 45.0
        op.Proxy.set_parameters(op, p2); r3 = tpv.generate_operation(op)
        self.assertTrue(r3["ok"], r3.get("error"))
        self.assertNotEqual(r3["moves"][:8], r["moves"][:8])
        p2 = opp.merge_parameters(params); p2["passes"]["stock_3d"] = 0.2
        op.Proxy.set_parameters(op, p2); r4 = tpv.generate_operation(op)
        self.assertTrue(r4["ok"], r4.get("error"))
        self.assertAlmostEqual(r4["levels"][0], 0.2, places=3)
        p2 = opp.merge_parameters(params); p2["passes"]["pass_mode"] = "one_way"
        op.Proxy.set_parameters(op, p2); r5 = tpv.generate_operation(op)
        self.assertTrue(r5["ok"], r5.get("error"))
        self.assertNotEqual(r5["moves"][:8], r["moves"][:8])

        # Scallop e Pencil e Sobra no tronco de pirâmide.
        base_params = self._make_pyramid_setup()
        base_params["passes"].update({"stepover": 4.0, "pass_angle": 0.0, "pass_mode": "zigzag",
                                      "tolerance": 0.05, "stock_3d": 0.0, "multiple_depths": False})
        base_params["geometry"].update({"boundary_mode": "stock", "tool_position": "inside"})
        ps = opp.merge_parameters(base_params)
        ps["passes"]["scallop_height"] = 0.05
        osp = camdoc.add_operation(self.doc, "mill_3d_scallop", job=self.job, setup=self.setup,
                                   tool=self.tool, parameters=ps)
        rsp = tpv.generate_operation(osp)
        self.assertTrue(rsp["ok"], rsp.get("error"))
        self.assertEqual(rsp["kind"], "mill_3d_scallop")
        expected_step = 2.0 * math.sqrt(2.0 * 3.0 * 0.05 - 0.05 ** 2)
        self.assertAlmostEqual(rsp["stepover"], expected_step, places=3)
        ps2 = opp.merge_parameters(ps); ps2["passes"]["scallop_height"] = 0.2
        osp.Proxy.set_parameters(osp, ps2); rsp2 = tpv.generate_operation(osp)
        self.assertTrue(rsp2["ok"], rsp2.get("error"))
        self.assertGreater(rsp2["stepover"], rsp["stepover"])
        self.assertLess(rsp2["passes"], rsp["passes"])
        ps2["passes"]["scallop_height"] = 4.0
        osp.Proxy.set_parameters(osp, ps2); rbad = tpv.generate_operation(osp)
        self.assertFalse(rbad["ok"])

        # Pencil: arestas de canto >= ângulo mínimo e profundidade extra.
        pp = opp.merge_parameters(base_params)
        pp["passes"].update({"pencil_min_angle": 20.0, "pencil_depth": 0.1})
        oppen = camdoc.add_operation(self.doc, "mill_3d_pencil", job=self.job, setup=self.setup,
                                     tool=self.tool, parameters=pp)
        rp = tpv.generate_operation(oppen)
        self.assertTrue(rp["ok"], rp.get("error"))
        self.assertGreater(rp["feature_edges"], 0)
        zmin_p = min(m["z"] for m in rp["moves"] if m["type"] == "cut")
        pp["passes"]["pencil_depth"] = 0.4
        oppen.Proxy.set_parameters(oppen, pp)
        rp2 = tpv.generate_operation(oppen)
        self.assertTrue(rp2["ok"], rp2.get("error"))
        zmin_p2 = min(m["z"] for m in rp2["moves"] if m["type"] == "cut")
        self.assertAlmostEqual(zmin_p - zmin_p2, 0.3, places=3)
        pp["passes"]["pencil_min_angle"] = 179.0
        oppen.Proxy.set_parameters(oppen, pp)
        rpbad = tpv.generate_operation(oppen)
        self.assertFalse(rpbad["ok"])

        # Sobra 3D: ferramenta anterior maior; limiar/Ø anterior alteram a trajetória.
        pr = opp.merge_parameters(base_params)
        pr["passes"].update({"rest_previous_diameter": 10.0, "rest_threshold": 0.02})
        oprest = camdoc.add_operation(self.doc, "mill_3d_rest", job=self.job, setup=self.setup,
                                      tool=self.tool, parameters=pr)
        rr = tpv.generate_operation(oprest)
        self.assertTrue(rr["ok"], rr.get("error"))
        self.assertGreater(rr["passes"], 0)
        self.assertTrue(any(m["type"] == "cut" for m in rr["moves"]))
        # Ferramenta anterior menor/igual à atual é erro claro.
        pr2 = opp.merge_parameters(pr); pr2["passes"]["rest_previous_diameter"] = 5.0
        oprest.Proxy.set_parameters(oprest, pr2)
        rbad2 = tpv.generate_operation(oprest)
        self.assertFalse(rbad2["ok"])
        self.assertIn("maior que a ferramenta atual", rbad2["error"])
        # Limiar maior tende a reduzir os pontos de sobra.
        pr3 = opp.merge_parameters(pr); pr3["passes"]["rest_threshold"] = 0.5
        oprest.Proxy.set_parameters(oprest, pr3)
        rr3 = tpv.generate_operation(oprest)
        if rr3["ok"]:
            self.assertLessEqual(rr3["cut_length"], rr["cut_length"] + 1e-6)

    def test_p4_ocl_backend_mock_fallback_values_and_warning(self):
        import types
        import fcam.mill3d as m3pkg
        from fcam.mill3d import base as m3base

        calls = {"pdc": 0, "wl": 0}

        class P:
            def __init__(self, x=0.0, y=0.0, z=0.0):
                self.x, self.y, self.z = x, y, z
        class T:
            def __init__(self, *pts):
                self.pts = pts
        class Surf:
            def __init__(self):
                self.tris = []
            def addTriangle(self, tri):
                self.tris.append(tri)
        class BallC:
            def __init__(self, d, l):
                self.d, self.l = d, l
        class CylC:
            def __init__(self, d, l):
                self.d, self.l = d, l
        class BullC:
            def __init__(self, d, r, l):
                self.d, self.r, self.l = d, r, l
        class Path:
            def __init__(self):
                self.lines = []
            def append(self, line):
                self.lines.append(line)
        class Line:
            def __init__(self, a, b):
                self.a, self.b = a, b
        class PDC:
            def __init__(self):
                self.x = 0.0
                self.cutter = None
            def setSTL(self, s): self.s = s
            def setCutter(self, c): self.cutter = c
            def setSampling(self, v): self.sampling = v
            def setZ(self, z): self.z = z
            def setPath(self, path): self.path = path; self.x = path.lines[0].a.x
            def run(self): calls["pdc"] += 1
            def getCLPoints(self):
                # Rampa analítica z=0.5*x com esfera R3 => ponta 0.354 em x=0.
                x = self.x
                val = (3.0 * (math.sqrt(1.25) - 1.0)) if abs(x) < 0.1 else x * 0.5
                return [P(x, 0.0, val)]
        class WL:
            def setSTL(self, s): self.s = s
            def setCutter(self, c): self.cutter = c
            def setSampling(self, v): self.sampling = v
            def setZ(self, z): self.z = z
            def run(self): calls["wl"] += 1
            def getLoops(self):
                return [[P(-5, -5, 0), P(5, -5, 0), P(5, 5, 0), P(-5, 5, 0)]]
        fake = types.SimpleNamespace(
            Point=P, Triangle=T, STLSurf=Surf, BallCutter=BallC, CylCutter=CylC,
            BullCutter=BullC, Path=Path, Line=Line, PathDropCutter=PDC, Waterline=WL,
        )
        orig_ocl = getattr(m3pkg, "ocl", None)
        orig_has = getattr(m3pkg, "HAS_OCL", False)
        try:
            m3pkg.ocl = fake
            m3pkg.HAS_OCL = True
            mesh = ramp_mesh()
            ball = m3base.Cutter("ball", 6.0)
            z_ocl = m3base.drop_cutter(mesh, ball, 0.0, 0.0)
            self.assertGreater(calls["pdc"], 0)
            self.assertAlmostEqual(z_ocl, 0.354, places=3)
            loops = m3base.waterline_ocl(mesh, ball, 0.0)
            self.assertGreater(calls["wl"], 0)
            self.assertTrue(loops and len(loops[0]) >= 3)
        finally:
            m3pkg.ocl = orig_ocl
            m3pkg.HAS_OCL = orig_has
        # Sem OCL (ou com OCL real ausente): cálculo próprio dá os mesmos valores do doc.
        old_has = m3pkg.HAS_OCL
        old_ocl = m3pkg.ocl
        try:
            m3pkg.HAS_OCL = False
            m3pkg.ocl = None
            mesh = ramp_mesh()
            self.assertAlmostEqual(m3base.drop_cutter(mesh, m3base.Cutter("ball", 6.0), 0.0, 0.0), 0.354, places=3)
            self.assertAlmostEqual(m3base.drop_cutter(mesh, m3base.Cutter("flat", 6.0), 0.0, 0.0), 1.5, places=3)
            # Sem OCL: motor próprio (validado) e sem aviso de OpenCamLib.
            params = self._make_pyramid_setup()
            params["passes"].update({"stepover": 4.0, "pass_angle": 0.0, "pass_mode": "zigzag",
                                     "tolerance": 0.05, "stock_3d": 0.0, "multiple_depths": False})
            params["geometry"].update({"boundary_mode": "stock", "tool_position": "inside"})
            op = camdoc.add_operation(self.doc, "mill_3d_parallel", job=self.job, setup=self.setup,
                                      tool=self.tool, parameters=params)
            res = tpv.generate_operation(op)
            self.assertTrue(res["ok"], res.get("error"))
            self.assertEqual(res.get("backend"), "fcam")
            self.assertFalse(any("OpenCamLib" in w for w in res["warnings"]), res["warnings"])
            self.assertNotIn("OpenCamLib", op.StatusMessage)
        finally:
            m3pkg.HAS_OCL = old_has
            m3pkg.ocl = old_ocl

if __name__ == "__main__":
    unittest.main()
