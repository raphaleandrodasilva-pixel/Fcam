"""Detecção de furos e estratégia de Furação."""

from __future__ import annotations

from .. import tolerances as _tol

import math
from typing import Any

from .. import coords as coord
from .. import operation_params as op
from .errors import ToolpathError  # noqa: F401
from .geometry import _origin  # noqa: F401
from .moves import _add_move, _add_rapid, _audit_rapids, _mv, _prepare_operation  # noqa: F401


def _flatten_hole(doc: Any, refs: list[Any] | None, *, origin_z: float = 0.0) -> list[dict[str, Any]]:
    return detect_holes(doc, refs or [])


def _cylinder_faces(obj: Any) -> list[tuple[int, Any, dict[str, Any]]]:
    shape = getattr(obj, "Shape", None)
    if shape is None:
        return []
    out = []
    try:
        faces = list(getattr(shape, "Faces", []) or [])
    except Exception:
        return []
    for idx, face in enumerate(faces):
        surf = getattr(face, "Surface", None)
        if surf is None or not hasattr(surf, "Radius") or not hasattr(surf, "Axis"):
            continue
        try:
            axis = surf.Axis
            if abs(float(axis.z)) < 0.5:
                continue
            center = getattr(surf, "Center", None)
            if center is None:
                center = face.CenterOfMass
            radius = float(surf.Radius)
            bb = face.BoundBox
            out.append((idx, face, {
                "x": float(center.x), "y": float(center.y), "radius": radius,
                "top_z": float(bb.ZMax), "bottom_z": float(bb.ZMin),
                "ref": [obj.Name, f"Face{idx + 1}"],
                "label": f"{getattr(obj, 'Label', obj.Name)} · Face{idx + 1}",
            }))
        except Exception:
            continue
    return out


def _hole_lookup(obj: Any) -> dict[tuple[float, float, float], dict[str, Any]]:
    lookup: dict[tuple[float, float, float], dict[str, Any]] = {}
    for _idx, _face, data in _cylinder_faces(obj):
        key = (round(data["x"], 3), round(data["y"], 3), round(data["radius"] * 2.0, 3))
        prev = lookup.get(key)
        if prev is None:
            lookup[key] = dict(data)
        else:
            prev["top_z"] = max(prev["top_z"], data["top_z"])
            prev["bottom_z"] = min(prev["bottom_z"], data["bottom_z"])
    return lookup


