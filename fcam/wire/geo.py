"""Geometria e setup da erosão a fio (Parte 4).

Trabalha em coordenadas locais do WCS (X/Y relativos à origem do setup e Z
relativo ao zero do fio configurado no Setup Wire).
"""

from __future__ import annotations

import copy
import math
from typing import Any

from .. import toolpath as tpv
from ..toolpath import ToolpathError


def setup_context(setup: Any) -> dict[str, float]:
    """Contexto do setup de fio: espessura, zero, planos da peça e dos guias."""
    if setup is None:
        raise ToolpathError("A operação de fio não tem Setup.")
    ctx = tpv.stock_context_for_setup(setup)
    try:
        thickness = float(getattr(setup, "WireThickness", 20.0))
    except Exception:
        thickness = 20.0
    if thickness <= 1e-9:
        try:
            thickness = float(getattr(setup, "StockHeight", 20.0) or 20.0)
        except Exception:
            thickness = 20.0
    if thickness <= 1e-9:
        raise ToolpathError("A espessura da peça no Setup de fio precisa ser maior que zero.")
    zero = float(getattr(setup, "WireZeroZ", 0.0) or 0.0)
    top = zero
    bottom = zero - thickness
    try:
        guide_upper = float(getattr(setup, "WireGuideUpperZ", top + thickness * 0.5))
    except Exception:
        guide_upper = top + thickness * 0.5
    try:
        guide_lower = float(getattr(setup, "WireGuideLowerZ", bottom - thickness * 0.25))
    except Exception:
        guide_lower = bottom - thickness * 0.25
    if guide_upper <= top + 1e-6:
        raise ToolpathError(
            f"O plano do guia superior ({guide_upper:.2f} mm) precisa ficar acima do zero da peça ({top:.2f} mm)."
        )
    if guide_lower >= bottom - 1e-6:
        raise ToolpathError(
            f"O plano do guia inferior ({guide_lower:.2f} mm) precisa ficar abaixo do fundo da peça ({bottom:.2f} mm)."
        )
    return {
        "origin_x": float(ctx.get("origin_x", 0.0)),
        "origin_y": float(ctx.get("origin_y", 0.0)),
        "origin_z": float(ctx.get("origin_z", 0.0)),
        "thickness": float(thickness),
        "zero": float(zero),
        "piece_top": float(top),
        "piece_bottom": float(bottom),
        "guide_upper": float(guide_upper),
        "guide_lower": float(guide_lower),
    }


def _clean_loop(points: list[tuple[float, float]], tol: float = 1e-6) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for x, y in points:
        if not out or math.hypot(x - out[-1][0], y - out[-1][1]) > tol:
            out.append((float(x), float(y)))
    if len(out) > 1 and math.hypot(out[0][0] - out[-1][0], out[0][1] - out[-1][1]) <= tol:
        out.pop()
    return out


def signed_area(points: list[tuple[float, float]]) -> float:
    return tpv._signed_area(points)


def orient_ccw(points: list[tuple[float, float]], closed: bool = True) -> list[tuple[float, float]]:
    pts = list(points)
    if closed and signed_area(pts) < 0.0:
        pts.reverse()
    return pts


def chain_to_local(chain: dict[str, Any], ctx: dict[str, float]) -> dict[str, Any]:
    pts = [(float(p[0]) - ctx["origin_x"], float(p[1]) - ctx["origin_y"])
           for p in chain.get("points", [])]
    closed = bool(chain.get("closed", False))
    clean = _clean_loop(pts) if closed else [p for p in pts]
    if closed and len(clean) < 3:
        raise ToolpathError("Contorno de fio fechado inválido (menos de 3 pontos).")
    if not closed and len(clean) < 2:
        raise ToolpathError("Contorno de fio aberto inválido (menos de 2 pontos).")
    if closed:
        clean = orient_ccw(clean, True)
    return {"points": clean, "closed": closed, "source": chain.get("source", "edge"),
            "z_global": chain.get("z_global", chain.get("z_wcs", 0.0))}


def resolve_profiles(doc: Any, refs: list[Any] | None, ctx: dict[str, float], *,
                     label: str = "contorno do fio", expand: bool = True) -> list[dict[str, Any]]:
    if not refs:
        raise ToolpathError(
            f"Selecione a geometria do {label} (arestas, sketch ou face) na aba Geometria."
        )
    chains = tpv.resolve_chains(doc, refs, origin_z=ctx.get("origin_z", 0.0), expand=bool(expand))
    out: list[dict[str, Any]] = []
    for ch in chains:
        # Ignora ilhas internas de faces: o perfil principal é o maior laço.
        try:
            out.append(chain_to_local(ch, ctx))
        except ToolpathError:
            continue
    if not out:
        raise ToolpathError(f"Nenhum {label} válido foi encontrado na seleção.")
    out.sort(key=lambda item: -abs(signed_area(item["points"])) if item["closed"] else 0.0)
    return out


