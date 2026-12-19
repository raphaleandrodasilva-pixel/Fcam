"""Base do torneamento: validação do setup, eixo, bruto e extração de perfil."""

from __future__ import annotations

from .. import tolerances as _tol

import math
from typing import Any

from .. import coords as coord

try:
    import Part  # type: ignore
except Exception:  # pragma: no cover
    Part = None  # type: ignore


class LatheError(RuntimeError):
    """Falha de setup/geometria de torneamento."""


def _shape_of(setup: Any, doc: Any | None = None) -> Any:
    model = getattr(setup, "Model", None) if setup is not None else None
    if model is None:
        # Se o setup não aponta o modelo, tenta achar um corpo/peça no documento.
        if doc is not None:
            for obj in getattr(doc, "Objects", []) or []:
                if obj is model or hasattr(obj, "StockLength") or hasattr(obj, "Definition") or hasattr(obj, "Kind"):
                    continue
                shape = getattr(obj, "Shape", None)
                if shape is not None:
                    try:
                        if not shape.isNull() and shape.Solids:
                            model = obj
                            break
                    except Exception:
                        continue
        if model is None:
            raise LatheError("Selecione o modelo/peça no Setup para torneamento.")
    shape = getattr(model, "Shape", None)
    if shape is None:
        raise LatheError("O modelo do setup não tem forma válida para torneamento.")
    try:
        if shape.isNull():
            raise ValueError
    except Exception as exc:
        raise LatheError("O modelo do setup tem forma vazia.") from exc
    return shape


def validate_axis(shape: Any) -> None:
    """v1: eixo principal da peça paralelo ao Z global; falha clara quando não está.

    Um furo transversal/rasgo em peça de eixo Z não invalida o setup: é
    detectado depois como peça não-revolução (aviso).
    """
    faces = list(getattr(shape, "Faces", []) or [])
    has_non_z = False
    has_z_surface = False
    for face in faces:
        surf = getattr(face, "Surface", None)
        if surf is None:
            continue
        axis = getattr(surf, "Axis", None)
        if axis is None:
            continue
        try:
            radial = math.hypot(float(axis.x), float(axis.y))
            if radial <= 0.25:
                has_z_surface = True
            else:
                has_non_z = True
        except Exception:
            continue
    if has_non_z and not has_z_surface:
        # Nenhuma superfície de revolução em Z: confirma pelo eixo alongado em X/Y.
        box = shape.BoundBox
        if float(box.ZLength) < max(float(box.XLength), float(box.YLength)) * 0.9:
            raise LatheError(
                "O eixo da peça não está paralelo ao Z global. No torneamento v1 a peça deve ter o eixo em Z."
            )

def setup_context(setup: Any, doc: Any | None = None) -> dict[str, Any]:
    """Contexto geométrico do torno em coordenadas lathe (x = raio, z = eixo).

    Zero em Z na face da peça (topo do modelo), Z+ se afasta da placa.
    """
    if setup is None:
        raise LatheError("A operação de torneamento precisa de um Setup.")
    op_type = str(getattr(setup, "OperationType", "Milling") or "Milling")
    if op_type not in ("Turning", "MillTurn"):
        raise LatheError('O Setup precisa estar com OperationType = Turning (ou MillTurn) para operar no torno.')
    try:
        coord.validate_setup_frame(setup)
    except coord.CoordinateError as exc:
        raise LatheError(str(exc)) from exc
    wcs = getattr(setup, "WCSOrigin", None)
    if wcs is not None:
        try:
            wx, wy, wz = float(wcs.x), float(wcs.y), float(wcs.z)
        except Exception:
            wx = wy = wz = 0.0
        if max(abs(wx), abs(wy), abs(wz)) > _tol.POINT:
            raise LatheError(
                "Torneamento v1 usa zero no centro/face do modelo; WCSOrigin diferente de zero "
                "não é suportado. Ajuste o zero no controle ou use WCSOrigin=(0,0,0) no Setup."
            )
    shape = _shape_of(setup, doc)
    validate_axis(shape)
    box = shape.BoundBox
    cx = (float(box.XMin) + float(box.XMax)) / 2.0
    cy = (float(box.YMin) + float(box.YMax)) / 2.0
    face_z = float(box.ZMax)
    model_len = max(_tol.POINT, float(box.ZLength))
    model_radius = max(float(box.XLength), float(box.YLength)) / 2.0
    stock_dia = float(getattr(setup, "StockDiameter", 0.0) or 0.0)
    if stock_dia <= 0.0:
        stock_dia = 2.0 * model_radius + 2.0
    stock_len = float(getattr(setup, "StockLength", 0.0) or 0.0)
    if stock_len <= 0.0:
        stock_len = model_len + 2.0
    face_stock = float(getattr(setup, "StockFaceOffset", 0.0) or 0.0)
    stock_top = face_stock
    stock_bottom = face_stock - stock_len
    chuck = float(getattr(setup, "ChuckPlane", 0.0) or 0.0)
    if chuck >= stock_bottom - _tol.POINT:
        chuck = stock_bottom - 5.0
    safe_x = float(getattr(setup, "SafeX", 0.0) or 0.0)
    if safe_x <= stock_dia / 2.0:
        safe_x = stock_dia / 2.0 + 2.0
    safe_z = float(getattr(setup, "SafeZ", 0.0) or 0.0)
    if safe_z <= stock_top:
        safe_z = stock_top + 5.0
    return {
        "cx": cx, "cy": cy, "face_z": face_z,
        "model_top": 0.0, "model_bottom": -model_len,
        "model_radius": model_radius,
        "stock_radius": stock_dia / 2.0, "stock_diameter": stock_dia,
        "stock_length": stock_len, "face_stock": face_stock,
        "stock_top": stock_top, "stock_bottom": stock_bottom,
        "chuck_z": chuck, "safe_x": safe_x, "safe_z": safe_z,
        "origin": [cx, cy, face_z],
    }


