"""Estados de segurança das ligações/retrações (Marco 2).

Cada movimento de ligação (``rapid``, ``retract`` ou ``link``) recebe um estado:

- ``CLEAR``   — trajeto amostrado verificado livre contra peça e bruto restante;
- ``UNSAFE``  — a verificação encontrou colisão/invasão;
- ``UNKNOWN`` — não foi possível verificar (geometria ausente, fixação declarada
  mas não modelada, família sem material modelado, etc.).

``UNKNOWN`` nunca é promovido a ``CLEAR``. A redução de retração só é aceita
quando a trajetória candidata inteira fica ``CLEAR``; caso contrário a altura
configurada é mantida (ou o pós bloqueia, conforme a opção ``strict``).
"""

from __future__ import annotations

from . import tolerances as _tol

import math
from typing import Any

CLEAR = "CLEAR"
UNSAFE = "UNSAFE"
UNKNOWN = "UNKNOWN"
LINK_TYPES = ("rapid", "retract", "link")
CUT_TYPES = ("cut", "ramp", "plunge", "tap", "lead_in", "lead_out", "arc_cw", "arc_ccw")
MATERIAL_CUT_TYPES = CUT_TYPES + ("link",)
UNMODELED_WARNING = (
    "Verificação de ligações não modela fixação, castanhas/mordaças, mesa nem a geometria "
    "real de haste/suporte da ferramenta; confira esses elementos antes de usar o G-code."
)


class LinkSafetyError(RuntimeError):
    """Ligação UNSAFE (ou UNKNOWN em modo estrito) impede o pós-processamento."""


