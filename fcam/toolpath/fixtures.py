"""Fixações do Setup (centro de usinagem): regiões que nenhuma operação pode usinar.

Cada fixação é um corpo modelado ou um contorno fechado (sketch/arame) com a
altura do topo. A zona proibida para o CENTRO da ferramenta é a pegada XY da
fixação aumentada por (raio da ferramenta + offset lateral), abaixo de
(topo da fixação + offset Z). ``apply_fixture_avoidance`` remove os cortes que
entram nessa zona e faz os deslocamentos passarem por cima dela.

Setup.FixturesJson = [{"name", "object", "top": None|z global, "side_offset",
"z_offset", "enabled", "refs"?}]  — "refs" = [[objeto, "Edge3"|"Face2"], ...]:
contorno formado por arestas escolhidas (ou o contorno externo de faces).
"""

from __future__ import annotations

import json
import math
from typing import Any

from .. import tolerances as _tol
from .errors import ToolpathError
from .geometry import _point_in_polygon, offset_contour, stock_context_for_setup
from .moves import _mv

DEFAULT_SIDE_OFFSET = 2.0
DEFAULT_Z_OFFSET = 2.0
SAMPLE_STEP = 0.5          # mm entre amostras ao conferir um segmento
_CUT_TYPES = ("cut", "arc_cw", "arc_ccw", "lead_in", "lead_out", "ramp", "plunge", "tap")


def load_fixtures(setup: Any) -> list[dict[str, Any]]:
    raw = getattr(setup, "FixturesJson", "") if setup is not None else ""
    try:
        data = json.loads(raw) if raw else []
    except Exception:
        return []
    out = []
    for item in data if isinstance(data, list) else []:
        if not isinstance(item, dict) or not item.get("object"):
            continue
        top = item.get("top")
        try:
            top = None if top in (None, "") else float(top)
        except (TypeError, ValueError):
            top = None
        refs = [[str(r[0]), str(r[1])] for r in (item.get("refs") or [])
                if isinstance(r, (list, tuple)) and len(r) == 2]
        out.append({
            "refs": refs,
            "name": str(item.get("name") or item["object"]),
            "object": str(item["object"]),
            "top": top,
            "side_offset": max(0.0, float(item.get("side_offset", DEFAULT_SIDE_OFFSET) or 0.0)),
            "z_offset": max(0.0, float(item.get("z_offset", DEFAULT_Z_OFFSET) or 0.0)),
            "enabled": bool(item.get("enabled", True)),
        })
    return out


def save_fixtures(setup: Any, fixtures: list[dict[str, Any]]) -> None:
    if not hasattr(setup, "FixturesJson"):
        setup.addProperty("App::PropertyString", "FixturesJson", "Fcam", "Fixações do setup (JSON)")
    text = json.dumps(fixtures, ensure_ascii=False)
    if str(getattr(setup, "FixturesJson", "") or "") == text:
        return
    setup.FixturesJson = text
    try:
        from ..document import _mark_setup_ops_stale
        _mark_setup_ops_stale(setup, "Fixações do Setup alteradas; gere novamente a trajetória.")
    except Exception:
        pass


def _discretize(wire: Any, step: float = 0.5) -> list[tuple[float, float]]:
    try:
        n = max(8, int(math.ceil(float(wire.Length) / max(0.05, step))))
        pts = wire.discretize(n)
    except Exception:
        return []
    out = [(float(p.x), float(p.y)) for p in pts]
    if len(out) > 1 and math.hypot(out[0][0] - out[-1][0], out[0][1] - out[-1][1]) < 1e-6:
        out.pop()
    return out