def detect_holes(doc: Any, refs: list[Any]) -> list[dict[str, Any]]:
    """Detecta furos a partir de faces cilíndricas, faces planas com furos ou arestas circulares."""
    holes: list[dict[str, Any]] = []
    seen: set[tuple[float, float, float]] = set()
    lookups: dict[str, dict[tuple[float, float, float], dict[str, Any]]] = {}

    def add_hole(cx: float, cy: float, z: float, radius: float, ref: list[str], label: str,
                 bottom_z: float | None = None, top_z: float | None = None) -> None:
        if radius <= _tol.POINT:
            return
        key = (round(cx, 3), round(cy, 3), round(radius * 2.0, 3))
        if key in seen:
            return
        seen.add(key)
        top = float(top_z if top_z is not None else z)
        bottom = float(bottom_z if bottom_z is not None else z)
        if bottom > top:
            bottom, top = top, bottom
        holes.append({
            "x": round(float(cx), 4),
            "y": round(float(cy), 4),
            "diameter": round(float(radius) * 2.0, 4),
            "top_z": round(top, 4),
            "bottom_z": round(bottom, 4),
            "ref": [str(ref[0]), str(ref[1])],
            "label": label,
        })

    for ref in refs or []:
        if not isinstance(ref, (list, tuple)) or len(ref) != 2:
            continue
        obj_name, sub = str(ref[0]), str(ref[1])
        obj = doc.getObject(obj_name) if hasattr(doc, "getObject") else None
        if obj is None:
            continue
        shape = getattr(obj, "Shape", None)
        if shape is None:
            continue
        try:
            if shape.isNull():
                continue
        except Exception:
            continue
        label_base = getattr(obj, "Label", obj_name)
        if obj_name not in lookups:
            lookups[obj_name] = _hole_lookup(obj)
        lookup = lookups[obj_name]
        if sub.startswith("Face"):
            try:
                face = shape.getElement(sub)
            except Exception:
                continue
            surf = getattr(face, "Surface", None)
            if surf is not None and hasattr(surf, "Radius") and hasattr(surf, "Axis"):
                try:
                    axis = surf.Axis
                    if abs(float(axis.z)) >= 0.5:
                        center = getattr(surf, "Center", None) or face.CenterOfMass
                        radius = float(surf.Radius)
                        bb = face.BoundBox
                        add_hole(center.x, center.y, bb.ZMax, radius, [obj_name, sub],
                                 f"{label_base} · {sub}", bottom_z=bb.ZMin, top_z=bb.ZMax)
                except Exception:
                    pass
                continue
            wires = list(getattr(face, "Wires", []) or [])
            inner_wires = wires[1:] if len(wires) > 1 else []
            try:
                z_face = float(face.CenterOfMass.z)
            except Exception:
                try:
                    z_face = float((face.BoundBox.ZMin + face.BoundBox.ZMax) / 2.0)
                except Exception:
                    z_face = 0.0
            for wire in inner_wires:
                for edge in getattr(wire, "Edges", []) or []:
                    curve = getattr(edge, "Curve", None)
                    if curve is None or not hasattr(curve, "Radius"):
                        continue
                    try:
                        center = curve.Center
                        radius = float(curve.Radius)
                    except Exception:
                        continue
                    key2 = (round(center.x, 3), round(center.y, 3), round(radius * 2.0, 3))
                    cyl = lookup.get(key2, {})
                    add_hole(center.x, center.y, z_face, radius, [obj_name, sub], f"{label_base} · {sub}",
                             bottom_z=cyl.get("bottom_z"), top_z=cyl.get("top_z", z_face))
                    break
        elif sub in ("", "Sketch") or (str(getattr(obj, "TypeId", "")).startswith("Sketcher::")
                                         and not sub.startswith("Edge")):
            # Sketch/objeto 2D inteiro: cada círculo completo é um furo.
            for idx_e, edge in enumerate(getattr(shape, "Edges", []) or []):
                curve = getattr(edge, "Curve", None)
                if curve is None or curve.__class__.__name__ != "Circle":
                    continue
                try:
                    if not edge.isClosed():
                        continue
                    center = curve.Center
                    radius = float(curve.Radius)
                except Exception:
                    continue
                key2 = (round(center.x, 3), round(center.y, 3), round(radius * 2.0, 3))
                cyl = lookup.get(key2, {})
                esub = f"Edge{idx_e + 1}"
                add_hole(center.x, center.y, float(center.z), radius, [obj_name, esub], f"{label_base} · {esub}",
                         bottom_z=cyl.get("bottom_z"), top_z=cyl.get("top_z", float(center.z)))
        elif sub.startswith("Edge"):
            try:
                edge = shape.getElement(sub)
                curve = getattr(edge, "Curve", None)
                if curve is None or not hasattr(curve, "Radius"):
                    continue
                center = curve.Center
                radius = float(curve.Radius)
                key2 = (round(center.x, 3), round(center.y, 3), round(radius * 2.0, 3))
                cyl = lookup.get(key2, {})
                add_hole(center.x, center.y, float(center.z), radius, [obj_name, sub], f"{label_base} · {sub}",
                         bottom_z=cyl.get("bottom_z"), top_z=cyl.get("top_z", float(center.z)))
            except Exception:
                continue
    holes.sort(key=lambda h: (round(float(h["diameter"]), 3), float(h["x"]), float(h["y"])))
    return holes


def hole_key(hole: dict[str, Any]) -> tuple[float, float, float]:
    """Chave estável de um furo (x, y, Ø) arredondada para comparar detecções."""
    return (round(float(hole.get("x", 0.0)), 3), round(float(hole.get("y", 0.0)), 3),
            round(float(hole.get("diameter", 0.0)), 3))


def filter_excluded_holes(holes: list[dict[str, Any]], excluded: Any) -> list[dict[str, Any]]:
    """Remove da lista os furos que o usuário excluiu individualmente na lista."""
    keys = set()
    for item in excluded or []:
        try:
            keys.add((round(float(item[0]), 3), round(float(item[1]), 3), round(float(item[2]), 3)))
        except (TypeError, ValueError, IndexError):
            continue
    if not keys:
        return list(holes)
    out = []
    for hole in holes:
        try:
            if hole_key(hole) in keys:
                continue
        except (TypeError, ValueError):
            pass
        out.append(hole)
    return out


