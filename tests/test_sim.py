import math
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import FreeCAD as App  # noqa: E402
import Part  # noqa: E402

from fcam import document as camdoc  # noqa: E402
from fcam import models  # noqa: E402
from fcam import post  # noqa: E402
from fcam import toolpath as tpv  # noqa: E402
from fcam.sim import path as simpath  # noqa: E402
from fcam.sim import collision as simcol  # noqa: E402
from fcam.sim import material as simmat  # noqa: E402
from fcam.sim import pathcheck as simcheck  # noqa: E402
from fcam.sim import compare as simcompare  # noqa: E402


class SimPathTest(unittest.TestCase):
    def test_click_middle_of_line_and_arc(self):
        # Reta: (0,0,0) -> (10,0,0). Projeção de teste = XY.
        moves = [
            {"type": "rapid", "x": 0.0, "y": 0.0, "z": 0.0},
            {"type": "cut", "x": 10.0, "y": 0.0, "z": 0.0},
        ]
        path = simpath.build_path(None, moves, origin=[0.0, 0.0, 0.0])
        hit = simpath.nearest_path_point(path, lambda p: (p[0], p[1]), (5.0, 0.0), max_px=8.0)
        self.assertIsNotNone(hit)
        self.assertAlmostEqual(hit["point"][0], 5.0, places=3)
        self.assertAlmostEqual(hit["point"][1], 0.0, places=3)
        self.assertAlmostEqual(hit["wcs"][0], 5.0, places=3)
        # Clique longe do percurso não seleciona.
        self.assertIsNone(simpath.nearest_path_point(path, lambda p: (p[0], p[1]), (5.0, 20.0), max_px=8.0))
        # Arco G3 (CCW) semicircular de (5,0) a (-5,0) com centro em (0,0).
        arc_moves = [
            {"type": "rapid", "x": 5.0, "y": 0.0, "z": 2.0},
            {"type": "arc_ccw", "x": -5.0, "y": 0.0, "z": 2.0, "i": -5.0, "j": 0.0},
        ]
        # Ponto exato no meio do arco: topo (0,5).
        mid = simpath.point_on_move(arc_moves[1], arc_moves[0], 0.5, (0.0, 0.0, 0.0))
        self.assertAlmostEqual(mid[0], 0.0, places=3)
        self.assertAlmostEqual(mid[1], 5.0, places=3)
        arc_path = simpath.build_path(None, arc_moves, origin=[0.0, 0.0, 0.0], arc_steps=64)
        hit2 = simpath.nearest_path_point(arc_path, lambda p: (p[0], p[1]), (0.2, 5.0), max_px=8.0)
        self.assertIsNotNone(hit2)
        self.assertAlmostEqual(hit2["point"][0], 0.2, places=1)
        self.assertAlmostEqual(hit2["point"][1], math.sqrt(25.0 - 0.04), places=1)
        # Hélice/rampa: arco com Z variando.
        helix_moves = [
            {"type": "rapid", "x": 3.0, "y": 0.0, "z": 0.0},
            {"type": "arc_ccw", "x": 3.0, "y": 0.0, "z": -2.0, "i": -3.0, "j": 0.0},
        ]
        hp = simpath.point_on_move(helix_moves[1], helix_moves[0], 0.25, (0.0, 0.0, 0.0))
        self.assertAlmostEqual(hp[2], -0.5, places=3)
        self.assertAlmostEqual(hp[0], 0.0, places=3)
        self.assertAlmostEqual(hp[1], 3.0, places=3)


