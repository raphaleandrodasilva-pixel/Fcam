"""Contexto de fresamento 3D: malha no WCS, fronteira do Lote 0 e alturas."""

from __future__ import annotations

from .. import tolerances as _tol

import math
from typing import Any

from .. import coords as coord
from .. import operation_params as op
from .. import toolpath as tpv
from ..toolpath import ToolpathError, stock_context_for_setup
from . import base


def prepare(operation: Any, doc: Any | None = None):
    doc = doc or operation.Document
    setup = getattr(operation, "Setup", None)
    if setup is None:
        raise ToolpathError("A operação 3D não tem Setup.")
    model = getattr(setup, "Model", None)
    if model is None:
        raise ToolpathError("Selecione um modelo no Setup para gerar a trajetória 3D.")
    tool_obj = getattr(operation, "Tool", None)
    if tool_obj is None:
        raise ToolpathError("A operação 3D não tem ferramenta selecionada.")
    try:
        tool = tool_obj.Proxy.get_tool_data(tool_obj)
    except Exception as exc:
        raise ToolpathError(f"Não foi possível ler a ferramenta: {exc}") from exc
    params = op.merge_parameters(operation.Proxy.get_parameters(operation))
    ctx = stock_context_for_setup(setup)
    errors = op.validate_parameters(params, tool, ctx, setup=setup)
    if errors:
        raise ToolpathError("; ".join(errors[:3]), code="E_PARAM", field=(getattr(errors, "fields", None) or [""])[0])
    heights = op.resolved_heights(params, ctx, setup)
    passes_cfg = params.get("passes", {})
    mesh_tol = max(0.02, min(2.0, float(passes_cfg.get("tolerance", 0.1) or 0.1) * 5.0))
    origin = [float(ctx.get("origin_x", 0.0)), float(ctx.get("origin_y", 0.0)), float(ctx.get("origin_z", 0.0))]
    mesh = base.tessellate_shape(model.Shape, origin=origin, tolerance=mesh_tol)
    return doc, setup, tool, params, ctx, heights, mesh, origin


def _rotate(points: list[tuple[float, float]], ang: float) -> list[tuple[float, float]]:
    c, s = math.cos(ang), math.sin(ang)
    return [(x * c - y * s, x * s + y * c) for x, y in points]


