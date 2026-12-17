"""Malha, ferramentas 3D e drop-cutter (fallback próprio quando OCL não está instalado)."""

from __future__ import annotations

import math
from typing import Any

from .. import coords as coord
from ..toolpath import ToolpathError


class Cutter:
    """Cortador efetivo para drop-cutter/waterline.

    kind: 'flat' (reta/CylCutter), 'ball' (esférica/BallCutter), 'bull' (toroidal/BullCutter).
    """

    def __init__(self, kind: str, diameter: float, corner_radius: float = 0.0, length: float = 0.0):
        self.kind = kind
        self.diameter = float(diameter)
        self.radius = float(diameter) / 2.0
        self.corner_radius = float(corner_radius)
        self.length = float(length)

    @property
    def flat_radius(self) -> float:
        if self.kind == "ball":
            return 0.0
        if self.kind == "flat":
            return self.radius
        return max(0.0, self.radius - self.corner_radius)

    def rise(self, d: float) -> float:
        """Altura da superfície inferior da ferramenta a uma distância radial d do centro."""
        if d > self.radius + 1e-9:
            return float("inf")
        if self.kind == "ball":
            r = self.radius
            return r - math.sqrt(max(0.0, r * r - d * d))
        if self.kind == "flat":
            return 0.0
        rc = max(0.0, min(self.corner_radius, self.radius))
        flat = self.radius - rc
        if d <= flat + 1e-12:
            return 0.0
        if rc <= 1e-12:
            return 0.0
        dd = min(rc, d - flat)
        return rc - math.sqrt(max(0.0, rc * rc - dd * dd))

    def cull_z(self, z_surface: float, d: float) -> float:
        """Z da ponta da ferramenta quando toca a superfície em z_surface a distância d."""
        return z_surface - self.rise(d)


def cutter_from_tool(tool: dict[str, Any], stock_allowance: float = 0.0) -> Cutter:
    """Aplica a regra de sobremetal s do documento (D1)."""
    kind_raw = str(tool.get("type", "flat_end_mill") or "flat_end_mill")
    d = float(tool.get("diameter", 0.0) or 0.0)
    if d <= 0.0:
        raise ToolpathError("A ferramenta 3D tem diâmetro zero.")
    s = max(0.0, float(stock_allowance or 0.0))
    length = float(tool.get("flute_length", 0.0) or 0.0)
    if kind_raw == "ball_end_mill":
        return Cutter("ball", d + 2.0 * s, (d + 2.0 * s) / 2.0, length)
    if kind_raw == "bull_nose_end_mill":
        rc = float(tool.get("corner_radius", 0.0) or 0.0)
        rc_eff = min((d + 2.0 * s) / 2.0, rc + s)
        return Cutter("bull", d + 2.0 * s, rc_eff, length)
    # reta (e demais fresas) => BullCutter(D+2s, s)
    return Cutter("bull", d + 2.0 * s, min((d + 2.0 * s) / 2.0, s), length)


class Mesh:
    """Malha triangular em coordenadas do WCS do setup."""

    def __init__(self, triangles: list[tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]]):
        self.triangles = triangles
        xs = [p[0] for tri in triangles for p in tri]
        ys = [p[1] for tri in triangles for p in tri]
        zs = [p[2] for tri in triangles for p in tri]
        if unique_z := zs:
            self.zmin, self.zmax = min(unique_z), max(unique_z)
        else:
            self.zmin = self.zmax = 0.0
        self.xmin, self.xmax = (min(xs), max(xs)) if xs else (0.0, 0.0)
        self.ymin, self.ymax = (min(ys), max(ys)) if ys else (0.0, 0.0)

    def __len__(self) -> int:
        return len(self.triangles)


def tessellate_shape(shape: Any, origin: list[float] | tuple[float, float, float] | None = None,
                     tolerance: float = 0.1) -> Mesh:
    """Tessela a forma e desloca os vértices para o WCS (subtrai a origem global)."""
    if shape is None:
        raise ToolpathError("O modelo do setup não tem shape para o fresamento 3D.")
    try:
        if shape.isNull():
            raise ValueError
        vertices, facets = shape.tessellate(max(0.01, float(tolerance or 0.1)))
    except Exception as exc:
        raise ToolpathError(f"Não foi possível tessellar a malha do modelo: {exc}") from exc
    origin_t = (float(origin[0]), float(origin[1]), float(origin[2])) if origin else (0.0, 0.0, 0.0)
    verts = [coord.to_wcs_xyz_origin(v.x, v.y, v.z, origin_t) for v in vertices]
    tris = []
    for f in facets:
        try:
            a, b, c = verts[int(f[0])], verts[int(f[1])], verts[int(f[2])]
        except Exception:
            continue
        if a == b or b == c or a == c:
            continue
        # garante normal com Z para cima
        ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
        nz = ux * vy - uy * vx
        if abs(nz) <= 1e-14 and uz == 0 and vz == 0:
            continue
        if nz < 0:
            b, c = c, b
        tris.append((a, b, c))
    if not tris:
        raise ToolpathError("A malha do modelo ficou vazia.")
    return Mesh(tris)


