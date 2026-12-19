"""Geometria 2D, resolução de contornos/cadeias, offsets e níveis de profundidade."""

from __future__ import annotations

from .. import tolerances as _tol

import math
from typing import Any

from .. import coords as coord
from .errors import ToolpathError  # noqa: F401


def stock_context_for_setup(setup: Any) -> dict[str, float]:
    """Alturas, centro e origem global do WCS do setup (implementação em coords)."""
    return coord.context_for_setup(setup)

def _origin(ctx: dict[str, float]) -> list[float]:
    return [
        round(float(ctx.get("origin_x", 0.0)), 4),
        round(float(ctx.get("origin_y", 0.0)), 4),
        round(float(ctx.get("origin_z", 0.0)), 4),
    ]


# ---------------------------------------------------------------------------
# Polígonos e utilidades geométricas 2D
# ---------------------------------------------------------------------------

def _signed_area(points: list[tuple[float, float]]) -> float:
    area = 0.0
    n = len(points)
    for i in range(n):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % n]
        area += x1 * y2 - x2 * y1
    return area / 2.0


def _clean_loop(points: list[tuple[float, float]], tol: float = _tol.POINT) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for x, y in points:
        if not out or math.hypot(x - out[-1][0], y - out[-1][1]) > tol:
            out.append((x, y))
    if len(out) > 1 and math.hypot(out[0][0] - out[-1][0], out[0][1] - out[-1][1]) <= tol:
        out.pop()
    return out


def _clean_path(points: list[tuple[float, float]], tol: float = _tol.POINT) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for x, y in points:
        if not out or math.hypot(x - out[-1][0], y - out[-1][1]) > tol:
            out.append((x, y))
    return out


def _simplify_path(points: list[tuple[float, float]], tolerance: float,
                   closed: bool = False) -> list[tuple[float, float]]:
    """Simplifica polilinha preservando a forma dentro da tolerância (Douglas-Peucker)."""
    if tolerance <= _tol.EPS or len(points) <= 2:
        return list(points)
    tol2 = float(tolerance) ** 2

    def perp_dist2(p: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
        dx, dy = b[0] - a[0], b[1] - a[1]
        L2 = dx * dx + dy * dy
        if L2 <= 1e-18:
            return (p[0] - a[0]) ** 2 + (p[1] - a[1]) ** 2
        t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2))
        qx, qy = a[0] + t * dx, a[1] + t * dy
        return (p[0] - qx) ** 2 + (p[1] - qy) ** 2

    def dp(seq: list[tuple[float, float]]) -> list[tuple[float, float]]:
        if len(seq) <= 2:
            return list(seq)
        a, b = seq[0], seq[-1]
        best_i, best_d = 0, -1.0
        for i in range(1, len(seq) - 1):
            d = perp_dist2(seq[i], a, b)
            if d > best_d:
                best_d, best_i = d, i
        if best_d > tol2:
            left = dp(seq[:best_i + 1])
            right = dp(seq[best_i:])
            return left[:-1] + right
        return [a, b]

    if closed:
        seq = list(points) + [points[0]]
        out = dp(seq)
        if len(out) > 1 and math.hypot(out[0][0] - out[-1][0], out[0][1] - out[-1][1]) <= 1e-7:
            out.pop()
        return out if len(out) >= 3 else list(points)
    return dp(list(points))


def _smooth_path(points: list[tuple[float, float]], iterations: int, closed: bool = False) -> list[tuple[float, float]]:
    """Suavização Chaikin (mantém os vértices extremos em contornos abertos)."""
    pts = list(points)
    if iterations <= 0 or len(pts) < 3:
        return pts
    for _ in range(int(iterations)):
        out: list[tuple[float, float]] = []
        n = len(pts)
        if closed:
            for i in range(n):
                a, b = pts[i], pts[(i + 1) % n]
                out.append((0.75 * a[0] + 0.25 * b[0], 0.75 * a[1] + 0.25 * b[1]))
                out.append((0.25 * a[0] + 0.75 * b[0], 0.25 * a[1] + 0.75 * b[1]))
        else:
            out.append(pts[0])
            for i in range(n - 1):
                a, b = pts[i], pts[i + 1]
                out.append((0.75 * a[0] + 0.25 * b[0], 0.75 * a[1] + 0.25 * b[1]))
                out.append((0.25 * a[0] + 0.75 * b[0], 0.25 * a[1] + 0.75 * b[1]))
            out.append(pts[-1])
        pts = out
    return pts


def _apply_smoothing(points: list[tuple[float, float]], tolerance: float,
                     smoothing: int, closed: bool = False) -> list[tuple[float, float]]:
    return _simplify_path(_smooth_path(points, smoothing, closed), tolerance, closed)


def _rotate_pt(p: tuple[float, float], angle_rad: float) -> tuple[float, float]:
    c, sn = math.cos(angle_rad), math.sin(angle_rad)
    return (p[0] * c - p[1] * sn, p[0] * sn + p[1] * c)


def _lead_arc_data(p0: tuple[float, float], p_prev: tuple[float, float], side: str,
                   radius: float, sweep_deg: float, orientation_sign: float) -> tuple[float, float, float, float, str]:
    """Arco tangente de lead (G02/G03): devolve fim x,y, I, J (relativos de p0) e tipo."""
    tx, ty = _unit(p0[0] - p_prev[0], p0[1] - p_prev[1])
    right = (ty, -tx)
    sign = (1.0 if side in ("outside", "center") else -1.0) * orientation_sign
    nx, ny = right[0] * sign, right[1] * sign
    cx = p0[0] + nx * radius
    cy = p0[1] + ny * radius
    ang = math.radians(max(1.0, min(270.0, float(sweep_deg))))
    # direção do arco: concordante com o lado/sentido do contorno
    ccw = sign < 0.0
    vx, vy = p0[0] - cx, p0[1] - cy
    if ccw:
        ex = cx + vx * math.cos(ang) - vy * math.sin(ang)
        ey = cy + vx * math.sin(ang) + vy * math.cos(ang)
        kind = "arc_ccw"
    else:
        ex = cx + vx * math.cos(-ang) - vy * math.sin(-ang)
        ey = cy + vx * math.sin(-ang) + vy * math.cos(-ang)
        kind = "arc_cw"
    return ex, ey, cx - p0[0], cy - p0[1], kind