def detect_same_diameter_holes(doc: Any, diameter: float, *, tol: float = 1e-3,
                               exclude: set[str] | None = None) -> list[dict[str, Any]]:
    """Detecta todos os furos cilíndricos do documento com o mesmo diâmetro."""
    target = float(diameter)
    found: list[dict[str, Any]] = []
    seen: set[tuple[float, float, float]] = set()
    cam_types = {"FcamSetup", "FcamOperation", "FcamJob", "FcamToolsGroup", "FcamTool"}
    exclude = exclude or set()
    for obj in getattr(doc, "Objects", []) or []:
        if obj.Name in exclude:
            continue
        type_id = str(getattr(obj, "TypeId", ""))
        if any(type_id.endswith(t) for t in cam_types) or hasattr(obj, "StockLength") or hasattr(obj, "Definition") or hasattr(obj, "Kind"):
            continue
        label_base = getattr(obj, "Label", obj.Name)
        for idx, _face, data in _cylinder_faces(obj):
            if abs(data["radius"] * 2.0 - target) > tol:
                continue
            key = (round(data["x"], 3), round(data["y"], 3), round(data["radius"] * 2.0, 3))
            if key in seen:
                continue
            seen.add(key)
            found.append({
                "x": round(float(data["x"]), 4),
                "y": round(float(data["y"]), 4),
                "diameter": round(float(data["radius"]) * 2.0, 4),
                "top_z": round(float(data["top_z"]), 4),
                "bottom_z": round(float(data["bottom_z"]), 4),
                "ref": [str(obj.Name), f"Face{idx + 1}"],
                "label": f"{label_base} · Face{idx + 1}",
            })
    found.sort(key=lambda h: (float(h["x"]), float(h["y"])))
    return found


def _drill_tip_extra(tool: dict[str, Any]) -> float:
    radius = float(tool.get("diameter", 0.0)) / 2.0
    if radius <= 0.0:
        return 0.0
    try:
        angle = float(tool.get("tip_angle", 118.0) or 118.0)
    except (TypeError, ValueError):
        angle = 118.0
    if angle <= 1.0 or angle >= 179.0:
        return 0.0
    tool_type = str(tool.get("type", ""))
    if tool_type not in ("drill", "tap", "thread_mill"):
        return 0.0
    return radius / max(_tol.POINT, math.tan(math.radians(angle / 2.0)))