def _point_in_tri_xy(x: float, y: float, a, b, c, eps: float = 1e-7) -> bool:
    def sign(p1, p2, p3):
        return (p1[0] - p3[0]) * (p2[1] - p3[1]) - (p2[0] - p3[0]) * (p1[1] - p3[1])
    d1 = sign((x, y), a, b)
    d2 = sign((x, y), b, c)
    d3 = sign((x, y), c, a)
    has_neg = d1 < -eps or d2 < -eps or d3 < -eps
    has_pos = d1 > eps or d2 > eps or d3 > eps
    return not (has_neg and has_pos)


def _plane_of_tri(a, b, c):
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    nx = uy * vz - uz * vy
    ny = uz * vx - ux * vz
    nz = ux * vy - uy * vx
    if abs(nz) < 1e-14:
        return None
    # z = gx*x + gy*y + g0 (normal apontando para Z+)
    gx = -nx / nz
    gy = -ny / nz
    g0 = a[2] - gx * a[0] - gy * a[1]
    return gx, gy, g0


def _circle_edge_intersections(px: float, py: float, radius: float, p0, p1):
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    fx, fy = p0[0] - px, p0[1] - py
    A = dx * dx + dy * dy
    if A <= 1e-18:
        return []
    B = 2.0 * (fx * dx + fy * dy)
    C = fx * fx + fy * fy - radius * radius
    disc = B * B - 4.0 * A * C
    if disc < 0.0:
        return []
    sq = math.sqrt(max(0.0, disc))
    ts = [(-B - sq) / (2.0 * A), (-B + sq) / (2.0 * A)]
    out = []
    for t in ts:
        if -1e-9 <= t <= 1.0 + 1e-9:
            out.append((p0[0] + dx * t, p0[1] + dy * t))
    return out


def _eval_tri(tri, cutter: Cutter, px: float, py: float) -> float:
    """Maior Z de ponta (efetivo) que toca este triângulo sob a ferramenta."""
    a, b, c = tri
    R = cutter.radius
    best = -float("inf")
    plane = _plane_of_tri(a, b, c)
    if plane is None:
        # triângulo vertical: considera vértices/arestas se dentro do raio
        candidates = [a, b, c]
        for p in candidates:
            d = math.hypot(p[0] - px, p[1] - py)
            if d <= R + 1e-9:
                best = max(best, p[2] - cutter.rise(d))
        return best
    gx, gy, g0 = plane

    def z_plane(x: float, y: float) -> float:
        return gx * x + gy * y + g0

    # Contato exato para esfera (ball) com a superfície plana do triângulo.
    if cutter.kind == "ball":
        norm = math.sqrt(1.0 + gx * gx + gy * gy)
        cx = px + R * gx / norm
        cy = py + R * gy / norm
        if _point_in_tri_xy(cx, cy, a, b, c):
            best = max(best, z_plane(px, py) + R * (norm - 1.0))
    # Candidatos genéricos (vértices, cruzamentos borda-círculo, ponto de gradiente).
    cand_xy = []
    for p in (a, b, c):
        d = math.hypot(p[0] - px, p[1] - py)
        if d <= R + 1e-9:
            cand_xy.append((p[0], p[1]))
    for p0, p1 in ((a, b), (b, c), (c, a)):
        for q in _circle_edge_intersections(px, py, R, p0, p1):
            cand_xy.append(q)
    gmag = math.hypot(gx, gy)
    if gmag > 1e-12:
        for radius in ({0.0, cutter.flat_radius, max(0.0, (cutter.flat_radius + R) / 2.0), R} if cutter.kind == "bull" else {R}):
            if radius <= 1e-9:
                continue
            qx, qy = px + gx / gmag * radius, py + gy / gmag * radius
            if _point_in_tri_xy(qx, qy, a, b, c):
                cand_xy.append((qx, qy))
    # Para toroidal (bull), amostra anéis para achar o contato no raio de canto.
    if cutter.kind == "bull":
        rc = cutter.corner_radius
        flat = cutter.flat_radius
        if rc > 1e-9:
            for frac in (0.25, 0.5, 0.75, 1.0):
                radius = flat + (R - flat) * frac
                steps = 24
                for k in range(steps):
                    ang = 2.0 * math.pi * k / steps
                    qx, qy = px + radius * math.cos(ang), py + radius * math.sin(ang)
                    if _point_in_tri_xy(qx, qy, a, b, c):
                        cand_xy.append((qx, qy))
    for qx, qy in cand_xy:
        d = math.hypot(qx - px, qy - py)
        if d <= R + 1e-7:
            best = max(best, z_plane(qx, qy) - cutter.rise(min(d, R)))
    return best


