"""Pontos de entrada e pré-furação."""

from __future__ import annotations

from .. import tolerances as _tol

import copy
import math
from typing import Any

from .. import coords as coord
from .. import operation_params as op
from .geometry import stock_context_for_setup  # noqa: F401
from .moves import _add_move, _add_rapid, _mv  # noqa: F401


_DESCENT_TYPES = ("plunge", "ramp", "helix")


def _entry_descents(moves: list[dict[str, Any]], top: float) -> list[tuple[int, int]]:
    """Descidas que entram no material: (índice do rápido acima do topo,
    índice do primeiro movimento de corte depois da descida)."""
    out: list[tuple[int, int]] = []
    n = len(moves)
    i = 0
    while i < n - 1:
        mv = moves[i]
        if mv.get("type") == "rapid" and float(mv.get("z", 0.0)) >= top - _tol.POINT:
            j = i + 1
            while j < n and moves[j].get("type") in _DESCENT_TYPES:
                j += 1
            if j > i + 1 and j < n and float(moves[j - 1].get("z", 0.0)) < top - _tol.POINT \
                    and moves[j].get("type") not in ("rapid", "retract"):
                out.append((i, j))
                i = j
                continue
        i += 1
    return out


def _entry_path_clear(part_shape: Any, pts_world: list[tuple[float, float]], z_world: float,
                      radius: float, height: float) -> bool:
    """O cortador varrendo a polilinha em Z não toca a peça (False se não der para verificar).

    Volume varrido = cilindros nos vértices + caixas ao longo de cada trecho."""
    if part_shape is None:
        return True
    try:
        import FreeCAD as App
        import Part

        r = max(0.01, radius - 0.01)
        h = max(0.1, height)
        pieces = [Part.makeCylinder(r, h, App.Vector(x, y, z_world)) for x, y in pts_world]
        for (ax, ay), (bx, by) in zip(pts_world[:-1], pts_world[1:]):
            length = math.hypot(bx - ax, by - ay)
            if length < _tol.POINT:
                continue
            box = Part.makeBox(length, 2.0 * r, h)
            box.translate(App.Vector(0.0, -r, 0.0))
            box.rotate(App.Vector(0, 0, 0), App.Vector(0, 0, 1), math.degrees(math.atan2(by - ay, bx - ax)))
            box.translate(App.Vector(ax, ay, z_world))
            pieces.append(box)
        for piece in pieces:
            if piece.common(part_shape).Volume > 1e-3:
                return False
        return True
    except Exception:
        return False