def _footprint_loops(shape: Any) -> list[list[tuple[float, float]]]:
    """Pegada XY (global) de um sólido: união das seções em vários níveis de Z."""
    import FreeCAD as App
    import Part
    bb = shape.BoundBox
    faces = []
    levels = 6
    for i in range(levels + 1):
        z = bb.ZMin + (bb.ZMax - bb.ZMin) * (0.02 + 0.96 * i / levels)
        try:
            wires = shape.slice(App.Vector(0, 0, 1), z) or []
        except Exception:
            wires = []
        for w in wires:
            try:
                if w.isClosed():
                    f = Part.Face(w)
                    f.translate(App.Vector(0, 0, -f.BoundBox.ZMin))
                    faces.append(f)
            except Exception:
                continue
    if not faces:
        # Sem seção (ex.: casca): usa a caixa.
        return [[(bb.XMin, bb.YMin), (bb.XMax, bb.YMin), (bb.XMax, bb.YMax), (bb.XMin, bb.YMax)]]
    region = faces[0]
    if len(faces) > 1:
        try:
            region = faces[0].fuse(faces[1:]).removeSplitter()
        except Exception:
            region = Part.makeCompound(faces)
    loops = []
    for f in region.Faces:
        lp = _discretize(f.OuterWire)
        if len(lp) >= 3:
            loops.append(lp)
    return loops


def ref_wires(doc: Any, refs: list[list[str]], name: str = "") -> list[Any]:
    """Contornos fechados a partir de arestas (ordenadas/unidas) e faces (contorno externo)."""
    import Part
    edges, wires = [], []
    for obj_name, sub in refs:
        obj = doc.getObject(obj_name) if doc is not None else None
        try:
            el = obj.Shape.getElement(sub)
        except Exception:
            raise ToolpathError(f"Fixação '{name}': o elemento {obj_name}.{sub} não existe mais no documento.",
                                code="E_SETUP")
        if sub.startswith("Face"):
            wires.append(el.OuterWire)
        else:
            edges.append(el)
    if edges:
        for group in Part.sortEdges(edges):
            w = Part.Wire(group)
            if not w.isClosed():
                raise ToolpathError(
                    f"Fixação '{name}': as arestas escolhidas não formam um contorno fechado.", code="E_SETUP",
                    hint="Selecione todas as arestas do contorno (Ctrl+clique) ou uma face.")
            wires.append(w)
    return wires


def fixture_zones(setup: Any, doc: Any | None = None) -> list[dict[str, Any]]:
    """Zonas no WCS: {"name", "loops" (pegada XY), "top" (Z do topo), offsets, "shape" (global)}."""
    fixtures = [f for f in load_fixtures(setup) if f["enabled"]]
    if not fixtures:
        return []
    doc = doc or getattr(setup, "Document", None)
    ctx = stock_context_for_setup(setup)
    ox, oy, oz = float(ctx.get("origin_x", 0.0)), float(ctx.get("origin_y", 0.0)), float(ctx.get("origin_z", 0.0))
    zones = []
    for fx in fixtures:
        obj = doc.getObject(fx["object"]) if doc is not None else None
        shape = getattr(obj, "Shape", None) if obj is not None else None
        if fx.get("refs") and shape is not None:
            import Part
            shape = Part.Compound(ref_wires(doc, fx["refs"], fx["name"]))
        if shape is None or shape.isNull():
            raise ToolpathError(f"Fixação '{fx['name']}': o objeto '{fx['object']}' não existe mais no documento.",
                                code="E_SETUP")
        if shape.Solids:
            loops = _footprint_loops(shape)
            top = float(shape.BoundBox.ZMax) if fx["top"] is None else float(fx["top"])
            solid = shape
        else:
            wires = [w for w in shape.Wires if w.isClosed()]
            if not wires:
                raise ToolpathError(f"Fixação '{fx['name']}': o contorno precisa ser fechado.", code="E_SETUP")
            loops = [lp for lp in (_discretize(w) for w in wires) if len(lp) >= 3]
            base = float(shape.BoundBox.ZMin)
            top = float(fx["top"]) if fx["top"] is not None else float(shape.BoundBox.ZMax)
            solid = None
            try:
                import FreeCAD as App
                import Part
                height = max(0.1, top - base)
                solid = Part.makeCompound([Part.Face(w).extrude(App.Vector(0, 0, height)) for w in wires])
            except Exception:
                solid = None
        zones.append({
            "name": fx["name"],
            "loops": [[(x - ox, y - oy) for x, y in lp] for lp in loops],
            "top": top - oz,
            "side_offset": fx["side_offset"],
            "z_offset": fx["z_offset"],
            "shape": solid,
        })
    return zones