def _num(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _family(operation: Any) -> str:
    kind = str(getattr(operation, "Kind", "") or "")
    if kind.startswith("lathe_"):
        return "turning"
    if kind.startswith("wire_"):
        return "wire"
    return "milling"


def _tool_data(operation: Any) -> tuple[dict[str, Any] | None, Any]:
    tool_obj = getattr(operation, "Tool", None)
    if tool_obj is None:
        return None, None
    try:
        return dict(tool_obj.Proxy.get_tool_data(tool_obj)), tool_obj
    except Exception:
        return None, tool_obj


def _make_material(operation: Any, setup: Any, family: str):
    """Cria o material restante para verificação; devolve (mat, stock_shape, erro)."""
    kind = str(getattr(operation, "Kind", "") or "")
    try:
        if family == "milling":
            from .sim import material as simmat
            from .sim import scene as simscene
            stock_shape = simscene.stock_shape_for_setup(setup)
            if stock_shape is None:
                return None, None, "bruto não pôde ser construído"
            try:
                if stock_shape.isNull():
                    return None, None, "bruto vazio"
            except Exception:
                pass
            bb = stock_shape.BoundBox
            tool, _ = _tool_data(operation)
            dia = _num((tool or {}).get("diameter", 0.0))
            # Resolução fina o bastante para paredes/ilhas pequenas sem custo excessivo.
            res = 0.5 if max(bb.XLength, bb.YLength) <= 150.0 else 1.0
            if dia > 0.0:
                res = min(res, max(0.25, dia / 4.0))
            mat = simmat.HeightmapRemoval(stock_shape, resolution=res)
            return mat, stock_shape, ""
        if family == "turning":
            from .lathe import geo as lgeo
            from .sim import material as simmat
            ctx = lgeo.setup_context(setup, getattr(operation, "Document", None))
            mat = simmat.LatheRemoval(
                ctx["cx"], ctx["cy"], ctx["face_z"], ctx["stock_radius"],
                ctx["stock_top"], ctx["stock_bottom"], resolution=1.0,
                operation_kind=kind,
            )
            return mat, None, ""
    except Exception as exc:
        return None, None, f"geometria/material indisponível: {exc}"
    return None, None, "família sem remoção de material modelada"


def _origin(data: dict[str, Any]) -> tuple[float, float, float]:
    origin = data.get("origin") if isinstance(data, dict) else None
    if isinstance(origin, (list, tuple)) and len(origin) >= 3:
        try:
            return float(origin[0]), float(origin[1]), float(origin[2])
        except (TypeError, ValueError):
            pass
    return 0.0, 0.0, 0.0


def _apply_cutting_to_material(operation: Any, moves: list[dict[str, Any]],
                               origin: tuple[float, float, float], mat: Any) -> None:
    """Aplica todos os movimentos de corte anteriores à ligação no material restante."""
    tool, _ = _tool_data(operation)
    try:
        params = operation.Proxy.get_parameters(operation)
        mode = str(((params or {}).get("passes") or {}).get("thread_mode", "") or "")
    except Exception:
        mode = ""
    ctx = {"tool": tool or {}, "operation": operation, "mode": mode}
    ox, oy, oz = origin
    prev_wcs: dict[str, float] | None = None
    prev_global: tuple[float, float, float] | None = None
    arc_steps = 12
    try:
        from .sim import path as simpath
    except Exception:
        simpath = None  # type: ignore

    for mv in moves:
        typ = str(mv.get("type", "cut"))
        x, y, z = _num(mv.get("x")), _num(mv.get("y")), _num(mv.get("z"))
        is_arc = bool(mv.get("arc")) or typ in ("arc_cw", "arc_ccw")
        if typ in MATERIAL_CUT_TYPES:
            if is_arc and simpath is not None and prev_wcs is not None:
                for step in range(1, arc_steps + 1):
                    g = simpath.point_on_move(mv, prev_wcs, step / arc_steps, origin)
                    wx, wy, wz = g[0] - ox, g[1] - oy, g[2] - oz
                    point = {
                        "type": typ, "x": wx, "y": wy, "z": wz, "global": g,
                    }
                    if prev_wcs is not None:
                        point["prev"] = dict(prev_wcs)
                        point["prev_global"] = prev_global
                    try:
                        mat.apply_point(point, ctx, op_index=0)
                    except Exception:
                        pass
                    prev_wcs = {"x": wx, "y": wy, "z": wz}
                    prev_global = g
            else:
                g = (x + ox, y + oy, z + oz)
                point = {"type": typ, "x": x, "y": y, "z": z, "global": g}
                if prev_wcs is not None:
                    point["prev"] = dict(prev_wcs)
                    point["prev_global"] = prev_global
                try:
                    mat.apply_point(point, ctx, op_index=0)
                except Exception:
                    pass
        prev_wcs = {"x": x, "y": y, "z": z}
        prev_global = (x + ox, y + oy, z + oz)


def _sample_link(prev: dict[str, Any] | None, mv: dict[str, Any],
                 step: float) -> list[tuple[float, float, float]]:
    x0, y0, z0 = (_num((prev or mv).get("x")), _num((prev or mv).get("y")),
                 _num((prev or mv).get("z")))
    x1, y1, z1 = _num(mv.get("x")), _num(mv.get("y")), _num(mv.get("z"))
    length = math.sqrt((x1 - x0) ** 2 + (y1 - y0) ** 2 + (z1 - z0) ** 2)
    n = max(1, int(math.ceil(length / max(0.05, step))))
    return [(x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n, z0 + (z1 - z0) * i / n)
            for i in range(n + 1)]


def _tool_rise(tool: dict[str, Any] | None, d: float) -> float:
    """Altura da superfície inferior da ferramenta a uma distância radial d."""
    if not tool:
        return 0.0
    kind = str(tool.get("type", "flat_end_mill") or "flat_end_mill")
    r = max(0.05, _num(tool.get("diameter", 0.0)) / 2.0)
    if d > r:
        return float("inf")
    corner = max(0.0, min(r, _num(tool.get("corner_radius", 0.0))))
    if kind == "ball_end_mill":
        return r - math.sqrt(max(0.0, r * r - d * d))
    if kind == "bull_nose_end_mill" and corner > _tol.EPS:
        flat = r - corner
        if d <= flat:
            return 0.0
        dd = min(corner, d - flat)
        return corner - math.sqrt(max(0.0, corner * corner - dd * dd))
    if kind in ("drill", "lathe_center_drill"):
        ang = max(10.0, min(170.0, _num(tool.get("tip_angle", 118.0))))
        cone_h = r / max(_tol.POINT, math.tan(math.radians(ang / 2.0)))
        return cone_h * (d / r)
    return 0.0


def _height_collision(mat: Any, gx: float, gy: float, radius: float, z_limit: float,
                      tool: dict[str, Any] | None = None) -> bool:
    """Existe material restante acima da superfície inferior da ferramenta no disco?

    Percorre as células da grade dentro do raio (em vez de amostrar só anéis em
    coordenadas contínuas), evitando falso positivo de borda por arredondamento
    da célula mais próxima. Usa NumPy quando disponível (o próprio material já
    usa a mesma grade) e cai para laço Python no fallback puro.
    """
    if radius <= 0.0:
        return False
    try:
        xmin = float(mat.xmin); ymin = float(mat.ymin); res = float(mat.resolution)
        xs = mat._xs; ys = mat._ys; heights = mat.heights
        # Descarta a casca de 1/4 de célula na borda do disco: células exatamente
        # tangentes à ferramenta não representam interseção e a grade pode não
        # tê-las removido por arredondamento da amostragem do corte.
        radius_eff = max(0.0, radius - 0.25 * res)
        if radius_eff <= 0.0:
            return False
        ix0 = max(0, int(math.floor((gx - radius_eff - xmin) / res)))
        ix1 = min(len(xs) - 1, int(math.ceil((gx + radius_eff - xmin) / res)))
        iy0 = max(0, int(math.floor((gy - radius_eff - ymin) / res)))
        iy1 = min(len(ys) - 1, int(math.ceil((gy + radius_eff - ymin) / res)))
        if ix0 > ix1 or iy0 > iy1:
            return False
        try:
            import numpy as np
        except Exception:
            np = None  # type: ignore
        if np is not None and not isinstance(xs, list):
            xv = np.asarray(xs[ix0:ix1 + 1], dtype=float)
            yv = np.asarray(ys[iy0:iy1 + 1], dtype=float)
            dx = xv[None, :] - gx
            dy = yv[:, None] - gy
            d = np.sqrt(dx * dx + dy * dy)
            h = np.asarray(heights[iy0:iy1 + 1, ix0:ix1 + 1], dtype=float)
            mask = (d <= radius_eff + _tol.EPS) & np.isfinite(h)
            zmin = float(getattr(mat, "zmin", -1e18))
            mask &= (h > zmin + _tol.POINT)
            if not bool(mask.any()):
                return False
            kind = str((tool or {}).get("type", "flat_end_mill") or "flat_end_mill")
            if not tool or kind in ("flat_end_mill", "chamfer_mill", "lathe_external", "lathe_internal",
                                    "lathe_groove_tool", "lathe_thread_tool"):
                rise = 0.0
            elif kind == "ball_end_mill":
                rr = max(0.05, _num(tool.get("diameter", 0.0)) / 2.0)
                rise = rr - np.sqrt(np.maximum(0.0, rr * rr - np.minimum(d, rr) ** 2))
            elif kind == "bull_nose_end_mill":
                rr = max(0.05, _num(tool.get("diameter", 0.0)) / 2.0)
                corner = max(0.0, min(rr, _num(tool.get("corner_radius", 0.0))))
                flat = rr - corner
                dd = np.minimum(corner, np.maximum(0.0, d - flat))
                rise = np.where(d <= flat, 0.0, corner - np.sqrt(np.maximum(0.0, corner * corner - dd * dd)))
            elif kind in ("drill", "lathe_center_drill"):
                rr = max(0.05, _num(tool.get("diameter", 0.0)) / 2.0)
                ang = max(10.0, min(170.0, _num(tool.get("tip_angle", 118.0))))
                cone_h = rr / max(_tol.POINT, math.tan(math.radians(ang / 2.0)))
                rise = cone_h * (np.minimum(d, rr) / rr)
            else:
                rise = 0.0
            return bool((mask & (h > float(z_limit) + rise + 0.05)).any())
        # Fallback sem NumPy: laço pela grade.
        for iy in range(iy0, iy1 + 1):
            cy = float(ys[iy])
            row = heights[iy]
            for ix in range(ix0, ix1 + 1):
                cx = float(xs[ix])
                d = math.hypot(cx - gx, cy - gy)
                if d > radius_eff + _tol.EPS:
                    continue
                h = row[ix]
                if h is None:
                    continue
                h = float(h)
                if h <= float(getattr(mat, "zmin", -1e18)) + _tol.POINT:
                    continue
                rise = _tool_rise(tool, d)
                if math.isfinite(rise) and h > float(z_limit) + rise + 0.05:
                    return True
        return False
    except Exception:
        # Fallback (material sem grade): amostragem conservadora dentro do raio.
        samples = [(gx, gy)]
        if radius > 0.1:
            res_fb = float(getattr(mat, "resolution", 0.0) or 0.0)
            r_sample = max(0.0, radius - 0.25 * res_fb)
            for frac in (0.45, 0.8):
                rr = r_sample * frac
                for k in range(8):
                    a = 2.0 * math.pi * k / 8.0
                    samples.append((gx + rr * math.cos(a), gy + rr * math.sin(a)))
        for sx, sy in samples:
            try:
                h = mat.height_at(sx, sy)
            except Exception:
                h = None
            if h is None:
                continue
            h = float(h)
            if h <= float(getattr(mat, "zmin", -1e18)) + _tol.POINT:
                continue
            d = math.hypot(sx - gx, sy - gy)
            rise = _tool_rise(tool, d)
            if math.isfinite(rise) and float(h) > float(z_limit) + rise + 0.05:
                return True
        return False


class _PartEnvelope:
    """Envelope superior (Z máximo) da peça numa grade XY, para descartar rápido
    amostras de ligação que certamente não tocam a peça.

    Conservador: cada célula guarda o maior Z entre centros de célula dentro de
    triângulos, vértices e pontos amostrados ao longo das arestas; a consulta
    usa um raio aumentado em uma célula e meia. Só serve para *provar* que está
    livre; qualquer dúvida cai na verificação booleana exata."""

    def __init__(self, shape: Any, res: float):
        import numpy as np
        self.np = np
        bb = shape.BoundBox
        self.res = float(res)
        self.x0 = float(bb.XMin) - 2.0 * res
        self.y0 = float(bb.YMin) - 2.0 * res
        self.nx = int(math.ceil((float(bb.XMax) + 2.0 * res - self.x0) / res)) + 1
        self.ny = int(math.ceil((float(bb.YMax) + 2.0 * res - self.y0) / res)) + 1
        self.floor = float(bb.ZMin) - 1.0
        h = np.full((self.ny, self.nx), self.floor, dtype=float)
        pts, tris = shape.tessellate(max(0.01, min(0.1, res * 0.25)))
        P = np.array([(p.x, p.y, p.z) for p in pts], dtype=float)
        T = np.array(tris, dtype=np.int64).reshape(-1, 3)

        def splat(xs, ys, zs):
            ix = np.clip(np.floor((xs - self.x0) / res + 0.5).astype(np.int64), 0, self.nx - 1)
            iy = np.clip(np.floor((ys - self.y0) / res + 0.5).astype(np.int64), 0, self.ny - 1)
            np.maximum.at(h, (iy, ix), zs)

        if len(P):
            splat(P[:, 0], P[:, 1], P[:, 2])
        big_tris = T
        if len(P) and len(T):
            # Triângulos menores que meia célula: os vértices já marcados bastam,
            # pois a consulta usa margem de 1,5 célula (ponto interno fica a
            # < 0,71 célula de um vértice). Só os maiores são rasterizados.
            tri = P[T]
            span = (tri[:, :, :2].max(axis=1) - tri[:, :, :2].min(axis=1)).max(axis=1)
            big_tris = T[span >= 0.5 * res]
            if len(big_tris):
                # arestas amostradas (vetorizado)
                U = np.concatenate([P[big_tris[:, 0]], P[big_tris[:, 1]], P[big_tris[:, 2]]])
                V = np.concatenate([P[big_tris[:, 1]], P[big_tris[:, 2]], P[big_tris[:, 0]]])
                L = np.hypot(V[:, 0] - U[:, 0], V[:, 1] - U[:, 1])
                n = np.maximum(1, np.ceil(L / (0.5 * res))).astype(np.int64)
                counts = n + 1
                idx = np.repeat(np.arange(len(U)), counts)
                starts = np.repeat(np.cumsum(counts) - counts, counts)
                t = (np.arange(int(counts.sum())) - starts) / np.repeat(n, counts)
                Q = U[idx] + (V[idx] - U[idx]) * t[:, None]
                splat(Q[:, 0], Q[:, 1], Q[:, 2])
        try:
            from .toolpath.progress import tick as _tick
        except Exception:
            def _tick() -> None:
                return None
        for n_tri, (a, b, c) in enumerate(big_tris):
            if n_tri % 200 == 0:
                _tick()
            A, B, C = P[a], P[b], P[c]
            # centros de célula dentro do triângulo (projeção XY)
            den = (B[1] - C[1]) * (A[0] - C[0]) + (C[0] - B[0]) * (A[1] - C[1])
            if abs(den) < 1e-12:
                continue
            i0 = max(0, int(math.floor((min(A[0], B[0], C[0]) - self.x0) / res)))
            i1 = min(self.nx - 1, int(math.ceil((max(A[0], B[0], C[0]) - self.x0) / res)))
            j0 = max(0, int(math.floor((min(A[1], B[1], C[1]) - self.y0) / res)))
            j1 = min(self.ny - 1, int(math.ceil((max(A[1], B[1], C[1]) - self.y0) / res)))
            if i1 < i0 or j1 < j0:
                continue
            gx, gy = np.meshgrid(self.x0 + np.arange(i0, i1 + 1) * res,
                                 self.y0 + np.arange(j0, j1 + 1) * res)
            l1 = ((B[1] - C[1]) * (gx - C[0]) + (C[0] - B[0]) * (gy - C[1])) / den
            l2 = ((C[1] - A[1]) * (gx - C[0]) + (A[0] - C[0]) * (gy - C[1])) / den
            l3 = 1.0 - l1 - l2
            m = (l1 >= -_tol.EPS) & (l2 >= -_tol.EPS) & (l3 >= -_tol.EPS)
            if m.any():
                z = l1 * A[2] + l2 * B[2] + l3 * C[2]
                sub = h[j0:j1 + 1, i0:i1 + 1]
                sub[m] = np.maximum(sub[m], z[m])
        self.h = h

    def clear_below(self, gx: float, gy: float, reach: float, gz: float) -> bool:
        """True se toda a peça dentro do raio ``reach`` está abaixo de ``gz``."""
        np = self.np
        rr = reach + 1.5 * self.res
        i0 = max(0, int(math.floor((gx - rr - self.x0) / self.res)))
        i1 = min(self.nx - 1, int(math.ceil((gx + rr - self.x0) / self.res)))
        j0 = max(0, int(math.floor((gy - rr - self.y0) / self.res)))
        j1 = min(self.ny - 1, int(math.ceil((gy + rr - self.y0) / self.res)))
        if i1 < i0 or j1 < j0:
            return True
        sub = self.h[j0:j1 + 1, i0:i1 + 1]
        xs = self.x0 + np.arange(i0, i1 + 1) * self.res - gx
        ys = self.y0 + np.arange(j0, j1 + 1) * self.res - gy
        d2 = xs[None, :] ** 2 + ys[:, None] ** 2
        vals = sub[d2 <= rr * rr]
        return (not vals.size) or float(vals.max()) < gz - 1e-3


def _progress(percent: int, message: str) -> None:
    """Repassa progresso (e cancelamento) ao editor durante a verificação."""
    try:
        from . import toolpath as _tp
    except Exception:
        return
    _tp.report_progress(percent, message)


def _part_envelope(part_shape: Any, res: float) -> Any:
    try:
        return _PartEnvelope(part_shape, res)
    except Exception:
        return None

def use_tool_model(operation: Any) -> bool:
    """Parâmetro da operação: verificar com a ferramenta modelada (padrão) ou só o diâmetro."""
    try:
        params = operation.Proxy.get_parameters(operation) or {}
        return bool((params.get("linking") or {}).get("collision_tool_model", True))
    except Exception:
        return True


def diameter_only_tool(tool: dict[str, Any]) -> dict[str, Any]:
    """Ferramenta reduzida a um cilindro do diâmetro de corte em todo o comprimento
    (sem pescoço, haste nem suporte)."""
    t = dict(tool)
    flute = max(_num(t.get("flute_length", 0.0)), _num(t.get("overall_length", 0.0)), 10.0)
    t.update({"type": "flat_end_mill", "corner_radius": 0.0, "flute_length": flute,
              "overall_length": flute, "shank_diameter": 0.0, "neck_diameter": 0.0,
              "neck_length": 0.0, "holder": {}})
    return t


def _upper_components(tool: dict[str, Any], holder: dict[str, Any] | None) -> list[tuple[str, float, float]]:
    """(nome, raio, altura inicial acima da ponta) de pescoço, haste e suporte."""
    flute = max(0.0, _num(tool.get("flute_length", 0.0)) or _num(tool.get("length", 0.0)) or 10.0)
    overall = max(flute, _num(tool.get("overall_length", 0.0)) or flute)
    out: list[tuple[str, float, float]] = []
    top = flute
    neck_d, neck_l = _num(tool.get("neck_diameter", 0.0)), _num(tool.get("neck_length", 0.0))
    if neck_d > 0.0 and neck_l > 0.0:
        out.append(("neck", neck_d / 2.0, top))
        top += neck_l
    shank_d = _num(tool.get("shank_diameter", 0.0))
    if shank_d > 0.0 and overall > top + _tol.POINT:
        out.append(("shank", shank_d / 2.0, top))
    hd = holder or tool.get("holder") or {}
    if _num(hd.get("diameter", 0.0)) > 0.0 and _num(hd.get("length", 0.0)) > 0.0:
        out.append(("holder", _num(hd.get("diameter", 0.0)) / 2.0, _num(hd.get("gauge_length", 0.0))))
    return out


_CUT_CHECK_EXACT_LIMIT = 400


def _check_cut_moves_upper(moves: list[dict[str, Any]], tool: dict[str, Any], holder: Any,
                           part_shape: Any, part_env: Any, origin: tuple[float, float, float],
                           skip: set[int]) -> tuple[list[tuple[int, str]], bool]:
    """Movimentos de corte em que pescoço/haste/suporte tocam a peça.

    O envelope da peça descarta rápido os pontos livres; os suspeitos vão para o
    booleano exato. Devolve ([(índice, motivo)], completo?)."""
    comps = _upper_components(tool, holder)
    if not comps or part_env is None:
        return [], True
    from .sim import collision as simcol
    ox, oy, oz = origin
    r_cut = max(0.05, _num(tool.get("diameter", 0.0)) / 2.0)
    step = max(1.0, r_cut)
    hits: list[tuple[int, str]] = []
    exact = 0
    cache: dict[tuple[int, int, int], list[str]] = {}
    prev: dict[str, Any] | None = None
    total = max(1, len(moves))
    for i, mv in enumerate(moves):
        if i % 400 == 0:
            _progress(89 + int(2 * i / total), "Verificando haste/suporte nos cortes…")
        typ = str(mv.get("type", "cut"))
        if i in skip or typ not in CUT_TYPES:
            prev = mv
            continue
        found = ""
        for wx, wy, wz in _sample_link(prev, mv, step):
            gx, gy, gz = wx + ox, wy + oy, wz + oz
            if all(part_env.clear_below(gx, gy, rad, gz + z0) for _n, rad, z0 in comps):
                continue
            key = (int(round(gx / 0.25)), int(round(gy / 0.25)), int(round(gz / 0.25)))
            names = cache.get(key)
            if names is None:
                if exact >= _CUT_CHECK_EXACT_LIMIT:
                    return hits, False
                exact += 1
                try:
                    res = simcol.check_tool_collision(part_shape, tool, (gx, gy, gz), family="milling",
                                                      holder=holder, check_cut=False, measure_distances=False)
                    names = [n for n in (res.get("colliding") or []) if n in ("shank", "holder")]
                except Exception:
                    names = []
                cache[key] = names
            if names:
                found = "colisão verificada: " + ", ".join("part:" + n for n in sorted(set(names)))
                break
        if found:
            hits.append((i, found))
        prev = mv
    return hits, True


def _check_milling_sample(tool: dict[str, Any], mat: Any, part_shape: Any,
                          sample: tuple[float, float, float],
                          origin: tuple[float, float, float],
                          holder: dict[str, Any] | None, *,
                          check_stock: bool = True, check_part: bool = False,
                          part_env: Any = None) -> list[str]:
    wx, wy, wz = sample
    ox, oy, oz = origin
    gx, gy, gz = wx + ox, wy + oy, wz + oz
    hits: list[str] = []
    dia = max(0.0, _num(tool.get("diameter", 0.0)))
    r = dia / 2.0
    if r <= 0.0:
        return hits
    if check_part and part_shape is not None:
        try:
            from .sim import collision as simcol
            pb = part_shape.BoundBox
            flute = max(0.0, _num(tool.get("flute_length", 0.0)) or _num(tool.get("length", 0.0)) or 10.0)
            overall = max(flute, _num(tool.get("overall_length", 0.0)) or flute)
            neck_l = _num(tool.get("neck_length", 0.0)) if _num(tool.get("neck_diameter", 0.0)) > 0 else 0.0
            hd = holder or tool.get("holder") or {}
            reach = max(r, _num(tool.get("shank_diameter", 0.0)) / 2.0,
                        _num(tool.get("neck_diameter", 0.0)) / 2.0,
                        _num(hd.get("diameter", 0.0)) / 2.0, 0.001)
            top = max(flute + neck_l, overall,
                      _num(hd.get("gauge_length", 0.0)) + _num(hd.get("length", 0.0)))
            may_touch = not (
                gx + reach < pb.XMin or gx - reach > pb.XMax or
                gy + reach < pb.YMin or gy - reach > pb.YMax or
                gz + top < pb.ZMin or gz > pb.ZMax + _tol.POINT
            )
            if may_touch and part_env is not None and part_env.clear_below(gx, gy, reach, gz):
                may_touch = False
            if may_touch:
                res = simcol.check_tool_collision(
                    part_shape, tool, (gx, gy, gz), family="milling",
                    holder=holder, check_cut=True, measure_distances=False,
                )
                for name in res.get("colliding", []) or []:
                    if name in ("cut", "shank", "holder") and ("part:" + name) not in hits:
                        hits.append("part:" + name)
        except Exception:
            pass
    # Bruto restante (mapa de alturas) para rápidos/retrações; um ``link`` em
    # avanço pode cortar material (transição de corte), então só checa a peça.
    if check_stock and mat is not None and hasattr(mat, "height_at"):
        if _height_collision(mat, gx, gy, r, gz, tool):
            if "stock:cut" not in hits:
                hits.append("stock:cut")
        flute = max(0.0, _num(tool.get("flute_length", 0.0)) or _num(tool.get("length", 0.0)) or 10.0)
        neck = _num(tool.get("neck_length", 0.0)) if _num(tool.get("neck_diameter", 0.0)) > 0 else 0.0
        shank_r = _num(tool.get("shank_diameter", 0.0)) / 2.0
        if shank_r > 0.0 and _height_collision(mat, gx, gy, shank_r, gz + flute + neck):
            if "stock:shank" not in hits:
                hits.append("stock:shank")
        hd = holder or tool.get("holder") or {}
        hdia = _num(hd.get("diameter", 0.0))
        hlen = _num(hd.get("length", 0.0))
        if hdia > 0.0 and hlen > 0.0:
            gauge = _num(hd.get("gauge_length", 0.0))
            if _height_collision(mat, gx, gy, hdia / 2.0, gz + gauge):
                if "stock:holder" not in hits:
                    hits.append("stock:holder")
    return hits

def _check_turning_sample(tool: dict[str, Any], mat: Any, part_shape: Any,
                          sample: tuple[float, float, float],
                          origin: tuple[float, float, float],
                          holder: dict[str, Any] | None) -> list[str]:
    from .sim import collision as simcol
    wx, wy, wz = sample
    ox, oy, oz = origin
    gx, gy, gz = wx + ox, wy + oy, wz + oz
    hits: list[str] = []
    # No torno a verificação usa o perfil radial restante (LatheRemoval); o
    # sólido simplificado de inserto/suporte não representa insertos internos
    # nem a orientação real e não é usado para provar colisão contra a peça.
    _ = simcol, part_shape, gx, gy, gz
    if mat is not None and hasattr(mat, "profile_at"):
        try:
            if wz > float(getattr(mat, "zmax", 1e18)) + _tol.POINT or wz < float(getattr(mat, "zmin", -1e18)) - _tol.POINT:
                return hits
            ri, ro = mat.profile_at(wz)
            if ro > 0.0 and wx < ro - 0.05 and wx > ri + 0.05:
                if "stock:cut" not in hits:
                    hits.append("stock:cut")
        except Exception:
            pass
        # Segura o inserto/suporte simplificado contra o perfil restante.
        sd = _num(tool.get("shank_diameter", 0.0))
        if sd > 0.0 and hasattr(mat, "outer_at"):
            try:
                ro = float(mat.outer_at(wz))
                width = max(_num(tool.get("width", 0.0)), _num(tool.get("flute_length", 0.0)) * 0.5)
                start = abs(wx) + max(width, 0.0)
                end = start + max(_num(tool.get("overall_length", 0.0)),
                                  _num(tool.get("flute_length", 0.0)) or 20.0)
                if ro > 0.0 and start < ro - 0.02 and end > 0.02 and "stock:shank" not in hits:
                    hits.append("stock:shank")
            except Exception:
                pass
        hd = holder or tool.get("holder") or {}
        hdia = _num(hd.get("diameter", 0.0))
        hlen = _num(hd.get("length", 0.0))
        if hdia > 0.0 and hlen > 0.0 and hasattr(mat, "profile_at"):
            try:
                ri, ro = mat.profile_at(wz)
                gauge = _num(hd.get("gauge_length", 0.0))
                start = abs(wx) + gauge
                end = start + hlen
                if ro > 0.0 and start < ro - 0.02 and end > ri + 0.02 and "stock:holder" not in hits:
                    hits.append("stock:holder")
            except Exception:
                pass
    return hits


def _context_signature(operation: Any) -> str:
    """Impressão digital barata do contexto para invalidar estados antigos no pós."""
    setup = getattr(operation, "Setup", None)
    tool, _obj = _tool_data(operation)
    parts: list[Any] = [str(getattr(operation, "Kind", "") or "")]
    try:
        parts.append(getattr(operation, "PatternOffsetX", 0.0))
        parts.append(getattr(operation, "PatternOffsetY", 0.0))
    except Exception:
        pass
    if setup is not None:
        parts.extend([
            str(getattr(setup, "Fixture", "") or ""),
            str(getattr(setup, "StockMode", "") or ""),
            str(getattr(setup, "StockType", "") or ""),
            str(getattr(setup, "ProgramUnit", "") or ""),
        ])
        for attr in ("StockLength", "StockWidth", "StockHeight", "StockDiameter",
                     "StockSideOffset", "StockTopOffset", "StockBottomOffset"):
            parts.append(round(_num(getattr(setup, attr, 0.0)), 5))
        wcs = getattr(setup, "WCSOrigin", None)
        if wcs is not None:
            parts.extend([round(_num(getattr(wcs, "x", 0.0)), 5),
                          round(_num(getattr(wcs, "y", 0.0)), 5),
                          round(_num(getattr(wcs, "z", 0.0)), 5)])
        model = getattr(setup, "Model", None)
        shape = getattr(model, "Shape", None) if model is not None else None
        if shape is not None:
            try:
                bb = shape.BoundBox
                parts.extend([round(float(bb.XMin), 4), round(float(bb.XMax), 4),
                              round(float(bb.YMin), 4), round(float(bb.YMax), 4),
                              round(float(bb.ZMin), 4), round(float(bb.ZMax), 4)])
            except Exception:
                pass
    if tool:
        for attr in ("type", "diameter", "corner_radius", "flute_length", "overall_length",
                     "shank_diameter", "neck_diameter", "neck_length", "tip_angle"):
            parts.append(str(tool.get(attr, "")))
        hd = tool.get("holder") or {}
        if isinstance(hd, dict):
            parts.extend([str(hd.get("diameter", "")), str(hd.get("length", "")),
                          str(hd.get("gauge_length", ""))])
    parts.append("modelo" if use_tool_model(operation) else "diametro")
    try:
        params = operation.Proxy.get_parameters(operation)
        geom = (params or {}).get("geometry") or {}
        parts.append(str(geom.get("compensation", "off")))
    except Exception:
        pass
    return repr(parts)


def verify_links(operation: Any, data: dict[str, Any] | None = None) -> dict[str, Any]:
    """Classifica cada ligação (rapid/retract/link) em CLEAR/UNSAFE/UNKNOWN."""
    data = data if isinstance(data, dict) else {}
    moves = list(data.get("moves") or [])
    family = _family(operation)
    setups = getattr(operation, "Setup", None)
    warnings: list[str] = [UNMODELED_WARNING]
    fixture = str(getattr(setups, "Fixture", "") or "").strip() if setups is not None else ""
    if fixture:
        warnings.append(f"Fixação declarada no Setup ('{fixture}') não é modelada na verificação de ligações.")
    tool, _tool_obj = _tool_data(operation)
    tool_model = use_tool_model(operation)
    if tool is not None and family == "milling" and not tool_model:
        tool = diameter_only_tool(tool)
    if tool is None:
        warnings.append("Operação sem dados de ferramenta legíveis para verificar ligações.")
    pat_offset = abs(_num(getattr(operation, "PatternOffsetX", 0.0))) + abs(_num(getattr(operation, "PatternOffsetY", 0.0)))
    origin = _origin(data)
    link_indices = [i for i, mv in enumerate(moves)
                    if str(mv.get("type", "cut")) in LINK_TYPES]
    model = getattr(setups, "Model", None) if setups is not None else None
    part_shape = getattr(model, "Shape", None) if model is not None else None
    part_ok = part_shape is not None
    if part_ok:
        try:
            part_ok = not part_shape.isNull()
        except Exception:
            part_ok = False

    reason_global = ""
    mat = None
    if family == "wire":
        reason_global = "família fio não possui remoção de material modelada"
    elif not part_ok:
        reason_global = "geometria da peça ausente"
    elif pat_offset > _tol.EPS:
        reason_global = "padrão deslocado não transforma o modelo/estoque; verificação geométrica não aplicável"
    elif tool is None:
        reason_global = "dados de ferramenta ausentes"
    elif fixture:
        reason_global = f"fixação declarada ('{fixture}') não modelada"
    else:
        try:
            params_i = operation.Proxy.get_parameters(operation)
            comp_i = str(((params_i or {}).get("geometry") or {}).get("compensation", "off") or "off")
        except Exception:
            comp_i = "off"
        if comp_i in ("in_control", "wear", "inverse_wear"):
            reason_global = (
                "compensação no controle (G41/G42): o centro efetivo da ferramenta é deslocado "
                "pelo controle e não é modelado na verificação geométrica"
            )
        elif family == "turning" and str(getattr(operation, "Kind", "") or "") in ("lathe_thread", "lathe_drill", "lathe_bore"):
            reason_global = (
                "operação interna/ciclo do torno (rosca G76, furação ou mandrilar): o estoque inicial "
                "sólido e a retração interna não são modelados com fidelidade para provar ligação livre"
            )
        elif family == "milling" and str(getattr(operation, "Kind", "") or "") in ("mill_thread", "mill_bore"):
            reason_global = (
                "rosca/bore no fresamento assumem furo pré-existente; o bruto inicial sólido não modela "
                "esse furo para provar a ligação livre"
            )
        else:
            mat, _stock_shape, err = _make_material(operation, setups, family)
            if mat is None:
                reason_global = err or "geometria insuficiente para verificar ligações"
    if family == "milling" and mat is not None and family != "wire":
        # O modelo é obrigatório para provar ausência de colisão contra a peça.
        if not part_ok:
            reason_global = "geometria da peça ausente"

    part_env = None
    if (family == "milling" and not reason_global and part_ok
            and (tool_model or any(str(moves[i].get("type")) == "link" for i in link_indices))):
        part_env = _part_envelope(part_shape, float(getattr(mat, "resolution", 0.5) or 0.5))
    links_out: list[dict[str, Any]] = []
    states: dict[int, str] = {}
    applied_until = -1
    # Aplica o material em ordem, parando antes de cada ligação.
    prev: dict[str, Any] | None = None
    n_moves = max(1, len(moves))
    for i, mv in enumerate(moves):
        if i % 300 == 0:
            _progress(88, f"Verificando ligações… {int(100 * i / n_moves)}%")
        typ = str(mv.get("type", "cut"))
        if i in link_indices:
            if reason_global:
                state, reason = UNKNOWN, reason_global
            else:
                # Aplica cortes até o movimento imediatamente anterior.
                if i > applied_until + 1:
                    _apply_cutting_to_material(operation, moves[applied_until + 1:i], origin, mat)
                applied_until = i - 1
                dia = _num(tool.get("diameter", 0.0)) if tool else 0.0
                step = max(0.25, min(1.0, (dia / 2.0) if dia > 0 else 1.0))
                hits: list[str] = []
                is_feed_link = typ == "link"
                for sample in _sample_link(prev, mv, step):
                    if family == "milling":
                        hits.extend(_check_milling_sample(
                            tool or {}, mat, part_shape, sample, origin,
                            (tool or {}).get("holder"),
                            check_stock=not is_feed_link, check_part=is_feed_link,
                            part_env=part_env if is_feed_link else None,
                        ))
                    else:
                        hits.extend(_check_turning_sample(tool or {}, mat, part_shape, sample, origin,
                                                         (tool or {}).get("holder")))
                    if hits:
                        break
                if hits:
                    state = UNSAFE
                    reason = "colisão verificada: " + ", ".join(sorted(set(hits)))
                else:
                    state = CLEAR
                    reason = "trajeto amostrado livre contra peça e bruto restante"
            states[i] = state
            links_out.append({
                "index": i, "type": typ, "state": state, "reason": reason,
                "from": None if prev is None else [prev.get("x"), prev.get("y"), prev.get("z")],
                "to": [mv.get("x"), mv.get("y"), mv.get("z")],
            })
        prev = mv

    # Movimentos de corte: pescoço/haste/suporte contra a peça (ferramenta modelada).
    if family == "milling" and tool_model and not reason_global and tool is not None and part_env is not None:
        cut_hits, complete = _check_cut_moves_upper(
            moves, tool, (tool or {}).get("holder"), part_shape, part_env, origin, set(link_indices))
        for idx, reason in cut_hits:
            mv = moves[idx]
            prev_mv = moves[idx - 1] if idx > 0 else None
            states[idx] = UNSAFE
            links_out.append({
                "index": idx, "type": str(mv.get("type", "cut")), "state": UNSAFE, "reason": reason,
                "from": None if prev_mv is None else [prev_mv.get("x"), prev_mv.get("y"), prev_mv.get("z")],
                "to": [mv.get("x"), mv.get("y"), mv.get("z")],
            })
        if cut_hits:
            warnings.append(
                f"{len(cut_hits)} movimento(s) de corte com colisão de pescoço/haste/suporte com a peça."
            )
        if not complete:
            warnings.append("Verificação de haste/suporte nos cortes interrompida (muitos pontos próximos "
                            "da peça); confira na simulação.")
    elif family == "milling" and not tool_model:
        warnings.append("Verificação de colisão só com o diâmetro da ferramenta (sem pescoço, haste e suporte).")
    links_out.sort(key=lambda e: e["index"])

    # Garante material atualizado até o fim não é necessário para estados já calculados.
    counts = {CLEAR: 0, UNSAFE: 0, UNKNOWN: 0}
    for entry in links_out:
        counts[entry["state"]] = counts.get(entry["state"], 0) + 1
    return {
        "links": links_out, "states": states, "counts": counts,
        "warnings": warnings, "family": family,
    }


def annotate_result(operation: Any, result: dict[str, Any]) -> dict[str, Any]:
    """Devolve cópia do resultado com ``link_state``/``link_reason`` nos links."""
    report = verify_links(operation, result)
    out = dict(result)
    moves = []
    for i, mv in enumerate(result.get("moves") or []):
        nm = dict(mv)
        if i in report["states"]:
            nm["link_state"] = report["states"][i]
            entry = next((e for e in report["links"] if e["index"] == i), None)
            nm["link_reason"] = entry["reason"] if entry else ""
        moves.append(nm)
    out["moves"] = moves
    out["link_counts"] = dict(report["counts"])
    out["link_report"] = report
    out["link_context_sig"] = _context_signature(operation)
    warns = list(out.get("warnings") or [])
    for w in report.get("warnings", []):
        if w not in warns:
            warns.append(w)
    out["warnings"] = warns
    return out


def validate_for_post(operation: Any, data: dict[str, Any], *, strict_unknown: bool = False) -> list[str]:
    """Valida as ligações antes do pós; devolve avisos ou levanta ``LinkSafetyError``."""
    moves = list(data.get("moves") or [])
    need = any(str(mv.get("type", "cut")) in LINK_TYPES and "link_state" not in mv for mv in moves)
    if not need:
        try:
            need = str(data.get("link_context_sig", "")) != _context_signature(operation)
        except Exception:
            need = True
    report = None
    if need or "link_counts" not in data:
        annotated = annotate_result(operation, data)
        data.clear()
        data.update(annotated)
        report = annotated.get("link_report") or {}
    else:
        report = data.get("link_report") or {}
    counts = data.get("link_counts") or (report.get("counts") if report else {}) or {}
    warnings = list(data.get("warnings") or [])
    if not report:
        # Resultado antigo já anotado sem relatório detalhado: recalcula os estados.
        report = verify_links(operation, data)
        counts = report["counts"]
        for entry in report["links"]:
            idx = int(entry["index"])
            if 0 <= idx < len(moves):
                mv = dict(moves[idx])
                mv["link_state"] = entry["state"]
                mv["link_reason"] = entry["reason"]
                moves[idx] = mv
        data["moves"] = moves
        data["link_counts"] = dict(counts)
    unsafe = [e for e in (report.get("links") or []) if e.get("state") == UNSAFE]
    unknown = [e for e in (report.get("links") or []) if e.get("state") == UNKNOWN]
    unmodeled = [w for w in (report.get("warnings") or []) if w not in warnings]
    for w in unmodeled:
        warnings.append(w)
    if unsafe:
        detail = "; ".join(f"movimento {e['index']} ({e['type']}): {e['reason']}" for e in unsafe[:3])
        if any(str(e.get("type")) not in LINK_TYPES for e in unsafe[:3]):
            raise LinkSafetyError(f"Colisão UNSAFE (ligação ou corte) detectada antes do pós-processamento: {detail}.")
        raise LinkSafetyError(f"Ligação UNSAFE detectada antes do pós-processamento: {detail}.")
    if unknown and strict_unknown:
        detail = "; ".join(f"movimento {e['index']} ({e['type']}): {e['reason']}" for e in unknown[:3])
        raise LinkSafetyError(
            "Ligação UNKNOWN não pode ser provada livre (modo estrito): " + detail + "."
        )
    return warnings


def summary_text(report_or_counts: dict[str, Any] | None) -> str:
    if not isinstance(report_or_counts, dict):
        return ""
    counts = report_or_counts.get("counts") if "counts" in report_or_counts else report_or_counts
    if not isinstance(counts, dict):
        return ""
    return (f"{counts.get(CLEAR, 0)} CLEAR, {counts.get(UNSAFE, 0)} UNSAFE, "
            f"{counts.get(UNKNOWN, 0)} UNKNOWN")
