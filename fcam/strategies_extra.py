"""Estratégias 2D adicionais do Lote E: Bore, Circular, Thread, Trace, Engrave e Adaptive."""

from __future__ import annotations

from . import tolerances as _tol

import math
from typing import Any

from . import coords as coord
from . import operation_params as op
from . import toolpath as tpv
from .toolpath import ToolpathError


def _adaptive_tol_floor() -> float:
    """Tolerância mínima do motor Adaptive (preferência "Adaptive rápido")."""
    try:
        from . import preferences

        return 0.05 if preferences.get_bool("AdaptiveFast") else 0.001
    except Exception:
        return 0.05


def _origin(ctx: dict[str, float]) -> list[float]:
    return tpv._origin(ctx)


def _refs(operation: Any) -> list[Any]:
    geom = operation.Proxy.get_geometry(operation)
    if not isinstance(geom, dict):
        return []
    refs = []
    for key in ("holes_source", "contour"):
        block = geom.get(key)
        if isinstance(block, dict):
            r = block.get("refs")
            if isinstance(r, list):
                refs.extend(r)
        elif isinstance(block, list):
            refs.extend(block)
    clean = []
    for r in refs:
        if isinstance(r, (list, tuple)) and len(r) == 2 and [str(r[0]), str(r[1])] not in clean:
            clean.append([str(r[0]), str(r[1])])
    return clean


def _detect_holes_or_error(operation: Any, doc: Any) -> list[dict[str, Any]]:
    geom = operation.Proxy.get_geometry(operation)
    holes = geom.get("holes") if isinstance(geom, dict) else None
    refs = _refs(operation)
    if not isinstance(holes, list) or not holes:
        if not refs:
            raise ToolpathError("Selecione faces, arestas circulares ou um sketch circular na aba Geometria.")
        holes = tpv.detect_holes(doc, refs)
    if not isinstance(holes, list) or not holes:
        raise ToolpathError(
            "Nenhum círculo/furo foi detectado na seleção. Selecione uma face cilíndrica, face com furo ou aresta circular."
        )
    return holes


def _circle_fallback(doc: Any, refs: list[Any], origin_x: float, origin_y: float) -> tuple[float, float, float] | None:
    try:
        chains = tpv.resolve_chains(doc, refs, expand=True)
    except Exception:
        return None
    frame = {"origin_x": float(origin_x), "origin_y": float(origin_y), "origin_z": 0.0}
    for chain in chains:
        if not chain.get("closed"):
            continue
        pts = [coord.to_wcs_xy(x, y, frame) for x, y in chain.get("points", [])]
        if len(pts) < 3:
            continue
        cx = sum(p[0] for p in pts) / len(pts)
        cy = sum(p[1] for p in pts) / len(pts)
        rs = [math.hypot(p[0] - cx, p[1] - cy) for p in pts]
        r = sum(rs) / len(rs)
        if r > _tol.POINT:
            return cx, cy, r * 2.0
    return None


def _hole_bounds(hole: dict[str, Any], ctx: dict[str, float], heights: dict[str, float]) -> tuple[float, float]:
    try:
        top = coord.to_wcs_z(float(hole.get("top_z")), ctx)
    except Exception:
        top = float(heights["top"])
    try:
        bottom = coord.to_wcs_z(float(hole.get("bottom_z")), ctx)
    except Exception:
        bottom = float(heights["bottom"])
    if bottom > top:
        bottom, top = top, bottom
    return top, bottom


def _append_helix_arcs(moves: list[dict[str, Any]], cx: float, cy: float, radius: float,
                       start_angle: float, top_z: float, bottom_z: float, turns: float,
                       *, ccw: bool = True) -> tuple[float, float, float, float, int]:
    """P6: hélice em arcos G2/G3 (cada arco <= 180°) com I/J relativos ao inicio."""
    total = max(_tol.POINT, float(turns)) * 2.0 * math.pi
    n_arcs = max(1, int(math.ceil(float(turns) * 2.0 - _tol.EPS)))
    direction = 1.0 if ccw else -1.0
    prev_x = cx + radius * math.cos(start_angle)
    prev_y = cy + radius * math.sin(start_angle)
    prev_z = float(top_z)
    length = 0.0
    for k in range(1, n_arcs + 1):
        frac = k / n_arcs
        ang = start_angle + direction * total * frac
        x = cx + radius * math.cos(ang)
        y = cy + radius * math.sin(ang)
        z = top_z + (bottom_z - top_z) * frac
        mv = tpv._mv("cut", x, y, z)
        mv.update({
            "arc": "ccw" if ccw else "cw",
            "i": round(cx - prev_x, 4),
            "j": round(cy - prev_y, 4),
        })
        moves.append(mv)
        dtheta = abs(total) / n_arcs
        length += radius * dtheta + abs(z - prev_z)
        prev_x, prev_y, prev_z = x, y, z
    return prev_x, prev_y, prev_z, length, n_arcs


def _offset_curve_xy(pts: list[tuple[float, float, float]], dist: float,
                     side: str = "outside") -> list[tuple[float, float, float]]:
    """Compensação no CAM para Trace/Engrave: desloca XY pela normal da curva."""
    if abs(dist) < _tol.EPS or len(pts) < 2:
        return list(pts)
    out: list[tuple[float, float, float]] = []
    sign = 1.0 if side == "inside" else -1.0
    n = len(pts)
    for i, (x, y, z) in enumerate(pts):
        a = pts[max(0, i - 1)]
        b = pts[min(n - 1, i + 1)]
        tx, ty = b[0] - a[0], b[1] - a[1]
        L = math.hypot(tx, ty)
        if L < 1e-12:
            out.append((x, y, z))
            continue
        tx, ty = tx / L, ty / L
        nx, ny = ty * sign, -tx * sign
        out.append((x + nx * dist, y + ny * dist, z))
    return out