def _inflate(loop: list[tuple[float, float]], dist: float) -> list[tuple[float, float]]:
    if dist <= 1e-9:
        return list(loop)
    try:
        return offset_contour(loop, dist)
    except ToolpathError:
        xs = [p[0] for p in loop]
        ys = [p[1] for p in loop]
        return [(min(xs) - dist, min(ys) - dist), (max(xs) + dist, min(ys) - dist),
                (max(xs) + dist, max(ys) + dist), (min(xs) - dist, max(ys) + dist)]


def forbidden_checker(zones: list[dict[str, Any]], tool_radius: float) -> tuple[Any, float]:
    """(forbidden(x, y, z) no WCS, Z seguro acima de todas as fixações)."""
    prepared = []
    safe_z = -math.inf
    for zn in zones:
        limit = float(zn["top"]) + float(zn["z_offset"])
        safe_z = max(safe_z, limit)
        grown = [_inflate(lp, tool_radius + float(zn["side_offset"])) for lp in zn["loops"]]
        boxes = []
        for lp in grown:
            xs = [p[0] for p in lp]
            ys = [p[1] for p in lp]
            boxes.append((min(xs), max(xs), min(ys), max(ys), lp))
        prepared.append((limit, boxes))

    def forbidden(x: float, y: float, z: float) -> bool:
        for limit, boxes in prepared:
            if z >= limit - _tol.POINT:
                continue
            for x0, x1, y0, y1, lp in boxes:
                if x0 <= x <= x1 and y0 <= y <= y1 and _point_in_polygon((x, y), lp):
                    return True
        return False

    return forbidden, safe_z


def _samples(prev: dict[str, Any], mv: dict[str, Any], step: float) -> list[tuple[float, float, float]]:
    x0, y0, z0 = float(prev.get("x", 0.0)), float(prev.get("y", 0.0)), float(prev.get("z", 0.0))
    x1, y1, z1 = float(mv.get("x", 0.0)), float(mv.get("y", 0.0)), float(mv.get("z", 0.0))
    typ = str(mv.get("type", ""))
    if typ in ("arc_cw", "arc_ccw") and ("i" in mv or "j" in mv):
        cx, cy = x0 + float(mv.get("i", 0.0)), y0 + float(mv.get("j", 0.0))
        r = math.hypot(x0 - cx, y0 - cy)
        a0 = math.atan2(y0 - cy, x0 - cx)
        a1 = math.atan2(y1 - cy, x1 - cx)
        sweep = a1 - a0
        if typ == "arc_ccw" and sweep <= 0.0:
            sweep += 2.0 * math.pi
        if typ == "arc_cw" and sweep >= 0.0:
            sweep -= 2.0 * math.pi
        n = max(2, int(abs(sweep) * r / step) + 1)
        return [(cx + r * math.cos(a0 + sweep * k / n), cy + r * math.sin(a0 + sweep * k / n),
                 z0 + (z1 - z0) * k / n) for k in range(n + 1)]
    n = max(1, int(math.hypot(x1 - x0, y1 - y0, z1 - z0) / step) + 1)
    return [(x0 + (x1 - x0) * k / n, y0 + (y1 - y0) * k / n, z0 + (z1 - z0) * k / n) for k in range(n + 1)]