def _tangent_lead_arc(p: tuple[float, float], u: tuple[float, float], radius: float,
                      sweep_deg: float, left: bool, lead_in: bool
                      ) -> tuple[tuple[float, float], tuple[float, float], float, float, str]:
    """Arco de lead tangente ao corte em ``p`` (direção de avanço ``u``).

    ``left``: centro à esquerda do avanço (arco anti-horário, G03); senão G02.
    ``lead_in``: o arco termina em ``p``; senão começa em ``p``.
    Devolve (início, fim, I, J, tipo) com I/J = centro − início.
    """
    ux, uy = _unit(u[0], u[1])
    nx, ny = (-uy, ux) if left else (uy, -ux)
    r = float(radius)
    cx, cy = p[0] + nx * r, p[1] + ny * r
    ang = math.radians(max(1.0, min(180.0, float(sweep_deg))))
    # sentido do movimento: +ang (anti-horário) quando o centro fica à esquerda
    step = ang if left else -ang
    if lead_in:
        step = -step
    vx, vy = p[0] - cx, p[1] - cy
    q = (cx + vx * math.cos(step) - vy * math.sin(step), cy + vx * math.sin(step) + vy * math.cos(step))
    start, end = (q, p) if lead_in else (p, q)
    kind = "arc_ccw" if left else "arc_cw"
    return start, end, cx - start[0], cy - start[1], kind


def _arc_points(cx: float, cy: float, radius: float, a0: float, a1: float, count: int = 8) -> list[tuple[float, float]]:
    return [(cx + radius * math.cos(a0 + (a1 - a0) * i / max(1, count)),
             cy + radius * math.sin(a0 + (a1 - a0) * i / max(1, count))) for i in range(count + 1)]


def _ccw(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    return list(reversed(points)) if _signed_area(points) < 0.0 else list(points)


def _orient_closed(points: list[tuple[float, float]], clockwise: bool) -> list[tuple[float, float]]:
    ccw = _ccw(points)
    return list(reversed(ccw)) if clockwise else ccw


def _unit(dx: float, dy: float) -> tuple[float, float]:
    length = math.hypot(dx, dy)
    if length < 1e-12:
        return (1.0, 0.0)
    return (dx / length, dy / length)


def _point_in_polygon(pt: tuple[float, float], poly: list[tuple[float, float]]) -> bool:
    x, y = pt
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi + 1e-30) + xi):
            inside = not inside
        j = i
    return inside


def _point_segment_distance(pt: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
    px, py = pt
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    l2 = dx * dx + dy * dy
    if l2 <= 1e-18:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / l2))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _segments_intersect(a: tuple[float, float], b: tuple[float, float],
                        c: tuple[float, float], d: tuple[float, float]) -> bool:
    def orient(p: tuple[float, float], q: tuple[float, float], r: tuple[float, float]) -> float:
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    o1, o2, o3, o4 = orient(a, b, c), orient(a, b, d), orient(c, d, a), orient(c, d, b)
    if ((o1 > 1e-12 and o2 < -1e-12) or (o1 < -1e-12 and o2 > 1e-12)) and (
        (o3 > 1e-12 and o4 < -1e-12) or (o3 < -1e-12 and o4 > 1e-12)
    ):
        return True
    return False


def _polyline_min_distance(points: list[tuple[float, float]], closed: bool,
                           poly: list[tuple[float, float]]) -> float:
    """Distância mínima entre uma polilinha e o contorno de um polígono (0 se cruzar)."""
    if not points or len(poly) < 2:
        return float("inf")
    best = float("inf")
    n = len(poly)
    m = len(points)
    # ponto dentro do polígono = distância negativa/zero para efeito de segurança
    for pt in points:
        if _point_in_polygon(pt, poly):
            return 0.0
        for i in range(n):
            d = _point_segment_distance(pt, poly[i], poly[(i + 1) % n])
            if d < best:
                best = d
    seg_count = m if closed else m - 1
    for i in range(seg_count):
        a = points[i]
        b = points[(i + 1) % m]
        for j in range(n):
            c = poly[j]
            d = poly[(j + 1) % n]
            if _segments_intersect(a, b, c, d):
                return 0.0
            for pt in (a, b):
                dist = _point_segment_distance(pt, c, d)
                if dist < best:
                    best = dist
            for pt in (c, d):
                dist = _point_segment_distance(pt, a, b)
                if dist < best:
                    best = dist
    return best


def _polygon_min_distance(poly_a: list[tuple[float, float]],
                          poly_b: list[tuple[float, float]]) -> float:
    best = _polyline_min_distance(poly_a, True, poly_b)
    best2 = _polyline_min_distance(poly_b, True, poly_a)
    return min(best, best2)


def _polyline_edge_distance(points: list[tuple[float, float]], closed: bool,
                            poly: list[tuple[float, float]]) -> float:
    """Distância mínima entre uma polilinha e as ARESTAS do polígono (sem teste dentro/fora)."""
    if not points or len(poly) < 2:
        return float("inf")
    best = float("inf")
    n = len(poly)
    m = len(points)
    for pt in points:
        for i in range(n):
            d = _point_segment_distance(pt, poly[i], poly[(i + 1) % n])
            if d < best:
                best = d
    seg_count = m if closed else m - 1
    for i in range(seg_count):
        a = points[i]
        b = points[(i + 1) % m]
        for j in range(n):
            c = poly[j]
            d = poly[(j + 1) % n]
            if _segments_intersect(a, b, c, d):
                return 0.0
            for pt in (a, b):
                dist = _point_segment_distance(pt, c, d)
                if dist < best:
                    best = dist
            for pt in (c, d):
                dist = _point_segment_distance(pt, a, b)
                if dist < best:
                    best = dist
    return best


