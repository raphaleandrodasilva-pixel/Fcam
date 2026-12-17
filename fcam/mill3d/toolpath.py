"""Estratégias 3D: D2 Paralelo, D3 Waterline, D4 Desbaste por níveis e D5 extras."""

from __future__ import annotations

import math
from typing import Any

from .. import operation_params as op
from .. import toolpath as tpv
from ..toolpath import ToolpathError
from . import base
from . import workspace as ws


def _rotate_pt(x: float, y: float, ang: float) -> tuple[float, float]:
    c, s = math.cos(ang), math.sin(ang)
    return (x * c - y * s, x * s + y * c)


def _line_scan(ax: float, ay: float, bx: float, by: float, angle_rad: float,
               regions: list[dict[str, Any]]) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    # resolve o segmento em coordenadas giradas (-angle) para usar clip_line_regions
    ra = _rotate_pt(ax, ay, -angle_rad)
    rb = _rotate_pt(bx, by, -angle_rad)
    regs_rot = []
    for reg in regions:
        rr = dict(reg)
        rr["outer_eff"] = [_rotate_pt(p[0], p[1], -angle_rad) for p in reg["outer_eff"]]
        rr["islands_eff"] = [[_rotate_pt(p[0], p[1], -angle_rad) for p in isl] for isl in reg["islands_eff"]]
        regs_rot.append(rr)
    out = []
    for (s0, s1) in ws.clip_line_regions(ra[0], ra[1], rb[0], rb[1], regs_rot, step=0.5):
        p0 = _rotate_pt(s0[0], s0[1], angle_rad)
        p1 = _rotate_pt(s1[0], s1[1], angle_rad)
        out.append((p0, p1))
    return out