def apply_fixture_avoidance(operation: Any, result: dict[str, Any], *, retract: float,
                            clearance: float, tool_radius: float, doc: Any | None = None) -> dict[str, Any]:
    """Remove cortes dentro da zona das fixações e passa por cima delas nos deslocamentos."""
    moves = list(result.get("moves") or [])
    if not moves:
        return result
    zones = fixture_zones(getattr(operation, "Setup", None), doc)
    if not zones:
        return result
    forbidden, fixture_z = forbidden_checker(zones, tool_radius)
    safe = max(float(retract), fixture_z + 1.0)
    if safe > float(clearance) + _tol.POINT:
        names = ", ".join(z["name"] for z in zones)
        raise ToolpathError(
            f"A fixação ({names}) com o offset em Z fica acima do plano de segurança "
            f"(precisa de Z {safe:.2f}, clearance {float(clearance):.2f}).",
            code="E_HEIGHT", field="heights.clearance",
            hint="aumente a altura de clearance do setup/operação ou reduza o offset Z da fixação.")
    out: list[dict[str, Any]] = []
    removed = 0
    lifted = 0
    pending = False      # cortes removidos: precisa reposicionar por cima antes do próximo corte
    prev: dict[str, Any] | None = None
    for mv in moves:
        typ = str(mv.get("type", "cut"))
        if typ in ("dwell", "program_stop") or "x" not in mv:
            out.append(mv)
            continue
        if prev is None:
            out.append(mv)
            prev = mv
            continue
        hit = any(forbidden(x, y, z) for x, y, z in _samples(prev, mv, SAMPLE_STEP))
        x, y, z = float(mv["x"]), float(mv["y"]), float(mv["z"])
        if typ in _CUT_TYPES:
            if hit:
                removed += 1
                pending = True
                prev = mv
                continue
            if pending:
                # Trecho anterior removido: o início deste segmento (prev) está livre.
                last = out[-1] if out else prev
                lx, ly, lz = float(last.get("x", x)), float(last.get("y", y)), float(last.get("z", z))
                px, py, pz = float(prev.get("x", x)), float(prev.get("y", y)), float(prev.get("z", z))
                up = max(lz, safe)
                if lz < up - _tol.POINT:
                    out.append(_mv("retract", lx, ly, up))
                out.append(_mv("rapid", px, py, up))
                if pz < up - _tol.POINT:
                    out.append(_mv("plunge", px, py, pz))
                pending = False
            out.append(mv)
        else:
            # Deslocamento (rápido/retração/ligação): se cruza a zona, sobe, passa por cima e desce.
            if pending or hit:
                last = out[-1] if out else prev
                lx, ly, lz = float(last.get("x", x)), float(last.get("y", y)), float(last.get("z", z))
                top = max(safe, z if typ in ("rapid", "retract") else safe)
                if lz < top - _tol.POINT:
                    out.append(_mv("retract", lx, ly, top))
                out.append(_mv("rapid", x, y, max(top, lz)))
                if z < max(top, lz) - _tol.POINT:
                    out.append(_mv("plunge" if typ not in ("rapid", "retract") else "rapid", x, y, z))
                lifted += 1 if hit else 0
                pending = False
            else:
                out.append(mv)
        prev = mv
    if not removed and not lifted:
        return result
    result = dict(result)
    result["moves"] = out
    warns = list(result.get("warnings", []) or [])
    parts = []
    if removed:
        parts.append(f"{removed} movimento(s) de corte removido(s)")
    if lifted:
        parts.append(f"{lifted} deslocamento(s) elevado(s) por cima")
    warns.append("Fixações: " + " e ".join(parts) + ".")
    result["warnings"] = warns
    result["fixture_removed"] = removed
    return result


def check_fixture_intrusion(operation: Any, moves: list[dict[str, Any]], tool_radius: float,
                            doc: Any | None = None) -> list[tuple[int, float, float, float, str]]:
    """Movimentos que ainda entram na zona de alguma fixação: (índice, x, y, z, tipo)."""
    zones = fixture_zones(getattr(operation, "Setup", None), doc)
    if not zones or not moves:
        return []
    forbidden, _ = forbidden_checker(zones, max(0.0, tool_radius - 0.01))
    hits = []
    prev = None
    for i, mv in enumerate(moves):
        if "x" not in mv:
            continue
        if prev is not None:
            for x, y, z in _samples(prev, mv, SAMPLE_STEP):
                if forbidden(x, y, z):
                    hits.append((i, x, y, z, str(mv.get("type", ""))))
                    break
        prev = mv
    return hits
