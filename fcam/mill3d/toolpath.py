"""Estratégias 3D: D2 Paralelo, D3 Waterline, D4 Desbaste por níveis e D5 extras."""

from __future__ import annotations

from ..toolpath.progress import tick as _tick

from .. import tolerances as _tol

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
    if stepover <= _tol.EPS:
        raise ToolpathError("O passo lateral do Paralelo 3D precisa ser maior que zero.")
    if stepover > 2.0 * tool_radius + _tol.POINT:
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
    if span <= _tol.EPS:
        raise ToolpathError("A fronteira do Paralelo 3D é degenerada na direção do passo.")
    n_lines = max(2, int(math.ceil(span / stepover - _tol.EPS)) + 1)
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
            if L <= _tol.EPS:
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
                if (dist <= keep_dist + _tol.EPS
                        and link_safe(last_x, last_y, sx, sy, z_link)
                        and z_link >= max(last_z, sz) - _tol.EPS):
                    if abs(z_link - last_z) > _tol.EPS:
                        add("link", last_x, last_y, z_link)
                    add("link", sx, sy, z_link)
                    add("plunge", sx, sy, sz)
                    connected = True
            if not connected:
                if not initialized:
                    tpv._add_rapid(moves, sx, sy, clearance)
                    initialized = True
                tpv._add_rapid(moves, sx, sy, retract)
                if retract > sz + _tol.EPS:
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
    if last_z < retract - _tol.EPS:
        add("retract", last_x, last_y, retract)
    tpv._add_rapid(moves, last_x, last_y, clearance)
    tpv._audit_rapids(moves, retract, clearance)
    summary = op.computed_summary(params, tool, ctx, setup=setup)
    warnings = list(summary.get("warnings", [])) + warnings
    flute = float(tool.get("flute_length", 0.0) or 0.0)
    depth = max(0.0, mesh.zmax - mesh.zmin)
    if flute > 0.0 and depth > flute + _tol.EPS:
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
                        tol: float = 2e-3, slopes_out: list | None = None
                        ) -> tuple[list[list[tuple[float, float]]], list[str]]:
    """Seção da malha em z encadeada em laços fechados.

    ``slopes_out`` (opcional) recebe, por laço, a inclinação (graus) da face de
    origem de cada ponto — usada para o afastamento exato da ferramenta.
    """
    warnings: list[str] = []
    segments: list[tuple[tuple[float, float], tuple[float, float]]] = []
    seg_slopes: list[float] = []
    for n_tri, tri in enumerate(mesh.triangles):
        if n_tri % 500 == 0:
            _tick()
        a, b, c = tri
        ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        nl = math.sqrt(nx * nx + ny * ny + nz * nz)
        if nl <= 1e-14:
            continue
        slope = math.degrees(math.acos(min(1.0, abs(nz) / nl)))
        if slope < min_slope - _tol.POINT or slope > max_slope + _tol.POINT:
            continue
        zs = [a[2], b[2], c[2]]
        if z < min(zs) - _tol.EPS or z > max(zs) + _tol.EPS:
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
            seg_slopes.append(slope)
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
        chain_sl = [seg_slopes[i], seg_slopes[i]]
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
                    chain_sl.append(seg_slopes[j])
                    used[j] = True
                    grown = True
                    break
                if math.hypot(b[0] - end[0], b[1] - end[1]) <= tol * 5:
                    chain.append(a)
                    chain_sl.append(seg_slopes[j])
                    used[j] = True
                    grown = True
                    break
        if len(chain) >= 3:
            if math.hypot(chain[0][0] - chain[-1][0], chain[0][1] - chain[-1][1]) <= tol * 10:
                chain.pop()
                chain_sl.pop()
                loops.append(chain)
                if slopes_out is not None:
                    slopes_out.append(chain_sl)
            else:
                warnings.append("Um laço de waterline ficou aberto e foi ignorado.")
    return loops, warnings


def _refine_waterline_loop(eff_loop: list[tuple[float, float]], sec_loop: list[tuple[float, float]],
                           sec_slopes: list[float], cutter: base.Cutter, mesh: base.Mesh,
                           z_eff: float) -> list[tuple[float, float]]:
    """Aproxima o laço da parede inclinada até o contato exato.

    O offset pelo raio inteiro só é exato em parede vertical; numa face com
    inclinação θ o centro fica a ``raio reto + raio de canto · tan(θ/2)`` da
    seção. Cada ponto ajustado é conferido pelo drop-cutter (sem invasão).
    """
    rc = cutter.radius - cutter.flat_radius
    if rc <= _tol.EPS or not sec_loop or len(sec_slopes) != len(sec_loop):
        return eff_loop
    out: list[tuple[float, float]] = []
    for vx, vy in eff_loop:
        k = min(range(len(sec_loop)), key=lambda i: (sec_loop[i][0] - vx) ** 2 + (sec_loop[i][1] - vy) ** 2)
        qx, qy = sec_loop[k]
        dist = math.hypot(vx - qx, vy - qy)
        theta = math.radians(max(0.0, min(90.0, float(sec_slopes[k]))))
        need = cutter.flat_radius + rc * math.tan(theta / 2.0)
        shift = dist - need
        if shift <= _tol.LINEAR or dist <= _tol.EPS:
            out.append((vx, vy))
            continue
        ux, uy = (qx - vx) / dist, (qy - vy) / dist
        placed = (vx, vy)
        for frac in (1.0, 0.5):
            cx, cy = vx + ux * shift * frac, vy + uy * shift * frac
            if base.drop_cutter(mesh, cutter, cx, cy) <= z_eff + 1e-3:
                placed = (cx, cy)
                break
        out.append(placed)
    return out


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
    if top - bottom <= _tol.EPS:
        raise ToolpathError("A faixa de altura do waterline é inválida (topo <= fundo).")
    levels = tpv._depth_levels(
        top, bottom, multiple, max_stepdown,
        float(passes_cfg.get("finish_depth", 0.0) or 0.0),
        int(passes_cfg.get("finish_depth_passes", 0) or 0),
    )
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
    used_ocl = False
    for z_real in levels:
        z_eff = base.waterline_z(z_real, stock_s)
        if z_eff <= mesh.zmin + 1e-3 or z_eff >= mesh.zmax - 1e-3:
            # Nos extremos a seção degrada em arestas/faces; o contorno de parede não existe.
            continue
        loops = None
        lw: list[str] = []
        # OpenCamLib quando instalado (faixa de inclinação total; com filtro de
        # inclinação usa-se a seção filtrada própria para respeitar o intervalo).
        if min_slope <= _tol.POINT and max_slope >= 89.999:
            ocl_loops = base.waterline_ocl(mesh, cutter, z_eff)
            if ocl_loops is not None:
                loops = ocl_loops
                used_ocl = True
        sec_slopes: list[list[float]] = []
        if loops is None:
            loops, lw = _mesh_section_loops(mesh, z_eff, min_slope, max_slope, slopes_out=sec_slopes)
        warnings.extend(lw)
        for li, loop in enumerate(loops):
            loop_sl = sec_slopes[li] if li < len(sec_slopes) else []
            area = tpv._signed_area(loop)
            if abs(area) <= _tol.POINT:
                continue
            ccw = area > 0.0
            if ccw != want_ccw:
                loop = list(reversed(loop))
                loop_sl = list(reversed(loop_sl))
            if used_ocl:
                eff_loop = list(loop)
            else:
                try:
                    eff_loop = tpv.offset_contour(loop, cutter.radius)
                except ToolpathError:
                    warnings.append("Um laço de waterline não pôde ser deslocado pelo raio da ferramenta e foi ignorado.")
                    continue
            if not eff_loop:
                continue
            if not used_ocl:
                eff_loop = _refine_waterline_loop(eff_loop, loop, loop_sl, cutter, mesh, z_eff)
            if (tpv._signed_area(eff_loop) > 0.0) != want_ccw:
                eff_loop = list(reversed(eff_loop))
            # Só onde a ferramenta alcança este nível por cima (3 eixos): sob um
            # rebaixo/aba a seção existe, mas a haste atravessaria a peça.
            def _reach(x: float, y: float, zz: float = z_eff) -> bool:
                return base.drop_cutter(mesh, cutter, x, y) <= zz + 1e-3
            paths: list[tuple[list[tuple[float, float]], bool]]
            if all(_reach(px, py) for px, py in eff_loop):
                paths = [(eff_loop, True)]
            else:
                runs = _clip_loop_valid(eff_loop, _reach, step=max(0.2, min(1.0, cutter.radius / 3.0)))
                paths = [(r, False) for r in runs if len(r) >= 2]
                if not paths:
                    continue
                warnings.append("Waterline: trechos sob rebaixo/aba da peça (inalcançáveis por cima) foram omitidos.")
            for eff_loop, closed in paths:
                start = eff_loop[0]
                can_link = (keep_down and initialized and abs(last_z - z_real) < _tol.EPS
                            and math.hypot(start[0] - last_x, start[1] - last_y) <= keep_dist + _tol.EPS)
                if can_link:
                    z_link = min(retract, last_z + keep_lift)
                    if abs(z_link - last_z) > _tol.EPS:
                        tpv._add_move(moves, "link", last_x, last_y, z_link)
                    tpv._add_move(moves, "link", start[0], start[1], z_link)
                    tpv._add_move(moves, "plunge", start[0], start[1], z_real)
                else:
                    if not initialized:
                        tpv._add_rapid(moves, start[0], start[1], clearance)
                        initialized = True
                    tpv._add_rapid(moves, start[0], start[1], retract)
                    if retract > z_real + _tol.EPS:
                        tpv._add_move(moves, "plunge", start[0], start[1], z_real)
                prev = start
                tpv._add_move(moves, "cut", start[0], start[1], z_real)
                for q in (eff_loop[1:] + [eff_loop[0]] if closed else eff_loop[1:]):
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
    if last_z < retract - _tol.EPS:
        tpv._add_move(moves, "retract", last_x, last_y, retract)
    tpv._add_rapid(moves, last_x, last_y, clearance)
    tpv._audit_rapids(moves, retract, clearance)
    summary = op.computed_summary(params, tool, ctx, setup=setup)
    warnings = list(dict.fromkeys(list(summary.get("warnings", [])) + warnings))
    return {
        "kind": "mill_3d_waterline", "moves": moves, "warnings": warnings,
        "levels": [round(z, 4) for z in levels], "passes": len(levels), "loops": total_loops,
        "cut_length": round(cut_length, 3), "origin": [round(v, 4) for v in origin],
        "cutter_kind": cutter.kind, "stock_allowance": stock_s,
        "waterline_range": [min_slope, max_slope],
        "backend": "opencamlib" if used_ocl else "fcam",
    }