_OCL_PROBE: bool | None = None
_OCL_PROBE_DETAIL = ""


def ocl_probe_state() -> bool | None:
    """Resultado já conhecido do teste da OpenCamLib (None = ainda não testado)."""
    return _OCL_PROBE


def opencamlib_unvalidated_warning() -> str:
    return ("OpenCamLib real em uso, mas ainda não validada: conferir o percurso e testar na máquina do autor.")


def missing_ocl_warning() -> str:
    tail = " OpenCamLib real não validada; testar na máquina do autor."
    if _OCL_PROBE is False:
        return ("OpenCamLib instalada mas instável/indisponível neste ambiente: usando cálculo próprio "
                "(fallback) para drop-cutter/waterline 3D." + tail)
    return ("OpenCamLib não instalada: usando cálculo próprio (fallback) para drop-cutter/waterline 3D."
            + tail)


def _is_real_ocl(ocl_mod: Any) -> bool:
    path = str(getattr(ocl_mod, "__file__", "") or "")
    return bool(path)


def _probe_real_ocl() -> bool:
    """Testa a OpenCamLib real em subprocesso (ela pode falhar por binário/ambiente).

    Um segfault da biblioteca nativa não pode derrubar o FreeCAD nem os testes.
    """
    global _OCL_PROBE, _OCL_PROBE_DETAIL
    if _OCL_PROBE is not None:
        return _OCL_PROBE
    import shutil
    import subprocess
    import sys

    script = r"""
import opencamlib as ocl
surf = ocl.STLSurf()
a=(-5,-5,-2.5); b=(5,-5,2.5); c=(5,5,2.5); d=(-5,5,-2.5)
for tri in ((a,b,c),(a,c,d)):
    surf.addTriangle(ocl.Triangle(ocl.Point(*tri[0]), ocl.Point(*tri[1]), ocl.Point(*tri[2])))
pdc = ocl.PathDropCutter(); pdc.setSTL(surf); pdc.setCutter(ocl.BallCutter(6,20))
pdc.setSampling(0.2); pdc.setZ(-10.0)
path = ocl.Path(); path.append(ocl.Line(ocl.Point(0,0,0), ocl.Point(1,0,0)))
pdc.setPath(path); pdc.run(); pts = pdc.getCLPoints()
print('OK', len(pts), pts[0].z if pts else -999)
"""
    candidates = []
    for cand in (shutil.which("python3"), "/usr/bin/python3", sys.executable):
        if cand and cand not in candidates:
            candidates.append(cand)
    for exe in candidates:
        try:
            proc = subprocess.run([exe, "-c", script], capture_output=True, text=True, timeout=8)
        except Exception as exc:
            _OCL_PROBE_DETAIL = str(exc)
            continue
        out = (proc.stdout or "") + (proc.stderr or "")
        if proc.returncode == 0 and "OK" in out:
            _OCL_PROBE = True
            _OCL_PROBE_DETAIL = ""
            return True
        _OCL_PROBE_DETAIL = f"{exe}: rc={proc.returncode}"
    _OCL_PROBE = False
    return False


def ocl_available() -> bool:
    try:
        from . import HAS_OCL, ocl
        if not (HAS_OCL and ocl is not None):
            return False
        if _is_real_ocl(ocl):
            return _probe_real_ocl()
        # OCL simulada/injetada em testes (sem arquivo nativo) roda em processo.
        return True
    except Exception:
        return False


def _ocl_surface(mesh: Mesh) -> Any:
    from . import ocl
    cached = getattr(mesh, "_ocl_surface", None)
    if cached is not None and getattr(mesh, "_ocl_surface_mod", None) is ocl:
        return cached
    surf = ocl.STLSurf()
    for tri in mesh.triangles:
        surf.addTriangle(ocl.Triangle(
            ocl.Point(float(tri[0][0]), float(tri[0][1]), float(tri[0][2])),
            ocl.Point(float(tri[1][0]), float(tri[1][1]), float(tri[1][2])),
            ocl.Point(float(tri[2][0]), float(tri[2][1]), float(tri[2][2])),
        ))
    try:
        mesh._ocl_surface = surf
        mesh._ocl_surface_mod = ocl
    except Exception:
        pass
    return surf


