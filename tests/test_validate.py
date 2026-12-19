"""Validador central de trajetórias: cada regra com caso bom e caso ruim."""

import math
import os
import sys
import unittest

ROOT = os.environ.get("FCAM_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from fcam.toolpath import validate as V  # noqa: E402

H = {"clearance": 10.0, "retract": 5.0, "feed": 2.0, "top": 0.0, "bottom": -5.0}


def mv(t, x, y, z, **kw):
    d = {"type": t, "x": x, "y": y, "z": z}
    d.update(kw)
    return d


def codes(rep):
    return [i["code"] for i in rep["errors"] + rep["warnings"]]


class ValidateTest(unittest.TestCase):
    def run_v(self, moves, **kw):
        kw.setdefault("heights", H)
        kw.setdefault("stock_bottom", -20.0)
        kw.setdefault("feed_rate", 500.0)
        kw.setdefault("rpm", 8000.0)
        return V.validate_moves(moves, **kw)

    def good(self):
        return [mv("rapid", 0, 0, 10), mv("rapid", 0, 0, 5), mv("plunge", 0, 0, -2),
                mv("cut", 10, 0, -2), mv("retract", 10, 0, 5), mv("rapid", 10, 0, 10)]

    def test_clean_path_is_ok(self):
        rep = self.run_v(self.good())
        self.assertTrue(rep["ok"], rep)
        self.assertEqual(codes(rep), [])
        for c in (V.E_NAN, V.E_ARC, V.E_RAPID_LOW, V.E_FEED, V.W_BELOW_STOCK):
            self.assertIn(c, rep["checked"])

    def test_empty(self):
        rep = self.run_v([])
        self.assertFalse(rep["ok"])
        self.assertEqual(codes(rep), [V.E_EMPTY])

    def test_nan(self):
        m = self.good()
        m[3]["x"] = float("nan")
        rep = self.run_v(m)
        self.assertFalse(rep["ok"])
        self.assertEqual(rep["errors"][0]["code"], V.E_NAN)
        self.assertEqual(rep["errors"][0]["move"], 3)

    def test_arc_radius(self):
        # Semicírculo de (10,0) a (-10,0) com centro na origem: I=-10, J=0.
        ok = [mv("rapid", 10, 0, 5), mv("plunge", 10, 0, -1),
              mv("cut", -10, 0, -1, arc="ccw", i=-10.0, j=0.0), mv("retract", -10, 0, 5)]
        self.assertTrue(self.run_v(ok)["ok"])
        bad = [dict(m) for m in ok]
        bad[2]["x"] = -9.0  # fim fora do círculo: raio 9 ≠ 10
        rep = self.run_v(bad)
        self.assertFalse(rep["ok"])
        e = rep["errors"][0]
        self.assertEqual(e["code"], V.E_ARC)
        self.assertIn("10.0000", e["message"])
        self.assertIn("9.0000", e["message"])

    def test_rapid_inside_cut_zone(self):
        m = self.good()
        m.insert(4, mv("rapid", 20, 0, -2))  # rápido horizontal em Z de corte
        rep = self.run_v(m)
        self.assertFalse(rep["ok"])
        self.assertEqual(rep["errors"][0]["code"], V.E_RAPID_LOW)
        # Rápido vertical (descida até o retract) não é problema.
        self.assertTrue(self.run_v(self.good())["ok"])
        # Rápido baixo provado livre pelo módulo de ligações é aceito.
        m[4]["verified_link"] = True
        self.assertTrue(self.run_v(m)["ok"])

    def test_feed_and_rpm(self):
        rep = self.run_v(self.good(), feed_rate=0.0)
        self.assertFalse(rep["ok"])
        self.assertIn("avanço", rep["errors"][0]["message"])
        rep = self.run_v(self.good(), rpm=0.0)
        self.assertIn("RPM", rep["errors"][0]["message"])
        # Só rápidos: avanço zero não importa.
        self.assertTrue(self.run_v([mv("rapid", 0, 0, 10)], feed_rate=0.0)["ok"])

    def test_below_stock_is_warning(self):
        m = self.good()
        m[2]["z"] = -22.5
        m[3]["z"] = -22.5
        rep = self.run_v(m)
        self.assertTrue(rep["ok"])  # aviso, não erro
        w = rep["warnings"][0]
        self.assertEqual(w["code"], V.W_BELOW_STOCK)
        self.assertIn("2.50", w["message"])
        # Passar 0,5 mm do fundo (furo passante) não avisa.
        m[2]["z"] = m[3]["z"] = -20.5
        self.assertEqual(codes(self.run_v(m)), [])

    def test_lathe_family_skips_milling_rules(self):
        m = [mv("rapid", 20, 0, 5), mv("cut", 5, 0, -3), mv("rapid", 20, 0, -3)]
        rep = self.run_v(m, family="lathe", heights=None, stock_bottom=None, feed_rate=None, rpm=None)
        self.assertTrue(rep["ok"], rep)

    def test_issue_cap_and_counts(self):
        m = [mv("rapid", 0, 0, 10)] + [mv("cut", i, 0, float("inf")) for i in range(20)]
        rep = self.run_v(m)
        self.assertEqual(rep["counts"][V.E_NAN], 20)
        self.assertEqual(len(rep["errors"]), 5)  # lista limitada, contagem completa


if __name__ == "__main__":
    unittest.main()


class GougeTest(unittest.TestCase):
    """E_GOUGE com peça real: bloco 40×40×20 com bolso 20×20×10 (WCS no topo)."""

    def setUp(self):
        import types
        import Part
        import FreeCAD as App
        blk = Part.makeBox(40, 40, 20, App.Vector(-20, -20, -20))
        shape = blk.cut(Part.makeBox(20, 20, 10, App.Vector(-10, -10, -10)))
        self.op = types.SimpleNamespace(Kind="mill_pocket_2d",
                                        Setup=types.SimpleNamespace(Model=types.SimpleNamespace(Shape=shape)))
        self.tool = {"type": "flat_end_mill", "diameter": 6.0}
        self.ctx = {"origin_x": 0.0, "origin_y": 0.0, "origin_z": 0.0, "rotation_identity": True}

    def check(self, pts, params=None):
        moves = [mv("rapid", pts[0][0], pts[0][1], 5.0)] + [mv("cut", *p) for p in pts]
        return V.check_part_gouge(self.op, moves, self.tool, params or {"passes": {}}, self.ctx)

    def test_pocket_floor_and_wall_tangent_ok(self):
        # Fundo do bolso (Z −10) e encostado na parede (centro a 3 mm = raio).
        self.assertEqual(self.check([(0, 0, -10), (7, 0, -10), (7, 7, -10)]), [])

    def test_wall_gouge_detected(self):
        g = self.check([(0, 0, -10), (7.5, 0, -10)])  # 0,5 mm dentro da parede x=10
        self.assertEqual(len(g), 1)
        self.assertEqual(g[0]["code"], V.E_GOUGE)
        self.assertGreater(g[0]["xyz"][0], 7.0)

    def test_floor_gouge_detected(self):
        g = self.check([(0, 0, -10.3)])
        self.assertEqual(g[0]["code"], V.E_GOUGE)
        self.assertIn("0.3", g[0]["message"])

    def test_skips_intentional_cases(self):
        self.op.Kind = "mill_engrave"
        self.assertEqual(self.check([(0, 0, -10.3)]), [])
        self.op.Kind = "mill_pocket_2d"
        self.assertEqual(self.check([(0, 0, -10.3)], {"passes": {"stock_to_leave_axial": -0.5}}), [])


class LoopCloseTest(unittest.TestCase):
    def test_closed_loop_must_end_at_start(self):
        sq = [mv("rapid", 0, 0, 5), mv("plunge", 0, 0, -1),
              mv("cut", 10, 0, -1, loop_start=[0.0, 0.0]), mv("cut", 10, 10, -1),
              mv("cut", 0, 10, -1), mv("cut", 0, 0, -1, loop_end=True), mv("retract", 0, 0, 5)]
        rep = V.validate_moves(sq, heights=H, feed_rate=500.0, rpm=8000.0)
        self.assertTrue(rep["ok"], rep)
        self.assertIn(V.E_LOOP_OPEN, rep["checked"])
        bad = [dict(m) for m in sq]
        bad[5]["y"] = 0.5  # para 0,5 mm antes de fechar
        rep = V.validate_moves(bad, heights=H, feed_rate=500.0, rpm=8000.0)
        self.assertFalse(rep["ok"])
        self.assertEqual(rep["errors"][0]["code"], V.E_LOOP_OPEN)
        self.assertIn("0.5000", rep["errors"][0]["message"])

    def test_flat_loop_helper_declares_loops(self):
        from fcam.toolpath.moves import _append_flat_loop
        moves = []
        _append_flat_loop(moves, [(0, 0), (10, 0), (10, 10), (0, 10)], True, -1.0)
        self.assertEqual(moves[0].get("loop_start"), [0.0, 0.0])
        self.assertTrue(moves[-1].get("loop_end"))
        self.assertEqual((moves[-1]["x"], moves[-1]["y"]), (0.0, 0.0))
        open_moves = []
        _append_flat_loop(open_moves, [(0, 0), (10, 0), (10, 10)], False, -1.0)
        self.assertFalse(any("loop_start" in m or "loop_end" in m for m in open_moves))
