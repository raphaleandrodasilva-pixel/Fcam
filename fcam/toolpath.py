"""Núcleo 2,5D — geração de trajetórias neutras (Facear, Contorno, Cavidade, Canal, Chanfro e Furação).

Implementação própria em cima do Part/OCCT do FreeCAD. Os movimentos são
guardados em ToolpathJson como dicionários neutros {type,x,y,z} em
coordenadas do WCS; o campo origin informa onde fica o zero do WCS no
documento para a prévia 3D e para o pós-processador.
"""

from __future__ import annotations

import copy
import json
import math
from typing import Any, Iterable

from . import coords as coord
from . import links as linkmod
from . import operation_params as op


class ToolpathError(RuntimeError):
    """Falha de geração com mensagem para o usuário."""


class GenerationCancelled(ToolpathError):
    """Geração cancelada pelo usuário pelo botão Cancelar."""


# ---------------------------------------------------------------------------
# Contexto de alturas e coordenadas
# ---------------------------------------------------------------------------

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


def _clean_loop(points: list[tuple[float, float]], tol: float = 1e-6) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for x, y in points:
        if not out or math.hypot(x - out[-1][0], y - out[-1][1]) > tol:
            out.append((x, y))
    if len(out) > 1 and math.hypot(out[0][0] - out[-1][0], out[0][1] - out[-1][1]) <= tol:
        out.pop()
    return out


def _clean_path(points: list[tuple[float, float]], tol: float = 1e-6) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for x, y in points:
        if not out or math.hypot(x - out[-1][0], y - out[-1][1]) > tol:
            out.append((x, y))
    return out


def _simplify_path(points: list[tuple[float, float]], tolerance: float,
                   closed: bool = False) -> list[tuple[float, float]]:
    """Simplifica polilinha preservando a forma dentro da tolerância (Douglas-Peucker)."""
    if tolerance <= 1e-9 or len(points) <= 2:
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
    if len(pts) < 3 or abs(_signed_area(pts)) < 1e-6:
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
    if closed and abs(_signed_area(pts)) < 1e-6:
        raise ToolpathError("O contorno selecionado não tem área útil no plano XY.")
    return pts, closed


def _slice_z(poly_or_points: list[tuple[float, float, float]]) -> tuple[bool, float]:
    if not poly_or_points:
        return True, 0.0
    zs = [p[2] for p in poly_or_points]
    z0 = sum(zs) / len(zs)
    return (max(zs) - min(zs) <= 1e-4), z0


def _find_planar_wire_for_edge(shape: Any, edge: Any) -> Any | None:
    """Acha o laço planar fechado (face) que contém uma aresta horizontal."""
    try:
        bb = edge.BoundBox
        if bb.ZMax - bb.ZMin > 1e-4:
            return None
        z0 = (bb.ZMin + bb.ZMax) / 2.0
    except Exception:
        return None
    best = None
    best_area = 0.0
    for wire in list(getattr(shape, "Wires", []) or []):
        try:
            wb = wire.BoundBox
            if wb.ZMax - wb.ZMin > 1e-4 or abs((wb.ZMin + wb.ZMax) / 2.0 - z0) > 1e-4:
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
            if closed and len(pts2) >= 3 and abs(_signed_area(pts2)) < 1e-6:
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
    if len(pts) < 3 or abs(_signed_area(pts)) < 1e-6:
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
    if best is None or best_area < 1e-6:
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
    if abs(offset) < 1e-9:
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
    if best is None or best_area < 1e-6:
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
            if pts and (abs(raw[0].x - pts[-1][0]) > 1e-6 or abs(raw[0].y - pts[-1][1]) > 1e-6):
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
    if grow > 1e-9:
        try:
            stock_face = stock_face.makeOffset2D(float(grow), 2)
        except Exception as exc:
            raise ToolpathError(f"Não foi possível expandir o contorno do bruto: {exc}") from exc
    common = pocket.common(stock_face)
    regions: list[dict[str, Any]] = []
    for face in getattr(common, "Faces", []) or []:
        if float(face.Area) < 1e-6:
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
    if depth <= 1e-9:
        raise ToolpathError("A altura do topo precisa ficar acima da altura do fundo.")
    try:
        fd = max(0.0, float(finish_depth or 0.0))
        fp = max(0, int(finish_depth_passes or 0))
    except (TypeError, ValueError):
        fd, fp = 0.0, 0
    if not multiple and not (fd > 1e-9 and fp > 0):
        return [float(bottom)]
    if multiple and max_stepdown <= 1e-9:
        raise ToolpathError("A profundidade máxima por passe precisa ser maior que zero.")
    finish_zone = min(depth, fd * fp) if (fd > 1e-9 and fp > 0) else 0.0
    rough_bottom = float(bottom) + finish_zone
    rough_depth = depth - finish_zone
    levels: list[float] = []
    if rough_depth > 1e-9:
        if multiple:
            count = max(1, int(math.ceil(rough_depth / max_stepdown - 1e-9)))
            levels.extend(top - rough_depth * (i + 1) / count for i in range(count))
        else:
            levels.append(rough_bottom)
    if finish_zone > 1e-9 and fp > 0:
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
    if n < 3 or r <= 1e-9:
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
        if lin < 1e-9 or lout < 1e-9:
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
        if bottom + 1e-4 < z < top - 1e-4:
            if not any(abs(z - z0) < 1e-4 for z0 in found):
                found.append(round(z, 4))
    return sorted(found, reverse=True)


def _mv(type_: str, x: float, y: float, z: float) -> dict[str, Any]:
    return {"type": type_, "x": round(float(x), 4), "y": round(float(y), 4), "z": round(float(z), 4)}


def _add_rapid(moves: list[dict[str, Any]], x: float, y: float, z: float) -> None:
    if moves:
        last = moves[-1]
        if (last["type"] == "rapid" and abs(last["x"] - x) < 1e-4 and
                abs(last["y"] - y) < 1e-4 and abs(last["z"] - z) < 1e-4):
            return
    moves.append(_mv("rapid", x, y, z))


def _add_move(moves: list[dict[str, Any]], type_: str, x: float, y: float, z: float) -> None:
    if moves:
        last = moves[-1]
        if abs(last["x"] - x) < 1e-5 and abs(last["y"] - y) < 1e-5 and abs(last["z"] - z) < 1e-5:
            return
    moves.append(_mv(type_, x, y, z))


def _add_guarded_link(moves: list[dict[str, Any]], x: float, y: float, z: float) -> None:
    """Ligação em avanço cujo trajeto o próprio gerador já provou livre
    (não é rebaixada a retração quando a verificação geral fica UNKNOWN)."""
    n = len(moves)
    _add_move(moves, "link", x, y, z)
    if len(moves) > n:
        moves[-1]["guarded"] = True


# ---------------------------------------------------------------------------
# Rampa acompanhando o percurso (sem sair do contorno)
# ---------------------------------------------------------------------------

def _path_segments(points: list[tuple[float, float]], closed: bool) -> list[tuple[tuple[float, float], tuple[float, float], float]]:
    segs = []
    n = len(points)
    count = n if closed else n - 1
    for i in range(count):
        a = points[i]
        b = points[(i + 1) % n]
        length = math.hypot(b[0] - a[0], b[1] - a[1])
        if length > 1e-9:
            segs.append((a, b, length))
    return segs


def _path_total_length(points: list[tuple[float, float]], closed: bool) -> float:
    return sum(seg[2] for seg in _path_segments(points, closed))


def _path_between(points: list[tuple[float, float]], closed: bool, start_dist: float,
                  span: float) -> list[tuple[float, float]]:
    """Pontos ao longo do percurso de start_dist até start_dist+span."""
    segs = _path_segments(points, closed)
    if not segs:
        return list(points[:1])
    total = sum(seg[2] for seg in segs)
    if total <= 1e-9:
        return [points[0]]
    if closed:
        start_dist = start_dist % total
        span = max(0.0, min(span, total))
    else:
        start_dist = max(0.0, min(total, start_dist))
        span = max(0.0, min(span, total - start_dist))
    # localiza o segmento inicial
    acc = 0.0
    seg_idx = 0
    offset = 0.0
    for i, (_a, _b, length) in enumerate(segs):
        if start_dist <= acc + length + 1e-12:
            seg_idx = i
            offset = max(0.0, start_dist - acc)
            break
        acc += length
    pts: list[tuple[float, float]] = []
    if span <= 1e-12:
        a, b, length = segs[seg_idx]
        t = min(1.0, max(0.0, offset / length))
        return [(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)]
    remaining = span
    guard = 0
    while remaining > 1e-9 and guard < len(segs) * 4 + 10:
        guard += 1
        a, b, length = segs[seg_idx]
        avail = max(0.0, length - offset)
        take = min(remaining, avail)
        if not pts:
            t0 = min(1.0, max(0.0, offset / length))
            pts.append((a[0] + (b[0] - a[0]) * t0, a[1] + (b[1] - a[1]) * t0))
        t1 = min(1.0, max(0.0, (offset + take) / length))
        end_pt = (a[0] + (b[0] - a[0]) * t1, a[1] + (b[1] - a[1]) * t1)
        if not pts or math.hypot(end_pt[0] - pts[-1][0], end_pt[1] - pts[-1][1]) > 1e-7:
            pts.append(end_pt)
        remaining -= take
        if remaining <= 1e-9:
            break
        seg_idx += 1
        if seg_idx >= len(segs):
            if not closed:
                break
            seg_idx = 0
        offset = 0.0
    return pts


def _ramp_distance(drop: float, angle_deg: float, path_len: float, closed: bool) -> float:
    ang = math.radians(max(0.2, min(45.0, angle_deg)))
    dist = drop / max(math.tan(ang), 1e-6)
    max_span = path_len * (0.5 if closed else 0.85)
    return max(0.2, min(dist, max_span))


def _ramp_behind_closed(points: list[tuple[float, float]], closed: bool,
                        x: float, y: float) -> tuple[list[tuple[float, float]], float, float]:
    """Rotaciona o percurso para começar no vértice mais próximo de (x,y)."""
    if not points:
        return points, 0.0, 0.0
    if not closed:
        return points, 0.0, 0.0
    idx = min(range(len(points)), key=lambda i: (points[i][0] - x) ** 2 + (points[i][1] - y) ** 2)
    return points[idx:] + points[:idx], points[0][0], points[0][1]


def _append_path_ramp(moves: list[dict[str, Any]], path: list[tuple[float, float]], closed: bool,
                      z_from: float, z: float, ramp_type: str, angle: float,
                      ramp_length: float, tool_radius: float,
                      start_dist: float = 0.0) -> tuple[float, float, float, float, float, float]:
    """Desce de z_from até z acompanhando o percurso; depois corta o percurso a z.

    Devolve (x_fim, y_fim, x_anterior, y_anterior, comprimento_cortado, dist_fim).
    """
    total = _path_total_length(path, closed)
    if total <= 1e-9:
        return path[0][0], path[0][1], path[0][0], path[0][1], 0.0, 0.0
    drop = z_from - z
    cut_len = 0.0
    last_xy = path[0]
    prev_xy = path[0]
    if drop <= 1e-9:
        ramp_span = 0.0
    elif ramp_type == "none":
        ramp_span = 0.0
    else:
        if ramp_type == "helix":
            # hélice segue o percurso com descida gradual (segura dentro do offset)
            run = max(0.5, min(float(ramp_length) if ramp_length > 0 else 2.0, total * 0.5))
            ramp_span = max(0.2, min(run, total * 0.5))
        else:
            ramp_span = _ramp_distance(drop, angle, total, closed)
    # pontos da rampa (amostrados ao longo do percurso para descida gradual)
    if ramp_span > 1e-9:
        raw_pts = _path_between(path, closed, start_dist, ramp_span)
        if len(raw_pts) >= 2:
            cum = [0.0]
            for i in range(1, len(raw_pts)):
                cum.append(cum[-1] + math.hypot(raw_pts[i][0] - raw_pts[i - 1][0],
                                                raw_pts[i][1] - raw_pts[i - 1][1]))
            total_raw = cum[-1]
            # Mantém todos os vértices do percurso (não corta cantos) e acrescenta
            # pontos intermediários para a descida gradual.
            targets = sorted(set([round(c, 9) for c in cum]
                                 + [round(total_raw * i / 8, 9) for i in range(9)]))
            rpts = []
            rdist = []
            for target in targets:
                j = 1
                while j < len(cum) and cum[j] < target - 1e-12:
                    j += 1
                if j >= len(cum):
                    pt = raw_pts[-1]
                elif abs(cum[j] - cum[j - 1]) < 1e-12:
                    pt = raw_pts[j]
                else:
                    t = max(0.0, min(1.0, (target - cum[j - 1]) / (cum[j] - cum[j - 1])))
                    pt = (raw_pts[j - 1][0] + (raw_pts[j][0] - raw_pts[j - 1][0]) * t,
                          raw_pts[j - 1][1] + (raw_pts[j][1] - raw_pts[j - 1][1]) * t)
                if rpts and math.hypot(pt[0] - rpts[-1][0], pt[1] - rpts[-1][1]) < 1e-9 and target > 1e-12:
                    rdist[-1] = target
                    continue
                rpts.append(pt)
                rdist.append(target)
        else:
            rpts = raw_pts * 2 if raw_pts else [path[0], path[0]]
            total_raw = 0.0
            rdist = [0.0] * len(rpts)
        for idx, (qx, qy) in enumerate(rpts):
            if total_raw > 1e-12:
                frac = rdist[idx] / total_raw
            else:
                frac = idx / max(1, len(rpts) - 1)
            zz = z_from - drop * frac
            if idx == len(rpts) - 1:
                zz = z
            moves.append(_mv("ramp", qx, qy, zz))
            if idx > 0:
                cut_len += math.hypot(qx - prev_xy[0], qy - prev_xy[1])
                prev_xy = last_xy
            last_xy = (qx, qy)
    # corte a z
    cut_start = start_dist + ramp_span
    if closed:
        cut_span = total
    else:
        cut_span = max(0.0, total - cut_start)
    if cut_span > 1e-9:
        cpts = _path_between(path, closed, cut_start, cut_span)
        # se não houve rampa, garante primeiro ponto no início do percurso
        for idx, (qx, qy) in enumerate(cpts):
            if idx == 0 and ramp_span > 1e-9:
                continue
            _add_move(moves, "cut", qx, qy, z)
            if idx > 0:
                cut_len += math.hypot(qx - prev_xy[0], qy - prev_xy[1])
                prev_xy = last_xy
            last_xy = (qx, qy)
        if len(cpts) == 1:
            last_xy = cpts[0]
    end_dist = (start_dist + ramp_span + (total if closed else max(0.0, total - start_dist - ramp_span)))
    if closed:
        end_dist = end_dist % total if total > 1e-9 else 0.0
    return last_xy[0], last_xy[1], prev_xy[0], prev_xy[1], cut_len, end_dist


def _append_flat_loop(moves: list[dict[str, Any]], path: list[tuple[float, float]], closed: bool,
                      z: float, start_dist: float = 0.0) -> tuple[float, float, float, float, float, float]:
    total = _path_total_length(path, closed)
    if total <= 1e-9:
        return path[0][0], path[0][1], path[0][0], path[0][1], 0.0, 0.0
    pts = _path_between(path, closed, start_dist, total if closed else max(0.0, total - start_dist))
    cut_len = 0.0
    if len(pts) < 2:
        return pts[0][0], pts[0][1], pts[0][0], pts[0][1], 0.0, start_dist
    prev = pts[0]
    second_last = pts[0]
    last = pts[0]
    for qx, qy in pts[1:]:
        _add_move(moves, "cut", qx, qy, z)
        cut_len += math.hypot(qx - prev[0], qy - prev[1])
        second_last = prev
        prev = (qx, qy)
        last = (qx, qy)
    end_dist = (start_dist + (total if closed else max(0.0, total - start_dist)))
    if closed and total > 1e-9:
        end_dist %= total
    return last[0], last[1], second_last[0], second_last[1], cut_len, end_dist


# ---------------------------------------------------------------------------
# Preparação comum
# ---------------------------------------------------------------------------

def _prepare_operation(operation: Any, doc: Any | None = None) -> tuple[Any, Any, dict[str, Any], dict[str, Any], dict[str, float]]:
    doc = doc or operation.Document
    setup = getattr(operation, "Setup", None)
    tool_obj = getattr(operation, "Tool", None)
    if tool_obj is None:
        raise ToolpathError("Selecione uma ferramenta na operação.")
    try:
        tool = tool_obj.Proxy.get_tool_data(tool_obj)
    except Exception as exc:
        raise ToolpathError(f"Não foi possível ler a ferramenta: {exc}") from exc
    params = op.merge_parameters(operation.Proxy.get_parameters(operation))
    ctx = stock_context_for_setup(setup)
    errors = op.validate_parameters(params, tool, ctx, setup=setup)
    if errors:
        raise ToolpathError("; ".join(errors[:3]))
    return doc, setup, tool, params, ctx


