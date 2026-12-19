"""Estratégia Contorno/Perfil (inclui chanfro e gravação em contorno)."""

from __future__ import annotations

from .. import tolerances as _tol

import math
from typing import Any

from .. import coords as coord
from .. import operation_params as op
from .errors import ToolpathError  # noqa: F401
from .geometry import _tangent_lead_arc, _apply_smoothing, _ccw, _clean_loop, _clean_path, _depth_levels, _lead_arc_data, _lead_in_points, _lead_out_points, _orient_closed, _origin, _signed_area, _unit, is_open_chain, offset_contour, resolve_chains  # noqa: F401
from .moves import _add_arc_move, _add_move, _add_rapid, _append_flat_loop, _append_path_ramp, _audit_rapids, _contour_clockwise, _effective_bottom, _emit_tabbed_loop, _kind_is_chamfer, _mv, _path_between, _path_total_length, _prepare_operation, _tab_centers, _tab_intervals  # noqa: F401


def generate_contour_toolpath(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    """Gera movimentos neutros de Contorno 2D, Chanfro 2D e Canal."""
    doc, setup, tool, params, ctx = _prepare_operation(operation, doc)
    kind = str(getattr(operation, "Kind", "") or "mill_contour_2d")
    geometry = operation.Proxy.get_geometry(operation)
    contour = geometry.get("contour") if isinstance(geometry, dict) else None
    refs = (contour or {}).get("refs") if isinstance(contour, dict) else None
    if not refs:
        raise ToolpathError(
            "Nenhum contorno selecionado. Na aba Geometria, clique em “Selecionar no modelo” e escolha as arestas do contorno."
        )
    origin_x = float(ctx.get("origin_x", 0.0))
    origin_y = float(ctx.get("origin_y", 0.0))
    origin_z = float(ctx.get("origin_z", 0.0))
    chains = resolve_chains(doc, refs, origin_z=origin_z, expand=not is_open_chain(contour))
    heights = op.resolved_heights(params, ctx, setup)
    clearance = float(heights["clearance"])
    retract = float(heights["retract"])
    feed_z = float(heights["feed"])
    base_top = float(heights["top"])
    base_bottom = float(heights["bottom"])
    tool_radius = float(tool.get("diameter", 0.0)) / 2.0
    if tool_radius <= 0.0:
        raise ToolpathError("A ferramenta selecionada tem diâmetro zero.")
    passes_cfg = params.get("passes", {})
    stock_radial = float(passes_cfg.get("stock_to_leave_radial", 0.0) or 0.0)
    stock_axial = float(passes_cfg.get("stock_to_leave_axial", 0.0) or 0.0)
    finish_passes = int(passes_cfg.get("finish_passes", 1) or 1)
    finish_stepover = float(passes_cfg.get("finish_stepover", 0.0) or 0.0)
    multiple = bool(passes_cfg.get("multiple_depths", True))
    max_stepdown = float(passes_cfg.get("max_stepdown", 0.0) or 0.0)
    geometry_cfg = params.get("geometry", {})
    side = str(geometry_cfg.get("side", "outside"))
    direction = str(geometry_cfg.get("direction", "climb"))
    linking = params.get("linking", {})
    lead_in_type = str(linking.get("lead_in_type", "none"))
    lead_in_size = float(linking.get("lead_in_size", 0.0) or 0.0)
    lead_out_type = str(linking.get("lead_out_type", "none"))
    lead_out_size = float(linking.get("lead_out_size", 0.0) or 0.0)
    overlap = float(linking.get("overlap", 0.0) or 0.0)
    slot_open = kind == "mill_slot" and chains and all(not bool(c.get("closed", True)) for c in chains)
    if slot_open:
        # Canal por linha de centro: a fresa anda sobre a linha, com largura do
        # canal = Ø da ferramenta. Arcos de entrada/saída cortariam as paredes.
        side = "center"
        lead_in_type = lead_out_type = "none"
    ramp_type = str(linking.get("ramp_type", "none"))
    ramp_angle = float(linking.get("ramp_angle", 3.0) or 3.0)
    ramp_length = float(linking.get("ramp_length", 5.0) or 5.0)
    helix_d = float(linking.get("helix_diameter", 6.0) or 6.0)
    every_pass = bool(linking.get("every_pass", True))
    bottom_finish_passes = int(passes_cfg.get("bottom_finish_passes", 0) or 0)
    spring_pass = bool(passes_cfg.get("spring_pass", False))
    pocket_corner_radius = max(0.0, float(passes_cfg.get("pocket_corner_radius", 0.0) or 0.0))
    flat_detection = bool(passes_cfg.get("flat_area_detection", False))
    rest_machining_p = bool(passes_cfg.get("rest_machining", False))
    rest_tool_dia_p = float(passes_cfg.get("rest_tool_diameter", 0.0) or 0.0)
    rest_extra_p = 0
    rough_radial_passes = max(1, int(passes_cfg.get("radial_rough_passes", 1) or 1))
    rough_radial_stepover = float(passes_cfg.get("radial_rough_stepover", 0.0) or 0.0)
    tolerance = float(passes_cfg.get("tolerance", 0.01) or 0.0)
    smoothing = int(passes_cfg.get("smoothing", 0) or 0)
    tabs_enabled = bool(passes_cfg.get("tabs", False))
    tab_mode = str(passes_cfg.get("tab_mode", "count") or "count")
    tab_width = float(passes_cfg.get("tab_width", 0.0) or 0.0)
    tab_height = float(passes_cfg.get("tab_height", 0.0) or 0.0)
    tab_shape = str(passes_cfg.get("tab_shape", "rect") or "rect")
    tab_angle = float(passes_cfg.get("tab_angle", 0.0) or 0.0)
    tab_positions = str(passes_cfg.get("tab_positions", "") or "")
    taper_angle = float(passes_cfg.get("taper_angle", 0.0) or 0.0)
    open_ext_start = float(passes_cfg.get("open_extension_start", 0.0) or 0.0)
    open_ext_end = float(passes_cfg.get("open_extension_end", 0.0) or 0.0)
    rest_machining = bool(passes_cfg.get("rest_machining", False))
    rest_tool_diameter = float(passes_cfg.get("rest_tool_diameter", 0.0) or 0.0)
    lead_in_sweep = float(linking.get("lead_in_sweep_angle", 90.0) or 90.0)
    lead_out_sweep = float(linking.get("lead_out_sweep_angle", 90.0) or 90.0)
    lead_vertical = bool(linking.get("lead_vertical", True))
    keep_down = bool(linking.get("keep_down", False))
    keep_down_distance = float(linking.get("keep_down_distance", 50.0) or 0.0)
    keep_down_lift = float(linking.get("keep_down_lift", 0.5) or 0.0)
    entry_cfg = linking.get("entry") if isinstance(linking.get("entry"), dict) else {}
    exit_cfg = linking.get("exit") if isinstance(linking.get("exit"), dict) else {}
    try:
        entry_target = (
            (float(entry_cfg.get("x", 0.0)), float(entry_cfg.get("y", 0.0)))
            if entry_cfg.get("mode") in ("absolute", "point") else None
        )
    except (TypeError, ValueError):
        entry_target = None
    try:
        exit_target = (
            (float(exit_cfg.get("x", 0.0)), float(exit_cfg.get("y", 0.0)))
            if exit_cfg.get("mode") in ("absolute", "point") else None
        )
    except (TypeError, ValueError):
        exit_target = None

    # Deslocamento de nível Z entre cadeias (cada cadeia no seu nível Z).
    chain_zs = [float(c.get("z_wcs", base_top)) for c in chains]
    ref_z = max(chain_zs) if len(chains) > 1 else (chain_zs[0] if chain_zs else base_top)
    if len(chains) == 1:
        ref_z = chain_zs[0] if chain_zs else base_top

    tip_offset = 0.0
    chamfer_depth = None
    chamfer_center = 0.0
    if _kind_is_chamfer(kind):
        # Chanfro estilo Fusion: largura w a partir da aresta + tip offset t.
        # Fresa cônica de ângulo incluso A (semiângulo a = A/2 em relação ao eixo):
        # ponta desce D = w/tan(a) + t abaixo do topo da cadeia e o centro fica a
        # t·tan(a) da aresta, de modo que o cone corta exatamente w no topo.
        try:
            tip_angle = float(tool.get("tip_angle", 90.0) or 90.0)
        except (TypeError, ValueError):
            tip_angle = 90.0
        half = math.radians(min(178.0, max(2.0, tip_angle)) / 2.0)
        chamfer_w = max(0.0, float(passes_cfg.get("chamfer_width", 0.5) or 0.0))
        chamfer_t = max(0.0, float(passes_cfg.get("chamfer_tip_offset", 0.5) or 0.0))
        if chamfer_w <= 0.0:
            raise ToolpathError("Defina a largura do chanfro (aba Passes).")
        chamfer_depth = chamfer_w / math.tan(half) + chamfer_t
        chamfer_center = chamfer_t * math.tan(half)
        if chamfer_depth * math.tan(half) > tool_radius + _tol.POINT:
            raise ToolpathError(
                f"Chanfro de {chamfer_w:.2f} mm com tip offset {chamfer_t:.2f} mm não cabe na fresa "
                f"de Ø{tool_radius * 2.0:.2f} mm; reduza a largura ou o tip offset."
            )

    moves: list[dict[str, Any]] = []
    cut_length = 0.0
    all_levels: list[float] = []
    passes_count = 0
    initialized = False
    last_x = 0.0
    last_y = 0.0
    last_z = 0.0
    warnings: list[str] = []
    rest_boolean_area = 0.0
    rest_boolean_loops = 0
    rest_corners = 0

    def emit_path_pass(path: list[tuple[float, float]], closed: bool, z: float, z_from: float,
                       level_index: int, orientation_sign: float, use_ramp: bool,
                       use_tabs: bool = False, tab_top: float | None = None) -> None:
        nonlocal cut_length, initialized, last_x, last_y, last_z
        if not path:
            return
        p0 = path[0]
        p1 = path[1] if len(path) > 1 else p0
        p_prev = path[-1]
        if closed and entry_target is not None:
            idx = min(range(len(path)), key=lambda i: (path[i][0] - entry_target[0]) ** 2 + (path[i][1] - entry_target[1]) ** 2)
            if idx:
                path = path[idx:] + path[:idx]
                p0 = path[0]
                p1 = path[1] if len(path) > 1 else p0
                p_prev = path[-1]
        lead_in_arc: tuple[float, float, str] | None = None
        if entry_target is not None and math.hypot(entry_target[0] - p0[0], entry_target[1] - p0[1]) > _tol.POINT:
            lead_in = [entry_target, p0]
        elif lead_in_type == "arc" and lead_in_size > 0.0 and p0 != p1:
            # Arco tangente de verdade (G02/G03), no mesmo lado/sentido do lead-out.
            side_sign = (1.0 if side in ("outside", "center") else -1.0) * orientation_sign
            a_start, _a_end, a_i, a_j, a_kind = _tangent_lead_arc(
                p0, (p1[0] - p0[0], p1[1] - p0[1]), lead_in_size, lead_in_sweep,
                left=side_sign < 0.0, lead_in=True)
            lead_in = [a_start, p0]
            lead_in_arc = (a_i, a_j, a_kind)
        else:
            lead_in = _lead_in_points(p0, p1, side, lead_in_type, lead_in_size, orientation_sign, lead_in_sweep)

        def _emit_lead_in(zz: float) -> None:
            for k in range(1, len(lead_in)):
                qx, qy = lead_in[k]
                if lead_in_arc is not None and k == len(lead_in) - 1:
                    _add_arc_move(moves, "lead_in", qx, qy, zz, *lead_in_arc)
                else:
                    _add_move(moves, "lead_in", qx, qy, zz)
        start_xy = lead_in[0]
        can_keep = (
            keep_down and initialized
            and math.hypot(start_xy[0] - last_x, start_xy[1] - last_y) <= keep_down_distance + _tol.EPS
        )
        if not initialized:
            _add_rapid(moves, start_xy[0], start_xy[1], clearance)
            initialized = True
        if can_keep:
            lift_z = min(retract, max(last_z, z_from) + keep_down_lift)
            if abs(lift_z - last_z) > _tol.EPS:
                _add_move(moves, "link", last_x, last_y, lift_z)
            _add_move(moves, "link", start_xy[0], start_xy[1], lift_z)
            if lift_z > z_from + _tol.EPS:
                _add_move(moves, "plunge", start_xy[0], start_xy[1], z_from)
        else:
            # rápido de descida só até a retração; abaixo disso, avanço
            _add_rapid(moves, start_xy[0], start_xy[1], retract)
            if retract > z_from + _tol.EPS:
                _add_move(moves, "plunge", start_xy[0], start_xy[1], z_from)
            elif z_from > retract + _tol.EPS:
                z_from = retract
        if not lead_vertical and len(lead_in) > 1:
            # Lead horizontal na altura de retração; mergulho vertical no início do contorno.
            if not can_keep:
                _add_rapid(moves, start_xy[0], start_xy[1], retract)
            _emit_lead_in(retract)
            if retract > z + _tol.EPS:
                _add_move(moves, "plunge", p0[0], p0[1], z)
            lead_in_done = True
        else:
            lead_in_done = False
        if use_tabs and closed:
            use_ramp = False
        if use_ramp:
            # lead-in na altura de entrada/rampa
            if not lead_in_done:
                _emit_lead_in(z_from)
            end_x, end_y, prev_x, prev_y, ln, end_dist = _append_path_ramp(
                moves, path, closed, z_from, z, ramp_type, ramp_angle, ramp_length, tool_radius
            )
            cut_length += ln
        else:
            if not lead_in_done:
                if z_from > z + _tol.EPS:
                    _add_move(moves, "plunge", start_xy[0], start_xy[1], z)
                _emit_lead_in(z)
            else:
                if len(lead_in) < 2 and z_from > z + _tol.EPS:
                    _add_move(moves, "plunge", start_xy[0], start_xy[1], z)
            if use_tabs and closed:
                centers = _tab_centers(_path_total_length(path, True), passes_cfg, warnings)
                intervals = _tab_intervals(_path_total_length(path, True), centers, tab_width)
                tt = float(tab_top) if tab_top is not None else z + tab_height
                end_x, end_y, prev_x, prev_y, ln = _emit_tabbed_loop(
                    moves, path, z, tt, intervals, tab_shape
                )
                end_dist = 0.0
            else:
                end_x, end_y, prev_x, prev_y, ln, end_dist = _append_flat_loop(moves, path, closed, z, 0.0)
            cut_length += ln
        # sobreposição (overlap) opcional ao redor do início/fim
        if overlap > 0.0 and closed:
            ov_pts = _path_between(path, True, end_dist, overlap)
            prev = (end_x, end_y)
            before = prev
            for qx, qy in ov_pts[1:]:
                _add_move(moves, "cut", qx, qy, z)
                cut_length += math.hypot(qx - prev[0], qy - prev[1])
                before = prev
                prev = (qx, qy)
            end_x, end_y = prev
            prev_x, prev_y = before
        # lead-out / ponto de saída
        if (exit_target is None and lead_out_type == "arc" and lead_out_size > 0.0
                and math.hypot(end_x - prev_x, end_y - prev_y) > _tol.EPS):
            ex, ey, ai, aj, arc_kind = _lead_arc_data(
                (end_x, end_y), (prev_x, prev_y), side, lead_out_size,
                lead_out_sweep, orientation_sign,
            )
            mv = _mv("lead_out", ex, ey, z)
            mv.update({"arc": arc_kind, "i": round(ai, 4), "j": round(aj, 4)})
            moves.append(mv)
            cut_length += abs(math.radians(lead_out_sweep)) * lead_out_size
            end_x, end_y = ex, ey
        else:
            lead_out: list[tuple[float, float]]
            if exit_target is not None and math.hypot(exit_target[0] - end_x, exit_target[1] - end_y) > _tol.POINT:
                lead_out = [(end_x, end_y), exit_target]
            else:
                lead_out = _lead_out_points((end_x, end_y), (prev_x, prev_y), side,
                                            lead_out_type, lead_out_size, orientation_sign, lead_out_sweep)
            if len(lead_out) > 1:
                prev = (end_x, end_y)
                for qx, qy in lead_out[1:]:
                    _add_move(moves, "lead_out", qx, qy, z)
                    cut_length += math.hypot(qx - prev[0], qy - prev[1])
                    prev = (qx, qy)
                end_x, end_y = prev
        if not keep_down:
            _add_move(moves, "retract", end_x, end_y, retract)
            last_z = retract
        last_x, last_y = end_x, end_y
        last_z = z

    for chain in chains:
        raw_points = list(chain.get("points", []))
        closed = bool(chain.get("closed", True))
        if not raw_points:
            continue
        pts_model = _clean_loop(raw_points) if closed else _clean_path(raw_points)
        if closed and len(pts_model) < 3:
            raise ToolpathError("Contorno selecionado inválido.")
        if not closed and len(pts_model) < 2:
            raise ToolpathError("Contorno aberto selecionado inválido.")
        pts_wcs = [coord.to_wcs_xy(x, y, ctx) for x, y in pts_model]
        if not closed:
            if open_ext_start > _tol.EPS and len(pts_wcs) >= 2:
                tx, ty = _unit(pts_wcs[0][0] - pts_wcs[1][0], pts_wcs[0][1] - pts_wcs[1][1])
                pts_wcs = [(pts_wcs[0][0] + tx * open_ext_start, pts_wcs[0][1] + ty * open_ext_start)] + pts_wcs
            if open_ext_end > _tol.EPS and len(pts_wcs) >= 2:
                tx, ty = _unit(pts_wcs[-1][0] - pts_wcs[-2][0], pts_wcs[-1][1] - pts_wcs[-2][1])
                pts_wcs = pts_wcs + [(pts_wcs[-1][0] + tx * open_ext_end, pts_wcs[-1][1] + ty * open_ext_end)]
        pts_wcs = _apply_smoothing(pts_wcs, tolerance, smoothing, closed)
        chain_shift = (float(chain.get("z_wcs", base_top)) - ref_z) if len(chains) > 1 else 0.0
        top = base_top + chain_shift
        bottom = base_bottom + chain_shift
        if chamfer_depth is not None:
            # O chanfro parte da aresta selecionada (Z da cadeia), não da altura Top/Bottom.
            top = float(chain.get("z_wcs", base_top))
            bottom = top - chamfer_depth
        target_bottom = _effective_bottom(top, bottom, stock_axial, "operação")
        levels = [target_bottom] if chamfer_depth is not None else _depth_levels(
            top, target_bottom, multiple, max_stepdown,
            float(passes_cfg.get("finish_depth", 0.0) or 0.0),
            int(passes_cfg.get("finish_depth_passes", 0) or 0),
        )
        all_levels.extend(levels)
        passes_count = max(passes_count, len(levels))
        clockwise = _contour_clockwise(kind, geometry_cfg, side)
        if closed:
            oriented = _orient_closed(pts_wcs, clockwise)
            orientation_sign = -1.0 if clockwise else 1.0
        else:
            oriented = list(pts_wcs)
            if direction == "conventional":
                oriented = list(reversed(oriented))
            orientation_sign = 1.0
        # Compensação no controle/desgaste: o caminho programado é o contorno
        # nominal (sem o raio da ferramenta) para não haver compensação dupla
        # quando o pós emite G41/G42 com D.
        compensation_mode = str(geometry_cfg.get("compensation", "off"))
        comp_in_machine = compensation_mode in ("in_control", "wear", "inverse_wear")
        radius_part = 0.0 if comp_in_machine else tool_radius
        if chamfer_depth is not None:
            radius_part = chamfer_center
        if side == "outside":
            rough_offset = radius_part + stock_radial + tip_offset
        elif side == "inside":
            rough_offset = -(radius_part + stock_radial + tip_offset)
        else:
            rough_offset = 0.0
        if closed:
            sign = 1.0 if side == "outside" else (-1.0 if side == "inside" else 0.0)
            radial_step = rough_radial_stepover if rough_radial_stepover > 0.0 else (
                finish_stepover if finish_stepover > 0.0 else max(tool_radius * 0.5, 0.5)
            )
            radial_offsets = [rough_offset + sign * k * radial_step for k in range(rough_radial_passes)]
            if rest_machining and rest_tool_diameter > 2.0 * tool_radius + _tol.EPS:
                rest_delta = (rest_tool_diameter - 2.0 * tool_radius) / 2.0
                radial_offsets.append(rough_offset + sign * rest_delta)
            for k in range(1, max(1, finish_passes)):
                radial_offsets.append(rough_offset + sign * k * finish_stepover)
        else:
            radial_offsets = [rough_offset]
        prev_level = feed_z
        pass_index = 0
        def path_for_offset(offset: float) -> list[tuple[float, float]]:
            base_poly = oriented
            try:
                path = offset_contour(base_poly, offset) if closed else list(base_poly)
            except ToolpathError:
                raise
            if closed and clockwise:
                path = list(reversed(_ccw(path)))
            elif closed:
                path = _ccw(path)
            if not closed and abs(offset) > _tol.EPS:
                shifted = []
                n = len(base_poly)
                for i, (x, y) in enumerate(base_poly):
                    a = base_poly[max(0, i - 1)]
                    b = base_poly[min(n - 1, i + 1)]
                    tx, ty = _unit(b[0] - a[0], b[1] - a[1])
                    nx, ny = ty * orientation_sign, -tx * orientation_sign
                    shifted.append((x + nx * offset, y + ny * offset))
                path = shifted
            return path

        tab_top = target_bottom + tab_height
        for offset in radial_offsets:
            for li, z in enumerate(levels):
                z_from = feed_z if (pass_index == 0 and li == 0) else prev_level
                if z_from > z + _tol.EPS:
                    z_from = min(z_from, retract)
                use_ramp = (ramp_type != "none") and (every_pass or li == 0)
                z_offset = offset
                if closed and taper_angle > 0.0:
                    z_offset = offset - math.tan(math.radians(taper_angle)) * max(0.0, top - z)
                path = path_for_offset(z_offset)
                use_tabs = bool(tabs_enabled and closed and tab_height > _tol.EPS and z < tab_top - _tol.EPS)
                emit_path_pass(path if closed else list(path), closed, z, z_from, li, orientation_sign,
                               use_ramp, use_tabs=use_tabs, tab_top=tab_top)
                prev_level = z
                pass_index += 1
        # P6: rest machining real dos cantos — detecta os cantos do contorno e
        # acrescenta pequenos laços locais no canto (além do passe radial de
        # desbaste, mantido por compatibilidade).
        if closed and rest_machining and rest_tool_diameter > 2.0 * tool_radius + _tol.EPS:
            try:
                cur_corner_path = path_for_offset(rough_offset)
                rest_r = (rest_tool_diameter - 2.0 * tool_radius) / 2.0
                rc = max(0.25, min(2.0, rest_r * 0.5))
                corner_loops: list[list[tuple[float, float]]] = []
                seen_keys: set[tuple[float, float]] = set()
                for vx, vy in oriented:
                    if not cur_corner_path:
                        continue
                    ci = min(range(len(cur_corner_path)),
                             key=lambda k: (cur_corner_path[k][0] - vx) ** 2 + (cur_corner_path[k][1] - vy) ** 2)
                    cx_p, cy_p = cur_corner_path[ci]
                    if (round(cx_p, 3), round(cy_p, 3)) in seen_keys:
                        continue
                    seen_keys.add((round(cx_p, 3), round(cy_p, 3)))
                    dx, dy = cx_p - vx, cy_p - vy
                    dl = math.hypot(dx, dy)
                    if dl < _tol.EPS:
                        # usa a normal do lado como direção livre
                        dx, dy = 0.0, 0.0
                        try:
                            prev_pt = oriented[(oriented.index((vx, vy)) - 1) % len(oriented)]
                            next_pt = oriented[(oriented.index((vx, vy)) + 1) % len(oriented)]
                            tx, ty = _unit(next_pt[0] - prev_pt[0], next_pt[1] - prev_pt[1])
                            dx, dy = ty, -tx
                            dl = 1.0
                        except Exception:
                            dx, dy, dl = 1.0, 0.0, 1.0
                    ux, uy = dx / dl, dy / dl
                    tx, ty = -uy, ux
                    corner_loops.append([
                        (cx_p, cy_p),
                        (cx_p + ux * rc + tx * rc, cy_p + uy * rc + ty * rc),
                        (cx_p + ux * 2.0 * rc, cy_p + uy * 2.0 * rc),
                        (cx_p + ux * rc - tx * rc, cy_p + uy * rc - ty * rc),
                        (cx_p, cy_p),
                    ])
                for z in levels:
                    for loop_pts in corner_loops:
                        sx_c, sy_c = loop_pts[0]
                        if not initialized:
                            _add_rapid(moves, sx_c, sy_c, clearance)
                            initialized = True
                        _add_rapid(moves, sx_c, sy_c, retract)
                        if retract > z + _tol.EPS:
                            _add_move(moves, "plunge", sx_c, sy_c, z)
                        prev_c = loop_pts[0]
                        for qx, qy in loop_pts[1:]:
                            mv = _mv("cut", qx, qy, z)
                            mv["corner_rest"] = True
                            moves.append(mv)
                            cut_length += math.hypot(qx - prev_c[0], qy - prev_c[1])
                            prev_c = (qx, qy)
                        _add_move(moves, "retract", prev_c[0], prev_c[1], retract)
                        last_x, last_y = prev_c[0], prev_c[1]
                        last_z = retract
                rest_corners += len(corner_loops)
            except ToolpathError:
                pass
        # E7: rest 2D por diferença de áreas (ferramenta anterior menos atual).
        # Usa faces OCC dos offsets atual e da ferramenta anterior; emite os laços
        # da região residual (anel de cantos/sobra) como movimentos marcados.
        if closed and rest_machining and rest_tool_diameter > 2.0 * tool_radius + _tol.EPS:
            try:
                import Part
                import FreeCAD as _App

                def _loop_face(pts_xy: list[tuple[float, float]]) -> Any:
                    vv = [_App.Vector(float(x), float(y), 0.0) for x, y in pts_xy]
                    if len(vv) < 3:
                        return None
                    if vv[0].distanceToPoint(vv[-1]) > 1e-7:
                        vv.append(vv[0])
                    poly = Part.makePolygon(vv)
                    return Part.Face(Part.Wire(poly)) if not isinstance(poly, Part.Wire) else Part.Face(poly)

                p_cur = path_for_offset(rough_offset)
                p_prev = path_for_offset(rough_offset + sign * rest_delta)
                f_cur = _loop_face(p_cur)
                f_prev = _loop_face(p_prev)
                residual_faces = []
                if f_cur is not None and f_prev is not None:
                    for fa, fb in ((f_cur, f_prev), (f_prev, f_cur)):
                        try:
                            cut = fa.cut(fb)
                            if cut is not None and getattr(cut, "Faces", None):
                                area = sum(float(fc.Area) for fc in cut.Faces)
                                if area > _tol.POINT:
                                    residual_faces = list(cut.Faces)
                                    rest_boolean_area = area
                                    break
                        except Exception:
                            continue
                boolean_loops: list[list[tuple[float, float]]] = []
                for fc in residual_faces:
                    for wire in getattr(fc, "Wires", []) or []:
                        pts_loop: list[tuple[float, float]] = []
                        for edge in getattr(wire, "Edges", []) or []:
                            try:
                                disc = list(edge.discretize(Deflection=0.2))
                            except Exception:
                                disc = []
                            for pt in disc:
                                xy = (float(pt.x), float(pt.y))
                                if not pts_loop or math.hypot(xy[0] - pts_loop[-1][0], xy[1] - pts_loop[-1][1]) > 1e-5:
                                    pts_loop.append(xy)
                        if len(pts_loop) > 1 and math.hypot(pts_loop[0][0] - pts_loop[-1][0],
                                                            pts_loop[0][1] - pts_loop[-1][1]) <= _tol.LINEAR:
                            pts_loop.pop()
                        if len(pts_loop) >= 3 and abs(_signed_area(pts_loop)) > _tol.POINT:
                            boolean_loops.append(_ccw(pts_loop))
                rest_boolean_loops = len(boolean_loops)
                for z in levels:
                    for loop_pts in boolean_loops:
                        sx_b, sy_b = loop_pts[0]
                        if not initialized:
                            _add_rapid(moves, sx_b, sy_b, clearance)
                            initialized = True
                        _add_rapid(moves, sx_b, sy_b, retract)
                        if retract > z + _tol.EPS:
                            _add_move(moves, "plunge", sx_b, sy_b, z)
                        prev_b = loop_pts[0]
                        for qx, qy in list(loop_pts[1:]) + [loop_pts[0]]:
                            mv_b = _mv("cut", qx, qy, z)
                            mv_b["rest_boolean"] = True
                            moves.append(mv_b)
                            cut_length += math.hypot(qx - prev_b[0], qy - prev_b[1])
                            prev_b = (qx, qy)
                        _add_move(moves, "retract", prev_b[0], prev_b[1], retract)
                        last_x, last_y = prev_b[0], prev_b[1]
                        last_z = retract
            except Exception:
                pass
        # Acabamento no fundo (separado dos passes radiais) + passe de mola.
        extra_bottom = bottom_finish_passes + (1 if spring_pass else 0)
        if extra_bottom > 0:
            final_offset = radial_offsets[-1]
            if closed and taper_angle > 0.0:
                final_offset -= math.tan(math.radians(taper_angle)) * max(0.0, top - target_bottom)
            bottom_path = path_for_offset(final_offset)
            use_tabs_b = bool(tabs_enabled and closed and tab_height > _tol.EPS
                              and target_bottom < target_bottom + tab_height - _tol.EPS)
            for _ in range(extra_bottom):
                emit_path_pass(bottom_path, closed, target_bottom, target_bottom,
                               len(levels) - 1, orientation_sign, False,
                               use_tabs=use_tabs_b, tab_top=target_bottom + tab_height)
                prev_level = target_bottom
                pass_index += 1

    if not initialized:
        raise ToolpathError("Nenhum contorno selecionado.")
    _add_rapid(moves, last_x, last_y, clearance)
    _audit_rapids(moves, retract, clearance)
    summary = op.computed_summary(params, tool, ctx, setup=setup)
    warnings = list(summary.get("warnings", [])) + warnings
    if ramp_type == "helix" and helix_d > float(tool.get("diameter", 0.0)) + _tol.EPS:
        warnings.append(
            "O diâmetro da hélice é maior que o diâmetro da ferramenta; a entrada pode cortar além da trajetória."
        )
    return {
        "kind": kind,
        "moves": moves,
        "warnings": warnings,
        "levels": [round(float(z), 4) for z in sorted(set(round(z, 6) for z in all_levels), reverse=True)],
        "passes": passes_count,
        "cut_length": round(cut_length, 3),
        "contour_points": len(chains[0]["points"]) if chains else 0,
        "offset": round(float(rough_offset if chains else 0.0), 4),
        "chains": len(chains),
        "rest_corners": rest_corners,
        "rest_boolean_area": round(float(rest_boolean_area), 4),
        "rest_boolean_loops": int(rest_boolean_loops),
        "origin": _origin(ctx),
    }



# ---------------------------------------------------------------------------
# Lote 0 — fronteiras, intervalos e regiões
# ---------------------------------------------------------------------------