def offset_profile(points: list[tuple[float, float]], closed: bool, distance: float) -> list[tuple[float, float]]:
    """Offset 2D (positivo = para fora em polígono CCW; negativo = para dentro)."""
    if abs(distance) < 1e-12:
        return list(points)
    if closed:
        return tpv.offset_contour(orient_ccw(points, True), float(distance))
    # Contorno aberto: desloca pela normal esquerda (CCW da tangente).
    out: list[tuple[float, float]] = []
    n = len(points)
    sign = 1.0 if distance >= 0.0 else -1.0
    dist = abs(distance)
    for i, (x, y) in enumerate(points):
        a = points[max(0, i - 1)]
        b = points[min(n - 1, i + 1)]
        tx, ty = b[0] - a[0], b[1] - a[1]
        L = math.hypot(tx, ty)
        if L < 1e-12:
            out.append((x, y))
            continue
        nx, ny = -ty / L, tx / L  # esquerda da tangente = para dentro em CCW
        # Para aberto: distance <0 => esquerda (dentro), >0 => direita (fora)
        if distance < 0.0:
            out.append((x + nx * dist * (-sign), y + ny * dist * (-sign)))
        else:
            out.append((x - nx * dist, y - ny * dist))
    return out


def perimeter(points: list[tuple[float, float]], closed: bool) -> float:
    if len(points) < 2:
        return 0.0
    total = sum(math.hypot(points[i + 1][0] - points[i][0], points[i + 1][1] - points[i][1])
                for i in range(len(points) - 1))
    if closed:
        total += math.hypot(points[0][0] - points[-1][0], points[0][1] - points[-1][1])
    return total


def point_at_distance(points: list[tuple[float, float]], closed: bool, distance: float) -> tuple[float, float]:
    """Ponto e avanço ao longo do contorno a partir do início (0..comprimento)."""
    if not points:
        return 0.0, 0.0
    total = perimeter(points, closed)
    if total <= 1e-12:
        return points[0]
    dist = float(distance)
    if closed:
        dist %= total
    else:
        dist = max(0.0, min(total, dist))
    acc = 0.0
    n = len(points)
    edges = n if closed else n - 1
    for i in range(edges):
        a = points[i]
        b = points[(i + 1) % n]
        seg = math.hypot(b[0] - a[0], b[1] - a[1])
        if acc + seg >= dist - 1e-12 and seg > 1e-12:
            t = max(0.0, min(1.0, (dist - acc) / seg))
            return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
        acc += seg
    return points[-1] if not closed else points[0]


def arc_points(points: list[tuple[float, float]], closed: bool, start_dist: float,
               length: float, *, reverse: bool = False, max_step: float = 2.0) -> list[tuple[float, float]]:
    """Trecho contínuo do contorno [start_dist, start_dist+length] no sentido pedido."""
    total = perimeter(points, closed)
    if total <= 1e-12:
        return list(points)
    length = max(0.0, min(float(length), total))
    if reverse:
        start_dist = start_dist - length
    # amostra pontos originais dentro do intervalo + extremidades
    out: list[tuple[float, float]] = []
    n = len(points)
    edges = n if closed else n - 1
    cum = 0.0
    dists: list[tuple[float, tuple[float, float]]] = []
    for i in range(edges):
        a = points[i]
        b = points[(i + 1) % n]
        seg = math.hypot(b[0] - a[0], b[1] - a[1])
        dists.append((cum, a))
        cum += seg
    # início e fim
    p_start = point_at_distance(points, closed, start_dist)
    p_end = point_at_distance(points, closed, start_dist + length)
    out.append(p_start)
    for acc, p in dists:
        # distância relativa da borda, considerando voltas no fechado
        if closed:
            rel = (acc - (start_dist % total)) % total
        else:
            rel = acc - start_dist
        if 1e-9 < rel < length - 1e-9:
            out.append((p[0], p[1]))
    out.append(p_end)
    # ordena os pontos intermediários ao longo do sentido
    if len(out) > 2:
        first = out[0]
        last = out[-1]
        mids = out[1:-1]
        # ordena pela distância acumulada a partir do início no sentido da marcha
        def key(pt: tuple[float, float]) -> float:
            # distância percorrida no sentido (usa ponto mais próximo na curva)
            if reverse:
                # percorre de p_end para p_start
                d1 = _nearest_dist(points, closed, pt)
                d_end = (start_dist + length)
                if closed:
                    return (d_end - d1) % total
                return d_end - d1
            d0 = _nearest_dist(points, closed, pt)
            if closed:
                return (d0 - start_dist) % total
            return d0 - start_dist
        mids.sort(key=key)
        out = [first] + mids + [last]
    return out