class SimCollisionTest(unittest.TestCase):
    def setUp(self):
        self.part = Part.makeBox(20.0, 20.0, 10.0, App.Vector(0.0, 0.0, 0.0))
        self.tool = {
            "type": "flat_end_mill", "diameter": 6.0, "corner_radius": 0.0,
            "flute_length": 12.0, "overall_length": 40.0, "shank_diameter": 6.0,
            "neck_diameter": 0.0, "neck_length": 0.0,
            "holder": {"diameter": 0.0, "length": 0.0, "gauge_length": 0.0},
        }

    def test_v1_touching_and_invading_wall(self):
        # Ferr. Ø6 tangente à parede x=0 (centro em x=-3): sem colisão.
        touch = simcol.check_tool_collision(self.part, self.tool, (-3.0, 10.0, 0.0), family="milling")
        self.assertFalse(touch["collision"], touch)
        # Invadindo 0,5 mm: colisão no corte.
        bad = simcol.check_tool_collision(self.part, self.tool, (-2.5, 10.0, 0.0), family="milling")
        self.assertTrue(bad["collision"], bad)
        self.assertIn("cut", bad["colliding"])
        self.assertGreater(bad["volumes"]["cut"], 1e-3)

    def test_v1_tall_wall_collides_shank_or_holder(self):
        tall = Part.makeBox(20.0, 20.0, 60.0, App.Vector(0.0, 0.0, 0.0))
        tool = dict(self.tool)
        tool.update({"flute_length": 10.0, "overall_length": 60.0, "shank_diameter": 12.0})
        res = simcol.check_tool_collision(tall, tool, (-3.0, 10.0, 0.0), family="milling")
        self.assertTrue(res["collision"], res)
        self.assertIn("shank", res["colliding"])
        # Sem suporte na biblioteca: ensure_holder(ask=False) devolve zeros e não bloqueia.
        h = simcol.ensure_holder(tool, ask=False)
        self.assertEqual(h["diameter"], 0.0)

    def test_v1_tool_solids_revolution_and_lathe(self):
        solids = simcol.tool_solids_for_pose(self.tool, (0.0, 0.0, 0.0), family="milling")
        self.assertIn("cut", solids)
        self.assertGreater(solids["cut"].Volume, 100.0)
        lathe = {"type": "lathe_external", "diameter": 12.0, "corner_radius": 0.4, "width": 3.0,
                 "holder": {"diameter": 20.0, "length": 60.0, "gauge_length": 40.0}}
        ls = simcol.tool_solids_for_pose(lathe, (10.0, 0.0, 0.0), family="turning")
        self.assertIn("cut", ls)
        self.assertIn("holder", ls)