def generate_drill_toolpath(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    """Geração de furação: ciclos drill/quebra-cavaco/pica-pau/roscar por furo detectado."""
    doc, setup, tool, params, ctx = _prepare_operation(operation, doc)
    heights = op.resolved_heights(params, ctx, setup)
    clearance, retract = heights["clearance"], heights["retract"]
    origin_x, origin_y, origin_z = (float(ctx.get(k, 0.0)) for k in ("origin_x", "origin_y", "origin_z"))
    geometry = operation.Proxy.get_geometry(operation)
    source = geometry.get("holes_source") if isinstance(geometry, dict) else None
    refs = (source or {}).get("refs") if isinstance(source, dict) else None
    if not refs:
        raise ToolpathError(
            "Nenhuma geometria de furação selecionada. Na aba Geometria, clique em “Selecionar no modelo” "
            "e escolha faces cilíndricas/faces com furos ou arestas circulares."
        )
    holes = geometry.get("holes") if isinstance(geometry, dict) else None
    if not isinstance(holes, list) or not holes:
        holes = detect_holes(doc, refs)
    same_diameter = bool(geometry.get("same_diameter", False)) if isinstance(geometry, dict) else False
    try:
        d_min = float(geometry.get("diameter_min", 0.0) or 0.0)
        d_max = float(geometry.get("diameter_max", 1000.0) or 1000.0)
    except (TypeError, ValueError):
        d_min, d_max = 0.0, 1000.0
    if d_max < d_min:
        d_min, d_max = d_max, d_min
    if same_diameter and holes:
        try:
            first_diam = float(holes[0].get("diameter", 0.0))
        except Exception:
            first_diam = 0.0
        if first_diam > 0.0:
            all_same = detect_same_diameter_holes(doc, first_diam)
            if all_same:
                holes = all_same
    holes = filter_excluded_holes(holes, (geometry or {}).get("holes_excluded"))
    selected = []
    for hole in holes:
        try:
            diameter = float(hole.get("diameter", 0.0))
            fx, fy = float(hole.get("x", 0.0)), float(hole.get("y", 0.0))
        except (TypeError, ValueError):
            continue
        if d_min - _tol.POINT <= diameter <= d_max + _tol.POINT:
            selected.append((fx, fy, diameter, hole))
    if not selected:
        raise ToolpathError(
            f"Nenhum furo na faixa de diâmetro selecionada (Ø {d_min:.2f} a Ø {d_max:.2f} mm). "
            "Ajuste o filtro de diâmetro ou selecione outra face."
        )
    passes_cfg = params.get("passes", {})
    cycle = str(passes_cfg.get("drill_cycle", "drill") or "drill")
    drill_order = str(passes_cfg.get("drill_order", "selection") or "selection")
    drill_template = str(passes_cfg.get("drill_template", "custom") or "custom")
    dwell_time = float(passes_cfg.get("dwell_time", 0.0) or 0.0)
    ream_allowance = float(passes_cfg.get("ream_allowance", 0.0) or 0.0)
    counterbore_diameter = float(passes_cfg.get("counterbore_diameter", 0.0) or 0.0)
    counterbore_depth = float(passes_cfg.get("counterbore_depth", 0.0) or 0.0)
    template_map = {
        "spot_drill": ("drill", max(dwell_time, 0.5)),
        "drill_tap": ("tap", dwell_time),
        "drill_peck": ("peck", dwell_time),
        "drill_ream": ("ream", dwell_time),
        "drill_bore": ("bore", max(dwell_time, 0.25)),
        "drill_counterbore": ("counterbore", max(dwell_time, 0.5)),
    }
    if drill_template in template_map:
        cycle, dwell_time = template_map[drill_template]
    peck_depth = float(passes_cfg.get("peck_depth", 2.0) or 2.0)
    if peck_depth <= 0.0:
        raise ToolpathError("A profundidade do ciclo de pica-pau/quebra-cavaco precisa ser maior que zero.")
    chip_retract = float(passes_cfg.get("chip_break_retract", 1.0) or 0.0)
    breakthrough = max(0.0, float(passes_cfg.get("drill_breakthrough", 0.0) or 0.0))
    tip_through = bool(passes_cfg.get("drill_tip_through", False))
    tip_extra = _drill_tip_extra(tool) if tip_through else 0.0
    linking = params.get("linking", {})
    tool_type = str(tool.get("type", "") or "")
    tool_dia = float(tool.get("diameter", 0.0) or 0.0)
    if cycle in ("tap", "tap_left"):
        # G84/G74: avanço = rotação × passo. Sem macho/passo o macho quebra.
        if tool_type != "tap":
            raise ToolpathError("O ciclo Roscar (G84/G74) exige uma ferramenta do tipo Macho.")
        if float(tool.get("pitch", 0.0) or 0.0) <= 0.0:
            raise ToolpathError("O macho não tem passo definido; informe o passo da rosca na ferramenta.")
    ret_plane = str(passes_cfg.get("drill_return_plane", "G99") or "G99")
    spot_mode = drill_template == "spot_drill"
    try:
        spot_depth_cfg = max(0.0, float(passes_cfg.get("spot_depth", 0.0) or 0.0))
    except (TypeError, ValueError):
        spot_depth_cfg = 0.0
    tip_angle = float(tool.get("tip_angle", 90.0) or 90.0)
    max_top_wcs = None
    for _wx, _wy, _d, _h in selected:
        try:
            _t = coord.to_wcs_z(float(_h.get("top_z")), ctx)
        except Exception:
            _t = float(heights["top"])
        max_top_wcs = _t if max_top_wcs is None else max(max_top_wcs, _t)
    # Plano R acompanha o topo de cada furo, com a mesma folga que a retração
    # tem acima do furo mais alto (furos no topo continuam com R = retração).
    r_gap = max(0.5, float(retract) - float(max_top_wcs if max_top_wcs is not None else heights["top"]))

    def point_xy(which: str) -> tuple[float, float] | None:
        cfg = linking.get(which) if isinstance(linking.get(which), dict) else {}
        if cfg.get("mode") not in ("absolute", "point"):
            return None
        try:
            return float(cfg.get("x", 0.0)), float(cfg.get("y", 0.0))
        except (TypeError, ValueError):
            return None

    entry_xy = point_xy("entry")
    exit_xy = point_xy("exit")
    if drill_order == "shortest" and len(selected) > 1:
        remaining = list(selected)
        ordered: list[tuple[float, float, float, dict[str, Any]]] = []
        def _hole_xy(item: tuple[Any, ...]) -> tuple[float, float]:
            return coord.to_wcs_xy(item[0], item[1], ctx)
        if entry_xy is not None:
            curx, cury = entry_xy[0], entry_xy[1]
        else:
            curx, cury = _hole_xy(remaining[0])
        while remaining:
            best_i = min(range(len(remaining)),
                         key=lambda i: (_hole_xy(remaining[i])[0] - curx) ** 2
                         + (_hole_xy(remaining[i])[1] - cury) ** 2)
            item = remaining.pop(best_i)
            ordered.append(item)
            curx, cury = _hole_xy(item)
        selected = ordered
    moves: list[dict[str, Any]] = []
    warnings: list[str] = []
    cut_length = 0.0
    if entry_xy is not None:
        _add_rapid(moves, entry_xy[0], entry_xy[1], clearance)
    hole_list_out: list[dict[str, Any]] = []
    for wx, wy, diameter, hole in selected:
        xw, yw = coord.to_wcs_xy(wx, wy, ctx)
        try:
            top = coord.to_wcs_z(float(hole.get("top_z")), ctx)
        except Exception:
            top = float(heights["top"])
        try:
            bottom = coord.to_wcs_z(float(hole.get("bottom_z")), ctx)
        except Exception:
            bottom = float(heights["bottom"])
        if abs(top - bottom) <= _tol.EPS:
            # Furo 2D (círculo de sketch/aresta sem cilindro): profundidade
            # vem da altura Fundo da operação.
            bottom = float(heights["bottom"])
        if bottom > top:
            bottom, top = top, bottom
        if tip_through and tip_extra > 0.0:
            bottom -= tip_extra
        if breakthrough > 0.0:
            bottom -= breakthrough
        if top - bottom <= _tol.EPS:
            raise ToolpathError("Profundidade de furação nula; verifique a geometria do furo.")
        if spot_mode:
            # Ponto de centro: só o cone (Ø do furo na boca) ou a profundidade dada.
            half = math.radians(max(10.0, min(170.0, tip_angle)) / 2.0)
            auto = (diameter / 2.0) / math.tan(half) if diameter > 0.0 else 1.0
            depth = spot_depth_cfg if spot_depth_cfg > 0.0 else auto
            bottom = max(bottom, top - depth)
        if cycle == "counterbore" and counterbore_depth > 0.0:
            bottom = max(top - counterbore_depth, bottom)
        if not spot_mode and cycle not in ("tap", "tap_left", "counterbore") and tool_dia > 0.0 \
                and abs(tool_dia - diameter) > 0.05:
            msg = f"Ferramenta Ø{tool_dia:.2f} mm em furo Ø{diameter:.2f} mm (diâmetros diferentes)."
            if msg not in warnings:
                warnings.append(msg)
        r_z = min(float(retract), top + r_gap)
        same_group = (bool(hole_list_out) and ret_plane == "G99"
                      and abs(float(hole_list_out[-1]["r_z"]) - r_z) < _tol.POINT)
        if same_group:
            # G99: entre furos da mesma altura anda no plano R.
            _add_rapid(moves, xw, yw, r_z)
        else:
            if moves:
                _add_rapid(moves, moves[-1]["x"], moves[-1]["y"], clearance)
            _add_rapid(moves, xw, yw, clearance)
            _add_rapid(moves, xw, yw, r_z)
        if cycle in ("tap", "tap_left"):
            # Roscar: desce em avanço e sobe em avanço (sem rápido dentro do furo).
            _add_move(moves, "plunge", xw, yw, top)
            _add_move(moves, "plunge", xw, yw, bottom)
            _add_move(moves, "tap", xw, yw, top)
            cut_length += 2.0 * (top - bottom)
        elif cycle == "ream":
            # Alargar: desce e sobe em avanço (G85).
            _add_move(moves, "plunge", xw, yw, top)
            _add_move(moves, "plunge", xw, yw, bottom)
            if dwell_time > 0.0:
                dm = _mv("dwell", xw, yw, bottom)
                dm["seconds"] = dwell_time
                moves.append(dm)
            _add_move(moves, "tap", xw, yw, top)
            cut_length += 2.0 * (top - bottom)
        elif cycle == "chip_break":
            _add_move(moves, "plunge", xw, yw, top)
            z_cur = top
            guard = 0
            while z_cur > bottom + _tol.EPS and guard < 10000:
                guard += 1
                z_next = max(bottom, z_cur - peck_depth)
                _add_move(moves, "plunge", xw, yw, z_next)
                cut_length += z_cur - z_next
                z_cur = z_next
                if z_cur > bottom + _tol.EPS:
                    _add_move(moves, "retract", xw, yw, z_cur + max(0.0, chip_retract))
            if dwell_time > 0.0:
                dm = _mv("dwell", xw, yw, bottom); dm["seconds"] = dwell_time; moves.append(dm)
        elif cycle == "peck":
            _add_move(moves, "plunge", xw, yw, top)
            z_cur = top
            guard = 0
            while z_cur > bottom + _tol.EPS and guard < 10000:
                guard += 1
                z_next = max(bottom, z_cur - peck_depth)
                _add_move(moves, "plunge", xw, yw, z_next)
                cut_length += z_cur - z_next
                z_cur = z_next
                if z_cur > bottom + _tol.EPS:
                    _add_move(moves, "retract", xw, yw, r_z)
            if dwell_time > 0.0:
                dm = _mv("dwell", xw, yw, bottom); dm["seconds"] = dwell_time; moves.append(dm)
        else:
            # Furar / mandrilar / escarear: desce em avanço até o fundo.
            _add_move(moves, "plunge", xw, yw, top)
            _add_move(moves, "plunge", xw, yw, bottom)
            cut_length += top - bottom
            if dwell_time > 0.0:
                dm = _mv("dwell", xw, yw, bottom)
                dm["seconds"] = dwell_time
                moves.append(dm)
        # G99 volta ao plano R; G98 ao nível inicial (clearance).
        _add_move(moves, "retract", xw, yw, r_z if ret_plane == "G99" else clearance)
        hole_list_out.append({
            "x": round(xw, 4), "y": round(yw, 4), "diameter": round(diameter, 4),
            "top_z": round(top, 4), "bottom_z": round(bottom, 4), "r_z": round(r_z, 4),
        })
    if not moves:
        raise ToolpathError("Nenhum furo gerou movimentos.")
    last = moves[-1]
    if exit_xy is not None:
        _add_rapid(moves, last["x"], last["y"], clearance)
        _add_rapid(moves, exit_xy[0], exit_xy[1], clearance)
    else:
        _add_rapid(moves, last["x"], last["y"], clearance)
    r_floor = min([float(retract)] + [float(h["r_z"]) for h in hole_list_out])
    _audit_rapids(moves, r_floor, clearance)
    summary = op.computed_summary(params, tool, ctx, setup=setup, kind="mill_drill")
    warnings = list(summary.get("warnings", [])) + warnings
    if cycle == "counterbore" and counterbore_diameter > 0.0 and tool_dia > 0.0 \
            and abs(counterbore_diameter - tool_dia) > 0.01:
        warnings.append(
            f"O rebaixo pede Ø{counterbore_diameter:.2f} mm, mas a ferramenta tem Ø{tool_dia:.2f} mm "
            "(o ciclo G82 não aumenta o diâmetro; use uma ferramenta do Ø do rebaixo)."
        )
    if cycle == "chip_break":
        warnings.append(
            "G73: o recuo do quebra-cavaco é parâmetro da máquina (Fanuc 5114); "
            "o valor da tela vale só para a simulação."
        )
    return {
        "kind": "mill_drill",
        "moves": moves,
        "warnings": warnings,
        "levels": [round(float(min(h["bottom_z"] for h in hole_list_out)), 4)],
        "passes": 1,
        "holes": len(selected),
        "cycle": cycle,
        "return_plane": ret_plane,
        "dwell_time": dwell_time,
        "cut_length": round(cut_length, 3),
        "origin": _origin(ctx),
        "hole_list": hole_list_out,
    }


# ---------------------------------------------------------------------------
# Dispatcher
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Ponto de entrada escolhido pelo usuário (inclusive fora do bruto, estilo NX)
# ---------------------------------------------------------------------------