def _nearest_dist(points: list[tuple[float, float]], closed: bool, pt: tuple[float, float]) -> float:
    n = len(points)
    edges = n if closed else n - 1
    best_d = 0.0
    best_err = float("inf")
    acc = 0.0
    for i in range(edges):
        a = points[i]
        b = points[(i + 1) % n]
        dx, dy = b[0] - a[0], b[1] - a[1]
        L2 = dx * dx + dy * dy
        L = math.sqrt(L2)
        if L <= 1e-15:
            continue
        t = max(0.0, min(1.0, ((pt[0] - a[0]) * dx + (pt[1] - a[1]) * dy) / L2))
        qx, qy = a[0] + dx * t, a[1] + dy * t
        err = (pt[0] - qx) ** 2 + (pt[1] - qy) ** 2
        if err < best_err:
            best_err = err
            best_d = acc + L * t
        acc += L
    return best_d


def resample_closed(points: list[tuple[float, float]], count: int, *, start_dist: float = 0.0) -> list[tuple[float, float]]:
    total = perimeter(points, True)
    count = max(3, int(count))
    return [point_at_distance(points, True, start_dist + total * i / count) for i in range(count)]


def nearest_distance(points: list[tuple[float, float]], closed: bool, pt: tuple[float, float]) -> float:
    return _nearest_dist(points, closed, pt)


def normals_for_path(points: list[tuple[float, float]], closed: bool) -> list[tuple[float, float]]:
    """Normal unitária à esquerda da tangente (para dentro em polígono CCW)."""
    n = len(points)
    out: list[tuple[float, float]] = []
    for i in range(n):
        if closed:
            a = points[(i - 1) % n]
            b = points[(i + 1) % n]
        else:
            a = points[max(0, i - 1)]
            b = points[min(n - 1, i + 1)]
        tx, ty = b[0] - a[0], b[1] - a[1]
        L = math.hypot(tx, ty)
        if L < 1e-12:
            out.append((0.0, 0.0))
        else:
            out.append((-ty / L, tx / L))
    return out


def min_arc_radius_in_refs(doc: Any, refs: list[Any] | None) -> float | None:
    """Menor raio de arco/fillet entre as arestas selecionadas (para aviso de canto)."""
    if not refs or doc is None:
        return None
    radii: list[float] = []
    checked: set[str] = set()
    for ref in refs:
        if not isinstance(ref, (list, tuple)) or len(ref) != 2:
            continue
        obj = doc.getObject(str(ref[0])) if hasattr(doc, "getObject") else None
        if obj is None or not hasattr(obj, "Shape"):
            continue
        shape = obj.Shape
        sub = str(ref[1])
        edges = []
        try:
            if sub.startswith("Edge"):
                edges = [shape.getElement(sub)]
            elif sub.startswith("Face"):
                face = shape.getElement(sub)
                edges = list(getattr(face, "Edges", []) or [])
            else:
                key = str(obj.Name)
                if key in checked:
                    continue
                checked.add(key)
                edges = list(getattr(shape, "Edges", []) or [])
        except Exception:
            continue
        for edge in edges:
            try:
                curve = getattr(edge, "Curve", None)
                r = getattr(curve, "Radius", None)
                if r is not None and math.isfinite(float(r)) and float(r) > 1e-9:
                    radii.append(float(r))
            except Exception:
                continue
    return min(radii) if radii else None