class SimMaterialTest(unittest.TestCase):
    def test_v3_heightmap_removal_snapshots_colors_and_warnings(self):
        stock = Part.makeBox(20.0, 10.0, 10.0, App.Vector(0.0, 0.0, 0.0))
        hm = simmat.HeightmapRemoval(stock, resolution=1.0)
        self.assertTrue(any("rebaixos" in w for w in hm.warnings), hm.warnings)
        tool = {"type": "flat_end_mill", "diameter": 6.0, "corner_radius": 0.0}
        ctx = {"tool": tool}
        p1 = {"index": 1, "type": "cut", "x": 0.0, "y": 5.0, "z": 5.0, "global": (0.0, 5.0, 5.0)}
        p2 = {"index": 2, "type": "cut", "x": 20.0, "y": 5.0, "z": 5.0, "global": (20.0, 5.0, 5.0),
              "prev_global": (0.0, 5.0, 5.0)}
        p3 = {"index": 3, "type": "cut", "x": 0.0, "y": 2.0, "z": 3.0, "global": (0.0, 2.0, 3.0)}
        p4 = {"index": 4, "type": "cut", "x": 20.0, "y": 2.0, "z": 3.0, "global": (20.0, 2.0, 3.0),
              "prev_global": (0.0, 2.0, 3.0)}
        points = [p1, p2, p3, p4]

        def apply(start, end, mat):
            for i in range(start, end + 1):
                pp = dict(points[i])
                op_idx = 0 if i < 2 else 1
                mat.apply_point(pp, ctx, op_index=op_idx)

        hm.step_to(2, apply)
        iy5 = int(round((5.0 - hm.ymin) / hm.resolution))
        ix10 = int(round((10.0 - hm.xmin) / hm.resolution))
        iy2 = int(round((2.0 - hm.ymin) / hm.resolution))
        iy8 = int(round((9.0 - hm.ymin) / hm.resolution))
        self.assertAlmostEqual(float(hm.heights[iy5][ix10]), 5.0, places=2)
        self.assertAlmostEqual(float(hm.heights[iy2][ix10]), 10.0, places=2)
        self.assertAlmostEqual(float(hm.heights[iy8][ix10]), 10.0, places=2)
        self.assertEqual(int(hm.color_ids[iy5][ix10]), 0)
        hm.step_to(3, apply)
        self.assertAlmostEqual(float(hm.heights[iy2][ix10]), 3.0, places=2)
        self.assertEqual(int(hm.color_ids[iy2][ix10]), 1)
        # Cores por operação na malha e aviso de undercut.
        verts, tris, colors = hm.mesh()
        self.assertTrue(verts and tris and len(colors) == len(tris))
        self.assertIn(simmat.op_color(0), colors)
        self.assertIn(simmat.op_color(1), colors)
        # Voltar (rewind) restaura estado intermediário sem recalcular tudo.
        rewinds_before = hm.rewinds
        hm.step_to(2, apply)
        self.assertGreater(hm.rewinds, rewinds_before)
        self.assertAlmostEqual(float(hm.heights[iy2][ix10]), 10.0, places=2)
        self.assertTrue(hm.snapshots)
        # Resolução maior reduz o número de células.
        hm2 = simmat.HeightmapRemoval(stock, resolution=2.0)
        self.assertLess(hm2.nx, hm.nx)

    def test_v3_lathe_profile_removal_inner_outer_and_mesh(self):
        lm = simmat.LatheRemoval(0.0, 0.0, 0.0, 20.0, 0.0, -20.0, resolution=1.0)
        tool = {"type": "lathe_external", "diameter": 12.0}
        # Perfil externo de z=0 até z=-10 reduzindo raio para 12.
        p1 = {"index": 1, "type": "cut", "x": 20.0, "y": 0.0, "z": 0.0, "global": (20.0, 0.0, 0.0)}
        p2 = {"index": 2, "type": "cut", "x": 12.0, "y": 0.0, "z": -10.0, "global": (12.0, 0.0, -10.0)}
        p2["prev"] = {"x": 20.0, "y": 0.0, "z": 0.0}
        ctx = {"tool": tool, "operation": type("Op", (), {"Kind": "lathe_profile"})()}
        lm.step_to(2, lambda a, b, m: [m.apply_point(p1, ctx, 0), m.apply_point(p2, ctx, 0)])
        zi_half = lm._zi(-5.0)
        self.assertLess(float(lm.outer[zi_half]), 16.5)
        self.assertGreater(float(lm.outer[zi_half]), 11.0)
        self.assertAlmostEqual(float(lm.outer[lm._zi(-10.0)]), 12.0, places=2)
        self.assertEqual(int(lm.color_ids[zi_half]), 0)
        # Interno aumenta o raio interno.
        ctx_internal = {"tool": {"type": "lathe_internal"}, "operation": type("Op", (), {"Kind": "lathe_bore"})()}
        p3 = {"index": 3, "type": "cut", "x": 6.0, "y": 0.0, "z": -5.0, "global": (6.0, 0.0, -5.0)}
        lm.step_to(3, lambda a, b, m: [m.apply_point(p3, ctx_internal, 1)])
        self.assertAlmostEqual(float(lm.inner[zi_half]), 6.0, places=2)
        self.assertGreater(float(lm.inner[zi_half]), 0.0)
        verts, tris, colors = lm.mesh()
        self.assertTrue(verts and tris and len(colors) == len(tris))
        # Voltar restaura o perfil.
        lm.step_to(1, lambda a, b, m: None)
        self.assertAlmostEqual(float(lm.outer[zi_half]), 20.0, places=2)
        self.assertGreater(lm.rewinds, 0)