def _polygon_edge_distance(poly_a: list[tuple[float, float]],
                           poly_b: list[tuple[float, float]]) -> float:
    return min(_polyline_edge_distance(poly_a, True, poly_b),
               _polyline_edge_distance(poly_b, True, poly_a))


# ---------------------------------------------------------------------------
# Resolução de contornos: face, sketch e cadeias de arestas
# ---------------------------------------------------------------------------

def _wire_polygon(wire: Any) -> list[tuple[float, float]]:
    if not wire.isClosed():
        raise ToolpathError("O contorno selecionado não é fechado.")
    try:
        pts3 = wire.discretize(Deflection=0.05)
    except Exception as exc:
        raise ToolpathError(f"Não foi possível discretizar o contorno: {exc}") from exc
    pts = _clean_loop([(float(p.x), float(p.y)) for p in pts3])
    if len(pts) < 3 or abs(_signed_area(pts)) < _tol.POINT:
        raise ToolpathError(
            "O contorno selecionado não tem área útil no plano XY (arestas verticais ou degeneradas)."
        )
    return pts


def _wire_path(wire: Any) -> tuple[list[tuple[float, float]], bool]:
    try:
        pts3 = wire.discretize(Deflection=0.05)
    except Exception as exc:
        raise ToolpathError(f"Não foi possível discretizar o contorno: {exc}") from exc
    closed = bool(wire.isClosed())
    pts = _clean_loop([(float(p.x), float(p.y)) for p in pts3]) if closed else _clean_path(
        [(float(p.x), float(p.y)) for p in pts3]
    )
    if len(pts) < 2:
        raise ToolpathError("O contorno selecionado não tem extensão útil.")
    if closed and abs(_signed_area(pts)) < _tol.POINT:
        raise ToolpathError("O contorno selecionado não tem área útil no plano XY.")
    return pts, closed


def _slice_z(poly_or_points: list[tuple[float, float, float]]) -> tuple[bool, float]:
    if not poly_or_points:
        return True, 0.0
    zs = [p[2] for p in poly_or_points]
    z0 = sum(zs) / len(zs)
    return (max(zs) - min(zs) <= _tol.LINEAR), z0


def _find_planar_wire_for_edge(shape: Any, edge: Any) -> Any | None:
    """Acha o laço planar fechado (face) que contém uma aresta horizontal."""
    try:
        bb = edge.BoundBox
        if bb.ZMax - bb.ZMin > _tol.LINEAR:
            return None
        z0 = (bb.ZMin + bb.ZMax) / 2.0
    except Exception:
        return None
    best = None
    best_area = 0.0
    for wire in list(getattr(shape, "Wires", []) or []):
        try:
            wb = wire.BoundBox
            if wb.ZMax - wb.ZMin > _tol.LINEAR or abs((wb.ZMin + wb.ZMax) / 2.0 - z0) > _tol.LINEAR:
                continue
            if not wire.isClosed():
                continue
            contains = False
            for we in getattr(wire, "Edges", []) or []:
                try:
                    if edge.isSame(we):
                        contains = True
                        break
                except Exception:
                    continue
            if not contains:
                continue
            pts = _wire_polygon(wire)
            area = abs(_signed_area(pts))
            if area > best_area:
                best_area = area
                best = wire
        except Exception:
            continue
    return best


def _edge_index_ref(shape: Any, obj_name: str, edge_list: list[Any], edge: Any) -> str | None:
    for idx, candidate in enumerate(edge_list):
        try:
            if candidate.isSame(edge):
                return f"Edge{idx + 1}"
        except Exception:
            continue
    return None


def is_open_chain(contour: Any) -> bool:
    """True quando a seleção foi feita explicitamente como cadeia aberta."""
    return bool(isinstance(contour, dict) and (
        str(contour.get("chain_mode", "") or "") == "open" or bool(contour.get("open_chain"))))


def expand_chain_refs(doc: Any, refs: list[Any]) -> list[list[str]]:
    """Expande uma aresta clicada sozinha no laço planar completo da face.

    Se mais de uma aresta do mesmo laço foi selecionada, respeita a seleção
    (permite contornos abertos ou trechos escolhidos manualmente).
    """
    clean: list[list[str]] = []
    for ref in refs or []:
        if isinstance(ref, (list, tuple)) and len(ref) == 2:
            pair = [str(ref[0]), str(ref[1])]
            if pair not in clean:
                clean.append(pair)
    if not clean or not hasattr(doc, "getObject"):
        return clean

    # Agrupa por objeto as referências de aresta e identifica o laço planar.
    by_obj: dict[str, list[tuple[int, str]]] = {}
    for pos, (obj_name, sub) in enumerate(clean):
        if sub.startswith("Edge"):
            by_obj.setdefault(obj_name, []).append((pos, sub))

    replacements: dict[int, list[list[str]]] = {}
    for obj_name, items in by_obj.items():
        obj = doc.getObject(obj_name)
        shape = getattr(obj, "Shape", None) if obj is not None else None
        if shape is None:
            continue
        edge_list = list(getattr(shape, "Edges", []) or [])
        # Mapeia cada aresta selecionada ao laço planar que a contém.
        wire_groups: dict[int, dict[str, Any]] = {}
        for pos, sub in items:
            try:
                edge = shape.getElement(sub)
            except Exception:
                continue
            wire = _find_planar_wire_for_edge(shape, edge)
            if wire is None:
                continue
            wire_refs: list[list[str]] = []
            for we in getattr(wire, "Edges", []) or []:
                ref = _edge_index_ref(shape, obj_name, edge_list, we)
                if ref is not None:
                    pair = [obj_name, ref]
                    if pair not in wire_refs:
                        wire_refs.append(pair)
            if len(wire_refs) <= 1:
                continue
            key = id(wire)
            try:
                wire_bbox = wire.BoundBox
                key = (round(wire_bbox.XMin, 3), round(wire_bbox.YMin, 3),
                       round(wire_bbox.XMax, 3), round(wire_bbox.YMax, 3), round(wire_bbox.ZMin, 3))
            except Exception:
                pass
            entry = wire_groups.setdefault(key, {"refs": wire_refs, "items": []})
            entry["items"].append((pos, [obj_name, sub]))
        for entry in wire_groups.values():
            selected_pairs = [pair for _pos, pair in entry["items"]]
            if len(entry["items"]) == 1:
                pos, _pair = entry["items"][0]
                replacements[pos] = entry["refs"]
            else:
                # Várias arestas do mesmo laço: mantém a seleção original,
                # apenas completando com o restante do laço se o usuário
                # selecionou exatamente todos? Não: preserva trecho aberto.
                pass

    out: list[list[str]] = []
    for pos, pair in enumerate(clean):
        if pos in replacements:
            for rep in replacements[pos]:
                if rep not in out:
                    out.append(rep)
        elif pair not in out:
            out.append(pair)
    return out


