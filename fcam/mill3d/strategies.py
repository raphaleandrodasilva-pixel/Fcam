"""Estratégias 3D adicionais (Espiral, Radial, Rampa, Projeção, Cavidade 3D,
Aço e raso) em implementação própria sobre a malha/drop-cutter do FCam."""

from __future__ import annotations

from .. import tolerances as _tol

import copy
import math
from typing import Any

from .. import operation_params as op
from .. import toolpath as tpv
from ..toolpath import ToolpathError
from .. import coords as coord
from . import base, toolpath as tp, workspace as ws


class _Proxy:
    def __init__(self, params: dict[str, Any], geometry: dict[str, Any]):
        self._params = params
        self._geometry = geometry

    def get_parameters(self, _op: Any = None) -> dict[str, Any]:
        return copy.deepcopy(self._params)

    def get_geometry(self, _op: Any = None) -> dict[str, Any]:
        return copy.deepcopy(self._geometry)


class _OpProxy:
    def __init__(self, operation: Any, kind: str, params: dict[str, Any], geometry: dict[str, Any]):
        self.Document = operation.Document
        self.Setup = getattr(operation, "Setup", None)
        self.Tool = getattr(operation, "Tool", None)
        self.Label = getattr(operation, "Label", "Operação")
        self.Kind = kind
        self.Proxy = _Proxy(params, geometry)


def _slope_deg(mesh: base.Mesh, x: float, y: float) -> float | None:
    for tri in mesh.triangles:
        a, b, c = tri
        if base._point_in_tri_xy(x, y, a, b, c, eps=_tol.POINT):
            ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
            vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
            nx = uy * vz - uz * vy
            ny = uz * vx - ux * vz
            nz = ux * vy - uy * vx
            nl = math.sqrt(nx * nx + ny * ny + nz * nz)
            if nl <= 1e-12:
                return 0.0
            return math.degrees(math.acos(min(1.0, abs(nz) / nl)))
    return None


def _surface_z(mesh: base.Mesh, cutter: base.Cutter, x: float, y: float, stock_s: float,
               z_top: float, z_bottom: float) -> float | None:
    if not ws.surface_hit(mesh, x, y, cutter.radius):
        return None
    z = base.effective_to_real(base.drop_cutter(mesh, cutter, x, y), stock_s)
    z = max(z_bottom, min(z_top, z))
    return float(z)


def _emit_paths(paths: list[list[tuple[float, float, float]]], *, clearance: float, retract: float,
                feed_z: float) -> tuple[list[dict[str, Any]], float, int]:
    moves: list[dict[str, Any]] = []
    cut_length = 0.0
    count = 0
    for path in paths:
        if len(path) < 2:
            continue
        sx, sy, sz = path[0]
        tpv._add_rapid(moves, sx, sy, clearance)
        tpv._add_rapid(moves, sx, sy, retract)
        if retract > feed_z + _tol.EPS:
            tpv._add_move(moves, "plunge", sx, sy, feed_z)
        if max(feed_z, retract) > sz + _tol.EPS:
            tpv._add_move(moves, "plunge", sx, sy, sz)
        prev = path[0]
        for q in path[1:]:
            if math.dist(prev, q) <= 1e-7:
                prev = q
                continue
            tpv._add_move(moves, "cut", q[0], q[1], q[2])
            cut_length += math.dist(prev, q)
            prev = q
        tpv._add_move(moves, "retract", prev[0], prev[1], retract)
        count += 1
    if moves:
        last = moves[-1]
        tpv._add_rapid(moves, last["x"], last["y"], clearance)
    return moves, cut_length, count


def _collect_line_paths(regions: list[dict[str, Any]], mesh: base.Mesh, cutter: base.Cutter,
                        stock_s: float, z_top: float, z_bottom: float, *,
                        sample: float, steep_angle: float | None = None,
                        shallow: bool = True) -> list[list[tuple[float, float, float]]]:
    """Gera caminhos em linhas paralelas (ou só a parte rasa) dentro das regiões."""
    xmin, xmax, ymin, ymax = ws.regions_bounds(regions)
    stepover = max(0.1, sample)
    ys = []
    y = ymin
    while y <= ymax + _tol.EPS:
        ys.append(y)
        y += stepover
    paths: list[list[tuple[float, float, float]]] = []
    for iy, yy in enumerate(ys):
        row: list[tuple[float, float, float]] = []
        forward = iy % 2 == 0
        xs = []
        x = xmin
        while x <= xmax + _tol.EPS:
            xs.append(x)
            x += sample
        if not forward:
            xs.reverse()
        for xx in xs:
            if not ws.point_in_regions(xx, yy, regions):
                if len(row) >= 2:
                    paths.append(row)
                row = []
                continue
            if steep_angle is not None:
                sl = _slope_deg(mesh, xx, yy)
                if sl is None or (sl < steep_angle) != shallow:
                    if len(row) >= 2:
                        paths.append(row)
                    row = []
                    continue
            z = _surface_z(mesh, cutter, xx, yy, stock_s, z_top, z_bottom)
            if z is None:
                if len(row) >= 2:
                    paths.append(row)
                row = []
                continue
            row.append((xx, yy, z))
        if len(row) >= 2:
            paths.append(row)
    return paths