def generate_parallel_toolpath(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    doc, setup, tool, params, ctx, heights, mesh, origin = ws.prepare(operation, doc)
    passes_cfg = params.get("passes", {})
    geom_cfg = params.get("geometry", {})
    linking = params.get("linking", {})
    stock_s = max(0.0, float(passes_cfg.get("stock_3d", 0.0) or 0.0))
    cutter = base.cutter_from_tool(tool, stock_s)
    tool_radius = float(tool.get("diameter", 0.0)) / 2.0
    stepover = float(passes_cfg.get("stepover", 0.0) or 0.0)
    if stepover <= 1e-9:
        raise ToolpathError("O passo lateral do Paralelo 3D precisa ser maior que zero.")
    if stepover > 2.0 * tool_radius + 1e-6:
        raise ToolpathError("O passo lateral do Paralelo 3D não pode ser maior que o diâmetro da ferramenta.")
    tolerance = max(0.01, float(passes_cfg.get("tolerance", 0.05) or 0.05))
    sample_step = max(0.1, min(stepover, tolerance * 5.0))
    angle_deg = float(passes_cfg.get("pass_angle", 0.0) or 0.0)
    angle = math.radians(angle_deg)
    one_way = str(passes_cfg.get("pass_mode", "zigzag") or "zigzag") == "one_way"
    direction = str(geom_cfg.get("direction", "climb") or "climb")
    regions = ws.boundary_regions(operation, setup, ctx, params, tool_radius, doc)
    xmin, xmax, ymin, ymax = ws.regions_bounds(regions)
    # nas coordenadas giradas, faixa Y do retângulo envolvente girado
    corners = [_rotate_pt(x, y, -angle) for x in (xmin, xmax) for y in (ymin, ymax)]
    rxmin, rxmax = min(p[0] for p in corners), max(p[0] for p in corners)
    rymin, rymax = min(p[1] for p in corners), max(p[1] for p in corners)
    span = rymax - rymin
    if span <= 1e-9:
        raise ToolpathError("A fronteira do Paralelo 3D é degenerada na direção do passo.")
    n_lines = max(2, int(math.ceil(span / stepover - 1e-9)) + 1)
    ys_rot = [rymin + span * i / (n_lines - 1) for i in range(n_lines)]
    clearance = float(heights["clearance"])
    retract = float(heights["retract"])
    z_top = float(heights["top"])
    z_bottom = float(heights["bottom"])
    stay_down = bool(linking.get("keep_down", False))
    keep_dist = float(linking.get("keep_down_distance", 50.0) or 50.0)
    keep_lift = float(linking.get("keep_down_lift", 0.5) or 0.5)
    moves: list[dict[str, Any]] = []
    warnings: list[str] = []
    cut_length = 0.0
    passes_count = 0
    initialized = False
    last_x = last_y = last_z = 0.0

    def add(t: str, x: float, y: float, z: float) -> None:
        tpv._add_move(moves, t, x, y, z)

    def surface_z(x: float, y: float) -> float | None:
        if not ws.surface_hit(mesh, x, y, cutter.radius):
            return None
        z_eff = base.drop_cutter(mesh, cutter, x, y)
        z_real = base.effective_to_real(z_eff, stock_s)
        if z_real > z_top + 1e-3:
            z_real = z_top
        if z_real < z_bottom - 1e-3:
            return None
        return z_real

    def link_safe(ax: float, ay: float, bx: float, by: float, z_link: float) -> bool:
        L = math.hypot(bx - ax, by - ay)
        n = max(2, int(math.ceil(L / 0.5)))
        for i in range(n + 1):
            t = i / n
            qx, qy = ax + (bx - ax) * t, ay + (by - ay) * t
            sz = surface_z(qx, qy)
            if sz is not None and z_link < sz + 0.01:
                return False
        return True

    for li, yr in enumerate(ys_rot):
        forward = True if one_way else (li % 2 == 0)
        if direction == "conventional":
            forward = not forward
        start_r = (rxmin - stepover, yr) if forward else (rxmax + stepover, yr)
        end_r = (rxmax + stepover, yr) if forward else (rxmin - stepover, yr)
        segs = _line_scan(start_r[0], start_r[1], end_r[0], end_r[1], angle, regions)
        # clip_line_regions devolve os trechos no sentido start_r -> end_r;
        # no vai-e-volta (forward=False) o início já fica no lado direito.
        segs = segs
        for (p0, p1) in segs:
            L = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
            if L <= 1e-9:
                continue
            n = max(1, int(math.ceil(L / sample_step)))
            pts: list[tuple[float, float, float]] = []
            for i in range(n + 1):
                t = i / n
                qx, qy = p0[0] + (p1[0] - p0[0]) * t, p0[1] + (p1[1] - p0[1]) * t
                z = surface_z(qx, qy)
                if z is not None:
                    pts.append((qx, qy, z))
            if len(pts) < 2:
                continue
            passes_count += 1
            sx, sy, sz = pts[0]
            connected = False
            if initialized and stay_down:
                dist = math.hypot(sx - last_x, sy - last_y)
                z_link = min(retract, max(last_z, sz) + keep_lift)
                if (dist <= keep_dist + 1e-9
                        and link_safe(last_x, last_y, sx, sy, z_link)
                        and z_link >= max(last_z, sz) - 1e-9):
                    if abs(z_link - last_z) > 1e-9:
                        add("link", last_x, last_y, z_link)
                    add("link", sx, sy, z_link)
                    add("plunge", sx, sy, sz)
                    connected = True
            if not connected:
                if not initialized:
                    tpv._add_rapid(moves, sx, sy, clearance)
                    initialized = True
                tpv._add_rapid(moves, sx, sy, retract)
                if retract > sz + 1e-9:
                    add("plunge", sx, sy, sz)
            prev = (sx, sy, sz)
            for (qx, qy, qz) in pts[1:]:
                add("cut", qx, qy, qz)
                cut_length += math.dist(prev, (qx, qy, qz))
                prev = (qx, qy, qz)
            last_x, last_y, last_z = prev
            if not stay_down:
                add("retract", last_x, last_y, retract)
    if not initialized:
        raise ToolpathError("Nenhum ponto de corte do Paralelo 3D caiu sobre a malha.")
    if last_z < retract - 1e-9:
        add("retract", last_x, last_y, retract)
    tpv._add_rapid(moves, last_x, last_y, clearance)
    tpv._audit_rapids(moves, retract, clearance)
    summary = op.computed_summary(params, tool, ctx, setup=setup)
    warnings = list(summary.get("warnings", [])) + warnings
    flute = float(tool.get("flute_length", 0.0) or 0.0)
    depth = max(0.0, mesh.zmax - mesh.zmin)
    if flute > 0.0 and depth > flute + 1e-9:
        warnings.append(
            f"A profundidade 3D ({depth:.2f} mm) passa do comprimento de corte da ferramenta ({flute:.2f} mm)."
        )
    return {
        "kind": "mill_3d_parallel", "moves": moves, "warnings": warnings,
        "levels": [round(z_top, 4), round(z_bottom, 4)],
        "passes": passes_count, "scan_lines": n_lines,
        "cut_length": round(cut_length, 3), "origin": [round(v, 4) for v in origin],
        "cutter_kind": cutter.kind, "stock_allowance": stock_s,
    }


def _mesh_section_loops(mesh: base.Mesh, z: float, min_slope: float, max_slope: float,
                        tol: float = 2e-3) -> tuple[list[list[tuple[float, float]]], list[str]]:
    warnings: list[str] = []
    segments: list[tuple[tuple[float, float], tuple[float, float]]] = []
    for tri in mesh.triangles:
        a, b, c = tri
        ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        nl = math.sqrt(nx * nx + ny * ny + nz * nz)
        if nl <= 1e-14:
            continue
        slope = math.degrees(math.acos(min(1.0, abs(nz) / nl)))
        if slope < min_slope - 1e-6 or slope > max_slope + 1e-6:
            continue
        zs = [a[2], b[2], c[2]]
        if z < min(zs) - 1e-9 or z > max(zs) + 1e-9:
            continue
        pts: list[tuple[float, float]] = []
        for p0, p1 in ((a, b), (b, c), (c, a)):
            d0, d1 = p0[2] - z, p1[2] - z
            if abs(d0) <= 1e-10 and abs(d1) <= 1e-10:
                continue
            if abs(d0) <= 1e-10:
                q = (p0[0], p0[1])
            elif abs(d1) <= 1e-10:
                q = (p1[0], p1[1])
            elif d0 * d1 < 0.0:
                t = d0 / (d0 - d1)
                q = (p0[0] + (p1[0] - p0[0]) * t, p0[1] + (p1[1] - p0[1]) * t)
            else:
                continue
            if not pts or math.hypot(q[0] - pts[-1][0], q[1] - pts[-1][1]) > 1e-8:
                pts.append(q)
        uniq: list[tuple[float, float]] = []
        for q in pts:
            if not any(math.hypot(q[0] - u[0], q[1] - u[1]) <= 1e-7 for u in uniq):
                uniq.append(q)
        if len(uniq) >= 2:
            segments.append((uniq[0], uniq[1]))
    if not segments:
        return [], warnings
    # encadeia segmentos em laços fechados
    used = [False] * len(segments)
    loops: list[list[tuple[float, float]]] = []
    for i in range(len(segments)):
        if used[i]:
            continue
        used[i] = True
        chain = [segments[i][0], segments[i][1]]
        grown = True
        while grown:
            grown = False
            end = chain[-1]
            for j in range(len(segments)):
                if used[j]:
                    continue
                a, b = segments[j]
                if math.hypot(a[0] - end[0], a[1] - end[1]) <= tol * 5:
                    chain.append(b)
                    used[j] = True
                    grown = True
                    break
                if math.hypot(b[0] - end[0], b[1] - end[1]) <= tol * 5:
                    chain.append(a)
                    used[j] = True
                    grown = True
                    break
        if len(chain) >= 3:
            if math.hypot(chain[0][0] - chain[-1][0], chain[0][1] - chain[-1][1]) <= tol * 10:
                chain.pop()
                loops.append(chain)
            else:
                warnings.append("Um laço de waterline ficou aberto e foi ignorado.")
    return loops, warnings


def generate_waterline_toolpath(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    doc, setup, tool, params, ctx, heights, mesh, origin = ws.prepare(operation, doc)
    passes_cfg = params.get("passes", {})
    geom_cfg = params.get("geometry", {})
    linking = params.get("linking", {})
    stock_s = max(0.0, float(passes_cfg.get("stock_3d", 0.0) or 0.0))
    cutter = base.cutter_from_tool(tool, stock_s)
    tool_radius = float(tool.get("diameter", 0.0)) / 2.0
    min_slope = float(passes_cfg.get("waterline_min_slope", 0.0) or 0.0)
    max_slope = float(passes_cfg.get("waterline_max_slope", 90.0) if passes_cfg.get("waterline_max_slope") is not None else 90.0)
    if min_slope < 0.0 or max_slope > 90.0 or min_slope > max_slope:
        raise ToolpathError("A faixa de inclinação do waterline precisa estar entre 0° e 90° (mín <= máx).")
    multiple = bool(passes_cfg.get("multiple_depths", True))
    max_stepdown = float(passes_cfg.get("max_stepdown", 0.0) or 0.0)
    top = float(heights["top"])
    bottom = float(heights["bottom"])
    if top - bottom <= 1e-9:
        raise ToolpathError("A faixa de altura do waterline é inválida (topo <= fundo).")
    levels = tpv._depth_levels(top, bottom, multiple, max_stepdown)
    clearance = float(heights["clearance"])
    retract = float(heights["retract"])
    direction = str(geom_cfg.get("direction", "climb") or "climb")
    want_ccw = direction != "conventional"
    keep_down = bool(linking.get("keep_down", False))
    keep_dist = float(linking.get("keep_down_distance", 50.0) or 50.0)
    keep_lift = float(linking.get("keep_down_lift", 0.5) or 0.5)
    moves: list[dict[str, Any]] = []
    warnings: list[str] = []
    cut_length = 0.0
    total_loops = 0
    initialized = False
    last_x = last_y = last_z = 0.0
    for z_real in levels:
        z_eff = base.waterline_z(z_real, stock_s)
        if z_eff <= mesh.zmin + 1e-3 or z_eff >= mesh.zmax - 1e-3:
            # Nos extremos a seção degrada em arestas/faces; o contorno de parede não existe.
            continue
        loops, lw = _mesh_section_loops(mesh, z_eff, min_slope, max_slope)
        warnings.extend(lw)
        for loop in loops:
            area = tpv._signed_area(loop)
            if abs(area) <= 1e-6:
                continue
            ccw = area > 0.0
            if ccw != want_ccw:
                loop = list(reversed(loop))
            try:
                eff_loop = tpv.offset_contour(loop, cutter.radius)
            except ToolpathError:
                warnings.append("Um laço de waterline não pôde ser deslocado pelo raio da ferramenta e foi ignorado.")
                continue
            if not eff_loop:
                continue
            if (tpv._signed_area(eff_loop) > 0.0) != want_ccw:
                eff_loop = list(reversed(eff_loop))
            start = eff_loop[0]
            can_link = (keep_down and initialized and abs(last_z - z_real) < 1e-9
                        and math.hypot(start[0] - last_x, start[1] - last_y) <= keep_dist + 1e-9)
            if can_link:
                z_link = min(retract, last_z + keep_lift)
                if abs(z_link - last_z) > 1e-9:
                    tpv._add_move(moves, "link", last_x, last_y, z_link)
                tpv._add_move(moves, "link", start[0], start[1], z_link)
                tpv._add_move(moves, "plunge", start[0], start[1], z_real)
            else:
                if not initialized:
                    tpv._add_rapid(moves, start[0], start[1], clearance)
                    initialized = True
                tpv._add_rapid(moves, start[0], start[1], retract)
                if retract > z_real + 1e-9:
                    tpv._add_move(moves, "plunge", start[0], start[1], z_real)
            prev = start
            tpv._add_move(moves, "cut", start[0], start[1], z_real)
            for q in eff_loop[1:] + [eff_loop[0]]:
                tpv._add_move(moves, "cut", q[0], q[1], z_real)
                cut_length += math.hypot(q[0] - prev[0], q[1] - prev[1])
                prev = q
            last_x, last_y, last_z = prev[0], prev[1], z_real
            total_loops += 1
            if not keep_down:
                tpv._add_move(moves, "retract", last_x, last_y, retract)
                last_z = retract
    if not initialized:
        raise ToolpathError("Nenhum laço fechado de waterline foi encontrado na malha/faixa de inclinação.")
    if last_z < retract - 1e-9:
        tpv._add_move(moves, "retract", last_x, last_y, retract)
    tpv._add_rapid(moves, last_x, last_y, clearance)
    tpv._audit_rapids(moves, retract, clearance)
    summary = op.computed_summary(params, tool, ctx, setup=setup)
    warnings = list(summary.get("warnings", [])) + warnings
    return {
        "kind": "mill_3d_waterline", "moves": moves, "warnings": warnings,
        "levels": [round(z, 4) for z in levels], "passes": len(levels), "loops": total_loops,
        "cut_length": round(cut_length, 3), "origin": [round(v, 4) for v in origin],
        "cutter_kind": cutter.kind, "stock_allowance": stock_s,
        "waterline_range": [min_slope, max_slope],
    }


# D4/D5 entram nas etapas seguintes.