def _edge_points3(edge: Any) -> list[tuple[float, float, float]]:
    try:
        raw = list(edge.discretize(Deflection=0.05))
    except Exception:
        raw = []
    return [(float(p.x), float(p.y), float(p.z)) for p in raw]


def _edges_to_chains(edge_items: list[tuple[str, Any]]) -> list[tuple[list[tuple[float, float, float]], bool, list[Any]]]:
    """Agrupa arestas conectadas em cadeias ordenadas (abertas ou fechadas)."""
    items = [(sub, edge, _edge_points3(edge)) for sub, edge in edge_items if edge is not None]
    items = [(sub, edge, pts) for sub, edge, pts in items if len(pts) >= 2]
    chains: list[tuple[list[tuple[float, float, float]], bool, list[Any]]] = []
    tol = 1e-3
    while items:
        sub0, edge0, pts0 = items.pop(0)
        poly = list(pts0)
        used = [edge0]
        # estende pelo fim (ou começo) enquanto houver aresta conectada
        changed = True
        while changed and items:
            changed = False
            for idx, (sub, edge, pts) in enumerate(items):
                end = poly[-1]
                if math.dist(end, pts[0]) <= tol:
                    poly.extend(pts[1:])
                elif math.dist(end, pts[-1]) <= tol:
                    poly.extend(list(reversed(pts))[1:])
                else:
                    start_pt = poly[0]
                    if math.dist(start_pt, pts[-1]) <= tol:
                        poly = pts[:-1] + poly
                    elif math.dist(start_pt, pts[0]) <= tol:
                        poly = list(reversed(pts))[:-1] + poly
                    else:
                        continue
                used.append(edge)
                items.pop(idx)
                changed = True
                break
        closed = len(poly) > 2 and math.dist(poly[0], poly[-1]) <= tol
        if closed:
            poly = poly[:-1]
        chains.append((poly, closed, used))
    return chains


