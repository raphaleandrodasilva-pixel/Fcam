"""Malha, ferramentas 3D e drop-cutter (fallback próprio quando OCL não está instalado)."""

from __future__ import annotations

from .. import tolerances as _tol

import math
from typing import Any

from .. import coords as coord
from ..toolpath import ToolpathError
from ..toolpath.progress import tick as _progress_tick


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
        if d > self.radius + _tol.EPS:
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
        if -_tol.EPS <= t <= 1.0 + _tol.EPS:
            out.append((p0[0] + dx * t, p0[1] + dy * t))
    return out


def _edge_max(p0, p1, cutter: Cutter, px: float, py: float, floor: float = -float("inf")) -> float:
    """Maior Z de ponta tocando a aresta p0-p1 (exato a ~_tol.POINT mm).

    Ao longo da aresta f(t) = z(t) − rise(d(t)) é côncava (z linear, d convexa,
    rise convexa e crescente), então a busca pela razão áurea acha o máximo.
    """
    if p0[2] <= floor and p1[2] <= floor:
        return -float("inf")  # rise >= 0: nunca passa do vértice mais alto
    R = cutter.radius
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    a = dx * dx + dy * dy
    if a <= 1e-18:
        return -float("inf")  # aresta vertical: os vértices já cobrem
    fx, fy = p0[0] - px, p0[1] - py
    b = 2.0 * (fx * dx + fy * dy)
    c = fx * fx + fy * fy - R * R
    disc = b * b - 4.0 * a * c
    if disc < 0.0:
        return -float("inf")
    sq = math.sqrt(disc)
    t0 = max(0.0, (-b - sq) / (2.0 * a))
    t1 = min(1.0, (-b + sq) / (2.0 * a))
    if t0 > t1:
        return -float("inf")
    dz = p1[2] - p0[2]

    def f(t: float) -> float:
        x = fx + dx * t
        y = fy + dy * t
        return p0[2] + dz * t - cutter.rise(min(R, math.sqrt(x * x + y * y)))

    best = max(f(t0), f(t1))
    if cutter.kind == "flat":
        return best  # rise = 0: f linear, máximo numa ponta
    if cutter.kind == "ball":
        # Forma fechada: com s ao longo da aresta, f = k·s + sqrt(ρ² − (s − s0)²) − R
        # tem máximo em s − s0 = k·ρ / sqrt(1 + k²).
        L = math.sqrt(a)
        k = dz / L
        s0 = -(fx * dx + fy * dy) / L
        h2 = max(0.0, fx * fx + fy * fy - s0 * s0)
        rho2 = R * R - h2
        if rho2 > 0.0:
            s_opt = s0 + k * math.sqrt(rho2) / math.sqrt(1.0 + k * k)
            t_opt = min(t1, max(t0, s_opt / L))
            best = max(best, f(t_opt))
        return best
    g = 0.6180339887498949
    lo, hi = t0, t1
    x1 = hi - g * (hi - lo)
    x2 = lo + g * (hi - lo)
    f1, f2 = f(x1), f(x2)
    eps_t = _tol.LINEAR / math.sqrt(a)  # 0,1 µm ao longo da aresta (f é plana no máximo)
    for _ in range(40):
        if hi - lo <= eps_t:
            break
        if f1 < f2:
            lo, x1, f1 = x1, x2, f2
            x2 = lo + g * (hi - lo)
            f2 = f(x2)
        else:
            hi, x2, f2 = x2, x1, f1
            x1 = hi - g * (hi - lo)
            f1 = f(x1)
    return max(best, f1, f2)


