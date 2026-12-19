"""Validação do drop-cutter 3D contra respostas exatas (geometria analítica).

Plano inclinado, cúpula esférica e degrau vertical têm a altura correta da
ponta da ferramenta conhecida por fórmula; a checagem por força bruta confirma
que a ferramenta nunca invade a malha.
"""

import math
import os
import random
import sys
import unittest

ROOT = os.environ.get("FCAM_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from fcam.mill3d import base  # noqa: E402

R = 5.0


def _quad(a, b, c, d):
    return [(a, b, c), (a, c, d)]


def _tilted(m, L=60.0):
    return _quad((-L, -L, -m * L), (L, -L, m * L), (L, L, m * L), (-L, L, -m * L))


def _dome(S, n=96, m=48, W=60.0):
    tris = []

    def P(i, j):
        th = 2 * math.pi * i / n
        ph = (math.pi / 2) * j / m
        return (S * math.cos(ph) * math.cos(th), S * math.cos(ph) * math.sin(th), S * math.sin(ph))

    for i in range(n):
        for j in range(m):
            a, b, c, d = P(i, j), P(i + 1, j), P(i + 1, j + 1), P(i, j + 1)
            tris += [(a, b, c)] if j == m - 1 else [(a, b, c), (a, c, d)]
        th0, th1 = 2 * math.pi * i / n, 2 * math.pi * (i + 1) / n
        p0, p1 = (S * math.cos(th0), S * math.sin(th0), 0.0), (S * math.cos(th1), S * math.sin(th1), 0.0)
        q0, q1 = (W * math.cos(th0), W * math.sin(th0), 0.0), (W * math.cos(th1), W * math.sin(th1), 0.0)
        tris += [(p0, q0, q1), (p0, q1, p1)]
    return tris


def _box(a, H):
    t = _quad((-a, -a, H), (a, -a, H), (a, a, H), (-a, a, H))
    c = [(-a, -a), (a, -a), (a, a), (-a, a)]
    for k in range(4):
        (x0, y0), (x1, y1) = c[k], c[(k + 1) % 4]
        t += _quad((x0, y0, 0), (x1, y1, 0), (x1, y1, H), (x0, y0, H))
    W = a * 4
    t += _quad((-W, -W, 0), (W, -W, 0), (W, -a, 0), (-W, -a, 0)) + _quad((-W, a, 0), (W, a, 0), (W, W, 0), (-W, W, 0))
    t += _quad((-W, -a, 0), (-a, -a, 0), (-a, a, 0), (-W, a, 0)) + _quad((a, -a, 0), (W, -a, 0), (W, a, 0), (a, a, 0))
    return t


class DropCutterExactTest(unittest.TestCase):
    def test_tilted_plane_ball_flat_bull(self):
        for deg in (10, 30, 45, 60):
            m = math.tan(math.radians(deg))
            th = math.atan(m)
            mesh = base.Mesh(_tilted(m))
            for x in (-10.0, 0.0, 7.3):
                self.assertAlmostEqual(base.drop_cutter(mesh, base.Cutter("ball", 10), x, 1),
                                       m * x + R * (math.sqrt(1 + m * m) - 1), places=5)
                self.assertAlmostEqual(base.drop_cutter(mesh, base.Cutter("flat", 10), x, 1),
                                       m * x + R * m, places=5)
                rc = 1.5
                self.assertAlmostEqual(base.drop_cutter(mesh, base.Cutter("bull", 10, rc), x, 1),
                                       m * x + (R - rc) * m + rc * (1 / math.cos(th) - 1), places=5)

    def test_sphere_ball(self):
        S, n, m = 20.0, 96, 48
        mesh = base.Mesh(_dome(S, n, m))
        sag = S * (1 - math.cos(math.pi / n)) + S * (1 - math.cos(math.pi / 2 / m))
        for d in (0, 5, 10, 15):
            got = base.drop_cutter(mesh, base.Cutter("ball", 10), d * 0.6, d * 0.8)
            exact = math.sqrt((S + R) ** 2 - d * d) - R
            self.assertLessEqual(got, exact + 1e-6)       # facetado fica dentro da esfera
            self.assertGreater(got, exact - sag * 1.2)

    def test_vertical_step_edge(self):
        mesh = base.Mesh(_box(15, 10))
        for e in (0.0, 1.0, 3.0, 4.9):
            self.assertAlmostEqual(base.drop_cutter(mesh, base.Cutter("flat", 10), 15 + e, 0), 10.0, places=5)
            # Ball sobre a aresta: antes descia até 5 mm (invadia o degrau).
            self.assertAlmostEqual(base.drop_cutter(mesh, base.Cutter("ball", 10), 15 + e, 0),
                                   10 - (R - math.sqrt(R * R - e * e)), places=5)
        self.assertAlmostEqual(base.drop_cutter(mesh, base.Cutter("flat", 10), 20.5, 0), 0.0, places=6)

    def test_no_gouge_brute_force(self):
        random.seed(7)
        tris = _box(12, 8)
        mesh = base.Mesh(tris)

        def samples(tri, n=24):
            a, b, c = tri
            for i in range(n + 1):
                for j in range(n + 1 - i):
                    u, v = i / n, j / n
                    w = 1 - u - v
                    yield (a[0] * w + b[0] * u + c[0] * v, a[1] * w + b[1] * u + c[1] * v,
                           a[2] * w + b[2] * u + c[2] * v)

        pts = [q for t in tris for q in samples(t)]
        for cutter in (base.Cutter("ball", 8), base.Cutter("flat", 8), base.Cutter("bull", 8, 1.5)):
            for _ in range(25):
                x, y = random.uniform(-20, 20), random.uniform(-20, 20)
                z = base.drop_cutter(mesh, cutter, x, y)
                top = max((sz - cutter.rise(math.hypot(sx - x, sy - y)) for sx, sy, sz in pts
                           if math.hypot(sx - x, sy - y) <= cutter.radius), default=-1e9)
                self.assertLessEqual(top - z, 1e-6, (cutter.kind, x, y))

    def test_spatial_index_matches_full_scan(self):
        tris = _dome(15, 32, 16)
        mesh = base.Mesh(tris)
        cutter = base.Cutter("bull", 6, 1.0)
        random.seed(3)
        for _ in range(30):
            x, y = random.uniform(-30, 30), random.uniform(-30, 30)
            full = max((base._eval_tri(t, cutter, x, y) for t in tris), default=-float("inf"))
            got = base.drop_cutter(mesh, cutter, x, y)
            if full == -float("inf"):
                continue
            self.assertAlmostEqual(got, max(full, mesh.zmin) if full < mesh.zmin else full, places=9)


def _frustum(r0, r1, H, n=128, W=60.0):
    t = []
    for i in range(n):
        a0, a1 = 2 * math.pi * i / n, 2 * math.pi * (i + 1) / n
        b0, b1 = (r0 * math.cos(a0), r0 * math.sin(a0), 0.0), (r0 * math.cos(a1), r0 * math.sin(a1), 0.0)
        u0, u1 = (r1 * math.cos(a0), r1 * math.sin(a0), H), (r1 * math.cos(a1), r1 * math.sin(a1), H)
        q0, q1 = (W * math.cos(a0), W * math.sin(a0), 0.0), (W * math.cos(a1), W * math.sin(a1), 0.0)
        t += [(b0, b1, u1), (b0, u1, u0), ((0.0, 0.0, H), u0, u1), (b0, q0, q1), (b0, q1, b1)]
    return t


class WaterlineExactTest(unittest.TestCase):
    def test_sloped_wall_loop_matches_drop_cutter_contour(self):
        from fcam.mill3d import toolpath as t3
        mesh = base.Mesh(_frustum(20.0, 10.0, 20.0))   # parede a 63,4°
        z = 10.0
        for cutter in (base.Cutter("ball", 10), base.Cutter("bull", 10, 1.5)):
            sl = []
            loops, _ = t3._mesh_section_loops(mesh, z, 0, 90, slopes_out=sl)
            i = min(range(len(loops)), key=lambda k: sum(math.hypot(x, y) for x, y in loops[k]) / len(loops[k]))
            loop = loops[i]
            eff = [(x * (1 + cutter.radius / math.hypot(x, y)), y * (1 + cutter.radius / math.hypot(x, y)))
                   for x, y in loop]
            ref = t3._refine_waterline_loop(eff, loop, sl[i], cutter, mesh, z)
            lo, hi = 0.0, 60.0
            for _ in range(50):
                mid = (lo + hi) / 2
                if base.drop_cutter(mesh, cutter, mid, 0.0) > z + 1e-9:
                    lo = mid
                else:
                    hi = mid
            r = sum(math.hypot(x, y) for x, y in ref) / len(ref)
            self.assertAlmostEqual(r, hi, delta=0.01, msg=cutter.kind)   # antes: +1,9 mm (bola)
            for x, y in ref[::16]:
                self.assertLessEqual(base.drop_cutter(mesh, cutter, x, y), z + 1e-3)


if __name__ == "__main__":
    unittest.main()