# D4/D5 entram nas etapas seguintes.


def _flat_z_levels(mesh: base.Mesh, allowance: float) -> list[float]:
    levels: set[float] = set()
    for tri in mesh.triangles:
        a, b, c = tri
        ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
        nz = ux * vy - uy * vx
        nl = math.sqrt((uy * vz - uz * vy) ** 2 + (uz * vx - ux * vz) ** 2 + nz * nz)
        if nl > 1e-14 and abs(nz) / nl > 0.9:
            for p in tri:
                levels.add(round(p[2] + allowance, 3))
    return sorted(levels, reverse=True)


def _clip_loop_valid(points: list[tuple[float, float]], valid_fn, step: float,
                     closed: bool = True) -> list[list[tuple[float, float]]]:
    """Recorta um percurso em trechos contínuos válidos (sem atravessar material)."""
    if len(points) < 2:
        return []
    # amostra o perímetro em passos pequenos
    samples: list[tuple[float, float]] = []
    names: list[bool] = []
    pts = list(points)
    if closed and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) > 1e-7:
        pts.append(pts[0])
    for i in range(len(pts) - 1):
        ax, ay = pts[i]
        bx, by = pts[i + 1]
        L = math.hypot(bx - ax, by - ay)
        n = max(1, int(math.ceil(L / max(0.05, step))))
        for j in range(n):
            t = j / n
            q = (ax + (bx - ax) * t, ay + (by - ay) * t)
            samples.append(q)
            names.append(bool(valid_fn(q[0], q[1])))
    if not closed and pts:
        samples.append(pts[-1])
        names.append(bool(valid_fn(pts[-1][0], pts[-1][1])))
    if not samples:
        return []
    # encontra transições válido/inválido e refina por bisseção nas arestas amostradas
    refined: list[tuple[float, float, bool]] = []
    n = len(samples)
    pairs = range(n) if closed else range(n - 1)
    for i in pairs:
        p = samples[i]
        q = samples[(i + 1) % n]
        vp = names[i]
        vq = names[(i + 1) % n]
        refined.append((p[0], p[1], vp))
        if vp != vq:
            lo, hi = 0.0, 1.0
            for _ in range(7):
                mid = (lo + hi) / 2
                mx = p[0] + (q[0] - p[0]) * mid
                my = p[1] + (q[1] - p[1]) * mid
                vm = bool(valid_fn(mx, my))
                if vm == vp:
                    lo = mid
                else:
                    hi = mid
            b = (p[0] + (q[0] - p[0]) * hi, p[1] + (q[1] - p[1]) * hi)
            refined.append((b[0], b[1], vq))
    if not closed and samples:
        refined.append((samples[-1][0], samples[-1][1], names[-1]))
    # junta runs válidos
    runs: list[list[tuple[float, float]]] = []
    cur: list[tuple[float, float]] = []
    for x, y, ok in refined:
        if ok:
            cur.append((x, y))
        else:
            if len(cur) >= 2:
                runs.append(cur)
            cur = []
    if len(cur) >= 2:
        runs.append(cur)
    # no laço fechado, une primeiro e último trecho se ambos válidos
    if closed and refined and refined[0][2] and refined[-1][2] and len(runs) >= 2:
        first = runs[0]
        last = runs[-1]
        if math.hypot(first[0][0] - refined[0][0], first[0][1] - refined[0][1]) < _tol.POINT and \
           math.hypot(last[-1][0] - refined[-1][0], last[-1][1] - refined[-1][1]) < _tol.POINT:
            runs = [last + first] + runs[1:-1]
    return [r for r in runs if len(r) >= 2]


