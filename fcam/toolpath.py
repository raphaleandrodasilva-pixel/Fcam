"""Núcleo 2,5D — geração de trajetória para Contorno 2D.

Implementação inicial, própria, em cima do Part/OCCT do FreeCAD:
- resolve as arestas selecionadas em um contorno fechado;
- aplica offset de ferramenta + sobremetal radial;
- calcula passes por profundidade;
- gera entrada (mergulho ou rampa linear/zigzag/helicoidal), lead-in,
  corte no contorno, lead-out e retração;
- guarda os movimentos neutros em ToolpathJson e o estado na operação.

Os movimentos são neutros (rapid, plunge, ramp, lead_in, cut, lead_out,
retract); o pós-processador entra em uma fase posterior.
"""

from __future__ import annotations

import json
import math
from typing import Any

from . import operation_params as op
from . import operations


class ToolpathError(RuntimeError):
    """Falha de geração com mensagem para o usuário."""


# ---------------------------------------------------------------------------
# Contexto de alturas e coordenadas
# ---------------------------------------------------------------------------

def stock_context_for_setup(setup: Any) -> dict[str, float]:
    """Alturas, centro e origem global do WCS do setup.

    Chaves de altura no referencial do WCS: stock_top, stock_bottom, model_top,
    model_bottom. Extras:
    - center_x/center_y: coordenadas de modelo do centro XY do estoque (usadas
      para converter XY do modelo no referencial do WCS);
    - origin_x/origin_y/origin_z: posição global (do documento) do zero do WCS,
      usada para desenhar a prévia da trajetória junto do modelo 3D.
    """
    height = float(getattr(setup, "StockHeight", 20.0)) if setup is not None else 20.0
    mode = str(getattr(setup, "StockMode", "FixedBox") or "FixedBox") if setup is not None else "FixedBox"
    wcs = getattr(setup, "WCSOrigin", None) if setup is not None else None
    wcs_x = float(wcs.x) if wcs is not None else 0.0
    wcs_y = float(wcs.y) if wcs is not None else 0.0
    wcs_z = float(wcs.z) if wcs is not None else 0.0
    model = getattr(setup, "Model", None) if setup is not None else None
    shape = getattr(model, "Shape", None) if model is not None else None
    cx = cy = 0.0
    valid = False
    box = None
    if shape is not None:
        try:
            if not shape.isNull() and shape.BoundBox.XLength > 0.0:
                box = shape.BoundBox
                valid = True
        except Exception:
            valid = False
    if valid and box is not None:
        cx = (box.XMin + box.XMax) / 2.0
        cy = (box.YMin + box.YMax) / 2.0
        zmin, zmax = float(box.ZMin), float(box.ZMax)
        zlen = zmax - zmin
        if mode == "RelativeBox":
            top_offset = float(getattr(setup, "StockTopOffset", 0.0) or 0.0)
            stock_top_model = zmax + top_offset   # topo do estoque em coordenadas do modelo
        else:
            stock_top_model = (zmin + zmax) / 2.0 + height / 2.0
        model_top_stock = zmax - stock_top_model  # topo do modelo no referencial do estoque (topo=0)
    else:
        zlen = height
        stock_top_model = 0.0
        model_top_stock = 0.0
    origin_x = cx + wcs_x
    origin_y = cy + wcs_y
    origin_z = stock_top_model + wcs_z
    return {
        "stock_top": -wcs_z,
        "stock_bottom": -height - wcs_z,
        "model_top": model_top_stock - wcs_z,
        "model_bottom": model_top_stock - zlen - wcs_z,
        "center_x": origin_x,
        "center_y": origin_y,
        "origin_x": origin_x,
        "origin_y": origin_y,
        "origin_z": origin_z,
    }


# ---------------------------------------------------------------------------
# Geometria: arestas selecionadas -> contorno 2D fechado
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


