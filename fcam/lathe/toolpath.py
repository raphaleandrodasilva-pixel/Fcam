"""Geração de trajetórias de torneamento (coordenadas x=raio, z=eixo, y=0)."""

from __future__ import annotations

from .. import tolerances as _tol

import math
from typing import Any

from .. import operation_params as op
from .. import toolpath as tpv
from ..toolpath import ToolpathError
from . import geo
from .geo import LatheError


def _fnum(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _cutting_data(tool: dict[str, Any]) -> dict[str, Any]:
    rows = tool.get("cutting_data") or []
    row = rows[0] if rows and isinstance(rows[0], dict) else {}
    return {
        "surface_speed": max(0.0, _fnum(row.get("surface_speed"), 180.0)),
        "feed_per_rev": max(0.001, _fnum(row.get("feed_per_rev"), 0.15)),
        "max_rpm": max(1, int(round(_fnum(row.get("max_rpm"), 2500.0)))),
        "depth_of_cut": max(0.05, _fnum(row.get("depth_of_cut"), 2.0)),
        "speed_mode": str(row.get("speed_mode", "css") or "css"),
        "rpm": max(0, int(round(_fnum(row.get("rpm"), 0.0)))),
        "coolant": str(row.get("coolant", "flood") or "off"),
    }


def _prepare(operation: Any, doc: Any | None = None):
    kind = str(getattr(operation, "Kind", "") or "")
    if not kind.startswith("lathe_"):
        raise ToolpathError("Operação não é de torneamento.")
    doc = doc or operation.Document
    setup = getattr(operation, "Setup", None)
    if setup is None:
        raise ToolpathError("A operação de torneamento não tem Setup.")
    tool_obj = getattr(operation, "Tool", None)
    if tool_obj is None:
        raise ToolpathError("A operação de torneamento não tem ferramenta selecionada.")
    try:
        tool = tool_obj.Proxy.get_tool_data(tool_obj)
    except Exception as exc:
        raise ToolpathError(f"Não foi possível ler a ferramenta: {exc}") from exc
    params = op.merge_parameters(operation.Proxy.get_parameters(operation))
    ctx = geo.setup_context(setup, doc)
    heights = geo.lathe_heights(params, ctx, setup)
    return doc, setup, tool, params, ctx, heights, kind


def _origin(ctx: dict[str, Any]) -> list[float]:
    return [float(ctx["origin"][0]), float(ctx["origin"][1]), float(ctx["origin"][2])]


def _add(moves: list[dict[str, Any]], type_: str, x: float, z: float, **extra: Any) -> None:
    if moves:
        last = moves[-1]
        if (last.get("type") == type_ and abs(float(last.get("x", 0.0)) - x) < _tol.POINT
                and abs(float(last.get("z", 0.0)) - z) < _tol.POINT and not extra):
            return
    mv: dict[str, Any] = {"type": type_, "x": round(float(x), 4), "y": 0.0, "z": round(float(z), 4)}
    mv.update(extra)
    moves.append(mv)


def _add_rapid(moves: list[dict[str, Any]], x: float, z: float) -> None:
    _add(moves, "rapid", x, z)


def _audit_lathe(moves: list[dict[str, Any]], ctx: dict[str, Any], heights: dict[str, float],
                 allow_axis_radius: float = 0.0) -> None:
    chuck = float(ctx["chuck_z"])
    stock_r = float(ctx["stock_radius"])
    stock_top = float(ctx["stock_top"])
    stock_bottom = float(ctx["stock_bottom"])
    min_z = chuck + 0.5
    for i, mv in enumerate(moves):
        x, z = float(mv.get("x", 0.0)), float(mv.get("z", 0.0))
        if z < min_z - _tol.POINT:
            raise ToolpathError(
                f"Movimento abaixo do plano seguro da placa (Z={z:.2f} < {min_z:.2f}); operação cancelada."
            )
        if mv.get("type") in ("rapid", "retract"):
            if (stock_bottom - _tol.POINT <= z <= stock_top + _tol.POINT and -_tol.POINT <= x < stock_r - _tol.LINEAR
                    and x > allow_axis_radius + _tol.LINEAR):
                raise ToolpathError(
                    "Rápido dentro do bruto detectado na trajetória de torneamento; operação cancelada."
                )


def _emit_primitives(moves: list[dict[str, Any]], prims: list[dict[str, Any]], *,
                     entry_feed: float | None = None) -> float:
    """Emite as primitivas (linhas/arcos) como movimentos de corte. Devolve comprimento."""
    cut_len = 0.0
    if not prims:
        return cut_len
    first = prims[0]
    # posiciona no início da primitiva com corte (ou já está lá)
    _add(moves, "cut", float(first["r0"]), float(first["z0"]))
    cur_r, cur_z = float(first["r0"]), float(first["z0"])
    for prim in prims:
        r1, z1 = float(prim["r1"]), float(prim["z1"])
        if prim["type"] == "line":
            r0, z0 = float(prim["r0"]), float(prim["z0"])
            if abs(cur_r - r0) > 1e-5 or abs(cur_z - z0) > 1e-5:
                _add(moves, "cut", r0, z0)
                cur_r, cur_z = r0, z0
            _add(moves, "cut", r1, z1)
            cut_len += math.hypot(r1 - r0, z1 - z0)
        else:
            r0, z0 = float(prim["r0"]), float(prim["z0"])
            cr, cz = float(prim["cr"]), float(prim["cz"])
            rad = float(prim["radius"])
            if abs(cur_r - r0) > 1e-5 or abs(cur_z - z0) > 1e-5:
                _add(moves, "cut", r0, z0)
            mv_type = "arc_ccw" if prim.get("ccw", True) else "arc_cw"
            _add(moves, mv_type, r1, z1, i=round(cr - r0, 4), k=round(cz - z0, 4))
            a0 = math.atan2(z0 - cz, r0 - cr)
            a1 = math.atan2(z1 - cz, r1 - cr)
            delta = a1 - a0
            if prim.get("ccw", True):
                while delta < 0:
                    delta += 2.0 * math.pi
            else:
                while delta > 0:
                    delta -= 2.0 * math.pi
            cut_len += abs(delta) * rad
            cur_r, cur_z = r1, z1
    return cut_len


def _tangent_at(prims: list[dict[str, Any]], at_end: bool) -> tuple[float, float]:
    if not prims:
        return (0.0, -1.0)
    prim = prims[-1] if at_end else prims[0]
    if prim["type"] == "line":
        dr, dz = float(prim["r1"]) - float(prim["r0"]), float(prim["z1"]) - float(prim["z0"])
    else:
        cr, cz = float(prim["cr"]), float(prim["cz"])
        if at_end:
            px, pz = float(prim["r1"]) - cr, float(prim["z1"]) - cz
        else:
            px, pz = float(prim["r0"]) - cr, float(prim["z0"]) - cz
        if prim.get("ccw", True):
            dr, dz = -pz, px
        else:
            dr, dz = pz, -px
    L = math.hypot(dr, dz) or 1.0
    return (dr / L, dz / L)


def _tip_profile(prims: list[dict[str, Any]], tool: dict[str, Any], *,
                 internal: bool = False, extra_radial: float = 0.0,
                 axial: float = 0.0, compensate: bool = True) -> list[dict[str, Any]]:
    nose = max(0.0, _fnum(tool.get("corner_radius"), 0.0))
    dist = nose + max(0.0, extra_radial)
    out = prims
    if compensate and dist > 1e-12:
        out = geo.offset_primitives(out, dist, internal=internal)
    elif abs(axial) > 1e-12:
        out = [dict(p) for p in out]
    if compensate and nose > 1e-12:
        # Ponta imaginária: orientação 3 (externo) = centro + (-nose, -nose);
        # orientação 2 (interno) = centro + (+nose, -nose).
        orientation = int(round(_fnum(tool.get("tip_orientation"), 3)))
        if internal or orientation == 2:
            shift = (nose, -nose)
        else:
            shift = (-nose, -nose)
        out = geo.shift_primitives(out, shift[0], shift[1] + axial)
    elif abs(axial) > 1e-12:
        out = geo.shift_primitives(out, 0.0, axial)
    else:
        out = [dict(p) for p in out]
    return out


def _subdivide_profile(prims: list[dict[str, Any]], max_seg: float = 0.1) -> list[tuple[float, float]]:
    pts = geo.primitives_points(prims, arc_step=0.05)
    if not pts:
        return []
    out = [pts[0]]
    for q in pts[1:]:
        p = out[-1]
        L = math.hypot(q[0] - p[0], q[1] - p[1])
        if L > max_seg:
            n = int(math.ceil(L / max_seg))
            for i in range(1, n + 1):
                t = i / n
                out.append((p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t))
        else:
            out.append(q)
    return out


def _level_intervals(poly: list[tuple[float, float]], level: float) -> list[tuple[float, float]]:
    """Intervalos em Z (do topo para a placa) onde o perfil limite fica abaixo do nível radial."""
    if len(poly) < 2:
        return []
    raw: list[float] = []
    for i in range(len(poly) - 1):
        r0, z0 = poly[i]
        r1, z1 = poly[i + 1]
        a, b = r0 - level, r1 - level
        if abs(a) <= _tol.EPS and abs(b) <= _tol.EPS:
            continue
        if abs(a) <= _tol.EPS:
            raw.append(z0)
        elif a * b < 0.0:
            t = a / (a - b)
            raw.append(z0 + (z1 - z0) * t)
    # Ordena por Z decrescente (do topo para a placa) e identifica onde o perfil está abaixo do nível.
    zs = sorted(set(round(z, 6) for z in raw), reverse=True)
    # amostra entre cruzamentos consecutivos; também inclui as extremidades do perfil
    z_top = max(p[1] for p in poly)
    z_bot = min(p[1] for p in poly)
    bounds = [z_top] + [z for z in zs if z_bot + 1e-7 < z < z_top - 1e-7] + [z_bot]
    bounds = sorted(set(bounds), reverse=True)

    def radius_at(zq: float) -> float | None:
        best = None
        for i in range(len(poly) - 1):
            r0, z0 = poly[i]
            r1, z1 = poly[i + 1]
            lo, hi = min(z0, z1), max(z0, z1)
            if lo - _tol.EPS <= zq <= hi + _tol.EPS:
                if abs(z1 - z0) <= 1e-12:
                    val = max(r0, r1)
                else:
                    t = (zq - z0) / (z1 - z0)
                    val = r0 + (r1 - r0) * t
                best = val if best is None else max(best, val)
        return best

    intervals: list[tuple[float, float]] = []
    for i in range(len(bounds) - 1):
        z_hi, z_lo = bounds[i], bounds[i + 1]
        z_mid = (z_hi + z_lo) / 2.0
        r_mid = radius_at(z_mid)
        if r_mid is not None and r_mid < level - 1e-5:
            if intervals and abs(intervals[-1][1] - z_hi) < 1e-5:
                intervals[-1] = (intervals[-1][0], z_lo)
            else:
                intervals.append((z_hi, z_lo))
    return intervals


def _levels_by_depth(start: float, stop: float, step: float) -> list[float]:
    if step <= _tol.EPS:
        raise ToolpathError("A profundidade de corte precisa ser maior que zero.")
    out: list[float] = []
    cur = start - step
    guard = 0
    while cur > stop + _tol.POINT and guard < 5000:
        guard += 1
        out.append(cur)
        cur -= step
    return out


def generate_lathe_face(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    doc, setup, tool, params, ctx, heights, kind = _prepare(operation, doc)
    clearance = float(heights["clearance"])
    safe_x = max(float(ctx["safe_x"]), float(ctx["stock_radius"]) + 2.0)
    nose = max(0.0, _fnum(tool.get("corner_radius"), 0.0))
    passes_cfg = params.get("passes", {})
    stock_axial = max(0.0, _fnum(passes_cfg.get("stock_to_leave_axial"), 0.0))
    z_start = float(ctx["stock_top"])
    z_target = float(heights["top"]) + stock_axial
    if z_start - z_target <= _tol.EPS:
        raise ToolpathError(
            "Não há material acima da face para facear (aumente o sobremetal na face do bruto ou reduza a altura do topo)."
        )
    depth = z_start - z_target
    cd = _cutting_data(tool)
    step = max(0.05, float(passes_cfg.get("max_stepdown", 0.0) or 0.0) or cd["depth_of_cut"])
    multiple = bool(passes_cfg.get("multiple_depths", True))
    if multiple:
        n = max(1, int(math.ceil(depth / step - _tol.EPS)))
        levels = [z_start - depth * (i + 1) / n for i in range(n)]
    else:
        levels = [z_target]
    x_end = -max(nose, 0.2)
    feed = cd["feed_per_rev"]
    moves: list[dict[str, Any]] = []
    cut_length = 0.0
    _add_rapid(moves, safe_x, clearance)
    for li, z in enumerate(levels):
        _add_rapid(moves, safe_x, clearance)
        _add_rapid(moves, safe_x, z)
        _add(moves, "plunge", safe_x, z, feed=feed)
        _add(moves, "cut", x_end, z, feed=feed)
        cut_length += abs(safe_x - x_end)
        _add(moves, "lead_out", safe_x, z, feed=feed)
    _add_rapid(moves, safe_x, clearance)
    _audit_lathe(moves, ctx, heights)
    summary = op.computed_summary(params, tool, tpv.stock_context_for_setup(setup), setup=setup)
    return {
        "kind": "lathe_face", "moves": moves, "warnings": list(summary.get("warnings", [])),
        "levels": [round(z, 4) for z in levels], "passes": len(levels),
        "cut_length": round(cut_length, 3), "origin": _origin(ctx),
        "stock_diameter": round(float(ctx["stock_diameter"]), 4),
        "stock_length": round(float(ctx["stock_length"]), 4),
        "feed_per_rev": feed, "surface_speed": cd["surface_speed"], "max_rpm": cd["max_rpm"],
    }


def generate_lathe_profile(operation: Any, doc: Any | None = None, *, internal: bool = False,
                           kind_override: str | None = None) -> dict[str, Any]:
    doc, setup, tool, params, ctx, heights, kind = _prepare(operation, doc)
    kind = kind_override or kind
    shape = geo._shape_of(setup, doc)
    prims, warnings = geo.extract_profile(shape, ctx, inner=internal)
    passes_cfg = params.get("passes", {})
    # Trecho do perfil escolhido no modelo (início/fim) antes das extensões.
    trim = None
    try:
        op_geom = operation.Proxy.get_geometry(operation)
        if isinstance(op_geom, dict):
            trim = op_geom.get("lathe_profile_trim")
    except Exception:
        trim = None
    if isinstance(trim, dict):
        def _rz(entry):
            try:
                return (float(entry.get("r", entry.get("x", 0.0))), float(entry.get("z", 0.0)))
            except Exception:
                return None
        start_p = _rz(trim.get("start")) if isinstance(trim.get("start"), dict) else None
        end_p = _rz(trim.get("end")) if isinstance(trim.get("end"), dict) else None
        if start_p is not None or end_p is not None:
            prims, trim_w = geo.trim_primitives(prims, start_p, end_p)
            warnings.extend(trim_w)
    ext0 = max(0.0, _fnum(passes_cfg.get("lathe_profile_start_ext", passes_cfg.get("profile_start_ext", 0.0)), 0.0))
    ext1 = max(0.0, _fnum(passes_cfg.get("lathe_profile_end_ext", passes_cfg.get("profile_end_ext", 0.0)), 0.0))
    prims = geo.apply_profile_extensions(prims, ext0, ext1)
    stock_radial = max(0.0, _fnum(passes_cfg.get("stock_to_leave_radial"), 0.0))
    stock_axial = max(0.0, _fnum(passes_cfg.get("stock_to_leave_axial"), 0.0))
    cd = _cutting_data(tool)
    feed = cd["feed_per_rev"]
    clearance = float(heights["clearance"])
    safe_x = max(float(ctx["safe_x"]), float(ctx["stock_radius"]) + 2.0)
    if internal:
        safe_x = min(safe_x, max(1.0, float(tool.get("min_bore_diameter", 0.0)) / 2.0 - 0.5))
    # Perfil limite (com sobremetal) e perfil final (ponta compensada).
    limit_prims = _tip_profile(prims, tool, internal=internal, extra_radial=stock_radial,
                               axial=stock_axial, compensate=True)
    finish_prims = _tip_profile(prims, tool, internal=internal, extra_radial=0.0,
                                axial=0.0, compensate=True)
    # Aviso de rebaixo (Z volta a subir no perfil).
    pts_limit = _subdivide_profile(limit_prims)
    poly = pts_limit
    intervals_z = [p[1] for p in poly]
    profile_pts0 = _subdivide_profile(prims)
    profile_min_r = min(p[0] for p in profile_pts0) if profile_pts0 else 0.0
    profile_max_z = max(p[1] for p in profile_pts0) if profile_pts0 else 0.0
    profile_min_z = min(p[1] for p in profile_pts0) if profile_pts0 else 0.0
    if internal:
        min_bore = max(0.0, _fnum(tool.get("min_bore_diameter"), 0.0))
        if profile_min_r <= _tol.POINT:
            raise ToolpathError("O perfil interno não tem furo axial válido para mandrilar.")
        existing_dia = 2.0 * profile_min_r
        if min_bore > existing_dia + _tol.POINT:
            raise ToolpathError(
                f"A barra interna tem diâmetro mínimo Ø{min_bore:.2f} mm, maior que o furo existente Ø{existing_dia:.2f} mm."
            )
        depth_internal = profile_max_z - profile_min_z
        flute = float(tool.get("flute_length", 0.0) or 0.0)
        if flute > 0.0 and depth_internal > flute + _tol.POINT:
            raise ToolpathError(
                f"A barra interna tem comprimento de corte {flute:.2f} mm, insuficiente para o furo de {depth_internal:.2f} mm."
            )
        warnings.append(
            "Mandrilar (interno): o perfil interno é seguido com a ponta orientada para dentro; confira o balanço da barra."
        )
    if any(poly[i + 1][1] > poly[i][1] + 0.05 for i in range(len(poly) - 1)):
        warnings.append("Perfil com rebaixo (Z volta a subir): rebaixos não são usinados no torneamento v1.")
    r_values = [p[0] for p in poly]
    min_r = min(r_values)
    stock_r = float(ctx["stock_radius"])
    step = max(0.05, _fnum(passes_cfg.get("max_stepdown", 0.0), 0.0) or cd["depth_of_cut"])
    # Níveis radiais de desbaste: do bruto até o menor raio do perfil limite.
    levels = _levels_by_depth(stock_r + stock_radial, min_r, step) if not internal else []
    moves: list[dict[str, Any]] = []
    cut_length = 0.0
    _add_rapid(moves, safe_x, clearance)
    z_initial = max(intervals_z)
    # Desbaste por níveis radiais com intervalos em Z onde o limite fica abaixo do nível.
    for level in ([] if internal else levels):
        if level <= min_r + 1e-5:
            continue
        intervals = _level_intervals(poly, level)
        for (z_hi, z_lo) in intervals:
            if z_hi - z_lo <= _tol.LINEAR:
                continue
            _add_rapid(moves, safe_x, clearance)
            _add_rapid(moves, safe_x, z_hi)
            _add(moves, "plunge", safe_x, z_hi, feed=feed)
            _add(moves, "cut", level, z_hi, feed=feed)
            _add(moves, "cut", level, z_lo, feed=feed)
            cut_length += abs(safe_x - level) + abs(z_hi - z_lo)
            # Saída a 45° revista: afasta em X e avança em Z na mesma distância
            # (sem entrar na placa), depois recua em X e retorna em rápido no Z inicial.
            delta = max(0.5, min(step, 2.0))
            max_exit = max(0.0, z_lo - (float(ctx.get("chuck_z", -1e6)) + 1.0))
            delta = min(delta, max_exit) if max_exit > _tol.POINT else 0.0
            if delta > _tol.POINT:
                r_exit = min(safe_x, level + delta)
                dz = r_exit - level
                z_exit = z_lo - dz
                _add(moves, "lead_out", r_exit, z_exit, feed=feed)
                cut_length += math.hypot(r_exit - level, z_exit - z_lo)
            else:
                r_exit, z_exit = level, z_lo
            if r_exit < safe_x - _tol.EPS:
                _add(moves, "lead_out", safe_x, z_exit, feed=feed)
            _add_rapid(moves, safe_x, z_initial)
    # Semi-acabamento / acabamento seguindo o perfil limite (ou final quando sem sobremetal).
    use_final = stock_radial <= _tol.EPS and stock_axial <= _tol.EPS
    path_prims = finish_prims if use_final else limit_prims
    finish_passes = max(1, int(passes_cfg.get("finish_passes", 1) or 1))
    if not use_final:
        finish_passes = 1
    linking = params.get("linking", {})
    lead_in_size = max(0.0, _fnum(linking.get("lead_in_size"), 0.0))
    lead_out_size = max(0.0, _fnum(linking.get("lead_out_size"), 0.0))
    if str(linking.get("lead_in_type", "none")) == "none":
        lead_in_size = 0.0
    if str(linking.get("lead_out_type", "none")) == "none":
        lead_out_size = 0.0
    t_in = _tangent_at(path_prims, False)
    t_out = _tangent_at(path_prims, True)
    p_start = (float(path_prims[0]["r0"]), float(path_prims[0]["z0"]))
    p_end = (float(path_prims[-1]["r1"]), float(path_prims[-1]["z1"]))
    lead_start = (p_start[0] - t_in[0] * lead_in_size, p_start[1] - t_in[1] * lead_in_size)
    lead_end = (p_end[0] + t_out[0] * lead_out_size, p_end[1] + t_out[1] * lead_out_size)
    for _pass in range(finish_passes):
        _add_rapid(moves, safe_x, clearance)
        _add_rapid(moves, safe_x, lead_start[1])
        _add(moves, "plunge", lead_start[0], lead_start[1], feed=feed)
        if lead_in_size > 0.0:
            _add(moves, "lead_in", p_start[0], p_start[1], feed=feed)
            cut_length += lead_in_size
        else:
            _add(moves, "lead_in", p_start[0], p_start[1], feed=feed)
        cut_length += _emit_primitives(moves, path_prims)
        if lead_out_size > 0.0:
            _add(moves, "lead_out", lead_end[0], lead_end[1], feed=feed)
            cut_length += lead_out_size
        # Recuo radial em avanço até X seguro e rápido em Z seguro.
        last = moves[-1]
        _add(moves, "lead_out", safe_x, float(last["z"]), feed=feed)
        _add_rapid(moves, safe_x, clearance)
    _audit_lathe(moves, ctx, heights, allow_axis_radius=(profile_min_r if internal else 0.0))
    summary = op.computed_summary(params, tool, tpv.stock_context_for_setup(setup), setup=setup)
    warnings = list(summary.get("warnings", [])) + warnings
    return {
        "kind": kind, "moves": moves, "warnings": warnings,
        "levels": sorted({round(v, 4) for v in levels} | {round(min_r, 4)}, reverse=True),
        "passes": len(levels) + finish_passes, "cut_length": round(cut_length, 3),
        "origin": _origin(ctx),
        "profile": path_prims, "limit_profile": limit_prims,
        "stock_diameter": round(float(ctx["stock_diameter"]), 4),
        "stock_length": round(float(ctx["stock_length"]), 4),
        "feed_per_rev": feed, "surface_speed": cd["surface_speed"], "max_rpm": cd["max_rpm"],
    }


def generate_lathe_drill(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    doc, setup, tool, params, ctx, heights, kind = _prepare(operation, doc)
    clearance = float(heights["clearance"])
    retract = float(heights["retract"])
    passes_cfg = params.get("passes", {})
    cd = _cutting_data(tool)
    feed = cd["feed_per_rev"]
    top = max(float(ctx["stock_top"]), float(heights["top"]))
    depth_param = max(0.0, _fnum(passes_cfg.get("lathe_hole_depth"), 0.0))
    bottom = top - depth_param if depth_param > 0.0 else float(heights["bottom"])
    if top - bottom <= _tol.EPS:
        if depth_param <= 0.0:
            raise ToolpathError("Profundidade de furo nula: informe a profundidade ou ajuste a altura do fundo.")
        bottom = top - 1.0
    depth = top - bottom
    flute = float(tool.get("flute_length", 0.0) or 0.0)
    warnings: list[str] = []
    if flute > 0.0 and depth > flute + _tol.POINT:
        warnings.append(
            f"A profundidade do furo ({depth:.2f} mm) passa do comprimento de corte da ferramenta ({flute:.2f} mm)."
        )
    moves: list[dict[str, Any]] = []
    _add_rapid(moves, 0.0, clearance)
    _add_rapid(moves, 0.0, max(retract, top + 0.5))
    _add(moves, "plunge", 0.0, top, feed=feed)
    _add(moves, "plunge", 0.0, top, feed=feed)
    dwell = max(0.0, _fnum(passes_cfg.get("dwell_time"), 0.0))
    _add(moves, "plunge", 0.0, bottom, feed=feed)
    if dwell > 0.0:
        _add(moves, "dwell", 0.0, bottom, seconds=dwell)
    _add(moves, "tap", 0.0, top, feed=feed)
    _add(moves, "tap", 0.0, max(retract, top + 0.5), feed=feed)
    _add_rapid(moves, 0.0, clearance)
    _audit_lathe(moves, ctx, heights)
    summary = op.computed_summary(params, tool, tpv.stock_context_for_setup(setup), setup=setup)
    return {
        "kind": "lathe_drill", "moves": moves,
        "warnings": list(summary.get("warnings", [])) + warnings,
        "levels": [round(bottom, 4)], "passes": 1, "cut_length": round(2.0 * depth, 3),
        "origin": _origin(ctx), "hole_diameter": round(_fnum(tool.get("diameter"), 0.0), 4),
        "hole_depth": round(depth, 4),
        "feed_per_rev": feed, "surface_speed": cd["surface_speed"], "max_rpm": cd["max_rpm"],
    }


def _surface_radius_at(prims: list[dict[str, Any]], z: float) -> float | None:
    pts = _subdivide_profile(prims, max_seg=0.1)
    best = None
    for i in range(len(pts) - 1):
        r0, z0 = pts[i]
        r1, z1 = pts[i + 1]
        lo, hi = min(z0, z1), max(z0, z1)
        if lo - 1e-7 <= z <= hi + 1e-7:
            if abs(z1 - z0) <= 1e-12:
                r = max(r0, r1)
            else:
                t = (z - z0) / (z1 - z0)
                r = r0 + (r1 - r0) * t
            best = r if best is None else max(best, r)
    return best


def generate_lathe_groove(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    doc, setup, tool, params, ctx, heights, kind = _prepare(operation, doc)
    shape = geo._shape_of(setup, doc)
    prims, warnings = geo.extract_profile(shape, ctx)
    passes_cfg = params.get("passes", {})
    cd = _cutting_data(tool)
    feed = cd["feed_per_rev"]
    clearance = float(heights["clearance"])
    safe_x = max(float(ctx["safe_x"]), float(ctx["stock_radius"]) + 2.0)
    tool_w = max(0.0, _fnum(tool.get("width"), 0.0) or _fnum(tool.get("diameter"), 0.0))
    if tool_w <= 0.0:
        raise ToolpathError("A ferramenta de canal/corte precisa de largura maior que zero.")
    z_center = _fnum(passes_cfg.get("lathe_groove_z"), -10.0)
    width = _fnum(passes_cfg.get("lathe_groove_width"), 0.0)
    if width <= 0.0:
        width = tool_w
    if width < tool_w - _tol.POINT:
        raise ToolpathError(
            f"A largura do canal ({width:.2f} mm) é menor que a largura da ferramenta ({tool_w:.2f} mm)."
        )
    depth = max(0.0, _fnum(passes_cfg.get("lathe_groove_depth"), 1.0))
    if depth <= 0.0:
        raise ToolpathError("A profundidade do canal precisa ser maior que zero.")
    overlap = min(0.95, max(0.0, _fnum(passes_cfg.get("lathe_groove_overlap"), 0.25)))
    peck = max(0.0, _fnum(passes_cfg.get("lathe_groove_peck_depth"), 0.0))
    finish = bool(passes_cfg.get("lathe_groove_finish", True))
    dwell = max(0.0, _fnum(passes_cfg.get("dwell_time"), 0.0))
    top_r = _surface_radius_at(prims, z_center)
    if top_r is None:
        raise ToolpathError("A posição Z do canal está fora do perfil do modelo.")
    bottom_r = top_r - depth
    if bottom_r < -_tol.POINT:
        raise ToolpathError("A profundidade do canal passa do centro da peça.")
    bottom_r = max(0.0, bottom_r)
    span = max(0.0, width - tool_w)
    if span <= _tol.EPS:
        centers = [z_center]
    else:
        step = max(0.1 * tool_w, tool_w * (1.0 - overlap))
        n = max(2, int(math.ceil(span / step - _tol.EPS)) + 1)
        centers = [z_center - span / 2.0 + span * i / (n - 1) for i in range(n)]
    moves: list[dict[str, Any]] = []
    cut_length = 0.0
    _add_rapid(moves, safe_x, clearance)

    def plunge_at(z: float, r_top: float, r_bot: float) -> None:
        nonlocal cut_length
        _add_rapid(moves, safe_x, clearance)
        _add_rapid(moves, safe_x, z)
        _add(moves, "plunge", safe_x, z, feed=feed)
        _add(moves, "cut", r_top + 0.5, z, feed=feed)
        if peck > _tol.EPS and (r_top + 0.5 - r_bot) > peck + _tol.EPS:
            r_cur = r_top + 0.5
            guard = 0
            while r_cur > r_bot + _tol.EPS and guard < 1000:
                guard += 1
                r_next = max(r_bot, r_cur - peck)
                _add(moves, "cut", r_next, z, feed=feed)
                cut_length += r_cur - r_next
                r_cur = r_next
                if r_cur > r_bot + _tol.EPS:
                    # quebra-cavaco: afasta em avanço (sem rápido dentro do bruto)
                    _add(moves, "lead_out", min(r_cur + min(0.5, peck * 0.25), safe_x), z, feed=feed)
                    _add(moves, "cut", r_cur, z, feed=feed)
        else:
            _add(moves, "cut", r_bot, z, feed=feed)
            cut_length += abs((r_top + 0.5) - r_bot)
        if dwell > 0.0:
            _add(moves, "dwell", r_bot, z, seconds=dwell)
        _add(moves, "lead_out", safe_x, z, feed=feed)

    for zc in centers:
        plunge_at(zc, top_r, bottom_r)
    if finish:
        # Acabamento das paredes (extremidades) e do fundo.
        left_center = z_center - span / 2.0
        right_center = z_center + span / 2.0
        for z_edge in (left_center, right_center):
            _add_rapid(moves, safe_x, clearance)
            _add_rapid(moves, safe_x, z_edge)
            _add(moves, "plunge", safe_x, z_edge, feed=feed)
            _add(moves, "cut", bottom_r, z_edge, feed=feed)
            _add(moves, "lead_out", safe_x, z_edge, feed=feed)
        # Fundo: passe ao longo de Z na altura do fundo.
        _add_rapid(moves, safe_x, clearance)
        _add_rapid(moves, safe_x, left_center)
        _add(moves, "plunge", safe_x, left_center, feed=feed)
        _add(moves, "cut", bottom_r, left_center, feed=feed)
        if span > _tol.EPS:
            _add(moves, "cut", bottom_r, right_center, feed=feed)
            cut_length += span
        _add(moves, "lead_out", safe_x, right_center, feed=feed)
    _add_rapid(moves, safe_x, clearance)
    _audit_lathe(moves, ctx, heights)
    summary = op.computed_summary(params, tool, tpv.stock_context_for_setup(setup), setup=setup)
    return {
        "kind": "lathe_groove", "moves": moves,
        "warnings": list(summary.get("warnings", [])) + warnings,
        "levels": [round(bottom_r, 4)], "passes": len(centers), "plunges": len(centers),
        "cut_length": round(cut_length, 3), "origin": _origin(ctx),
        "groove_z": round(z_center, 4), "groove_width": round(width, 4), "groove_depth": round(depth, 4),
        "tool_width": round(tool_w, 4),
    }


def generate_lathe_partoff(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    doc, setup, tool, params, ctx, heights, kind = _prepare(operation, doc)
    passes_cfg = params.get("passes", {})
    cd = _cutting_data(tool)
    feed = cd["feed_per_rev"]
    clearance = float(heights["clearance"])
    safe_x = max(float(ctx["safe_x"]), float(ctx["stock_radius"]) + 2.0)
    tool_w = max(0.0, _fnum(tool.get("width"), 0.0) or _fnum(tool.get("diameter"), 0.0))
    z = _fnum(passes_cfg.get("lathe_partoff_z"), -10.0)
    reduction = min(1.0, max(0.05, _fnum(passes_cfg.get("lathe_partoff_feed_reduction"), 0.5)))
    if z < float(ctx["chuck_z"]) + 1.0:
        raise ToolpathError("A posição Z do corte está abaixo do plano seguro da placa.")
    stock_r = float(ctx["stock_radius"])
    # Passa do centro: ponta vai até -max(largura/2, raio de ponta, 0.5).
    past_center = max(0.5, tool_w / 2.0 if tool_w > 0 else 0.0, _fnum(tool.get("corner_radius"), 0.0))
    bottom_x = -past_center
    threshold = max(1.0, tool_w)
    moves: list[dict[str, Any]] = []
    _add_rapid(moves, safe_x, clearance)
    _add_rapid(moves, safe_x, z)
    _add(moves, "plunge", safe_x, z, feed=feed)
    # Segmentos radiais: avanço normal até perto do centro e reduzido no final.
    radii = [safe_x, stock_r + 1.0, threshold, threshold * 0.5, 0.0, bottom_x]
    # Remove pontos não estritamente decrescentes/duplicados
    seq: list[float] = []
    for r in radii:
        if r < safe_x - _tol.EPS and (not seq or r < seq[-1] - _tol.EPS):
            seq.append(r)
    cur = safe_x
    for r in seq:
        f = feed * reduction if r <= threshold + _tol.EPS or cur <= threshold + _tol.EPS else feed
        _add(moves, "cut", r, z, feed=f)
        cur = r
    if cur > bottom_x + _tol.EPS:
        _add(moves, "cut", bottom_x, z, feed=feed * reduction)
    _add(moves, "lead_out", safe_x, z, feed=feed)
    _add_rapid(moves, safe_x, clearance)
    _audit_lathe(moves, ctx, heights)
    summary = op.computed_summary(params, tool, tpv.stock_context_for_setup(setup), setup=setup)
    return {
        "kind": "lathe_partoff", "moves": moves,
        "warnings": list(summary.get("warnings", [])),
        "levels": [round(z, 4)], "passes": 1, "cut_length": round(abs(safe_x - bottom_x), 3),
        "origin": _origin(ctx), "partoff_z": round(z, 4), "past_center": round(past_center, 4),
        "feed_reduction": reduction, "feed": feed,
    }


def generate_lathe_thread(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    doc, setup, tool, params, ctx, heights, kind = _prepare(operation, doc)
    passes_cfg = params.get("passes", {})
    cd = _cutting_data(tool)
    mode = str(passes_cfg.get("thread_mode", "external") or "external")
    internal = mode == "internal"
    nominal = _fnum(passes_cfg.get("thread_diameter"), 0.0)
    if nominal <= 0.0:
        nominal = _fnum(tool.get("diameter"), 0.0)
    if nominal <= 0.0:
        raise ToolpathError("Informe o diâmetro nominal da rosca (maior que zero).")
    pitch = _fnum(passes_cfg.get("thread_pitch"), _fnum(tool.get("pitch"), 1.5) or 1.5)
    if pitch <= 0.0:
        raise ToolpathError("O passo da rosca precisa ser maior que zero.")
    length = _fnum(passes_cfg.get("lathe_thread_length"), 20.0)
    if length <= 0.0:
        raise ToolpathError("O comprimento da rosca precisa ser maior que zero.")
    clearance = max(0.0, _fnum(passes_cfg.get("lathe_thread_clearance"), 2.0))
    starts = max(1, int(passes_cfg.get("thread_starts", 1) or 1))
    finish = max(1, min(99, int(passes_cfg.get("lathe_thread_finish_passes", 1) or 1)))
    chamfer = max(0, min(99, int(passes_cfg.get("lathe_thread_chamfer", 0) or 0)))
    spring = max(0, min(99, int(passes_cfg.get("lathe_thread_spring_passes", 0) or 0)))
    angle = 60
    height = (0.5413 if internal else 0.6134) * pitch
    z_end = -length
    if internal:
        minor = nominal - 2.0 * height
        if minor <= 0.0:
            raise ToolpathError("O diâmetro interno da rosca ficou nulo/negativo.")
        x_final = nominal
        x_start = max(0.1, minor / 2.0)
    else:
        x_final = nominal - 2.0 * height
        if x_final <= 0.0:
            raise ToolpathError("O diâmetro menor da rosca ficou nulo/negativo.")
        x_start = nominal / 2.0 + clearance
    g50 = int(cd["max_rpm"])
    rpm = int(cd["rpm"] or min(cd["max_rpm"], 1200))
    feed = pitch
    moves: list[dict[str, Any]] = []
    z_clear = max(clearance, float(ctx["stock_top"]) + clearance)
    _add_rapid(moves, x_start, z_clear)
    total = starts + spring
    for idx in range(total):
        # Z do início: folga de aceleração antes da rosca; cada entrada usa o
        # mesmo alvo Z (a defasagem angular é feita no controle pela entrada).
        _add_rapid(moves, x_start, z_clear)
        z_line = z_end
        mv = {
            # O percurso neutro guarda x em RAIO. O pós converte para o X em
            # diâmetro do G76 e monta as duas linhas do ciclo (M1-3).
            "type": "thread_pass", "x": round(x_final / 2.0 if not internal else nominal / 2.0, 4),
            "y": 0.0, "z": round(z_line, 4), "feed": feed,
            "thread_height": round(height, 6), "thread_pitch": round(pitch, 6),
            "thread_finish_passes": finish, "thread_chamfer": chamfer,
            "thread_angle": float(angle), "thread_mode": mode,
            "thread_start": idx + 1 if idx < starts else 0,
            "spring": idx >= starts,
        }
        moves.append(mv)
    _add_rapid(moves, x_start, z_clear)
    _audit_lathe(moves, ctx, heights)
    summary = op.computed_summary(params, tool, tpv.stock_context_for_setup(setup), setup=setup)
    warnings = list(summary.get("warnings", []))
    if not internal and str(tool.get("type", "")) != "lathe_thread_tool":
        warnings.append("Rosca externa gerada com ferramenta que não é de rosca do torno.")
    return {
        "kind": "lathe_thread", "moves": moves, "warnings": warnings,
        "levels": [round(z_end, 4)], "passes": total,
        "thread_mode": mode, "thread_diameter": round(nominal, 4),
        "thread_pitch": round(pitch, 4), "thread_length": round(length, 4),
        "thread_starts": starts, "thread_finish_passes": finish,
        "thread_chamfer": chamfer, "thread_spring_passes": spring,
        "thread_height": round(height, 5), "x_final_diameter": round(x_final, 4),
        "spindle_mode": "rpm", "rpm": rpm, "g50": g50,
        "cut_length": round(length * starts, 3), "origin": _origin(ctx),
        "feed_per_rev": feed, "surface_speed": cd["surface_speed"], "max_rpm": cd["max_rpm"],
    }


def _smooth_lathe_result(operation: Any, result: dict[str, Any]) -> dict[str, Any]:
    """E7: aplica tolerância/suavização aos trechos lineares de corte do torno."""
    if not isinstance(result, dict) or not result.get("moves"):
        return result
    try:
        params = op.merge_parameters(operation.Proxy.get_parameters(operation))
        passes = params.get("passes", {})
        tol = max(0.0, float(passes.get("tolerance", 0.01) or 0.0))
        smooth = max(0, int(passes.get("smoothing", 0) or 0))
    except Exception:
        return result
    if tol <= 0.010001 and smooth <= 0:
        result.setdefault("tolerance", tol)
        result.setdefault("smoothing", smooth)
        return result
    moves = list(result.get("moves") or [])
    out: list[dict[str, Any]] = []
    i = 0
    while i < len(moves):
        mv = moves[i]
        if str(mv.get("type", "")) != "cut" or "arc" in mv or "corner" in mv:
            out.append(mv)
            i += 1
            continue
        run = [mv]
        j = i + 1
        while j < len(moves):
            nxt = moves[j]
            if str(nxt.get("type", "")) != "cut" or "arc" in nxt or "corner" in nxt:
                break
            if abs(float(nxt.get("y", 0.0)) - float(run[-1].get("y", 0.0))) > _tol.POINT:
                break
            run.append(nxt)
            j += 1
        if len(run) <= 2:
            out.extend(run)
            i = j
            continue
        pts = [(float(m.get("x", 0.0)), float(m.get("z", 0.0))) for m in run]
        keep = [0]
        if tol > 0.0:
            def _rdp(a: int, b: int) -> None:
                if b <= a + 1:
                    return
                ax, az = pts[a]
                bx, bz = pts[b]
                dx, dz = bx - ax, bz - az
                den = math.hypot(dx, dz)
                best_i, best_d = -1, -1.0
                for k in range(a + 1, b):
                    px, pz = pts[k]
                    d = abs((px - ax) * dz - (pz - az) * dx) / den if den > 1e-12 else math.hypot(px - ax, pz - az)
                    if d > best_d:
                        best_i, best_d = k, d
                if best_d > tol:
                    _rdp(a, best_i)
                    keep.append(best_i)
                    _rdp(best_i, b)
            _rdp(0, len(pts) - 1)
            keep.append(len(pts) - 1)
            keep = sorted(set(keep))
        else:
            keep = [0, len(pts) - 1]
        out.extend(run[k] for k in keep)
        i = j
    result = dict(result)
    result["moves"] = out
    result["tolerance"] = tol
    result["smoothing"] = smooth
    return result


def generate_lathe(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    kind = str(getattr(operation, "Kind", "") or "")
    try:
        if kind == "lathe_face":
            result = generate_lathe_face(operation, doc)
        elif kind == "lathe_profile":
            result = generate_lathe_profile(operation, doc, internal=False)
        elif kind == "lathe_bore":
            result = generate_lathe_profile(operation, doc, internal=True, kind_override="lathe_bore")
        elif kind == "lathe_drill":
            result = generate_lathe_drill(operation, doc)
        elif kind == "lathe_groove":
            result = generate_lathe_groove(operation, doc)
        elif kind == "lathe_partoff":
            result = generate_lathe_partoff(operation, doc)
        elif kind == "lathe_thread":
            result = generate_lathe_thread(operation, doc)
        else:
            raise ToolpathError(f"Tipo de torneamento não suportado: {kind}")
        return _smooth_lathe_result(operation, result)
    except LatheError as exc:
        raise ToolpathError(str(exc)) from exc