def _base_setup(operation: Any, doc: Any | None):
    doc, setup, tool, params, ctx, heights, mesh, origin = ws.prepare(operation, doc)
    passes_cfg = params.get("passes", {})
    stock_s = max(0.0, float(passes_cfg.get("stock_3d", 0.0) or 0.0))
    cutter = base.cutter_from_tool(tool, stock_s)
    tool_radius = float(tool.get("diameter", 0.0)) / 2.0
    stepover = float(passes_cfg.get("stepover", 0.0) or 0.0)
    if stepover <= 0.0:
        stepover = max(0.2, tool_radius * 0.5)
    if stepover > 2.0 * tool_radius + _tol.POINT:
        raise ToolpathError("O passo lateral 3D não pode ser maior que o diâmetro da ferramenta.")
    tolerance = max(0.02, float(passes_cfg.get("tolerance", 0.05) or 0.05))
    sample = max(0.1, min(stepover, tolerance * 5.0))
    regions = ws.boundary_regions(operation, setup, ctx, params, tool_radius, doc)
    return {
        "doc": doc, "setup": setup, "tool": tool, "params": params, "ctx": ctx,
        "heights": heights, "mesh": mesh, "origin": origin, "passes": passes_cfg,
        "stock_s": stock_s, "cutter": cutter, "stepover": stepover, "sample": sample,
        "regions": regions, "clearance": float(heights["clearance"]),
        "retract": float(heights["retract"]), "feed": float(heights["feed"]),
        "top": float(heights["top"]), "bottom": float(heights["bottom"]),
    }


def _result(operation: Any, kind: str, st: dict[str, Any], moves: list[dict[str, Any]],
            cut_length: float, passes: int, warnings: list[str] | None = None,
            **extra: Any) -> dict[str, Any]:
    summary = op.computed_summary(st["params"], st["tool"], st["ctx"], setup=st["setup"])
    out = {
        "kind": kind, "moves": moves,
        "warnings": list(summary.get("warnings", [])) + list(warnings or []),
        "levels": [], "passes": max(1, int(passes)),
        "cut_length": round(float(cut_length), 3),
        "origin": [round(float(v), 4) for v in st["origin"]],
    }
    out.update(extra)
    return out