def resolve_chains(doc: Any, refs: list[Any], *, origin_z: float = 0.0,
                   expand: bool = True, allow_mixed: bool = True) -> list[dict[str, Any]]:
    """Resolve referências em cadeias 2D (fechadas ou abertas), cada uma com seu Z.

    Aceita faces, sketches e arestas. Clicar em uma aresta horizontal sozinha
    completa o laço planar da face quando `expand=True`.
    """
    if not refs:
        raise ToolpathError("Selecione o contorno no modelo (aba Geometria) antes de gerar.")
    clean = expand_chain_refs(doc, refs) if expand else [
        [str(r[0]), str(r[1])] for r in refs if isinstance(r, (list, tuple)) and len(r) == 2
    ]
    if not clean:
        raise ToolpathError("Nenhuma geometria válida selecionada para o contorno.")
    for obj_name, sub in clean:
        obj = doc.getObject(obj_name) if hasattr(doc, "getObject") else None
        if obj is None:
            raise ToolpathError(f"Referência perdida: o objeto '{obj_name}' não existe mais no documento.")
        if not (sub.startswith("Edge") or sub.startswith("Face") or sub in ("Sketch", "") or
                str(getattr(obj, "TypeId", "")).startswith("Sketcher::")):
            raise ToolpathError(f"A referência {obj_name}:{sub} não é uma aresta, face ou sketch.")

    chains: list[dict[str, Any]] = []
    face_and_sketch = [r for r in clean if r[1].startswith("Face") or
                       str(getattr(doc.getObject(r[0]), "TypeId", "")).startswith("Sketcher::") or r[1] in ("Sketch", "")]
    edge_refs = [r for r in clean if r[1].startswith("Edge")]
    if not allow_mixed and face_and_sketch and edge_refs:
        raise ToolpathError("Selecione uma face, um sketch OU arestas de um contorno — não misture tipos na mesma seleção.")

    # Faces: contorno externo da face; furos internos ficam como ilhas para a cavidade.
    for obj_name, sub in face_and_sketch:
        obj = doc.getObject(obj_name)
        shape = getattr(obj, "Shape", None)
        if shape is None:
            raise ToolpathError(f"O objeto '{getattr(obj, 'Label', obj_name)}' não tem geometria.")
        type_id = str(getattr(obj, "TypeId", ""))
        if type_id.startswith("Sketcher::") or sub in ("Sketch", ""):
            try:
                wires = list(getattr(shape, "Wires", []) or [])
                if not wires:
                    edges = list(getattr(shape, "Edges", []) or [])
                    if not edges:
                        raise ToolpathError("O sketch selecionado está vazio.")
                    wires = [__import__("Part").Wire(__import__("Part").__sortEdges__(edges))]
            except ToolpathError:
                raise
            except Exception as exc:
                raise ToolpathError(f"Não foi possível ler o sketch '{getattr(obj, 'Label', obj_name)}'.") from exc
            if not wires:
                raise ToolpathError("O sketch selecionado está vazio.")
            try:
                z0 = 0.0
                if getattr(shape, "Vertexes", None):
                    z0 = sum(float(v.Point.z) for v in shape.Vertexes) / len(shape.Vertexes)
                pts = _wire_polygon(wires[0])
                closed = True
            except ToolpathError:
                raise
            except Exception as exc:
                raise ToolpathError(f"Não foi possível ler o sketch '{getattr(obj, 'Label', obj_name)}'.") from exc
            chains.append({
                "points": pts, "closed": closed, "z_wcs": coord.z_wcs(z0, origin_z),
                "z_global": z0, "refs": [[obj_name, sub]], "source": "sketch",
                "islands": [],
            })
            continue

        try:
            if shape.isNull():
                raise ValueError("forma vazia")
            face = shape.getElement(sub)
            wires = list(getattr(face, "Wires", []) or [])
        except Exception as exc:
            raise ToolpathError(
                f"A referência {obj_name}:{sub} não existe mais no modelo. Refaça a seleção do contorno."
            ) from exc
        if not wires:
            raise ToolpathError(f"A face {obj_name}:{sub} não tem contorno fechado.")
        loops: list[tuple[float, list[tuple[float, float]]]] = []
        for wire in wires:
            try:
                poly = _wire_polygon(wire)
            except ToolpathError:
                continue
            loops.append((abs(_signed_area(poly)), poly))
        if not loops:
            raise ToolpathError(f"A face {obj_name}:{sub} não tem contorno planar fechado.")
        loops.sort(key=lambda item: -item[0])
        outer = loops[0][1]
        islands = [poly for _area, poly in loops[1:]]
        try:
            z0 = float(face.CenterOfMass.z)
        except Exception:
            try:
                z0 = float((face.BoundBox.ZMin + face.BoundBox.ZMax) / 2.0)
            except Exception:
                z0 = 0.0
        chains.append({
            "points": outer, "closed": True, "z_wcs": coord.z_wcs(z0, origin_z),
            "z_global": z0, "refs": [[obj_name, sub]], "source": "face",
            "islands": islands, "islands_source": "face_inner_wires",
        })

    # Arestas: agrupa por objeto e conecta em cadeias.
    by_obj: dict[str, list[tuple[str, Any]]] = {}
    for obj_name, sub in edge_refs:
        obj = doc.getObject(obj_name)
        shape = getattr(obj, "Shape", None) if obj is not None else None
        if shape is None:
            raise ToolpathError(f"O objeto '{obj_name}' não tem geometria.")
        try:
            if shape.isNull():
                raise ValueError
            edge = shape.getElement(sub)
        except Exception as exc:
            raise ToolpathError(
                f"A referência {obj_name}:{sub} não existe mais no modelo. Refaça a seleção do contorno."
            ) from exc
        by_obj.setdefault(obj_name, []).append((sub, edge))
    for obj_name, items in by_obj.items():
        obj = doc.getObject(obj_name)
        shape = obj.Shape
        edge_list = list(getattr(shape, "Edges", []) or [])
        for pts3, closed, used_edges in _edges_to_chains(items):
            if len(pts3) < 2:
                continue
            planar, z0 = _slice_z(pts3)
            if not planar:
                raise ToolpathError(
                    "O contorno selecionado não é planar em Z. Selecione cadeias em um mesmo nível Z por operação."
                )
            pts2 = _clean_loop([(x, y) for x, y, _z in pts3]) if closed else _clean_path(
                [(x, y) for x, y, _z in pts3]
            )
            if closed and len(pts2) >= 3 and abs(_signed_area(pts2)) < _tol.POINT:
                continue
            if len(pts2) < 2:
                continue
            refs_chain: list[list[str]] = []
            for edge in used_edges:
                for idx, candidate in enumerate(edge_list):
                    try:
                        if candidate.isSame(edge):
                            pair = [obj_name, f"Edge{idx + 1}"]
                            if pair not in refs_chain:
                                refs_chain.append(pair)
                            break
                    except Exception:
                        continue
            chains.append({
                "points": pts2, "closed": closed, "z_wcs": coord.z_wcs(z0, origin_z),
                "z_global": z0, "refs": refs_chain, "source": "edge", "islands": [],
            })
    if not chains:
        raise ToolpathError("Nenhum contorno válido foi encontrado na seleção.")
    return chains


# ---------------------------------------------------------------------------
# Compatibilidade: contorno 2D único fechado (testes e código antigo)
# ---------------------------------------------------------------------------

