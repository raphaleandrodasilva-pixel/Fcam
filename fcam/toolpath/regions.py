"""Intervalos em linhas de varredura, regiões de feições e limites do bruto."""

from __future__ import annotations

from .. import tolerances as _tol

import math
from typing import Any

from .. import coords as coord
from .errors import ToolpathError  # noqa: F401
from .geometry import _ccw, _clean_loop, _point_in_polygon, _signed_area, resolve_chains  # noqa: F401


def _line_polygon_intervals(poly: list[tuple[float, float]], coord: float, horizontal: bool) -> list[tuple[float, float]]:
    vals: list[float] = []
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        a, b = (y1, y2) if horizontal else (x1, x2)
        c, d = (x1, x2) if horizontal else (y1, y2)
        if abs(b - a) < 1e-15:
            continue
        if (a <= coord < b) or (b <= coord < a):
            t = (coord - a) / (b - a)
            vals.append(c + (d - c) * t)
    vals.sort()
    out: list[tuple[float, float]] = []
    for i in range(0, len(vals) - 1, 2):
        lo, hi = vals[i], vals[i + 1]
        if hi - lo > 1e-7:
            out.append((lo, hi))
    return out


def _union_intervals(intervals: list[tuple[float, float]]) -> list[tuple[float, float]]:
    clean = sorted((lo, hi) for lo, hi in intervals if hi - lo > 1e-7)
    if not clean:
        return []
    out = [clean[0]]
    for lo, hi in clean[1:]:
        plo, phi = out[-1]
        if lo <= phi + 1e-7:
            out[-1] = (plo, max(phi, hi))
        else:
            out.append((lo, hi))
    return out