def apply_entry_point(operation: Any, result: dict[str, Any]) -> dict[str, Any]:
    """Entrada pelo ponto escolhido (coordenada ou clique), também fora do bruto.

    Em cada descida para dentro do material, a ferramenta vai ao ponto, desce
    ali (mergulho reto ou rampa em zigue-zague) e avança em linha reta até o
    início do corte. Trechos que atravessariam a peça mantêm a entrada
    automática, com aviso. Com pré-furação ligada, quem manda é o pré-furo.
    """
    if not isinstance(result, dict) or not result.get("moves"):
        return result
    try:
        params = op.merge_parameters(operation.Proxy.get_parameters(operation))
    except Exception:
        return result
    if bool(params.get("passes", {}).get("pre_drill_entry", False)):
        return result
    linking = params.get("linking", {}) or {}
    entry = linking.get("entry") if isinstance(linking.get("entry"), dict) else {}
    if entry.get("mode") not in ("absolute", "point"):
        return result
    setup = getattr(operation, "Setup", None)
    tool_obj = getattr(operation, "Tool", None)
    try:
        ex, ey = float(entry.get("x", 0.0)), float(entry.get("y", 0.0))
        ctx = stock_context_for_setup(setup)
        heights = op.resolved_heights(params, ctx, setup)
        tool = tool_obj.Proxy.get_tool_data(tool_obj) if tool_obj is not None else {}
    except Exception:
        return result
    radius = float(tool.get("diameter", 0.0) or 0.0) / 2.0
    if radius <= 0.0:
        return result
    top = float(heights["top"])
    feed_z = max(float(heights["feed"]), top)
    descent = str(entry.get("descent", "plunge") or "plunge")
    ramp_angle = float(linking.get("ramp_angle", 3.0) or 3.0)
    ramp_len = max(1.0, float(linking.get("ramp_length", 5.0) or 5.0), 2.0 * radius)
    ox, oy, oz = (float(ctx.get("origin_x", 0.0)), float(ctx.get("origin_y", 0.0)),
                  float(ctx.get("origin_z", 0.0)))
    model = getattr(setup, "Model", None) if setup is not None else None
    part_shape = getattr(model, "Shape", None) if model is not None else None
    flute = float(tool.get("flute_length", 0.0) or 0.0) or 2.0 * radius

    moves = [dict(m) for m in result["moves"]]
    descents = _entry_descents(moves, top)
    if not descents:
        return result
    new_moves: list[dict[str, Any]] = []
    cursor = 0
    applied = 0
    blocked = 0
    checks: dict[tuple[float, float, float], bool] = {}
    for i_rapid, j_cut in descents:
        new_moves.extend(moves[cursor:i_rapid + 1])
        cursor = i_rapid + 1
        start = moves[j_cut - 1]
        px, py, zc = float(start["x"]), float(start["y"]), float(start["z"])
        safe_z = float(moves[i_rapid]["z"])
        dx, dy = px - ex, py - ey
        dist = math.hypot(dx, dy)
        ux, uy = (dx / dist, dy / dist) if dist > _tol.EPS else (1.0, 0.0)
        # Rampa em zigue-zague para trás do ponto (longe do material).
        rx, ry = ex - ux * ramp_len, ey - uy * ramp_len
        path_pts = [(ex, ey), (px, py)] if dist > _tol.POINT else [(ex, ey), (ex + 1e-3, ey)]
        if descent == "ramp":
            path_pts = [(rx, ry)] + path_pts
        key = (round(px, 3), round(py, 3), round(zc, 3))
        if key not in checks:
            checks[key] = _entry_path_clear(
                part_shape, [(x + ox, y + oy) for x, y in path_pts], zc + oz, radius, flute)
        if not checks[key]:
            blocked += 1
            continue
        applied += 1
        new_moves.append(_mv("rapid", ex, ey, safe_z))
        if descent == "ramp":
            new_moves.append(_mv("rapid", ex, ey, feed_z))
            drop = max(1e-3, ramp_len * math.tan(math.radians(max(0.5, min(45.0, ramp_angle)))))
            z = feed_z
            at_e = True
            while z > zc + _tol.POINT:
                z = max(zc, z - drop)
                tx, ty = (rx, ry) if at_e else (ex, ey)
                new_moves.append(_mv("ramp", tx, ty, z))
                at_e = not at_e
            if not at_e:
                new_moves.append(_mv("ramp", ex, ey, zc))
        else:
            new_moves.append(_mv("plunge", ex, ey, zc))
        if dist > _tol.POINT:
            new_moves.append(_mv("cut", px, py, zc))
        cursor = j_cut
    new_moves.extend(moves[cursor:])
    warnings = list(result.get("warnings", []) or [])
    label = "rampa" if descent == "ramp" else "mergulho reto"
    if applied:
        warnings.append(
            f"Entrada pelo ponto X {ex:.3f} Y {ey:.3f} ({label}) em {applied} descida(s)."
        )
    if blocked:
        warnings.append(
            f"{blocked} descida(s) mantiveram a entrada automática: o caminho do ponto de entrada até o "
            "corte atravessaria a peça (ou não pôde ser verificado)."
        )
    out = dict(result)
    out["moves"] = new_moves
    out["warnings"] = warnings
    return out