def resolve_contour(doc: Any, refs: list[Any]) -> list[tuple[float, float]]:
    """Converte referências em um contorno XY fechado (anti-horário)."""
    if not refs:
        raise ToolpathError("Selecione o contorno no modelo (aba Geometria) antes de gerar.")
    clean: list[tuple[str, str]] = []
    for ref in refs:
        if isinstance(ref, (list, tuple)) and len(ref) == 2:
            clean.append((str(ref[0]), str(ref[1])))
    if not clean:
        raise ToolpathError("Nenhuma geometria válida selecionada para o contorno.")
    kinds = []
    for obj_name, sub in clean:
        obj = doc.getObject(obj_name) if hasattr(doc, "getObject") else None
        if obj is None:
            raise ToolpathError(f"Referência perdida: o objeto '{obj_name}' não existe mais no documento.")
        type_id = str(getattr(obj, "TypeId", ""))
        if type_id.startswith("Sketcher::") or sub in ("Sketch", ""):
            kinds.append("sketch")
        elif sub.startswith("Face"):
            kinds.append("face")
        elif sub.startswith("Edge"):
            kinds.append("edge")
        else:
            raise ToolpathError(f"A referência {obj_name}:{sub} não é uma aresta, face ou sketch.")
    kinds_set = set(kinds)
    if len(kinds_set) > 1 or (("face" in kinds_set or "sketch" in kinds_set) and len(clean) > 1):
        raise ToolpathError(
            "Selecione uma face, um sketch OU arestas de um contorno — não misture tipos na mesma seleção."
        )
    if kinds[0] == "sketch":
        obj_name, _sub = clean[0]
        obj = doc.getObject(obj_name)
        shape = getattr(obj, "Shape", None)
        if shape is None:
            raise ToolpathError(f"O sketch '{getattr(obj, 'Label', obj_name)}' não tem geometria.")
        try:
            if shape.isNull():
                raise ValueError("forma vazia")
            wires = list(getattr(shape, "Wires", []) or [])
            if not wires:
                edges = list(getattr(shape, "Edges", []) or [])
                if not edges:
                    raise ToolpathError("O sketch selecionado está vazio.")
                try:
                    ordered = list(__import__("Part").__sortEdges__(edges))
                except Exception:
                    ordered = edges
                wires = [__import__("Part").Wire(ordered)]
        except ToolpathError:
            raise
        except Exception as exc:
            raise ToolpathError(
                f"Não foi possível ler o sketch '{getattr(obj, 'Label', obj_name)}'. Verifique se ele é fechado."
            ) from exc
        return _largest_wire_loop(wires, "contorno do sketch")
    if kinds[0] == "face":
        obj_name, sub = clean[0]
        obj = doc.getObject(obj_name)
        shape = getattr(obj, "Shape", None)
        if shape is None:
            raise ToolpathError(f"O objeto '{getattr(obj, 'Label', obj_name)}' não tem geometria.")
        try:
            if shape.isNull():
                raise ValueError("forma vazia")
            face = shape.getElement(sub)
            wires = list(getattr(face, "Wires", []) or [])
        except Exception as exc:
            raise ToolpathError(
                f"A referência {obj_name}:{sub} não existe mais no modelo. Refaça a seleção do contorno."
            ) from exc
        if not wires:
            raise ToolpathError(f"A face {obj_name}:{sub} não tem contorno fechado.")
        return _largest_wire_loop(wires, "contorno da face")
    # arestas (clicar em uma aresta horizontal sozinha completa o laço planar)
    expanded_edges = expand_chain_refs(doc, [[n, s_] for n, s_ in clean])
    clean = [(r[0], r[1]) for r in expanded_edges]
    edges = []
    for obj_name, sub in clean:
        obj = doc.getObject(obj_name)
        if obj is None:
            raise ToolpathError(f"Referência perdida: o objeto '{obj_name}' não existe mais no documento.")
        shape = getattr(obj, "Shape", None)
        if shape is None:
            raise ToolpathError(f"O objeto '{obj_name}' não tem geometria.")
        try:
            if shape.isNull():
                raise ValueError("forma vazia")
            element = shape.getElement(sub)
        except Exception as exc:
            raise ToolpathError(
                f"A referência {obj_name}:{sub} não existe mais no modelo. Refaça a seleção do contorno."
            ) from exc
        edges.append(element)
    try:
        try:
            ordered = list(__import__("Part").__sortEdges__(edges))
        except Exception:
            ordered = list(edges)
        wire = __import__("Part").Wire(ordered) if len(ordered) > 1 else ordered[0]
        if not wire.isClosed():
            raise ToolpathError("As arestas selecionadas não formam um contorno fechado. Selecione as arestas de um laço fechado.")
        return _ccw(_wire_polygon(wire))
    except ToolpathError:
        raise
    except Exception as exc:
        raise ToolpathError(
            "Não foi possível montar um contorno fechado com as arestas selecionadas. "
            "Verifique se elas se conectam formando um laço."
        ) from exc


def _loop_from_wire(wire: Any, exciton_context: str = "contorno") -> list[tuple[float, float]]:
    try:
        if not wire.isClosed():
            raise ToolpathError(f"O {exciton_context} selecionado não é fechado.")
        pts = _wire_polygon(wire)
    except ToolpathError as exc:
        if "não é fechado" in str(exc):
            raise ToolpathError(f"O {exciton_context} selecionado não é fechado.") from exc
        raise
    if len(pts) < 3 or abs(_signed_area(pts)) < _tol.POINT:
        raise ToolpathError(f"O {exciton_context} selecionado não tem área útil no plano XY.")
    return _ccw(pts)


def _largest_wire_loop(wires: list[Any], exciton_context: str = "contorno") -> list[tuple[float, float]]:
    best: list[tuple[float, float]] | None = None
    best_area = 0.0
    for wire in wires:
        try:
            pts = _loop_from_wire(wire, exciton_context)
        except ToolpathError:
            continue
        area = abs(_signed_area(pts))
        if area > best_area:
            best_area = area
            best = pts
    if best is None or best_area < _tol.POINT:
        raise ToolpathError(
            f"Não foi possível obter um {exciton_context} fechado e com área a partir da seleção."
        )
    return best


def _wire_loop_raw(wire: Any) -> list[tuple[float, float]]:
    return _wire_polygon(wire)


# ---------------------------------------------------------------------------
# Offset e utilidades de lead/rampa
# ---------------------------------------------------------------------------