def boundary_regions(operation: Any, setup: Any, ctx: dict[str, float], params: dict[str, Any],
                     tool_radius: float, doc: Any | None = None) -> list[dict[str, Any]]:
    """Regiões XY (WCS) segundo a Fronteira do Lote 0: bruto ou seleção, posição e offset."""
    geom = params.get("geometry", {})
    mode = str(geom.get("boundary_mode", "stock") or "stock")
    pos = str(geom.get("tool_position", "inside") or "inside")
    offset = float(geom.get("boundary_offset", 0.0) or 0.0)
    passes_cfg = params.get("passes", {})
    wall_stock = max(0.0, float(passes_cfg.get("wall_stock", 0.0) or 0.0))
    wall_sign = -1.0 if pos in ("inside", "center") else 1.0
    delta = {"inside": -tool_radius, "center": 0.0, "outside": tool_radius}.get(pos, -tool_radius) + offset + wall_sign * wall_stock
    op_geom = operation.Proxy.get_geometry(operation)
    if not isinstance(op_geom, dict):
        op_geom = {}
    cut_refs = tpv._extra_geometry_refs(op_geom, "cut_area")
    trim_refs = tpv._extra_geometry_refs(op_geom, "trim_boundary")
    cut_regs = tpv.resolve_feature_regions(doc or operation.Document, cut_refs, ctx) if cut_refs else None
    trim_regs = tpv.resolve_feature_regions(doc or operation.Document, trim_refs, ctx) if trim_refs else None
    check_loops, keep_in_loops = tpv.check_loops_with_offset(doc or operation.Document, op_geom, ctx)
    side_groups = [g for g in (op_geom.get("adaptive_contours") or [])
                   if isinstance(g, dict) and g.get("refs")] if isinstance(op_geom.get("adaptive_contours"), list) else []
    loops: list[list[tuple[float, float]]] = []
    # Offset adicional por laço (fronteiras com lado/offset, esquema do 2D).
    loop_extra: dict[int, float] = {}
    side_islands: list[tuple[list[tuple[float, float]], float]] = []
    if cut_regs and cut_regs.get("outer"):
        loops.extend(list(lp) for lp in cut_regs["loops"])
    elif side_groups:
        # Fronteiras: "Dentro" = área usinada (ferramenta dentro do contorno);
        # "Fora" = ilha protegida. Só "Fora" → usina o bruto em volta das ilhas.
        delta = -tool_radius - wall_stock
        offset = 0.0
        for g in side_groups:
            side = str(g.get("side") or "inside")
            try:
                extra = float(g.get("offset", 0.0) or 0.0)
            except (TypeError, ValueError):
                extra = 0.0
            try:
                chains = tpv.resolve_chains(doc or operation.Document, g.get("refs") or [],
                                            origin_z=float(ctx.get("origin_z", 0.0)), expand=True)
            except ToolpathError as exc:
                raise ToolpathError(f"Fronteira não pôde ser lida: {exc}") from exc
            for ch in chains:
                if not ch.get("closed"):
                    continue
                pts = [coord.to_wcs_xy(x, y, ctx) for x, y in ch.get("points", [])]
                if len(pts) < 3 or abs(tpv._signed_area(pts)) <= _tol.POINT:
                    continue
                if side == "outside":
                    side_islands.append((pts, extra))
                    continue
                loops.append(pts)
                loop_extra[id(pts)] = extra
                for isl in ch.get("islands", []) or []:
                    ip = [coord.to_wcs_xy(x, y, ctx) for x, y in isl]
                    if len(ip) >= 3 and abs(tpv._signed_area(ip)) > _tol.POINT:
                        loops.append(ip)
                        loop_extra[id(ip)] = extra
        if not loops:
            if not side_islands:
                raise ToolpathError("Fronteira 3D sem contorno fechado válido.")
            xmin, xmax, ymin, ymax = tpv._stock_xy_bounds_wcs(setup, ctx)
            loops.append([(xmin, ymin), (xmax, ymin), (xmax, ymax), (xmin, ymax)])
    elif mode == "selection":
        op_geom = operation.Proxy.get_geometry(operation)
        contour = op_geom.get("contour") if isinstance(op_geom, dict) else None
        refs = contour.get("refs") if isinstance(contour, dict) else None
        if not refs:
            raise ToolpathError("Fronteira = Seleção sem geometria selecionada na aba Geometria.")
        chains = tpv.resolve_chains(doc or operation.Document, refs, origin_z=float(ctx.get("origin_z", 0.0)),
                                    expand=not tpv.is_open_chain(contour))
        for ch in chains:
            if not ch.get("closed"):
                continue
            pts = [coord.to_wcs_xy(x, y, ctx) for x, y in ch.get("points", [])]
            if len(pts) >= 3 and abs(tpv._signed_area(pts)) > _tol.POINT:
                loops.append(pts)
            for isl in ch.get("islands", []) or []:
                ip = [coord.to_wcs_xy(x, y, ctx) for x, y in isl]
                if len(ip) >= 3 and abs(tpv._signed_area(ip)) > _tol.POINT:
                    loops.append(ip)
    else:
        is_cyl = (str(getattr(setup, "StockType", "Box") or "Box") == "Cylinder"
                  or str(getattr(setup, "StockMode", "FixedBox") or "FixedBox") == "Cylinder")
        ox, oy = float(ctx.get("origin_x", 0.0)), float(ctx.get("origin_y", 0.0))
        if is_cyl:
            dia = float(getattr(setup, "StockDiameter", 0.0) or 0.0)
            if dia <= 0.0:
                dia = 2.0 * max(float(getattr(setup, "StockLength", 0.0) or 0.0),
                                float(getattr(setup, "StockWidth", 0.0) or 0.0))
            if dia <= 0.0:
                raise ToolpathError("Bruto cilíndrico sem diâmetro válido.")
            loops.append(tpv._circle_polygon(float(ctx.get("center_x", 0.0)), float(ctx.get("center_y", 0.0)), dia / 2.0))
        else:
            xmin, xmax, ymin, ymax = tpv._stock_xy_bounds_wcs(setup, ctx)
            loops.append([(xmin, ymin), (xmax, ymin), (xmax, ymax), (xmin, ymax)])
    if not loops:
        raise ToolpathError("Fronteira 3D sem contorno fechado válido.")
    loops.sort(key=lambda p: -abs(tpv._signed_area(p)))
    regions: list[dict[str, Any]] = []
    for area, pts in [(abs(tpv._signed_area(p)), p) for p in loops]:
        containing = None
        for reg in regions:
            if tpv._loops_have_nesting(pts, reg["outer"]):
                if containing is None or abs(tpv._signed_area(reg["outer"])) < abs(tpv._signed_area(containing["outer"])):
                    containing = reg
        if containing is None:
            regions.append({"outer": pts, "islands": []})
        else:
            containing["islands"].append(pts)
    for isl, extra in side_islands:
        loop_extra[id(isl)] = extra
        best = None
        for reg in regions:
            if tpv._point_in_polygon(isl[0], reg["outer"]):
                if best is None or abs(tpv._signed_area(reg["outer"])) < abs(tpv._signed_area(best["outer"])):
                    best = reg
        (best or regions[0])["islands"].append(isl)
    trim_outer_eff: list[list[tuple[float, float]]] = []
    trim_islands_eff: list[list[tuple[float, float]]] = []
    if trim_regs:
        for lp in trim_regs.get("outer", []):
            try:
                trim_outer_eff.append(tpv.offset_contour(lp, delta))
            except ToolpathError:
                trim_outer_eff.append(lp)
        for lp in trim_regs.get("islands", []):
            try:
                trim_islands_eff.append(tpv.offset_contour(lp, tool_radius + wall_stock))
            except ToolpathError:
                trim_islands_eff.append(lp)
    # "Evitar fora": a ferramenta fica dentro do contorno (recuo pelo raio + sobremetal + offset).
    for lp, extra in keep_in_loops:
        try:
            trim_outer_eff.append(tpv.offset_contour(lp, -(tool_radius + wall_stock + extra)))
        except ToolpathError:
            trim_outer_eff.append(lp)
    checks_eff: list[list[tuple[float, float]]] = []
    for lp, extra in check_loops:
        try:
            checks_eff.append(tpv.offset_contour(lp, tool_radius + wall_stock + extra))
        except ToolpathError:
            checks_eff.append(lp)
    for reg in regions:
        try:
            reg["outer_eff"] = tpv.offset_contour(reg["outer"], delta - loop_extra.get(id(reg["outer"]), 0.0))
        except ToolpathError:
            reg["outer_eff"] = reg["outer"]
        reg["islands_eff"] = []
        for isl in reg["islands"]:
            try:
                dist = tool_radius + wall_stock - offset + loop_extra.get(id(isl), 0.0)
                reg["islands_eff"].append(tpv.offset_contour(isl, max(0.0, dist)))
            except ToolpathError:
                reg["islands_eff"].append(isl)
        reg["trim_outer"] = trim_outer_eff
        reg["trim_islands"] = trim_islands_eff
        reg["checks"] = checks_eff
    return regions


