"""Máscaras de movimentos por geometrias a evitar."""

from __future__ import annotations

from .. import tolerances as _tol

import math
from typing import Any

from .. import operation_params as op
from .errors import ToolpathError  # noqa: F401
from .geometry import _point_in_polygon, offset_contour, stock_context_for_setup  # noqa: F401
from .moves import _mv  # noqa: F401
from .regions import _extra_geometry_refs, resolve_feature_regions  # noqa: F401


_CUT_MOVE_TYPES = ("cut", "arc_cw", "arc_ccw", "lead_in", "lead_out", "ramp", "tap")


def _offset_loop_safe(loop: list[tuple[float, float]], dist: float) -> list[tuple[float, float]]:
    if abs(dist) <= 1e-12:
        return list(loop)
    try:
        return offset_contour(loop, dist)
    except ToolpathError:
        return list(loop)


def check_refs_by_side(geometry: Any) -> tuple[list[list[str]], list[list[str]]]:
    """Geometrias a evitar separadas pelo lado: (evitar dentro, evitar fora).

    ``geometry["check"]["groups"] = [{"refs": [...], "side": "inside"|"outside"}]``.
    Refs sem grupo (operações antigas) contam como "evitar dentro".
    """
    refs = _extra_geometry_refs(geometry, "check") if isinstance(geometry, dict) else []
    block = geometry.get("check") if isinstance(geometry, dict) else None
    groups = block.get("groups") if isinstance(block, dict) else None
    outside_keys: set[tuple[str, str]] = set()
    for item in groups if isinstance(groups, list) else []:
        if isinstance(item, dict) and str(item.get("side", "inside")) == "outside":
            for r in item.get("refs") or []:
                if isinstance(r, (list, tuple)) and len(r) == 2:
                    outside_keys.add((str(r[0]), str(r[1])))
    inside = [list(r) for r in refs if (str(r[0]), str(r[1])) not in outside_keys]
    outside = [list(r) for r in refs if (str(r[0]), str(r[1])) in outside_keys]
    return inside, outside


def check_loops_with_offset(doc: Any, geometry: Any, ctx: dict[str, float]
                            ) -> tuple[list[tuple[list[tuple[float, float]], float]],
                                       list[tuple[list[tuple[float, float]], float]]]:
    """Laços das geometrias a evitar com o offset adicional de cada grupo.

    Retorna (evitar dentro, evitar fora) como listas de (laço, offset).
    Grupos com offsets diferentes são resolvidos separadamente.
    """
    inside_refs, outside_refs = check_refs_by_side(geometry)
    if not inside_refs and not outside_refs:
        return [], []
    block = geometry.get("check") if isinstance(geometry, dict) else None
    groups = block.get("groups") if isinstance(block, dict) else None
    extra_of: dict[tuple[str, str], float] = {}
    for item in groups if isinstance(groups, list) else []:
        if not isinstance(item, dict):
            continue
        try:
            extra = float(item.get("offset", 0.0) or 0.0)
        except (TypeError, ValueError):
            extra = 0.0
        for r in item.get("refs") or []:
            if isinstance(r, (list, tuple)) and len(r) == 2:
                extra_of[(str(r[0]), str(r[1]))] = extra

    def resolve(refs: list[list[str]]) -> list[tuple[list[tuple[float, float]], float]]:
        buckets: dict[float, list[list[str]]] = {}
        for r in refs:
            buckets.setdefault(round(extra_of.get((str(r[0]), str(r[1])), 0.0), 6), []).append(r)
        out: list[tuple[list[tuple[float, float]], float]] = []
        for extra, brefs in buckets.items():
            regs = resolve_feature_regions(doc, brefs, ctx)
            out.extend((lp, extra) for lp in regs.get("loops", []) or [])
        return out

    return (resolve(inside_refs) if inside_refs else [],
            resolve(outside_refs) if outside_refs else [])