def _audit_rapids(moves: list[dict[str, Any]], retract: float, clearance: float) -> None:
    for mv in moves:
        if mv.get("type") == "rapid" and float(mv.get("z", 0.0)) < float(retract) - 1e-4:
            raise ToolpathError(
                "Rápido abaixo do plano de retração detectado na trajetória; operação cancelada."
            )
        if mv.get("type") == "rapid" and float(mv.get("z", 0.0)) > float(clearance) + 1e-4:
            raise ToolpathError("Rápido acima do plano de clearance detectado na trajetória.")


def _kind_is_chamfer(kind: str) -> bool:
    return kind == "mill_chamfer_2d"


def _contour_clockwise(kind: str, geometry: dict[str, Any], side: str) -> bool:
    climb = str(geometry.get("direction", "climb")) != "conventional"
    if side == "outside":
        return climb       # M3 concordante externo = horário
    if side == "inside":
        return not climb   # M3 concordante interno = anti-horário
    return False


def _finish_offsets(rough_offset: float, side: str, finish_passes: int, finish_stepover: float) -> list[float]:
    """Offsets radiais das passadas (sempre afastados >= raio+sobremetal)."""
    count = max(1, int(finish_passes))
    sign = 1.0 if side == "outside" else (-1.0 if side == "inside" else 0.0)
    out = []
    for k in range(count):
        out.append(rough_offset + sign * k * max(0.0, float(finish_stepover)))
    return out


def _effective_bottom(top: float, bottom: float, stock_axial: float, label: str = "operação") -> float:
    if stock_axial < 0.0:
        raise ToolpathError("O sobremetal axial não pode ser negativo.")
    target = bottom + stock_axial
    if target >= top - 1e-9:
        raise ToolpathError(
            f"O sobremetal axial ({stock_axial:.2f} mm) é maior ou igual à profundidade total da {label}."
        )
    return target


def _tab_centers(total: float, passes_cfg: dict[str, Any], warnings: list[str] | None = None) -> list[float]:
    if total <= 1e-9:
        return []
    mode = str(passes_cfg.get("tab_mode", "count") or "count")
    if mode == "positions":
        raw = str(passes_cfg.get("tab_positions", "") or "")
        tokens = [tok for tok in raw.replace(";", ",").replace(" ", ",").split(",") if tok.strip()]
        centers: list[float] = []
        for tok in tokens:
            try:
                ang = float(tok.strip())
            except ValueError:
                if warnings is not None:
                    warnings.append(f"Posição de aba inválida ignorada: {tok!r}.")
                continue
            centers.append((ang % 360.0) / 360.0 * total)
        return centers
    try:
        count = max(0, int(passes_cfg.get("tab_count", 0) or 0))
        start_ang = float(passes_cfg.get("tab_angle", 0.0) or 0.0)
    except (TypeError, ValueError):
        count, start_ang = 0, 0.0
    if count <= 0:
        return []
    return [(((start_ang + 360.0 * i / count) % 360.0) / 360.0) * total for i in range(count)]


def _tab_intervals(total: float, centers: list[float], width: float) -> list[tuple[float, float]]:
    width = max(0.0, min(float(width), total * 0.9 / max(1, len(centers)) if centers else 0.0))
    if width <= 1e-9 or not centers:
        return []
    half = width / 2.0
    intervals: list[tuple[float, float]] = []
    for c in sorted(centers):
        lo, hi = c - half, c + half
        if lo < 0.0:
            intervals.append((0.0, max(0.0, hi)))
            intervals.append((total + lo, total))
        elif hi > total:
            intervals.append((lo, total))
            intervals.append((0.0, hi - total))
        else:
            intervals.append((lo, hi))
    # Mescla intervalos sobrepostos
    intervals.sort()
    merged: list[tuple[float, float]] = []
    for lo, hi in intervals:
        if hi - lo <= 1e-9:
            continue
        if merged and lo <= merged[-1][1] + 1e-9:
            merged[-1] = (merged[-1][0], max(merged[-1][1], hi))
        else:
            merged.append((lo, hi))
    return merged


def _emit_tabbed_loop(moves: list[dict[str, Any]], path: list[tuple[float, float]], z: float,
                      tab_top: float, intervals: list[tuple[float, float]], shape: str) -> tuple[float, float, float, float, float]:
    """Percorre um laço fechado levantando a ferramenta sobre as abas (formas retangular/arredondada/triangular)."""
    total = _path_total_length(path, True)
    cut_len = 0.0
    last = path[0]
    prev = path[0]

    def emit_pts(pts: list[tuple[float, float]], zz: float) -> None:
        nonlocal cut_len, last, prev
        for qx, qy in pts:
            if math.hypot(qx - last[0], qy - last[1]) <= 1e-8 and abs(zz - z) < 1e-8:
                continue
            _add_move(moves, "cut", qx, qy, zz)
            cut_len += math.hypot(qx - last[0], qy - last[1])
            prev = last
            last = (qx, qy)

    cursor = 0.0
    for lo, hi in intervals:
        if lo > cursor + 1e-9:
            seg = _path_between(path, True, cursor, lo - cursor)
            if len(seg) == 1:
                seg = [seg[0]]
            emit_pts(seg, z)
        # atravessa a aba
        p_s = _path_between(path, True, lo, 0.0)[0]
        p_e = _path_between(path, True, hi - 1e-7, 0.0)[0]
        p_mid = _path_between(path, True, (lo + hi) / 2.0, 0.0)[0]
        _add_move(moves, "cut", p_s[0], p_s[1], z)
        if shape == "triangular":
            _add_move(moves, "ramp", p_mid[0], p_mid[1], tab_top)
            _add_move(moves, "ramp", p_e[0], p_e[1], z)
            cut_len += math.hypot(p_mid[0] - p_s[0], p_mid[1] - p_s[1]) + 1.5 * math.hypot(p_e[0] - p_mid[0], p_e[1] - p_mid[1])
            prev = p_mid
            last = p_e
        elif shape == "round":
            _add_move(moves, "plunge", p_s[0], p_s[1], tab_top)
            dx, dy = p_e[0] - p_s[0], p_e[1] - p_s[1]
            chord = math.hypot(dx, dy)
            if chord > 1e-9:
                nx, ny = -dy / chord, dx / chord
                bulge = chord * 0.35
                for k in range(1, 5):
                    t = k / 5.0
                    bx = p_s[0] + (p_e[0] - p_s[0]) * t + nx * bulge * math.sin(math.pi * t)
                    by = p_s[1] + (p_e[1] - p_s[1]) * t + ny * bulge * math.sin(math.pi * t)
                    _add_move(moves, "cut", bx, by, tab_top + 0.0)
                    cut_len += math.hypot(bx - last[0], by - last[1])
                    prev, last = last, (bx, by)
            _add_move(moves, "cut", p_e[0], p_e[1], tab_top)
            _add_move(moves, "plunge", p_e[0], p_e[1], z)
            cut_len += chord
            prev = last
            last = p_e
        else:
            _add_move(moves, "plunge", p_s[0], p_s[1], tab_top)
            _add_move(moves, "cut", p_e[0], p_e[1], tab_top)
            _add_move(moves, "plunge", p_e[0], p_e[1], z)
            cut_len += math.hypot(p_e[0] - p_s[0], p_e[1] - p_s[1])
            prev = p_s
            last = p_e
        cursor = hi
    if cursor < total - 1e-9:
        seg = _path_between(path, True, cursor, total - cursor)
        emit_pts(seg, z)
    # fecha no ponto inicial do laço
    if math.hypot(last[0] - path[0][0], last[1] - path[0][1]) > 1e-8:
        _add_move(moves, "cut", path[0][0], path[0][1], z)
        cut_len += math.hypot(path[0][0] - last[0], path[0][1] - last[1])
        prev, last = last, path[0]
    return last[0], last[1], prev[0], prev[1], cut_len


# ---------------------------------------------------------------------------
# Contorno 2D / Chanfro 2D / Canal
# ---------------------------------------------------------------------------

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
        if chamfer_depth * math.tan(half) > tool_radius + 1e-6:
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
        if entry_target is not None and math.hypot(entry_target[0] - p0[0], entry_target[1] - p0[1]) > 1e-6:
            lead_in = [entry_target, p0]
        else:
            lead_in = _lead_in_points(p0, p1, side, lead_in_type, lead_in_size, orientation_sign, lead_in_sweep)
        start_xy = lead_in[0]
        can_keep = (
            keep_down and initialized
            and math.hypot(start_xy[0] - last_x, start_xy[1] - last_y) <= keep_down_distance + 1e-9
        )
        if not initialized:
            _add_rapid(moves, start_xy[0], start_xy[1], clearance)
            initialized = True
        if can_keep:
            lift_z = min(retract, max(last_z, z_from) + keep_down_lift)
            if abs(lift_z - last_z) > 1e-9:
                _add_move(moves, "link", last_x, last_y, lift_z)
            _add_move(moves, "link", start_xy[0], start_xy[1], lift_z)
            if lift_z > z_from + 1e-9:
                _add_move(moves, "plunge", start_xy[0], start_xy[1], z_from)
        else:
            # rápido de descida só até a retração; abaixo disso, avanço
            _add_rapid(moves, start_xy[0], start_xy[1], retract)
            if retract > z_from + 1e-9:
                _add_move(moves, "plunge", start_xy[0], start_xy[1], z_from)
            elif z_from > retract + 1e-9:
                z_from = retract
        if not lead_vertical and len(lead_in) > 1:
            # Lead horizontal na altura de retração; mergulho vertical no início do contorno.
            if not can_keep:
                _add_rapid(moves, start_xy[0], start_xy[1], retract)
            for k in range(1, len(lead_in)):
                qx, qy = lead_in[k]
                _add_move(moves, "lead_in", qx, qy, retract)
            if retract > z + 1e-9:
                _add_move(moves, "plunge", p0[0], p0[1], z)
            lead_in_done = True
        else:
            lead_in_done = False
        if use_tabs and closed:
            use_ramp = False
        if use_ramp:
            # lead-in na altura de entrada/rampa
            if not lead_in_done:
                for k in range(1, len(lead_in)):
                    qx, qy = lead_in[k]
                    _add_move(moves, "lead_in", qx, qy, z_from)
            end_x, end_y, prev_x, prev_y, ln, end_dist = _append_path_ramp(
                moves, path, closed, z_from, z, ramp_type, ramp_angle, ramp_length, tool_radius
            )
            cut_length += ln
        else:
            if not lead_in_done:
                if z_from > z + 1e-9:
                    _add_move(moves, "plunge", start_xy[0], start_xy[1], z)
                for k in range(1, len(lead_in)):
                    qx, qy = lead_in[k]
                    _add_move(moves, "lead_in", qx, qy, z)
            else:
                if len(lead_in) < 2 and z_from > z + 1e-9:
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
                and math.hypot(end_x - prev_x, end_y - prev_y) > 1e-9):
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
            if exit_target is not None and math.hypot(exit_target[0] - end_x, exit_target[1] - end_y) > 1e-6:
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
            if open_ext_start > 1e-9 and len(pts_wcs) >= 2:
                tx, ty = _unit(pts_wcs[0][0] - pts_wcs[1][0], pts_wcs[0][1] - pts_wcs[1][1])
                pts_wcs = [(pts_wcs[0][0] + tx * open_ext_start, pts_wcs[0][1] + ty * open_ext_start)] + pts_wcs
            if open_ext_end > 1e-9 and len(pts_wcs) >= 2:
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
            if rest_machining and rest_tool_diameter > 2.0 * tool_radius + 1e-9:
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
            if not closed and abs(offset) > 1e-9:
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
                if z_from > z + 1e-9:
                    z_from = min(z_from, retract)
                use_ramp = (ramp_type != "none") and (every_pass or li == 0)
                z_offset = offset
                if closed and taper_angle > 0.0:
                    z_offset = offset - math.tan(math.radians(taper_angle)) * max(0.0, top - z)
                path = path_for_offset(z_offset)
                use_tabs = bool(tabs_enabled and closed and tab_height > 1e-9 and z < tab_top - 1e-9)
                emit_path_pass(path if closed else list(path), closed, z, z_from, li, orientation_sign,
                               use_ramp, use_tabs=use_tabs, tab_top=tab_top)
                prev_level = z
                pass_index += 1
        # P6: rest machining real dos cantos — detecta os cantos do contorno e
        # acrescenta pequenos laços locais no canto (além do passe radial de
        # desbaste, mantido por compatibilidade).
        if closed and rest_machining and rest_tool_diameter > 2.0 * tool_radius + 1e-9:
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
                    if dl < 1e-9:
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
                        if retract > z + 1e-9:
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
        if closed and rest_machining and rest_tool_diameter > 2.0 * tool_radius + 1e-9:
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
                                if area > 1e-6:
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
                                                            pts_loop[0][1] - pts_loop[-1][1]) <= 1e-4:
                            pts_loop.pop()
                        if len(pts_loop) >= 3 and abs(_signed_area(pts_loop)) > 1e-6:
                            boolean_loops.append(_ccw(pts_loop))
                rest_boolean_loops = len(boolean_loops)
                for z in levels:
                    for loop_pts in boolean_loops:
                        sx_b, sy_b = loop_pts[0]
                        if not initialized:
                            _add_rapid(moves, sx_b, sy_b, clearance)
                            initialized = True
                        _add_rapid(moves, sx_b, sy_b, retract)
                        if retract > z + 1e-9:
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
            use_tabs_b = bool(tabs_enabled and closed and tab_height > 1e-9
                              and target_bottom < target_bottom + tab_height - 1e-9)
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
    if ramp_type == "helix" and helix_d > float(tool.get("diameter", 0.0)) + 1e-9:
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
            if c1 <= cur + 1e-9 or c0 >= hi - 1e-9:
                continue
            if c0 > cur + 1e-9:
                out.append((cur, min(c0, hi)))
            cur = max(cur, c1)
            if cur >= hi - 1e-9:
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
        if len(pts) >= 3 and abs(_signed_area(pts)) > 1e-6:
            loops.append(_ccw(pts))
        for isl in ch.get("islands", []) or []:
            ip = _clean_loop([coord.to_wcs_xy(float(x), float(y), ctx) for x, y in isl])
            if len(ip) >= 3 and abs(_signed_area(ip)) > 1e-6:
                loops.append(_ccw(ip))
    loops.sort(key=lambda lp: -abs(_signed_area(lp)))
    out["loops"] = loops
    for i, lp in enumerate(loops):
        cx = sum(p[0] for p in lp) / len(lp)
        cy = sum(p[1] for p in lp) / len(lp)
        depth = 0
        for j, other in enumerate(loops):
            if i == j or abs(_signed_area(other)) <= abs(_signed_area(lp)) + 1e-6:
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
                if L > 1e-9:
                    return (n.x / L, n.y / L, n.z / L)
            except Exception:
                pass
            try:
                surf = face.Surface
                u0, u1, v0, v1 = face.ParameterRange
                n = face.normalAt((u0 + u1) / 2.0, (v0 + v1) / 2.0)
                L = math.sqrt(n.x * n.x + n.y * n.y + n.z * n.z)
                if L > 1e-9:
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