def _ocl_cutter(cutter: Cutter) -> Any:
    from . import ocl
    length = max(10.0, float(cutter.length or 0.0))
    dia = float(cutter.diameter)
    if cutter.kind == "ball":
        return ocl.BallCutter(dia, max(length, dia))
    if cutter.kind == "flat":
        return ocl.CylCutter(dia, length)
    rc = max(0.0, min(dia / 2.0, float(cutter.corner_radius)))
    if rc <= 1e-9:
        return ocl.CylCutter(dia, length)
    return ocl.BullCutter(dia, rc, length)


def drop_cutter_ocl(mesh: Mesh, cutter: Cutter, x: float, y: float,
                    z_min: float | None = None) -> float | None:
    """Drop-cutter via OpenCamLib quando instalado; None se indisponível/erro."""
    if not ocl_available():
        return None
    try:
        from . import ocl
        surf = _ocl_surface(mesh)
        pdc = ocl.PathDropCutter()
        pdc.setSTL(surf)
        pdc.setCutter(_ocl_cutter(cutter))
        try:
            pdc.setSampling(0.05)
        except Exception:
            pass
        pdc.setZ(float(mesh.zmin - 1.0 if z_min is None else z_min))
        path = ocl.Path()
        # Segmento curto com o alvo como primeiro ponto (linha degenerada de
        # comprimento zero pode derrubar o OCL em algumas versões).
        path.append(ocl.Line(ocl.Point(float(x), float(y), 0.0),
                              ocl.Point(float(x) + 0.2, float(y), 0.0)))
        pdc.setPath(path)
        pdc.run()
        pts = list(pdc.getCLPoints())
        if not pts:
            return None
        best = min(pts, key=lambda p: (float(p.x) - float(x)) ** 2 + (float(p.y) - float(y)) ** 2)
        return float(best.z)
    except Exception:
        return None


def waterline_ocl(mesh: Mesh, cutter: Cutter, z: float) -> list[list[tuple[float, float]]] | None:
    """Waterline via OpenCamLib (laços de centro da ferramenta); None se indisponível."""
    if not ocl_available():
        return None
    try:
        from . import ocl
        surf = _ocl_surface(mesh)
        wl = ocl.Waterline()
        wl.setSTL(surf)
        wl.setCutter(_ocl_cutter(cutter))
        try:
            wl.setSampling(0.2)
        except Exception:
            pass
        wl.setZ(float(z))
        wl.run()
        raw = list(wl.getLoops())
        loops: list[list[tuple[float, float]]] = []
        for loop in raw:
            pts = [(float(p.x), float(p.y)) for p in loop]
            if len(pts) >= 3:
                loops.append(pts)
        return loops
    except Exception:
        return None


def drop_cutter(mesh: Mesh, cutter: Cutter, x: float, y: float,
                z_min: float | None = None) -> float:
    """Z da ponta (efetivo) para a ferramenta em (x,y) sem invadir a malha."""
    if ocl_available():
        val = drop_cutter_ocl(mesh, cutter, x, y, z_min=z_min)
        if val is not None:
            return float(val)
    if not mesh.triangles:
        return -float("inf")
    R = cutter.radius
    best = -float("inf")
    for tri in mesh.triangles:
        if (max(tri[0][0], tri[1][0], tri[2][0]) < x - R - 1e-7
                or min(tri[0][0], tri[1][0], tri[2][0]) > x + R + 1e-7
                or max(tri[0][1], tri[1][1], tri[2][1]) < y - R - 1e-7
                or min(tri[0][1], tri[1][1], tri[2][1]) > y + R + 1e-7):
            continue
        val = _eval_tri(tri, cutter, x, y)
        if val > best:
            best = val
    if best == -float("inf"):
        if z_min is not None:
            return float(z_min)
        # ferramenta totalmente fora da projeção: usa o plano mais alto da malha
        return float(mesh.zmin if z_min is None else z_min)
    if z_min is not None and best < z_min:
        return float(z_min)
    return float(best)


def effective_to_real(tip_z: float, stock_allowance: float) -> float:
    """Regra D1: drop-cutter real Z = Z calculado + s."""
    return float(tip_z) + max(0.0, float(stock_allowance or 0.0))


def waterline_z(effective_z: float, stock_allowance: float = 0.0) -> float:
    """Waterline: calcula em z - s e grava em z (retorna z_efetivo para a malha)."""
    return float(effective_z) - max(0.0, float(stock_allowance or 0.0))