def _subtract_intervals(base: list[tuple[float, float]], cuts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    cuts = _union_intervals(cuts)
    out: list[tuple[float, float]] = []
    for lo, hi in base:
        cur = lo
        for c0, c1 in cuts:
            if c1 <= cur + _tol.EPS or c0 >= hi - _tol.EPS:
                continue
            if c0 > cur + _tol.EPS:
                out.append((cur, min(c0, hi)))
            cur = max(cur, c1)
            if cur >= hi - _tol.EPS:
                break
        if hi - cur > 1e-7:
            out.append((cur, hi))
    return out


def _circle_polygon(cx: float, cy: float, radius: float, count: int = 96) -> list[tuple[float, float]]:
    return [(cx + radius * math.cos(2.0 * math.pi * i / count),
             cy + radius * math.sin(2.0 * math.pi * i / count)) for i in range(count)]


def _loops_have_nesting(inner: list[tuple[float, float]], outer: list[tuple[float, float]]) -> bool:
    if abs(_signed_area(inner)) >= abs(_signed_area(outer)):
        return False
    pts = inner[::max(1, len(inner) // 12)] or inner[:1]
    return all(_point_in_polygon(p, outer) for p in pts)


def _region_warnings_prefix(r_index: int) -> str:
    return f"Cavidade {r_index + 1}"


# ---------------------------------------------------------------------------
# Facear (mill_face)
# ---------------------------------------------------------------------------

def _stock_xy_bounds_wcs(setup: Any, ctx: dict[str, float]) -> tuple[float, float, float, float]:
    model = getattr(setup, "Model", None) if setup is not None else None
    shape = getattr(model, "Shape", None) if model is not None else None
    mode0 = str(getattr(setup, "StockMode", "FixedBox") or "FixedBox") if setup is not None else "FixedBox"
    if shape is None and setup is not None and mode0 != "RelativeBox":
        # Sem modelo (só sketches): bruto de caixa fixa centrado na origem,
        # como em coords.context_for_setup.
        length = float(getattr(setup, "StockLength", 0.0) or 0.0)
        width = float(getattr(setup, "StockWidth", 0.0) or 0.0)
        if length > 0.0 and width > 0.0:
            xmin_w, ymin_w = coord.to_wcs_xy(-length / 2.0, -width / 2.0, ctx)
            xmax_w, ymax_w = coord.to_wcs_xy(length / 2.0, width / 2.0, ctx)
            return xmin_w, xmax_w, ymin_w, ymax_w
    if shape is None:
        raise ToolpathError("Selecione um modelo no Setup (ou use bruto de caixa fixa) para o Facear automático.")
    try:
        if shape.isNull():
            raise ValueError
        box = shape.BoundBox
    except Exception as exc:
        raise ToolpathError("O modelo do Setup não tem geometria válida para Facear.") from exc
    mode = str(getattr(setup, "StockMode", "FixedBox") or "FixedBox")
    origin_x = float(ctx.get("origin_x", 0.0))
    origin_y = float(ctx.get("origin_y", 0.0))
    if mode == "RelativeBox":
        side = float(getattr(setup, "StockSideOffset", 0.0) or 0.0)
        xmin, xmax = box.XMin - side, box.XMax + side
        ymin, ymax = box.YMin - side, box.YMax + side
    else:
        length = float(getattr(setup, "StockLength", box.XLength) or box.XLength)
        width = float(getattr(setup, "StockWidth", box.YLength) or box.YLength)
        cx = (box.XMin + box.XMax) / 2.0
        cy = (box.YMin + box.YMax) / 2.0
        xmin, xmax = cx - length / 2.0, cx + length / 2.0
        ymin, ymax = cy - width / 2.0, cy + width / 2.0
    xmin_w, ymin_w = coord.to_wcs_xy(xmin, ymin, ctx)
    xmax_w, ymax_w = coord.to_wcs_xy(xmax, ymax, ctx)
    return xmin_w, xmax_w, ymin_w, ymax_w


def _intersect_intervals(a: list[tuple[float, float]], b: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    i = j = 0
    while i < len(a) and j < len(b):
        lo = max(a[i][0], b[j][0])
        hi = min(a[i][1], b[j][1])
        if hi - lo > 1e-7:
            out.append((lo, hi))
        if a[i][1] < b[j][1]:
            i += 1
        else:
            j += 1
    return out


def _extra_geometry_refs(geometry: Any, key: str) -> list[Any]:
    if not isinstance(geometry, dict):
        return []
    block = geometry.get(key)
    if isinstance(block, dict) and isinstance(block.get("refs"), list):
        return list(block["refs"])
    if isinstance(block, list):
        return list(block)
    return []


def resolve_feature_regions(doc: Any, refs: list[Any] | None, ctx: dict[str, float]) -> dict[str, list[list[tuple[float, float]]]]:
    """Resolve refs (faces/arestas/sketch) em laços XY locais e separa anéis/ilhas."""
    out: dict[str, list[list[tuple[float, float]]]] = {"loops": [], "outer": [], "islands": []}
    if not refs:
        return out
    ox, oy = float(ctx.get("origin_x", 0.0)), float(ctx.get("origin_y", 0.0))
    try:
        chains = resolve_chains(doc, refs, origin_z=float(ctx.get("origin_z", 0.0)), expand=True)
    except Exception:
        return out
    loops: list[list[tuple[float, float]]] = []
    for ch in chains:
        if not ch.get("closed"):
            continue
        pts = _clean_loop([coord.to_wcs_xy(float(x), float(y), ctx) for x, y in ch.get("points", [])])
        if len(pts) >= 3 and abs(_signed_area(pts)) > _tol.POINT:
            loops.append(_ccw(pts))
        for isl in ch.get("islands", []) or []:
            ip = _clean_loop([coord.to_wcs_xy(float(x), float(y), ctx) for x, y in isl])
            if len(ip) >= 3 and abs(_signed_area(ip)) > _tol.POINT:
                loops.append(_ccw(ip))
    loops.sort(key=lambda lp: -abs(_signed_area(lp)))
    out["loops"] = loops
    for i, lp in enumerate(loops):
        cx = sum(p[0] for p in lp) / len(lp)
        cy = sum(p[1] for p in lp) / len(lp)
        depth = 0
        for j, other in enumerate(loops):
            if i == j or abs(_signed_area(other)) <= abs(_signed_area(lp)) + _tol.POINT:
                continue
            if _point_in_polygon((cx, cy), other):
                depth += 1
        if depth % 2 == 0:
            out["outer"].append(lp)
        else:
            out["islands"].append(lp)
    return out


def auto_wall_refs(doc: Any, seed_refs: list[Any] | None) -> list[list[str]]:
    """Walls automáticas NX: faces adjacentes não coplanares às faces de Cut Area."""
    if not seed_refs or doc is None:
        return []
    result: list[list[str]] = []
    by_obj: dict[str, list[int]] = {}
    for ref in seed_refs:
        if not (isinstance(ref, (list, tuple)) and len(ref) == 2):
            continue
        obj_name, sub = str(ref[0]), str(ref[1])
        if not sub.startswith("Face"):
            continue
        try:
            idx = int(sub[4:]) - 1
        except Exception:
            continue
        by_obj.setdefault(obj_name, []).append(idx)
    for obj_name, seeds in by_obj.items():
        obj = doc.getObject(obj_name) if hasattr(doc, "getObject") else None
        shape = getattr(obj, "Shape", None) if obj is not None else None
        if shape is None:
            continue
        try:
            faces = list(shape.Faces)
        except Exception:
            continue

        def edge_keys(face: Any) -> set[tuple[float, float, float, float, float, float]]:
            keys = set()
            for e in getattr(face, "Edges", []) or []:
                try:
                    p0 = e.Vertexes[0].Point
                    p1 = e.Vertexes[-1].Point
                    a = (round(p0.x, 3), round(p0.y, 3), round(p0.z, 3))
                    b = (round(p1.x, 3), round(p1.y, 3), round(p1.z, 3))
                    key = a + b if a <= b else b + a
                    keys.add(key)
                except Exception:
                    continue
            return keys

        def face_normal(face: Any) -> tuple[float, float, float] | None:
            try:
                n = face.normalAt(0.0, 0.0)
                L = math.sqrt(n.x * n.x + n.y * n.y + n.z * n.z)
                if L > _tol.EPS:
                    return (n.x / L, n.y / L, n.z / L)
            except Exception:
                pass
            try:
                surf = face.Surface
                u0, u1, v0, v1 = face.ParameterRange
                n = face.normalAt((u0 + u1) / 2.0, (v0 + v1) / 2.0)
                L = math.sqrt(n.x * n.x + n.y * n.y + n.z * n.z)
                if L > _tol.EPS:
                    return (n.x / L, n.y / L, n.z / L)
            except Exception:
                pass
            return None

        seed_set = {i for i in seeds if 0 <= i < len(faces)}
        seed_edges: dict[int, set] = {}
        seed_normals: dict[int, tuple[float, float, float] | None] = {}
        for i in seed_set:
            seed_edges[i] = edge_keys(faces[i])
            seed_normals[i] = face_normal(faces[i])
        for i, face in enumerate(faces):
            if i in seed_set:
                continue
            ek = edge_keys(face)
            adjacent = any(bool(ek & seed_edges[s]) for s in seed_set)
            if not adjacent:
                continue
            n = face_normal(face)
            is_wall = False
            for s in seed_set:
                sn = seed_normals[s]
                if sn is None or n is None:
                    is_wall = True
                    break
                if abs(sn[0] * n[0] + sn[1] * n[1] + sn[2] * n[2]) < 0.95:
                    is_wall = True
                    break
            if is_wall:
                pair = [obj_name, f"Face{i + 1}"]
                if pair not in result:
                    result.append(pair)
    return result