def lathe_heights(params: dict[str, Any], ctx: dict[str, Any], setup: Any | None = None) -> dict[str, float]:
    """Alturas resolvidas no referencial do torno (Z da face do modelo = 0)."""
    from .. import operation_params as op

    height_ctx = {
        "stock_top": float(ctx["stock_top"]),
        "stock_bottom": float(ctx["stock_bottom"]),
        "model_top": 0.0,
        "model_bottom": float(ctx["model_bottom"]),
        "clearance_plane": 0.0,
        "origin_z": 0.0,
    }
    h = op.resolved_heights(params, height_ctx, setup)
    # Garante planos seguros mínimos no torno.
    h["clearance"] = max(float(h["clearance"]), float(ctx["safe_z"]))
    h["retract"] = max(float(h["retract"]), float(ctx["stock_top"]) + 1.0)
    return h


def _map_point(point: Any, ctx: dict[str, Any]) -> tuple[float, float]:
    r = float(point.x) - float(ctx["cx"])
    z = float(point.z) - float(ctx["face_z"])
    return (r, z)


def _raw_edges(shape: Any, ctx: dict[str, Any]) -> list[Any]:
    if Part is None:
        raise LatheError("Módulo Part indisponível para extrair o perfil.")
    box = shape.BoundBox
    z0 = float(box.ZMin) - 5.0
    z1 = float(box.ZMax) + 5.0
    rmax = max(float(box.XLength), float(box.YLength)) + 10.0
    cx, cy = float(ctx["cx"]), float(ctx["cy"])
    pts = [
        (cx, cy, z0), (cx + rmax, cy, z0),
        (cx + rmax, cy, z1), (cx, cy, z1), (cx, cy, z0),
    ]
    from FreeCAD import Vector  # type: ignore

    wire = Part.makePolygon([Vector(*p) for p in pts])
    face = Part.Face(wire)
    try:
        section = shape.section(face)
    except Exception:
        # alternativa robusta: comum com uma placa fina? mantém erro claro
        raise LatheError("Não foi possível cortar o sólido pelo meio-plano do eixo Z.")
    return list(getattr(section, "Edges", []) or [])