def _eval_tri(tri, cutter: Cutter, px: float, py: float, floor: float = -float("inf")) -> float:
    """Maior Z de ponta (efetivo) que toca este triângulo sob a ferramenta.

    Exato: f(q) = z(q) − rise(|q − p|) é côncava no disco ∩ triângulo, então o
    máximo está no ótimo livre do plano (contato na direção do gradiente),
    no arco da borda da ferramenta ou nas arestas (com os vértices).
    """
    a, b, c = tri
    R = cutter.radius
    best = -float("inf")
    for p in (a, b, c):
        d = math.hypot(p[0] - px, p[1] - py)
        if d <= R + _tol.EPS:
            best = max(best, p[2] - cutter.rise(min(d, R)))
    for p0, p1 in ((a, b), (b, c), (c, a)):
        best = max(best, _edge_max(p0, p1, cutter, px, py, max(best, floor)))
    plane = _plane_of_tri(a, b, c)
    if plane is None:
        return best
    gx, gy, g0 = plane
    gmag = math.hypot(gx, gy)
    if gmag <= 1e-12:
        if _point_in_tri_xy(px, py, a, b, c):
            best = max(best, g0)
        return best
    sin_t = gmag / math.sqrt(1.0 + gmag * gmag)
    if cutter.kind == "ball":
        r_opt = R * sin_t
    elif cutter.kind == "flat":
        r_opt = R
    else:
        r_opt = cutter.flat_radius + max(0.0, min(cutter.corner_radius, R)) * sin_t
    ux, uy = gx / gmag, gy / gmag
    for r in {min(R, r_opt), R}:
        qx, qy = px + ux * r, py + uy * r
        if _point_in_tri_xy(qx, qy, a, b, c):
            best = max(best, gx * qx + gy * qy + g0 - cutter.rise(r))
    return best