def small_arc_info_in_refs(doc: Any, refs: list[Any] | None, max_offset: float) -> list[dict[str, Any]]:
    """Cantos (arcos) selecionados cujo raio é menor que o offset do fio."""
    if not refs or doc is None:
        return []
    marks: list[dict[str, Any]] = []
    checked: set[str] = set()
    limit = float(max_offset)
    if limit <= 0.0:
        return []
    for ref in refs:
        if not isinstance(ref, (list, tuple)) or len(ref) != 2:
            continue
        obj = doc.getObject(str(ref[0])) if hasattr(doc, "getObject") else None
        if obj is None or not hasattr(obj, "Shape"):
            continue
        shape = obj.Shape
        sub = str(ref[1])
        edges = []
        try:
            if sub.startswith("Edge"):
                edges = [shape.getElement(sub)]
            elif sub.startswith("Face"):
                face = shape.getElement(sub)
                edges = list(getattr(face, "Edges", []) or [])
            else:
                key = str(obj.Name)
                if key in checked:
                    continue
                checked.add(key)
                edges = list(getattr(shape, "Edges", []) or [])
        except Exception:
            continue
        for edge in edges:
            try:
                curve = getattr(edge, "Curve", None)
                r = getattr(curve, "Radius", None)
                if r is None or not math.isfinite(float(r)) or float(r) >= limit - 1e-9:
                    continue
                # ponto no meio do arco para marcar no viewport
                try:
                    t0, t1 = edge.FirstParameter, edge.LastParameter
                    p = edge.valueAt((t0 + t1) / 2.0)
                    x, y = float(p.x), float(p.y)
                except Exception:
                    c = getattr(edge, "CenterOfMass", None)
                    if c is None:
                        continue
                    x, y = float(c.x), float(c.y)
                marks.append({"x": round(x, 4), "y": round(y, 4),
                              "radius": round(float(r), 4), "offset": round(limit, 4),
                              "ref": [str(ref[0]), str(ref[1])]})
            except Exception:
                continue
    return marks


def round_closed_corners(points: list[tuple[float, float]], radius: float,
                         segments: int = 4) -> tuple[list[tuple[float, float]], dict[str, Any]]:
    """Substitui cantos vivos por pequenos arcos (compensação de canto cônico)."""
    pts = orient_ccw(points, True)
    n = len(pts)
    r = max(0.0, float(radius))
    if n < 3 or r <= 1e-9:
        return list(points), {"applied": False, "radius": r, "corners": 0}
    out: list[tuple[float, float]] = []
    corners = 0
    seg = max(2, int(segments))
    for i in range(n):
        p_prev = pts[(i - 1) % n]
        p = pts[i]
        p_next = pts[(i + 1) % n]
        v_in = (p[0] - p_prev[0], p[1] - p_prev[1])
        v_out = (p_next[0] - p[0], p_next[1] - p[1])
        l_in = math.hypot(*v_in)
        l_out = math.hypot(*v_out)
        if l_in < 1e-9 or l_out < 1e-9:
            out.append(p)
            continue
        cosang = max(-1.0, min(1.0, (v_in[0] * v_out[0] + v_in[1] * v_out[1]) / (l_in * l_out)))
        # canto colinear: mantém
        if cosang > 0.9999:
            out.append(p)
            continue
        d = min(r, l_in * 0.25, l_out * 0.25)
        if d <= 1e-9:
            out.append(p)
            continue
        ain = (p[0] - v_in[0] / l_in * d, p[1] - v_in[1] / l_in * d)
        aout = (p[0] + v_out[0] / l_out * d, p[1] + v_out[1] / l_out * d)
        for k in range(seg + 1):
            t = k / seg
            w0 = (1.0 - t) ** 2
            w1 = 2.0 * (1.0 - t) * t
            w2 = t * t
            out.append((w0 * ain[0] + w1 * p[0] + w2 * aout[0],
                        w0 * ain[1] + w1 * p[1] + w2 * aout[1]))
        corners += 1
    # limpa duplicados consecutivos
    clean: list[tuple[float, float]] = []
    for p in out:
        if not clean or math.hypot(p[0] - clean[-1][0], p[1] - clean[-1][1]) > 1e-7:
            clean.append(p)
    if len(clean) > 1 and math.hypot(clean[0][0] - clean[-1][0], clean[0][1] - clean[-1][1]) <= 1e-7:
        clean.pop()
    return clean, {"applied": corners > 0, "radius": round(r, 4), "corners": corners}


def _line_arc_between(p0: tuple[float, float], p1: tuple[float, float], radius: float
                      ) -> tuple[float, float, float, float, str]:
    """Arco de entrada/saída entre dois pontos (I/J relativos a p0 e sentido)."""
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    d = math.hypot(dx, dy)
    if d < 1e-9:
        return 0.0, 0.0, 0.0, 0.0, "ccw"
    r = max(float(radius), d / 2.0)
    h = math.sqrt(max(0.0, r * r - (d / 2.0) ** 2))
    mx, my = (p0[0] + p1[0]) / 2.0, (p0[1] + p1[1]) / 2.0
    # centro à esquerda ou direita; escolhe arco <= 180°
    ux, uy = -dy / d, dx / d
    cx, cy = mx + ux * h, my + uy * h
    cross = (p0[0] - cx) * (p1[1] - cy) - (p0[1] - cy) * (p1[0] - cx)
    kind = "ccw" if cross > 0 else "cw"
    return round(cx - p0[0], 4), round(cy - p0[1], 4), round(cx, 4), round(cy, 4), kind