class SimPathCheckTest(unittest.TestCase):
    def test_v4_rapid_crosses_stock_and_shank_collision(self):
        stock = Part.makeBox(20.0, 20.0, 10.0, App.Vector(0.0, 0.0, 0.0))
        mat = simmat.HeightmapRemoval(stock, resolution=1.0)
        tool = {"type": "flat_end_mill", "diameter": 6.0, "corner_radius": 0.0,
                "flute_length": 2.0, "overall_length": 40.0, "shank_diameter": 12.0,
                "holder": {"diameter": 0.0, "length": 0.0, "gauge_length": 0.0}}
        ctx = {"tool": tool, "family": "milling", "part_shape": None, "holder": tool["holder"]}
        points = [
            {"index": 0, "move": 0, "type": "rapid", "global": (10.0, 10.0, 15.0),
             "x": 10.0, "y": 10.0, "z": 15.0},
            {"index": 1, "move": 1, "type": "rapid", "global": (10.0, 10.0, 8.0),
             "x": 10.0, "y": 10.0, "z": 8.0},
            {"index": 2, "move": 2, "type": "cut", "global": (10.0, 10.0, 0.0),
             "x": 10.0, "y": 10.0, "z": 0.0},
        ]
        scanner = simcheck.PathCollisionScanner(points, lambda i: ctx, material=mat, stride=1)
        issues = scanner.scan()
        kinds = [it["kind"] for it in issues]
        self.assertIn("rapid", kinds, issues)
        self.assertIn("shank", kinds, issues)
        rapid = [it for it in issues if it["kind"] == "rapid"][0]
        self.assertEqual(rapid["point_index"], 1)
        self.assertIn("bruto restante", rapid["label"])
        shank = [it for it in issues if it["kind"] == "shank"][0]
        self.assertEqual(shank["point_index"], 2)

    def test_e1_thin_fin_in_long_move_is_detected(self):
        # Aleta de 0,3 mm no meio de um movimento longo (sem pontos intermediários).
        part = Part.makeBox(0.3, 10.0, 12.0, App.Vector(10.0, 5.0, 0.0))
        tool = {"type": "flat_end_mill", "diameter": 6.0, "corner_radius": 0.0,
                "flute_length": 10.0, "overall_length": 30.0, "shank_diameter": 0.0,
                "holder": {"diameter": 0.0, "length": 0.0, "gauge_length": 0.0}}
        points = [
            {"index": 0, "move": 0, "type": "cut", "global": (0.0, 10.0, 2.0),
             "x": 0.0, "y": 10.0, "z": 2.0},
            {"index": 1, "move": 1, "type": "cut", "global": (20.0, 10.0, 2.0),
             "x": 20.0, "y": 10.0, "z": 2.0},
        ]
        ctx = {"tool": tool, "family": "milling", "part_shape": part, "holder": tool["holder"]}
        scanner = simcheck.PathCollisionScanner(points, lambda i: ctx, part_shape=part, stride=1)
        issues = scanner.scan()
        cuts = [it for it in issues if it["kind"] == "cut"]
        self.assertTrue(cuts, issues)
        self.assertIn("Corte invade", cuts[0]["label"])
        # Sem a aleta no caminho, não acusa falso positivo.
        far = Part.makeBox(0.3, 10.0, 12.0, App.Vector(50.0, 5.0, 0.0))
        ctx_far = dict(ctx, part_shape=far)
        scanner2 = simcheck.PathCollisionScanner(points, lambda i: ctx_far, part_shape=far, stride=1)
        self.assertFalse([it for it in scanner2.scan() if it["kind"] == "cut"])

    def test_e1_turning_remaining_stock_rapid_and_cancel(self):
        mat = simmat.LatheRemoval(0.0, 0.0, 0.0, 20.0, 0.0, -20.0, resolution=1.0)
        op_lathe = type("Op", (), {"Kind": "lathe_profile"})()
        ctx_cut = {"tool": {"type": "lathe_external", "diameter": 12.0},
                   "operation": op_lathe, "family": "turning"}
        # Usina o perfil externo em Z=-5 até raio 12 (bruto inicial era 20).
        mat.apply_point({"index": 1, "type": "cut", "x": 12.0, "y": 0.0, "z": -5.0,
                         "global": (12.0, 0.0, -5.0)}, ctx_cut, 0)
        holder = {"diameter": 4.0, "length": 10.0, "gauge_length": 0.0}
        tool_turn = {"type": "lathe_external", "diameter": 12.0, "width": 3.0,
                     "holder": holder}
        ctx_scan = {"tool": tool_turn, "family": "turning", "part_shape": None, "holder": holder}
        scanner = simcheck.PathCollisionScanner([], lambda i: ctx_scan, material=mat)
        # Raio 15 está fora do bruto restante (12): sem colisão (se usasse o bruto
        # inicial 20, o suporte colidiria).
        outside = {"global": (15.0, 0.0, -5.0), "x": 15.0, "y": 0.0, "z": -5.0}
        self.assertEqual(scanner._stock_collision_for_pose(ctx_scan, outside), [])
        inside = {"global": (11.0, 0.0, -5.0), "x": 11.0, "y": 0.0, "z": -5.0}
        self.assertIn("holder", scanner._stock_collision_for_pose(ctx_scan, inside))
        # Rápido de 15 para 13 (fora do bruto restante 12) não atravessa;
        # rápido de 15 para 11 atravessa o bruto restante.
        tool_no_holder = {"type": "lathe_external", "diameter": 6.0, "width": 3.0,
                          "holder": {"diameter": 0.0, "length": 0.0, "gauge_length": 0.0}}
        ctx_nh = {"tool": tool_no_holder, "family": "turning", "part_shape": None,
                  "holder": tool_no_holder["holder"]}
        for x1, expect in ((13.0, False), (11.0, True)):
            pts = [
                {"index": 0, "move": 0, "type": "rapid", "global": (15.0, 0.0, -5.0),
                 "x": 15.0, "y": 0.0, "z": -5.0},
                {"index": 1, "move": 1, "type": "rapid", "global": (x1, 0.0, -5.0),
                 "x": x1, "y": 0.0, "z": -5.0},
            ]
            sc = simcheck.PathCollisionScanner(pts, lambda i: ctx_nh, material=mat)
            rapid = [it for it in sc.scan() if it["kind"] == "rapid"]
            self.assertEqual(bool(rapid), expect, (x1, rapid))

        # scan_session_path usa o bruto restante (aplica o corte antes do rápido).
        class FakeSession:
            pass
        sess = FakeSession()
        sess.operation = op_lathe
        sess.setup = None
        sess.tool = tool_no_holder
        sess.part_shape = None
        sess.family = "turning"
        sess.holder = tool_no_holder["holder"]
        sess.material = simmat.LatheRemoval(0.0, 0.0, 0.0, 20.0, 0.0, -20.0, resolution=1.0)
        sess.points = [
            {"index": 0, "move": 0, "type": "cut", "global": (12.0, 0.0, -5.0),
             "x": 12.0, "y": 0.0, "z": -5.0},
            {"index": 1, "move": 1, "type": "rapid", "global": (15.0, 0.0, -5.0),
             "x": 15.0, "y": 0.0, "z": -5.0},
            {"index": 2, "move": 2, "type": "rapid", "global": (11.0, 0.0, -5.0),
             "x": 11.0, "y": 0.0, "z": -5.0},
        ]
        sess._combined = False
        issues = simcheck.scan_session_path(sess)
        rapid_issues = [it for it in issues if it["kind"] == "rapid"]
        self.assertEqual([it["point_index"] for it in rapid_issues], [2], issues)
        # Cancelamento cooperativo da verificação longa.
        calls = []
        def progress(frac):
            calls.append(frac)
            return len(calls) < 3
        with self.assertRaises(simcheck.PathScanCancelled):
            simcheck.scan_session_path(sess, progress=progress)

    def test_v4_holder_collides_part(self):
        part = Part.makeBox(20.0, 20.0, 20.0, App.Vector(0.0, 0.0, 0.0))
        tool = {"type": "flat_end_mill", "diameter": 6.0, "flute_length": 2.0,
                "overall_length": 40.0, "shank_diameter": 6.0,
                "holder": {"diameter": 30.0, "length": 20.0, "gauge_length": 4.0}}
        ctx = {"tool": tool, "family": "milling", "part_shape": part, "holder": tool["holder"]}
        points = [
            {"index": 0, "move": 0, "type": "cut", "global": (-3.0, 10.0, 0.0),
             "x": -3.0, "y": 10.0, "z": 0.0},
        ]
        scanner = simcheck.PathCollisionScanner(points, lambda i: ctx, part_shape=part, material=None, stride=1)
        issues = scanner.scan()
        kinds = [it["kind"] for it in issues]
        self.assertIn("holder", kinds, issues)
        self.assertIn("peça", issues[0]["label"])
        self.assertEqual(issues[0]["point_index"], 0)