def _move_mask_checker(operation: Any, doc: Any) -> Any:
    """Função ``ok(x, y)`` (XY no WCS) para Check/Avoid, Trim e Cut Area, ou None
    se a operação não tem nenhuma dessas geometrias."""
    setup = getattr(operation, "Setup", None)
    params = op.merge_parameters(operation.Proxy.get_parameters(operation))
    ctx = stock_context_for_setup(setup)
    geom = operation.Proxy.get_geometry(operation)
    if not isinstance(geom, dict):
        return None
    cut_refs = _extra_geometry_refs(geom, "cut_area")
    trim_refs = _extra_geometry_refs(geom, "trim_boundary")
    check_refs, keep_in_refs = check_refs_by_side(geom)
    if not (cut_refs or trim_refs or check_refs or keep_in_refs):
        return None
    try:
        tool_obj = getattr(operation, "Tool", None)
        tool = tool_obj.Proxy.get_tool_data(tool_obj) if tool_obj is not None else {}
    except Exception:
        tool = {}
    tool_radius = max(0.0, float(tool.get("diameter", 0.0) or 0.0) / 2.0)
    if tool_radius <= 0.0:
        tool_radius = max(0.0, float(params.get("passes", {}).get("wire_diameter", 0.25) or 0.25) / 2.0)
    wall_stock = max(0.0, float(params.get("passes", {}).get("wall_stock", 0.0) or 0.0))
    trim_regs = resolve_feature_regions(doc, trim_refs, ctx) if trim_refs else {}
    cut_regs = resolve_feature_regions(doc, cut_refs, ctx) if cut_refs else {}
    check_loops, keep_in_loops = check_loops_with_offset(doc, geom, ctx)
    allowed_sets: list[list[list[tuple[float, float]]]] = []
    if keep_in_loops:
        # "Evitar fora": a ferramenta (com sobremetal e offset adicional) fica dentro do contorno.
        allowed_sets.append([_offset_loop_safe(lp, -(tool_radius + wall_stock + extra))
                             for lp, extra in keep_in_loops])
    if trim_regs.get("outer"):
        # o centro da ferramenta precisa caber dentro do limite (recuo pelo raio)
        allowed_sets.append([_offset_loop_safe(lp, -tool_radius) for lp in trim_regs["outer"]])
    if cut_regs.get("outer"):
        allowed_sets.append([_offset_loop_safe(lp, -tool_radius) for lp in cut_regs["outer"]])
    avoid: list[list[tuple[float, float]]] = []
    for lp, extra in check_loops:
        avoid.append(_offset_loop_safe(lp, tool_radius + wall_stock + extra))
    for lp in trim_regs.get("islands", []):
        avoid.append(_offset_loop_safe(lp, tool_radius + wall_stock))

    def point_ok(x: float, y: float) -> bool:
        for group in allowed_sets:
            if group and not any(_point_in_polygon((x, y), lp) for lp in group):
                return False
        for lp in avoid:
            if _point_in_polygon((x, y), lp):
                return False
        return True

    return point_ok


def _apply_extra_move_masks(operation: Any, doc: Any, result: dict[str, Any]) -> dict[str, Any]:
    """Aplica Check/Avoid, Trim Boundary e Cut Area aos movimentos (2D/Fio).

    Facear/3D já recortam as linhas nativamente; aqui o recorte é por posição
    da ferramenta nos contornos resolvidos em XY do WCS.
    """
    if not isinstance(result, dict) or not result.get("moves"):
        return result
    point_ok = _move_mask_checker(operation, doc)
    if point_ok is None:
        return result
    setup = getattr(operation, "Setup", None)
    params = op.merge_parameters(operation.Proxy.get_parameters(operation))
    ctx = stock_context_for_setup(setup)
    heights = op.resolved_heights(params, ctx, setup)
    retract = float(heights.get("retract", 0.0) or 0.0)
    moves = list(result.get("moves") or [])
    out: list[dict[str, Any]] = []
    modified = False
    need_reposition = False
    for mv in moves:
        typ = str(mv.get("type", "cut"))
        if typ in ("rapid", "retract", "dwell"):
            last = out[-1] if out else None
            if typ == "retract" and need_reposition and last is not None:
                # Cortes anteriores foram removidos: a retração não pode ir em
                # diagonal a partir do último ponto mantido; sobe na vertical e
                # só então desloca em rápido.
                lx, ly, lz = float(last.get("x", 0.0)), float(last.get("y", 0.0)), float(last.get("z", 0.0))
                mx, my, mz = float(mv.get("x", lx)), float(mv.get("y", ly)), float(mv.get("z", lz))
                if math.hypot(mx - lx, my - ly) > _tol.POINT:
                    if mz > lz + _tol.POINT:
                        out.append(_mv("retract", lx, ly, mz))
                    out.append(_mv("rapid", mx, my, max(mz, lz)))
                    if abs(mz - retract) <= 1e-5:
                        need_reposition = False
                    continue
            out.append(mv)
            if typ in ("rapid", "retract") and abs(float(mv.get("z", 0.0)) - retract) <= 1e-5:
                need_reposition = False
            continue
        x, y, z = float(mv.get("x", 0.0)), float(mv.get("y", 0.0)), float(mv.get("z", 0.0))
        if point_ok(x, y):
            if need_reposition:
                last = out[-1] if out else None
                if last is not None:
                    lx, ly, lz = float(last.get("x", x)), float(last.get("y", y)), float(last.get("z", z))
                    if lz < retract - _tol.POINT:
                        out.append(_mv("retract", lx, ly, retract))
                    out.append(_mv("rapid", x, y, retract))
                    if typ not in ("plunge", "ramp") and z < retract - _tol.POINT:
                        out.append(_mv("plunge", x, y, z))
                need_reposition = False
            out.append(mv)
        else:
            modified = True
            need_reposition = True
    if modified:
        cut_len = 0.0
        prev = None
        for mv in out:
            typ = str(mv.get("type", "cut"))
            if prev is not None and typ in _CUT_MOVE_TYPES:
                cut_len += math.hypot(float(mv.get("x", 0.0)) - float(prev.get("x", 0.0)),
                                      float(mv.get("y", 0.0)) - float(prev.get("y", 0.0)))
            prev = mv
        result = dict(result)
        result["moves"] = out
        result["cut_length"] = round(cut_len, 3)
        warns = list(result.get("warnings", []) or [])
        warns.append("Movimentos recortados por Check/Trim/Cut Area.")
        result["warnings"] = warns
    return result