def generate_face_toolpath(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    doc, setup, tool, params, ctx = _prepare_operation(operation, doc)
    heights = op.resolved_heights(params, ctx, setup)
    clearance, retract, feed_z = heights["clearance"], heights["retract"], heights["feed"]
    z_stock_top = float(ctx.get("stock_top", 0.0))
    z_target_model = float(heights["top"])
    passes_cfg = params.get("passes", {})
    geom_cfg = params.get("geometry", {})
    stock_axial = float(passes_cfg.get("stock_to_leave_axial", 0.0) or 0.0)
    if stock_axial < 0.0:
        raise ToolpathError("O sobremetal axial não pode ser negativo.")
    blank_distance = max(0.0, float(passes_cfg.get("blank_distance", 0.0) or 0.0))
    floor_stock = float(passes_cfg.get("floor_stock", 0.0) or 0.0)
    wall_stock = max(0.0, float(passes_cfg.get("wall_stock", 0.0) or 0.0))
    z_target = z_target_model + stock_axial + floor_stock
    if blank_distance > 0.0:
        z_target = max(z_target, z_stock_top - blank_distance)
    if z_stock_top - z_target <= 1e-9:
        raise ToolpathError(
            "Não há material acima do topo do modelo para facear (topo do bruto já está na altura do topo ou sobremetal excessivo)."
        )
    multiple = bool(passes_cfg.get("multiple_depths", True))
    max_stepdown = float(passes_cfg.get("max_stepdown", 0.0) or 0.0)
    levels = _depth_levels(
        z_stock_top, z_target, multiple, max_stepdown,
        float(passes_cfg.get("finish_depth", 0.0) or 0.0),
        int(passes_cfg.get("finish_depth_passes", 0) or 0),
    )
    tool_radius = float(tool.get("diameter", 0.0)) / 2.0
    if tool_radius <= 0.0:
        raise ToolpathError("A ferramenta selecionada tem diâmetro zero.")
    stepover = float(passes_cfg.get("stepover", 0.0) or 0.0)
    if stepover <= 1e-9:
        raise ToolpathError("O passo lateral precisa ser maior que zero para Facear.")
    if stepover >= 2.0 * tool_radius - 1e-9:
        raise ToolpathError(
            f"O passo lateral ({stepover:.2f} mm) precisa ser menor que o diâmetro da ferramenta ({2.0 * tool_radius:.2f} mm)."
        )
    pass_direction = str(passes_cfg.get("pass_direction", "x"))
    pass_mode = str(passes_cfg.get("pass_mode", "zigzag"))
    pass_angle = float(passes_cfg.get("pass_angle", 0.0) or 0.0)
    stock_extension = float(passes_cfg.get("stock_extension", 2.0) if passes_cfg.get("stock_extension") is not None else 2.0)
    angle_rad = math.radians(pass_angle)
    boundary_mode = str(geom_cfg.get("boundary_mode", "stock"))
    tool_position = str(geom_cfg.get("tool_position", "inside"))
    boundary_offset = float(geom_cfg.get("boundary_offset", 0.0) or 0.0)
    pos_delta = {"inside": -tool_radius, "center": 0.0, "outside": tool_radius}.get(tool_position, -tool_radius)
    wall_sign = -1.0 if tool_position in ("inside", "center") else 1.0
    delta = pos_delta + boundary_offset + wall_sign * wall_stock
    origin_x = float(ctx.get("origin_x", 0.0))
    origin_y = float(ctx.get("origin_y", 0.0))
    origin_z = float(ctx.get("origin_z", 0.0))
    geometry_all = operation.Proxy.get_geometry(operation)
    if not isinstance(geometry_all, dict):
        geometry_all = {}
    linking = params.get("linking", {}) if isinstance(params.get("linking"), dict) else {}
    lead_in_type = str(linking.get("lead_in_type", "none") or "none")
    lead_in_size = max(0.0, float(linking.get("lead_in_size", 0.0) or 0.0)) if lead_in_type != "none" else 0.0
    lead_out_type = str(linking.get("lead_out_type", "none") or "none")
    lead_out_size = max(0.0, float(linking.get("lead_out_size", 0.0) or 0.0)) if lead_out_type != "none" else 0.0
    cut_refs = _extra_geometry_refs(geometry_all, "cut_area")
    trim_refs = _extra_geometry_refs(geometry_all, "trim_boundary")
    check_refs, keep_in_refs = check_refs_by_side(geometry_all)
    wall_block = geometry_all.get("wall_geometry") if isinstance(geometry_all.get("wall_geometry"), dict) else {}
    wall_refs = _extra_geometry_refs(geometry_all, "wall_geometry")
    if wall_block.get("auto") and cut_refs:
        try:
            auto_refs = auto_wall_refs(doc, cut_refs)
            if auto_refs:
                wall_refs = auto_refs
        except Exception:
            pass
    cut_regs = resolve_feature_regions(doc, cut_refs, ctx) if cut_refs else None
    trim_regs = resolve_feature_regions(doc, trim_refs, ctx) if trim_refs else None
    check_regs = resolve_feature_regions(doc, check_refs, ctx) if check_refs else None
    keep_in_regs = resolve_feature_regions(doc, keep_in_refs, ctx) if keep_in_refs else None

    def _scan_poly(poly: list[tuple[float, float]], dist: float = 0.0) -> list[tuple[float, float]]:
        pts = [_rotate_pt(p, -angle_rad) for p in poly] if abs(angle_rad) > 1e-12 else list(poly)
        if abs(dist) > 1e-12:
            try:
                pts = offset_contour(pts, dist)
            except ToolpathError:
                pass
        return pts

    trim_scan_outer: list[list[tuple[float, float]]] = []
    trim_scan_islands: list[list[tuple[float, float]]] = []
    check_scan: list[list[tuple[float, float]]] = []
    if trim_regs:
        for lp in trim_regs["outer"]:
            trim_scan_outer.append(_scan_poly(lp, delta))
        for lp in trim_regs["islands"]:
            trim_scan_islands.append(_scan_poly(lp, tool_radius + wall_stock))
    if check_regs:
        for lp in check_regs["loops"]:
            check_scan.append(_scan_poly(lp, tool_radius + wall_stock))
    if keep_in_regs:
        # "Evitar fora": limita o faceamento ao interior do contorno.
        for lp in keep_in_regs["loops"]:
            trim_scan_outer.append(_scan_poly(lp, -(tool_radius + wall_stock)))
    warnings: list[str] = []
    boundaries: list[list[list[float]]] = []
    moves: list[dict[str, Any]] = []
    cut_length = 0.0
    line_index = 0
    # Fim da passada anterior ainda na profundidade (retração adiada): se a
    # próxima começa no mesmo Z e a ligação fica toda fora do bruto, liga direto.
    pending_end: list[float] | None = None
    try:
        _sb = _stock_xy_bounds_wcs(setup, ctx)
        stock_keepout = (_sb[0] - tool_radius, _sb[1] + tool_radius, _sb[2] - tool_radius, _sb[3] + tool_radius)
    except Exception:
        stock_keepout = None

    def _link_outside_stock(a: tuple[float, float], b: tuple[float, float]) -> bool:
        if stock_keepout is None:
            return False
        x0, x1, y0, y1 = stock_keepout
        n = max(2, int(math.hypot(b[0] - a[0], b[1] - a[1]) / 0.25) + 1)
        for k in range(n + 1):
            t = k / n
            px, py = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
            if x0 + 1e-6 < px < x1 - 1e-6 and y0 + 1e-6 < py < y1 - 1e-6:
                return False
        return True

    def flush_pending() -> None:
        nonlocal pending_end
        if pending_end is not None:
            _add_move(moves, "retract", pending_end[0], pending_end[1], retract)
            pending_end = None

    def axis_lines(lo: float, hi: float) -> list[float]:
        span = hi - lo
        if span <= 1e-9:
            return [(lo + hi) / 2.0]
        n = max(2, int(math.ceil(span / stepover - 1e-9)) + 1)
        return [lo + span * i / (n - 1) for i in range(n)]

    face_jobs: list[tuple[tuple[float, float], tuple[float, float], float]] = []

    def emit_line(a: tuple[float, float], b: tuple[float, float], z: float, first: bool) -> None:
        # Enfileira; a emissão é feita nível a nível em ``flush_face_jobs``.
        face_jobs.append((a, b, z))

    def flush_face_jobs() -> None:
        """Emite as linhas nível a nível; no zigue-zague alterna o sentido e
        serpenteia entre níveis para ligar por fora do bruto sem levantar."""
        if not face_jobs:
            return
        zs = sorted({round(z, 6) for _a, _b, z in face_jobs}, reverse=True)
        ref = None
        prev_last_dir = None
        first_emit = not moves
        for lvl, zr in enumerate(zs):
            jobs = [(a, b, z) for a, b, z in face_jobs if abs(round(z, 6) - zr) < 1e-9]
            if ref is None:
                a0, b0, _z0 = jobs[0]
                ref = (b0[0] - a0[0], b0[1] - a0[1])
            canon = []
            for a, b, z in jobs:
                if (b[0] - a[0]) * ref[0] + (b[1] - a[1]) * ref[1] < 0:
                    a, b = b, a
                canon.append((a, b, z))
            if pass_mode != "one_way":
                if lvl % 2 == 1:
                    canon.reverse()
                # 1ª linha do nível no sentido oposto à última do nível anterior.
                start_fwd = True if prev_last_dir is None else (not prev_last_dir)
                out_jobs = []
                for k, (a, b, z) in enumerate(canon):
                    fwd = start_fwd if k % 2 == 0 else (not start_fwd)
                    out_jobs.append((a, b, z) if fwd else (b, a, z))
                    prev_last_dir = fwd
            else:
                out_jobs = canon
            for a, b, z in out_jobs:
                _emit_line_now(a, b, z, first_emit)
                first_emit = False
        face_jobs.clear()

    def _emit_line_now(a: tuple[float, float], b: tuple[float, float], z: float, first: bool) -> None:
        nonlocal cut_length
        if abs(angle_rad) > 1e-12:
            wa, wb = _rotate_pt(a, angle_rad), _rotate_pt(b, angle_rad)
        else:
            wa, wb = a, b
        dx, dy = wb[0] - wa[0], wb[1] - wa[1]
        L = math.hypot(dx, dy)
        ux, uy = (dx / L, dy / L) if L > 1e-9 else (0.0, 0.0)
        sx, sy = (wa[0] - ux * lead_in_size, wa[1] - uy * lead_in_size) if lead_in_size > 0.0 and L > 1e-9 else wa
        ex, ey = (wb[0] + ux * lead_out_size, wb[1] + uy * lead_out_size) if lead_out_size > 0.0 and L > 1e-9 else wb
        nonlocal pending_end
        linked = False
        if (pending_end is not None and not first and pass_mode != "one_way"
                and z <= pending_end[2] + 1e-6
                and _link_outside_stock((pending_end[0], pending_end[1]), (sx, sy))):
            # Ligação entre passadas por fora do bruto, no nível em que estava;
            # se o próximo nível é mais fundo, desce ali mesmo (fora do material).
            _add_guarded_link(moves, sx, sy, pending_end[2])
            if pending_end[2] > z + 1e-6:
                _add_move(moves, "plunge", sx, sy, z)
            pending_end = None
            linked = True
        flush_pending()
        if not linked:
            if first:
                _add_rapid(moves, sx, sy, clearance)
            _add_rapid(moves, sx, sy, retract)
            if retract > feed_z + 1e-9:
                _add_move(moves, "plunge", sx, sy, feed_z)
            if max(feed_z, retract) > z + 1e-9:
                _add_move(moves, "plunge", sx, sy, z)
        if lead_in_size > 0.0 and L > 1e-9:
            _add_move(moves, "lead_in", wa[0], wa[1], z)
            cut_length += lead_in_size
        _add_move(moves, "cut", wb[0], wb[1], z)
        cut_length += math.hypot(wb[0] - wa[0], wb[1] - wa[1])
        if lead_out_size > 0.0 and L > 1e-9:
            _add_move(moves, "lead_out", ex, ey, z)
            cut_length += lead_out_size
        pending_end = [ex, ey, z]

    def _apply_line_masks(intervals: list[tuple[float, float]], fixed: float,
                          horizontal: bool) -> list[tuple[float, float]]:
        out = list(intervals)
        if check_scan:
            cut: list[tuple[float, float]] = []
            for poly in check_scan:
                cut.extend(_line_polygon_intervals(poly, fixed, horizontal))
            if cut:
                out = _subtract_intervals(out, _union_intervals(cut))
        if trim_scan_outer:
            tr: list[tuple[float, float]] = []
            for poly in trim_scan_outer:
                tr.extend(_line_polygon_intervals(poly, fixed, horizontal))
            tr = _union_intervals(tr)
            if trim_scan_islands:
                holes: list[tuple[float, float]] = []
                for poly in trim_scan_islands:
                    holes.extend(_line_polygon_intervals(poly, fixed, horizontal))
                tr = _subtract_intervals(tr, _union_intervals(holes))
            out = _intersect_intervals(out, tr)
        return out

    def emit_clipped_lines(outer_polys: list[list[tuple[float, float]]],
                           island_polys: list[list[tuple[float, float]]]) -> None:
        nonlocal line_index
        if not outer_polys:
            return
        xs = [p[0] for poly in outer_polys for p in poly]
        ys = [p[1] for poly in outer_polys for p in poly]
        xmin, xmax, ymin, ymax = min(xs), max(xs), min(ys), max(ys)
        eps = max(1e-4, min(0.01, stepover * 0.01))
        if pass_direction == "y":
            fixed_vals = axis_lines(xmin + eps, xmax - eps)
            for fixed in fixed_vals:
                base: list[tuple[float, float]] = []
                for poly in outer_polys:
                    base.extend(_line_polygon_intervals(poly, fixed, False))
                base = _union_intervals(base)
                cuts: list[tuple[float, float]] = []
                for poly in island_polys:
                    cuts.extend(_line_polygon_intervals(poly, fixed, False))
                base = _subtract_intervals(base, cuts)
                base = _apply_line_masks(base, fixed, False)
                for lo, hi in base:
                    if hi - lo <= 1e-5:
                        continue
                    for li, z in enumerate(levels):
                        forward = True if pass_mode == "one_way" else (line_index % 2 == 0)
                        a, b = ((fixed, lo), (fixed, hi)) if forward else ((fixed, hi), (fixed, lo))
                        emit_line(a, b, z, first=(line_index == 0 and li == 0))
                        line_index += 1
        else:
            fixed_vals = axis_lines(ymin + eps, ymax - eps)
            for fixed in fixed_vals:
                base = []
                for poly in outer_polys:
                    base.extend(_line_polygon_intervals(poly, fixed, True))
                base = _union_intervals(base)
                cuts = []
                for poly in island_polys:
                    cuts.extend(_line_polygon_intervals(poly, fixed, True))
                base = _subtract_intervals(base, cuts)
                base = _apply_line_masks(base, fixed, True)
                for lo, hi in base:
                    if hi - lo <= 1e-5:
                        continue
                    for li, z in enumerate(levels):
                        forward = True if pass_mode == "one_way" else (line_index % 2 == 0)
                        a, b = ((lo, fixed), (hi, fixed)) if forward else ((hi, fixed), (lo, fixed))
                        emit_line(a, b, z, first=(line_index == 0 and li == 0))
                        line_index += 1

    face_pattern = str(passes_cfg.get("face_pattern", "lines") or "lines")
    face_start = str(passes_cfg.get("face_start", "outside_in") or "outside_in")
    face_climb = str(geom_cfg.get("direction", "climb") or "climb") != "conventional"
    face_ramp_type = str(linking.get("ramp_type", "none") or "none")
    face_ramp_angle = float(linking.get("ramp_angle", 3.0) or 3.0)
    face_ramp_length = float(linking.get("ramp_length", 5.0) or 5.0)
    spiral_supported = not (trim_scan_outer or check_scan)

    def _spiral_loops(base: list[tuple[float, float]]) -> list[list[tuple[float, float]]]:
        loops_s: list[list[tuple[float, float]]] = []
        d = 0.0
        last_ok = None
        for _ in range(2000):
            try:
                lp = offset_contour(base, -d) if d > 1e-12 else list(base)
            except ToolpathError:
                break
            if len(lp) < 3 or abs(_signed_area(lp)) <= 1e-6:
                break
            loops_s.append(lp)
            last_ok = d
            d += stepover
        if last_ok is None:
            return loops_s
        # Núcleo: se sobrou faixa > meio passo até o colapso, um laço a mais.
        lo, hi = last_ok, last_ok + stepover
        for _ in range(14):
            mid = (lo + hi) / 2.0
            try:
                lp = offset_contour(base, -mid)
                ok = len(lp) >= 3 and abs(_signed_area(lp)) > 1e-6
            except ToolpathError:
                ok = False
            if ok:
                lo = mid
            else:
                hi = mid
        if lo - last_ok > 0.5 * stepover:
            try:
                lp = offset_contour(base, -(lo - 1e-3))
                if len(lp) >= 3:
                    loops_s.append(lp)
            except ToolpathError:
                pass
        return loops_s

    def emit_spiral(base_polys: list[list[tuple[float, float]]]) -> None:
        """Faceamento em espiral (laços concêntricos), periferia↔centro."""
        nonlocal cut_length, line_index
        flush_face_jobs()
        flush_pending()
        inside_out = face_start == "inside_out"
        for base in base_polys:
            loops_s = _spiral_loops(base)
            if not loops_s:
                warnings.append("Uma região do faceamento é pequena demais para a espiral.")
                continue
            if inside_out:
                loops_s = list(reversed(loops_s))
            # Periferia→centro: material por dentro (como contorno externo);
            # centro→periferia: material por fora (como cavidade).
            cw = face_climb if not inside_out else (not face_climb)
            loops_s = [_orient_closed(lp, cw) for lp in loops_s]
            for li, z in enumerate(levels):
                prev = None
                for k, lp in enumerate(loops_s):
                    if prev is not None and len(lp) > 1:
                        best = min(range(len(lp)), key=lambda i: (lp[i][0] - prev[0]) ** 2 + (lp[i][1] - prev[1]) ** 2)
                        if best:
                            lp = lp[best:] + lp[:best]
                    start = lp[0]
                    if k == 0:
                        first_any = not moves
                        if not inside_out:
                            # Entra por fora do bruto, na direção centro→início.
                            cxm = sum(p[0] for p in lp) / len(lp)
                            cym = sum(p[1] for p in lp) / len(lp)
                            ux, uy = start[0] - cxm, start[1] - cym
                            ln_u = math.hypot(ux, uy) or 1.0
                            out = (start[0] + ux / ln_u * (tool_radius + 2.0),
                                   start[1] + uy / ln_u * (tool_radius + 2.0))
                            if first_any:
                                _add_rapid(moves, out[0], out[1], clearance)
                            _add_rapid(moves, out[0], out[1], retract)
                            if retract > feed_z + 1e-9:
                                _add_move(moves, "plunge", out[0], out[1], feed_z)
                            _add_move(moves, "plunge", out[0], out[1], z)
                            _add_move(moves, "lead_in", start[0], start[1], z)
                            ex, ey, _px, _py, ln, _ed = _append_flat_loop(moves, lp, True, z, 0.0)
                        else:
                            if first_any:
                                _add_rapid(moves, start[0], start[1], clearance)
                            _add_rapid(moves, start[0], start[1], retract)
                            z_from = min(feed_z, retract)
                            if retract > z_from + 1e-9:
                                _add_move(moves, "plunge", start[0], start[1], z_from)
                            if face_ramp_type != "none":
                                # Centro: entra no material em rampa sobre o 1º laço.
                                ex, ey, _px, _py, ln, _ed = _append_path_ramp(
                                    moves, lp, True, z_from, z, face_ramp_type, face_ramp_angle,
                                    face_ramp_length, tool_radius)
                            else:
                                _add_move(moves, "plunge", start[0], start[1], z)
                                ex, ey, _px, _py, ln, _ed = _append_flat_loop(moves, lp, True, z, 0.0)
                    else:
                        _add_move(moves, "cut", start[0], start[1], z)
                        cut_length += math.hypot(start[0] - prev[0], start[1] - prev[1])
                        ex, ey, _px, _py, ln, _ed = _append_flat_loop(moves, lp, True, z, 0.0)
                    cut_length += ln
                    prev = (ex, ey)
                    line_index += 1
                if prev is not None:
                    _add_move(moves, "retract", prev[0], prev[1], retract)

    tolerance_face = float(passes_cfg.get("tolerance", 0.01) or 0.0)
    smoothing_face = int(passes_cfg.get("smoothing", 0) or 0)
    use_cut_area = bool(cut_regs and cut_regs.get("outer"))
    if boundary_mode == "selection" or use_cut_area:
        loops: list[tuple[float, list[tuple[float, float]]]] = []
        if use_cut_area:
            for lp in cut_regs["loops"]:
                pts = [_rotate_pt(pt, -angle_rad) for pt in lp] if abs(angle_rad) > 1e-12 else list(lp)
                pts = _apply_smoothing(pts, tolerance_face, smoothing_face, True)
                if len(pts) >= 3 and abs(_signed_area(pts)) > 1e-6:
                    loops.append((abs(_signed_area(pts)), pts))
        else:
            geometry = operation.Proxy.get_geometry(operation)
            contour = geometry.get("contour") if isinstance(geometry, dict) else None
            refs = (contour or {}).get("refs") if isinstance(contour, dict) else None
            if not refs:
                raise ToolpathError(
                    "Fronteira = Seleção sem geometria. Na aba Geometria, selecione faces, arestas fechadas ou um sketch."
                )
            chains = resolve_chains(doc, refs, origin_z=origin_z, expand=not is_open_chain(contour))
            for chain in chains:
                if not chain.get("closed"):
                    warnings.append("Contorno aberto da fronteira foi ignorado (a fronteira precisa ser fechada).")
                    continue
                pts = [coord.to_wcs_xy(x, y, ctx) for x, y in chain.get("points", [])]
                if abs(angle_rad) > 1e-12:
                    pts = [_rotate_pt(pt, -angle_rad) for pt in pts]
                pts = _apply_smoothing(pts, tolerance_face, smoothing_face, True)
                if len(pts) < 3 or abs(_signed_area(pts)) < 1e-6:
                    warnings.append("Contorno degenerado da fronteira foi ignorado.")
                    continue
                loops.append((abs(_signed_area(pts)), pts))
                for isl in chain.get("islands", []) or []:
                    ipts = [coord.to_wcs_xy(x, y, ctx) for x, y in isl]
                    if abs(angle_rad) > 1e-12:
                        ipts = [_rotate_pt(pt, -angle_rad) for pt in ipts]
                    ipts = _apply_smoothing(ipts, tolerance_face, smoothing_face, True)
                    if len(ipts) >= 3 and abs(_signed_area(ipts)) > 1e-6:
                        loops.append((abs(_signed_area(ipts)), ipts))
        if not loops:
            raise ToolpathError("Nenhum contorno fechado válido foi encontrado na fronteira selecionada.")
        loops.sort(key=lambda item: -item[0])
        regions: list[dict[str, Any]] = []
        for area, pts in loops:
            containing = None
            for reg in regions:
                if _loops_have_nesting(pts, reg["outer"]):
                    if containing is None or abs(_signed_area(reg["outer"])) < abs(_signed_area(containing["outer"])):
                        containing = reg
            if containing is None:
                regions.append({"outer": pts, "islands": [], "area": area})
            else:
                # Se está dentro de uma ilha existente, ainda é ilha da região; avisa se aninhado demais.
                containing["islands"].append(pts)
        outer_eff: list[list[tuple[float, float]]] = []
        island_eff: list[list[tuple[float, float]]] = []
        for reg in regions:
            outer_world = [_rotate_pt(pt, angle_rad) for pt in reg["outer"]] if abs(angle_rad) > 1e-12 else reg["outer"]
            boundaries.append([[round(x, 4), round(y, 4)] for x, y in outer_world])
            try:
                outer_eff.append(offset_contour(reg["outer"], delta))
            except ToolpathError:
                warnings.append(
                    "Uma fronteira selecionada foi descartada: a ferramenta/offset não deixa região usinável nela."
                )
                continue
            for island in reg["islands"]:
                isl_world = [_rotate_pt(pt, angle_rad) for pt in island] if abs(angle_rad) > 1e-12 else island
                boundaries.append([[round(x, 4), round(y, 4)] for x, y in isl_world])
                try:
                    island_eff.append(offset_contour(island, max(0.0, tool_radius + wall_stock - boundary_offset)))
                except ToolpathError:
                    warnings.append("Uma ilha da fronteira foi mantida sem expansão (offset interno falhou).")
                    island_eff.append(island)
        if not outer_eff:
            raise ToolpathError("A fronteira selecionada não deixou nenhuma área usinável para Facear.")
        if face_pattern == "spiral" and spiral_supported and not island_eff:
            emit_spiral([[_rotate_pt(pt, angle_rad) for pt in poly] if abs(angle_rad) > 1e-12 else list(poly)
                         for poly in outer_eff])
        else:
            if face_pattern == "spiral":
                warnings.append("Espiral não suporta ilhas/Trim/Check no faceamento; usando linhas.")
            emit_clipped_lines(outer_eff, island_eff)
        region_bounds = [min(p[0] for poly in outer_eff for p in poly),
                         max(p[0] for poly in outer_eff for p in poly),
                         min(p[1] for poly in outer_eff for p in poly),
                         max(p[1] for poly in outer_eff for p in poly)]
        boundary_z = round(z_target, 4)
    else:
        is_cylinder = (
            str(getattr(setup, "StockType", "Box") or "Box") == "Cylinder"
            or str(getattr(setup, "StockMode", "FixedBox") or "FixedBox") == "Cylinder"
        )
        if is_cylinder:
            model = getattr(setup, "Model", None)
            shape = getattr(model, "Shape", None) if model is not None else None
            if shape is not None and not shape.isNull():
                box = shape.BoundBox
                cx_m, cy_m = (box.XMin + box.XMax) / 2.0, (box.YMin + box.YMax) / 2.0
            else:
                cx_m = cy_m = 0.0
            cx, cy = coord.to_wcs_xy(cx_m, cy_m, ctx)
            if abs(angle_rad) > 1e-12:
                cx, cy = _rotate_pt((cx, cy), -angle_rad)
            diameter = float(getattr(setup, "StockDiameter", 0.0) or 0.0)
            if diameter <= 0.0:
                length = float(getattr(setup, "StockLength", 0.0) or 0.0)
                width = float(getattr(setup, "StockWidth", 0.0) or 0.0)
                diameter = min(v for v in (length, width) if v > 0.0) if (length > 0 or width > 0) else 0.0
            stock_radius = diameter / 2.0
            if stock_radius <= 1e-6:
                raise ToolpathError("Bruto cilíndrico sem diâmetro válido para Facear.")
            boundaries.append([[round(x, 4), round(y, 4)] for x, y in _circle_polygon(cx, cy, stock_radius)])
            eff_radius = stock_radius + delta
            if eff_radius <= 1e-6:
                raise ToolpathError("A ferramenta/offset não deixa área usinável no bruto cilíndrico.")
            eff_poly = _circle_polygon(cx, cy, eff_radius)
            if face_pattern == "spiral" and spiral_supported:
                emit_spiral([[_rotate_pt(pt, angle_rad) for pt in eff_poly] if abs(angle_rad) > 1e-12 else eff_poly])
            else:
                emit_clipped_lines([eff_poly], [])
            region_bounds = [cx - stock_radius, cx + stock_radius, cy - stock_radius, cy + stock_radius]
        else:
            xmin, xmax, ymin, ymax = _stock_xy_bounds_wcs(setup, ctx)
            boundaries.append([[xmin, ymin], [xmax, ymin], [xmax, ymax], [xmin, ymax]])
            if face_pattern == "spiral" and spiral_supported:
                rect = [(xmin, ymin), (xmax, ymin), (xmax, ymax), (xmin, ymax)]
                try:
                    base_rect = offset_contour(rect, delta) if abs(delta) > 1e-12 else rect
                except ToolpathError as exc:
                    raise ToolpathError("A posição/offset da ferramenta não deixa área usinável no bruto.") from exc
                emit_spiral([base_rect])
                region_bounds = [xmin, xmax, ymin, ymax]
            elif abs(angle_rad) > 1e-12:
                rect = [(xmin, ymin), (xmax, ymin), (xmax, ymax), (xmin, ymax)]
                rect_scan = [_rotate_pt(pt, -angle_rad) for pt in rect]
                try:
                    outer_eff = [offset_contour(rect_scan, delta)]
                except ToolpathError as exc:
                    raise ToolpathError("A posição/offset da ferramenta não deixa área usinável no bruto.") from exc
                emit_clipped_lines(outer_eff, [])
                region_bounds = [xmin, xmax, ymin, ymax]
            else:
                inset = ({"inside": tool_radius, "center": 0.0, "outside": -tool_radius}.get(tool_position, tool_radius)
                         + wall_stock - boundary_offset)
                cx_lo, cx_hi = xmin + inset, xmax - inset
                cy_lo, cy_hi = ymin + inset, ymax - inset
                if cx_lo > cx_hi + 1e-9 or cy_lo > cy_hi + 1e-9:
                    raise ToolpathError("A posição/offset da ferramenta não deixa área usinável no bruto.")
                if cx_lo > cx_hi:
                    cx_lo = cx_hi = (xmin + xmax) / 2.0
                if cy_lo > cy_hi:
                    cy_lo = cy_hi = (ymin + ymax) / 2.0
                margin = tool_radius + stock_extension
                first_move = True
                if pass_direction == "y":
                    for fixed in axis_lines(cx_lo, cx_hi):
                        forward = True if pass_mode == "one_way" else (line_index % 2 == 0)
                        segs = [(ymin - margin, ymax + margin)]
                        if trim_scan_outer or check_scan:
                            segs = _apply_line_masks(segs, fixed, False)
                        for lo_y, hi_y in segs:
                            if hi_y - lo_y <= 1e-5:
                                continue
                            a = (fixed, lo_y if forward else hi_y)
                            b = (fixed, hi_y if forward else lo_y)
                            for li, z in enumerate(levels):
                                emit_line(a, b, z, first=first_move and li == 0)
                                if first_move and li == 0:
                                    first_move = False
                                line_index += 1
                else:
                    for fixed in axis_lines(cy_lo, cy_hi):
                        forward = True if pass_mode == "one_way" else (line_index % 2 == 0)
                        segs = [(xmin - margin, xmax + margin)]
                        if trim_scan_outer or check_scan:
                            segs = _apply_line_masks(segs, fixed, True)
                        for lo_x, hi_x in segs:
                            if hi_x - lo_x <= 1e-5:
                                continue
                            a = (lo_x if forward else hi_x, fixed)
                            b = (hi_x if forward else lo_x, fixed)
                            for li, z in enumerate(levels):
                                emit_line(a, b, z, first=first_move and li == 0)
                                if first_move and li == 0:
                                    first_move = False
                                line_index += 1
                region_bounds = [xmin, xmax, ymin, ymax]
        boundary_z = round(z_stock_top, 4)

    flush_face_jobs()
    flush_pending()
    if moves:
        last = moves[-1]
        _add_rapid(moves, last["x"], last["y"], clearance)
    else:
        warnings.append("Nenhum passe de Facear intercetou a fronteira selecionada.")
    _audit_rapids(moves, retract, clearance)
    summary = op.computed_summary(params, tool, ctx, setup=setup)
    warnings = list(summary.get("warnings", [])) + warnings
    return {
        "kind": "mill_face",
        "moves": moves,
        "warnings": warnings,
        "levels": [round(float(z), 4) for z in levels],
        "passes": len(levels),
        "passes_lateral": line_index // max(1, len(levels)),
        "cut_length": round(cut_length, 3),
        "region": [round(v, 4) for v in region_bounds],
        "boundaries": boundaries,
        "boundary_z": boundary_z,
        "origin": _origin(ctx),
        "cut_area": bool(use_cut_area),
        "trim_boundary": bool(trim_scan_outer),
        "check": bool(check_scan),
        "wall_refs": len(wall_refs),
        "wall_stock": wall_stock,
        "floor_stock": floor_stock,
        "blank_distance": blank_distance,
    }


# ---------------------------------------------------------------------------
# Cavidade 2D (mill_pocket_2d)
# ---------------------------------------------------------------------------

def _pocket_geometry(operation: Any, doc: Any, params: dict[str, Any], ctx: dict[str, float],
                     heights: dict[str, float], *,
                     geometry_override: dict[str, Any] | None = None
                     ) -> tuple[list[dict[str, Any]], list[str]]:
    geometry = (
        geometry_override
        if geometry_override is not None
        else operation.Proxy.get_geometry(operation)
    )
    # Lado por contorno (dentro/fora) também na prévia ao vivo, que passa a
    # geometria do editor em ``geometry_override``. A chamada recursiva abaixo
    # remove ``adaptive_contours``, então não há laço.
    if getattr(operation, "Kind", "") in ("mill_adaptive", "mill_pocket_2d"):
        saved_groups = geometry.get("adaptive_contours") if isinstance(geometry, dict) else None
        if isinstance(saved_groups, list):
            grouped_refs: dict[str, list[Any]] = {"inside": [], "outside": []}
            for item in saved_groups:
                if not isinstance(item, dict):
                    continue
                side = str(item.get("side", ""))
                refs = item.get("refs")
                if side not in grouped_refs or not isinstance(refs, list):
                    continue
                for ref in refs:
                    if (
                        isinstance(ref, (list, tuple))
                        and len(ref) == 2
                        and list(ref) not in grouped_refs[side]
                    ):
                        grouped_refs[side].append(list(ref))
            if any(grouped_refs.values()):
                regions: list[dict[str, Any]] = []
                warnings: list[str] = []
                for side in ("inside", "outside"):
                    refs = grouped_refs[side]
                    if not refs:
                        continue
                    side_geometry = dict(geometry)
                    side_geometry.pop("adaptive_contours", None)
                    side_geometry["contour"] = {"refs": refs}
                    side_geometry["boundary_side"] = side
                    side_regions, side_warnings = _pocket_geometry(
                        operation, doc, params, ctx, heights,
                        geometry_override=side_geometry,
                    )
                    regions.extend(side_regions)
                    warnings.extend(side_warnings)
                return regions, warnings
    cut_area_refs = _extra_geometry_refs(geometry, "cut_area")
    contour = geometry.get("contour") if isinstance(geometry, dict) else None
    refs = cut_area_refs or ((contour or {}).get("refs") if isinstance(contour, dict) else None)
    if not refs:
        alt = geometry.get("contour") if isinstance(geometry, dict) else None
        if isinstance(alt, list):
            refs = alt
    if not refs:
        raise ToolpathError(
            "Nenhuma geometria de cavidade selecionada. Na aba Geometria, selecione as faces do fundo ou os contornos das cavidades."
        )
    origin_x = float(ctx.get("origin_x", 0.0))
    origin_y = float(ctx.get("origin_y", 0.0))
    origin_z = float(ctx.get("origin_z", 0.0))
    chains = resolve_chains(doc, refs, origin_z=origin_z, expand=not is_open_chain(contour))
    warnings: list[str] = []
    regions: list[dict[str, Any]] = []
    parameter_geometry = params.get("geometry", {}) if isinstance(params.get("geometry"), dict) else {}
    boundary_side = (
        str(geometry.get("boundary_side") or "inside")
        if isinstance(geometry, dict)
        else "inside"
    )
    if (
        getattr(operation, "Kind", "") == "mill_adaptive"
        and not (isinstance(geometry, dict) and geometry.get("boundary_side"))
    ):
        boundary_side = str(parameter_geometry.get("boundary_side") or boundary_side)

    if boundary_side == "outside":
        # Bolsão/Adaptive "Fora da área": a seleção vira ilha protegida e a
        # usinagem ocorre ao redor dela, dentro da fronteira do bruto.
        islands_out: list[list[tuple[float, float]]] = []
        floor_z_out: float | None = None
        for chain in chains:
            if not chain.get("closed"):
                warnings.append("Fora da área: contorno aberto foi ignorado (selecione contornos fechados).")
                continue
            pts_is = [coord.to_wcs_xy(x, y, ctx) for x, y in chain.get("points", [])]
            if len(pts_is) < 3 or abs(_signed_area(pts_is)) < 1e-6:
                warnings.append("Fora da área: contorno degenerado foi ignorado.")
                continue
            islands_out.append(pts_is)
            if floor_z_out is None and chain.get("source") == "face":
                try:
                    floor_z_out = coord.to_wcs_z(float(chain.get("z_global", 0.0)), ctx)
                except Exception:
                    pass
        if not islands_out:
            raise ToolpathError("Fora da área: selecione uma face ou contorno fechado que será a ilha protegida.")
        outer_poly: list[tuple[float, float]] | None = None
        stock_boundary = geometry.get("stock_boundary") if isinstance(geometry, dict) else None
        sb_refs = stock_boundary.get("refs") if isinstance(stock_boundary, dict) else None
        if sb_refs:
            try:
                sb_chains = resolve_chains(doc, sb_refs, origin_z=origin_z, expand=True)
                candidates: list[list[tuple[float, float]]] = []
                for ch in sb_chains:
                    if not ch.get("closed"):
                        continue
                    poly_sb = [coord.to_wcs_xy(px, py, ctx) for px, py in ch.get("points", [])]
                    if len(poly_sb) >= 3 and abs(_signed_area(poly_sb)) > 1e-6:
                        candidates.append(poly_sb)
                if candidates:
                    outer_poly = max(candidates, key=lambda p: abs(_signed_area(p)))
            except ToolpathError as exc:
                warnings.append(f"Fronteira do bruto selecionada não pôde ser lida: {exc}")
        if outer_poly is None:
            setup = getattr(operation, "Setup", None)
            if setup is not None:
                xmin, xmax, ymin, ymax = _stock_xy_bounds_wcs(setup, ctx)
                outer_poly = [(xmin, ymin), (xmax, ymin), (xmax, ymax), (xmin, ymax)]
            else:
                xs = [p[0] for lp in islands_out for p in lp]
                ys = [p[1] for lp in islands_out for p in lp]
                margin = 10.0
                outer_poly = [(min(xs) - margin, min(ys) - margin), (max(xs) + margin, min(ys) - margin),
                              (max(xs) + margin, max(ys) + margin), (min(xs) - margin, max(ys) + margin)]
        # Remove ilhas totalmente fora do contorno externo.
        kept: list[list[tuple[float, float]]] = []
        for isl in islands_out:
            if all(_point_in_polygon(pt, outer_poly) for pt in isl):
                kept.append(isl)
            else:
                warnings.append("Fora da área: ilha fora da fronteira do bruto foi ignorada.")
        if not kept:
            raise ToolpathError("Fora da área: nenhuma ilha ficou dentro da fronteira do bruto.")
        # Ilhas aninhadas: um laço dentro de outro vira o furo da ilha (região
        # usinável própria); ilhas dentro desse furo voltam a ser protegidas.
        areas = [abs(_signed_area(lp)) for lp in kept]
        parents: list[int | None] = [None] * len(kept)
        for i, lp_i in enumerate(kept):
            ci = (sum(p[0] for p in lp_i) / len(lp_i), sum(p[1] for p in lp_i) / len(lp_i))
            best_parent = None
            best_area = None
            for j, lp_j in enumerate(kept):
                if i == j or areas[j] <= areas[i] + 1e-6:
                    continue
                if _point_in_polygon(ci, lp_j):
                    if best_area is None or areas[j] < best_area:
                        best_area = areas[j]
                        best_parent = j
            parents[i] = best_parent
        depth = [0] * len(kept)
        for i in range(len(kept)):
            d = 0
            cur = parents[i]
            while cur is not None and d <= len(kept):
                d += 1
                cur = parents[cur]
            depth[i] = d
        top_islands = [kept[i] for i in range(len(kept)) if depth[i] % 2 == 0 and parents[i] is None]
        if not top_islands:
            # fallback defensivo: mantém os maiores como ilhas
            top_islands = [lp for _, lp in sorted(zip(areas, kept), key=lambda it: -it[0])[:1]]
        regions.append({"boundary": outer_poly, "islands": top_islands, "floor_z": floor_z_out})
        # Cada laço em profundidade ímpar (furo de uma ilha) é uma região
        # usinável; seus filhos pares são as ilhas protegidas dentro do furo.
        for i, lp in enumerate(kept):
            if depth[i] % 2 == 1:
                child_islands = [kept[j] for j in range(len(kept))
                                 if parents[j] == i and depth[j] % 2 == 0]
                regions.append({"boundary": lp, "islands": child_islands,
                                "floor_z": floor_z_out})
        return regions, warnings

    def add_face_region(chain: dict[str, Any]) -> None:
        pts = [coord.to_wcs_xy(x, y, ctx) for x, y in chain.get("points", [])]
        if not chain.get("closed") or len(pts) < 3 or abs(_signed_area(pts)) < 1e-6:
            warnings.append("Contorno de face aberto/degenerado foi ignorado na cavidade.")
            return
        islands = []
        for isl in chain.get("islands", []) or []:
            ipts = [coord.to_wcs_xy(x, y, ctx) for x, y in isl]
            if len(ipts) >= 3 and abs(_signed_area(ipts)) > 1e-6:
                islands.append(ipts)
            else:
                warnings.append("Laço interno degenerado foi ignorado na cavidade.")
        floor_z = coord.to_wcs_z(float(chain.get("z_global", 0.0)), ctx)
        regions.append({"boundary": pts, "islands": islands, "floor_z": floor_z})

    for chain in chains:
        if chain.get("source") == "face":
            add_face_region(chain)
    # Cadeias de arestas/sketch: aninhamento define cavidades e ilhas.
    loose: list[tuple[float, list[tuple[float, float]]]] = []
    for chain in chains:
        if chain.get("source") == "face":
            continue
        if not chain.get("closed"):
            warnings.append("Contorno aberto foi ignorado na cavidade (selecione contornos fechados).")
            continue
        pts = [coord.to_wcs_xy(x, y, ctx) for x, y in chain.get("points", [])]
        if len(pts) < 3 or abs(_signed_area(pts)) < 1e-6:
            warnings.append("Contorno degenerado foi ignorado na cavidade.")
            continue
        loose.append((abs(_signed_area(pts)), pts))
    loose.sort(key=lambda item: -item[0])
    for _area, pts in loose:
        containing = None
        for reg in regions:
            if _loops_have_nesting(pts, reg["boundary"]):
                if containing is None or abs(_signed_area(reg["boundary"])) < abs(_signed_area(containing["boundary"])):
                    containing = reg
        if containing is not None:
            # Dentro de uma ilha existente? Ainda aninhado; vira ilha da mesma cavidade.
            containing["islands"].append(pts)
        else:
            regions.append({"boundary": pts, "islands": [], "floor_z": None})
    if not regions:
        raise ToolpathError("Nenhuma cavidade fechada válida foi encontrada na seleção.")
    return regions, warnings


def apply_stock_boundary(doc: Any, geometry_cfg: dict[str, Any], ctx: dict[str, float],
                         regions: list[dict[str, Any]], clearance_margin: float,
                         warnings: list[str]) -> list[dict[str, Any]]:
    """Recorta as regiões pela "Fronteira do bruto" selecionada (Cavidade e Adaptive)."""
    stock_boundary_poly: list[tuple[float, float]] | None = None
    stock_boundary = geometry_cfg.get("stock_boundary") if isinstance(geometry_cfg, dict) else None
    sb_refs = stock_boundary.get("refs") if isinstance(stock_boundary, dict) else None
    if sb_refs:
        try:
            sb_chains = resolve_chains(doc, sb_refs, origin_z=float(ctx.get("origin_z", 0.0)), expand=True)
            candidates: list[list[tuple[float, float]]] = []
            for ch in sb_chains:
                if not ch.get("closed"):
                    warnings.append("Contorno do bruto aberto foi ignorado na contenção da cavidade.")
                    continue
                poly = [coord.to_wcs_xy(px, py, ctx) for px, py in ch.get("points", [])]
                if len(poly) >= 3 and abs(_signed_area(poly)) > 1e-6:
                    candidates.append(poly)
            if candidates:
                candidates.sort(key=lambda poly: -abs(_signed_area(poly)))
                stock_boundary_poly = candidates[0]
        except ToolpathError as exc:
            warnings.append(f"Fronteira do bruto selecionada não pôde ser lida: {exc}")
    boundary_side_cfg = str(geometry_cfg.get("boundary_side", "inside") or "inside")
    if stock_boundary_poly is not None and boundary_side_cfg != "outside":
        # Fusion: contorno do bruto = onde há material; usina a interseção
        # (recorta/abre a cavidade em vez de descartar laços).
        clipped_regions: list[dict[str, Any]] = []
        for region in regions:
            for piece in intersect_region_with_stock_contour(
                    list(region["boundary"]), [list(i) for i in region.get("islands", [])],
                    stock_boundary_poly, clearance_margin):
                new_region = dict(region)
                new_region.update(piece)
                clipped_regions.append(new_region)
        if not clipped_regions:
            raise ToolpathError("O contorno do bruto selecionado não cruza nenhuma cavidade selecionada.")
        if len(clipped_regions) < len(regions):
            warnings.append("Cavidade sem interseção com o contorno do bruto foi ignorada.")
        regions = clipped_regions
    return regions


def _raster_link_ok(a: tuple[float, float], b: tuple[float, float],
                    polys: list[list[tuple[float, float]]]) -> bool:
    """Ligação reta a→b dentro de ``polys[0]`` e fora das ilhas ``polys[1:]``.

    Verifica cruzamento de bordas e pontos intermediários (pega cordas que
    cortam uma quina com as duas pontas sobre as bordas).
    """
    if not polys:
        return True
    for poly in polys:
        n = len(poly)
        for i in range(n):
            if _segments_intersect(a, b, poly[i], poly[(i + 1) % n]):
                return False
    length = math.hypot(b[0] - a[0], b[1] - a[1])
    samples = max(3, min(200, int(length / 0.25)))
    for k in range(1, samples):
        t = k / samples
        p = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
        if len(polys[0]) >= 3 and not _point_in_polygon(p, polys[0]) \
                and _polyline_min_distance([p], False, polys[0]) > 1e-4:
            return False
        for isl in polys[1:]:
            if len(isl) >= 3 and _point_in_polygon(p, isl) \
                    and _polyline_min_distance([p], False, isl) > 1e-4:
                return False
    return True


def pocket_raster_chains(inner_boundary: list[tuple[float, float]],
                         expanded_islands: list[list[tuple[float, float]]],
                         stepover: float, angle_deg: float, zigzag: bool) -> list[list[tuple[float, float]]]:
    """Varredura da cavidade em linhas paralelas ao ângulo dado.

    ``inner_boundary``/``expanded_islands`` já são o espaço do centro da ferramenta.
    Zigue-zague liga linhas vizinhas com um passe de corte quando a ligação fica
    dentro da área; paralelo devolve uma cadeia por linha, todas no mesmo sentido.
    """
    if stepover <= 1e-9 or len(inner_boundary) < 3:
        return []
    ang = math.radians(float(angle_deg or 0.0))
    ca, sa = math.cos(ang), math.sin(ang)

    def to_local(p: tuple[float, float]) -> tuple[float, float]:
        return (p[0] * ca + p[1] * sa, -p[0] * sa + p[1] * ca)

    def to_world(p: tuple[float, float]) -> tuple[float, float]:
        return (p[0] * ca - p[1] * sa, p[0] * sa + p[1] * ca)

    polys = [[to_local(p) for p in inner_boundary]] + [[to_local(p) for p in isl] for isl in expanded_islands]
    ys = [p[1] for p in polys[0]]
    y0, y1 = min(ys), max(ys)
    span = y1 - y0
    if span <= 1e-9:
        return []
    nrows = max(1, int(math.ceil(span / stepover - 1e-9)))
    step = span / nrows
    rows: list[list[tuple[float, float]]] = []  # por linha: segmentos (x0, x1)
    row_y: list[float] = []
    eps = 1e-6
    for r in range(nrows + 1):
        y = y0 + r * step
        y = min(max(y, y0 + eps), y1 - eps)
        xs: list[float] = []
        for poly in polys:
            n = len(poly)
            for i in range(n):
                (ax, ay), (bx, by) = poly[i], poly[(i + 1) % n]
                if (ay <= y < by) or (by <= y < ay):
                    xs.append(ax + (y - ay) * (bx - ax) / (by - ay))
        xs.sort()
        segs = [(xs[k], xs[k + 1]) for k in range(0, len(xs) - 1, 2) if xs[k + 1] - xs[k] > 1e-4]
        rows.append(segs)
        row_y.append(y)
    used = [[False] * len(segs) for segs in rows]
    chains: list[list[tuple[float, float]]] = []
    if not zigzag:
        for r, segs in enumerate(rows):
            for (xa, xb) in segs:
                chains.append([to_world((xa, row_y[r])), to_world((xb, row_y[r]))])
        return chains
    for r0 in range(len(rows)):
        for k0 in range(len(rows[r0])):
            if used[r0][k0]:
                continue
            used[r0][k0] = True
            forward = True
            xa, xb = rows[r0][k0]
            pts = [(xa, row_y[r0]), (xb, row_y[r0])]
            r = r0
            while r + 1 < len(rows):
                end = pts[-1]
                nxt_forward = not forward
                best = None
                for k, (ca_x, cb_x) in enumerate(rows[r + 1]):
                    if used[r + 1][k]:
                        continue
                    start_x = ca_x if nxt_forward else cb_x
                    start = (start_x, row_y[r + 1])
                    # Ligação curta (≈ passo) e sem cruzar bordas.
                    if abs(start_x - end[0]) > 3.0 * step + 1e-6:
                        continue
                    if not _raster_link_ok(end, start, polys):
                        continue
                    best = (k, start, (cb_x if nxt_forward else ca_x))
                    break
                if best is None:
                    break
                k, start, other_x = best
                used[r + 1][k] = True
                pts.append(start)
                pts.append((other_x, row_y[r + 1]))
                forward = nxt_forward
                r += 1
            chains.append([to_world(p) for p in pts])
    return chains


def offset_region_loops(boundary: list[tuple[float, float]],
                        islands: list[list[tuple[float, float]]],
                        distance: float) -> list[tuple[list[tuple[float, float]], bool]]:
    """Offset interno da região (contorno menos ilhas) a ``distance``.

    Devolve [(laço, é_ilha)], com as fusões/divisões entre parede e ilhas
    resolvidas pelo OCCT. Lista vazia quando a região some.
    """
    try:
        import FreeCAD as App
        import Part
    except Exception as exc:  # pragma: no cover
        raise ToolpathError(f"FreeCAD Part indisponível: {exc}") from exc

    def _wire(pts: list[tuple[float, float]]) -> Any:
        loop = _ccw(pts)
        return Part.makePolygon([App.Vector(x, y, 0.0) for x, y in loop + [loop[0]]])

    # Parede deslocada para dentro menos as ilhas deslocadas para fora (booleana):
    # o offset direto de face com furo falha no OCCT com junção em quina.
    try:
        d = float(distance)
        region = Part.Face(_wire(boundary))
        if d > 1e-12:
            region = region.makeOffset2D(-d, 2)
        for isl in islands:
            hole = Part.Face(_wire(isl))
            if d > 1e-12:
                hole = hole.makeOffset2D(d, 2)
            region = region.cut(hole)
        faces = list(getattr(region, "Faces", []) or [])
    except Exception:
        return []
    out: list[tuple[list[tuple[float, float]], bool]] = []
    for f in faces:
        try:
            outer = f.OuterWire
        except Exception:
            continue
        for w in f.Wires:
            try:
                raw = w.discretize(Deflection=0.05)
            except Exception:
                continue
            pts = _clean_loop([(float(p.x), float(p.y)) for p in raw])
            if len(pts) < 3 or abs(_signed_area(pts)) < 1e-6:
                continue
            out.append((_ccw(pts), not w.isSame(outer)))
    return out


def generate_pocket_toolpath(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    doc, setup, tool, params, ctx = _prepare_operation(operation, doc)
    heights = op.resolved_heights(params, ctx, setup)
    clearance, retract, feed_z = heights["clearance"], heights["retract"], heights["feed"]
    regions, geom_warnings = _pocket_geometry(operation, doc, params, ctx, heights)
    geometry = operation.Proxy.get_geometry(operation)
    passes_cfg = params.get("passes", {})
    stock_axial = float(passes_cfg.get("stock_to_leave_axial", 0.0) or 0.0)
    stock_radial = float(passes_cfg.get("stock_to_leave_radial", 0.0) or 0.0)
    stepover = float(passes_cfg.get("stepover", 0.0) or 0.0)
    stepover_min = float(passes_cfg.get("stepover_min", 0.0) or 0.0)
    stepover_max = float(passes_cfg.get("stepover_max", 0.0) or 0.0)
    if stepover_max > 0.0:
        stepover = min(stepover, stepover_max)
    if stepover_min > 0.0:
        stepover = max(stepover, stepover_min)
    if stepover <= 1e-9:
        raise ToolpathError("O passo lateral precisa ser maior que zero para Cavidade 2D.")
    tool_radius = float(tool.get("diameter", 0.0)) / 2.0
    if tool_radius <= 0.0:
        raise ToolpathError("A ferramenta selecionada tem diâmetro zero.")
    if stepover >= 2.0 * tool_radius - 1e-9:
        raise ToolpathError(
            f"O passo lateral ({stepover:.2f} mm) precisa ser menor que o diâmetro da ferramenta ({2.0 * tool_radius:.2f} mm)."
        )
    pocket_pattern = str(passes_cfg.get("pocket_pattern", "offset") or "offset")
    pocket_start = str(passes_cfg.get("pocket_start", "outside_in") or "outside_in")
    try:
        pocket_angle = float(passes_cfg.get("pocket_angle", 0.0) or 0.0)
    except (TypeError, ValueError):
        pocket_angle = 0.0
    raster = pocket_pattern in ("zigzag", "parallel")
    clearance_margin = tool_radius + stock_radial
    multiple = bool(passes_cfg.get("multiple_depths", True))
    max_stepdown = float(passes_cfg.get("max_stepdown", 0.0) or 0.0)
    bottom_finish_passes = int(passes_cfg.get("bottom_finish_passes", 0) or 0)
    spring_pass = bool(passes_cfg.get("spring_pass", False))
    pocket_corner_radius = max(0.0, float(passes_cfg.get("pocket_corner_radius", 0.0) or 0.0))
    flat_detection = bool(passes_cfg.get("flat_area_detection", False))
    rest_machining_p = bool(passes_cfg.get("rest_machining", False))
    rest_tool_dia_p = float(passes_cfg.get("rest_tool_diameter", 0.0) or 0.0)
    rest_extra_p = 0
    depth_order = str(passes_cfg.get("depth_order", "by_region") or "by_region")
    tolerance = float(passes_cfg.get("tolerance", 0.01) or 0.0)
    smoothing = int(passes_cfg.get("smoothing", 0) or 0)
    direction = str(params.get("geometry", {}).get("direction", "climb"))
    linking = params.get("linking", {})
    ramp_type = str(linking.get("ramp_type", "none"))
    ramp_angle = float(linking.get("ramp_angle", 3.0) or 3.0)
    ramp_length = float(linking.get("ramp_length", 5.0) or 5.0)
    every_pass = bool(linking.get("every_pass", True))
    keep_down = bool(linking.get("keep_down", False))
    keep_down_distance = float(linking.get("keep_down_distance", 50.0) or 0.0)
    keep_down_lift = float(linking.get("keep_down_lift", 0.5) or 0.0)
    entry_cfg = linking.get("entry") if isinstance(linking.get("entry"), dict) else {}
    origin_x = float(ctx.get("origin_x", 0.0))
    origin_y = float(ctx.get("origin_y", 0.0))
    entry_xy = None
    if entry_cfg.get("mode") in ("absolute", "point"):
        try:
            entry_xy = (float(entry_cfg.get("x", 0.0)), float(entry_cfg.get("y", 0.0)))  # já no WCS
        except (TypeError, ValueError):
            entry_xy = None
    warnings = list(geom_warnings)
    geometry_cfg = geometry if isinstance(geometry, dict) else {}
    regions = apply_stock_boundary(doc, geometry_cfg, ctx, regions, clearance_margin, warnings)
    moves: list[dict[str, Any]] = []
    cut_length = 0.0
    initialized = False
    last_x = last_y = last_z = 0.0
    total_loops = 0
    total_islands = 0
    all_levels: list[float] = []
    boundaries: list[list[list[float]]] = []
    plans: list[dict[str, Any]] = []

    for region_index, region in enumerate(regions):
        report_progress(18 + int(55 * region_index / max(1, len(regions))),
                        f"Calculando cavidade {region_index + 1}/{len(regions)}…")
        prefix = f"Unidade {region_index + 1}" if len(regions) > 1 else "Cavidade"
        boundary = _apply_smoothing(list(region["boundary"]), tolerance, smoothing, True)
        islands = [_apply_smoothing(list(isl), tolerance, smoothing, True) for isl in region.get("islands", [])]
        total_islands += len(islands)
        boundaries.append([[round(x, 4), round(y, 4)] for x, y in boundary])
        for isl in islands:
            boundaries.append([[round(x, 4), round(y, 4)] for x, y in isl])
        floor_z = float(region.get("floor_z")) if region.get("floor_z") is not None else float(heights["bottom"])
        top = float(heights["top"])
        if top <= floor_z + 1e-9:
            top = max(float(ctx.get("model_top", 0.0)), floor_z + 1e-6)
        if top <= floor_z + 1e-9:
            raise ToolpathError(f"{prefix}: a altura do topo precisa ficar acima do fundo da cavidade.")
        try:
            inner_boundary = offset_contour(boundary, -clearance_margin)
        except ToolpathError as exc:
            raise ToolpathError(
                f"{prefix}: a ferramenta Ø{2 * tool_radius:.2f} mm não cabe na cavidade selecionada "
                "(espaço insuficiente para o raio + sobremetal)."
            ) from exc
        expanded_islands: list[list[tuple[float, float]]] = []
        for island in islands:
            try:
                expanded = offset_contour(island, clearance_margin)
            except ToolpathError as exc:
                raise ToolpathError(
                    f"{prefix}: a ferramenta não cabe ao redor de uma ilha da cavidade (espaço insuficiente)."
                ) from exc
            expanded_islands.append(expanded)
            gap = _polygon_edge_distance(boundary, island)
            if gap < 2.0 * clearance_margin - 1e-3:
                raise ToolpathError(
                    f"{prefix}: a ferramenta Ø{2 * tool_radius:.2f} mm não cabe entre a parede e a ilha "
                    f"(folga {gap:.2f} mm menor que {2.0 * clearance_margin:.2f} mm)."
                )
            if (_polyline_edge_distance(expanded, True, inner_boundary) < 1e-3
                    or _polyline_edge_distance(inner_boundary, True, expanded) < 1e-3):
                raise ToolpathError(f"{prefix}: a ferramenta não cabe entre a parede e a ilha da cavidade.")

        def loop_clear(loop: list[tuple[float, float]]) -> bool:
            for island, expanded in zip(islands, expanded_islands):
                if _polyline_edge_distance(loop, True, expanded) < 1e-4:
                    return False
                if any(_point_in_polygon(p, expanded) for p in loop):
                    return False
                if _polyline_edge_distance(loop, True, island) < clearance_margin - 1e-4:
                    return False
            return True

        boundary_loops: list[list[tuple[float, float]]] = []
        distance = clearance_margin
        guard = 0
        while guard < 500:
            guard += 1
            try:
                loop = offset_contour(boundary, -distance)
            except ToolpathError:
                break
            area = abs(_signed_area(loop))
            if area <= 1e-8:
                break
            if _polyline_edge_distance(loop, True, boundary) >= clearance_margin - 1e-3 and loop_clear(loop):
                boundary_loops.append(loop)
            distance += stepover
        island_loops: list[list[tuple[float, float]]] = []
        for idx, island in enumerate(islands):
            distance = clearance_margin
            guard = 0
            while guard < 500:
                guard += 1
                try:
                    loop = offset_contour(island, distance)
                except ToolpathError:
                    break
                if abs(_signed_area(loop)) <= 1e-8:
                    break
                if any(not _point_in_polygon(p, boundary) for p in loop):
                    break
                if _polyline_edge_distance(loop, True, boundary) < clearance_margin - 1e-3:
                    break
                if _polyline_edge_distance(loop, True, island) < clearance_margin - 1e-3:
                    break
                other_ok = True
                for j, other in enumerate(islands):
                    if j == idx:
                        continue
                    if _polyline_edge_distance(loop, True, expanded_islands[j]) < 1e-4:
                        other_ok = False
                        break
                    if any(_point_in_polygon(p, expanded_islands[j]) for p in loop):
                        other_ok = False
                        break
                if other_ok:
                    island_loops.append(loop)
                distance += stepover
        region_ordered: list[list[tuple[float, float]]] = []
        if islands and not raster:
            # Com ilhas: offsets da região inteira (parede − ilhas), sem faixas
            # sem usinar entre os laços da parede e os da ilha.
            rb: list[list[tuple[float, float]]] = []
            ri: list[list[tuple[float, float]]] = []
            dist = clearance_margin
            levels_r: list[list[tuple[list[tuple[float, float]], bool]]] = []
            for _g in range(1000):
                lvl = offset_region_loops(boundary, islands, dist)
                if not lvl:
                    break
                levels_r.append(lvl)
                for lp, is_hole in lvl:
                    (ri if is_hole else rb).append(lp)
                dist += stepover
            # Ordem por região (árvore de contenção): termina um lado da ilha
            # antes de ir para o outro, em vez de alternar a cada laço.
            nodes: list[dict[str, Any]] = []
            prev_outers: list[dict[str, Any]] = []
            for lvl in levels_r:
                outers = [{"loop": lp, "holes": [], "kids": []} for lp, h in lvl if not h]
                for lp, h in lvl:
                    if not h:
                        continue
                    host = next((o_ for o_ in outers if _point_in_polygon(lp[0], o_["loop"])), None)
                    if host is not None:
                        host["holes"].append(lp)
                    elif outers:
                        outers[0]["holes"].append(lp)
                for node in outers:
                    parent = next((p_ for p_ in prev_outers if _point_in_polygon(node["loop"][0], p_["loop"])), None)
                    if parent is not None:
                        parent["kids"].append(node)
                    else:
                        nodes.append(node)
                prev_outers = outers

            def _walk(node: dict[str, Any]) -> None:
                region_ordered.append(node["loop"])
                region_ordered.extend(node["holes"])
                for kid in node["kids"]:
                    _walk(kid)

            for root in nodes:
                _walk(root)
            if region_ordered:
                boundary_loops, island_loops = rb, ri
        if raster:
            loops = []
        elif region_ordered:
            loops = list(reversed(region_ordered)) if pocket_start == "inside_out" else list(region_ordered)
        elif pocket_start == "inside_out":
            # Do centro para fora: laços mais afastados das paredes/ilhas primeiro.
            loops = list(reversed(boundary_loops + island_loops))
        else:
            loops = boundary_loops + island_loops
        if rest_machining_p and rest_tool_dia_p > 2.0 * tool_radius + 1e-6:
            rest_delta = (rest_tool_dia_p - 2.0 * tool_radius) / 2.0
            try:
                rl = offset_contour(boundary, -(clearance_margin + rest_delta))
                if abs(_signed_area(rl)) > 1e-8 and loop_clear(rl):
                    loops.append(rl)
                    rest_extra_p += 1
            except ToolpathError:
                pass
        raster_chains: list[list[tuple[float, float]]] = []
        if raster:
            raster_chains = pocket_raster_chains(
                inner_boundary, expanded_islands, stepover, pocket_angle, pocket_pattern == "zigzag"
            )
            # Passe de contorno nas paredes e ilhas depois da varredura (tira as cristas).
            wall_loops = boundary_loops[:1] + [
                isl for isl in expanded_islands
                if all(_point_in_polygon(p, boundary) for p in isl)
            ]
            loops = wall_loops + loops
        if not loops and not raster_chains:
            raise ToolpathError(
                f"{prefix}: a ferramenta Ø{2 * tool_radius:.2f} mm não cabe na cavidade selecionada (nenhum percurso seguro)."
            )
        scheduled: list[list[tuple[float, float]]] = []
        closed_flags: list[bool] = []
        for chain in raster_chains:
            ch = list(chain)
            if entry_xy is not None and not scheduled and len(ch) > 1:
                # Começa a primeira cadeia pela ponta mais próxima do ponto de entrada.
                d0 = (ch[0][0] - entry_xy[0]) ** 2 + (ch[0][1] - entry_xy[1]) ** 2
                d1 = (ch[-1][0] - entry_xy[0]) ** 2 + (ch[-1][1] - entry_xy[1]) ** 2
                if d1 < d0 and pocket_pattern == "zigzag":
                    ch = ch[::-1]
            scheduled.append(ch)
            closed_flags.append(False)
        island_ids = {id(lp) for lp in island_loops} | {id(lp) for lp in expanded_islands}
        for idx in range(len(loops)):
            is_island_loop = id(loops[idx]) in island_ids
            cw = (direction != "conventional") if is_island_loop else (direction == "conventional")
            lp = _orient_closed(loops[idx], cw)
            if pocket_corner_radius > 1e-9:
                lp = _round_polygon_corners(lp, pocket_corner_radius)
            lp = _apply_smoothing(lp, tolerance, smoothing, True)
            if entry_xy is not None and lp:
                best = min(range(len(lp)), key=lambda i: (lp[i][0] - entry_xy[0]) ** 2 + (lp[i][1] - entry_xy[1]) ** 2)
                if best:
                    lp = lp[best:] + lp[:best]
            scheduled.append(lp)
            closed_flags.append(True)
        target_bottom = _effective_bottom(top, floor_z, stock_axial, "cavidade")
        levels = _depth_levels(
            top, target_bottom, multiple, max_stepdown,
            float(passes_cfg.get("finish_depth", 0.0) or 0.0),
            int(passes_cfg.get("finish_depth_passes", 0) or 0),
        )
        if flat_detection:
            extra = _detect_flat_z_levels(operation, ctx, top, target_bottom)
            levels = sorted({round(float(z), 4) for z in list(levels) + extra}, reverse=True)
        all_levels.extend(levels)
        plans.append({
            "prefix": prefix, "loops": scheduled, "closed": closed_flags, "levels": levels, "top": top,
            "guard": [inner_boundary] + expanded_islands,
            "target_bottom": target_bottom,
        })

    pattern_cont = pocket_pattern in ("spiral", "morph")

    def emit_loop(loop: list[tuple[float, float]], z: float, z_from: float, use_ramp: bool,
                  closed: bool = True, guard: list[list[tuple[float, float]]] | None = None) -> None:
        nonlocal cut_length, initialized, last_x, last_y, last_z
        if pocket_pattern == "morph" and closed and initialized and len(loop) > 1:
            best = min(range(len(loop)),
                       key=lambda i: (loop[i][0] - last_x) ** 2 + (loop[i][1] - last_y) ** 2)
            if best:
                loop = loop[best:] + loop[:best]
        start = loop[0]
        if not initialized:
            _add_rapid(moves, start[0], start[1], clearance)
            initialized = True
        can_keep = (
            (keep_down or (pattern_cont and last_z != 0.0 and abs(last_z - z) < 1e-9))
            and last_z != 0.0
            and (pattern_cont or math.hypot(start[0] - last_x, start[1] - last_y) <= keep_down_distance + 1e-9)
            # Ligação baixa só se a reta não atravessar ilha/parede.
            and _raster_link_ok((last_x, last_y), (start[0], start[1]), guard or [])
        )
        if last_z != 0.0 and not can_keep and last_z < retract - 1e-9:
            _add_move(moves, "retract", last_x, last_y, retract)
            last_z = retract
        if can_keep:
            lift_z = min(retract, max(last_z, z_from) + keep_down_lift)
            if pattern_cont and not keep_down:
                lift_z = max(last_z, z_from)
            if abs(lift_z - last_z) > 1e-9:
                _add_guarded_link(moves, last_x, last_y, lift_z)
            _add_guarded_link(moves, start[0], start[1], lift_z)
            if lift_z > z_from + 1e-9:
                _add_move(moves, "plunge", start[0], start[1], z_from)
        else:
            _add_rapid(moves, start[0], start[1], retract)
            if retract > z_from + 1e-9:
                _add_move(moves, "plunge", start[0], start[1], z_from)
        if use_ramp and not closed and len(loop) >= 2:
            # Linha aberta (zigue-zague/paralelo): rampa vai-e-volta no 1º trecho,
            # volta ao início na profundidade e corta a linha inteira (sem sobra).
            p0, p1 = loop[0], loop[1]
            seg = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
            run = max(2.0 * tool_radius, ramp_length if ramp_length > 0 else 2.0 * tool_radius)
            if seg > run and seg > 1e-9:
                t = run / seg
                p1 = (p0[0] + (p1[0] - p0[0]) * t, p0[1] + (p1[1] - p0[1]) * t)
            if math.hypot(p1[0] - p0[0], p1[1] - p0[1]) > 1e-6 and ramp_type != "none":
                rtype = "zigzag" if ramp_type == "helix" else ramp_type
                _ex, _ey, _px, _py, ln, _ed = _append_path_ramp(
                    moves, [p0, p1], True, z_from, z, rtype, ramp_angle, ramp_length, tool_radius
                )
                cut_length += ln
            elif z_from > z + 1e-9:
                _add_move(moves, "plunge", start[0], start[1], z)
            ex, ey, _px, _py, ln, _ed = _append_flat_loop(moves, loop, False, z, 0.0)
            cut_length += ln
        elif use_ramp:
            ex, ey, _px, _py, ln, _ed = _append_path_ramp(
                moves, loop, closed, z_from, z, ramp_type, ramp_angle, ramp_length, tool_radius
            )
            cut_length += ln
        else:
            if z_from > z + 1e-9:
                _add_move(moves, "plunge", start[0], start[1], z)
            ex, ey, _px, _py, ln, _ed = _append_flat_loop(moves, loop, closed, z, 0.0)
            cut_length += ln
        if not keep_down and not pattern_cont:
            _add_move(moves, "retract", ex, ey, retract)
            last_z = retract
        else:
            last_z = z
        last_x, last_y = ex, ey

    # Execução: por cavidade (região → níveis → laços) ou por profundidade (Z → regiões).
    def run_region(plan: dict[str, Any], li: int, z: float, prev_z: float, force_ramp_first: bool) -> float:
        nonlocal total_loops
        z_from = prev_z
        if z_from > z + 1e-9:
            z_from = min(z_from, retract)
        flags = plan.get("closed") or [True] * len(plan["loops"])
        for li2, loop in enumerate(plan["loops"]):
            first_loop = (li2 == 0)
            use_ramp = ((ramp_type != "none") and (every_pass or li == 0) and first_loop
                        and (force_ramp_first or every_pass or li == 0))
            emit_loop(loop, z, z_from, use_ramp and first_loop, flags[li2], plan.get("guard"))
            total_loops += 1
            z_from = z
        return z

    if depth_order == "by_depth":
        # Todos os níveis reais em ordem decrescente; em cada nível, todas as cavidades.
        all_unique = sorted({round(float(z), 6) for p in plans for z in p["levels"]}, reverse=True)
        prev_level = feed_z
        for depth_idx, zr in enumerate(all_unique):
            for plan in plans:
                match = [z for z in plan["levels"] if abs(z - zr) < 1e-5]
                if not match:
                    continue
                li = plan["levels"].index(match[0])
                prev_level = run_region(plan, li, match[0], prev_level, depth_idx == 0)
    else:
        for plan in plans:
            prev_level = feed_z
            for li, z in enumerate(plan["levels"]):
                prev_level = run_region(plan, li, z, prev_level, li == 0)

    # Acabamento no fundo / passe de mola: repetem os laços no fundo de cada cavidade.
    extra_bottom = bottom_finish_passes + (1 if spring_pass else 0)
    if extra_bottom > 0:
        for plan in plans:
            z = plan["target_bottom"]
            for _ in range(extra_bottom):
                z_from = last_z if last_z != 0.0 else feed_z
                if z_from > z + 1e-9:
                    z_from = min(z_from, retract)
                flags = plan.get("closed") or [True] * len(plan["loops"])
                for loop, closed in zip(plan["loops"], flags):
                    emit_loop(loop, z, z_from, False, closed, plan.get("guard"))
                    total_loops += 1
                    z_from = z

    report_progress(84, "Emitindo movimentos da cavidade…")
    if not initialized:
        raise ToolpathError("Nenhum percurso de cavidade foi gerado.")
    if last_z < retract - 1e-9:
        _add_move(moves, "retract", last_x, last_y, retract)
    _add_rapid(moves, last_x, last_y, clearance)
    _audit_rapids(moves, retract, clearance)
    summary = op.computed_summary(params, tool, ctx, setup=setup)
    warnings = list(summary.get("warnings", [])) + warnings
    unique_levels = sorted({round(float(z), 4) for z in all_levels}, reverse=True)
    return {
        "kind": "mill_pocket_2d",
        "moves": moves,
        "warnings": warnings,
        "levels": unique_levels,
        "passes": len(unique_levels),
        "loops": total_loops,
        "cavities": len(regions),
        "islands": total_islands,
        "cut_length": round(cut_length, 3),
        "boundaries": boundaries,
        "boundary_z": round(float(heights["top"]), 4),
        "origin": _origin(ctx),
        "rest_passes": rest_extra_p,
        "pocket_corner_radius": pocket_corner_radius,
        "flat_detection": flat_detection,
        "pocket_pattern": pocket_pattern,
        "pocket_start": pocket_start,
        "pocket_angle": pocket_angle,
    }


# ---------------------------------------------------------------------------
# Furação: detecção de furos em faces cilíndricas, faces com furos e arestas
# ---------------------------------------------------------------------------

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
        if radius <= 1e-6:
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
    return radius / max(1e-6, math.tan(math.radians(angle / 2.0)))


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
    selected = []
    for hole in holes:
        try:
            diameter = float(hole.get("diameter", 0.0))
            fx, fy = float(hole.get("x", 0.0)), float(hole.get("y", 0.0))
        except (TypeError, ValueError):
            continue
        if d_min - 1e-6 <= diameter <= d_max + 1e-6:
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
        if abs(top - bottom) <= 1e-9:
            # Furo 2D (círculo de sketch/aresta sem cilindro): profundidade
            # vem da altura Fundo da operação.
            bottom = float(heights["bottom"])
        if bottom > top:
            bottom, top = top, bottom
        if tip_through and tip_extra > 0.0:
            bottom -= tip_extra
        if breakthrough > 0.0:
            bottom -= breakthrough
        if top - bottom <= 1e-9:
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
                      and abs(float(hole_list_out[-1]["r_z"]) - r_z) < 1e-6)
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
            while z_cur > bottom + 1e-9 and guard < 10000:
                guard += 1
                z_next = max(bottom, z_cur - peck_depth)
                _add_move(moves, "plunge", xw, yw, z_next)
                cut_length += z_cur - z_next
                z_cur = z_next
                if z_cur > bottom + 1e-9:
                    _add_move(moves, "retract", xw, yw, z_cur + max(0.0, chip_retract))
            if dwell_time > 0.0:
                dm = _mv("dwell", xw, yw, bottom); dm["seconds"] = dwell_time; moves.append(dm)
        elif cycle == "peck":
            _add_move(moves, "plunge", xw, yw, top)
            z_cur = top
            guard = 0
            while z_cur > bottom + 1e-9 and guard < 10000:
                guard += 1
                z_next = max(bottom, z_cur - peck_depth)
                _add_move(moves, "plunge", xw, yw, z_next)
                cut_length += z_cur - z_next
                z_cur = z_next
                if z_cur > bottom + 1e-9:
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

_DESCENT_TYPES = ("plunge", "ramp", "helix")


def _entry_descents(moves: list[dict[str, Any]], top: float) -> list[tuple[int, int]]:
    """Descidas que entram no material: (índice do rápido acima do topo,
    índice do primeiro movimento de corte depois da descida)."""
    out: list[tuple[int, int]] = []
    n = len(moves)
    i = 0
    while i < n - 1:
        mv = moves[i]
        if mv.get("type") == "rapid" and float(mv.get("z", 0.0)) >= top - 1e-6:
            j = i + 1
            while j < n and moves[j].get("type") in _DESCENT_TYPES:
                j += 1
            if j > i + 1 and j < n and float(moves[j - 1].get("z", 0.0)) < top - 1e-6 \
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
            if length < 1e-6:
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
        ux, uy = (dx / dist, dy / dist) if dist > 1e-9 else (1.0, 0.0)
        # Rampa em zigue-zague para trás do ponto (longe do material).
        rx, ry = ex - ux * ramp_len, ey - uy * ramp_len
        path_pts = [(ex, ey), (px, py)] if dist > 1e-6 else [(ex, ey), (ex + 1e-3, ey)]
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
            while z > zc + 1e-6:
                z = max(zc, z - drop)
                tx, ty = (rx, ry) if at_e else (ex, ey)
                new_moves.append(_mv("ramp", tx, ty, z))
                at_e = not at_e
            if not at_e:
                new_moves.append(_mv("ramp", ex, ey, zc))
        else:
            new_moves.append(_mv("plunge", ex, ey, zc))
        if dist > 1e-6:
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
    if target >= top - 1e-9:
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
        if retract > feed_z + 1e-9:
            _add_move(prefix, "plunge", x, y, feed_z)
        _add_move(prefix, "plunge", x, y, top)
        z = top
        cut_len = 0.0
        while z > target + 1e-9:
            z_next = max(target, z - max_peck)
            _add_move(prefix, "plunge", x, y, z_next)
            cut_len += z - z_next
            if z_next > target + 1e-9:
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
    from . import document as camdoc
    from . import models

    probe_dia = float(passes.get("pre_drill_tool_diameter", 0.0) or 0.0)
    if probe_dia <= 1e-6:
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
    check_regs = resolve_feature_regions(doc, check_refs, ctx) if check_refs else {}
    keep_in_regs = resolve_feature_regions(doc, keep_in_refs, ctx) if keep_in_refs else {}
    allowed_sets: list[list[list[tuple[float, float]]]] = []
    if keep_in_regs.get("loops"):
        # "Evitar fora": a ferramenta (com sobremetal) precisa ficar dentro do contorno.
        allowed_sets.append([_offset_loop_safe(lp, -(tool_radius + wall_stock)) for lp in keep_in_regs["loops"]])
    if trim_regs.get("outer"):
        # o centro da ferramenta precisa caber dentro do limite (recuo pelo raio)
        allowed_sets.append([_offset_loop_safe(lp, -tool_radius) for lp in trim_regs["outer"]])
    if cut_regs.get("outer"):
        allowed_sets.append([_offset_loop_safe(lp, -tool_radius) for lp in cut_regs["outer"]])
    avoid: list[list[tuple[float, float]]] = []
    for lp in check_regs.get("loops", []):
        avoid.append(_offset_loop_safe(lp, tool_radius + wall_stock))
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
                if math.hypot(mx - lx, my - ly) > 1e-6:
                    if mz > lz + 1e-6:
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
                    if lz < retract - 1e-6:
                        out.append(_mv("retract", lx, ly, retract))
                    out.append(_mv("rapid", x, y, retract))
                    if typ not in ("plunge", "ramp") and z < retract - 1e-6:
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


_PROGRESS_CB: Any = None


def set_progress_callback(callback: Any) -> None:
    """Registra callback opcional ``fn(percentual: int, mensagem: str)`` da geração."""
    global _PROGRESS_CB
    _PROGRESS_CB = callback


def report_progress(percent: int, message: str = "") -> None:
    cb = _PROGRESS_CB
    if cb is None:
        return
    try:
        cb(max(0, min(100, int(percent))), str(message))
    except GenerationCancelled:
        raise
    except Exception:
        pass


class _Rest3DProxy:
    def __init__(self, params: dict[str, Any], geometry: dict[str, Any]):
        self._params = copy.deepcopy(params)
        self._geometry = copy.deepcopy(geometry)

    def get_parameters(self, _operation: Any = None) -> dict[str, Any]:
        return copy.deepcopy(self._params)

    def get_geometry(self, _operation: Any = None) -> dict[str, Any]:
        return copy.deepcopy(self._geometry)


class _Rest3DOperation:
    Kind = "mill_3d_rest"

    def __init__(self, operation: Any, params: dict[str, Any], geometry: dict[str, Any], label: str):
        self.Document = operation.Document
        self.Setup = getattr(operation, "Setup", None)
        self.Tool = getattr(operation, "Tool", None)
        self.Label = label
        self.Proxy = _Rest3DProxy(params, geometry)


def _apply_3d_rest_option(operation: Any, result: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    passes = params.get("passes", {}) if isinstance(params.get("passes"), dict) else {}
    if not bool(passes.get("rest_machining", False)):
        return result
    tool_obj = getattr(operation, "Tool", None)
    try:
        tool = tool_obj.Proxy.get_tool_data(tool_obj) if tool_obj is not None else {}
    except Exception:
        tool = {}
    dia = float(tool.get("diameter", 0.0) or 0.0)
    try:
        prev_d = float(passes.get("rest_tool_diameter", 0.0) or 0.0)
    except (TypeError, ValueError):
        prev_d = 0.0
    if dia <= 0.0 or prev_d <= dia + 1e-6:
        return result
    try:
        from .mill3d import toolpath as tp3
        p = copy.deepcopy(params)
        p.setdefault("passes", {})["rest_previous_diameter"] = prev_d
        p["passes"].setdefault("rest_threshold", 0.05)
        geometry = operation.Proxy.get_geometry(operation)
        wrapper = _Rest3DOperation(operation, p, geometry if isinstance(geometry, dict) else {},
                                   f"{getattr(operation, 'Label', 'Operação')} (Rest)")
        rest = tp3.generate_rest_toolpath(wrapper, operation.Document)
    except Exception as exc:
        warns = list(result.get("warnings", []) or [])
        warns.append(f"Rest 3D não gerou passe extra: {exc}")
        result = dict(result)
        result["warnings"] = warns
        return result
    extra_moves = list(rest.get("moves") or [])
    if not extra_moves:
        return result
    result = dict(result)
    moves = list(result.get("moves") or [])
    moves.extend(extra_moves)
    result["moves"] = moves
    result["cut_length"] = round(float(result.get("cut_length", 0.0) or 0.0) + float(rest.get("cut_length", 0.0) or 0.0), 3)
    result["rest_passes"] = int(rest.get("passes", 0) or 0)
    result["rest_previous_diameter"] = prev_d
    warns = list(result.get("warnings", []) or []) + list(rest.get("warnings", []) or [])
    result["warnings"] = warns
    return result


def _demote_unsafe_stay_down(operation: Any, result: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    """"Permanecer abaixo" seguro: ligação em avanço que bate na peça (UNSAFE)
    ou que não pôde ser verificada (UNKNOWN, sem prova do gerador) vira
    retração → rápido → descida, só naquele trecho."""
    moves = list(result.get("moves") or [])
    if not moves:
        return result

    def _bad(mv: dict[str, Any]) -> bool:
        st = str(mv.get("link_state", ""))
        if st == linkmod.UNSAFE:
            return True
        return st == linkmod.UNKNOWN and not mv.get("guarded")

    if not any(str(m.get("type", "")) == "link" and _bad(m) for m in moves):
        return result
    reasons = []
    for m in moves:
        if str(m.get("type", "")) == "link" and _bad(m):
            rs = str(m.get("link_reason", "") or m.get("link_state", ""))
            if rs and rs not in reasons:
                reasons.append(rs)
    try:
        setup = getattr(operation, "Setup", None)
        ctx = stock_context_for_setup(setup)
        retract = float(op.resolved_heights(params, ctx, setup).get("retract", 0.0))
    except Exception:
        return result
    out: list[dict[str, Any]] = []
    demoted = 0
    i = 0
    n = len(moves)
    while i < n:
        mv = moves[i]
        if str(mv.get("type", "")) != "link":
            out.append(mv)
            i += 1
            continue
        j = i
        while j + 1 < n and str(moves[j + 1].get("type", "")) == "link":
            j += 1
        run = moves[i:j + 1]
        if not any(_bad(m) for m in run) or not out:
            out.extend(run)
            i = j + 1
            continue
        prev = out[-1]
        last = run[-1]
        if float(prev.get("z", 0.0)) < retract - 1e-9:
            out.append(_mv("retract", float(prev["x"]), float(prev["y"]), retract))
        out.append(_mv("rapid", float(last["x"]), float(last["y"]), max(retract, float(prev.get("z", 0.0)))))
        if float(last.get("z", 0.0)) < retract - 1e-9:
            out.append(_mv("plunge", float(last["x"]), float(last["y"]), float(last["z"])))
        demoted += 1
        i = j + 1
    res = dict(result)
    res["moves"] = [{k: v for k, v in m.items() if k not in ("link_state", "link_reason")} for m in out]
    try:
        res = linkmod.annotate_result(operation, res)
    except Exception:
        pass
    warns = list(res.get("warnings") or [])
    warns.append(
        f"Permanecer abaixo: {demoted} ligação(ões) por baixo trocada(s) por retração "
        "(colisão com a peça ou trajeto sem verificação geométrica)."
    )
    res["warnings"] = warns
    res["stay_down_demoted"] = demoted
    res["stay_down_reasons"] = reasons[:5]
    return res


def _apply_link_policy(operation: Any, result: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    """Aplica a política de retração somente com ligações verificadas CLEAR.

    A política pedida e o resultado efetivo ficam explícitos no resultado/status.
    Em ``minimal``/``shortest`` a redução é candidata; se qualquer ligação ficar
    UNSAFE ou UNKNOWN, a retração configurada é mantida (conservadora).
    """
    linking = params.get("linking", {}) if isinstance(params.get("linking"), dict) else {}
    policy = str(linking.get("retract_policy", "full") or "full")
    try:
        safe = max(0.0, float(linking.get("safe_distance", 2.0) or 0.0))
    except (TypeError, ValueError):
        safe = 2.0

    preview_only = bool(getattr(operation, "FcamPreview", False))

    def _finalize(res: dict[str, Any], *, applied: bool, reason: str) -> dict[str, Any]:
        try:
            # Prévia ao vivo: sem verificação de ligações/colisão (cara); ela roda
            # ao criar/salvar a operação e antes do pós.
            out = dict(res) if preview_only else linkmod.annotate_result(operation, res)
            if not preview_only:
                out = _demote_unsafe_stay_down(operation, out, params)
        except Exception as exc:
            out = dict(res)
            warns = list(out.get("warnings") or [])
            warns.append(f"Verificação de ligações indisponível: {exc}")
            out["warnings"] = warns
            out["link_counts"] = {"CLEAR": 0, "UNSAFE": 0, "UNKNOWN": 0}
        out["retract_policy"] = policy
        out["retract_policy_safe_distance"] = safe
        out["retract_policy_applied"] = bool(applied)
        out["retract_policy_reason"] = reason
        return out

    if preview_only:
        return _finalize(result, applied=False, reason="prévia: ligações não verificadas")
    if policy not in ("minimal", "shortest"):
        return _finalize(result, applied=False, reason="política completa (altura de retração configurada)")
    if safe <= 1e-9:
        return _finalize(result, applied=False, reason="distância de segurança zero; retração completa mantida")
    moves = list(result.get("moves") or [])
    if not moves:
        return result
    try:
        setup = getattr(operation, "Setup", None)
        ctx = stock_context_for_setup(setup)
        heights = op.resolved_heights(params, ctx, setup)
        retract = float(heights.get("retract", 0.0) or 0.0)
    except Exception:
        return _finalize(result, applied=False, reason="altura de retração indisponível; retração completa mantida")
    cut_types = {"cut", "ramp", "arc_cw", "arc_ccw", "lead_in", "lead_out"}
    n = len(moves)
    prev_cut = [None] * n
    last_z = None
    for idx, mv in enumerate(moves):
        if str(mv.get("type", "")) in cut_types:
            last_z = float(mv.get("z", 0.0))
        prev_cut[idx] = last_z
    next_cut = [None] * n
    nxt_z = None
    for idx in range(n - 1, -1, -1):
        mv = moves[idx]
        if str(mv.get("type", "")) in cut_types:
            nxt_z = float(mv.get("z", 0.0))
        next_cut[idx] = nxt_z
    # Cada trecho entre blocos de corte é uma ligação; ligações reduzidas que
    # ficarem UNSAFE/UNKNOWN voltam à retração completa individualmente.
    gap_of = [0] * n
    gap = 0
    for idx, mv in enumerate(moves):
        if str(mv.get("type", "")) in cut_types:
            if idx + 1 < n and str(moves[idx + 1].get("type", "")) not in cut_types:
                gap += 1
        gap_of[idx] = gap

    def _build(keep_full: set[int]) -> tuple[list[dict[str, Any]], list[int], set[int]]:
        out_l: list[dict[str, Any]] = []
        origin: list[int] = []
        reduced: set[int] = set()
        for idx, mv in enumerate(moves):
            typ = str(mv.get("type", ""))
            if typ in ("retract", "rapid") and gap_of[idx] not in keep_full:
                z = float(mv.get("z", 0.0))
                pz, nz = prev_cut[idx], next_cut[idx]
                if abs(z - retract) <= 1e-5 and pz is not None and nz is not None:
                    travel = min(retract, max(pz, nz) + safe)
                    if travel < retract - 1e-5:
                        nm = dict(mv)
                        nm["z"] = round(travel, 4)
                        reduced.add(gap_of[idx])
                        if typ == "retract" and policy == "shortest":
                            continue
                        out_l.append(nm)
                        origin.append(idx)
                        continue
            out_l.append(mv)
            origin.append(idx)
        return out_l, origin, reduced

    keep_full: set[int] = set()
    out, origin, reduced = _build(keep_full)
    if not reduced:
        return _finalize(result, applied=False, reason="nenhuma retração candidata à redução")
    total = len(reduced)
    last_detail = ""
    for _round in range(4):
        candidate = dict(result)
        candidate["moves"] = out
        candidate_ann = _finalize(candidate, applied=True, reason=f"política {policy} aplicada com ligações CLEAR")
        bad = {
            gap_of[origin[j]]
            for j, mv in enumerate(candidate_ann.get("moves") or [])
            if j < len(origin) and str(mv.get("link_state", "CLEAR")) in ("UNSAFE", "UNKNOWN")
        }
        bad &= reduced
        last_detail = linkmod.summary_text(candidate_ann.get("link_counts") or {})
        if not bad:
            kept = len(reduced)
            if kept < total:
                candidate_ann["retract_policy_reason"] = (
                    f"política {policy} aplicada em {kept} de {total} ligações; "
                    f"{total - kept} mantiveram a retração completa (sem prova CLEAR)"
                )
            return candidate_ann
        keep_full |= bad
        out, origin, reduced = _build(keep_full)
        if not reduced:
            break
    return _finalize(
        result, applied=False,
        reason=f"retração completa mantida: candidato {policy} ficou {last_detail} (sem prova CLEAR)",
    )

def _apply_entry_exit_links(operation: Any, result: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    """Insere movimentos de entrada/saída (lead-in/out) em Adaptive e 3D."""
    linking = params.get("linking", {}) if isinstance(params.get("linking"), dict) else {}
    in_type = str(linking.get("lead_in_type", "none") or "none")
    out_type = str(linking.get("lead_out_type", "none") or "none")
    try:
        in_size = max(0.0, float(linking.get("lead_in_size", 0.0) or 0.0)) if in_type != "none" else 0.0
        out_size = max(0.0, float(linking.get("lead_out_size", 0.0) or 0.0)) if out_type != "none" else 0.0
    except (TypeError, ValueError):
        return result
    if in_size <= 1e-9 and out_size <= 1e-9:
        return result
    moves = list(result.get("moves") or [])
    if not moves:
        return result
    cut_types = {"cut", "ramp", "arc_cw", "arc_ccw"}
    try:
        mask_ok = _move_mask_checker(operation, getattr(operation, "Document", None))
    except Exception:
        mask_ok = None

    def seg_ok(x0: float, y0: float, x1: float, y1: float) -> bool:
        # Extensões de entrada/saída não podem entrar em Check/Avoid/Trim.
        if mask_ok is None:
            return True
        return all(mask_ok(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t) for t in (0.0, 0.25, 0.5, 0.75, 1.0))

    out: list[dict[str, Any]] = []
    changed = False
    i = 0
    n = len(moves)
    while i < n:
        mv = moves[i]
        if str(mv.get("type", "")) in cut_types and (i == 0 or str(moves[i - 1].get("type", "")) not in cut_types):
            j = i
            while j + 1 < n and str(moves[j + 1].get("type", "")) in cut_types:
                j += 1
            block = [dict(m) for m in moves[i:j + 1]]
            if in_size > 0.0 and len(block) >= 2 and out:
                p0, p1 = block[0], block[1]
                dx = float(p1.get("x", 0.0)) - float(p0.get("x", 0.0))
                dy = float(p1.get("y", 0.0)) - float(p0.get("y", 0.0))
                L = math.hypot(dx, dy)
                prev = out[-1]
                if L > 1e-9 and str(prev.get("type", "")) in ("plunge", "rapid", "link", "retract") and abs(float(prev.get("z", 0.0)) - float(p0.get("z", 0.0))) < 1e-5:
                    ux, uy = dx / L, dy / L
                    ax = float(p0.get("x", 0.0)) - ux * in_size
                    ay = float(p0.get("y", 0.0)) - uy * in_size
                if (L > 1e-9 and str(prev.get("type", "")) in ("plunge", "rapid", "link", "retract")
                        and abs(float(prev.get("z", 0.0)) - float(p0.get("z", 0.0))) < 1e-5
                        and seg_ok(ax, ay, float(p0.get("x", 0.0)), float(p0.get("y", 0.0)))):
                    prev["x"] = round(ax, 4)
                    prev["y"] = round(ay, 4)
                    block.insert(0, {"type": "lead_in", "x": round(float(p0.get("x", 0.0)), 4),
                                     "y": round(float(p0.get("y", 0.0)), 4), "z": float(p0.get("z", 0.0))})
                    changed = True
            if out_size > 0.0:
                cut_idx = [k for k, m in enumerate(block) if str(m.get("type", "")) in cut_types]
                if len(cut_idx) >= 2:
                    a, b = block[cut_idx[-2]], block[cut_idx[-1]]
                    dx = float(b.get("x", 0.0)) - float(a.get("x", 0.0))
                    dy = float(b.get("y", 0.0)) - float(a.get("y", 0.0))
                    L = math.hypot(dx, dy)
                    if L > 1e-9:
                        ux, uy = dx / L, dy / L
                        ex = float(b.get("x", 0.0)) + ux * out_size
                        ey = float(b.get("y", 0.0)) + uy * out_size
                    if L > 1e-9 and seg_ok(float(b.get("x", 0.0)), float(b.get("y", 0.0)), ex, ey):
                        block.insert(cut_idx[-1] + 1, {"type": "lead_out", "x": round(ex, 4),
                                                       "y": round(ey, 4), "z": float(b.get("z", 0.0))})
                        changed = True
            out.extend(block)
            i = j + 1
        else:
            out.append(mv)
            i += 1
    if changed:
        result = dict(result)
        result["moves"] = out
    return result


def _apply_pattern_offset(operation: Any, result: dict[str, Any]) -> dict[str, Any]:
    try:
        ox = float(getattr(operation, "PatternOffsetX", 0.0) or 0.0)
        oy = float(getattr(operation, "PatternOffsetY", 0.0) or 0.0)
    except (TypeError, ValueError):
        return result
    if abs(ox) <= 1e-12 and abs(oy) <= 1e-12:
        return result
    moves = []
    for mv in result.get("moves") or []:
        nm = dict(mv)
        if "x" in nm:
            nm["x"] = round(float(nm.get("x", 0.0)) + ox, 4)
        if "y" in nm:
            nm["y"] = round(float(nm.get("y", 0.0)) + oy, 4)
        moves.append(nm)
    result = dict(result)
    result["moves"] = moves
    result["pattern_offset"] = [round(ox, 4), round(oy, 4)]
    return result


def generate_operation(operation: Any) -> dict[str, Any]:
    """Gera e grava a trajetória na operação; nunca levanta exceção."""
    doc = operation.Document
    try:
        kind = str(getattr(operation, "Kind", ""))
        report_progress(4, "Preparando operação…")
        try:
            report_progress(8, "Resolvendo geometria e parâmetros…")
        except Exception:
            pass
        if kind in ("mill_contour_2d", "mill_chamfer_2d", "mill_slot"):
            result = generate_contour_toolpath(operation, doc)
        elif kind == "mill_face":
            result = generate_face_toolpath(operation, doc)
        elif kind == "mill_pocket_2d":
            result = generate_pocket_toolpath(operation, doc)
        elif kind == "mill_drill":
            result = generate_drill_toolpath(operation, doc)
        elif kind == "mill_bore":
            from .strategies_extra import generate_bore_toolpath
            result = generate_bore_toolpath(operation, doc)
        elif kind == "mill_circle":
            from .strategies_extra import generate_circle_toolpath
            result = generate_circle_toolpath(operation, doc)
        elif kind == "mill_thread":
            from .strategies_extra import generate_thread_toolpath
            result = generate_thread_toolpath(operation, doc)
        elif kind == "mill_trace":
            from .strategies_extra import generate_trace_toolpath
            result = generate_trace_toolpath(operation, doc)
        elif kind == "mill_engrave":
            from .strategies_extra import generate_engrave_toolpath
            result = generate_engrave_toolpath(operation, doc)
        elif kind == "mill_adaptive":
            from .strategies_extra import generate_adaptive_toolpath
            result = generate_adaptive_toolpath(operation, doc)
        elif kind == "mill_3d_parallel":
            from .mill3d.toolpath import generate_parallel_toolpath
            result = generate_parallel_toolpath(operation, doc)
        elif kind == "mill_3d_waterline":
            from .mill3d.toolpath import generate_waterline_toolpath
            result = generate_waterline_toolpath(operation, doc)
        elif kind == "mill_3d_roughing":
            from .mill3d.toolpath import generate_roughing_toolpath
            result = generate_roughing_toolpath(operation, doc)
        elif kind in ("mill_3d_horizontal", "mill_3d_scallop", "mill_3d_pencil", "mill_3d_rest"):
            from .mill3d import toolpath as tp3
            result = tp3.generate_d5_toolpath(operation, doc)
        elif kind in ("mill_3d_steep_shallow", "mill_3d_spiral", "mill_3d_radial",
                      "mill_3d_ramp", "mill_3d_project", "mill_3d_pocket"):
            from .mill3d import strategies as m3s
            result = m3s.generate_d6_toolpath(operation, doc)
        elif kind.startswith("wire_"):
            from .wire.toolpath import generate_wire_toolpath
            result = generate_wire_toolpath(operation, doc)
        elif kind.startswith("lathe_"):
            from .lathe.toolpath import generate_lathe
            result = generate_lathe(operation, doc)
        else:
            from . import operations
            raise ToolpathError(
                f"A geração de trajetória para “{operations.op_type_label(kind)}” ainda não foi implementada nesta família."
            )
        if kind in ("mill_adaptive", "mill_pocket_2d", "mill_contour_2d", "mill_chamfer_2d", "mill_slot"):
            result = apply_pre_drill_entry(operation, result)
            result = apply_entry_point(operation, result)
            result["ok"] = True
        if kind.startswith("mill_3d_"):
            try:
                from .mill3d import base as m3base
                if not m3base.ocl_available():
                    warns = list(result.get("warnings", []) or [])
                    warns.insert(0, m3base.missing_ocl_warning())
                    result["warnings"] = warns
                    result["backend"] = "fallback"
                else:
                    result["backend"] = "opencamlib"
                    warns = list(result.get("warnings", []) or [])
                    warns.insert(0, m3base.opencamlib_unvalidated_warning())
                    result["warnings"] = warns
            except Exception:
                pass
        if result.get("moves") and (
            kind in ("mill_pocket_2d", "mill_adaptive", "mill_contour_2d", "mill_chamfer_2d", "mill_slot")
            or kind.startswith("wire_")
        ):
            result = _apply_extra_move_masks(operation, doc, result)
        try:
            _p = op.merge_parameters(operation.Proxy.get_parameters(operation))
            if result.get("moves"):
                if kind.startswith("mill_3d_") and kind != "mill_3d_rest":
                    result = _apply_3d_rest_option(operation, result, _p)
                result = _apply_link_policy(operation, result, _p)
                if kind == "mill_adaptive" or kind.startswith("mill_3d_"):
                    result = _apply_entry_exit_links(operation, result, _p)
                result = _apply_pattern_offset(operation, result)
            result.setdefault("tolerance", float(_p.get("passes", {}).get("tolerance", 0.01) or 0.0))
            result.setdefault("smoothing", int(_p.get("passes", {}).get("smoothing", 0) or 0))
        except Exception:
            pass
        report_progress(92, "Gravando trajetória na operação…")
        operation.ToolpathJson = json.dumps(result, ensure_ascii=False)
        operation.Status = "Gerada"
        if kind == "mill_drill":
            msg = f"{result['holes']} furo(s), {len(result['moves'])} movimentos, {result['cut_length']:.1f} mm de furação"
        elif kind == "mill_face":
            msg = (
                f"{result['passes']} nível(is), {result.get('passes_lateral', 0)} passe(s) lateral(is), "
                f"{len(result['moves'])} movimentos, {result['cut_length']:.1f} mm de corte"
            )
        elif kind == "mill_pocket_2d":
            msg = (
                f"{result['passes']} passe(s), {result.get('loops', 0)} laço(s), {len(result['moves'])} movimentos, "
                f"{result['cut_length']:.1f} mm de corte"
            )
        else:
            msg = f"{result['passes']} passe(s), {len(result['moves'])} movimentos, {result['cut_length']:.1f} mm de corte"
        if result.get("link_counts"):
            msg += (" · Retração: " + str(result.get("retract_policy", "full"))
                    + " (" + linkmod.summary_text(result["link_counts"]) + ")")
        if result.get("warnings"):
            msg += " — aviso: " + result["warnings"][0]
        operation.StatusMessage = msg
        doc.recompute()
        report_progress(100, "Trajetória gerada.")
        return {"ok": True, **result}
    except ToolpathError as exc:
        cancelled = isinstance(exc, GenerationCancelled)
        operation.ToolpathJson = "[]"
        operation.Status = "Rascunho" if cancelled else "Erro"
        operation.StatusMessage = ("Geração cancelada pelo usuário." if cancelled else str(exc))
        doc.recompute()
        result = {"ok": False, "error": operation.StatusMessage}
        if cancelled:
            result["cancelled"] = True
        return result
    except Exception as exc:
        operation.ToolpathJson = "[]"
        operation.Status = "Erro"
        operation.StatusMessage = f"Erro interno ao gerar trajetória: {exc}"
        doc.recompute()
        return {"ok": False, "error": operation.StatusMessage}


def operation_toolpath(operation: Any) -> dict[str, Any]:
    try:
        data = json.loads(getattr(operation, "ToolpathJson", "") or "[]")
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}