def offset_contour(points: list[tuple[float, float]], offset: float) -> list[tuple[float, float]]:
    """Offset 2D do polígono fechado via OCCT (positivo = para fora em CCW)."""
    if abs(offset) < _tol.EPS:
        return _ccw(points)
    try:
        import FreeCAD as App
        import Part
    except Exception as exc:  # pragma: no cover
        raise ToolpathError(f"FreeCAD Part indisponível: {exc}") from exc
    loop = _ccw(points)
    wire = Part.makePolygon([App.Vector(x, y, 0.0) for x, y in loop + [loop[0]]])
    try:
        result = wire.makeOffset2D(float(offset), 2)
        wires = list(getattr(result, "Wires", []) or [])
    except Exception as exc:
        raise ToolpathError(f"Não foi possível calcular o offset da ferramenta: {exc}") from exc
    candidates = []
    best: list[tuple[float, float]] | None = None
    best_area = 0.0
    for candidate in wires:
        try:
            raw = candidate.discretize(Deflection=0.05)
        except Exception:
            continue
        pts = _clean_loop([(float(p.x), float(p.y)) for p in raw])
        if len(pts) < 3:
            continue
        area = abs(_signed_area(pts))
        if area > best_area:
            best_area = area
            best = pts
        candidates.append(pts)
    if best is None or best_area < _tol.POINT:
        raise ToolpathError(
            "O offset da ferramenta esvaziou o contorno (ferramenta grande demais ou sobremetal excessivo)."
        )
    if offset < 0.0 and len(candidates) > 1:
        raise ToolpathError(
            "O offset interno dividiu o contorno em várias regiões; reduza a ferramenta/sobremetal ou selecione um contorno mais simples."
        )
    return _ccw(best)


def _wire_loop_points(wire: Any) -> list[tuple[float, float]]:
    """Pontos XY de um wire fechado, preservando vértices de arestas retas."""
    pts: list[tuple[float, float]] = []
    for edge in getattr(wire, "OrderedEdges", None) or wire.Edges:
        curve = type(getattr(edge, "Curve", None)).__name__
        if curve in ("Line", "LineSegment"):
            raw = [edge.Vertexes[0].Point, edge.Vertexes[-1].Point]
            if pts and (abs(raw[0].x - pts[-1][0]) > _tol.POINT or abs(raw[0].y - pts[-1][1]) > _tol.POINT):
                raw.reverse()
        else:
            raw = list(edge.discretize(Deflection=0.05))
            if pts and len(raw) > 1:
                d0 = (raw[0].x - pts[-1][0]) ** 2 + (raw[0].y - pts[-1][1]) ** 2
                d1 = (raw[-1].x - pts[-1][0]) ** 2 + (raw[-1].y - pts[-1][1]) ** 2
                if d1 < d0:
                    raw.reverse()
        pts.extend((float(p.x), float(p.y)) for p in raw)
    return _clean_loop(pts)


def intersect_region_with_stock_contour(boundary: list[tuple[float, float]],
                                        islands: list[list[tuple[float, float]]],
                                        stock_contour: list[tuple[float, float]],
                                        grow: float) -> list[dict[str, Any]]:
    """Fusion "Stock contours": material a remover = seleção ∩ contorno do bruto.

    O contorno do bruto é expandido por ``grow`` (raio + sobremetal) para que,
    no lado aberto, o centro da ferramenta chegue até o contorno; nos lados de
    parede da cavidade a interseção mantém a parede original. Retorna uma lista
    de regiões ``{"boundary", "islands"}`` (laços internos do resultado viram ilhas).
    """
    try:
        import FreeCAD as App
        import Part
    except Exception as exc:  # pragma: no cover
        raise ToolpathError(f"FreeCAD Part indisponível: {exc}") from exc

    def face_of(loop: list[tuple[float, float]]) -> Any:
        lp = _ccw(loop)
        return Part.Face(Part.makePolygon([App.Vector(x, y, 0.0) for x, y in lp + [lp[0]]]))

    pocket = face_of(boundary)
    for isl in islands:
        pocket = pocket.cut(face_of(isl))
    stock_face = face_of(stock_contour)
    if grow > _tol.EPS:
        try:
            stock_face = stock_face.makeOffset2D(float(grow), 2)
        except Exception as exc:
            raise ToolpathError(f"Não foi possível expandir o contorno do bruto: {exc}") from exc
    common = pocket.common(stock_face)
    regions: list[dict[str, Any]] = []
    for face in getattr(common, "Faces", []) or []:
        if float(face.Area) < _tol.POINT:
            continue
        outer = _wire_loop_points(face.OuterWire)
        if len(outer) < 3:
            continue
        inner: list[list[tuple[float, float]]] = []
        for w in face.Wires:
            if w.isSame(face.OuterWire):
                continue
            pts = _wire_loop_points(w)
            if len(pts) >= 3:
                inner.append(pts)
        regions.append({"boundary": _ccw(outer), "islands": inner})
    return regions