class SimCompareTest(unittest.TestCase):
    def test_e5_heightmap_compare_green_blue_red_and_tolerance(self):
        stock = Part.makeBox(20.0, 20.0, 10.0, App.Vector(0.0, 0.0, 0.0))
        part = Part.makeBox(10.0, 10.0, 5.0, App.Vector(5.0, 5.0, 0.0))
        hm = simmat.HeightmapRemoval(stock, resolution=1.0)
        target = simcompare.heightmap_target(hm, part)
        self.assertIsNotNone(target)
        # Inicial: tudo no topo do bruto => sobra (azul).
        comp0 = simcompare.classify_heightmap(hm, target, 0.05)
        self.assertGreater(comp0["stats"]["stock"], 0)
        self.assertEqual(comp0["stats"]["gouge"], 0)
        # Ajusta o mapa: peça no topo alvo e resto removido até o fundo => verde.
        import numpy as np
        top = target["top"]
        inside = np.isfinite(top)
        hm.heights[:] = hm.zmin
        hm.heights[inside] = top[inside]
        comp_ok = simcompare.classify_heightmap(hm, target, 0.05)
        self.assertEqual(comp_ok["stats"]["gouge"], 0)
        self.assertEqual(comp_ok["stats"]["stock"], 0)
        self.assertEqual(comp_ok["stats"]["ok"], comp_ok["stats"]["total"])
        # Uma célula da peça com sobra e outra com invasão.
        iy, ix = np.argwhere(inside)[len(np.argwhere(inside)) // 2]
        hm.heights[iy, ix] = float(top[iy, ix]) + 0.5
        iy2, ix2 = [int(v[0]) for v in np.argwhere(inside)[:1]] + [int(v[1]) for v in np.argwhere(inside)[:1]]
        hm.heights[iy2, ix2] = float(top[iy2, ix2]) - 0.2
        comp = simcompare.classify_heightmap(hm, target, 0.05)
        self.assertEqual(comp["stats"]["stock"], 1)
        self.assertEqual(comp["stats"]["gouge"], 1)
        # Tolerância maior absorve a invasão de 0,2 mm e a sobra de 0,5 mm.
        comp_tol = simcompare.classify_heightmap(hm, target, 0.6)
        self.assertEqual(comp_tol["stats"]["gouge"], 0)
        self.assertEqual(comp_tol["stats"]["stock"], 0)
        # A malha aceita as cores de comparação.
        hm.heights[iy2, ix2] = float(top[iy2, ix2]) - 0.5
        comp2 = simcompare.classify_heightmap(hm, target, 0.05)
        verts, tris, colors = hm.mesh(cell_colors=comp2["cell_colors"])
        self.assertTrue(verts and tris and len(colors) == len(tris))
        self.assertIn(simcompare.GOUGE_COLOR, colors)
        self.assertIn(simcompare.OK_COLOR, colors)

    def test_e5_lathe_compare_profile_and_tolerance(self):
        lm = simmat.LatheRemoval(0.0, 0.0, 0.0, 10.0, 0.0, -20.0, resolution=1.0)
        part = Part.makeCylinder(6.0, 20.0, App.Vector(0.0, 0.0, -20.0))
        target = simcompare.lathe_target(lm, part)
        self.assertIsNotNone(target)
        self.assertTrue(any(r > 5.5 for r in target["outer"]))
        comp0 = simcompare.classify_lathe(lm, target, 0.05)
        self.assertGreater(comp0["stats"]["stock"], 0)
        self.assertEqual(comp0["stats"]["gouge"], 0)
        for i in range(lm.nz):
            lm.outer[i] = target["outer"][i]
            lm.inner[i] = target["inner"][i]
        comp_ok = simcompare.classify_lathe(lm, target, 0.05)
        self.assertEqual(comp_ok["stats"]["gouge"], 0)
        self.assertEqual(comp_ok["stats"]["stock"], 0)
        mid = lm.nz // 2
        lm.outer[mid] = target["outer"][mid] - 0.5
        comp_inv = simcompare.classify_lathe(lm, target, 0.05)
        self.assertGreaterEqual(comp_inv["stats"]["gouge"], 1)
        comp_tol = simcompare.classify_lathe(lm, target, 0.6)
        self.assertEqual(comp_tol["stats"]["gouge"], 0)
        verts, tris, colors = lm.mesh(slice_colors=comp_inv["slice_colors"])
        self.assertTrue(verts and tris and len(colors) == len(tris))
        self.assertIn(simcompare.GOUGE_COLOR, colors)


if __name__ == "__main__":
    unittest.main()