def regions_bounds(regions: list[dict[str, Any]]) -> tuple[float, float, float, float]:
    xs = [p[0] for r in regions for p in r["outer_eff"]]
    ys = [p[1] for r in regions for p in r["outer_eff"]]
    return min(xs), max(xs), min(ys), max(ys)


def point_in_regions(x: float, y: float, regions: list[dict[str, Any]]) -> bool:
    for reg in regions:
        if tpv._point_in_polygon((x, y), reg["outer_eff"]):
            if any(tpv._point_in_polygon((x, y), isl) for isl in reg["islands_eff"]):
                continue
            if reg.get("checks") and any(tpv._point_in_polygon((x, y), c) for c in reg["checks"]):
                continue
            tr = reg.get("trim_outer") or []
            if tr and not any(tpv._point_in_polygon((x, y), t) for t in tr):
                continue
            ti = reg.get("trim_islands") or []
            if ti and any(tpv._point_in_polygon((x, y), t) for t in ti):
                continue
            return True
    return False


def clip_line_regions(ax: float, ay: float, bx: float, by: float, regions: list[dict[str, Any]],
                      step: float = 0.5) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    """Intervalos de um segmento (em XY) que ficam dentro das regiões (amostragem + refinamento)."""
    L = math.hypot(bx - ax, by - ay)
    if L <= _tol.EPS:
        return []
    n = max(2, int(math.ceil(L / max(0.05, step))))
    segs: list[tuple[tuple[float, float], tuple[float, float]]] = []
    cur = None
    prev_pt = None
    prev_in = False
    for i in range(n + 1):
        t = i / n
        p = (ax + (bx - ax) * t, ay + (by - ay) * t)
        inside = point_in_regions(p[0], p[1], regions)
        if inside and not prev_in:
            # refina entrada por bisseção
            lo, hi = 0.0, t
            if prev_pt is not None:
                for _ in range(8):
                    mid = (lo + hi) / 2
                    q = (ax + (bx - ax) * mid, ay + (by - ay) * mid)
                    if point_in_regions(q[0], q[1], regions):
                        hi = mid
                    else:
                        lo = mid
                p = (ax + (bx - ax) * hi, ay + (by - ay) * hi)
            cur = p
        elif not inside and prev_in:
            lo, hi = t - 1.0 / n, t
            for _ in range(8):
                mid = (lo + hi) / 2
                q = (ax + (bx - ax) * mid, ay + (by - ay) * mid)
                if point_in_regions(q[0], q[1], regions):
                    lo = mid
                else:
                    hi = mid
            end_p = (ax + (bx - ax) * lo, ay + (by - ay) * lo)
            if cur is not None:
                segs.append((cur, end_p))
            cur = None
        prev_pt = p
        prev_in = inside
    if prev_in and cur is not None:
        segs.append((cur, (bx, by)))
    return segs