def _ccw(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    return list(reversed(points)) if _signed_area(points) < 0.0 else list(points)


def _loop_from_wire(wire: Any, exciton_context: str = "contorno") -> list[tuple[float, float]]:
    try:
        if not wire.isClosed():
            raise ToolpathError(f"O {exciton_context} selecionado não é fechado.")
        points3 = wire.discretize(Deflection=0.05)
    except ToolpathError:
        raise
    except Exception as exc:
        raise ToolpathError(f"Não foi possível discretizar o {exciton_context} selecionado.") from exc
    points = _clean_loop([(float(p.x), float(p.y)) for p in points3])
    if len(points) < 3 or abs(_signed_area(points)) < 1e-6:
        raise ToolpathError(
            f"O {exciton_context} selecionado não tem área útil no plano XY (arestas verticais ou degeneradas)."
        )
    return _ccw(points)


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


def resolve_contour(doc: Any, refs: list[Any]) -> list[tuple[float, float]]:
    """Converte referências em um contorno XY fechado (anti-horário).

    Aceita:
    - uma Face (usa o contorno externo da face no plano XY; furos internos são ignorados);
    - um Sketch fechado (usa o maior laço fechado do sketch);
    - arestas Edge que formem um laço fechado.
    """
    try:
        import FreeCAD as App
        import Part
    except Exception as exc:  # pragma: no cover
        raise ToolpathError(f"FreeCAD Part indisponível: {exc}") from exc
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
            raise ToolpathError(
                f"A referência {obj_name}:{sub} não é uma aresta, face ou sketch."
            )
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
                    ordered = list(Part.__sortEdges__(edges))
                except Exception:
                    ordered = edges
                wires = [Part.Wire(ordered)]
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

    # arestas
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
            ordered = list(Part.__sortEdges__(edges))
        except Exception:
            ordered = list(edges)
        wire = Part.Wire(ordered) if len(ordered) > 1 else (ordered[0] if hasattr(ordered[0], "isClosed") and ordered[0].isClosed() else Part.Wire(ordered))
        if not wire.isClosed():
            raise ToolpathError("As arestas selecionadas não formam um contorno fechado. Selecione as arestas de um laço fechado.")
        return _loop_from_wire(wire, "contorno")
    except ToolpathError:
        raise
    except Exception as exc:
        raise ToolpathError(
            "Não foi possível montar um contorno fechado com as arestas selecionadas. "
            "Verifique se elas se conectam formando um laço."
        ) from exc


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
        result = wire.makeOffset2D(float(offset), 2)  # join = intersection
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
    # Se o offset para dentro fragmentar o contorno em vários laços, avisa.
    if offset < 0.0 and len(candidates) > 1:
        raise ToolpathError(
            "O offset interno dividiu o contorno em várias regiões; reduza a ferramenta/sobremetal ou selecione um contorno mais simples."
        )
    return _ccw(best)


# ---------------------------------------------------------------------------
# Utilidades de vetor/lead
# ---------------------------------------------------------------------------

def _unit(dx: float, dy: float) -> tuple[float, float]:
    length = math.hypot(dx, dy)
    if length < 1e-12:
        return (1.0, 0.0)
    return (dx / length, dy / length)


def _quad_bezier(p0: tuple[float, float], ctrl: tuple[float, float], p1: tuple[float, float], steps: int = 8) -> list[tuple[float, float]]:
    pts = []
    for i in range(steps + 1):
        t = i / steps
        x = (1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * ctrl[0] + t ** 2 * p1[0]
        y = (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * ctrl[1] + t ** 2 * p1[1]
        pts.append((x, y))
    return pts


def _lead_in_points(p0: tuple[float, float], p1: tuple[float, float], side: str,
                    lead_type: str, size: float) -> list[tuple[float, float]]:
    if lead_type == "none" or size <= 0.0:
        return [p0]
    tx, ty = _unit(p1[0] - p0[0], p1[1] - p0[1])
    # normal segura (para fora do material): direita para contorno externo, esquerda para interno
    right = (ty, -tx)
    sign = 1.0 if side == "outside" else -1.0
    nx, ny = right[0] * sign, right[1] * sign
    if lead_type == "perp":
        return [(p0[0] + nx * size, p0[1] + ny * size), p0]
    if lead_type == "line":
        start = (p0[0] + nx * size - tx * size * 0.35, p0[1] + ny * size - ty * size * 0.35)
        return [start, p0]
    # arco tangente aproximado por Bézier
    start = (p0[0] + nx * size * 0.85 - tx * size, p0[1] + ny * size * 0.85 - ty * size)
    ctrl = (p0[0] + nx * size * 0.35 - tx * size * 0.15, p0[1] + ny * size * 0.35 - ty * size * 0.15)
    return _quad_bezier(start, ctrl, p0, 8)


def _lead_out_points(p0: tuple[float, float], p_prev: tuple[float, float], side: str,
                     lead_type: str, size: float) -> list[tuple[float, float]]:
    if lead_type == "none" or size <= 0.0:
        return [p0]
    tx, ty = _unit(p0[0] - p_prev[0], p0[1] - p_prev[1])
    right = (ty, -tx)
    sign = 1.0 if side == "outside" else -1.0
    nx, ny = right[0] * sign, right[1] * sign
    if lead_type == "perp":
        return [p0, (p0[0] + nx * size, p0[1] + ny * size)]
    if lead_type == "line":
        end = (p0[0] + nx * size + tx * size * 0.35, p0[1] + ny * size + ty * size * 0.35)
        return [p0, end]
    end = (p0[0] + nx * size * 0.85 + tx * size, p0[1] + ny * size * 0.85 + ty * size)
    ctrl = (p0[0] + nx * size * 0.35 + tx * size * 0.15, p0[1] + ny * size * 0.35 + ty * size * 0.15)
    return _quad_bezier(p0, ctrl, end, 8)


def _ramp_entry_points(start_xy: tuple[float, float], tangent: tuple[float, float], z_from: float, z_to: float,
                       ramp_type: str, angle_deg: float, ramp_length: float, helix_d: float) -> list[tuple[float, float, float]]:
    """Pontos 3D da entrada (inclui o ponto inicial em z_from e termina em start_xy, z_to)."""
    sx, sy = start_xy
    tx, ty = tangent
    nx, ny = -ty, tx
    drop = z_from - z_to
    if ramp_type == "none" or drop <= 1e-9:
        return [(sx, sy, z_from), (sx, sy, z_to)]
    if ramp_type in ("linear", "zigzag"):
        ang = math.radians(max(0.2, min(45.0, angle_deg)))
        length = drop / math.tan(ang)
        length = max(1.0, min(length, 150.0))
        if ramp_type == "linear":
            return [(sx - tx * length, sy - ty * length, z_from), (sx, sy, z_to)]
        amp = max(0.5, length * 0.18)
        mid = (sx - tx * length * 0.5 + nx * amp, sy - ty * length * 0.5 + ny * amp, (z_from + z_to) / 2.0)
        return [(sx - tx * length, sy - ty * length, z_from), mid, (sx, sy, z_to)]
    # helicoidal: círculo tangente ao ponto de entrada, descendo de z_from até z_to
    r = max(0.2, helix_d / 2.0)
    cx, cy = sx - tx * r, sy - ty * r
    turns = max(1.0, min(6.0, drop / max(0.5, ramp_length / 3.0)))
    steps = max(12, int(round(turns * 28)))
    pts: list[tuple[float, float, float]] = []
    for i in range(steps + 1):
        a = 2.0 * math.pi * turns * i / steps
        # começa em start_xy (ângulo 0 => +t) e termina no mesmo XY em z_to
        x = cx + r * (math.cos(a) * tx + math.sin(a) * nx)
        y = cy + r * (math.cos(a) * ty + math.sin(a) * ny)
        z = z_from + (z_to - z_from) * i / steps
        pts.append((x, y, z))
    return pts


# ---------------------------------------------------------------------------
# Geração
# ---------------------------------------------------------------------------

def generate_contour_toolpath(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    """Gera os movimentos neutros do Contorno 2D para a operação."""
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
    geometry = operation.Proxy.get_geometry(operation)
    contour = geometry.get("contour") if isinstance(geometry, dict) else None
    refs = (contour or {}).get("refs") if isinstance(contour, dict) else None
    if not refs:
        raise ToolpathError(
            "Nenhum contorno selecionado. Na aba Geometria, clique em “Selecionar no modelo” e escolha as arestas do contorno."
        )
    kind = str(getattr(operation, "Kind", ""))
    if kind != "contour_2d" and kind != operations.DEFAULT_OPERATION_KIND:
        raise ToolpathError(
            f"A geração de trajetória para “{operations.op_type_label(kind)}” ainda não foi implementada. "
            "Disponível nesta etapa: Contorno 2D."
        )

    model_points = resolve_contour(doc, refs)
    cx, cy = float(ctx.get("center_x", 0.0)), float(ctx.get("center_y", 0.0))
    wkt_points = [(x - cx, y - cy) for x, y in model_points]
    side = str(params["geometry"].get("side", "outside"))
    tool_radius = float(tool.get("diameter", 0.0)) / 2.0
    stock_radial = float(params["passes"].get("stock_to_leave_radial", 0.0))
    if side == "outside":
        offset = tool_radius + stock_radial
    elif side == "inside":
        offset = -(tool_radius + stock_radial)
    else:
        offset = 0.0
    path = offset_contour(wkt_points, offset)

    heights = op.resolved_heights(params, ctx, setup)
    clearance, retract = heights["clearance"], heights["retract"]
    top, bottom = heights["top"], heights["bottom"]
    total_depth = top - bottom
    if total_depth <= 1e-9:
        raise ToolpathError("A altura do topo precisa ficar acima da altura do fundo.")
    passes_cfg = params["passes"]
    if passes_cfg.get("multiple_depths", True):
        max_step = float(passes_cfg.get("max_stepdown", 0.0))
        if max_step <= 1e-9:
            raise ToolpathError("A profundidade máxima por passe precisa ser maior que zero.")
        count = max(1, int(math.ceil(total_depth / max_step - 1e-9)))
        levels = [top - total_depth * (i + 1) / count for i in range(count)]
    else:
        levels = [bottom]

    linking = params["linking"]
    lead_in_type = str(linking.get("lead_in_type", "none"))
    lead_in_size = float(linking.get("lead_in_size", 0.0))
    lead_out_type = str(linking.get("lead_out_type", "none"))
    lead_out_size = float(linking.get("lead_out_size", 0.0))
    overlap = float(linking.get("overlap", 0.0))
    ramp_type = str(linking.get("ramp_type", "none"))
    ramp_angle = float(linking.get("ramp_angle", 3.0))
    ramp_length = float(linking.get("ramp_length", 5.0))
    helix_d = float(linking.get("helix_diameter", 6.0))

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
    if entry_target is not None:
        # Recomeça o contorno no vértice mais próximo do ponto de entrada escolhido.
        start_index = min(
            range(len(path)),
            key=lambda i: (path[i][0] - entry_target[0]) ** 2 + (path[i][1] - entry_target[1]) ** 2,
        )
        if start_index:
            path = path[start_index:] + path[:start_index]
    n = len(path)
    p0, p1, p_prev = path[0], path[1], path[-1]
    lead_in_override = False
    if entry_target is not None and math.hypot(entry_target[0] - p0[0], entry_target[1] - p0[1]) > 1e-6:
        lead_in = [entry_target, p0]
        lead_in_override = True
    else:
        lead_in = _lead_in_points(p0, p1, side, lead_in_type, lead_in_size)
    if exit_target is not None and math.hypot(exit_target[0] - p0[0], exit_target[1] - p0[1]) > 1e-6:
        lead_out = [p0, exit_target]
        exit_point_override = True
    else:
        lead_out = _lead_out_points(p0, p_prev, side, lead_out_type, lead_out_size)
        exit_point_override = False
    # entry point = início do lead-in (ou o próprio início do contorno)
    start_xy = lead_in[0]
    if math.hypot(p0[0] - start_xy[0], p0[1] - start_xy[1]) > 1e-6:
        tangent = _unit(p0[0] - start_xy[0], p0[1] - start_xy[1])
    else:
        tangent = _unit(p1[0] - p0[0], p1[1] - p0[1])
    # Se o lead-in tem tamanho, a rampa/mergulho acontece na origem do lead-in;
    # a tangente da rampa é a direção do primeiro segmento do lead-in (ou do contorno).
    # Para a rampa, usa a direção oposta ao avanço para vir de trás do ponto de entrada.

    def mv(type_: str, x: float, y: float, z: float) -> dict[str, Any]:
        return {"type": type_, "x": round(float(x), 4), "y": round(float(y), 4), "z": round(float(z), 4)}

    moves: list[dict[str, Any]] = []
    start_pt = start_xy
    # Posição inicial: acima do ponto de entrada, no plano de clearance.
    moves.append(mv("rapid", start_pt[0], start_pt[1], clearance))
    z_prev = top
    cut_length = 0.0
    lead_overlap_pts: list[tuple[float, float]] = []

    for level_index, z in enumerate(levels):
        # desce do plano de clearance/retração até a origem da rampa
        if level_index == 0:
            moves.append(mv("rapid", start_pt[0], start_pt[1], z_prev))
        # rampa/mergulho: do nível anterior (ou topo) até o nível atual
        if ramp_type == "none":
            moves.append(mv("plunge", start_pt[0], start_pt[1], z))
        else:
            ramp_pts = _ramp_entry_points(start_pt, tangent, z_prev, z, ramp_type, ramp_angle, ramp_length, helix_d)
            if level_index > 0:
                # já estamos em retract acima do último ponto; vai em rápido até o início da rampa
                rx, ry, rz = ramp_pts[0]
                moves.append(mv("rapid", rx, ry, retract))
                moves.append(mv("rapid", rx, ry, rz))
            for k in range(1, len(ramp_pts)):
                px, py, pz = ramp_pts[k]
                moves.append(mv("ramp", px, py, pz))
                cut_length += math.hypot(px - ramp_pts[k - 1][0], py - ramp_pts[k - 1][1])
        # lead-in até o ponto inicial do contorno (ou do ponto de entrada escolhido)
        if lead_in_override or (lead_in_type != "none" and lead_in_size > 0.0):
            prev = lead_in[0]
            for k in range(1, len(lead_in)):
                qx, qy = lead_in[k]
                moves.append(mv("lead_in", qx, qy, z))
                cut_length += math.hypot(qx - prev[0], qy - prev[1])
                prev = (qx, qy)
        # corte no contorno (uma volta fechada); se houver sobreposição, continua um pouco além do início
        prev = path[0]
        for k in range(1, n + 1):
            qx, qy = path[k % n]
            moves.append(mv("cut", qx, qy, z))
            cut_length += math.hypot(qx - prev[0], qy - prev[1])
            prev = (qx, qy)
        if overlap > 0.0:
            # avança mais alguns pontos ao longo do contorno para sobrepor o início
            travelled = 0.0
            idx = 1
            while travelled < overlap and idx <= n:
                qx, qy = path[idx % n]
                moves.append(mv("cut", qx, qy, z))
                seg = math.hypot(qx - prev[0], qy - prev[1])
                cut_length += seg
                travelled += seg
                prev = (qx, qy)
                idx += 1
        # lead-out a partir do último ponto (que coincide com o início do contorno)
        end_xy = (prev[0], prev[1])
        if exit_point_override or (lead_out_type != "none" and lead_out_size > 0.0 and not exit_point_override):
            if not exit_point_override:
                lead_out = _lead_out_points(path[0], path[-1], side, lead_out_type, lead_out_size)
            for k in range(1, len(lead_out)):
                qx, qy = lead_out[k]
                moves.append(mv("lead_out", qx, qy, z))
                cut_length += math.hypot(qx - prev[0], qy - prev[1])
                prev = (qx, qy)
            end_xy = prev
        # retrai para o plano de retração
        moves.append(mv("retract", end_xy[0], end_xy[1], retract))
        if level_index + 1 < len(levels):
            # próximo nível começa com rápido em XY (no plano de retração) até o ponto de entrada
            moves.append(mv("rapid", start_pt[0], start_pt[1], retract))
        z_prev = z

    # retrai para clearance no final
    last = moves[-1]
    moves.append(mv("rapid", last["x"], last["y"], clearance))

    summary = op.computed_summary(params, tool, ctx, setup=setup)
    warnings = list(summary.get("warnings", []))
    if ramp_type == "helix" and helix_d > float(tool.get("diameter", 0.0)) + 1e-9:
        warnings.append(
            "O diâmetro da hélice é maior que o diâmetro da ferramenta; a entrada pode cortar além da trajetória."
        )
    return {
        "kind": kind,
        "moves": moves,
        "warnings": warnings,
        "levels": [round(float(z), 4) for z in levels],
        "passes": len(levels),
        "cut_length": round(cut_length, 3),
        "contour_points": n,
        "offset": round(offset, 4),
        # Zero do WCS em coordenadas globais do documento: prévia = movimento + origem.
        "origin": [
            round(float(ctx.get("origin_x", 0.0)), 4),
            round(float(ctx.get("origin_y", 0.0)), 4),
            round(float(ctx.get("origin_z", 0.0)), 4),
        ],
    }


def detect_holes(doc: Any, refs: list[Any]) -> list[dict[str, Any]]:
    """Detecta furos a partir de faces (laços internos) ou arestas circulares.

    Cada furo: x, y, diâmetro, top_z (Z global do centro da face/aresta),
    referência e rótulo. Deduplica por centro + diâmetro.
    """
    try:
        import FreeCAD as App
        import Part
    except Exception as exc:  # pragma: no cover
        raise ToolpathError(f"FreeCAD Part indisponível: {exc}") from exc
    holes: list[dict[str, Any]] = []
    seen: set[tuple[float, float, float]] = set()

    def add_hole(cx: float, cy: float, z: float, radius: float, ref: list[str], label: str) -> None:
        if radius <= 1e-6:
            return
        key = (round(cx, 3), round(cy, 3), round(radius * 2.0, 3))
        if key in seen:
            return
        seen.add(key)
        holes.append({
            "x": round(float(cx), 4),
            "y": round(float(cy), 4),
            "diameter": round(float(radius) * 2.0, 4),
            "top_z": round(float(z), 4),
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
        if sub.startswith("Face"):
            try:
                face = shape.getElement(sub)
            except Exception:
                continue
            wires = list(getattr(face, "Wires", []) or [])
            inner_wires = wires[1:] if len(wires) > 1 else []
            z_face = None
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
                    if curve is None:
                        continue
                    try:
                        center = curve.Center
                        radius = float(curve.Radius)
                    except Exception:
                        continue
                    add_hole(center.x, center.y, z_face, radius, [obj_name, sub], f"{label_base} · {sub}")
                    break
        elif sub.startswith("Edge"):
            try:
                edge = shape.getElement(sub)
                curve = getattr(edge, "Curve", None)
                center = curve.Center
                radius = float(curve.Radius)
                add_hole(center.x, center.y, float(center.z), radius, [obj_name, sub], f"{label_base} · {sub}")
            except Exception:
                continue
    holes.sort(key=lambda h: (round(float(h["diameter"]), 3), float(h["x"]), float(h["y"])))
    return holes


def generate_drill_toolpath(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    """Geração de furação: um furo por centro detectado, dentro do filtro de Ø."""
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
    geometry = operation.Proxy.get_geometry(operation)
    source = geometry.get("holes_source") if isinstance(geometry, dict) else None
    refs = (source or {}).get("refs") if isinstance(source, dict) else None
    if not refs:
        raise ToolpathError(
            "Nenhuma geometria de furação selecionada. Na aba Geometria, clique em “Selecionar no modelo” "
            "e escolha faces com furos ou arestas circulares."
        )
    holes = geometry.get("holes") if isinstance(geometry, dict) else None
    if not isinstance(holes, list) or not holes:
        # Recalcula se o projeto abriu sem a lista salva.
        holes = detect_holes(doc, refs)
    try:
        d_min = float(geometry.get("diameter_min", 0.0) or 0.0)
        d_max = float(geometry.get("diameter_max", 1000.0) or 1000.0)
    except (TypeError, ValueError):
        d_min, d_max = 0.0, 1000.0
    if d_max < d_min:
        d_min, d_max = d_max, d_min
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
    heights = op.resolved_heights(params, ctx, setup)
    clearance, retract = heights["clearance"], heights["retract"]
    top, bottom = heights["top"], heights["bottom"]
    depth = top - bottom
    if depth <= 1e-9:
        raise ToolpathError("A altura do topo precisa ficar acima da altura do fundo.")
    origin_x, origin_y, origin_z = (float(ctx.get(k, 0.0)) for k in ("origin_x", "origin_y", "origin_z"))

    def mv(type_: str, x: float, y: float, z: float) -> dict[str, Any]:
        return {"type": type_, "x": round(float(x), 4), "y": round(float(y), 4), "z": round(float(z), 4)}

    linking = params["linking"]

    def _point_xy(which: str) -> tuple[float, float] | None:
        cfg = linking.get(which) if isinstance(linking.get(which), dict) else {}
        if cfg.get("mode") not in ("absolute", "point"):
            return None
        try:
            return float(cfg.get("x", 0.0)), float(cfg.get("y", 0.0))
        except (TypeError, ValueError):
            return None

    entry_xy = _point_xy("entry")
    exit_xy = _point_xy("exit")
    moves: list[dict[str, Any]] = []
    cut_length = 0.0
    if entry_xy is not None:
        moves.append(mv("rapid", entry_xy[0], entry_xy[1], clearance))
    for wx, wy, diameter, hole in selected:
        xw, yw = wx - origin_x, wy - origin_y
        moves.append(mv("rapid", xw, yw, clearance))
        moves.append(mv("rapid", xw, yw, retract))
        moves.append(mv("plunge", xw, yw, top))
        moves.append(mv("plunge", xw, yw, bottom))
        cut_length += depth
        moves.append(mv("retract", xw, yw, retract))
    last = moves[-1]
    if exit_xy is not None:
        moves.append(mv("rapid", last["x"], last["y"], clearance))
        moves.append(mv("rapid", exit_xy[0], exit_xy[1], clearance))
    else:
        moves.append(mv("rapid", last["x"], last["y"], clearance))
    summary = op.computed_summary(params, tool, ctx, setup=setup)
    warnings = list(summary.get("warnings", []))
    return {
        "kind": "mill_drill",
        "moves": moves,
        "warnings": warnings,
        "levels": [round(float(bottom), 4)],
        "passes": 1,
        "holes": len(selected),
        "cut_length": round(cut_length, 3),
        "origin": [round(origin_x, 4), round(origin_y, 4), round(origin_z, 4)],
        "hole_list": [
            {"x": round(wx, 4), "y": round(wy, 4), "diameter": round(d, 4)} for wx, wy, d, _h in selected
        ],
    }


def generate_operation(operation: Any) -> dict[str, Any]:
    """Gera e grava a trajetória na operação; nunca levanta exceção."""
    doc = operation.Document
    try:
        kind = str(getattr(operation, "Kind", ""))
        if kind == "mill_contour_2d":
            result = generate_contour_toolpath(operation, doc)
        elif kind == "mill_drill":
            result = generate_drill_toolpath(operation, doc)
        else:
            raise ToolpathError(
                f"A geração de trajetória para “{operations.op_type_label(kind)}” ainda não foi implementada. "
                "Disponíveis nesta etapa: Contorno 2D e Furação."
            )
        operation.ToolpathJson = json.dumps(result, ensure_ascii=False)
        operation.Status = "Gerada"
        if kind == "mill_drill":
            msg = f"{result['holes']} furo(s), {len(result['moves'])} movimentos, {result['cut_length']:.1f} mm de furação"
        else:
            msg = f"{result['passes']} passe(s), {len(result['moves'])} movimentos, {result['cut_length']:.1f} mm de corte"
        if result["warnings"]:
            msg += " — aviso: " + result["warnings"][0]
        operation.StatusMessage = msg
        doc.recompute()
        return {"ok": True, **result}
    except ToolpathError as exc:
        operation.ToolpathJson = "[]"
        operation.Status = "Erro"
        operation.StatusMessage = str(exc)
        doc.recompute()
        return {"ok": False, "error": str(exc)}
    except Exception as exc:  # erro inesperado também vira estado da operação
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
