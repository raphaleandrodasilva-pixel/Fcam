"""Estratégia Facear."""

from __future__ import annotations

from .. import tolerances as _tol

import math
from typing import Any

from .. import coords as coord
from .. import operation_params as op
from .errors import ToolpathError  # noqa: F401
from .geometry import _tangent_lead_arc, _apply_smoothing, _depth_levels, _orient_closed, _origin, _rotate_pt, _signed_area, is_open_chain, offset_contour, resolve_chains  # noqa: F401
from .moves import _add_arc_move, _add_guarded_link, _add_move, _add_rapid, _append_flat_loop, _append_path_ramp, _audit_rapids, _prepare_operation  # noqa: F401
from .regions import _circle_polygon, _extra_geometry_refs, _intersect_intervals, _line_polygon_intervals, _loops_have_nesting, _stock_xy_bounds_wcs, _subtract_intervals, _union_intervals, auto_wall_refs, resolve_feature_regions  # noqa: F401
from .masks import check_refs_by_side  # noqa: F401


def generate_face_toolpath(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    doc, setup, tool, params, ctx = _prepare_operation(operation, doc)
    heights = op.resolved_heights(params, ctx, setup)
    clearance, retract, feed_z = heights["clearance"], heights["retract"], heights["feed"]
    z_stock_top = float(ctx.get("stock_top", 0.0))
    z_target_model = float(heights["top"])
    passes_cfg = params.get("passes", {})
    geom_cfg = params.get("geometry", {})
    stock_axial = float(passes_cfg.get("stock_to_leave_axial", 0.0) or 0.0)
    if stock_axial < 0.0:
        raise ToolpathError("O sobremetal axial não pode ser negativo.")
    blank_distance = max(0.0, float(passes_cfg.get("blank_distance", 0.0) or 0.0))
    floor_stock = float(passes_cfg.get("floor_stock", 0.0) or 0.0)
    wall_stock = max(0.0, float(passes_cfg.get("wall_stock", 0.0) or 0.0))
    z_target = z_target_model + stock_axial + floor_stock
    if blank_distance > 0.0:
        z_target = max(z_target, z_stock_top - blank_distance)
    if z_stock_top - z_target <= _tol.EPS:
        raise ToolpathError(
            "Não há material acima do topo do modelo para facear (topo do bruto já está na altura do topo ou sobremetal excessivo)."
        )
    multiple = bool(passes_cfg.get("multiple_depths", True))
    max_stepdown = float(passes_cfg.get("max_stepdown", 0.0) or 0.0)
    levels = _depth_levels(
        z_stock_top, z_target, multiple, max_stepdown,
        float(passes_cfg.get("finish_depth", 0.0) or 0.0),
        int(passes_cfg.get("finish_depth_passes", 0) or 0),
    )
    tool_radius = float(tool.get("diameter", 0.0)) / 2.0
    if tool_radius <= 0.0:
        raise ToolpathError("A ferramenta selecionada tem diâmetro zero.")
    stepover = float(passes_cfg.get("stepover", 0.0) or 0.0)
    if stepover <= _tol.EPS:
        raise ToolpathError("O passo lateral precisa ser maior que zero para Facear.")
    if stepover >= 2.0 * tool_radius - _tol.EPS:
        raise ToolpathError(
            f"O passo lateral ({stepover:.2f} mm) precisa ser menor que o diâmetro da ferramenta ({2.0 * tool_radius:.2f} mm)."
        )
    pass_direction = str(passes_cfg.get("pass_direction", "x"))
    pass_mode = str(passes_cfg.get("pass_mode", "zigzag"))
    pass_angle = float(passes_cfg.get("pass_angle", 0.0) or 0.0)
    stock_extension = float(passes_cfg.get("stock_extension", 2.0) if passes_cfg.get("stock_extension") is not None else 2.0)
    angle_rad = math.radians(pass_angle)
    boundary_mode = str(geom_cfg.get("boundary_mode", "stock"))
    tool_position = str(geom_cfg.get("tool_position", "inside"))
    boundary_offset = float(geom_cfg.get("boundary_offset", 0.0) or 0.0)
    pos_delta = {"inside": -tool_radius, "center": 0.0, "outside": tool_radius}.get(tool_position, -tool_radius)
    wall_sign = -1.0 if tool_position in ("inside", "center") else 1.0
    delta = pos_delta + boundary_offset + wall_sign * wall_stock
    origin_x = float(ctx.get("origin_x", 0.0))
    origin_y = float(ctx.get("origin_y", 0.0))
    origin_z = float(ctx.get("origin_z", 0.0))
    geometry_all = operation.Proxy.get_geometry(operation)
    if not isinstance(geometry_all, dict):
        geometry_all = {}
    linking = params.get("linking", {}) if isinstance(params.get("linking"), dict) else {}
    lead_in_type = str(linking.get("lead_in_type", "none") or "none")
    lead_in_size = max(0.0, float(linking.get("lead_in_size", 0.0) or 0.0)) if lead_in_type != "none" else 0.0
    lead_out_type = str(linking.get("lead_out_type", "none") or "none")
    lead_out_size = max(0.0, float(linking.get("lead_out_size", 0.0) or 0.0)) if lead_out_type != "none" else 0.0
    lead_in_sweep = float(linking.get("lead_in_sweep_angle", 90.0) or 90.0)
    lead_out_sweep = float(linking.get("lead_out_sweep_angle", 90.0) or 90.0)
    cut_refs = _extra_geometry_refs(geometry_all, "cut_area")
    trim_refs = _extra_geometry_refs(geometry_all, "trim_boundary")
    check_refs, keep_in_refs = check_refs_by_side(geometry_all)
    wall_block = geometry_all.get("wall_geometry") if isinstance(geometry_all.get("wall_geometry"), dict) else {}
    wall_refs = _extra_geometry_refs(geometry_all, "wall_geometry")
    if wall_block.get("auto") and cut_refs:
        try:
            auto_refs = auto_wall_refs(doc, cut_refs)
            if auto_refs:
                wall_refs = auto_refs
        except Exception:
            pass
    cut_regs = resolve_feature_regions(doc, cut_refs, ctx) if cut_refs else None
    trim_regs = resolve_feature_regions(doc, trim_refs, ctx) if trim_refs else None
    check_regs = resolve_feature_regions(doc, check_refs, ctx) if check_refs else None
    keep_in_regs = resolve_feature_regions(doc, keep_in_refs, ctx) if keep_in_refs else None

    def _scan_poly(poly: list[tuple[float, float]], dist: float = 0.0) -> list[tuple[float, float]]:
        pts = [_rotate_pt(p, -angle_rad) for p in poly] if abs(angle_rad) > 1e-12 else list(poly)
        if abs(dist) > 1e-12:
            try:
                pts = offset_contour(pts, dist)
            except ToolpathError:
                pass
        return pts

    trim_scan_outer: list[list[tuple[float, float]]] = []
    trim_scan_islands: list[list[tuple[float, float]]] = []
    check_scan: list[list[tuple[float, float]]] = []
    if trim_regs:
        for lp in trim_regs["outer"]:
            trim_scan_outer.append(_scan_poly(lp, delta))
        for lp in trim_regs["islands"]:
            trim_scan_islands.append(_scan_poly(lp, tool_radius + wall_stock))
    if check_regs:
        for lp in check_regs["loops"]:
            check_scan.append(_scan_poly(lp, tool_radius + wall_stock))
    if keep_in_regs:
        # "Evitar fora": limita o faceamento ao interior do contorno.
        for lp in keep_in_regs["loops"]:
            trim_scan_outer.append(_scan_poly(lp, -(tool_radius + wall_stock)))
    warnings: list[str] = []
    boundaries: list[list[list[float]]] = []
    moves: list[dict[str, Any]] = []
    cut_length = 0.0
    line_index = 0
    # Fim da passada anterior ainda na profundidade (retração adiada): se a
    # próxima começa no mesmo Z e a ligação fica toda fora do bruto, liga direto.
    pending_end: list[float] | None = None
    try:
        _sb = _stock_xy_bounds_wcs(setup, ctx)
        stock_keepout = (_sb[0] - tool_radius, _sb[1] + tool_radius, _sb[2] - tool_radius, _sb[3] + tool_radius)
    except Exception:
        stock_keepout = None

    def _link_outside_stock(a: tuple[float, float], b: tuple[float, float]) -> bool:
        if stock_keepout is None:
            return False
        x0, x1, y0, y1 = stock_keepout
        n = max(2, int(math.hypot(b[0] - a[0], b[1] - a[1]) / 0.25) + 1)
        for k in range(n + 1):
            t = k / n
            px, py = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
            if x0 + _tol.POINT < px < x1 - _tol.POINT and y0 + _tol.POINT < py < y1 - _tol.POINT:
                return False
        return True

    def flush_pending() -> None:
        nonlocal pending_end
        if pending_end is not None:
            _add_move(moves, "retract", pending_end[0], pending_end[1], retract)
            pending_end = None

    def axis_lines(lo: float, hi: float) -> list[float]:
        span = hi - lo
        if span <= _tol.EPS:
            return [(lo + hi) / 2.0]
        n = max(2, int(math.ceil(span / stepover - _tol.EPS)) + 1)
        return [lo + span * i / (n - 1) for i in range(n)]

    face_jobs: list[tuple[tuple[float, float], tuple[float, float], float]] = []

    def emit_line(a: tuple[float, float], b: tuple[float, float], z: float, first: bool) -> None:
        # Enfileira; a emissão é feita nível a nível em ``flush_face_jobs``.
        face_jobs.append((a, b, z))

    def flush_face_jobs() -> None:
        """Emite as linhas nível a nível; no zigue-zague alterna o sentido e
        serpenteia entre níveis para ligar por fora do bruto sem levantar."""
        if not face_jobs:
            return
        zs = sorted({round(z, 6) for _a, _b, z in face_jobs}, reverse=True)
        ref = None
        prev_last_dir = None
        first_emit = not moves
        for lvl, zr in enumerate(zs):
            jobs = [(a, b, z) for a, b, z in face_jobs if abs(round(z, 6) - zr) < _tol.EPS]
            if ref is None:
                a0, b0, _z0 = jobs[0]
                ref = (b0[0] - a0[0], b0[1] - a0[1])
            canon = []
            for a, b, z in jobs:
                if (b[0] - a[0]) * ref[0] + (b[1] - a[1]) * ref[1] < 0:
                    a, b = b, a
                canon.append((a, b, z))
            if pass_mode != "one_way":
                if lvl % 2 == 1:
                    canon.reverse()
                # 1ª linha do nível no sentido oposto à última do nível anterior.
                start_fwd = True if prev_last_dir is None else (not prev_last_dir)
                out_jobs = []
                for k, (a, b, z) in enumerate(canon):
                    fwd = start_fwd if k % 2 == 0 else (not start_fwd)
                    out_jobs.append((a, b, z) if fwd else (b, a, z))
                    prev_last_dir = fwd
            else:
                out_jobs = canon
            for a, b, z in out_jobs:
                _emit_line_now(a, b, z, first_emit)
                first_emit = False
        face_jobs.clear()

    def _emit_line_now(a: tuple[float, float], b: tuple[float, float], z: float, first: bool) -> None:
        nonlocal cut_length
        if abs(angle_rad) > 1e-12:
            wa, wb = _rotate_pt(a, angle_rad), _rotate_pt(b, angle_rad)
        else:
            wa, wb = a, b
        dx, dy = wb[0] - wa[0], wb[1] - wa[1]
        L = math.hypot(dx, dy)
        ux, uy = (dx / L, dy / L) if L > _tol.EPS else (0.0, 0.0)
        sx, sy = (wa[0] - ux * lead_in_size, wa[1] - uy * lead_in_size) if lead_in_size > 0.0 and L > _tol.EPS else wa
        ex, ey = (wb[0] + ux * lead_out_size, wb[1] + uy * lead_out_size) if lead_out_size > 0.0 and L > _tol.EPS else wb
        # Arco tangente (G03, curva à esquerda): no zigue-zague a saída de uma
        # passada e a entrada da seguinte formam um "U" fora do bruto.
        arc_in = arc_out = None
        if lead_in_type == "arc" and lead_in_size > 0.0 and L > _tol.EPS:
            (sx, sy), _e, ai, aj, ak = _tangent_lead_arc(wa, (ux, uy), lead_in_size, lead_in_sweep, True, True)
            arc_in = (ai, aj, ak)
        if lead_out_type == "arc" and lead_out_size > 0.0 and L > _tol.EPS:
            _s, (ex, ey), ai, aj, ak = _tangent_lead_arc(wb, (ux, uy), lead_out_size, lead_out_sweep, True, False)
            arc_out = (ai, aj, ak)
        nonlocal pending_end
        linked = False
        if (pending_end is not None and not first and pass_mode != "one_way"
                and z <= pending_end[2] + _tol.POINT
                and _link_outside_stock((pending_end[0], pending_end[1]), (sx, sy))):
            # Ligação entre passadas por fora do bruto, no nível em que estava;
            # se o próximo nível é mais fundo, desce ali mesmo (fora do material).
            _add_guarded_link(moves, sx, sy, pending_end[2])
            if pending_end[2] > z + _tol.POINT:
                _add_move(moves, "plunge", sx, sy, z)
            pending_end = None
            linked = True
        flush_pending()
        if not linked:
            if first:
                _add_rapid(moves, sx, sy, clearance)
            _add_rapid(moves, sx, sy, retract)
            if retract > feed_z + _tol.EPS:
                _add_move(moves, "plunge", sx, sy, feed_z)
            if max(feed_z, retract) > z + _tol.EPS:
                _add_move(moves, "plunge", sx, sy, z)
        if arc_in is not None:
            _add_arc_move(moves, "lead_in", wa[0], wa[1], z, *arc_in)
            cut_length += math.radians(lead_in_sweep) * lead_in_size
        elif lead_in_size > 0.0 and L > _tol.EPS:
            _add_move(moves, "lead_in", wa[0], wa[1], z)
            cut_length += lead_in_size
        _add_move(moves, "cut", wb[0], wb[1], z)
        cut_length += math.hypot(wb[0] - wa[0], wb[1] - wa[1])
        if arc_out is not None:
            _add_arc_move(moves, "lead_out", ex, ey, z, *arc_out)
            cut_length += math.radians(lead_out_sweep) * lead_out_size
        elif lead_out_size > 0.0 and L > _tol.EPS:
            _add_move(moves, "lead_out", ex, ey, z)
            cut_length += lead_out_size
        pending_end = [ex, ey, z]

    def _apply_line_masks(intervals: list[tuple[float, float]], fixed: float,
                          horizontal: bool) -> list[tuple[float, float]]:
        out = list(intervals)
        if check_scan:
            cut: list[tuple[float, float]] = []
            for poly in check_scan:
                cut.extend(_line_polygon_intervals(poly, fixed, horizontal))
            if cut:
                out = _subtract_intervals(out, _union_intervals(cut))
        if trim_scan_outer:
            tr: list[tuple[float, float]] = []
            for poly in trim_scan_outer:
                tr.extend(_line_polygon_intervals(poly, fixed, horizontal))
            tr = _union_intervals(tr)
            if trim_scan_islands:
                holes: list[tuple[float, float]] = []
                for poly in trim_scan_islands:
                    holes.extend(_line_polygon_intervals(poly, fixed, horizontal))
                tr = _subtract_intervals(tr, _union_intervals(holes))
            out = _intersect_intervals(out, tr)
        return out

    def emit_clipped_lines(outer_polys: list[list[tuple[float, float]]],
                           island_polys: list[list[tuple[float, float]]]) -> None:
        nonlocal line_index
        if not outer_polys:
            return
        xs = [p[0] for poly in outer_polys for p in poly]
        ys = [p[1] for poly in outer_polys for p in poly]
        xmin, xmax, ymin, ymax = min(xs), max(xs), min(ys), max(ys)
        eps = max(_tol.LINEAR, min(0.01, stepover * 0.01))
        if pass_direction == "y":
            fixed_vals = axis_lines(xmin + eps, xmax - eps)
            for fixed in fixed_vals:
                base: list[tuple[float, float]] = []
                for poly in outer_polys:
                    base.extend(_line_polygon_intervals(poly, fixed, False))
                base = _union_intervals(base)
                cuts: list[tuple[float, float]] = []
                for poly in island_polys:
                    cuts.extend(_line_polygon_intervals(poly, fixed, False))
                base = _subtract_intervals(base, cuts)
                base = _apply_line_masks(base, fixed, False)
                for lo, hi in base:
                    if hi - lo <= 1e-5:
                        continue
                    for li, z in enumerate(levels):
                        forward = True if pass_mode == "one_way" else (line_index % 2 == 0)
                        a, b = ((fixed, lo), (fixed, hi)) if forward else ((fixed, hi), (fixed, lo))
                        emit_line(a, b, z, first=(line_index == 0 and li == 0))
                        line_index += 1
        else:
            fixed_vals = axis_lines(ymin + eps, ymax - eps)
            for fixed in fixed_vals:
                base = []
                for poly in outer_polys:
                    base.extend(_line_polygon_intervals(poly, fixed, True))
                base = _union_intervals(base)
                cuts = []
                for poly in island_polys:
                    cuts.extend(_line_polygon_intervals(poly, fixed, True))
                base = _subtract_intervals(base, cuts)
                base = _apply_line_masks(base, fixed, True)
                for lo, hi in base:
                    if hi - lo <= 1e-5:
                        continue
                    for li, z in enumerate(levels):
                        forward = True if pass_mode == "one_way" else (line_index % 2 == 0)
                        a, b = ((lo, fixed), (hi, fixed)) if forward else ((hi, fixed), (lo, fixed))
                        emit_line(a, b, z, first=(line_index == 0 and li == 0))
                        line_index += 1

    face_pattern = str(passes_cfg.get("face_pattern", "lines") or "lines")
    face_start = str(passes_cfg.get("face_start", "outside_in") or "outside_in")
    face_climb = str(geom_cfg.get("direction", "climb") or "climb") != "conventional"
    face_ramp_type = str(linking.get("ramp_type", "none") or "none")
    face_ramp_angle = float(linking.get("ramp_angle", 3.0) or 3.0)
    face_ramp_length = float(linking.get("ramp_length", 5.0) or 5.0)
    spiral_supported = not (trim_scan_outer or check_scan)

    def _spiral_loops(base: list[tuple[float, float]]) -> list[list[tuple[float, float]]]:
        loops_s: list[list[tuple[float, float]]] = []
        d = 0.0
        last_ok = None
        for _ in range(2000):
            try:
                lp = offset_contour(base, -d) if d > 1e-12 else list(base)
            except ToolpathError:
                break
            if len(lp) < 3 or abs(_signed_area(lp)) <= _tol.POINT:
                break
            loops_s.append(lp)
            last_ok = d
            d += stepover
        if last_ok is None:
            return loops_s
        # Núcleo: se sobrou faixa > meio passo até o colapso, um laço a mais.
        lo, hi = last_ok, last_ok + stepover
        for _ in range(14):
            mid = (lo + hi) / 2.0
            try:
                lp = offset_contour(base, -mid)
                ok = len(lp) >= 3 and abs(_signed_area(lp)) > _tol.POINT
            except ToolpathError:
                ok = False
            if ok:
                lo = mid
            else:
                hi = mid
        if lo - last_ok > 0.5 * stepover:
            try:
                lp = offset_contour(base, -(lo - 1e-3))
                if len(lp) >= 3:
                    loops_s.append(lp)
            except ToolpathError:
                pass
        return loops_s

    def emit_spiral(base_polys: list[list[tuple[float, float]]]) -> None:
        """Faceamento em espiral (laços concêntricos), periferia↔centro."""
        nonlocal cut_length, line_index
        flush_face_jobs()
        flush_pending()
        inside_out = face_start == "inside_out"
        for base in base_polys:
            loops_s = _spiral_loops(base)
            if not loops_s:
                warnings.append("Uma região do faceamento é pequena demais para a espiral.")
                continue
            if inside_out:
                loops_s = list(reversed(loops_s))
            # Periferia→centro: material por dentro (como contorno externo);
            # centro→periferia: material por fora (como cavidade).
            cw = face_climb if not inside_out else (not face_climb)
            loops_s = [_orient_closed(lp, cw) for lp in loops_s]
            for li, z in enumerate(levels):
                prev = None
                for k, lp in enumerate(loops_s):
                    if prev is not None and len(lp) > 1:
                        best = min(range(len(lp)), key=lambda i: (lp[i][0] - prev[0]) ** 2 + (lp[i][1] - prev[1]) ** 2)
                        if best:
                            lp = lp[best:] + lp[:best]
                    start = lp[0]
                    if k == 0:
                        first_any = not moves
                        if not inside_out:
                            # Entra por fora do bruto, na direção centro→início.
                            cxm = sum(p[0] for p in lp) / len(lp)
                            cym = sum(p[1] for p in lp) / len(lp)
                            ux, uy = start[0] - cxm, start[1] - cym
                            ln_u = math.hypot(ux, uy) or 1.0
                            out = (start[0] + ux / ln_u * (tool_radius + 2.0),
                                   start[1] + uy / ln_u * (tool_radius + 2.0))
                            if first_any:
                                _add_rapid(moves, out[0], out[1], clearance)
                            _add_rapid(moves, out[0], out[1], retract)
                            if retract > feed_z + _tol.EPS:
                                _add_move(moves, "plunge", out[0], out[1], feed_z)
                            _add_move(moves, "plunge", out[0], out[1], z)
                            _add_move(moves, "lead_in", start[0], start[1], z)
                            ex, ey, _px, _py, ln, _ed = _append_flat_loop(moves, lp, True, z, 0.0)
                        else:
                            if first_any:
                                _add_rapid(moves, start[0], start[1], clearance)
                            _add_rapid(moves, start[0], start[1], retract)
                            z_from = min(feed_z, retract)
                            if retract > z_from + _tol.EPS:
                                _add_move(moves, "plunge", start[0], start[1], z_from)
                            if face_ramp_type != "none":
                                # Centro: entra no material em rampa sobre o 1º laço.
                                ex, ey, _px, _py, ln, _ed = _append_path_ramp(
                                    moves, lp, True, z_from, z, face_ramp_type, face_ramp_angle,
                                    face_ramp_length, tool_radius)
                            else:
                                _add_move(moves, "plunge", start[0], start[1], z)
                                ex, ey, _px, _py, ln, _ed = _append_flat_loop(moves, lp, True, z, 0.0)
                    else:
                        _add_move(moves, "cut", start[0], start[1], z)
                        cut_length += math.hypot(start[0] - prev[0], start[1] - prev[1])
                        ex, ey, _px, _py, ln, _ed = _append_flat_loop(moves, lp, True, z, 0.0)
                    cut_length += ln
                    prev = (ex, ey)
                    line_index += 1
                if prev is not None:
                    _add_move(moves, "retract", prev[0], prev[1], retract)

    tolerance_face = float(passes_cfg.get("tolerance", 0.01) or 0.0)
    smoothing_face = int(passes_cfg.get("smoothing", 0) or 0)
    use_cut_area = bool(cut_regs and cut_regs.get("outer"))
    if boundary_mode == "selection" or use_cut_area:
        loops: list[tuple[float, list[tuple[float, float]]]] = []
        if use_cut_area:
            for lp in cut_regs["loops"]:
                pts = [_rotate_pt(pt, -angle_rad) for pt in lp] if abs(angle_rad) > 1e-12 else list(lp)
                pts = _apply_smoothing(pts, tolerance_face, smoothing_face, True)
                if len(pts) >= 3 and abs(_signed_area(pts)) > _tol.POINT:
                    loops.append((abs(_signed_area(pts)), pts))
        else:
            geometry = operation.Proxy.get_geometry(operation)
            contour = geometry.get("contour") if isinstance(geometry, dict) else None
            refs = (contour or {}).get("refs") if isinstance(contour, dict) else None
            if not refs:
                raise ToolpathError(
                    "Fronteira = Seleção sem geometria. Na aba Geometria, selecione faces, arestas fechadas ou um sketch."
                )
            chains = resolve_chains(doc, refs, origin_z=origin_z, expand=not is_open_chain(contour))
            for chain in chains:
                if not chain.get("closed"):
                    warnings.append("Contorno aberto da fronteira foi ignorado (a fronteira precisa ser fechada).")
                    continue
                pts = [coord.to_wcs_xy(x, y, ctx) for x, y in chain.get("points", [])]
                if abs(angle_rad) > 1e-12:
                    pts = [_rotate_pt(pt, -angle_rad) for pt in pts]
                pts = _apply_smoothing(pts, tolerance_face, smoothing_face, True)
                if len(pts) < 3 or abs(_signed_area(pts)) < _tol.POINT:
                    warnings.append("Contorno degenerado da fronteira foi ignorado.")
                    continue
                loops.append((abs(_signed_area(pts)), pts))
                for isl in chain.get("islands", []) or []:
                    ipts = [coord.to_wcs_xy(x, y, ctx) for x, y in isl]
                    if abs(angle_rad) > 1e-12:
                        ipts = [_rotate_pt(pt, -angle_rad) for pt in ipts]
                    ipts = _apply_smoothing(ipts, tolerance_face, smoothing_face, True)
                    if len(ipts) >= 3 and abs(_signed_area(ipts)) > _tol.POINT:
                        loops.append((abs(_signed_area(ipts)), ipts))
        if not loops:
            raise ToolpathError("Nenhum contorno fechado válido foi encontrado na fronteira selecionada.")
        loops.sort(key=lambda item: -item[0])
        regions: list[dict[str, Any]] = []
        for area, pts in loops:
            containing = None
            for reg in regions:
                if _loops_have_nesting(pts, reg["outer"]):
                    if containing is None or abs(_signed_area(reg["outer"])) < abs(_signed_area(containing["outer"])):
                        containing = reg
            if containing is None:
                regions.append({"outer": pts, "islands": [], "area": area})
            else:
                # Se está dentro de uma ilha existente, ainda é ilha da região; avisa se aninhado demais.
                containing["islands"].append(pts)
        outer_eff: list[list[tuple[float, float]]] = []
        island_eff: list[list[tuple[float, float]]] = []
        for reg in regions:
            outer_world = [_rotate_pt(pt, angle_rad) for pt in reg["outer"]] if abs(angle_rad) > 1e-12 else reg["outer"]
            boundaries.append([[round(x, 4), round(y, 4)] for x, y in outer_world])
            try:
                outer_eff.append(offset_contour(reg["outer"], delta))
            except ToolpathError:
                warnings.append(
                    "Uma fronteira selecionada foi descartada: a ferramenta/offset não deixa região usinável nela."
                )
                continue
            for island in reg["islands"]:
                isl_world = [_rotate_pt(pt, angle_rad) for pt in island] if abs(angle_rad) > 1e-12 else island
                boundaries.append([[round(x, 4), round(y, 4)] for x, y in isl_world])
                try:
                    island_eff.append(offset_contour(island, max(0.0, tool_radius + wall_stock - boundary_offset)))
                except ToolpathError:
                    warnings.append("Uma ilha da fronteira foi mantida sem expansão (offset interno falhou).")
                    island_eff.append(island)
        if not outer_eff:
            raise ToolpathError("A fronteira selecionada não deixou nenhuma área usinável para Facear.")
        if face_pattern == "spiral" and spiral_supported and not island_eff:
            emit_spiral([[_rotate_pt(pt, angle_rad) for pt in poly] if abs(angle_rad) > 1e-12 else list(poly)
                         for poly in outer_eff])
        else:
            if face_pattern == "spiral":
                warnings.append("Espiral não suporta ilhas/Trim/Check no faceamento; usando linhas.")
            emit_clipped_lines(outer_eff, island_eff)
        region_bounds = [min(p[0] for poly in outer_eff for p in poly),
                         max(p[0] for poly in outer_eff for p in poly),
                         min(p[1] for poly in outer_eff for p in poly),
                         max(p[1] for poly in outer_eff for p in poly)]
        boundary_z = round(z_target, 4)
    else:
        is_cylinder = (
            str(getattr(setup, "StockType", "Box") or "Box") == "Cylinder"
            or str(getattr(setup, "StockMode", "FixedBox") or "FixedBox") == "Cylinder"
        )
        if is_cylinder:
            model = getattr(setup, "Model", None)
            shape = getattr(model, "Shape", None) if model is not None else None
            if shape is not None and not shape.isNull():
                box = shape.BoundBox
                cx_m, cy_m = (box.XMin + box.XMax) / 2.0, (box.YMin + box.YMax) / 2.0
            else:
                cx_m = cy_m = 0.0
            cx, cy = coord.to_wcs_xy(cx_m, cy_m, ctx)
            if abs(angle_rad) > 1e-12:
                cx, cy = _rotate_pt((cx, cy), -angle_rad)
            diameter = float(getattr(setup, "StockDiameter", 0.0) or 0.0)
            if diameter <= 0.0:
                length = float(getattr(setup, "StockLength", 0.0) or 0.0)
                width = float(getattr(setup, "StockWidth", 0.0) or 0.0)
                diameter = min(v for v in (length, width) if v > 0.0) if (length > 0 or width > 0) else 0.0
            stock_radius = diameter / 2.0
            if stock_radius <= _tol.POINT:
                raise ToolpathError("Bruto cilíndrico sem diâmetro válido para Facear.")
            boundaries.append([[round(x, 4), round(y, 4)] for x, y in _circle_polygon(cx, cy, stock_radius)])
            eff_radius = stock_radius + delta
            if eff_radius <= _tol.POINT:
                raise ToolpathError("A ferramenta/offset não deixa área usinável no bruto cilíndrico.")
            eff_poly = _circle_polygon(cx, cy, eff_radius)
            if face_pattern == "spiral" and spiral_supported:
                emit_spiral([[_rotate_pt(pt, angle_rad) for pt in eff_poly] if abs(angle_rad) > 1e-12 else eff_poly])
            else:
                emit_clipped_lines([eff_poly], [])
            region_bounds = [cx - stock_radius, cx + stock_radius, cy - stock_radius, cy + stock_radius]
        else:
            xmin, xmax, ymin, ymax = _stock_xy_bounds_wcs(setup, ctx)
            boundaries.append([[xmin, ymin], [xmax, ymin], [xmax, ymax], [xmin, ymax]])
            if face_pattern == "spiral" and spiral_supported:
                rect = [(xmin, ymin), (xmax, ymin), (xmax, ymax), (xmin, ymax)]
                try:
                    base_rect = offset_contour(rect, delta) if abs(delta) > 1e-12 else rect
                except ToolpathError as exc:
                    raise ToolpathError("A posição/offset da ferramenta não deixa área usinável no bruto.") from exc
                emit_spiral([base_rect])
                region_bounds = [xmin, xmax, ymin, ymax]
            elif abs(angle_rad) > 1e-12:
                rect = [(xmin, ymin), (xmax, ymin), (xmax, ymax), (xmin, ymax)]
                rect_scan = [_rotate_pt(pt, -angle_rad) for pt in rect]
                try:
                    outer_eff = [offset_contour(rect_scan, delta)]
                except ToolpathError as exc:
                    raise ToolpathError("A posição/offset da ferramenta não deixa área usinável no bruto.") from exc
                emit_clipped_lines(outer_eff, [])
                region_bounds = [xmin, xmax, ymin, ymax]
            else:
                inset = ({"inside": tool_radius, "center": 0.0, "outside": -tool_radius}.get(tool_position, tool_radius)
                         + wall_stock - boundary_offset)
                cx_lo, cx_hi = xmin + inset, xmax - inset
                cy_lo, cy_hi = ymin + inset, ymax - inset
                if cx_lo > cx_hi + _tol.EPS or cy_lo > cy_hi + _tol.EPS:
                    raise ToolpathError("A posição/offset da ferramenta não deixa área usinável no bruto.")
                if cx_lo > cx_hi:
                    cx_lo = cx_hi = (xmin + xmax) / 2.0
                if cy_lo > cy_hi:
                    cy_lo = cy_hi = (ymin + ymax) / 2.0
                margin = tool_radius + stock_extension
                first_move = True
                if pass_direction == "y":
                    for fixed in axis_lines(cx_lo, cx_hi):
                        forward = True if pass_mode == "one_way" else (line_index % 2 == 0)
                        segs = [(ymin - margin, ymax + margin)]
                        if trim_scan_outer or check_scan:
                            segs = _apply_line_masks(segs, fixed, False)
                        for lo_y, hi_y in segs:
                            if hi_y - lo_y <= 1e-5:
                                continue
                            a = (fixed, lo_y if forward else hi_y)
                            b = (fixed, hi_y if forward else lo_y)
                            for li, z in enumerate(levels):
                                emit_line(a, b, z, first=first_move and li == 0)
                                if first_move and li == 0:
                                    first_move = False
                                line_index += 1
                else:
                    for fixed in axis_lines(cy_lo, cy_hi):
                        forward = True if pass_mode == "one_way" else (line_index % 2 == 0)
                        segs = [(xmin - margin, xmax + margin)]
                        if trim_scan_outer or check_scan:
                            segs = _apply_line_masks(segs, fixed, True)
                        for lo_x, hi_x in segs:
                            if hi_x - lo_x <= 1e-5:
                                continue
                            a = (lo_x if forward else hi_x, fixed)
                            b = (hi_x if forward else lo_x, fixed)
                            for li, z in enumerate(levels):
                                emit_line(a, b, z, first=first_move and li == 0)
                                if first_move and li == 0:
                                    first_move = False
                                line_index += 1
                region_bounds = [xmin, xmax, ymin, ymax]
        boundary_z = round(z_stock_top, 4)

    flush_face_jobs()
    flush_pending()
    if moves:
        last = moves[-1]
        _add_rapid(moves, last["x"], last["y"], clearance)
    else:
        warnings.append("Nenhum passe de Facear intercetou a fronteira selecionada.")
    _audit_rapids(moves, retract, clearance)
    summary = op.computed_summary(params, tool, ctx, setup=setup)
    warnings = list(summary.get("warnings", [])) + warnings
    return {
        "kind": "mill_face",
        "moves": moves,
        "warnings": warnings,
        "levels": [round(float(z), 4) for z in levels],
        "passes": len(levels),
        "passes_lateral": line_index // max(1, len(levels)),
        "cut_length": round(cut_length, 3),
        "region": [round(v, 4) for v in region_bounds],
        "boundaries": boundaries,
        "boundary_z": boundary_z,
        "origin": _origin(ctx),
        "cut_area": bool(use_cut_area),
        "trim_boundary": bool(trim_scan_outer),
        "check": bool(check_scan),
        "wall_refs": len(wall_refs),
        "wall_stock": wall_stock,
        "floor_stock": floor_stock,
        "blank_distance": blank_distance,
    }


# ---------------------------------------------------------------------------
# Cavidade 2D (mill_pocket_2d)
# ---------------------------------------------------------------------------