def surface_hit(mesh: base.Mesh, x: float, y: float, radius: float) -> bool:
    # Só os triângulos da grade XY perto do ponto (antes: a malha inteira a cada ponto).
    tris = mesh.triangles
    for k in base._near_triangles(mesh, x, y, radius):
        tri = tris[k]
        if (max(tri[0][0], tri[1][0], tri[2][0]) < x - radius
                or min(tri[0][0], tri[1][0], tri[2][0]) > x + radius
                or max(tri[0][1], tri[1][1], tri[2][1]) < y - radius
                or min(tri[0][1], tri[1][1], tri[2][1]) > y + radius):
            continue
        # teste rápido: vértice ou ponto da projeção dentro do triângulo
        a, b, c = tri
        if base._point_in_tri_xy(x, y, a, b, c, eps=0.0):
            return True
        for p in (a, b, c):
            if math.hypot(p[0] - x, p[1] - y) <= radius:
                return True
        for p0, p1 in ((a, b), (b, c), (c, a)):
            dx, dy = p1[0] - p0[0], p1[1] - p0[1]
            L2 = dx * dx + dy * dy
            if L2 <= 1e-18:
                continue
            t = max(0.0, min(1.0, ((x - p0[0]) * dx + (y - p0[1]) * dy) / L2))
            qx, qy = p0[0] + t * dx, p0[1] + t * dy
            if math.hypot(qx - x, qy - y) <= radius:
                return True
    return False