def _mesh_grid(mesh: "Mesh") -> tuple[float, float, float, dict[tuple[int, int], list[int]]]:
    """Índice espacial XY (grade uniforme) dos triângulos, guardado na malha."""
    grid = getattr(mesh, "_xy_grid", None)
    if grid is not None:
        return grid
    tris = mesh.triangles
    n = max(1, len(tris))
    w = max(_tol.POINT, mesh.xmax - mesh.xmin)
    h = max(_tol.POINT, mesh.ymax - mesh.ymin)
    cell = max(math.sqrt(w * h / n) * 2.0, max(w, h) / 512.0, 1e-3)
    cells: dict[tuple[int, int], list[int]] = {}
    x0, y0 = mesh.xmin, mesh.ymin
    for idx, tri in enumerate(tris):
        i0 = int((min(tri[0][0], tri[1][0], tri[2][0]) - x0) // cell)
        i1 = int((max(tri[0][0], tri[1][0], tri[2][0]) - x0) // cell)
        j0 = int((min(tri[0][1], tri[1][1], tri[2][1]) - y0) // cell)
        j1 = int((max(tri[0][1], tri[1][1], tri[2][1]) - y0) // cell)
        for i in range(i0, i1 + 1):
            for j in range(j0, j1 + 1):
                cells.setdefault((i, j), []).append(idx)
    grid = (x0, y0, cell, cells)
    mesh._xy_grid = grid
    return grid


def _near_triangles(mesh: "Mesh", x: float, y: float, r: float) -> list[int]:
    x0, y0, cell, cells = _mesh_grid(mesh)
    i0, i1 = int((x - r - x0) // cell), int((x + r - x0) // cell)
    j0, j1 = int((y - r - y0) // cell), int((y + r - y0) // cell)
    if (i1 - i0 + 1) * (j1 - j0 + 1) > 4 * len(cells) + 16:
        return list(range(len(mesh.triangles)))
    out: set[int] = set()
    for i in range(i0, i1 + 1):
        for j in range(j0, j1 + 1):
            lst = cells.get((i, j))
            if lst:
                out.update(lst)
    return sorted(out)


_OCL_PROBE: bool | None = None
_OCL_PROBE_DETAIL = ""


def ocl_probe_state() -> bool | None:
    """Resultado já conhecido do teste da OpenCamLib (None = ainda não testado)."""
    return _OCL_PROBE


def opencamlib_unvalidated_warning() -> str:
    return ("OpenCamLib ativada (FCAM_USE_OCL=1) e não validada no FCam: confira o percurso "
            "no simulador. O cálculo próprio padrão é validado contra geometria exata.")


def own_engine_note() -> str:
    """Informação (não é aviso) sobre o motor 3D padrão."""
    return ("Cálculo 3D próprio do FCam (drop-cutter e waterline exatos, validados contra "
            "geometria analítica em tests/test_mill3d_exact.py).")


def missing_ocl_warning() -> str:
    """Compatibilidade: antes o cálculo próprio era tratado como 'fallback'."""
    return own_engine_note()


def ocl_enabled() -> bool:
    """A OpenCamLib real só é usada quando pedida (FCAM_USE_OCL=1)."""
    import os
    return str(os.environ.get("FCAM_USE_OCL", "") or "").strip() in ("1", "true", "sim", "yes")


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
            return ocl_enabled() and _probe_real_ocl()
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
    if rc <= _tol.EPS:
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


def _tri_arrays(mesh: Mesh) -> Any:
    arr = getattr(mesh, "_tri_np", None)
    if arr is None:
        import numpy as np
        T = np.asarray(mesh.triangles, dtype=float).reshape(-1, 3, 3)
        arr = (T[:, :, 0].min(axis=1), T[:, :, 0].max(axis=1), T[:, :, 1].min(axis=1),
               T[:, :, 1].max(axis=1), T[:, :, 2].max(axis=1))
        mesh._tri_np = arr
    return arr


def _rise_array(cutter: Cutter, d: Any) -> Any:
    import numpy as np
    R = cutter.radius
    d = np.minimum(d, R)
    if cutter.kind == "ball":
        return R - np.sqrt(np.maximum(0.0, R * R - d * d))
    if cutter.kind == "flat":
        return np.zeros_like(d)
    rc = max(0.0, min(cutter.corner_radius, R))
    if rc <= 1e-12:
        return np.zeros_like(d)
    dd = np.clip(d - (R - rc), 0.0, rc)
    return rc - np.sqrt(np.maximum(0.0, rc * rc - dd * dd))


def _drop_cutter_bounded(mesh: Mesh, cutter: Cutter, x: float, y: float, near: list[int]) -> float | None:
    """Drop-cutter exato com poda por limite superior (numpy).

    Para cada triângulo, Zmáx − rise(distância até a caixa XY) limita o que ele
    pode contribuir (z ≤ Zmáx e rise cresce com a distância). Avaliando em ordem
    decrescente desse limite, paramos assim que ele não supera o melhor achado."""
    try:
        import numpy as np
        bx0, bx1, by0, by1, zmax = _tri_arrays(mesh)
        idx = np.asarray(near, dtype=np.int64)
        dx = np.maximum(0.0, np.maximum(bx0[idx] - x, x - bx1[idx]))
        dy = np.maximum(0.0, np.maximum(by0[idx] - y, y - by1[idx]))
        d = np.hypot(dx, dy)
        keep = d <= cutter.radius + 1e-7
        idx, d = idx[keep], d[keep]
        if not len(idx):
            return -float("inf")
        ub = zmax[idx] - _rise_array(cutter, d)
        order = np.argsort(-ub)
    except Exception:
        return None
    tris = mesh.triangles
    best = -float("inf")
    for k, bound in zip(idx[order].tolist(), ub[order].tolist()):
        if bound <= best:
            break
        val = _eval_tri(tris[k], cutter, x, y, best)
        if val > best:
            best = val
    return best


def drop_cutter(mesh: Mesh, cutter: Cutter, x: float, y: float,
                z_min: float | None = None) -> float:
    """Z da ponta (efetivo) para a ferramenta em (x,y) sem invadir a malha."""
    _progress_tick()
    if ocl_available():
        val = drop_cutter_ocl(mesh, cutter, x, y, z_min=z_min)
        if val is not None:
            return float(val)
    if not mesh.triangles:
        return -float("inf")
    R = cutter.radius
    best = -float("inf")
    tris = mesh.triangles
    zmax = getattr(mesh, "_tri_zmax", None)
    if zmax is None:
        zmax = [max(t[0][2], t[1][2], t[2][2]) for t in tris]
        mesh._tri_zmax = zmax
    near = _near_triangles(mesh, x, y, R)
    if len(near) > 24:
        fast = _drop_cutter_bounded(mesh, cutter, x, y, near)
        if fast is not None:
            best = fast
            near = []
    # Do mais alto para o mais baixo: a ponta nunca fica acima do vértice mais
    # alto do triângulo (rise >= 0), então dá para parar cedo.
    for k in sorted(near, key=zmax.__getitem__, reverse=True):
        if zmax[k] <= best:
            break
        tri = tris[k]
        if (max(tri[0][0], tri[1][0], tri[2][0]) < x - R - 1e-7
                or min(tri[0][0], tri[1][0], tri[2][0]) > x + R + 1e-7
                or max(tri[0][1], tri[1][1], tri[2][1]) < y - R - 1e-7
                or min(tri[0][1], tri[1][1], tri[2][1]) > y + R + 1e-7):
            continue
        val = _eval_tri(tri, cutter, x, y, best)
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