def make_lead_move(p0: tuple[float, float], p1: tuple[float, float],
                   entry_type: str, radius: float, move_type: str) -> dict[str, Any]:
    """Movimento de lead-in/out reto ou em arco (com I/J relativos a p0)."""
    if entry_type == "arc" and math.hypot(p1[0] - p0[0], p1[1] - p0[1]) > 1e-9:
        i, j, cx, cy, kind = _line_arc_between(p0, p1, radius)
        mv = tpv._mv(move_type, p1[0], p1[1], 0.0)
        mv.update({"arc": kind, "i": i, "j": j})
        return mv
    return tpv._mv(move_type, p1[0], p1[1], 0.0)


def wire_setup_summary(ctx: dict[str, float]) -> dict[str, Any]:
    return {
        "thickness": ctx["thickness"], "zero": ctx["zero"],
        "piece_top": ctx["piece_top"], "piece_bottom": ctx["piece_bottom"],
        "guide_upper": ctx["guide_upper"], "guide_lower": ctx["guide_lower"],
        "origin_x": ctx["origin_x"], "origin_y": ctx["origin_y"],
    }

def _nearest_on_poly(poly: list[tuple[float, float]], pt: tuple[float, float]) -> tuple[float, int, tuple[float, float]]:
    """Menor distância, índice da aresta e ponto mais próximo no polígono fechado."""
    best = (float("inf"), 0, poly[0])
    n = len(poly)
    for i in range(n):
        a = poly[i]
        b = poly[(i + 1) % n]
        dx, dy = b[0] - a[0], b[1] - a[1]
        L2 = dx * dx + dy * dy
        if L2 <= 1e-18:
            q = a
        else:
            t = max(0.0, min(1.0, ((pt[0] - a[0]) * dx + (pt[1] - a[1]) * dy) / L2))
            q = (a[0] + dx * t, a[1] + dy * t)
        d = math.hypot(pt[0] - q[0], pt[1] - q[1])
        if d < best[0]:
            best = (d, i, q)
    return best


def _rotate_with_point(poly: list[tuple[float, float]], pt: tuple[float, float]) -> list[tuple[float, float]]:
    """Rotaciona o polígono CCW começando pelo ponto mais próximo de ``pt`` (inserido se preciso)."""
    _d, i, q = _nearest_on_poly(poly, pt)
    n = len(poly)
    a = poly[i]
    b = poly[(i + 1) % n]
    if math.hypot(q[0] - a[0], q[1] - a[1]) < 1e-7:
        return poly[i:] + poly[:i]
    if math.hypot(q[0] - b[0], q[1] - b[1]) < 1e-7:
        j = (i + 1) % n
        return poly[j:] + poly[:j]
    return [q, b] + poly[(i + 2) % n:] + poly[:i + 1]


def _subdivide_pairs(low: list[tuple[float, float]], up: list[tuple[float, float]],
                     subdiv: int) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
    n = len(low)
    m = max(1, int(subdiv))
    lo_out: list[tuple[float, float]] = []
    up_out: list[tuple[float, float]] = []
    for i in range(n):
        a, b = low[i], low[(i + 1) % n]
        c, d = up[i], up[(i + 1) % n]
        for k in range(m):
            t = k / m
            lo_out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
            up_out.append((c[0] + (d[0] - c[0]) * t, c[1] + (d[1] - c[1]) * t))
    return lo_out, up_out