def _edge_primitive(edge: Any, ctx: dict[str, Any]) -> list[dict[str, Any]]:
    """Converte uma aresta da seção em primitiva(s) (reta/arco) em (r,z)."""
    try:
        pts3 = list(edge.discretize(Deflection=0.05))
    except Exception:
        pts3 = []
    if len(pts3) < 2:
        return []
    mapped = [_map_point(p, ctx) for p in pts3]
    # seção já está no meio-plano x>=0; protege pequenos erros numéricos
    if all(p[0] < -_tol.LINEAR for p in mapped):
        return []
    mapped = [(max(0.0, p[0]), p[1]) for p in mapped]
    p0 = mapped[0]
    p1 = mapped[-1]
    # Detecta reta por colinearidade dos pontos amostrados.
    max_dev = 0.0
    dx, dz = p1[0] - p0[0], p1[1] - p0[1]
    L = math.hypot(dx, dz)
    if L > _tol.EPS:
        for x, z in mapped[1:-1]:
            dev = abs((x - p0[0]) * dz - (z - p0[1]) * dx) / L
            max_dev = max(max_dev, dev)
    if L <= _tol.EPS or max_dev <= _tol.LINEAR:
        if L <= _tol.POINT:
            return []
        prim = {"type": "line", "r0": p0[0], "z0": p0[1], "r1": p1[0], "z1": p1[1]}
    else:
        curve = getattr(edge, "Curve", None)
        center = getattr(curve, "Center", None) if curve is not None else None
        radius = None
        if center is not None and hasattr(curve, "Radius"):
            cr = float(center.x) - float(ctx["cx"])
            cz = float(center.z) - float(ctx["face_z"])
            radius = float(curve.Radius)
        if radius is None or radius <= _tol.EPS:
            # fallback: usa pontos como arco aproximado pelo círculo por 3 pontos
            (ax, az), (bx, bz), (cx2, cz2) = mapped[0], mapped[len(mapped) // 2], mapped[-1]
            d = 2.0 * (ax * (bz - cz2) + bx * (cz2 - az) + cx2 * (az - bz))
            if abs(d) < _tol.EPS:
                prim = {"type": "line", "r0": p0[0], "z0": p0[1], "r1": p1[0], "z1": p1[1]}
            else:
                ux = ((ax * ax + az * az) * (bz - cz2) + (bx * bx + bz * bz) * (cz2 - az) + (cx2 * cx2 + cz2 * cz2) * (az - bz)) / d
                uz = ((ax * ax + az * az) * (cz2 - bx) + (bx * bx + bz * bz) * (ax - cx2) + (cx2 * cx2 + cz2 * cz2) * (bx - ax)) / d
                cr, cz = ux, uz
                radius = math.hypot(ax - cr, az - cz)
                prim = None
        else:
            prim = None
        if prim is None:
            if radius is None or radius <= _tol.EPS:
                return []
            # Determina sentido do arco pelo ângulo ao longo dos pontos amostrados.
            angs = [math.atan2(z - cz, x - cr) for x, z in mapped]
            delta = 0.0
            for i in range(1, len(angs)):
                d = angs[i] - angs[i - 1]
                while d > math.pi:
                    d -= 2.0 * math.pi
                while d < -math.pi:
                    d += 2.0 * math.pi
                delta += d
            ccw = delta >= 0.0
            prim = {
                "type": "arc", "r0": p0[0], "z0": p0[1], "r1": p1[0], "z1": p1[1],
                "cr": cr, "cz": cz, "radius": radius, "ccw": ccw,
            }
    # descarta aresta sobre o eixo (r=0)
    if prim["type"] == "line" and prim["r0"] <= 1e-5 and prim["r1"] <= 1e-5:
        return []
    return [prim]


def _reverse_prim(prim: dict[str, Any]) -> dict[str, Any]:
    out = dict(prim)
    out["r0"], out["r1"] = prim["r1"], prim["r0"]
    out["z0"], out["z1"] = prim["z1"], prim["z0"]
    if prim["type"] == "arc":
        out["ccw"] = not bool(prim.get("ccw", True))
    return out


def _order_chains(prims: list[dict[str, Any]], tol: float = 2e-3) -> list[list[dict[str, Any]]]:
    def same(p: dict[str, Any], a: str, q: dict[str, Any], b: str) -> bool:
        return abs(p.get("r" + a, 0.0) - q.get("r" + b, 0.0)) <= tol and abs(p.get("z" + a, 0.0) - q.get("z" + b, 0.0)) <= tol

    remaining = list(prims)
    chains: list[list[dict[str, Any]]] = []
    while remaining:
        chain = [remaining.pop(0)]
        grown = True
        while grown:
            grown = False
            for idx, prim in enumerate(remaining):
                if same(chain[-1], "1", prim, "0"):
                    chain.append(remaining.pop(idx)); grown = True; break
                if same(chain[-1], "1", prim, "1"):
                    chain.append(_reverse_prim(remaining.pop(idx))); grown = True; break
                if same(chain[0], "0", prim, "1"):
                    chain.insert(0, remaining.pop(idx)); grown = True; break
                if same(chain[0], "0", prim, "0"):
                    chain.insert(0, _reverse_prim(remaining.pop(idx))); grown = True; break
        chains.append(chain)
    return chains


def primitives_points(prims: list[dict[str, Any]], arc_step: float = 0.25) -> list[tuple[float, float]]:
    """Pontos amostrados de um perfil (para desbaste/validação; não substitui as primitivas no perfil final)."""
    pts: list[tuple[float, float]] = []
    for prim in prims:
        p0 = (float(prim["r0"]), float(prim["z0"]))
        p1 = (float(prim["r1"]), float(prim["z1"]))
        if prim["type"] != "arc":
            if not pts or math.hypot(pts[-1][0] - p0[0], pts[-1][1] - p0[1]) > _tol.POINT:
                pts.append(p0)
            pts.append(p1)
            continue
        cr, cz, rad = float(prim["cr"]), float(prim["cz"]), float(prim["radius"])
        a0 = math.atan2(p0[1] - cz, p0[0] - cr)
        a1 = math.atan2(p1[1] - cz, p1[0] - cr)
        ccw = bool(prim.get("ccw", True))
        if ccw:
            while a1 < a0:
                a1 += 2.0 * math.pi
        else:
            while a1 > a0:
                a1 -= 2.0 * math.pi
        sweep = abs(a1 - a0)
        n = max(2, int(math.ceil(sweep * rad / max(0.05, arc_step))))
        for i in range(n + 1):
            a = a0 + (a1 - a0) * i / n
            q = (cr + rad * math.cos(a), cz + rad * math.sin(a))
            if not pts or math.hypot(pts[-1][0] - q[0], pts[-1][1] - q[1]) > 1e-7:
                pts.append(q)
    return pts


def extract_profile(shape: Any, ctx: dict[str, Any],
                    refs: list[Any] | None = None, *, inner: bool = False) -> tuple[list[dict[str, Any]], list[str]]:
    """Extrai o perfil ordenado (retas/arcos em r,z) do sólido de revolução.

    inner=False: contorno externo; inner=True: parede interna (furo axial).
    """
    warnings: list[str] = []
    # Detecção de peça não-revolução: faces/eixos fora do eixo Z do torno.
    nonrev_radial_face = False
    nonrev_transverse = False
    try:
        for face in list(getattr(shape, "Faces", []) or []):
            surf = getattr(face, "Surface", None)
            if surf is None:
                continue
            axis = getattr(surf, "Axis", None)
            if axis is not None and (hasattr(surf, "Radius") or str(getattr(surf, "TypeId", "")).endswith(("Cylinder", "Cone", "Toroid"))):
                try:
                    if math.hypot(float(axis.x), float(axis.y)) > 0.25:
                        nonrev_transverse = True
                        continue
                except Exception:
                    pass
            if str(getattr(surf, "TypeId", "")).endswith("Plane"):
                try:
                    n = face.normalAt(0.0, 0.0)
                    if abs(float(n.z)) < 0.25 and (abs(float(n.x)) + abs(float(n.y))) > 0.25:
                        nonrev_radial_face = True
                except Exception:
                    pass
        if nonrev_transverse:
            warnings.append(
                "Peça não é de revolução: há furo transversal/rasgo com eixo fora do Z; "
                "o perfil externo será extraído apenas no meio-plano e esses recursos não são usinados."
            )
        if nonrev_radial_face:
            warnings.append(
                "Peça não é de revolução: há faces planas radiais (rasgo/chanfro lateral); "
                "o perfil de revolução ignora esses recursos."
            )
    except Exception:
        pass

    prims: list[dict[str, Any]] = []
    if refs:
        # Seleção explícita de arestas/faces no modelo.
        doc = getattr(getattr(shape, "Document", None), "getObject", None)
        raise LatheError("Seleção manual de trecho do perfil não é suportada diretamente; use o perfil do modelo.")
    edges = _raw_edges(shape, ctx)
    for edge in edges:
        prims.extend(_edge_primitive(edge, ctx))
    if not prims:
        raise LatheError("Não foi possível extrair o perfil de revolução do modelo.")
    # Remove radiais de topo/fundo (faces) para separar paredes externa/interna,
    # preservando ombros internos do perfil.
    zmax_all = max(max(p["z0"], p["z1"]) for p in prims)
    zmin_all = min(min(p["z0"], p["z1"]) for p in prims)

    def is_end_radial(p: dict[str, Any]) -> bool:
        if p["type"] != "line" or abs(p["z0"] - p["z1"]) > _tol.LINEAR:
            return False
        return abs(p["z0"] - zmax_all) <= 2e-3 or abs(p["z0"] - zmin_all) <= 2e-3

    wall_prims = [p for p in prims if not is_end_radial(p)]
    if not wall_prims:
        wall_prims = list(prims)
    chains = _order_chains(wall_prims)
    if not chains:
        raise LatheError("Não foi possível ordenar as paredes do perfil.")

    def chain_avg_r(ch: list[dict[str, Any]]) -> float:
        pts = primitives_points(ch)
        if not pts:
            return 0.0
        return sum(p[0] for p in pts) / len(pts)

    def chain_span(ch: list[dict[str, Any]]) -> float:
        pts = primitives_points(ch)
        if not pts:
            return 0.0
        return max(p[1] for p in pts) - min(p[1] for p in pts)

    if inner:
        candidates = [ch for ch in chains if min(p[0] for p in primitives_points(ch) or [(0, 0)]) < max(p[0] for p in primitives_points(ch) or [(0, 0)]) - 1e-3 or len(chains) == 1]
        # entre as paredes, o furo é a de menor raio médio
        pools = [ch for ch in chains if min(q[0] for q in primitives_points(ch)) > _tol.LINEAR]
        if not pools:
            raise LatheError("O modelo não tem furo/parede interna axial para mandrilar.")
        chain = list(min(pools, key=chain_avg_r))
    else:
        chain = list(max(chains, key=lambda ch: (chain_avg_r(ch), chain_span(ch))))
    if len(chains) > 1 and not inner:
        warnings.append("Há mais de um contorno no perfil; foi usado o contorno externo principal.")
    # Ordena do topo (maior Z) para a placa (menor Z).
    pts0 = primitives_points(chain)
    if pts0 and pts0[0][1] < pts0[-1][1] - _tol.POINT:
        chain = [_reverse_prim(p) for p in reversed(chain)]
    # Remove trechos radiais ligados ao eixo nas pontas quando restarem.
    def is_axis_radial(p: dict[str, Any]) -> bool:
        if p["type"] != "line":
            return False
        return (p["r0"] <= _tol.LINEAR and abs(p["z0"] - p["z1"]) <= _tol.LINEAR) or (
            p["r1"] <= _tol.LINEAR and abs(p["z0"] - p["z1"]) <= _tol.LINEAR
        )
    while len(chain) > 1 and is_axis_radial(chain[0]):
        chain.pop(0)
    while len(chain) > 1 and is_axis_radial(chain[-1]):
        chain.pop()
    if not chain:
        raise LatheError("O perfil extraído está vazio.")
    chain, und_warn = remove_undercuts(chain)
    warnings.extend(und_warn)
    if not chain:
        raise LatheError("O perfil extraído ficou vazio após remover rebaixos não usináveis.")
    return chain, warnings


def apply_profile_extensions(prims: list[dict[str, Any]], start_ext: float, end_ext: float) -> list[dict[str, Any]]:
    """Estende tangencialmente início/fim do perfil (mm)."""
    out = [dict(p) for p in prims]
    if not out:
        return out
    if start_ext > _tol.EPS:
        p = out[0]
        if p["type"] == "line":
            dr, dz = p["r0"] - p["r1"], p["z0"] - p["z1"]
            L = math.hypot(dr, dz) or 1.0
            p["r0"] += dr / L * start_ext
            p["z0"] += dz / L * start_ext
        else:
            cr, cz = p["cr"], p["cz"]
            a = math.atan2(p["z0"] - cz, p["r0"] - cr)
            rad = p["radius"]
            ccw = bool(p.get("ccw", True))
            na = a - (start_ext / rad if ccw else -start_ext / rad)
            ext = {"type": "line", "r0": cr + rad * math.cos(na), "z0": cz + rad * math.sin(na),
                   "r1": p["r0"], "z1": p["z0"]}
            out.insert(0, ext)
    if end_ext > _tol.EPS:
        p = out[-1]
        if p["type"] == "line":
            dr, dz = p["r1"] - p["r0"], p["z1"] - p["z0"]
            L = math.hypot(dr, dz) or 1.0
            p["r1"] += dr / L * end_ext
            p["z1"] += dz / L * end_ext
        else:
            cr, cz = p["cr"], p["cz"]
            a = math.atan2(p["z1"] - cz, p["r1"] - cr)
            rad = p["radius"]
            ccw = bool(p.get("ccw", True))
            na = a + (end_ext / rad if ccw else -end_ext / rad)
            ext = {"type": "line", "r0": p["r1"], "z0": p["z1"],
                   "r1": cr + rad * math.cos(na), "z1": cz + rad * math.sin(na)}
            out.append(ext)
    return out


def offset_primitives(prims: list[dict[str, Any]], distance: float, internal: bool = False) -> list[dict[str, Any]]:
    """Desloca o perfil pela distância (raio de ponta ou sobremetal) na normal externa/interna.

    Para linhas usa a normal à esquerda do percurso (perfil do topo para a placa);
    para arcos ajusta o raio conforme o lado externo.
    """
    if abs(distance) <= 1e-12:
        return [dict(p) for p in prims]
    out: list[dict[str, Any]] = []
    sign = -1.0 if internal else 1.0
    for p in prims:
        q = dict(p)
        if p["type"] == "line":
            dr, dz = p["r1"] - p["r0"], p["z1"] - p["z0"]
            L = math.hypot(dr, dz)
            if L <= 1e-12:
                continue
            nr, nz = -dz / L * sign, dr / L * sign
            q["r0"] = p["r0"] + nr * distance
            q["z0"] = p["z0"] + nz * distance
            q["r1"] = p["r1"] + nr * distance
            q["z1"] = p["z1"] + nz * distance
        else:
            cr, cz, rad = p["cr"], p["cz"], p["radius"]
            p0dx, p0dz = p["r0"] - cr, p["z0"] - cz
            p1dx, p1dz = p["r1"] - cr, p["z1"] - cz
            # Tangente no início (sentido do percurso) e normal do lado do material.
            if p.get("ccw", True):
                tr, tz = -p0dz, p0dx
            else:
                tr, tz = p0dz, -p0dx
            L = math.hypot(tr, tz) or 1.0
            tr, tz = tr / L, tz / L
            if internal:
                mat_nr, mat_nz = -tz, tr  # esquerda
            else:
                mat_nr, mat_nz = tz, -tr  # direita
            # vetor do início do arco para o centro = -(início - centro)
            dot_center = -(p0dx * mat_nr + p0dz * mat_nz)
            new_rad = rad + (distance if dot_center >= 0.0 else -distance)
            if new_rad <= _tol.POINT:
                raise LatheError("O raio de ponta/sobremetal consumiu o arco do perfil.")
            scale = new_rad / rad
            q["radius"] = new_rad
            q["r0"] = cr + p0dx * scale
            q["z0"] = cz + p0dz * scale
            q["r1"] = cr + p1dx * scale
            q["z1"] = cz + p1dz * scale
        out.append(q)
    # Une cantos consecutivos de retas deslocadas por interseção (esquina viva),
    # evitando segmentos internos que invadiriam o perfil sobremetal.
    def _line_inter(a: dict[str, Any], b: dict[str, Any]):
        ar0, az0, ar1, az1 = a["r0"], a["z0"], a["r1"], a["z1"]
        br0, bz0, br1, bz1 = b["r0"], b["z0"], b["r1"], b["z1"]
        dax, daz = ar1 - ar0, az1 - az0
        dbx, dbz = br1 - br0, bz1 - bz0
        den = dax * dbz - daz * dbx
        if abs(den) <= 1e-12:
            return None
        t = ((br0 - ar0) * dbz - (bz0 - az0) * dbx) / den
        return (ar0 + dax * t, az0 + daz * t)
    for i in range(len(out) - 1):
        a, b = out[i], out[i + 1]
        if a["type"] == "line" and b["type"] == "line":
            inter = _line_inter(a, b)
            if inter is not None:
                # só faz miter se as retas se cruzam perto dos vértices
                if math.hypot(inter[0] - a["r1"], inter[1] - a["z1"]) <= 2.0 * abs(distance) + 1e-3:
                    a["r1"], a["z1"] = inter
                    b["r0"], b["z0"] = inter
    return out


def shift_primitives(prims: list[dict[str, Any]], dr: float, dz: float) -> list[dict[str, Any]]:
    out = []
    for p in prims:
        q = dict(p)
        q["r0"] = p["r0"] + dr
        q["z0"] = p["z0"] + dz
        q["r1"] = p["r1"] + dr
        q["z1"] = p["z1"] + dz
        if q["type"] == "arc":
            q["cr"] = p["cr"] + dr
            q["cz"] = p["cz"] + dz
        out.append(q)
    return out

def remove_undercuts(prims: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """Remove do percurso trechos de rebaixo (Z volta a subir ou raio mergulha e volta).

    v1 não usina rebaixos no perfil externo; remove as primitivas do trecho e avisa.
    """
    warnings: list[str] = []
    if not prims:
        return [], []
    # 1) primitivas que voltam em Z (z aumenta no sentido face -> placa)
    stage1: list[dict[str, Any]] = []
    removed_any = False
    for prim in prims:
        pts = primitives_points([prim], arc_step=0.2)
        rises = any(pts[i + 1][1] > pts[i][1] + 0.05 for i in range(len(pts) - 1))
        if rises:
            removed_any = True
            continue
        stage1.append(prim)
    # 2) rebaixo radial: raio mergulha abaixo do envelope e depois volta ao envelope
    if stage1:
        stage2: list[dict[str, Any]] = []
        max_r = -1e9
        dip_start: int | None = None
        remove_flags = [False] * len(stage1)
        samples_per = [primitives_points([prim], arc_step=0.25) for prim in stage1]
        for idx, pts in enumerate(samples_per):
            if not pts:
                continue
            for r, _z in pts:
                if dip_start is None:
                    if max_r > 1.0 and r < max_r - 0.25:
                        dip_start = idx
                    elif r > max_r:
                        max_r = r
                else:
                    if r >= max_r - 0.15:
                        for j in range(dip_start, idx + 1):
                            remove_flags[j] = True
                        dip_start = None
                        removed_any = True
                        max_r = max(max_r, r)
        # Se o mergulho nunca voltou ao envelope (degrau permanente), não é rebaixo.
        for idx, prim in enumerate(stage1):
            if not remove_flags[idx]:
                stage2.append(prim)
        stage1 = stage2
    if removed_any:
        warnings.append("Rebaixo detectado no perfil: trecho não usinado removido do percurso no v1.")
    if not stage1:
        return [], warnings
    return stage1, warnings


def _primitive_closest(prim: dict[str, Any], target: tuple[float, float]) -> tuple[float, float]:
    """Devolve (distância, parâmetro t 0..1) do ponto mais próximo da primitiva."""
    tr, tz = float(target[0]), float(target[1])
    if prim["type"] == "line":
        r0, z0, r1, z1 = float(prim["r0"]), float(prim["z0"]), float(prim["r1"]), float(prim["z1"])
        dr, dz = r1 - r0, z1 - z0
        L2 = dr * dr + dz * dz
        if L2 <= 1e-18:
            return math.hypot(tr - r0, tz - z0), 0.0
        t = max(0.0, min(1.0, ((tr - r0) * dr + (tz - z0) * dz) / L2))
        qr, qz = r0 + dr * t, z0 + dz * t
        return math.hypot(tr - qr, tz - qz), t
    cr, cz, rad = float(prim["cr"]), float(prim["cz"]), float(prim["radius"])
    r0, z0, r1, z1 = float(prim["r0"]), float(prim["z0"]), float(prim["r1"]), float(prim["z1"])
    a0 = math.atan2(z0 - cz, r0 - cr)
    a1 = math.atan2(z1 - cz, r1 - cr)
    ccw = bool(prim.get("ccw", True))
    if ccw:
        while a1 <= a0:
            a1 += 2.0 * math.pi
    else:
        while a1 >= a0:
            a1 -= 2.0 * math.pi
    at = math.atan2(tz - cz, tr - cr)
    # traz at para o intervalo [min(a0,a1), max]
    lo, hi = (a0, a1) if a0 <= a1 else (a1, a0)
    while at < lo:
        at += 2.0 * math.pi
    while at > hi:
        at -= 2.0 * math.pi
    if at < lo:
        # mais próximo de uma das pontas
        if abs(at - lo) <= abs(at - hi):
            at = lo
        else:
            at = hi
    t = (at - a0) / (a1 - a0) if abs(a1 - a0) > 1e-12 else 0.0
    t = max(0.0, min(1.0, t))
    qr, qz = cr + rad * math.cos(at), cz + rad * math.sin(at)
    return math.hypot(tr - qr, tz - qz), t


def _primitive_slice(prim: dict[str, Any], t0: float, t1: float) -> dict[str, Any] | None:
    """Extrai a subtrajetória da primitiva entre parâmetros t0 < t1."""
    t0 = max(0.0, min(1.0, float(t0)))
    t1 = max(0.0, min(1.0, float(t1)))
    if t1 - t0 <= _tol.POINT:
        return None
    if prim["type"] == "line":
        r0, z0, r1, z1 = float(prim["r0"]), float(prim["z0"]), float(prim["r1"]), float(prim["z1"])
        a = (r0 + (r1 - r0) * t0, z0 + (z1 - z0) * t0)
        b = (r0 + (r1 - r0) * t1, z0 + (z1 - z0) * t1)
        if math.hypot(b[0] - a[0], b[1] - a[1]) <= 1e-7:
            return None
        return {"type": "line", "r0": a[0], "z0": a[1], "r1": b[0], "z1": b[1]}
    cr, cz, rad = float(prim["cr"]), float(prim["cz"]), float(prim["radius"])
    r0, z0, r1, z1 = float(prim["r0"]), float(prim["z0"]), float(prim["r1"]), float(prim["z1"])
    a0 = math.atan2(z0 - cz, r0 - cr)
    a1 = math.atan2(z1 - cz, r1 - cr)
    ccw = bool(prim.get("ccw", True))
    if ccw:
        while a1 <= a0:
            a1 += 2.0 * math.pi
    else:
        while a1 >= a0:
            a1 -= 2.0 * math.pi
    aa = a0 + (a1 - a0) * t0
    ab = a0 + (a1 - a0) * t1
    p0 = (cr + rad * math.cos(aa), cz + rad * math.sin(aa))
    p1 = (cr + rad * math.cos(ab), cz + rad * math.sin(ab))
    if math.hypot(p1[0] - p0[0], p1[1] - p0[1]) <= 1e-7:
        return None
    return {"type": "arc", "r0": p0[0], "z0": p0[1], "r1": p1[0], "z1": p1[1],
            "cr": cr, "cz": cz, "radius": rad, "ccw": ccw}


def trim_primitives(prims: list[dict[str, Any]], start: tuple[float, float] | None,
                    end: tuple[float, float] | None) -> tuple[list[dict[str, Any]], list[str]]:
    """Recorta o perfil entre os pontos de início e fim escolhidos no modelo."""
    warnings: list[str] = []
    if not prims or (start is None and end is None):
        return [dict(p) for p in prims], warnings
    def find(target):
        best = None
        for i, prim in enumerate(prims):
            d, t = _primitive_closest(prim, target)
            if best is None or d < best[0]:
                best = (d, i, t)
        return best
    s_hit = find(start) if start is not None else (0.0, 0, 0.0)
    e_hit = find(end) if end is not None else (0.0, len(prims) - 1, 1.0)
    if s_hit is None or e_hit is None:
        return [dict(p) for p in prims], warnings
    ds, si, st = s_hit
    de, ei, et = e_hit
    if ds > 1.0 or de > 1.0:
        warnings.append("Ponto de início/fim escolhido ficou longe do perfil; usando o ponto mais próximo encontrado.")
    if si > ei or (si == ei and st > et):
        warnings.append("Início e fim do trecho estavam invertidos no perfil; foram ordenados no sentido face -> placa.")
        si, ei = ei, si
        st, et = et, st
    out: list[dict[str, Any]] = []
    if si == ei:
        piece = _primitive_slice(prims[si], st, et)
        if piece is not None:
            out.append(piece)
    else:
        first = _primitive_slice(prims[si], st, 1.0)
        if first is not None:
            out.append(first)
        for i in range(si + 1, ei):
            out.append(dict(prims[i]))
        last = _primitive_slice(prims[ei], 0.0, et)
        if last is not None:
            out.append(last)
    if not out:
        warnings.append("O trecho escolhido do perfil ficou vazio; usando o perfil inteiro.")
        return [dict(p) for p in prims], warnings
    return out, warnings