def generate_roughing_toolpath(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    """D4: desbaste 3D por níveis Z — região = fronteira/bruto menos seção da peça com sobremetal."""
    doc, setup, tool, params, ctx, heights, mesh, origin = ws.prepare(operation, doc)
    passes_cfg = params.get("passes", {})
    geom_cfg = params.get("geometry", {})
    linking = params.get("linking", {})
    stock_s = max(0.0, float(passes_cfg.get("stock_3d", 0.0) or 0.0))
    cutter = base.cutter_from_tool(tool, stock_s)
    tool_radius = float(tool.get("diameter", 0.0)) / 2.0
    if tool_radius <= 0.0:
        raise ToolpathError("A ferramenta do desbaste 3D tem diâmetro zero.")
    pct = float(passes_cfg.get("rough_stepover", 50.0) or 50.0)
    if not (1.0 <= pct <= 90.0):
        raise ToolpathError("O passo do desbaste 3D precisa estar entre 1% e 90% do diâmetro da ferramenta.")
    stepover = max(0.2, 2.0 * tool_radius * pct / 100.0)
    multiple = bool(passes_cfg.get("multiple_depths", True))
    max_stepdown = float(passes_cfg.get("max_stepdown", 0.0) or 0.0)
    top = float(heights["top"])
    bottom_param = float(heights["bottom"])
    bottom_safe = max(mesh.zmin + stock_s, bottom_param + stock_s) if bottom_param <= mesh.zmin + _tol.POINT else min(bottom_param, mesh.zmax)
    if top - bottom_safe <= _tol.EPS:
        bottom_safe = mesh.zmin + stock_s
    if top <= bottom_safe + _tol.EPS:
        top = mesh.zmax
    levels_main = tpv._depth_levels(
        top, bottom_safe, multiple, max_stepdown,
        float(passes_cfg.get("finish_depth", 0.0) or 0.0),
        int(passes_cfg.get("finish_depth_passes", 0) or 0),
    )
    levels_all = set(round(float(z), 4) for z in levels_main)
    for zf in _flat_z_levels(mesh, stock_s):
        if bottom_safe - 1e-3 <= zf <= top + 1e-3:
            levels_all.add(round(zf, 4))
    levels = sorted(levels_all, reverse=True)
    clearance = float(heights["clearance"])
    retract = float(heights["retract"])
    direction = str(geom_cfg.get("direction", "climb") or "climb")
    boundary_regs = ws.boundary_regions(operation, setup, ctx, params, tool_radius, doc)
    min_x, max_x, min_y, max_y = ws.regions_bounds(boundary_regs)
    # Padrão por nível (como na Cavidade 2D); "adaptive" mantém o comportamento antigo.
    rough_pattern = str(passes_cfg.get("rough_pattern", "adaptive") or "adaptive")
    if rough_pattern not in op.ROUGH_3D_PATTERNS:
        rough_pattern = "adaptive"
    rough_start = str(passes_cfg.get("pocket_start", "outside_in") or "outside_in")
    try:
        rough_angle = float(passes_cfg.get("pocket_angle", 0.0) or 0.0)
    except (TypeError, ValueError):
        rough_angle = 0.0
    raster = rough_pattern in ("zigzag", "parallel")
    # Pré-furo existente: o "Ponto de entrada" (Ligações) indica onde já há um furo.
    hole_xy: tuple[float, float] | None = None
    _entry = linking.get("entry") if isinstance(linking.get("entry"), dict) else {}
    if str(_entry.get("mode", "auto")) in ("absolute", "point"):
        try:
            hole_xy = (float(_entry.get("x", 0.0)), float(_entry.get("y", 0.0)))  # WCS
        except (TypeError, ValueError):
            hole_xy = None
    helix_d = max(1.0, float(linking.get("helix_diameter", 6.0) or 6.0))
    helix_r = max(0.3, min(tool_radius * 0.5, helix_d / 2.0, stepover * 0.45))
    ramp_height = max(0.5, min(max_stepdown if max_stepdown > 0 else 2.0, 3.0))
    moves: list[dict[str, Any]] = []
    warnings: list[str] = []
    cut_length = 0.0
    total_loops = 0
    passes_count = 0
    initialized = False
    area_backend_levels = 0
    try:
        from .. import area_adaptive as _area_mod
        _area_available = _area_mod.available()
    except Exception:
        _area_mod = None
        _area_available = False
    _area_warned = False
    _area_cache: dict[Any, list[list[tuple[float, float]]]] = {}

    _drop_cache: dict[tuple[float, float], float] = {}

    def drop_real(x: float, y: float) -> float:
        # O contato não depende do nível Z: o mesmo XY reaparece entre níveis e
        # nas bisseções do recorte; o cache evita refazer o drop-cutter.
        key = (round(x, 4), round(y, 4))
        z = _drop_cache.get(key)
        if z is None:
            if len(_drop_cache) > 400000:
                _drop_cache.clear()
            z = base.effective_to_real(base.drop_cutter(mesh, cutter, x, y), stock_s)
            _drop_cache[key] = z
        return z

    def valid_at(z: float, x: float, y: float) -> bool:
        if not ws.point_in_regions(x, y, boundary_regs):
            return False
        return z >= drop_real(x, y) - 1e-3

    cache_loops: dict[float, tuple[list[list[tuple[float, float]]], list[int]]] = {}

    def void_and_island_loops(z: float):
        key = round(z, 4)
        if key in cache_loops:
            return cache_loops[key]
        loops, _w = _mesh_section_loops(mesh, z, 0.0, 90.0)
        if not loops:
            cache_loops[key] = ([], [])
            return ([], [])
        areas = [abs(tpv._signed_area(lp)) for lp in loops]
        info = []
        for i, lp in enumerate(loops):
            cx = sum(p[0] for p in lp) / len(lp)
            cy = sum(p[1] for p in lp) / len(lp)
            depth = 0
            for j, other in enumerate(loops):
                if i == j or areas[j] <= areas[i] + _tol.POINT:
                    continue
                if tpv._point_in_polygon((cx, cy), other):
                    depth += 1
            info.append((areas[i], depth))
        cache_loops[key] = (loops, [d for _a, d in info])
        return cache_loops[key]

    def add_rapid(x: float, z: float, y: float = 0.0) -> None:
        moves.append({"type": "rapid", "x": round(float(x), 4), "y": round(float(y), 4), "z": round(float(z), 4)})

    level_plan: list[tuple[float, list[list[tuple[float, float]]]]] = []
    for z in levels:
        candidates: list[list[tuple[float, float]]] = []
        # Seções da peça no nível: paredes de vazios (ímpares) e ilhas (pares >= 2).
        loops_z, depths_z = void_and_island_loops(z)
        if raster:
            runs_this_level = _raster_level_runs(
                boundary_regs, loops_z, depths_z, z, valid_at, stepover, rough_angle,
                rough_pattern == "zigzag", tool_radius + stock_s + 0.05)
            area_level_runs = []
        else:
            has_void = any((depth % 2) == 1 for depth in depths_z)
            outer_extra = (min_x < mesh.xmin - 1e-3 or max_x > mesh.xmax + 1e-3
                           or min_y < mesh.ymin - 1e-3 or max_y > mesh.ymax + 1e-3)
            # Sem vazios nem bruto sobrando, verifica rapidamente se há alguma região válida
            # no nível (ex.: abaixo do fundo de uma cavidade o bloco é sólido).
            if not has_void and not outer_extra:
                coarse_ok = False
                for i in range(11):
                    gx = min_x + (max_x - min_x) * i / 10.0
                    for j in range(11):
                        gy = min_y + (max_y - min_y) * j / 10.0
                        if valid_at(z, gx, gy):
                            coarse_ok = True
                            break
                    if coarse_ok:
                        break
                if not coarse_ok:
                    continue
            # Offsets a partir da fronteira/bruto (Lote 0): usados para desbaste externo
            # ou quando o bruto é maior que a peça; em cavidades fechadas os offsets dos
            # vazios já cobrem a região.
            if not has_void or outer_extra:
                for reg in boundary_regs:
                    for outer in [reg["outer_eff"]] + list(reg.get("islands_eff", [])):
                        d = 0.0
                        for _k in range(500):
                            try:
                                lp = tpv.offset_contour(outer, -d) if d > 0.0 else list(outer)
                            except ToolpathError:
                                break
                            if len(lp) < 3 or abs(tpv._signed_area(lp)) <= _tol.POINT:
                                break
                            candidates.append(lp)
                            d += stepover
            # P5: para cavidades (vazios) usa o area.Adaptive2d nativo do FreeCAD.
            area_level_runs: list[list[tuple[float, float]]] = []
            if _area_available and _area_mod is not None and has_void and rough_pattern == "adaptive":
                try:
                    for vi, (lp, depth) in enumerate(zip(loops_z, depths_z)):
                        if depth % 2 != 1:
                            continue
                        # ilhas filhas diretas do vazio (aninhamento imediatamente interno)
                        cx_v = sum(p[0] for p in lp) / len(lp)
                        cy_v = sum(p[1] for p in lp) / len(lp)
                        isl_children: list[list[tuple[float, float]]] = []
                        for j, (lp2, d2) in enumerate(zip(loops_z, depths_z)):
                            if j == vi or d2 != depth + 1:
                                continue
                            cx2 = sum(p[0] for p in lp2) / len(lp2)
                            cy2 = sum(p[1] for p in lp2) / len(lp2)
                            if tpv._point_in_polygon((cx2, cy2), lp):
                                isl_children.append(lp2)
                        # A seção XY se repete em vários níveis Z: calcula uma vez
                        # por geometria/parâmetros e reaproveita os percursos 2D.
                        def _loop_key(loop: list[tuple[float, float]]) -> tuple:
                            return tuple((round(float(q[0]), 4), round(float(q[1]), 4)) for q in loop)
                        key = (
                            _loop_key(lp), tuple(_loop_key(isl) for isl in isl_children),
                            round(float(pct), 4), round(float(stock_s), 4),
                            round(float(params.get("passes", {}).get("tolerance", 0.01) or 0.01), 4),
                        )
                        cached_runs = _area_cache.get(key)
                        if cached_runs is None:
                            area_res = _area_mod.compute_adaptive_paths(
                                lp, isl_children,
                                tool_diameter=2.0 * tool_radius,
                                stepover_factor=max(0.01, min(0.95, pct / 100.0)),
                                tolerance=max(0.001, float(params.get("passes", {}).get("tolerance", 0.01) or 0.01)),
                                # pequena margem de segurança para não raspar parede/ilha
                                stock_to_leave=stock_s + 0.05,
                                helix_diameter=helix_d,
                                keep_tool_down_ratio=3.0,
                            )
                            cached_runs = []
                            for r in area_res.get("results", []):
                                for pth in r.get("paths", []):
                                    if pth.get("kind") != "cut":
                                        continue
                                    pts = [(float(q[0]), float(q[1])) for q in pth.get("points", [])]
                                    if len(pts) >= 2:
                                        cached_runs.append(pts)
                            _area_cache[key] = cached_runs
                        area_level_runs.extend(cached_runs)
                    if area_level_runs:
                        area_backend_levels += 1
                except Exception as exc:
                    if not _area_warned:
                        warnings.append(f"area.Adaptive2d falhou no desbaste 3D ({exc}); usando offsets próprios.")
                        _area_warned = True
                    area_level_runs = []
            if area_level_runs:
                candidates.extend(area_level_runs)
            else:
                for lp, depth in zip(loops_z, depths_z):
                    if depth % 2 == 1:
                        try:
                            base_lp = tpv.offset_contour(lp, -(tool_radius + stock_s + 0.05))
                        except ToolpathError:
                            continue
                        d = 0.0
                        for _k in range(500):
                            try:
                                cand = tpv.offset_contour(base_lp, -d) if d > 0.0 else base_lp
                            except ToolpathError:
                                break
                            if len(cand) < 3 or abs(tpv._signed_area(cand)) <= _tol.POINT:
                                break
                            candidates.append(cand)
                            d += stepover
                    elif depth >= 2:
                        try:
                            base_lp = tpv.offset_contour(lp, tool_radius + stock_s + 0.05)
                        except ToolpathError:
                            continue
                        # Limita a expansão ao contorno pai (vazio que contém a ilha).
                        cx = sum(p[0] for p in lp) / len(lp)
                        cy = sum(p[1] for p in lp) / len(lp)
                        parent = None
                        parent_area = float("inf")
                        for lp2, d2 in zip(loops_z, depths_z):
                            if d2 != depth - 1:
                                continue
                            try:
                                a2 = abs(tpv._signed_area(lp2))
                            except Exception:
                                continue
                            if a2 < parent_area and tpv._point_in_polygon((cx, cy), lp2):
                                parent = lp2
                                parent_area = a2
                        if parent is not None:
                            pxs = [q[0] for q in parent]
                            pys = [q[1] for q in parent]
                            pxmin, pxmax, pymin, pymax = min(pxs), max(pxs), min(pys), max(pys)
                        else:
                            pxmin, pxmax, pymin, pymax = min_x, max_x, min_y, max_y
                        d = 0.0
                        for _k in range(200):
                            try:
                                cand = tpv.offset_contour(base_lp, d) if d > 0.0 else base_lp
                            except ToolpathError:
                                break
                            if len(cand) < 3:
                                break
                            xs = [p[0] for p in cand]
                            ys = [p[1] for p in cand]
                            if (min(xs) < pxmin - 0.5 or max(xs) > pxmax + 0.5
                                    or min(ys) < pymin - 0.5 or max(ys) > pymax + 0.5):
                                break
                            candidates.append(cand)
                            d += stepover
            # Percursos do area.Adaptive2d já respeitam parede/ilha/sobremetal no
            # nível (não precisam ser reamostrados ponto a ponto pelo drop-cutter).
            if rough_pattern != "adaptive" and rough_start == "inside_out":
                # Do centro para fora: laços mais afastados das paredes primeiro.
                candidates = list(reversed(candidates))
            runs_this_level: list[list[tuple[float, float]]] = [
                run for run in area_level_runs if len(run) >= 2
            ]
            area_run_ids = {id(lp) for lp in area_level_runs}
            for lp in candidates:
                if id(lp) in area_run_ids:
                    continue
                runs = _clip_loop_valid(lp, lambda x, y, zz=z: valid_at(zz, x, y),
                                        step=max(0.1, min(0.8, stepover / 3.0)))
                for run in runs:
                    if len(run) >= 2:
                        runs_this_level.append(run)
            if rough_pattern == "spiral" and len(runs_this_level) > 1:
                runs_this_level = _spiral_join_runs(
                    runs_this_level, lambda x, y, zz=z: valid_at(zz, x, y), stepover)
        if not runs_this_level:
            continue
        level_plan.append((z, runs_this_level))

    # Pré-furo indicado sobre a peça (ponto inválido no nível mais fundo): avisa
    # e entra em hélice nos níveis em que a descida reta tocaria o modelo.
    # O pré-furo é indicado pelo usuário: pode ficar fora da fronteira (ex.:
    # no canto do contorno); só não pode tocar a peça (drop-cutter).
    def _free(zz: float, x: float, y: float) -> bool:
        return zz >= drop_real(x, y) - 1e-3

    if hole_xy is not None and level_plan and not _free(level_plan[-1][0], hole_xy[0], hole_xy[1]):
        warnings.append("Pré-furo: no ponto indicado a ferramenta tocaria a peça nos níveis mais "
                        "fundos; nesses níveis a entrada é helicoidal.")

    def _seg_ok(zz: float, a: tuple[float, float], b: tuple[float, float]) -> bool:
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        n = max(1, int(math.ceil(L / max(0.2, stepover / 3.0))))
        return all(_free(zz, a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n)
                   for k in range(n + 1))

    for z, runs_this_level in level_plan:
        if hole_xy is not None and runs_this_level:
            # Começa o nível pelo trecho mais perto do pré-furo, a partir do
            # ponto mais próximo (laço fechado gira; aberto inverte se preciso).
            hx0, hy0 = hole_xy

            def _d2(q: tuple[float, float]) -> float:
                return (q[0] - hx0) ** 2 + (q[1] - hy0) ** 2
            bi = min(range(len(runs_this_level)), key=lambda i: min(_d2(q) for q in runs_this_level[i]))
            run0 = list(runs_this_level[bi])
            k = min(range(len(run0)), key=lambda i: _d2(run0[i]))
            closed0 = math.hypot(run0[0][0] - run0[-1][0], run0[0][1] - run0[-1][1]) <= max(1.0, stepover / 2.0)
            if closed0 and k:
                body = run0[:-1] if math.hypot(run0[0][0] - run0[-1][0], run0[0][1] - run0[-1][1]) <= 1e-3 else run0
                kk = min(k, len(body) - 1)
                run0 = body[kk:] + body[:kk] + [body[kk]]
            elif not closed0 and _d2(run0[-1]) < _d2(run0[0]):
                run0 = run0[::-1]
            runs_this_level = [run0] + [r for i, r in enumerate(runs_this_level) if i != bi]
        passes_count += 1
        first_run_level = True
        for run in runs_this_level:
            sx, sy = run[0]
            if (first_run_level and hole_xy is not None and _free(z, hole_xy[0], hole_xy[1])
                    and _seg_ok(z, hole_xy, (sx, sy))):
                # Entrada pelo pré-furo: desce reto no furo e vai em avanço ao trecho.
                first_run_level = False
                hx, hy = hole_xy
                if not initialized:
                    add_rapid(hx, clearance, hy)
                    initialized = True
                add_rapid(hx, retract, hy)
                moves.append({"type": "plunge", "x": round(hx, 4), "y": round(hy, 4), "z": round(z, 4),
                              "pre_drill": True})
                moves.append({"type": "cut", "x": round(sx, 4), "y": round(sy, 4), "z": round(z, 4)})
                cut_length += math.hypot(sx - hx, sy - hy)
                prev = (sx, sy)
                for qx, qy in run[1:]:
                    moves.append({"type": "cut", "x": round(qx, 4), "y": round(qy, 4), "z": round(z, 4)})
                    cut_length += math.hypot(qx - prev[0], qy - prev[1])
                    prev = (qx, qy)
                moves.append({"type": "retract", "x": round(prev[0], 4), "y": round(prev[1], 4),
                              "z": round(retract, 4)})
                total_loops += 1
                continue
            if not initialized:
                add_rapid(sx, clearance, sy)
                initialized = True
            add_rapid(sx, retract, sy)
            # Entrada helicoidal no primeiro trecho do nível.
            if first_run_level:
                first_run_level = False
                # Centro da hélice: o círculo inteiro tem que ser posição válida
                # (antes só o centro era conferido e a hélice entrava na parede).
                def _helix_fits(hcx: float, hcy: float) -> bool:
                    return all(valid_at(z, hcx + helix_r * math.cos(2.0 * math.pi * k / 16),
                                        hcy + helix_r * math.sin(2.0 * math.pi * k / 16))
                               for k in range(16)) and valid_at(z, hcx, hcy)
                cands = [run[len(run) // 2]] + [run[int(len(run) * f)] for f in (0.25, 0.75, 0.1, 0.9)] + [run[0]]
                center = next(((c[0], c[1]) for c in cands if _helix_fits(c[0], c[1])), None)
                if center is None:
                    # Nenhum lugar para a hélice: desce reto no início do trecho.
                    moves.append({"type": "plunge", "x": round(sx, 4), "y": round(sy, 4), "z": round(z, 4)})
                    prev = (sx, sy)
                    for qx, qy in run[1:]:
                        moves.append({"type": "cut", "x": round(qx, 4), "y": round(qy, 4), "z": round(z, 4)})
                        cut_length += math.hypot(qx - prev[0], qy - prev[1])
                        prev = (qx, qy)
                    moves.append({"type": "retract", "x": round(prev[0], 4), "y": round(prev[1], 4),
                                  "z": round(retract, 4)})
                    total_loops += 1
                    continue
                cx, cy = center
                # começa na borda da hélice
                z_entry = min(retract, z + ramp_height)
                hx, hy = cx + helix_r, cy
                add_rapid(hx, retract, hy)
                if retract > z_entry + _tol.EPS:
                    moves.append({"type": "plunge", "x": round(hx, 4), "y": round(hy, 4), "z": round(z_entry, 4)})
                turns = 1.5
                steps = 24
                for i in range(1, steps + 1):
                    frac = i / steps
                    ang = 2.0 * math.pi * turns * frac
                    px, py = cx + helix_r * math.cos(ang), cy + helix_r * math.sin(ang)
                    pz = z_entry + (z - z_entry) * frac
                    moves.append({"type": "ramp", "x": round(px, 4), "y": round(py, 4), "z": round(pz, 4)})
                    cut_length += math.hypot(px - hx, py - hy)
                    hx, hy = px, py
                # liga ao início do trecho (já no nível z, em avanço)
                moves.append({"type": "cut", "x": round(sx, 4), "y": round(sy, 4), "z": round(z, 4)})
                cut_length += math.hypot(sx - hx, sy - hy)
            else:
                moves.append({"type": "plunge", "x": round(sx, 4), "y": round(sy, 4), "z": round(z, 4)})
            prev = (sx, sy)
            for qx, qy in run[1:]:
                moves.append({"type": "cut", "x": round(qx, 4), "y": round(qy, 4), "z": round(z, 4)})
                cut_length += math.hypot(qx - prev[0], qy - prev[1])
                prev = (qx, qy)
            moves.append({"type": "retract", "x": round(prev[0], 4), "y": round(prev[1], 4), "z": round(retract, 4)})
            total_loops += 1
    if not initialized:
        raise ToolpathError("Nenhum percurso de desbaste 3D foi gerado (região vazia ou altura inválida).")
    last = moves[-1]
    tpv._add_rapid(moves, last["x"], last["y"], clearance)
    tpv._audit_rapids(moves, retract, clearance)
    summary = op.computed_summary(params, tool, ctx, setup=setup)
    warnings = list(summary.get("warnings", [])) + warnings
    flute = float(tool.get("flute_length", 0.0) or 0.0)
    depth = max(0.0, top - bottom_safe)
    if flute > 0.0 and depth > flute + _tol.EPS:
        warnings.append(
            f"A profundidade do desbaste 3D ({depth:.2f} mm) passa do comprimento de corte da ferramenta ({flute:.2f} mm)."
        )
    return {
        "kind": "mill_3d_roughing", "moves": moves, "warnings": warnings,
        "levels": [round(z, 4) for z in levels], "passes": passes_count, "loops": total_loops,
        "cut_length": round(cut_length, 3), "origin": [round(v, 4) for v in origin],
        "cutter_kind": cutter.kind, "stock_allowance": stock_s,
        "pre_drill_point": ([round(hole_xy[0], 4), round(hole_xy[1], 4)] if hole_xy is not None else None),
        "roughing_backend": "area" if area_backend_levels else "offsets",
        "area_levels": area_backend_levels,
    }


def _spiral_join_runs(runs: list[list[tuple[float, float]]], ok: Any,
                      stepover: float) -> list[list[tuple[float, float]]]:
    """Espiral: emenda cada laço fechado no seguinte (sem subir a ferramenta).

    O laço seguinte começa no ponto mais perto do fim do anterior; a ligação
    só é feita se for curta (até ~2 passos) e toda em posição válida. Senão o
    laço começa um trecho novo (com retração), como no Deslocamento.
    """
    def closed(run: list[tuple[float, float]]) -> bool:
        # Laço inteiro válido volta do recorte sem o ponto de fechamento (a
        # última amostra fica a ~1 passo de amostragem do início).
        return (len(run) >= 3
                and math.hypot(run[0][0] - run[-1][0], run[0][1] - run[-1][1]) <= max(1.0, stepover / 2.0)
                and link_ok(run[-1], run[0]))

    def link_ok(a: tuple[float, float], b: tuple[float, float]) -> bool:
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        if L > 2.2 * stepover:
            return False
        n = max(1, int(math.ceil(L / max(0.1, stepover / 4.0))))
        return all(ok(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(n + 1))

    out: list[list[tuple[float, float]]] = []
    for run in runs:
        cur = list(run)
        if out and closed(cur):
            end = out[-1][-1]
            gap = math.hypot(cur[0][0] - cur[-1][0], cur[0][1] - cur[-1][1])
            body = cur[:-1] if gap <= 1e-3 else cur
            i = min(range(len(body)), key=lambda k: (body[k][0] - end[0]) ** 2 + (body[k][1] - end[1]) ** 2)
            rot = body[i:] + body[:i] + [body[i]]
            if link_ok(end, rot[0]):
                out[-1].extend(rot)
                continue
            cur = rot
        out.append(cur)
    return out


def _raster_level_runs(boundary_regs: list[dict[str, Any]], loops_z: list[list[tuple[float, float]]],
                       depths_z: list[int], z: float, valid_at: Any, stepover: float, angle_deg: float,
                       zigzag: bool, wall_clear: float) -> list[list[tuple[float, float]]]:
    """Nível do desbaste 3D em varredura (zigue-zague/paralelo) + contorno das paredes.

    As linhas cobrem a fronteira e são recortadas onde a ferramenta tocaria a
    peça (drop-cutter); depois um passe de contorno em cada seção tira as cristas.
    """
    step = max(0.1, min(0.8, stepover / 3.0))
    runs: list[list[tuple[float, float]]] = []

    def ok(x: float, y: float, zz: float = z) -> bool:
        return valid_at(zz, x, y)

    for reg in boundary_regs:
        chains = tpv.pocket_raster_chains(reg["outer_eff"], list(reg.get("islands_eff", []) or []),
                                          stepover, angle_deg, zigzag)
        for ch in chains:
            for run in _clip_loop_valid(ch, ok, step=step, closed=False):
                if len(run) >= 2:
                    runs.append(run)
    for lp, depth in zip(loops_z, depths_z):
        dist = -wall_clear if depth % 2 == 1 else wall_clear
        try:
            wall = tpv.offset_contour(lp, dist)
        except ToolpathError:
            continue
        if len(wall) < 3:
            continue
        for run in _clip_loop_valid(wall, ok, step=step):
            if len(run) >= 2:
                runs.append(run)
    return runs


def _flat_face_groups(mesh: base.Mesh) -> list[tuple[float, list[list[tuple[float, float]]]]]:
    groups: dict[float, list[tuple[tuple[float, float], tuple[float, float]]]] = {}
    probe = base.Cutter("flat", 0.02)
    for tri in mesh.triangles:
        a, b, c = tri
        ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        nl = math.sqrt(nx * nx + ny * ny + nz * nz)
        if nl <= 1e-14 or abs(nz) / nl < 0.995:
            continue
        if max(a[2], b[2], c[2]) - min(a[2], b[2], c[2]) > 1e-3:
            continue
        z = round((a[2] + b[2] + c[2]) / 3.0, 3)
        # A malha tem as normais forçadas para cima: uma face virada para baixo
        # (fundo do bloco) aparece plana. Só vale se nada da peça estiver acima.
        cx, cy = (a[0] + b[0] + c[0]) / 3.0, (a[1] + b[1] + c[1]) / 3.0
        if base.drop_cutter(mesh, probe, cx, cy) > z + 1e-3:
            continue
        edges = groups.setdefault(z, [])
        for p, q in ((a, b), (b, c), (c, a)):
            ka = (round(p[0], 4), round(p[1], 4))
            kb = (round(q[0], 4), round(q[1], 4))
            if ka == kb:
                continue
            if ka > kb:
                ka, kb = kb, ka
            edges.append((ka, kb))
    result = []
    for z, edges in sorted(groups.items(), reverse=True):
        counts: dict[tuple[tuple[float, float], tuple[float, float]], int] = {}
        for e in edges:
            counts[e] = counts.get(e, 0) + 1
        boundary = [e for e, cnt in counts.items() if cnt == 1]
        if not boundary:
            continue
        # encadeia arestas de contorno em laços
        remaining = list(boundary)
        loops = []
        while remaining:
            a, b = remaining.pop(0)
            chain = [a, b]
            grown = True
            while grown:
                grown = False
                end = chain[-1]
                for i, (p, q) in enumerate(remaining):
                    if math.hypot(p[0] - end[0], p[1] - end[1]) < 1e-3:
                        chain.append(q); remaining.pop(i); grown = True; break
                    if math.hypot(q[0] - end[0], q[1] - end[1]) < 1e-3:
                        chain.append(p); remaining.pop(i); grown = True; break
            if len(chain) >= 4 and math.hypot(chain[0][0] - chain[-1][0], chain[0][1] - chain[-1][1]) < 2e-3:
                loops.append(chain[:-1])
        if loops:
            result.append((z, loops))
    return result


def _line_scan_simple(ax: float, ay: float, bx: float, by: float, angle: float,
                      regions: list[dict[str, Any]]) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    return _line_scan(ax, ay, bx, by, angle, regions)


def _emit_scan_moves(moves: list[dict[str, Any]], regions: list[dict[str, Any]], *,
                     z_fixed: float | None, angle_deg: float, stepover: float,
                     one_way: bool, reverse: bool, clearance: float, retract: float,
                     sample_z_fn=None, keep_down: bool = False, keep_dist: float = 50.0,
                     keep_lift: float = 0.5) -> tuple[float, int, bool]:
    """Gera passes paralelos sobre regiões; se sample_z_fn existir segue a superfície."""
    xmin, xmax, ymin, ymax = ws.regions_bounds(regions)
    angle = math.radians(angle_deg)
    corners = [_rotate_pt(x, y, -angle) for x in (xmin, xmax) for y in (ymin, ymax)]
    rxmin, rxmax = min(p[0] for p in corners), max(p[0] for p in corners)
    rymin, rymax = min(p[1] for p in corners), max(p[1] for p in corners)
    span = rymax - rymin
    n_lines = max(2, int(math.ceil(span / stepover - _tol.EPS)) + 1)
    ys = [rymin + span * i / (n_lines - 1) for i in range(n_lines)]
    cut_length = 0.0
    passes = 0
    last_x = last_y = last_z = 0.0
    for li, yr in enumerate(ys):
        forward = True if one_way else (li % 2 == 0)
        if reverse:
            forward = not forward
        start_r = (rxmin - stepover, yr) if forward else (rxmax + stepover, yr)
        end_r = (rxmax + stepover, yr) if forward else (rxmin - stepover, yr)
        segs = _line_scan(start_r[0], start_r[1], end_r[0], end_r[1], angle, regions)
        for (p0, p1) in segs:
            if sample_z_fn is None:
                pts = [(p0[0], p0[1], float(z_fixed)), (p1[0], p1[1], float(z_fixed))]
                # amostra arestas para manter a linha contínua
                pts = None
                zval = float(z_fixed)
                # _line_scan devolve os trechos já no sentido start_r -> end_r (forward).
                sx, sy = p0
                ex, ey = p1
                connected = False
                if keep_down and last_z != 0.0 and math.hypot(sx - last_x, sy - last_y) <= keep_dist:
                    z_link = min(retract, max(last_z, zval) + keep_lift)
                    if z_link >= last_z - _tol.EPS:
                        tpv._add_move(moves, "link", last_x, last_y, z_link)
                        tpv._add_move(moves, "link", sx, sy, z_link)
                        if z_link > zval + _tol.EPS:
                            tpv._add_move(moves, "plunge", sx, sy, zval)
                        connected = True
                if not connected:
                    tpv._add_rapid(moves, sx, sy, clearance)
                    tpv._add_rapid(moves, sx, sy, retract)
                    if retract > zval + _tol.EPS:
                        tpv._add_move(moves, "plunge", sx, sy, zval)
                tpv._add_move(moves, "cut", ex, ey, zval)
                cut_length += math.hypot(ex - sx, ey - sy)
                last_x, last_y, last_z = ex, ey, zval
                if not keep_down:
                    tpv._add_move(moves, "retract", ex, ey, retract)
                    last_z = retract
                passes += 1
                continue
            # superfície: amostra pontos e chama sample_z_fn
            L = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
            n = max(2, int(math.ceil(L / max(0.5, stepover / 3.0))) + 1)
            pts = []
            for i in range(n + 1):
                t = i / n
                qx, qy = p0[0] + (p1[0] - p0[0]) * t, p0[1] + (p1[1] - p0[1]) * t
                qz = sample_z_fn(qx, qy)
                if qz is not None:
                    pts.append((qx, qy, qz))
            if len(pts) < 2:
                continue
            sx, sy, sz = pts[0]
            connected = False
            if keep_down and last_z != 0.0 and math.hypot(sx - last_x, sy - last_y) <= keep_dist:
                z_link = min(retract, max(last_z, sz) + keep_lift)
                if synced_safe := True:
                    # checa a linha de ligação na altura z_link
                    ok_link = True
                    for i in range(n + 1):
                        t = i / n
                        qx, qy = last_x + (sx - last_x) * t, last_y + (sy - last_y) * t
                        qz = sample_z_fn(qx, qy)
                        if qz is not None and z_link < qz + 0.01:
                            ok_link = False; break
                    if ok_link:
                        tpv._add_move(moves, "link", last_x, last_y, z_link)
                        tpv._add_move(moves, "link", sx, sy, z_link)
                        if z_link > sz + _tol.EPS:
                            tpv._add_move(moves, "plunge", sx, sy, sz)
                        connected = True
            if not connected:
                tpv._add_rapid(moves, sx, sy, clearance)
                tpv._add_rapid(moves, sx, sy, retract)
                if retract > sz + _tol.EPS:
                    tpv._add_move(moves, "plunge", sx, sy, sz)
            prev = (sx, sy, sz)
            for qx, qy, qz in pts[1:]:
                tpv._add_move(moves, "cut", qx, qy, qz)
                cut_length += math.dist(prev, (qx, qy, qz))
                prev = (qx, qy, qz)
            last_x, last_y, last_z = prev
            if not keep_down:
                tpv._add_move(moves, "retract", last_x, last_y, retract)
                last_z = retract
            passes += 1
    return cut_length, passes, True


def generate_horizontal_toolpath(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    doc, setup, tool, params, ctx, heights, mesh, origin = ws.prepare(operation, doc)
    passes_cfg = params.get("passes", {})
    geom_cfg = params.get("geometry", {})
    linking = params.get("linking", {})
    stock_s = max(0.0, float(passes_cfg.get("stock_3d", 0.0) or 0.0))
    tool_radius = float(tool.get("diameter", 0.0)) / 2.0
    stepover = float(passes_cfg.get("stepover", 0.0) or 0.0)
    if stepover <= _tol.EPS:
        raise ToolpathError("O passo lateral do Horizontal 3D precisa ser maior que zero.")
    if stepover > 2.0 * tool_radius + _tol.POINT:
        raise ToolpathError("O passo lateral do Horizontal 3D não pode ser maior que o diâmetro da ferramenta.")
    angle_deg = float(passes_cfg.get("pass_angle", 0.0) or 0.0)
    one_way = str(passes_cfg.get("pass_mode", "zigzag") or "zigzag") == "one_way"
    reverse = str(geom_cfg.get("direction", "climb") or "climb") == "conventional"
    keep_down = bool(linking.get("keep_down", False))
    keep_dist = float(linking.get("keep_down_distance", 50.0) or 50.0)
    keep_lift = float(linking.get("keep_down_lift", 0.5) or 0.5)
    clearance = float(heights["clearance"])
    retract = float(heights["retract"])
    moves: list[dict[str, Any]] = []
    warnings: list[str] = []
    cut_length = 0.0
    faces = _flat_face_groups(mesh)
    if not faces:
        raise ToolpathError("Nenhuma face horizontal (plana) foi encontrada na malha.")
    total_passes = 0
    levels = []
    top = float(heights["top"])
    bottom = float(heights["bottom"])
    for face_z, loops in faces:
        z_cut = face_z + stock_s
        if z_cut > top + 0.5 or z_cut < bottom - 0.5:
            continue
        loops_sorted = sorted(loops, key=lambda p: -abs(tpv._signed_area(p)))
        regions = []
        for lp in loops_sorted:
            inner = []
            try:
                er = tpv.offset_contour(lp, -tool_radius)
            except ToolpathError:
                continue
            if len(er) < 3 or abs(tpv._signed_area(er)) <= _tol.POINT:
                continue
            containing = None
            for reg in regions:
                cx, cy = sum(p[0] for p in lp) / len(lp), sum(p[1] for p in lp) / len(lp)
                if tpv._point_in_polygon((cx, cy), reg["outer_eff"]):
                    containing = reg
                    break
            if containing is None:
                regions.append({"outer_eff": er, "islands_eff": []})
            else:
                containing["islands_eff"].append(er)
        if not regions:
            continue
        # remove ilhas dos passes usando a mesma semântica de regiões
        for reg in regions:
            pass
        cl, pc, _ok = _emit_scan_moves(
            moves, regions, z_fixed=z_cut, angle_deg=angle_deg, stepover=stepover,
            one_way=one_way, reverse=reverse, clearance=clearance, retract=retract,
            keep_down=keep_down, keep_dist=keep_dist, keep_lift=keep_lift,
        )
        cut_length += cl
        total_passes += pc
        levels.append(round(z_cut, 4))
    if total_passes == 0:
        raise ToolpathError("Nenhum passe Horizontal 3D foi gerado dentro da faixa de altura.")
    last = moves[-1]
    tpv._add_rapid(moves, last["x"], last["y"], clearance)
    tpv._audit_rapids(moves, retract, clearance)
    summary = op.computed_summary(params, tool, ctx, setup=setup)
    return {
        "kind": "mill_3d_horizontal", "moves": moves,
        "warnings": list(summary.get("warnings", [])) + warnings,
        "levels": sorted(set(levels), reverse=True), "passes": total_passes,
        "faces": len(levels), "cut_length": round(cut_length, 3),
        "origin": [round(v, 4) for v in origin], "stock_allowance": stock_s,
    }


def _feature_edge_chains(mesh: base.Mesh, min_angle_deg: float):
    edge_map: dict[tuple, list[tuple[Any, tuple[float, float, float]]]] = {}
    for tri in mesh.triangles:
        a, b, c = tri
        ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        nl = math.sqrt(nx * nx + ny * ny + nz * nz)
        if nl <= 1e-14:
            continue
        normal = (nx / nl, ny / nl, nz / nl)
        for p, q in ((a, b), (b, c), (c, a)):
            ka = (round(p[0], 4), round(p[1], 4), round(p[2], 4))
            kb = (round(q[0], 4), round(q[1], 4), round(q[2], 4))
            if ka == kb:
                continue
            key = (ka, kb) if ka < kb else (kb, ka)
            edge_map.setdefault(key, []).append((normal, p if ka < kb else q, q if ka < kb else p))
    feature_segments = []
    for key, items in edge_map.items():
        if len(items) != 2:
            continue
        (n1, p0, p1), (n2, _p, _q) = items
        dot = max(-1.0, min(1.0, n1[0] * n2[0] + n1[1] * n2[1] + n1[2] * n2[2]))
        ang = math.degrees(math.acos(dot))
        if ang >= min_angle_deg:
            feature_segments.append(((float(p0[0]), float(p0[1]), float(p0[2])),
                                     (float(p1[0]), float(p1[1]), float(p1[2]))))
    return feature_segments


def _feature_edge_chains_info(mesh: base.Mesh, min_angle_deg: float):
    """Arestas de canto com classificação convexa/côncava pela diedro assinado."""
    edge_map: dict[tuple, list[tuple[Any, tuple[float, float, float]]]] = {}
    for tri in mesh.triangles:
        a, b, c = tri
        ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        nl = math.sqrt(nx * nx + ny * ny + nz * nz)
        if nl <= 1e-14:
            continue
        normal = (nx / nl, ny / nl, nz / nl)
        for p, q in ((a, b), (b, c), (c, a)):
            ka = (round(p[0], 4), round(p[1], 4), round(p[2], 4))
            kb = (round(q[0], 4), round(q[1], 4), round(q[2], 4))
            if ka == kb:
                continue
            key = (ka, kb) if ka < kb else (kb, ka)
            edge_map.setdefault(key, []).append((normal, p if ka < kb else q, q if ka < kb else p))
    out = []
    for key, items in edge_map.items():
        if len(items) != 2:
            continue
        (n1, p0, p1), (n2, _p, _q) = items
        dot = max(-1.0, min(1.0, n1[0] * n2[0] + n1[1] * n2[1] + n1[2] * n2[2]))
        ang = math.degrees(math.acos(dot))
        if ang < min_angle_deg:
            continue
        # diedro assinado em torno da aresta p0->p1
        cx = n1[1] * n2[2] - n1[2] * n2[1]
        cy = n1[2] * n2[0] - n1[0] * n2[2]
        cz = n1[0] * n2[1] - n1[1] * n2[0]
        ex, ey, ez = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
        sign = cx * ex + cy * ey + cz * ez
        kind = "convex" if sign >= 0.0 else "concave"
        out.append(((float(p0[0]), float(p0[1]), float(p0[2])),
                    (float(p1[0]), float(p1[1]), float(p1[2])), kind))
    return out


def _densify3(pts: list[tuple[float, float, float]], step: float) -> list[tuple[float, float, float]]:
    out = [pts[0]]
    for a, b in zip(pts, pts[1:]):
        n = max(1, int(math.ceil(math.dist(a, b) / step)))
        for k in range(1, n + 1):
            t = k / n
            out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t))
    return out


def generate_pencil_toolpath(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    doc, setup, tool, params, ctx, heights, mesh, origin = ws.prepare(operation, doc)
    passes_cfg = params.get("passes", {})
    stock_s = max(0.0, float(passes_cfg.get("stock_3d", 0.0) or 0.0))
    min_angle = float(passes_cfg.get("pencil_min_angle", 30.0) or 30.0)
    depth = max(0.0, float(passes_cfg.get("pencil_depth", 0.0) or 0.0))
    clearance = float(heights["clearance"])
    retract = float(heights["retract"])
    segments_info = _feature_edge_chains_info(mesh, min_angle)
    # Pencil limpa cantos côncavos; arestas convexas só entram se não houver côncavas.
    concave_only = [(a, b) for a, b, kind in segments_info if kind == "concave"]
    segments = concave_only or [(a, b) for a, b, _kind in segments_info]
    pencil_cutter = base.cutter_from_tool(tool, stock_s)
    convex_edges = sum(1 for _a, _b, k in segments_info if k == "convex")
    concave_edges = sum(1 for _a, _b, k in segments_info if k == "concave")
    if not segments:
        raise ToolpathError(
            f"Nenhuma aresta de canto com ângulo >= {min_angle:.1f}° foi encontrada para o Pencil."
        )
    # encadeia segmentos em polilinhas
    remaining = list(segments)
    chains: list[list[tuple[float, float, float]]] = []
    tol = 2e-3
    while remaining:
        a, b = remaining.pop(0)
        chain = [a, b]
        grown = True
        while grown:
            grown = False
            end = chain[-1]
            for i, (p, q) in enumerate(remaining):
                if math.dist(p, end) <= tol:
                    chain.append(q); remaining.pop(i); grown = True; break
                if math.dist(q, end) <= tol:
                    chain.append(p); remaining.pop(i); grown = True; break
            if not grown:
                start = chain[0]
                for i, (p, q) in enumerate(remaining):
                    if math.dist(q, start) <= tol:
                        chain.insert(0, p); remaining.pop(i); grown = True; break
                    if math.dist(p, start) <= tol:
                        chain.insert(0, q); remaining.pop(i); grown = True; break
        chains.append(chain)
    closed_chains = sum(1 for ch in chains if len(ch) > 2 and math.dist(ch[0], ch[-1]) <= tol)
    moves: list[dict[str, Any]] = []
    cut_length = 0.0
    initialized = False
    tolerance_p = max(0.0, float(passes_cfg.get("tolerance", 0.01) or 0.0))
    smoothing_p = max(0, int(passes_cfg.get("smoothing", 0) or 0))
    min_z_pencil = float("inf")
    for chain in chains:
        # Z pelo drop-cutter no XY da aresta: a ferramenta encosta nas duas
        # paredes do canto sem invadi-las (antes usava a Z da aresta).
        orig_pts = []
        for p in _densify3(chain, max(0.1, pencil_cutter.radius / 4.0)):
            zt = base.effective_to_real(base.drop_cutter(mesh, pencil_cutter, p[0], p[1]), stock_s)
            orig_pts.append((p[0], p[1], max(zt, p[2] + stock_s) - depth))
        if tolerance_p > 0.0 or smoothing_p > 0:
            flat = tpv._apply_smoothing([(p[0], p[1]) for p in orig_pts], tolerance_p, smoothing_p, False)
            pts = []
            for qx, qy in flat:
                j = min(range(len(orig_pts)), key=lambda k: (orig_pts[k][0] - qx) ** 2 + (orig_pts[k][1] - qy) ** 2)
                pts.append((qx, qy, orig_pts[j][2]))
        else:
            pts = orig_pts
        if len(pts) < 2:
            continue
        min_z_pencil = min(min_z_pencil, min(p[2] for p in pts))
        sx, sy, sz = pts[0]
        if not initialized:
            tpv._add_rapid(moves, sx, sy, clearance)
            initialized = True
        tpv._add_rapid(moves, sx, sy, retract)
        if retract > sz + _tol.EPS:
            tpv._add_move(moves, "plunge", sx, sy, sz)
        prev = pts[0]
        for q in pts[1:]:
            tpv._add_move(moves, "cut", q[0], q[1], q[2])
            cut_length += math.dist(prev, q)
            prev = q
        tpv._add_move(moves, "retract", prev[0], prev[1], retract)
    if not moves:
        raise ToolpathError("Nenhum movimento de Pencil foi gerado.")
    last = moves[-1]
    tpv._add_rapid(moves, last["x"], last["y"], clearance)
    tpv._audit_rapids(moves, retract, clearance)
    summary = op.computed_summary(params, tool, ctx, setup=setup)
    return {
        "kind": "mill_3d_pencil", "moves": moves,
        "warnings": list(summary.get("warnings", [])),
        "levels": [round(min_z_pencil, 4)] if min_z_pencil < float("inf") else [],
        "passes": 1, "chains": len(chains), "feature_edges": len(segments_info), "pencil_edges": len(segments),
        "convex_edges": convex_edges, "concave_edges": concave_edges,
        "closed_chains": closed_chains, "tolerance": tolerance_p, "smoothing": smoothing_p,
        "cut_length": round(cut_length, 3), "origin": [round(v, 4) for v in origin],
        "pencil_min_angle": min_angle, "pencil_depth": depth,
    }


def _rest_material_map(mesh: Any, cutter: Any, prev_cutter: Any, stock_s: float, top: float,
                       bottom: float, threshold: float, bounds: tuple[float, float, float, float],
                       stepover: float, max_nodes: int = 40000) -> dict[str, Any]:
    """Sobra 3D volumétrica em grade (mapa de altura).

    H = material que sobra após a ferramenta anterior passar em *todas* as
    posições (envelope inferior: min_c zb(c) + perfil_anterior(|q−c|)).
    Há sobra para a ferramenta atual em p quando o perfil dela, assentado no
    drop-cutter zs(p), fica abaixo de H em algum ponto da sua projeção:
    max_o H(p+o) − zs(p) − perfil_atual(|o|) > limiar.
    """
    import numpy as np

    r_s, r_p = cutter.radius, prev_cutter.radius
    xmin, xmax, ymin, ymax = bounds
    xmin -= r_p; ymin -= r_p; xmax += r_p; ymax += r_p
    g = max(0.2, min(stepover, 0.7 * r_s, r_p / 3.0))
    while ((xmax - xmin) / g + 1) * ((ymax - ymin) / g + 1) > max_nodes:
        g *= 1.15
    nx = int(math.ceil((xmax - xmin) / g)) + 1
    ny = int(math.ceil((ymax - ymin) / g)) + 1
    zb = np.empty((ny, nx))
    zs = np.empty((ny, nx))
    total = nx * ny
    done = 0
    for j in range(ny):
        y = ymin + j * g
        for i in range(nx):
            x = xmin + i * g
            zb[j, i] = base.effective_to_real(base.drop_cutter(mesh, prev_cutter, x, y), stock_s)
            zs[j, i] = base.effective_to_real(base.drop_cutter(mesh, cutter, x, y), stock_s)
        done += nx
        if j % 8 == 0:
            tpv.report_progress(10 + int(50 * done / max(1, total)), "Sobra 3D: mapa do material remanescente…")
    zb = np.clip(zb, bottom, top)
    zs = np.clip(zs, bottom, top)

    def _shift(arr: Any, di: int, dj: int, fill: float) -> Any:
        out = np.full_like(arr, fill)
        h, w = arr.shape
        ys0, ys1 = max(0, dj), min(h, h + dj)
        xs0, xs1 = max(0, di), min(w, w + di)
        out[ys0:ys1, xs0:xs1] = arr[ys0 - dj:ys1 - dj, xs0 - di:xs1 - di]
        return out

    def _offsets(radius: float):
        k = int(math.floor(radius / g))
        for dj in range(-k, k + 1):
            for di in range(-k, k + 1):
                d = math.hypot(di, dj) * g
                if d <= radius + _tol.EPS:
                    yield di, dj, d

    # Envelope do material deixado pela ferramenta anterior.
    H = np.full((ny, nx), top)
    for di, dj, d in _offsets(r_p):
        H = np.minimum(H, _shift(zb, di, dj, np.inf) + prev_cutter.rise(d))
    # Quanto o perfil da ferramenta atual invade H.
    R = np.full((ny, nx), -np.inf)
    for di, dj, d in _offsets(r_s):
        R = np.maximum(R, _shift(H, -di, -dj, -np.inf) - (zs + cutter.rise(d)))
    # A grade discreta de centros deixa cristas falsas entre eles (até meia
    # diagonal da célula): desconta essa altura para não marcar sobra fantasma.
    half_diag = g * math.sqrt(0.5)
    crest = max(0.0, prev_cutter.rise(min(prev_cutter.radius, half_diag)))
    if prev_cutter.kind == "flat":
        crest = 0.0
    mask = R > threshold + crest + _tol.POINT
    # Dilata 1 célula para não perder bordas entre nós da grade.
    dil = mask.copy()
    for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
        dil |= _shift(mask, di, dj, False)

    def has_rest(x: float, y: float) -> bool:
        i = int(round((x - xmin) / g))
        j = int(round((y - ymin) / g))
        if i < 0 or j < 0 or i >= nx or j >= ny:
            return False
        return bool(dil[j, i])

    return {"has_rest": has_rest, "grid": round(g, 4), "cells": int(mask.sum()),
            "thickness_max": float(R.max()) if R.size else 0.0}


def generate_rest_toolpath(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    doc, setup, tool, params, ctx, heights, mesh, origin = ws.prepare(operation, doc)
    passes_cfg = params.get("passes", {})
    geom_cfg = params.get("geometry", {})
    linking = params.get("linking", {})
    stock_s = max(0.0, float(passes_cfg.get("stock_3d", 0.0) or 0.0))
    tool_radius = float(tool.get("diameter", 0.0)) / 2.0
    prev_d = float(passes_cfg.get("rest_previous_diameter", 0.0) or 0.0)
    if prev_d <= 2.0 * tool_radius + _tol.POINT:
        raise ToolpathError("A ferramenta anterior da sobra 3D precisa ser maior que a ferramenta atual.")
    threshold = max(0.0, float(passes_cfg.get("rest_threshold", 0.05) or 0.0))
    stepover = float(passes_cfg.get("stepover", 0.0) or 0.0)
    if stepover <= _tol.EPS:
        raise ToolpathError("O passo lateral da sobra 3D precisa ser maior que zero.")
    if stepover > 2.0 * tool_radius + _tol.POINT:
        raise ToolpathError("O passo lateral da sobra 3D não pode ser maior que o diâmetro da ferramenta.")
    angle_deg = float(passes_cfg.get("pass_angle", 0.0) or 0.0)
    one_way = str(passes_cfg.get("pass_mode", "zigzag") or "zigzag") == "one_way"
    reverse = str(geom_cfg.get("direction", "climb") or "climb") == "conventional"
    keep_down = bool(linking.get("keep_down", False))
    keep_dist = float(linking.get("keep_down_distance", 50.0) or 50.0)
    keep_lift = float(linking.get("keep_down_lift", 0.5) or 0.5)
    clearance = float(heights["clearance"])
    retract = float(heights["retract"])
    cutter = base.cutter_from_tool(tool, stock_s)
    prev_tool = dict(tool)
    prev_tool["diameter"] = prev_d
    if prev_tool.get("type") == "ball_end_mill":
        prev_tool["corner_radius"] = prev_d / 2.0
    elif prev_tool.get("type") == "bull_nose_end_mill":
        prev_tool["corner_radius"] = min(prev_d / 2.0, float(tool.get("corner_radius", 0.0) or 0.0) + (prev_d - 2.0 * tool_radius) / 2.0)
    prev_cutter = base.cutter_from_tool(prev_tool, stock_s)
    regions = ws.boundary_regions(operation, setup, ctx, params, tool_radius, doc)
    top = float(heights["top"])
    bottom = float(heights["bottom"])

    xmin, xmax, ymin, ymax = ws.regions_bounds(regions)
    rest_map = _rest_material_map(mesh, cutter, prev_cutter, stock_s, top, bottom, threshold,
                                  (xmin, xmax, ymin, ymax), stepover)

    def z_small(x: float, y: float) -> float | None:
        if not rest_map["has_rest"](x, y):
            return None
        if not ws.surface_hit(mesh, x, y, cutter.radius):
            return None
        zs = base.effective_to_real(base.drop_cutter(mesh, cutter, x, y), stock_s)
        return max(bottom, min(top, zs))

    moves: list[dict[str, Any]] = []
    cl, pc, _ = _emit_scan_moves(
        moves, regions, z_fixed=None, angle_deg=angle_deg, stepover=stepover,
        one_way=one_way, reverse=reverse, clearance=clearance, retract=retract,
        sample_z_fn=z_small, keep_down=keep_down, keep_dist=keep_dist, keep_lift=keep_lift,
    )
    if pc == 0:
        raise ToolpathError(
            "Nenhuma região de sobra 3D foi encontrada para a ferramenta anterior informada."
        )
    last = moves[-1]
    tpv._add_rapid(moves, last["x"], last["y"], clearance)
    tpv._audit_rapids(moves, retract, clearance)
    summary = op.computed_summary(params, tool, ctx, setup=setup)
    return {
        "kind": "mill_3d_rest", "moves": moves,
        "warnings": list(summary.get("warnings", [])),
        "levels": [], "passes": pc, "cut_length": round(cl, 3),
        "origin": [round(v, 4) for v in origin],
        "rest_previous_diameter": prev_d, "rest_threshold": threshold,
        "tolerance": max(0.0, float(passes_cfg.get("tolerance", 0.01) or 0.0)),
        "smoothing": max(0, int(passes_cfg.get("smoothing", 0) or 0)),
        "rest_algorithm": "volumetric_heightmap", "rest_samples": pc,
        "rest_grid": rest_map["grid"], "rest_cells": rest_map["cells"],
    }


def generate_d5_toolpath(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    kind = str(getattr(operation, "Kind", "") or "")
    try:
        if kind == "mill_3d_horizontal":
            return generate_horizontal_toolpath(operation, doc)
        if kind == "mill_3d_scallop":
            return generate_scallop_toolpath(operation, doc)
        if kind == "mill_3d_pencil":
            return generate_pencil_toolpath(operation, doc)
        if kind == "mill_3d_rest":
            return generate_rest_toolpath(operation, doc)
        raise ToolpathError(f"Estratégia 3D não suportada: {kind}")
    except Exception as exc:
        if isinstance(exc, ToolpathError):
            raise
        raise ToolpathError(str(exc)) from exc


def generate_scallop_toolpath(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    """P6: Scallop 3D de crista constante calculada pela inclinação local.

    Não é mais um Paralelo com passo fixo: a distância horizontal entre linhas
    é ajustada em cada faixa por ``s = s0 * cos(theta)`` (theta = inclinação
    local da superfície na direção do passo), garantindo crista <= h na
    aproximação da esfera/canto; o Z de cada ponto segue a superfície com o
    drop-cutter da ferramenta real.
    """
    doc, setup, tool, params, ctx, heights, mesh, origin = ws.prepare(operation, doc)
    passes_cfg = params.get("passes", {})
    geom_cfg = params.get("geometry", {})
    linking = params.get("linking", {})
    stock_s = max(0.0, float(passes_cfg.get("stock_3d", 0.0) or 0.0))
    cutter = base.cutter_from_tool(tool, stock_s)
    tool_radius = float(tool.get("diameter", 0.0)) / 2.0
    if tool_radius <= 0.0:
        raise ToolpathError("A ferramenta do Scallop tem diâmetro zero.")
    h = float(passes_cfg.get("scallop_height", 0.05) or 0.05)
    if h <= 0.0:
        raise ToolpathError("A altura de crista (scallop) precisa ser maior que zero.")
    if cutter.kind == "ball":
        r_eff = cutter.radius
    else:
        r_eff = max(float(cutter.corner_radius), float(tool.get("corner_radius", 0.0) or 0.0))
    if r_eff <= _tol.EPS:
        raise ToolpathError("Scallop precisa de ferramenta esférica ou com raio de canto maior que zero.")
    if h >= r_eff:
        raise ToolpathError("A altura de crista (scallop) precisa ser menor que o raio da ferramenta.")
    base_step = 2.0 * math.sqrt(max(0.0, 2.0 * r_eff * h - h * h))
    base_step = min(base_step, 1.9 * tool_radius)
    if base_step <= _tol.EPS:
        raise ToolpathError("Passo de Scallop nulo; verifique altura de crista e ferramenta.")
    angle_deg = float(passes_cfg.get("pass_angle", 0.0) or 0.0)
    angle = math.radians(angle_deg)
    tolerance = max(0.01, float(passes_cfg.get("tolerance", 0.05) or 0.05))
    sample_step = max(0.1, min(base_step, tolerance * 5.0))
    one_way = str(passes_cfg.get("pass_mode", "zigzag") or "zigzag") == "one_way"
    direction = str(geom_cfg.get("direction", "climb") or "climb")
    clearance = float(heights["clearance"])
    retract = float(heights["retract"])
    z_top = float(heights["top"])
    z_bottom = float(heights["bottom"])
    stay_down = bool(linking.get("keep_down", False))
    keep_dist = float(linking.get("keep_down_distance", 50.0) or 50.0)
    keep_lift = float(linking.get("keep_down_lift", 0.5) or 0.5)
    regions = ws.boundary_regions(operation, setup, ctx, params, tool_radius, doc)
    xmin, xmax, ymin, ymax = ws.regions_bounds(regions)
    corners = [_rotate_pt(x, y, -angle) for x in (xmin, xmax) for y in (ymin, ymax)]
    rxmin, rxmax = min(p[0] for p in corners), max(p[0] for p in corners)
    rymin, rymax = min(p[1] for p in corners), max(p[1] for p in corners)
    if rymax - rymin <= _tol.EPS:
        raise ToolpathError("A fronteira do Scallop é degenerada na direção do passo.")

    def surface_z(x: float, y: float) -> float | None:
        if not ws.surface_hit(mesh, x, y, cutter.radius):
            return None
        z_real = base.effective_to_real(base.drop_cutter(mesh, cutter, x, y), stock_s)
        if z_real > z_top + 1e-3:
            z_real = z_top
        if z_real < z_bottom - 1e-3:
            return None
        return z_real

    # Direção do passo (perpendicular às linhas de varredura) no mundo.
    ux, uy = -math.sin(angle), math.cos(angle)
    delta = max(0.15, min(1.0, base_step * 0.25))

    def local_slope_cos(yr: float) -> float:
        """Menor cos(theta) (pior inclinação) ao longo da faixa de varredura."""
        worst = 1.0
        found = False
        for frac in (0.02, 0.15, 0.35, 0.5, 0.65, 0.85, 0.98):
            xr = rxmin + (rxmax - rxmin) * frac
            wx, wy = _rotate_pt(xr, yr, angle)
            if not ws.point_in_regions(wx, wy, regions):
                continue
            z0 = surface_z(wx, wy)
            if z0 is None:
                continue
            zp = surface_z(wx + ux * delta, wy + uy * delta)
            zm = surface_z(wx - ux * delta, wy - uy * delta)
            if zp is None or zm is None:
                continue
            dz = abs(zp - zm) / (2.0 * delta)
            cos_t = 1.0 / math.sqrt(1.0 + dz * dz)
            worst = min(worst, cos_t)
            found = True
        return worst if found else 1.0

    # Gera posições de linhas com passo variável conforme a inclinação local.
    ys_rot: list[float] = []
    steps_used: list[float] = []
    yr = rymin
    guard = 0
    min_step_allowed = max(0.05, base_step * 0.04)
    while yr <= rymax + _tol.EPS and guard < 20000:
        guard += 1
        ys_rot.append(yr)
        cos_t = local_slope_cos(yr)
        step_allowed = max(min_step_allowed, base_step * max(0.02, cos_t))
        step_allowed = min(base_step, step_allowed)
        if yr + step_allowed >= rymax - _tol.POINT:
            if rymax - yr > _tol.POINT:
                steps_used.append(rymax - yr)
                ys_rot.append(rymax)
            break
        steps_used.append(step_allowed)
        yr += step_allowed
    if len(ys_rot) < 2:
        ys_rot = [rymin, rymax]
        steps_used = [rymax - rymin]

    moves: list[dict[str, Any]] = []
    warnings: list[str] = []
    cut_length = 0.0
    passes_count = 0
    initialized = False
    last_x = last_y = last_z = 0.0

    def add(t: str, x: float, y: float, z: float) -> None:
        tpv._add_move(moves, t, x, y, z)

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
        start_r = (rxmin - base_step, yr) if forward else (rxmax + base_step, yr)
        end_r = (rxmax + base_step, yr) if forward else (rxmin - base_step, yr)
        segs = _line_scan(start_r[0], start_r[1], end_r[0], end_r[1], angle, regions)
        for (p0, p1) in segs:
            L = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
            if L <= _tol.EPS:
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
                if (dist <= keep_dist + _tol.EPS and link_safe(last_x, last_y, sx, sy, z_link)
                        and z_link >= max(last_z, sz) - _tol.EPS):
                    if abs(z_link - last_z) > _tol.EPS:
                        add("link", last_x, last_y, z_link)
                    add("link", sx, sy, z_link)
                    add("plunge", sx, sy, sz)
                    connected = True
            if not connected:
                if not initialized:
                    tpv._add_rapid(moves, sx, sy, clearance)
                    initialized = True
                tpv._add_rapid(moves, sx, sy, retract)
                if retract > sz + _tol.EPS:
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
        raise ToolpathError("Nenhum ponto de corte do Scallop caiu sobre a malha.")
    if last_z < retract - _tol.EPS:
        add("retract", last_x, last_y, retract)
    tpv._add_rapid(moves, last_x, last_y, clearance)
    tpv._audit_rapids(moves, retract, clearance)
    summary = op.computed_summary(params, tool, ctx, setup=setup)
    warnings = list(summary.get("warnings", [])) + warnings
    flute = float(tool.get("flute_length", 0.0) or 0.0)
    depth = max(0.0, mesh.zmax - mesh.zmin)
    if flute > 0.0 and depth > flute + _tol.EPS:
        warnings.append(
            f"A profundidade 3D ({depth:.2f} mm) passa do comprimento de corte da ferramenta ({flute:.2f} mm)."
        )
    return {
        "kind": "mill_3d_scallop", "moves": moves, "warnings": warnings,
        "levels": [round(z_top, 4), round(z_bottom, 4)],
        "passes": passes_count, "scan_lines": len(ys_rot),
        "cut_length": round(cut_length, 3), "origin": [round(v, 4) for v in origin],
        "cutter_kind": cutter.kind, "stock_allowance": stock_s,
        "scallop_height": h, "stepover": round(base_step, 4),
        "scallop_radius": round(r_eff, 4),
        "variable_step": True,
        "scallop_spacing_min": round(min(steps_used), 4) if steps_used else 0.0,
        "scallop_spacing_max": round(max(steps_used), 4) if steps_used else 0.0,
        "scallop_steps": [round(v, 4) for v in steps_used],
    }