def synchronize_profiles(low_poly: list[tuple[float, float]], up_poly: list[tuple[float, float]],
                         sync_pt: tuple[float, float] | None = None,
                         subdiv: int | None = None) -> tuple[list[tuple[float, float]], list[tuple[float, float]], dict[str, Any]]:
    """Sincroniza dois perfis fechados (XY) preservando cantos correspondentes."""
    low = orient_ccw(low_poly, True)
    up = orient_ccw(up_poly, True)
    mode = "sync_point" if sync_pt is not None else "auto"
    if sync_pt is not None:
        low_r = _rotate_with_point(low, sync_pt)
        up_r = _rotate_with_point(up, sync_pt)
        if len(low_r) == len(up_r):
            if subdiv is None:
                max_edge = max([math.hypot(low_r[(i + 1) % len(low_r)][0] - low_r[i][0],
                                           low_r[(i + 1) % len(low_r)][1] - low_r[i][1])
                                for i in range(len(low_r))] +
                               [math.hypot(up_r[(i + 1) % len(up_r)][0] - up_r[i][0],
                                           up_r[(i + 1) % len(up_r)][1] - up_r[i][1])
                                for i in range(len(up_r))])
                subdiv = max(2, int(math.ceil(max_edge / 1.5)))
            lo_pts, up_pts = _subdivide_pairs(low_r, up_r, subdiv)
            info = {"mode": mode, "point": [round(sync_pt[0], 4), round(sync_pt[1], 4)],
                    "upper_start": [round(up_pts[0][0], 4), round(up_pts[0][1], 4)],
                    "lower_start": [round(lo_pts[0][0], 4), round(lo_pts[0][1], 4)]}
            return lo_pts, up_pts, info
        # topologia diferente: usa amostragem por comprimento com o ponto escolhido
        count = max(16, min(256, int(round(perimeter(low, True) / 1.5))))
        s_low = _nearest_on_poly(low, sync_pt)[0]
        _dl, _il, ql = _nearest_on_poly(low, sync_pt)
        _du, _iu, qu = _nearest_on_poly(up, sync_pt)
        # âncora no ponto mais próximo real (ql/qu) e não em sync_pt direto
        sl = nearest_distance(low, True, ql) % perimeter(low, True)
        su = nearest_distance(up, True, qu) % perimeter(up, True)
        lo_pts = resample_closed(low, count, start_dist=sl)
        up_pts = resample_closed(up, count, start_dist=su)
        info = {"mode": mode, "point": [round(sync_pt[0], 4), round(sync_pt[1], 4)],
                "upper_start": [round(up_pts[0][0], 4), round(up_pts[0][1], 4)],
                "lower_start": [round(lo_pts[0][0], 4), round(lo_pts[0][1], 4)]}
        return lo_pts, up_pts, info
    # sem ponto escolhido: alinha vértices se mesma topologia
    if len(low) == len(up):
        best_shift, best_cost = 0, float("inf")
        for shift in range(len(up)):
            cost = 0.0
            for i in range(len(low)):
                q = up[(i + shift) % len(up)]
                cost += (low[i][0] - q[0]) ** 2 + (low[i][1] - q[1]) ** 2
            if cost < best_cost:
                best_shift, best_cost = shift, cost
        up_r = up[best_shift:] + up[:best_shift]
        if subdiv is None:
            max_edge = max([math.hypot(low[(i + 1) % len(low)][0] - low[i][0],
                                       low[(i + 1) % len(low)][1] - low[i][1])
                            for i in range(len(low))] +
                           [math.hypot(up_r[(i + 1) % len(up_r)][0] - up_r[i][0],
                                       up_r[(i + 1) % len(up_r)][1] - up_r[i][1])
                            for i in range(len(up_r))])
            subdiv = max(2, int(math.ceil(max_edge / 1.5)))
        lo_pts, up_pts = _subdivide_pairs(low, up_r, subdiv)
        info = {"mode": mode, "shift": best_shift,
                "upper_start": [round(up_pts[0][0], 4), round(up_pts[0][1], 4)],
                "lower_start": [round(lo_pts[0][0], 4), round(lo_pts[0][1], 4)]}
        return lo_pts, up_pts, info
    count = max(16, min(256, int(round(perimeter(low, True) / 1.5))))
    lo_pts = resample_closed(low, count)
    up_pts = resample_closed(up, count)
    best_shift, best_cost = 0, float("inf")
    for shift in range(count):
        cost = 0.0
        for i in range(count):
            ul = up_pts[(i + shift) % count]
            ll = lo_pts[i]
            cost += (ul[0] - ll[0]) ** 2 + (ul[1] - ll[1]) ** 2
        if cost < best_cost:
            best_shift, best_cost = shift, cost
    up_pts = up_pts[best_shift:] + up_pts[:best_shift]
    info = {"mode": mode, "shift": best_shift,
            "upper_start": [round(up_pts[0][0], 4), round(up_pts[0][1], 4)],
            "lower_start": [round(lo_pts[0][0], 4), round(lo_pts[0][1], 4)]}
    return lo_pts, up_pts, info