def _quad_bezier(p0: tuple[float, float], ctrl: tuple[float, float], p1: tuple[float, float], steps: int = 8) -> list[tuple[float, float]]:
    pts = []
    for i in range(steps + 1):
        t = i / steps
        x = (1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * ctrl[0] + t ** 2 * p1[0]
        y = (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * ctrl[1] + t ** 2 * p1[1]
        pts.append((x, y))
    return pts


def _lead_in_points(p0: tuple[float, float], p1: tuple[float, float], side: str,
                    lead_type: str, size: float, orientation_sign: float = 1.0,
                    sweep_deg: float = 90.0) -> list[tuple[float, float]]:
    if lead_type == "none" or size <= 0.0 or p0 == p1:
        return [p0]
    tx, ty = _unit(p1[0] - p0[0], p1[1] - p0[1])
    right = (ty, -tx)
    sign = (1.0 if side in ("outside", "center") else -1.0) * orientation_sign
    nx, ny = right[0] * sign, right[1] * sign
    if lead_type == "perp":
        return [(p0[0] + nx * size, p0[1] + ny * size), p0]
    if lead_type == "line":
        start = (p0[0] + nx * size - tx * size * 0.35, p0[1] + ny * size - ty * size * 0.35)
        return [start, p0]
    cx, cy = p0[0] + nx * size, p0[1] + ny * size
    a_end = math.atan2(p0[1] - cy, p0[0] - cx)
    ang = math.radians(max(1.0, min(270.0, float(sweep_deg))))
    pts = _arc_points(cx, cy, size, a_end - ang, a_end, 10)
    pts[-1] = p0
    return pts


def _lead_out_points(p0: tuple[float, float], p_prev: tuple[float, float], side: str,
                     lead_type: str, size: float, orientation_sign: float = 1.0,
                     sweep_deg: float = 90.0) -> list[tuple[float, float]]:
    if lead_type == "none" or size <= 0.0 or p0 == p_prev:
        return [p0]
    tx, ty = _unit(p0[0] - p_prev[0], p0[1] - p_prev[1])
    right = (ty, -tx)
    sign = (1.0 if side in ("outside", "center") else -1.0) * orientation_sign
    nx, ny = right[0] * sign, right[1] * sign
    if lead_type == "perp":
        return [p0, (p0[0] + nx * size, p0[1] + ny * size)]
    if lead_type == "line":
        end = (p0[0] + nx * size + tx * size * 0.35, p0[1] + ny * size + ty * size * 0.35)
        return [p0, end]
    cx, cy = p0[0] + nx * size, p0[1] + ny * size
    a_start = math.atan2(p0[1] - cy, p0[0] - cx)
    ang = math.radians(max(1.0, min(270.0, float(sweep_deg))))
    pts = _arc_points(cx, cy, size, a_start, a_start + ang, 10)
    pts[0] = p0
    return pts


def _depth_levels(top: float, bottom: float, multiple: bool, max_stepdown: float,
                  finish_depth: float = 0.0, finish_depth_passes: int = 0) -> list[float]:
    depth = top - bottom
    if depth <= _tol.EPS:
        raise ToolpathError("A altura do topo precisa ficar acima da altura do fundo.")
    try:
        fd = max(0.0, float(finish_depth or 0.0))
        fp = max(0, int(finish_depth_passes or 0))
    except (TypeError, ValueError):
        fd, fp = 0.0, 0
    if not multiple and not (fd > _tol.EPS and fp > 0):
        return [float(bottom)]
    if multiple and max_stepdown <= _tol.EPS:
        raise ToolpathError("A profundidade máxima por passe precisa ser maior que zero.")
    finish_zone = min(depth, fd * fp) if (fd > _tol.EPS and fp > 0) else 0.0
    rough_bottom = float(bottom) + finish_zone
    rough_depth = depth - finish_zone
    levels: list[float] = []
    if rough_depth > _tol.EPS:
        if multiple:
            count = max(1, int(math.ceil(rough_depth / max_stepdown - _tol.EPS)))
            levels.extend(top - rough_depth * (i + 1) / count for i in range(count))
        else:
            levels.append(rough_bottom)
    if finish_zone > _tol.EPS and fp > 0:
        for k in range(1, fp + 1):
            levels.append(rough_bottom - finish_zone * k / fp)
    if not levels:
        levels = [float(bottom)]
    out: list[float] = []
    for z in levels:
        if not out or abs(float(z) - out[-1]) > 1e-7:
            out.append(float(z))
    if abs(out[-1] - float(bottom)) > 1e-7:
        out.append(float(bottom))
    return out


def _round_polygon_corners(points: list[tuple[float, float]], radius: float,
                           segments: int = 4) -> list[tuple[float, float]]:
    """Arredonda cantos vivos de um polígono fechado com pequenos arcos Bézier."""
    pts = list(points)
    n = len(pts)
    r = max(0.0, float(radius))
    if n < 3 or r <= _tol.EPS:
        return pts
    out: list[tuple[float, float]] = []
    seg = max(2, int(segments))
    for i in range(n):
        p_prev = pts[(i - 1) % n]
        p = pts[i]
        p_next = pts[(i + 1) % n]
        vin = (p[0] - p_prev[0], p[1] - p_prev[1])
        vout = (p_next[0] - p[0], p_next[1] - p[1])
        lin = math.hypot(*vin)
        lout = math.hypot(*vout)
        if lin < _tol.EPS or lout < _tol.EPS:
            out.append(p)
            continue
        cosang = max(-1.0, min(1.0, (vin[0] * vout[0] + vin[1] * vout[1]) / (lin * lout)))
        if cosang > 0.9999:
            out.append(p)
            continue
        d = min(r, lin * 0.25, lout * 0.25)
        ain = (p[0] - vin[0] / lin * d, p[1] - vin[1] / lin * d)
        aout = (p[0] + vout[0] / lout * d, p[1] + vout[1] / lout * d)
        for k in range(seg + 1):
            t = k / seg
            w0 = (1.0 - t) ** 2
            w1 = 2.0 * (1.0 - t) * t
            w2 = t * t
            out.append((w0 * ain[0] + w1 * p[0] + w2 * aout[0],
                        w0 * ain[1] + w1 * p[1] + w2 * aout[1]))
    clean: list[tuple[float, float]] = []
    for p in out:
        if not clean or math.hypot(p[0] - clean[-1][0], p[1] - clean[-1][1]) > 1e-7:
            clean.append(p)
    if len(clean) > 1 and math.hypot(clean[0][0] - clean[-1][0], clean[0][1] - clean[-1][1]) <= 1e-7:
        clean.pop()
    return clean or pts


def _detect_flat_z_levels(operation: Any, ctx: dict[str, float], top: float, bottom: float) -> list[float]:
    """Detecta faces horizontais do modelo em níveis Z internos de usinagem."""
    setup = getattr(operation, "Setup", None)
    model = getattr(setup, "Model", None) if setup is not None else None
    shape = getattr(model, "Shape", None) if model is not None else None
    if shape is None:
        return []
    oz = float(ctx.get("origin_z", 0.0))
    found: list[float] = []
    try:
        faces = list(shape.Faces)
    except Exception:
        return []
    for face in faces:
        try:
            n = face.normalAt(0, 0)
            if abs(float(n.z)) < 0.99:
                continue
            z = coord.to_wcs_z(float(face.CenterOfMass.z), ctx)
        except Exception:
            continue
        if bottom + _tol.LINEAR < z < top - _tol.LINEAR:
            if not any(abs(z - z0) < _tol.LINEAR for z0 in found):
                found.append(round(z, 4))
    return sorted(found, reverse=True)
