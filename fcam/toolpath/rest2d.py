"""Rest 2D por booleana de áreas (Cavidade/Adaptive).

Sobra = área a usinar − área varrida pela ferramenta anterior (abertura
morfológica da região pelo raio anterior). Os percursos da ferramenta atual são
os offsets da região (centro da ferramenta) recortados pela faixa onde o disco
da ferramenta toca a sobra — só os cantos/estreitamentos são usinados.
"""

from __future__ import annotations

from .. import tolerances as _tol

import math
from typing import Any

Pt = tuple[float, float]


def _face(loop: list[Pt]) -> Any:
    import FreeCAD as App
    import Part
    vv = [App.Vector(float(x), float(y), 0.0) for x, y in loop]
    if vv[0].distanceToPoint(vv[-1]) > 1e-7:
        vv.append(vv[0])
    return Part.Face(Part.makePolygon(vv))


def _region(boundary: list[Pt], islands: list[list[Pt]]) -> Any:
    shape = _face(boundary)
    for isl in islands or []:
        if len(isl) >= 3:
            try:
                shape = shape.cut(_face(isl))
            except Exception:
                pass
    faces = list(getattr(shape, "Faces", []) or [])
    if len(faces) == 1:
        return faces[0]
    import Part
    return Part.makeCompound(faces) if faces else shape


def _offset(shape: Any, dist: float) -> Any | None:
    """Offset 2D (positivo = cresce) de faces; None quando esvazia."""
    if shape is None or not getattr(shape, "Faces", None):
        return None
    if abs(dist) < _tol.EPS:
        return shape
    import Part
    # Offset por face: contorno externo e furos separados + booleana. O offset
    # direto de face com furos falha no OCC quando a topologia muda (furos que
    # se fundem ou somem).
    faces = []
    for face in shape.Faces:
        try:
            outer = Part.Face(face.OuterWire).makeOffset2D(float(dist), 0, False, False, False)
        except Exception:
            continue
        outer_faces = [f for f in getattr(outer, "Faces", []) or [] if float(f.Area) > _tol.EPS]
        if not outer_faces:
            continue
        holes = []
        for w in face.Wires:
            if w.isSame(face.OuterWire):
                continue
            hf = Part.Face(w)
            if dist < 0.0:
                try:
                    hf = hf.makeOffset2D(-float(dist), 0, False, False, False)
                except Exception:
                    continue
                holes.extend(hf.Faces)
            else:
                try:
                    shr = hf.makeOffset2D(-float(dist), 0, False, False, False)
                    holes.extend(f for f in shr.Faces if float(f.Area) > _tol.EPS)
                except Exception:
                    pass  # furo sumiu ao crescer a face
        for of in outer_faces:
            res = of
            if holes:
                try:
                    res = of.cut(Part.makeCompound(holes))
                except Exception:
                    pass
            faces.extend(f for f in getattr(res, "Faces", []) or [] if float(f.Area) > _tol.EPS)
    if sum(float(f.Area) for f in faces) < _tol.POINT:
        return None
    if len(faces) == 1:
        return faces[0]
    if dist > 0.0:
        # Faces que cresceram podem se sobrepor: funde para não duplicar arestas.
        try:
            fused = faces[0].fuse(faces[1:]).removeSplitter()
            faces = [f for f in fused.Faces if float(f.Area) > _tol.EPS] or faces
        except Exception:
            pass
        if len(faces) == 1:
            return faces[0]
    return Part.makeCompound(faces)


def _cut(a: Any, b: Any | None) -> Any | None:
    if a is None:
        return None
    if b is None:
        return a
    try:
        res = a.cut(b)
    except Exception:
        return None
    faces = [f for f in getattr(res, "Faces", []) or [] if float(f.Area) > _tol.POINT]
    if not faces:
        return None
    import Part
    return Part.makeCompound(faces) if len(faces) > 1 else faces[0]


def rest_material(boundary: list[Pt], islands: list[list[Pt]], prev_radius: float,
                  allowance: float = 0.0, eps: float = 0.01) -> Any | None:
    """Faces da sobra deixada pela ferramenta anterior (raio ``prev_radius``)."""
    region = _region(boundary, islands)
    target = _offset(region, -allowance) if allowance > _tol.EPS else region
    if target is None:
        return None
    centers = _offset(target, -prev_radius)
    swept = _offset(centers, prev_radius) if centers is not None else None
    rest = _cut(target, swept)
    if rest is None:
        return None
    # Abertura por eps: tira as lascas numéricas ao longo das paredes retas.
    opened = _offset(_offset(rest, -eps), eps)
    return opened


def _shape_chains(shape: Any, min_len: float) -> list[tuple[list[Pt], bool]]:
    import Part
    edges = list(getattr(shape, "Edges", []) or [])
    if not edges:
        return []
    try:
        groups = Part.sortEdges(edges)
    except Exception:
        groups = [[e] for e in edges]
    out: list[tuple[list[Pt], bool]] = []
    for grp in groups:
        try:
            wire = Part.Wire(grp)
            if float(wire.Length) < min_len:
                continue
            raw = wire.discretize(Deflection=0.02)
        except Exception:
            continue
        pts: list[Pt] = []
        for p in raw:
            q = (float(p.x), float(p.y))
            if not pts or math.hypot(q[0] - pts[-1][0], q[1] - pts[-1][1]) > _tol.POINT:
                pts.append(q)
        if len(pts) < 2:
            continue
        closed = math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) < _tol.LINEAR
        if closed:
            pts = pts[:-1]
            if len(pts) < 3:
                continue
        out.append((pts, closed))
    return out


def rest_chains(boundary: list[Pt], islands: list[list[Pt]], tool_radius: float,
                prev_radius: float, clearance_margin: float, stepover: float,
                max_loops: int = 400) -> dict[str, Any]:
    """Percursos (centro da ferramenta atual) que limpam só a sobra.

    Retorna ``{"chains": [(pts, closed), ...], "rest_area": mm²}``; ordem de
    dentro para fora (termina na parede).
    """
    allowance = max(0.0, float(clearance_margin) - float(tool_radius))
    rest = rest_material(boundary, islands, prev_radius, allowance)
    if rest is None:
        return {"chains": [], "rest_area": 0.0}
    rest_area = sum(float(f.Area) for f in rest.Faces)
    band = _offset(rest, max(1e-3, tool_radius - 0.01))
    region = _region(boundary, islands)
    rings: list[list[tuple[list[Pt], bool]]] = []
    step = max(0.05, float(stepover))
    k = 0
    while k < max_loops:
        cur = _offset(region, -(clearance_margin + k * step))
        if cur is None:
            break
        try:
            clipped = cur.Wires and band is not None and _clip_wires(cur, band)
        except Exception:
            clipped = []
        if not clipped:
            # Fora da faixa da sobra (anéis internos já não tocam o resto).
            if k > 0:
                break
        else:
            rings.append(clipped)
        k += 1
    chains: list[tuple[list[Pt], bool]] = []
    for ring in reversed(rings):
        chains.extend(ring)
    return {"chains": chains, "rest_area": rest_area}


def _clip_wires(shape: Any, band: Any) -> list[tuple[list[Pt], bool]]:
    import Part
    wires = Part.makeCompound(list(shape.Wires))
    common = wires.common(band)
    return _shape_chains(common, 0.05)