def apply_pre_drill_entry(operation: Any, result: dict[str, Any]) -> dict[str, Any]:
    """E7: pré-furação como operação de furação separada, com ferramenta própria.

    Em operações reais do documento cria/reaproveita uma operação ``mill_drill``
    no mesmo trabalho (ferramenta de pré-furo própria, ciclo pica-pau, furo
    pontual no ponto de entrada) e devolve a referência em ``result['pre_drill']``.
    Para uma operação temporária de prévia (fora do documento) mantém o prefixo
    de mergulhos no próprio resultado para a prévia ao vivo continuar visível.
    """
    if not isinstance(result, dict) or not result.get("ok", True) or not result.get("moves"):
        return result
    try:
        params = op.merge_parameters(operation.Proxy.get_parameters(operation))
    except Exception:
        return result
    passes = params.get("passes", {})
    if not bool(passes.get("pre_drill_entry", False)):
        return result
    doc = operation.Document
    setup = getattr(operation, "Setup", None)
    tool_obj = getattr(operation, "Tool", None)
    if setup is None or doc is None:
        return result
    try:
        tool = tool_obj.Proxy.get_tool_data(tool_obj) if tool_obj is not None else {}
        ctx = stock_context_for_setup(setup)
        heights = op.resolved_heights(params, ctx, setup)
    except Exception:
        return result
    linking = params.get("linking", {})
    entry = linking.get("entry") if isinstance(linking.get("entry"), dict) else {}
    origin_x = float(ctx.get("origin_x", 0.0))
    origin_y = float(ctx.get("origin_y", 0.0))
    origin_z = float(ctx.get("origin_z", 0.0))
    xy = None
    if entry.get("mode") in ("absolute", "point"):
        try:
            xy = (float(entry.get("x", 0.0)), float(entry.get("y", 0.0)))  # já no WCS
        except (TypeError, ValueError):
            xy = None
    if xy is None:
        for mv in result.get("moves", []):
            if mv.get("type") in ("cut", "plunge", "ramp", "lead_in"):
                xy = (float(mv.get("x", 0.0)), float(mv.get("y", 0.0)))
                break
    if xy is None:
        return result
    x, y = float(xy[0]), float(xy[1])
    clearance = float(heights["clearance"])
    retract = float(heights["retract"])
    feed_z = float(heights["feed"])
    top = float(heights["top"])
    bottom = float(heights["bottom"])
    depth_param = float(passes.get("pre_drill_depth", 0.0) or 0.0)
    target = max(bottom, top - depth_param) if depth_param > 0.0 else bottom
    if target >= top - _tol.EPS:
        return result
    max_peck = max(0.5, min(5.0, float(passes.get("max_stepdown", 2.0) or 2.0)))
    is_real = bool(getattr(operation, "Name", "") and hasattr(doc, "getObject")
                   and doc.getObject(str(operation.Name)) is not None)
    job = None
    for parent in getattr(operation, "InList", []) or []:
        if hasattr(parent, "ActiveSetup") and hasattr(parent, "Group"):
            job = parent
            break
    if not is_real or job is None:
        # prévia temporária: mantém mergulhos no resultado (sem tocar no documento)
        prefix: list[dict[str, Any]] = []
        _add_rapid(prefix, x, y, clearance)
        _add_rapid(prefix, x, y, retract)
        if retract > feed_z + _tol.EPS:
            _add_move(prefix, "plunge", x, y, feed_z)
        _add_move(prefix, "plunge", x, y, top)
        z = top
        cut_len = 0.0
        while z > target + _tol.EPS:
            z_next = max(target, z - max_peck)
            _add_move(prefix, "plunge", x, y, z_next)
            cut_len += z - z_next
            if z_next > target + _tol.EPS:
                _add_move(prefix, "retract", x, y, min(retract, z_next + 1.0))
                _add_move(prefix, "plunge", x, y, z_next)
            z = z_next
        _add_move(prefix, "retract", x, y, retract)
        result = dict(result)
        result["moves"] = prefix + list(result.get("moves", []))
        result["cut_length"] = round(float(result.get("cut_length", 0.0) or 0.0) + cut_len, 3)
        result["pre_drill"] = {
            "x": round(x, 4), "y": round(y, 4), "top": round(top, 4),
            "bottom": round(target, 4), "tool_diameter": round(float(tool.get("diameter", 0.0)), 4),
            "separate_operation": False,
        }
        return result

    import copy
    from .. import document as camdoc
    from .. import models

    probe_dia = float(passes.get("pre_drill_tool_diameter", 0.0) or 0.0)
    if probe_dia <= _tol.POINT:
        probe_dia = max(0.5, round(float(tool.get("diameter", 6.0) or 6.0) * 0.5, 3))
    probe_tool = None
    tool_name = f"Pré-furo Ø{probe_dia:g} — {getattr(operation, 'Label', operation.Name)}"
    try:
        for cand in camdoc.job_tools(job):
            if str(getattr(cand, "Label", "")) == tool_name:
                probe_tool = cand
                break
    except Exception:
        probe_tool = None
    if probe_tool is None:
        td = copy.deepcopy(tool)
        td.update({
            "type": "drill", "name": f"Broca pré-furo Ø{probe_dia:g}",
            "diameter": float(probe_dia), "corner_radius": 0.0,
            "tip_angle": float(td.get("tip_angle", 118.0) or 118.0),
            "flute_length": max(10.0, float(td.get("flute_length", 30.0) or 30.0)),
            "overall_length": max(60.0, float(td.get("overall_length", 80.0) or 80.0)),
            "shank_diameter": float(probe_dia),
        })
        nums = [int(getattr(t, "Number", 0) or 0) for t in camdoc.job_tools(job)]
        td["number"] = max(nums, default=0) + 1
        td["id"] = models.new_tool_id()
        try:
            td = models.normalize_tool(td)
        except Exception:
            pass
        try:
            probe_tool = camdoc.add_tool(doc, td, job, setup=setup, source="Pré-furação")
            probe_tool.Label = tool_name
        except Exception as exc:
            warn2 = list(result.get("warnings", []) or [])
            warn2.append(f"Pré-furação separada não pôde ser criada: {exc}")
            out = dict(result)
            out["warnings"] = warn2
            return out
    child_label = f"Pré-furação — {getattr(operation, 'Label', operation.Name)}"
    child_op = None
    try:
        for cand in camdoc.job_operations(job):
            if cand is not operation and str(getattr(cand, "Label", "")).startswith(child_label):
                child_op = cand
                break
    except Exception:
        child_op = None
    try:
        child_tool_data = probe_tool.Proxy.get_tool_data(probe_tool)
        child_params = op.default_parameters(child_tool_data, stock_context_for_setup(setup))
    except Exception:
        child_params = op.default_parameters(None, stock_context_for_setup(setup))
    child_params["passes"].update({
        "drill_cycle": "peck", "peck_depth": float(max_peck), "multiple_depths": False,
        "pre_drill_entry": False, "drill_tip_through": False,
        "drill_order": "selection", "drill_template": "custom",
    })
    # geometry refs: usa o contorno da operação-mãe apenas como referência
    # (a lista explícita de furos abaixo evita nova detecção).
    geom_mother = operation.Proxy.get_geometry(operation)
    contour_cfg = geom_mother.get("contour") if isinstance(geom_mother, dict) else None
    refs_src = contour_cfg.get("refs") if isinstance(contour_cfg, dict) else None
    if not refs_src:
        refs_src = [["Pré-furação", "Ponto"]]
    child_geom = {
        "holes_source": {"refs": [list(r) for r in refs_src]},
        "holes": [{
            "x": round(coord.from_wcs_xy(x, y, ctx)[0], 4),
            "y": round(coord.from_wcs_xy(x, y, ctx)[1], 4),
            "diameter": round(float(probe_dia), 4),
            "top_z": round(coord.from_wcs_xyz(x, y, top, ctx)[2], 4),
            "bottom_z": round(coord.from_wcs_xyz(x, y, target, ctx)[2], 4),
            "ref": ["Pré-furação", "Ponto"], "label": "Pré-furação no ponto de entrada",
        }],
        "diameter_min": 0.0, "diameter_max": 1000.0, "same_diameter": False,
    }
    try:
        if child_op is None:
            child_op = camdoc.add_operation(
                doc, "mill_drill", job=job, setup=setup, tool=probe_tool,
                label=child_label, parameters=child_params,
            )
        else:
            child_op.Setup = setup
            child_op.Tool = probe_tool
            child_op.Proxy.set_parameters(child_op, child_params)
        child_op.Proxy.set_geometry(child_op, child_geom)
        child_result = generate_operation(child_op)
    except Exception as exc:
        child_result = {"ok": False, "error": str(exc), "moves": []}
        child_op = child_op
    out = dict(result)
    out["pre_drill"] = {
        "x": round(x, 4), "y": round(y, 4), "top": round(top, 4),
        "bottom": round(target, 4), "tool_diameter": round(float(probe_dia), 4),
        "separate_operation": True,
        "operation": str(getattr(child_op, "Label", child_label)),
        "operation_name": str(getattr(child_op, "Name", "")),
        "tool": str(getattr(probe_tool, "Label", tool_name)),
        "ok": bool(child_result.get("ok")),
    }
    warns = list(out.get("warnings", []) or [])
    if child_result.get("ok"):
        warns.append(
            f"Pré-furação criada como operação separada '{getattr(child_op, 'Label', child_label)}' "
            f"com ferramenta própria '{getattr(probe_tool, 'Label', tool_name)}' em X {x:.2f} Y {y:.2f}."
        )
    else:
        warns.append(f"Pré-furação separada falhou: {child_result.get('error', 'erro desconhecido')}")
    out["warnings"] = warns
    return out


from .generate import generate_operation  # noqa: E402,F401  (import circular)