def generate_spiral_toolpath(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    st = _base_setup(operation, doc)
    xmin, xmax, ymin, ymax = ws.regions_bounds(st["regions"])
    cx, cy = (xmin + xmax) / 2.0, (ymin + ymax) / 2.0
    maxr = max(math.hypot(x - cx, y - cy) for x in (xmin, xmax) for y in (ymin, ymax))
    step = st["stepover"]
    sample = max(0.1, min(step * 0.25, st["sample"]))
    paths: list[list[tuple[float, float, float]]] = []
    row: list[tuple[float, float, float]] = []
    r = 0.0
    theta = 0.0
    # Arquimedes: r = step * theta / (2*pi); uma volta = um passo lateral.
    while r <= maxr + step:
        rr = max(0.0, step * theta / (2.0 * math.pi))
        if rr > maxr + step:
            break
        x = cx + rr * math.cos(theta)
        y = cy + rr * math.sin(theta)
        if ws.point_in_regions(x, y, st["regions"]):
            z = _surface_z(st["mesh"], st["cutter"], x, y, st["stock_s"], st["top"], st["bottom"])
            if z is not None:
                row.append((x, y, z))
            elif len(row) >= 2:
                paths.append(row); row = []
        elif len(row) >= 2:
            paths.append(row); row = []
        theta += max(0.01, sample / max(0.5, rr + step * 0.5))
        r = step * theta / (2.0 * math.pi)
    if len(row) >= 2:
        paths.append(row)
    if not paths:
        raise ToolpathError("Nenhum ponto de Espiral 3D caiu sobre a região/modelo.")
    moves, cut_len, count = _emit_paths(paths, clearance=st["clearance"], retract=st["retract"], feed_z=st["feed"])
    return _result(operation, "mill_3d_spiral", st, moves, cut_len, count,
                   spiral_stepover=round(step, 4))


def generate_radial_toolpath(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    st = _base_setup(operation, doc)
    xmin, xmax, ymin, ymax = ws.regions_bounds(st["regions"])
    cx, cy = (xmin + xmax) / 2.0, (ymin + ymax) / 2.0
    maxr = max(math.hypot(x - cx, y - cy) for x in (xmin, xmax) for y in (ymin, ymax))
    step = st["stepover"]
    if step <= _tol.EPS:
        raise ToolpathError("O passo radial precisa ser maior que zero.")
    n_ang = max(4, int(math.ceil(360.0 / max(5.0, math.degrees(step / max(maxr, _tol.POINT))))))
    sample = max(0.1, min(step, st["sample"]))
    paths: list[list[tuple[float, float, float]]] = []
    for ia in range(n_ang):
        ang = 2.0 * math.pi * ia / n_ang
        ux, uy = math.cos(ang), math.sin(ang)
        row: list[tuple[float, float, float]] = []
        d = 0.0
        while d <= maxr + _tol.EPS:
            x, y = cx + ux * d, cy + uy * d
            if ws.point_in_regions(x, y, st["regions"]):
                z = _surface_z(st["mesh"], st["cutter"], x, y, st["stock_s"], st["top"], st["bottom"])
                if z is not None:
                    row.append((x, y, z))
                elif len(row) >= 2:
                    paths.append(row); row = []
            elif len(row) >= 2:
                paths.append(row); row = []
            d += sample
        if len(row) >= 2:
            paths.append(row)
    if not paths:
        raise ToolpathError("Nenhum ponto do Radial 3D caiu sobre a região/modelo.")
    moves, cut_len, count = _emit_paths(paths, clearance=st["clearance"], retract=st["retract"], feed_z=st["feed"])
    return _result(operation, "mill_3d_radial", st, moves, cut_len, count, radial_spokes=n_ang)


def generate_steep_shallow_toolpath(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    st = _base_setup(operation, doc)
    angle = max(0.0, min(89.0, float(st["passes"].get("steep_angle", 45.0) or 45.0)))
    # Parte rasa: linhas paralelas só nas faces com inclinação < ângulo.
    shallow_paths = _collect_parallel_rows(
        st["regions"], st["mesh"], st["cutter"], st["stock_s"], st["top"], st["bottom"],
        stepover=st["stepover"], sample=st["sample"], steep_angle=angle, shallow=True,
    )
    moves_s, cut_s, cnt_s = _emit_paths(shallow_paths, clearance=st["clearance"],
                                        retract=st["retract"], feed_z=st["feed"])
    # Parte íngreme: reutiliza o gerador de contorno 3D (waterline) com faixa [ângulo, 90].
    params_w = copy.deepcopy(st["params"])
    params_w["passes"]["waterline_min_slope"] = angle
    params_w["passes"]["waterline_max_slope"] = 90.0
    proxy = _OpProxy(operation, "mill_3d_waterline", params_w, operation.Proxy.get_geometry(operation))
    try:
        steep_res = tp.generate_waterline_toolpath(proxy, st["doc"])
    except ToolpathError as exc:
        steep_res = {"moves": [], "cut_length": 0.0, "warnings": [f"Contorno 3D (íngreme) sem laços: {exc}"]}
    steep_moves = list(steep_res.get("moves") or [])
    moves = list(moves_s)
    if steep_moves:
        if moves:
            tpv._add_rapid(moves, moves[-1]["x"], moves[-1]["y"], st["clearance"])
        moves.extend(steep_moves)
    if not moves:
        raise ToolpathError("Aço e raso não gerou movimentos para o modelo.")
    warnings = list(steep_res.get("warnings", []) or [])
    return _result(operation, "mill_3d_steep_shallow", st, moves,
                   cut_s + float(steep_res.get("cut_length", 0.0) or 0.0),
                   max(1, cnt_s + len([m for m in steep_moves if m.get("type") == "cut"])),
                   warnings, steep_angle=angle)


def _collect_parallel_rows(regions, mesh, cutter, stock_s, z_top, z_bottom, *,
                           stepover: float, sample: float, steep_angle: float | None = None,
                           shallow: bool = True):
    xmin, xmax, ymin, ymax = ws.regions_bounds(regions)
    ys = []
    y = ymin
    while y <= ymax + _tol.EPS:
        ys.append(y); y += max(0.1, stepover)
    paths: list[list[tuple[float, float, float]]] = []
    for iy, yy in enumerate(ys):
        row: list[tuple[float, float, float]] = []
        xs = []
        x = xmin
        while x <= xmax + _tol.EPS:
            xs.append(x); x += max(0.1, sample)
        if iy % 2 == 1:
            xs.reverse()
        for xx in xs:
            if not ws.point_in_regions(xx, yy, regions):
                if len(row) >= 2:
                    paths.append(row)
                row = []
                continue
            if steep_angle is not None:
                sl = _slope_deg(mesh, xx, yy)
                if sl is None or (sl < steep_angle) != shallow:
                    if len(row) >= 2:
                        paths.append(row)
                    row = []
                    continue
            z = _surface_z(mesh, cutter, xx, yy, stock_s, z_top, z_bottom)
            if z is None:
                if len(row) >= 2:
                    paths.append(row)
                row = []
                continue
            row.append((xx, yy, z))
        if len(row) >= 2:
            paths.append(row)
    return paths


def generate_ramp_toolpath(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    # Rampa: passes contínuos em linhas inclinadas sobre a superfície (paralelo próprio).
    res = tp.generate_parallel_toolpath(operation, doc)
    res = dict(res)
    res["kind"] = "mill_3d_ramp"
    return res


def generate_project_toolpath(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    st = _base_setup(operation, doc)
    geom = operation.Proxy.get_geometry(operation)
    contour = geom.get("contour") if isinstance(geom, dict) else None
    refs = contour.get("refs") if isinstance(contour, dict) else None
    if not refs:
        raise ToolpathError("Projeção 3D: selecione arestas, cadeias ou sketch da curva na aba Geometria.")
    chains = tpv.resolve_chains(st["doc"], refs, origin_z=float(st["ctx"].get("origin_z", 0.0)),
                                expand=not tpv.is_open_chain(contour))
    sample = max(st["sample"], float(st["passes"].get("tolerance", 0.05) or 0.05) * 4.0)
    paths: list[list[tuple[float, float, float]]] = []
    for ch in chains:
        pts = [coord.to_wcs_xy(float(x), float(y), st["ctx"]) for x, y in ch.get("points", [])]
        if len(pts) < 2:
            continue
        row: list[tuple[float, float, float]] = []
        for a, b in zip(pts[:-1], pts[1:]):
            L = math.hypot(b[0] - a[0], b[1] - a[1])
            n = max(1, int(math.ceil(L / sample)))
            for k in range(n + 1):
                t = k / n
                x = a[0] + (b[0] - a[0]) * t
                y = a[1] + (b[1] - a[1]) * t
                z = _surface_z(st["mesh"], st["cutter"], x, y, st["stock_s"], st["top"], st["bottom"])
                if z is not None:
                    row.append((x, y, z))
                elif len(row) >= 2:
                    paths.append(row); row = []
        if len(row) >= 2:
            paths.append(row)
    if not paths:
        raise ToolpathError("Projeção 3D não encontrou pontos da curva sobre a superfície do modelo.")
    moves, cut_len, count = _emit_paths(paths, clearance=st["clearance"], retract=st["retract"], feed_z=st["feed"])
    return _result(operation, "mill_3d_project", st, moves, cut_len, count)


def generate_pocket3d_toolpath(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    res = tp.generate_roughing_toolpath(operation, doc)
    res = dict(res)
    res["kind"] = "mill_3d_pocket"
    return res


def generate_d6_toolpath(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    kind = str(getattr(operation, "Kind", "") or "")
    try:
        if kind == "mill_3d_spiral":
            return generate_spiral_toolpath(operation, doc)
        if kind == "mill_3d_radial":
            return generate_radial_toolpath(operation, doc)
        if kind == "mill_3d_steep_shallow":
            return generate_steep_shallow_toolpath(operation, doc)
        if kind == "mill_3d_ramp":
            return generate_ramp_toolpath(operation, doc)
        if kind == "mill_3d_project":
            return generate_project_toolpath(operation, doc)
        if kind == "mill_3d_pocket":
            return generate_pocket3d_toolpath(operation, doc)
        raise ToolpathError(f"Estratégia 3D não suportada: {kind}")
    except ToolpathError:
        raise
    except Exception as exc:
        raise ToolpathError(str(exc)) from exc