def generate_bore_toolpath(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    doc, setup, tool, params, ctx = tpv._prepare_operation(operation, doc)
    heights = op.resolved_heights(params, ctx, setup)
    clearance, retract, feed_z = heights["clearance"], heights["retract"], heights["feed"]
    origin_x, origin_y = float(ctx.get("origin_x", 0.0)), float(ctx.get("origin_y", 0.0))
    tool_radius = float(tool.get("diameter", 0.0)) / 2.0
    if tool_radius <= 0.0:
        raise ToolpathError("A ferramenta selecionada tem diâmetro zero.")
    passes_cfg = params.get("passes", {})
    bore_diameter = float(passes_cfg.get("bore_diameter", 0.0) or 0.0)
    bore_pitch = float(passes_cfg.get("bore_pitch", 1.0) or 1.0)
    bore_depth = float(passes_cfg.get("bore_depth", 0.0) or 0.0)
    if bore_pitch <= 0.0:
        raise ToolpathError("O passo helicoidal do Bore precisa ser maior que zero.")
    pitch_mode = str(passes_cfg.get("bore_pitch_mode", "pitch") or "pitch")
    ramp_angle = float(passes_cfg.get("bore_ramp_angle", 3.0) or 3.0)
    if pitch_mode == "angle" and not (0.0 < ramp_angle < 89.0):
        raise ToolpathError("O ângulo da rampa do Bore precisa estar entre 0 e 89°.")
    # Furo interno com M03: anti-horário = concordante.
    ccw = str(passes_cfg.get("bore_direction", "climb") or "climb") != "conventional"
    bottom_pass = bool(passes_cfg.get("bore_bottom_pass", True))
    pitches: list[float] = []
    holes = _detect_holes_or_error(operation, doc)
    moves: list[dict[str, Any]] = []
    cut_length = 0.0
    hole_out = []
    levels: list[float] = []
    seed = 12.0
    for hole in holes:
        cx, cy = coord.to_wcs_xy(float(hole.get("x", 0.0)), float(hole.get("y", 0.0)), ctx)
        top, bottom = _hole_bounds(hole, ctx, heights)
        if bore_depth > 0.0:
            bottom = max(top - bore_depth, top - (top - bottom) if bottom < top else top - bore_depth)
        if top - bottom <= _tol.EPS:
            raise ToolpathError("Profundidade nula para Bore.")
        hole_dia = float(hole.get("diameter", 0.0))
        finished_dia = bore_diameter if bore_diameter > 0.0 else hole_dia
        finished_r = finished_dia / 2.0
        if finished_dia > 0.0 and finished_r < tool_radius - _tol.EPS:
            raise ToolpathError(
                f"Bore Ø{finished_dia:.2f} mm é menor que a ferramenta Ø{2 * tool_radius:.2f} mm."
            )
        path_r = max(0.0, finished_r - tool_radius)
        _add = tpv._add_move
        # Posiciona no início do círculo (ou centro quando path_r = 0).
        sx, sy = cx + path_r, cy
        tpv._add_rapid(moves, sx, sy, clearance)
        tpv._add_rapid(moves, sx, sy, retract)
        if retract > feed_z + _tol.EPS:
            _add(moves, "plunge", sx, sy, feed_z)
        _add(moves, "plunge", sx, sy, top)
        depth = top - bottom
        if path_r <= _tol.EPS:
            _add(moves, "plunge", cx, cy, bottom)
            cut_length += depth
            _add(moves, "retract", cx, cy, retract)
        else:
            pitch = bore_pitch
            if pitch_mode == "angle":
                # Passo pela rampa: avanço em Z por volta = perímetro × tan(α).
                pitch = 2.0 * math.pi * path_r * math.tan(math.radians(ramp_angle))
            pitch = max(_tol.LINEAR, pitch)
            turns = depth / pitch
            if turns < 0.25:
                turns = 0.25
            ex, ey, _ez, arc_len, _na = _append_helix_arcs(
                moves, cx, cy, path_r, 0.0, top, bottom, turns, ccw=ccw
            )
            cut_length += arc_len
            if bottom_pass:
                # Volta completa no fundo: limpa a rampa e deixa o fundo plano.
                end_ang = math.atan2(ey - cy, ex - cx)
                _bx, _by, _bz, blen, _nb = _append_helix_arcs(
                    moves, cx, cy, path_r, end_ang, bottom, bottom, 1.0, ccw=ccw
                )
                cut_length += blen
            # Sai pelo centro (não arrasta na parede) e sobe.
            last_mv = moves[-1]
            _add(moves, "lead_out", cx, cy, float(last_mv["z"]))
            cut_length += path_r
            _add(moves, "retract", cx, cy, retract)
            pitches.append(pitch)
        levels.append(round(bottom, 4))
        hole_out.append({
            "x": round(cx, 4), "y": round(cy, 4), "diameter": round(finished_dia, 4),
            "top_z": round(top, 4), "bottom_z": round(bottom, 4),
        })
    if not moves:
        raise ToolpathError("Nenhum furo gerou movimentos de Bore.")
    last = moves[-1]
    tpv._add_rapid(moves, last["x"], last["y"], clearance)
    tpv._audit_rapids(moves, retract, clearance)
    summary = op.computed_summary(params, tool, ctx, setup=setup)
    return {
        "kind": "mill_bore", "moves": moves, "warnings": list(summary.get("warnings", [])),
        "levels": sorted(set(levels), reverse=True), "passes": len(set(levels)),
        "holes": len(hole_out), "bore_diameter": round(float(bore_diameter), 4),
        "bore_pitch_effective": round(min(pitches), 4) if pitches else 0.0,
        "cut_length": round(cut_length, 3), "origin": _origin(ctx), "hole_list": hole_out,
    }


def _target_circle(operation: Any, doc: Any, ctx: dict[str, float], heights: dict[str, float],
                   diameter_param: float) -> tuple[float, float, float]:
    origin_x, origin_y = float(ctx.get("origin_x", 0.0)), float(ctx.get("origin_y", 0.0))
    holes = None
    try:
        holes = _detect_holes_or_error(operation, doc)
    except ToolpathError:
        holes = None
    if holes:
        hole = holes[0]
        cx, cy = coord.to_wcs_xy(float(hole.get("x", 0.0)), float(hole.get("y", 0.0)), ctx)
        dia = diameter_param if diameter_param > 0.0 else float(hole.get("diameter", 0.0))
        return cx, cy, dia
    refs = _refs(operation)
    fb = _circle_fallback(doc, refs, origin_x, origin_y)
    if fb is not None:
        cx, cy, dia = fb
        return cx, cy, (diameter_param if diameter_param > 0.0 else dia)
    if diameter_param > 0.0:
        return 0.0, 0.0, diameter_param
    raise ToolpathError("Circular/Thread: selecione um círculo/furo no modelo ou informe o diâmetro.")


def generate_circle_toolpath(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    doc, setup, tool, params, ctx = tpv._prepare_operation(operation, doc)
    heights = op.resolved_heights(params, ctx, setup)
    clearance, retract, feed_z = heights["clearance"], heights["retract"], heights["feed"]
    tool_radius = float(tool.get("diameter", 0.0)) / 2.0
    if tool_radius <= 0.0:
        raise ToolpathError("A ferramenta selecionada tem diâmetro zero.")
    passes_cfg = params.get("passes", {})
    geom_cfg = params.get("geometry", {})
    mode = str(passes_cfg.get("circle_mode", "hole") or "hole")
    diam_param = float(passes_cfg.get("circle_diameter", 0.0) or 0.0)
    offset = float(passes_cfg.get("circle_offset", 0.0) or 0.0)
    cx, cy, dia = _target_circle(operation, doc, ctx, heights, diam_param)
    if dia <= 0.0:
        raise ToolpathError("O diâmetro do Circular precisa ser maior que zero.")
    target_r = dia / 2.0
    if mode == "boss":
        path_r = target_r + tool_radius + offset
    else:
        path_r = target_r - tool_radius + offset
        if path_r <= _tol.EPS:
            raise ToolpathError(
                f"A ferramenta Ø{2 * tool_radius:.2f} mm não cabe no furo Ø{dia:.2f} mm do Circular."
            )
    if path_r <= _tol.EPS:
        raise ToolpathError("O raio do caminho do Circular precisa ser maior que zero.")
    top = float(heights["top"])
    bottom = float(heights["bottom"])
    stock_axial = float(passes_cfg.get("stock_to_leave_axial", 0.0) or 0.0)
    target_bottom = tpv._effective_bottom(top, bottom, stock_axial, "operação")
    multiple = bool(passes_cfg.get("multiple_depths", True))
    max_stepdown = float(passes_cfg.get("max_stepdown", 0.0) or 0.0)
    levels = tpv._depth_levels(top, target_bottom, multiple, max_stepdown)
    direction = str(geom_cfg.get("direction", "climb"))
    cw = (direction == "conventional") if mode != "boss" else (direction != "conventional")
    tolerance = float(passes_cfg.get("tolerance", 0.01) or 0.0)
    smoothing = int(passes_cfg.get("smoothing", 0) or 0)
    descent = str(passes_cfg.get("circle_descent", "levels") or "levels")
    if descent == "helix":
        return _circle_helix(params, passes_cfg, tool, ctx, setup, heights, cx, cy, dia, target_r,
                             path_r, top, target_bottom, mode, cw, tool_radius)
    pts = tpv._apply_smoothing(tpv._circle_polygon(cx, cy, path_r, 72), tolerance, smoothing, True)
    loop = tpv._orient_closed(pts, cw)
    moves: list[dict[str, Any]] = []
    cut_length = 0.0
    initialized = False
    last_x = last_y = 0.0
    prev_level = feed_z
    ramp_type = str(params.get("linking", {}).get("ramp_type", "none") or "none")
    ramp_angle = float(params.get("linking", {}).get("ramp_angle", 3.0) or 3.0)
    ramp_length = float(params.get("linking", {}).get("ramp_length", 5.0) or 5.0)
    for li, z in enumerate(levels):
        start = loop[0]
        if not initialized:
            tpv._add_rapid(moves, start[0], start[1], clearance)
            initialized = True
        tpv._add_rapid(moves, start[0], start[1], retract)
        z_from = feed_z if li == 0 else prev_level
        if retract > z_from + _tol.EPS:
            tpv._add_move(moves, "plunge", start[0], start[1], z_from)
        if z_from > z + _tol.EPS and ramp_type != "none":
            ex, ey, _px, _py, ln, _ed = tpv._append_path_ramp(
                moves, loop, True, z_from, z, ramp_type, ramp_angle, ramp_length, tool_radius
            )
            cut_length += ln
        else:
            if z_from > z + _tol.EPS:
                tpv._add_move(moves, "plunge", start[0], start[1], z)
            ex, ey, _px, _py, ln, _ed = tpv._append_flat_loop(moves, loop, True, z, 0.0)
            cut_length += ln
        tpv._add_move(moves, "retract", ex, ey, retract)
        last_x, last_y = ex, ey
        prev_level = z
    tpv._add_rapid(moves, last_x, last_y, clearance)
    tpv._audit_rapids(moves, retract, clearance)
    summary = op.computed_summary(params, tool, ctx, setup=setup)
    warnings = list(summary.get("warnings", []))
    return {
        "kind": "mill_circle", "moves": moves, "warnings": warnings,
        "levels": [round(float(z), 4) for z in levels], "passes": len(levels),
        "center": [round(cx, 4), round(cy, 4)], "diameter": round(dia, 4),
        "path_radius": round(path_r, 4), "cut_length": round(cut_length, 3),
        "boundaries": [[[round(x, 4), round(y, 4)] for x, y in tpv._circle_polygon(cx, cy, target_r, 72)]],
        "boundary_z": round(top, 4), "origin": _origin(ctx), "circle_descent": "levels",
    }


def _circle_helix(params: dict[str, Any], passes_cfg: dict[str, Any], tool: dict[str, Any],
                  ctx: dict[str, float], setup: Any, heights: dict[str, float], cx: float, cy: float,
                  dia: float, target_r: float, path_r: float, top: float, bottom: float,
                  mode: str, cw: bool, tool_radius: float) -> dict[str, Any]:
    """Circular com descida helicoidal (furo ou pino), em arcos G2/G3."""
    clearance, retract, feed_z = heights["clearance"], heights["retract"], heights["feed"]
    if top - bottom <= _tol.EPS:
        raise ToolpathError("A altura do topo precisa ficar acima do fundo do Circular.")
    pitch = float(passes_cfg.get("bore_pitch", 1.0) or 1.0)
    if str(passes_cfg.get("bore_pitch_mode", "pitch") or "pitch") == "angle":
        ang = float(passes_cfg.get("bore_ramp_angle", 3.0) or 3.0)
        if not (0.0 < ang < 89.0):
            raise ToolpathError("O ângulo da rampa do Circular precisa estar entre 0 e 89°.")
        pitch = 2.0 * math.pi * path_r * math.tan(math.radians(ang))
    if pitch <= 0.0:
        raise ToolpathError("O passo helicoidal do Circular precisa ser maior que zero.")
    pitch = max(_tol.LINEAR, pitch)
    depth = top - bottom
    turns = max(0.25, depth / pitch)
    ccw = not cw
    moves: list[dict[str, Any]] = []
    sx, sy = cx + path_r, cy
    # Pino: entra por fora; furo: o início já fica dentro do furo.
    tpv._add_rapid(moves, sx, sy, clearance)
    tpv._add_rapid(moves, sx, sy, retract)
    if retract > feed_z + _tol.EPS:
        tpv._add_move(moves, "plunge", sx, sy, feed_z)
    if feed_z > top + _tol.EPS:
        tpv._add_move(moves, "plunge", sx, sy, top)
    ex, ey, _ez, cut_length, _na = _append_helix_arcs(moves, cx, cy, path_r, 0.0, top, bottom, turns, ccw=ccw)
    if bool(passes_cfg.get("bore_bottom_pass", True)):
        end_ang = math.atan2(ey - cy, ex - cx)
        ex, ey, _bz, blen, _nb = _append_helix_arcs(moves, cx, cy, path_r, end_ang, bottom, bottom, 1.0, ccw=ccw)
        cut_length += blen
    # Saída sem arrastar na parede: furo vai ao centro; pino se afasta radialmente.
    if mode == "boss":
        ux, uy = (ex - cx) / path_r, (ey - cy) / path_r
        ox, oy = ex + ux * tool_radius, ey + uy * tool_radius
    else:
        ox, oy = cx, cy
    tpv._add_move(moves, "lead_out", ox, oy, bottom)
    cut_length += math.hypot(ox - ex, oy - ey)
    tpv._add_move(moves, "retract", ox, oy, retract)
    tpv._add_rapid(moves, ox, oy, clearance)
    tpv._audit_rapids(moves, retract, clearance)
    summary = op.computed_summary(params, tool, ctx, setup=setup)
    return {
        "kind": "mill_circle", "moves": moves, "warnings": list(summary.get("warnings", [])),
        "levels": [round(bottom, 4)], "passes": 1,
        "center": [round(cx, 4), round(cy, 4)], "diameter": round(dia, 4),
        "path_radius": round(path_r, 4), "cut_length": round(cut_length, 3),
        "boundaries": [[[round(x, 4), round(y, 4)] for x, y in tpv._circle_polygon(cx, cy, target_r, 72)]],
        "boundary_z": round(top, 4), "origin": _origin(ctx), "circle_descent": "helix",
        "helix_pitch": round(pitch, 4), "helix_turns": round(turns, 4),
    }


def generate_thread_toolpath(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    doc, setup, tool, params, ctx = tpv._prepare_operation(operation, doc)
    heights = op.resolved_heights(params, ctx, setup)
    clearance, retract, feed_z = heights["clearance"], heights["retract"], heights["feed"]
    tool_radius = float(tool.get("diameter", 0.0)) / 2.0
    if tool_radius <= 0.0:
        raise ToolpathError("A ferramenta selecionada tem diâmetro zero.")
    passes_cfg = params.get("passes", {})
    mode = str(passes_cfg.get("thread_mode", "internal") or "internal")
    diam_param = float(passes_cfg.get("thread_diameter", 0.0) or 0.0)
    pitch = float(passes_cfg.get("thread_pitch", 1.5) or 1.5)
    starts = max(1, int(passes_cfg.get("thread_starts", 1) or 1))
    if pitch <= 0.0:
        raise ToolpathError("O passo da rosca precisa ser maior que zero.")
    cx, cy, dia = _target_circle(operation, doc, ctx, heights, diam_param)
    if dia <= 0.0:
        raise ToolpathError("O diâmetro da rosca precisa ser maior que zero.")
    target_r = dia / 2.0
    if mode == "external":
        path_r = target_r + tool_radius
    else:
        path_r = target_r - tool_radius
        if path_r <= _tol.EPS:
            raise ToolpathError(
                f"A ferramenta Ø{2 * tool_radius:.2f} mm é grande demais para roscar Ø{dia:.2f} mm."
            )
    top = float(heights["top"])
    bottom = float(heights["bottom"])
    if top - bottom <= _tol.EPS:
        raise ToolpathError("A altura do topo precisa ficar acima do fundo para roscar.")
    depth = top - bottom
    turns = max(1.0 / 36.0, depth / pitch)
    segments_per_turn = 36
    total_segs = max(8, int(math.ceil(turns * segments_per_turn)))
    moves: list[dict[str, Any]] = []
    cut_length = 0.0
    for start_i in range(starts):
        angle0 = 2.0 * math.pi * start_i / starts
        sx = cx + path_r * math.cos(angle0)
        sy = cy + path_r * math.sin(angle0)
        tpv._add_rapid(moves, sx, sy, clearance)
        tpv._add_rapid(moves, sx, sy, retract)
        if retract > feed_z + _tol.EPS:
            tpv._add_move(moves, "plunge", sx, sy, feed_z)
        z_start = top
        tpv._add_move(moves, "plunge", sx, sy, z_start)
        # P6: rosca por arcos helicoidais G2/G3 (I/J no centro), não mais em G1.
        _ex, _ey, _ez, arc_len, _na = _append_helix_arcs(
            moves, cx, cy, path_r, angle0, z_start, bottom, turns, ccw=True
        )
        cut_length += arc_len
        tpv._add_move(moves, "retract", _ex, _ey, retract)
    last = moves[-1]
    tpv._add_rapid(moves, last["x"], last["y"], clearance)
    tpv._audit_rapids(moves, retract, clearance)
    summary = op.computed_summary(params, tool, ctx, setup=setup, kind="mill_thread")
    warnings = list(summary.get("warnings", []))
    if str(tool.get("type", "")) not in ("thread_mill", "tap", "flat_end_mill", "ball_end_mill"):
        warnings.append("Ferramenta não é específica para rosca; verifique o perfil da rosca.")
    return {
        "kind": "mill_thread", "moves": moves, "warnings": warnings,
        "levels": [round(bottom, 4)], "passes": starts, "thread_pitch": round(pitch, 4),
        "thread_diameter": round(dia, 4), "thread_starts": starts,
        "center": [round(cx, 4), round(cy, 4)],
        "cut_length": round(cut_length, 3), "origin": _origin(ctx),
        "boundaries": [[[round(x, 4), round(y, 4)] for x, y in tpv._circle_polygon(cx, cy, target_r, 72)]],
        "boundary_z": round(top, 4),
    }


def _curve_chains(operation: Any, doc: Any, ctx: dict[str, float]) -> list[tuple[list[tuple[float, float, float]], bool]]:
    refs = _refs(operation)
    if not refs:
        raise ToolpathError("Selecione arestas, sketch ou face com curvas na aba Geometria.")
    origin_x, origin_y, origin_z = (float(ctx.get(k, 0.0)) for k in ("origin_x", "origin_y", "origin_z"))
    edge_items: list[tuple[str, Any]] = []
    for ref in refs:
        obj_name, sub = str(ref[0]), str(ref[1])
        obj = doc.getObject(obj_name) if hasattr(doc, "getObject") else None
        if obj is None:
            raise ToolpathError(f"Referência perdida: {obj_name}.")
        shape = getattr(obj, "Shape", None)
        if shape is None:
            raise ToolpathError(f"O objeto '{getattr(obj, 'Label', obj_name)}' não tem geometria.")
        if str(getattr(obj, "TypeId", "")).startswith("Sketcher::") or sub in ("Sketch", ""):
            edges = list(getattr(shape, "Edges", []) or [])
            for idx, edge in enumerate(edges, start=1):
                edge_items.append((f"sketch:{obj_name}:Edge{idx}", edge))
            continue
        if sub.startswith("Edge"):
            try:
                edge_items.append((sub, shape.getElement(sub)))
            except Exception as exc:
                raise ToolpathError(f"A aresta {obj_name}:{sub} não existe mais.") from exc
            continue
        if sub.startswith("Face"):
            try:
                face = shape.getElement(sub)
                wires = list(getattr(face, "Wires", []) or [])
            except Exception as exc:
                raise ToolpathError(f"A face {obj_name}:{sub} não existe mais.") from exc
            for wi, wire in enumerate(wires[:1]):
                for ei, edge in enumerate(getattr(wire, "Edges", []) or []):
                    edge_items.append((f"{sub}:w{wi}:e{ei}", edge))
            continue
        # objeto com forma sem subelemento: todas as arestas
        for ei, edge in enumerate(getattr(shape, "Edges", []) or [], start=1):
            edge_items.append((f"Edge{ei}", edge))
    if not edge_items:
        raise ToolpathError("Nenhuma aresta selecionada para Trace/Engrave.")
    chains = tpv._edges_to_chains(edge_items)
    out: list[tuple[list[tuple[float, float, float]], bool]] = []
    for poly, closed, _used in chains:
        pts = [coord.to_wcs_xyz(p[0], p[1], p[2], ctx) for p in poly]
        if len(pts) >= 2:
            out.append((pts, closed))
    if not out:
        raise ToolpathError("As curvas selecionadas não têm pontos válidos.")
    return out


def _tess_triangles(shape: Any, cache: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    if shape is None:
        return []
    key = "tris"
    if cache is not None and key in cache:
        return cache[key]
    # Tesselação por face: cada triângulo guarda a face de origem para a normal
    # exata da superfície (a da malha sai "em degraus" em superfícies curvas).
    groups: list[tuple[int, list, list]] = []
    faces = list(getattr(shape, "Faces", []) or [])
    try:
        if faces:
            for fi, face in enumerate(faces):
                fv, ff = face.tessellate(0.5)
                groups.append((fi, fv, ff))
        else:
            fv, ff = shape.tessellate(0.5)
            groups.append((-1, fv, ff))
    except Exception:
        try:
            fv, ff = shape.tessellate(0.5)
            groups = [(-1, fv, ff)]
        except Exception:
            return []
    try:
        com = shape.CenterOfMass
        com_xyz = (float(com.x), float(com.y), float(com.z))
    except Exception:
        com_xyz = (0.0, 0.0, 0.0)
    tris: list[dict[str, Any]] = []
    for face_idx, verts, facets in groups:
        pts = [(float(v.x), float(v.y), float(v.z)) for v in verts]
        for facet in facets:
            if len(facet) < 3:
                continue
            for k in range(1, len(facet) - 1):
                a, b, c = pts[facet[0]], pts[facet[k]], pts[facet[k + 1]]
                ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
                vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
                nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
                nl = math.sqrt(nx * nx + ny * ny + nz * nz)
                if nl <= 1e-14:
                    continue
                nx, ny, nz = nx / nl, ny / nl, nz / nl
                cx, cy, cz = (a[0] + b[0] + c[0]) / 3.0, (a[1] + b[1] + c[1]) / 3.0, (a[2] + b[2] + c[2]) / 3.0
                if (cx - com_xyz[0]) * nx + (cy - com_xyz[1]) * ny + (cz - com_xyz[2]) * nz < 0.0:
                    nx, ny, nz = -nx, -ny, -nz
                tris.append({"a": a, "b": b, "c": c, "n": (nx, ny, nz),
                             "cent": (cx, cy, cz), "face": face_idx})
    if cache is not None:
        cache[key] = tris
    return tris


def _inside_tri_projection(p: tuple[float, float, float], a: tuple[float, float, float],
                           b: tuple[float, float, float], c: tuple[float, float, float],
                           n: tuple[float, float, float]) -> bool:
    drop = max(range(3), key=lambda k: abs(n[k]))
    axes = [k for k in range(3) if k != drop]
    ax, ay = axes
    p0, p1, p2 = (a[ax], a[ay]), (b[ax], b[ay]), (c[ax], c[ay])
    q = (p[ax], p[ay])
    den = (p1[1] - p2[1]) * (p0[0] - p2[0]) + (p2[0] - p1[0]) * (p0[1] - p2[1])
    if abs(den) <= 1e-14:
        return False
    w0 = ((p1[1] - p2[1]) * (q[0] - p2[0]) + (p2[0] - p1[0]) * (q[1] - p2[1])) / den
    w1 = ((p2[1] - p0[1]) * (q[0] - p2[0]) + (p0[0] - p2[0]) * (q[1] - p2[1])) / den
    w2 = 1.0 - w0 - w1
    return w0 >= -_tol.LINEAR and w1 >= -_tol.LINEAR and w2 >= -_tol.LINEAR


def _exact_face_normal(shape: Any, tri: dict[str, Any], point: tuple[float, float, float]
                       ) -> tuple[float, float, float]:
    """Normal exata da superfície da face de origem do triângulo (sentido da malha)."""
    approx = tri["n"]
    fi = int(tri.get("face", -1))
    if fi < 0:
        return approx
    try:
        import FreeCAD as App
        face = shape.Faces[fi]
        u, v = face.Surface.parameter(App.Vector(*point))
        nv = face.normalAt(u, v)
        n = (float(nv.x), float(nv.y), float(nv.z))
        ln = math.sqrt(n[0] ** 2 + n[1] ** 2 + n[2] ** 2)
        if ln <= 1e-12:
            return approx
        n = (n[0] / ln, n[1] / ln, n[2] / ln)
        if n[0] * approx[0] + n[1] * approx[1] + n[2] * approx[2] < 0.0:
            n = (-n[0], -n[1], -n[2])
        # Proteção: se a projeção caiu longe (parâmetro fora da face), fica a da malha.
        if n[0] * approx[0] + n[1] * approx[1] + n[2] * approx[2] < 0.5:
            return approx
        return n
    except Exception:
        return approx


def _surface_normal_at(shape: Any, point: tuple[float, float, float],
                       cache: dict[str, Any] | None = None) -> tuple[float, float, float]:
    tris = _tess_triangles(shape, cache)
    if not tris:
        return (0.0, 0.0, 1.0)
    best = None
    for tri in tris:
        n = tri["n"]
        a = tri["a"]
        if not _inside_tri_projection(point, tri["a"], tri["b"], tri["c"], n):
            continue
        d = abs((point[0] - a[0]) * n[0] + (point[1] - a[1]) * n[1] + (point[2] - a[2]) * n[2])
        if best is None or d < best[0]:
            best = (d, n, tri)
    if best is None:
        # Fora da projeção de todas as faces: usa a mais próxima apenas se o
        # ponto estiver sobre/pouco acima da superfície; caso contrário, normal Z.
        near = None
        for tri in tris:
            c = tri["cent"]
            d2 = (point[0] - c[0]) ** 2 + (point[1] - c[1]) ** 2 + (point[2] - c[2]) ** 2
            if near is None or d2 < near[0]:
                n = tri["n"]
                a = tri["a"]
                dist = abs((point[0] - a[0]) * n[0] + (point[1] - a[1]) * n[1] + (point[2] - a[2]) * n[2])
                near = (d2, dist, n, tri)
        if near is not None and near[1] <= 0.75:
            return _exact_face_normal(shape, near[3], point)
        return (0.0, 0.0, 1.0)
    if best[0] > 0.75:
        return (0.0, 0.0, 1.0)
    return _exact_face_normal(shape, best[2], point)


def generate_trace_toolpath(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    doc, setup, tool, params, ctx = tpv._prepare_operation(operation, doc)
    heights = op.resolved_heights(params, ctx, setup)
    clearance, retract, feed_z = heights["clearance"], heights["retract"], heights["feed"]
    passes_cfg = params.get("passes", {})
    geom_cfg = params.get("geometry", {})
    offset_z = float(passes_cfg.get("trace_offset", 0.0) or 0.0)
    tolerance = float(passes_cfg.get("tolerance", 0.01) or 0.0)
    smoothing = int(passes_cfg.get("smoothing", 0) or 0)
    comp = str(geom_cfg.get("compensation", "off") or "off")
    chains = _curve_chains(operation, doc, ctx)
    tool_radius = float(tool.get("diameter", 0.0)) / 2.0
    if comp == "in_computer" and tool_radius > 0.0:
        comp_dist = tool_radius
    else:
        comp_dist = 0.0
    side = str(geom_cfg.get("side", "outside") or "outside")
    moves: list[dict[str, Any]] = []
    cut_length = 0.0
    min_z = None
    initialized = False
    model = getattr(setup, "Model", None)
    model_shape = getattr(model, "Shape", None) if model is not None else None
    origin_x, origin_y, origin_z = (float(ctx.get(k, 0.0)) for k in ("origin_x", "origin_y", "origin_z"))
    normal_cache: dict[str, Any] = {}
    surface_normal_offset = bool(model_shape is not None and abs(offset_z) > 1e-12)
    for pts, _closed in chains:
        if tolerance > 0.0 or smoothing > 0:
            flat = tpv._apply_smoothing([(p[0], p[1]) for p in pts], tolerance, smoothing, _closed)
            if tolerance > 0.0 and len(flat) < len(pts) and len(flat) >= 2:
                new_pts = []
                for qx, qy in flat:
                    j = min(range(len(pts)), key=lambda k: (pts[k][0] - qx) ** 2 + (pts[k][1] - qy) ** 2)
                    new_pts.append((qx, qy, pts[j][2]))
                pts = new_pts
        if abs(offset_z) > 1e-12:
            shifted = []
            for p in pts:
                if model_shape is not None:
                    n = _surface_normal_at(model_shape, coord.from_wcs_xyz(p[0], p[1], p[2], ctx),
                                           normal_cache)
                    shifted.append((p[0] + n[0] * offset_z, p[1] + n[1] * offset_z, p[2] + n[2] * offset_z))
                else:
                    shifted.append((p[0], p[1], p[2] + offset_z))
            pts = shifted
        if comp_dist > 0.0:
            pts = _offset_curve_xy(pts, comp_dist, side)
        sx, sy = pts[0][0], pts[0][1]
        if not initialized:
            tpv._add_rapid(moves, sx, sy, clearance)
            initialized = True
        tpv._add_rapid(moves, sx, sy, retract)
        if retract > feed_z + _tol.EPS:
            tpv._add_move(moves, "plunge", sx, sy, feed_z)
        tpv._add_move(moves, "plunge", sx, sy, pts[0][2])
        prev = pts[0]
        for p in pts[1:]:
            x, y, z = p[0], p[1], p[2]
            # nunca rápido abaixo da retração; corte em avanço
            tpv._add_move(moves, "cut", x, y, z)
            cut_length += math.dist(prev, (x, y, z))
            prev = (x, y, z)
            min_z = z if min_z is None else min(min_z, z)
        if _closed and math.dist(pts[0], prev) > _tol.POINT:
            x, y, z = pts[0][0], pts[0][1], pts[0][2]
            tpv._add_move(moves, "cut", x, y, z)
            cut_length += math.dist(prev, (x, y, z))
        tpv._add_move(moves, "retract", prev[0], prev[1], retract)
    if not moves:
        raise ToolpathError("Nenhum movimento de Trace foi gerado.")
    last = moves[-1]
    tpv._add_rapid(moves, last["x"], last["y"], clearance)
    tpv._audit_rapids(moves, retract, clearance)
    summary = op.computed_summary(params, tool, ctx, setup=setup)
    warnings = list(summary.get("warnings", []))
    flute = float(tool.get("flute_length", 0.0))
    depth = (max(0.0, heights["top"] - (min_z if min_z is not None else heights["top"])))
    if flute > 0.0 and depth > flute + _tol.EPS:
        warnings.append("A profundidade do Trace passa do comprimento de corte da ferramenta.")
    return {
        "kind": "mill_trace", "moves": moves, "warnings": warnings,
        "levels": [round(min_z, 4)] if min_z is not None else [],
        "passes": 1, "chains": len(chains), "cut_length": round(cut_length, 3),
        "origin": _origin(ctx), "compensation": comp,
        "compensation_active": comp in ("in_control", "wear"),
        "trace_offset": offset_z, "surface_normal_offset": surface_normal_offset,
    }


def generate_engrave_toolpath(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    doc, setup, tool, params, ctx = tpv._prepare_operation(operation, doc)
    heights = op.resolved_heights(params, ctx, setup)
    clearance, retract, feed_z = heights["clearance"], heights["retract"], heights["feed"]
    passes_cfg = params.get("passes", {})
    geom_cfg = params.get("geometry", {})
    tolerance = float(passes_cfg.get("tolerance", 0.01) or 0.0)
    smoothing = int(passes_cfg.get("smoothing", 0) or 0)
    comp = str(geom_cfg.get("compensation", "off") or "off")
    comp_dist = (float(tool.get("diameter", 0.0)) / 2.0) if comp == "in_computer" else 0.0
    side = str(geom_cfg.get("side", "outside") or "outside")
    depth_total = float(passes_cfg.get("engrave_depth", 0.2) or 0.2)
    n_passes = max(1, int(passes_cfg.get("engrave_passes", 1) or 1))
    width = float(passes_cfg.get("engrave_width", 0.0) or 0.0)
    warnings: list[str] = []
    if width > 0.0:
        try:
            tip = float(tool.get("tip_angle", 90.0) or 90.0)
        except Exception:
            tip = 90.0
        if tip > 1.0 and tip < 179.0:
            max_depth = (width / 2.0) / math.tan(math.radians(tip / 2.0))
            if depth_total > max_depth + _tol.EPS:
                warnings.append(
                    f"Profundidade de gravação {depth_total:.2f} mm limitada a {max_depth:.2f} mm para largura {width:.2f} mm."
                )
                depth_total = max_depth
    if depth_total <= 0.0:
        raise ToolpathError("A profundidade de gravação precisa ser maior que zero.")
    chains = _curve_chains(operation, doc, ctx)
    top = float(heights["top"])
    bottom = top - depth_total
    if n_passes > 1:
        levels = [top - depth_total * (i + 1) / n_passes for i in range(n_passes)]
    else:
        levels = [bottom]
    moves: list[dict[str, Any]] = []
    cut_length = 0.0
    initialized = False
    model = getattr(setup, "Model", None)
    model_shape = getattr(model, "Shape", None) if model is not None else None
    origin_x, origin_y, origin_z = (float(ctx.get(k, 0.0)) for k in ("origin_x", "origin_y", "origin_z"))
    normal_cache: dict[str, Any] = {}
    surface_normal_offset = bool(model_shape is not None)
    for pts, closed in chains:
        # projeta as curvas na altura de gravação; com modelo 3D desloca pela
        # normal da superfície em cada passada (topo plano: normal +Z, igual a Z).
        flat = [(p[0], p[1]) for p in pts]
        if closed and len(flat) > 2 and math.hypot(flat[0][0] - flat[-1][0], flat[0][1] - flat[-1][1]) < _tol.POINT:
            flat = flat[:-1]
        if tolerance > 0.0 or smoothing > 0:
            flat = tpv._apply_smoothing(flat, tolerance, smoothing, closed)
        if len(flat) < 2:
            continue
        mapped = []
        for qx, qy in flat:
            j = min(range(len(pts)), key=lambda k: (pts[k][0] - qx) ** 2 + (pts[k][1] - qy) ** 2)
            p = pts[j]
            n = (_surface_normal_at(model_shape, coord.from_wcs_xyz(p[0], p[1], p[2], ctx), normal_cache)
                 if model_shape is not None else (0.0, 0.0, 1.0))
            mapped.append((qx, qy, p[2], n))
        for li, z_level in enumerate(levels):
            depth_here = max(0.0, top - float(z_level))
            pass_pts = []
            for qx, qy, pz, n in mapped:
                if model_shape is not None:
                    pass_pts.append((qx - n[0] * depth_here, qy - n[1] * depth_here, pz - n[2] * depth_here))
                else:
                    pass_pts.append((qx, qy, max(-100000.0, pz - depth_here)))
            if comp_dist > 0.0:
                pass_pts = _offset_curve_xy(pass_pts, comp_dist, side)
            sx, sy, sz = pass_pts[0]
            if not initialized:
                tpv._add_rapid(moves, sx, sy, clearance)
                initialized = True
            tpv._add_rapid(moves, sx, sy, retract)
            if retract > feed_z + _tol.EPS:
                tpv._add_move(moves, "plunge", sx, sy, feed_z)
            if feed_z > sz + _tol.EPS or retract > sz + _tol.EPS:
                tpv._add_move(moves, "plunge", sx, sy, sz)
            prev = pass_pts[0]
            for q in pass_pts[1:]:
                tpv._add_move(moves, "cut", q[0], q[1], q[2])
                cut_length += math.hypot(q[0] - prev[0], q[1] - prev[1])
                prev = q
            if closed and math.hypot(pass_pts[0][0] - prev[0], pass_pts[0][1] - prev[1]) > _tol.POINT:
                tpv._add_move(moves, "cut", pass_pts[0][0], pass_pts[0][1], pass_pts[0][2])
                cut_length += math.hypot(pass_pts[0][0] - prev[0], pass_pts[0][1] - prev[1])
            tpv._add_move(moves, "retract", prev[0], prev[1], retract)
    if not moves:
        raise ToolpathError("Nenhum movimento de Engrave foi gerado.")
    last = moves[-1]
    tpv._add_rapid(moves, last["x"], last["y"], clearance)
    tpv._audit_rapids(moves, retract, clearance)
    summary = op.computed_summary(params, tool, ctx, setup=setup)
    warnings = list(summary.get("warnings", [])) + warnings
    if str(tool.get("type", "")) not in ("chamfer_mill", "ball_end_mill", "flat_end_mill"):
        warnings.append("Engrave foi gerado com ferramenta que não é fresa em V/chanfro.")
    return {
        "kind": "mill_engrave", "moves": moves, "warnings": warnings,
        "levels": [round(float(z), 4) for z in levels], "passes": len(levels),
        "chains": len(chains), "cut_length": round(cut_length, 3),
        "origin": _origin(ctx), "compensation": comp,
        "compensation_active": comp in ("in_control", "wear"),
        "surface_normal_offset": surface_normal_offset,
    }


def _generate_adaptive_offsets(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    doc, setup, tool, params, ctx = tpv._prepare_operation(operation, doc)
    heights = op.resolved_heights(params, ctx, setup)
    clearance, retract, feed_z = heights["clearance"], heights["retract"], heights["feed"]
    regions, geom_warnings = tpv._pocket_geometry(operation, doc, params, ctx, heights)
    tool_radius = float(tool.get("diameter", 0.0)) / 2.0
    tool_dia = 2.0 * tool_radius
    if tool_radius <= 0.0:
        raise ToolpathError("A ferramenta selecionada tem diâmetro zero.")
    passes_cfg = params.get("passes", {})
    load_pct = float(passes_cfg.get("adaptive_load", 40.0) or 40.0)
    if not (1.0 <= load_pct <= 90.0):
        raise ToolpathError("A carga radial do Adaptive precisa estar entre 1% e 90% do diâmetro.")
    finish_depth = float(passes_cfg.get("finish_depth", 0.0) or 0.0)
    finish_z_passes = int(passes_cfg.get("finish_depth_passes", 0) or 0)
    flat_detection = bool(passes_cfg.get("flat_area_detection", False))
    rest_machining = bool(passes_cfg.get("rest_machining", False))
    rest_tool_dia = float(passes_cfg.get("rest_tool_diameter", 0.0) or 0.0)
    min_cut_radius = max(0.0, float(passes_cfg.get("adaptive_min_radius", 0.0) or 0.0))
    rest_extra = 0
    spacing = max(0.2, tool_dia * load_pct / 100.0)
    stock_radial = float(passes_cfg.get("stock_to_leave_radial", 0.0) or 0.0)
    stock_axial = float(passes_cfg.get("stock_to_leave_axial", 0.0) or 0.0)
    clearance_margin = tool_radius + stock_radial
    multiple = bool(passes_cfg.get("multiple_depths", True))
    max_stepdown = float(passes_cfg.get("max_stepdown", 0.0) or 0.0)
    direction = str(params.get("geometry", {}).get("direction", "climb"))
    linking = params.get("linking", {})
    ramp_type = str(linking.get("ramp_type", "none") or "none")
    ramp_angle = float(linking.get("ramp_angle", 3.0) or 3.0)
    ramp_length = float(linking.get("ramp_length", 5.0) or 5.0)
    warnings = list(geom_warnings)
    try:
        _geo = operation.Proxy.get_geometry(operation)
    except Exception:
        _geo = {}
    regions = tpv.apply_stock_boundary(doc, _geo if isinstance(_geo, dict) else {}, ctx, regions,
                                       tool_radius + stock_radial, warnings)
    moves: list[dict[str, Any]] = []
    cut_length = 0.0
    initialized = False
    last_x = last_y = last_z = 0.0
    total_loops = 0
    total_islands = 0
    all_levels: list[float] = []
    boundaries: list[list[list[float]]] = []

    def emit_loop(loop: list[tuple[float, float]], z: float, z_from: float, use_ramp: bool,
                  closed: bool = True) -> None:
        nonlocal cut_length, initialized, last_x, last_y, last_z, last_closed
        start = loop[0]
        if not initialized:
            tpv._add_rapid(moves, start[0], start[1], clearance)
            initialized = True
        # Trechos abertos do Rest ficam em cantos distintos: sempre sobe entre eles.
        can_link = closed and last_closed and last_z != 0.0 and abs(last_z - z) < _tol.EPS
        if not can_link and last_z != 0.0 and last_z < retract - _tol.EPS:
            tpv._add_move(moves, "retract", last_x, last_y, retract)
            last_z = retract
        if can_link:
            tpv._add_move(moves, "link", start[0], start[1], z)
        else:
            tpv._add_rapid(moves, start[0], start[1], retract)
            if retract > z_from + _tol.EPS:
                tpv._add_move(moves, "plunge", start[0], start[1], z_from)
        if use_ramp:
            ex, ey, _px, _py, ln, _ed = tpv._append_path_ramp(
                moves, loop, closed, z_from, z, ramp_type, ramp_angle, ramp_length, tool_radius
            )
            cut_length += ln
        else:
            if z_from > z + _tol.EPS and not can_link:
                tpv._add_move(moves, "plunge", start[0], start[1], z)
            ex, ey, _px, _py, ln, _ed = tpv._append_flat_loop(moves, loop, closed, z, 0.0)
            cut_length += ln
        last_x, last_y, last_z = ex, ey, z
        last_closed = closed

    last_closed = True
    tolerance = float(passes_cfg.get("tolerance", 0.01) or 0.0)
    smoothing = int(passes_cfg.get("smoothing", 0) or 0)
    for region_index, region in enumerate(regions):
        tpv.report_progress(18 + int(45 * region_index / max(1, len(regions))),
                            f"Calculando desbaste Adaptive {region_index + 1}/{len(regions)}…")
        prefix = f"Unidade {region_index + 1}" if len(regions) > 1 else "Cavidade"
        boundary = tpv._apply_smoothing(list(region["boundary"]), tolerance, smoothing, True)
        islands = [tpv._apply_smoothing(list(isl), tolerance, smoothing, True) for isl in region.get("islands", [])]
        total_islands += len(islands)
        boundaries.append([[round(x, 4), round(y, 4)] for x, y in boundary])
        for isl in islands:
            boundaries.append([[round(x, 4), round(y, 4)] for x, y in isl])
        floor_z = float(region.get("floor_z")) if region.get("floor_z") is not None else float(heights["bottom"])
        top = float(heights["top"])
        if top <= floor_z + _tol.EPS:
            top = max(float(ctx.get("model_top", 0.0)), floor_z + _tol.POINT)
        if top <= floor_z + _tol.EPS:
            raise ToolpathError(f"{prefix}: a altura do topo precisa ficar acima do fundo da cavidade.")
        try:
            inner = tpv.offset_contour(boundary, -clearance_margin)
        except ToolpathError as exc:
            raise ToolpathError(f"{prefix}: a ferramenta não cabe na cavidade selecionada.") from exc
        expanded_islands = []
        for island in islands:
            try:
                exp = tpv.offset_contour(island, clearance_margin)
            except ToolpathError as exc:
                raise ToolpathError(f"{prefix}: a ferramenta não cabe ao redor da ilha.") from exc
            gap = tpv._polygon_edge_distance(boundary, island)
            if gap < 2.0 * clearance_margin - 1e-3:
                raise ToolpathError(f"{prefix}: espaço insuficiente entre parede e ilha para a ferramenta.")
            expanded_islands.append(exp)

        def loop_clear(loop: list[tuple[float, float]]) -> bool:
            for island, expanded in zip(islands, expanded_islands):
                if tpv._polyline_edge_distance(loop, True, expanded) < _tol.LINEAR:
                    return False
                if any(tpv._point_in_polygon(p, expanded) for p in loop):
                    return False
                if tpv._polyline_edge_distance(loop, True, island) < clearance_margin - _tol.LINEAR:
                    return False
            return True

        loops: list[list[tuple[float, float]]] = []
        distance = clearance_margin
        guard = 0
        while guard < 1000:
            guard += 1
            if guard % 12 == 0:
                tpv.report_progress(25 + min(30, guard // 4), "Calculando passes Adaptive (offsets)…")
            try:
                loop = tpv.offset_contour(boundary, -distance)
            except ToolpathError:
                break
            if abs(tpv._signed_area(loop)) <= 1e-8:
                break
            if tpv._polyline_edge_distance(loop, True, boundary) >= clearance_margin - 1e-3 and loop_clear(loop):
                loops.append(loop)
            distance += spacing
        if not loops:
            raise ToolpathError(f"{prefix}: nenhum laço Adaptive seguro foi encontrado.")
        if min_cut_radius > _tol.EPS:
            def _loop_mean_radius(lp: list[tuple[float, float]]) -> float:
                area = abs(tpv._signed_area(lp))
                per = sum(math.hypot(lp[(k + 1) % len(lp)][0] - lp[k][0], lp[(k + 1) % len(lp)][1] - lp[k][1])
                          for k in range(len(lp)))
                return (2.0 * area / per) if per > _tol.EPS else 0.0
            kept = [lp for lp in loops if _loop_mean_radius(lp) >= min_cut_radius - _tol.EPS]
            if kept:
                loops = kept
        closed_flags = [True] * len(loops)
        if rest_machining and rest_tool_dia > 2.0 * tool_radius + _tol.POINT:
            # Rest 2D real: só a sobra da ferramenta anterior (booleana de áreas).
            from .toolpath.rest2d import rest_chains
            try:
                rest = rest_chains(boundary, islands, tool_radius, rest_tool_dia / 2.0,
                                   clearance_margin, spacing)
            except Exception as exc:  # pragma: no cover - OCC instável
                rest = None
                warnings.append(f"{prefix}: Rest 2D falhou ({exc}); usinando a área inteira.")
            if rest is not None:
                if not rest["chains"]:
                    warnings.append(f"{prefix}: sem sobra da ferramenta Ø{rest_tool_dia:.2f} — nada a usinar.")
                    continue
                loops = [pts for pts, _c in rest["chains"]]
                closed_flags = [c for _p, c in rest["chains"]]
                rest_extra += len(loops)
        for idx in range(len(loops)):
            if not closed_flags[idx]:
                continue
            cw = direction == "conventional"
            loops[idx] = tpv._orient_closed(loops[idx], cw)
        target_bottom = tpv._effective_bottom(top, floor_z, stock_axial, "operação")
        levels = tpv._depth_levels(top, target_bottom, multiple, max_stepdown, finish_depth, finish_z_passes)
        if flat_detection:
            extra_z = tpv._detect_flat_z_levels(operation, ctx, top, target_bottom)
            levels = sorted({round(float(z), 4) for z in list(levels) + extra_z}, reverse=True)
        all_levels.extend(levels)
        for li, z in enumerate(levels):
            z_from = feed_z if li == 0 else z
            # mantém ligação contínua entre laços no mesmo nível (carga constante)
            first_loop = True
            for loop, is_closed in zip(loops, closed_flags):
                use_ramp = ramp_type != "none" and first_loop and is_closed
                emit_loop(loop, z, feed_z if li == 0 and first_loop else z_from, use_ramp, is_closed)
                total_loops += 1
                first_loop = False
                z_from = z
    tpv.report_progress(84, "Emitindo movimentos Adaptive…")
    if not initialized:
        raise ToolpathError("Nenhum percurso Adaptive foi gerado.")
    if last_z < retract - _tol.EPS:
        tpv._add_move(moves, "retract", last_x, last_y, retract)
    tpv._add_rapid(moves, last_x, last_y, clearance)
    tpv._audit_rapids(moves, retract, clearance)
    summary = op.computed_summary(params, tool, ctx, setup=setup)
    warnings = list(summary.get("warnings", [])) + warnings
    unique_levels = sorted({round(float(z), 4) for z in all_levels}, reverse=True)
    return {
        "kind": "mill_adaptive", "moves": moves, "warnings": warnings,
        "levels": unique_levels, "passes": len(unique_levels), "loops": total_loops,
        "cavities": len(regions), "islands": total_islands, "adaptive_spacing": round(spacing, 4),
        "cut_length": round(cut_length, 3), "boundaries": boundaries,
        "boundary_z": round(float(heights["top"]), 4), "origin": _origin(ctx),
        "rest_passes": rest_extra, "adaptive_min_radius": min_cut_radius,
        "flat_detection": flat_detection,
    }

def _area_emit_level(
    moves: list[dict[str, Any]],
    result: dict[str, Any],
    z: float,
    z_from: float,
    *,
    retract: float,
    ramp_type: str,
    ramp_angle: float,
    ramp_length: float,
    helix_radius: float,
    feed_z: float,
) -> tuple[float, float, float, dict[str, int], float]:
    """Converte um resultado do area.Adaptive2d em movimentos neutros num nível Z."""
    stats = {"loops": 0, "links": 0}
    cut_len = 0.0
    paths = result.get("paths") or []
    # ponto inicial: primeiro ponto de corte, senão StartPoint/HelixCenterPoint
    start = None
    for pth in paths:
        if pth.get("kind") == "cut" and pth.get("points"):
            start = pth["points"][0]
            break
    if start is None:
        st = result.get("start") or result.get("helix_center")
        if not st:
            raise ToolpathError("area.Adaptive2d não devolveu ponto inicial.")
        start = (float(st[0]), float(st[1]))
    sx, sy = float(start[0]), float(start[1])
    end_x, end_y, end_z = sx, sy, retract
    # Estado corrente do movimento
    if moves:
        cur_x, cur_y, cur_z = float(moves[-1]["x"]), float(moves[-1]["y"]), float(moves[-1]["z"])
    else:
        cur_x, cur_y, cur_z = sx, sy, retract
    # 1) Posicionamento/entrada no nível
    if not moves:
        tpv._add_rapid(moves, sx, sy, retract)
    else:
        if cur_z < retract - _tol.EPS:
            tpv._add_move(moves, "retract", cur_x, cur_y, retract)
        tpv._add_rapid(moves, sx, sy, retract)
    cur_x, cur_y, cur_z = sx, sy, retract
    # 2) Entrada: rampa helicoidal/linear no ponto seguro ou mergulho
    center = result.get("helix_center") or result.get("start") or (sx, sy)
    hx, hy = float(center[0]), float(center[1])
    # se a hélice ficar fora do contorno inicial, usa o ponto de início
    if math.hypot(hx - sx, hy - sy) > max(helix_radius * 4.0, 10.0):
        hx, hy = sx, sy
    drop = max(0.0, cur_z - z)
    if ramp_type != "none" and drop > _tol.EPS and helix_radius > _tol.POINT:
        # Hélice de 1,5 volta em torno do centro seguro, descendo do plano de
        # retração até z (o rápido fica sempre na altura de retração).
        tpv._add_rapid(moves, hx + helix_radius, hy, cur_z)
        cur_x, cur_y = hx + helix_radius, hy
        # Número de voltas pelo ângulo da rampa (descida por volta = 2πr·tan α).
        turns = 1.5
        if 0.1 <= ramp_angle < 89.0:
            per_turn = 2.0 * math.pi * helix_radius * math.tan(math.radians(ramp_angle))
            if per_turn > _tol.EPS:
                turns = max(0.5, min(60.0, drop / per_turn))
        steps = max(12, int(24 * turns))
        prev_x, prev_y, prev_z = cur_x, cur_y, cur_z
        for i in range(1, steps + 1):
            frac = i / steps
            ang = 2.0 * math.pi * turns * frac
            px = hx + helix_radius * math.cos(ang)
            py = hy + helix_radius * math.sin(ang)
            pz = cur_z + (z - cur_z) * frac
            moves.append(tpv._mv("ramp", px, py, pz))
            cut_len += math.hypot(px - prev_x, py - prev_y)
            prev_x, prev_y, prev_z = px, py, pz
        cur_x, cur_y, cur_z = prev_x, prev_y, prev_z
    elif cur_z > z + _tol.EPS:
        tpv._add_move(moves, "plunge", cur_x, cur_y, z)
        cur_z = z
    # 3) Segmentos devolvidos pelo Adaptive2d, na ordem
    for pth in paths:
        kind = str(pth.get("kind", "cut"))
        pts = pth.get("points") or []
        if kind == "cut":
            stats["loops"] += 1
            for idx, (qx, qy) in enumerate(pts):
                qx, qy = float(qx), float(qy)
                if idx == 0 and (abs(cur_z - z) > _tol.EPS or abs(cur_x - qx) > 1e-5 or abs(cur_y - qy) > 1e-5):
                    if cur_z > z + _tol.EPS:
                        # se estamos na altura de retração, desce em avanço; se em altura maior, mergulha
                        tpv._add_move(moves, "plunge", cur_x, cur_y, z) if abs(cur_x - qx) < _tol.LINEAR and abs(cur_y - qy) < _tol.LINEAR else None
                        if not (abs(cur_x - qx) < _tol.LINEAR and abs(cur_y - qy) < _tol.LINEAR):
                            if cur_z >= retract - _tol.POINT:
                                tpv._add_rapid(moves, qx, qy, retract)
                            else:
                                tpv._add_guarded_link(moves, qx, qy, cur_z)
                            tpv._add_move(moves, "plunge", qx, qy, z)
                    else:
                        tpv._add_move(moves, "plunge", qx, qy, z)
                    cur_x, cur_y, cur_z = qx, qy, z
                cut_len += math.hypot(qx - cur_x, qy - cur_y)
                tpv._add_move(moves, "cut", qx, qy, z)
                cur_x, cur_y, cur_z = qx, qy, z
        elif kind == "link_clear":
            stats["links"] += 1
            if abs(cur_z - z) > _tol.EPS:
                if cur_z < retract - _tol.EPS:
                    tpv._add_move(moves, "retract", cur_x, cur_y, retract)
                tpv._add_rapid(moves, cur_x, cur_y, retract)
                cur_z = retract
            for qx, qy in pts:
                qx, qy = float(qx), float(qy)
                _lk = tpv._mv("link", qx, qy, z if abs(cur_z - z) < _tol.EPS else retract)
                _lk["guarded"] = True  # ligação interna do area.Adaptive2d
                moves.append(_lk)
                cur_x, cur_y = qx, qy
        elif kind == "link_not_clear":
            stats["links"] += 1
            if cur_z < retract - _tol.EPS:
                tpv._add_move(moves, "retract", cur_x, cur_y, retract)
            tpv._add_rapid(moves, cur_x, cur_y, retract)
            cur_z = retract
            for qx, qy in pts:
                qx, qy = float(qx), float(qy)
                tpv._add_rapid(moves, qx, qy, retract)
                cur_x, cur_y = qx, qy
    # 4) Retrai ao fim do nível (o próximo nível/região decide nova entrada)
    if cur_z < retract - _tol.EPS:
        tpv._add_move(moves, "retract", cur_x, cur_y, retract)
        cur_z = retract
    elif cur_z > z + _tol.EPS:
        tpv._add_move(moves, "retract", cur_x, cur_y, retract)
    end_x, end_y, end_z = cur_x, cur_y, cur_z
    return end_x, end_y, end_z, stats, cut_len


def _generate_adaptive_area(operation: Any, doc: Any, setup: Any, tool: Any,
                            params: dict[str, Any], ctx: dict[str, float],
                            heights: dict[str, float]) -> dict[str, Any]:
    from . import area_adaptive as aa
    clearance, retract, feed_z = heights["clearance"], heights["retract"], heights["feed"]
    regions, geom_warnings = tpv._pocket_geometry(operation, doc, params, ctx, heights)
    tool_radius = float(tool.get("diameter", 0.0)) / 2.0
    if tool_radius <= 0.0:
        raise ToolpathError("A ferramenta selecionada tem diâmetro zero.")
    passes_cfg = params.get("passes", {})
    load_pct = float(passes_cfg.get("adaptive_load", 40.0) or 40.0)
    spacing = max(0.2, 2.0 * tool_radius * load_pct / 100.0)
    stock_radial = float(passes_cfg.get("stock_to_leave_radial", 0.0) or 0.0)
    stock_axial = float(passes_cfg.get("stock_to_leave_axial", 0.0) or 0.0)
    multiple = bool(passes_cfg.get("multiple_depths", True))
    max_stepdown = float(passes_cfg.get("max_stepdown", 0.0) or 0.0)
    tolerance = max(0.001, float(passes_cfg.get("tolerance", 0.01) or 0.0))
    finish_depth = float(passes_cfg.get("finish_depth", 0.0) or 0.0)
    finish_z_passes = int(passes_cfg.get("finish_depth_passes", 0) or 0)
    flat_detection = bool(passes_cfg.get("flat_area_detection", False))
    linking = params.get("linking", {})
    ramp_type = str(linking.get("ramp_type", "none") or "none")
    ramp_angle = float(linking.get("ramp_angle", 3.0) or 3.0)
    ramp_length = float(linking.get("ramp_length", 5.0) or 5.0)
    helix_d = float(linking.get("helix_diameter", 6.0) or 6.0)
    warnings = list(geom_warnings)
    try:
        _geo = operation.Proxy.get_geometry(operation)
    except Exception:
        _geo = {}
    regions = tpv.apply_stock_boundary(doc, _geo if isinstance(_geo, dict) else {}, ctx, regions,
                                       tool_radius + stock_radial, warnings)
    moves: list[dict[str, Any]] = []
    all_levels: list[float] = []
    boundaries: list[list[list[float]]] = []
    total_loops = 0
    total_links = 0
    total_islands = 0
    cut_length = 0.0
    helix_radius = max(0.3, min(tool_radius * 0.5, helix_d / 2.0, spacing * 0.45))
    tolerance = float(passes_cfg.get("tolerance", 0.01) or 0.0)
    smoothing = int(passes_cfg.get("smoothing", 0) or 0)
    for region_index, region in enumerate(regions):
        tpv.report_progress(18 + int(40 * region_index / max(1, len(regions))),
                            f"Calculando Adaptive 2D (area) {region_index + 1}/{len(regions)}…")
        prefix = f"Unidade {region_index + 1}" if len(regions) > 1 else "Cavidade"
        boundary = tpv._apply_smoothing(list(region["boundary"]), tolerance, smoothing, True)
        islands = [tpv._apply_smoothing(list(isl), tolerance, smoothing, True) for isl in region.get("islands", [])]
        total_islands += len(islands)
        boundaries.append([[round(x, 4), round(y, 4)] for x, y in boundary])
        for isl in islands:
            boundaries.append([[round(x, 4), round(y, 4)] for x, y in isl])
        floor_z = float(region["floor_z"]) if region.get("floor_z") is not None else float(heights["bottom"])
        top = float(heights["top"])
        if top <= floor_z + _tol.EPS:
            top = max(float(ctx.get("model_top", 0.0)), floor_z + _tol.POINT)
        if top <= floor_z + _tol.EPS:
            raise ToolpathError(f"{prefix}: a altura do topo precisa ficar acima do fundo da cavidade.")
        tpv.report_progress(35, "Executando area.Adaptive2d…")
        try:
            res = aa.compute_adaptive_paths(
                boundary, islands,
                tool_diameter=2.0 * tool_radius,
                stepover_factor=max(0.01, min(0.95, load_pct / 100.0)),
                # Precisão interna do Adaptive2d: abaixo de ~0,05 o C++ fica 10–15×
                # mais lento sem mudar o percurso de desbaste de forma útil.
                tolerance=max(_adaptive_tol_floor(), tolerance),
                progress=lambda: tpv.report_progress(40, "Executando area.Adaptive2d…"),
                stock_to_leave=stock_radial,
                helix_diameter=helix_d,
                helix_min_diameter=max(0.5, helix_d * 0.1),
                keep_tool_down_ratio=3.0,
            )
        except aa.AreaExecutionError as exc:
            raise ToolpathError(f"{prefix}: {exc}") from exc
        target_bottom = tpv._effective_bottom(top, floor_z, stock_axial, "operação")
        levels = tpv._depth_levels(top, target_bottom, multiple, max_stepdown, finish_depth, finish_z_passes)
        if flat_detection:
            extra_z = tpv._detect_flat_z_levels(operation, ctx, top, target_bottom)
            levels = sorted({round(float(z), 4) for z in list(levels) + extra_z}, reverse=True)
        all_levels.extend(levels)
        results = [r for r in res.get("results", []) if r.get("paths")]
        if not results:
            raise ToolpathError(f"{prefix}: area.Adaptive2d não gerou percursos.")
        for li, z in enumerate(levels):
            tpv.report_progress(70 + int(18 * (li + 1) / max(1, len(levels))),
                                f"Emitindo nível {li + 1}/{len(levels)}…")
            z_from = feed_z if li == 0 else levels[li - 1]
            for ri, result in enumerate(results):
                _ex, _ey, _ez, stats, ln = _area_emit_level(
                    moves, result, float(z), float(z_from),
                    retract=float(retract), ramp_type=ramp_type, ramp_angle=ramp_angle,
                    ramp_length=ramp_length, helix_radius=helix_radius, feed_z=feed_z,
                )
                total_loops += stats["loops"]
                total_links += stats["links"]
                cut_length += ln
    if not moves:
        raise ToolpathError("Nenhum percurso Adaptive foi gerado pelo area.Adaptive2d.")
    last = moves[-1]
    tpv._add_rapid(moves, last["x"], last["y"], clearance)
    tpv._audit_rapids(moves, retract, clearance)
    summary = op.computed_summary(params, tool, ctx, setup=setup)
    warnings = list(summary.get("warnings", [])) + warnings
    unique_levels = sorted({round(float(z), 4) for z in all_levels}, reverse=True)
    return {
        "kind": "mill_adaptive", "moves": moves, "warnings": warnings,
        "levels": unique_levels, "passes": len(unique_levels), "loops": max(1, total_loops),
        "links": total_links, "cavities": len(regions), "islands": total_islands,
        "adaptive_spacing": round(spacing, 4), "cut_length": round(cut_length, 3),
        "boundaries": boundaries, "boundary_z": round(float(heights["top"]), 4),
        "origin": _origin(ctx), "adaptive_backend": "area",
        "rest_passes": 0, "flat_detection": flat_detection,
    }


def generate_adaptive_toolpath(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    """Adaptive 2D: usa area.Adaptive2d do FreeCAD quando disponível."""
    doc, setup, tool, params, ctx = tpv._prepare_operation(operation, doc)
    # Desbaste Adaptive usa concordante (climb) fixo; não alternar sentido.
    if isinstance(params.get("geometry"), dict):
        params["geometry"]["direction"] = "climb"
    heights = op.resolved_heights(params, ctx, setup)
    from . import area_adaptive as aa
    passes_cfg = params.get("passes", {})
    tool_dia = float(tool.get("diameter", 0.0) or 0.0)
    need_offsets = (
        float(passes_cfg.get("adaptive_min_radius", 0.0) or 0.0) > _tol.EPS
        or (bool(passes_cfg.get("rest_machining", False))
            and float(passes_cfg.get("rest_tool_diameter", 0.0) or 0.0) > tool_dia + _tol.POINT)
    )
    tpv.report_progress(12, "Preparando desbaste Adaptive…")
    if aa.available() and not need_offsets:
        try:
            return _generate_adaptive_area(operation, doc, setup, tool, params, ctx, heights)
        except aa.AreaExecutionError as exc:
            result = _generate_adaptive_offsets(operation, doc)
            result["adaptive_backend"] = "offset_fallback"
            result["warnings"] = [
                f"area.Adaptive2d falhou ({exc}); usando offsets próprios (fallback)."
            ] + list(result.get("warnings", []))
            result["backend"] = "fallback"
            return result
    result = _generate_adaptive_offsets(operation, doc)
    if need_offsets:
        result["warnings"] = [
            "Rest/raio mínimo do Adaptive usa offsets próprios (area.Adaptive2d não aplica esses parâmetros)."
        ] + list(result.get("warnings", []))
    result["adaptive_backend"] = "offset_fallback"
    result["warnings"] = [
        "area.Adaptive2d indisponível neste FreeCAD; usando offsets próprios (fallback)."
    ] + list(result.get("warnings", []))
    result["backend"] = "fallback"
    return result

