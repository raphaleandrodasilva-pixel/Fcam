"""Estratégia Cavidade (geometria, varredura e offsets)."""

from __future__ import annotations

from .. import tolerances as _tol

import math
from typing import Any

from .. import coords as coord
from .. import operation_params as op
from .errors import ToolpathError  # noqa: F401
from .progress import report_progress  # noqa: F401
from .geometry import _apply_smoothing, _ccw, _clean_loop, _depth_levels, _detect_flat_z_levels, _orient_closed, _origin, _point_in_polygon, _polygon_edge_distance, _polyline_edge_distance, _polyline_min_distance, _round_polygon_corners, _segments_intersect, _signed_area, intersect_region_with_stock_contour, is_open_chain, offset_contour, resolve_chains  # noqa: F401
from .moves import _add_guarded_link, _add_move, _add_rapid, _append_flat_loop, _append_path_ramp, _audit_rapids, _effective_bottom, _prepare_operation  # noqa: F401
from .regions import _extra_geometry_refs, _loops_have_nesting, _stock_xy_bounds_wcs  # noqa: F401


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
            # Agrupa por (lado, offset adicional): cada fronteira pode ter o seu.
            grouped_refs: dict[tuple[str, float], list[Any]] = {}
            for item in saved_groups:
                if not isinstance(item, dict):
                    continue
                side = str(item.get("side", ""))
                refs = item.get("refs")
                if side not in ("inside", "outside") or not isinstance(refs, list):
                    continue
                try:
                    extra = round(float(item.get("offset", 0.0) or 0.0), 6)
                except (TypeError, ValueError):
                    extra = 0.0
                bucket = grouped_refs.setdefault((side, extra), [])
                for ref in refs:
                    if (
                        isinstance(ref, (list, tuple))
                        and len(ref) == 2
                        and list(ref) not in bucket
                    ):
                        bucket.append(list(ref))
            if any(grouped_refs.values()):
                regions: list[dict[str, Any]] = []
                warnings: list[str] = []
                order = sorted(grouped_refs, key=lambda k: (k[0] != "inside", k[1]))
                for side, extra in order:
                    refs = grouped_refs[(side, extra)]
                    if not refs:
                        continue
                    side_geometry = dict(geometry)
                    side_geometry.pop("adaptive_contours", None)
                    side_geometry["contour"] = {"refs": refs}
                    side_geometry["boundary_side"] = side
                    side_geometry["boundary_extra_offset"] = extra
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
            if len(pts_is) < 3 or abs(_signed_area(pts_is)) < _tol.POINT:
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
        extra_out = _boundary_extra_offset(geometry)
        if abs(extra_out) > _tol.EPS:
            islands_out = [_safe_offset(lp, extra_out, warnings) for lp in islands_out]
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
                    if len(poly_sb) >= 3 and abs(_signed_area(poly_sb)) > _tol.POINT:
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
                if i == j or areas[j] <= areas[i] + _tol.POINT:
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
        if not chain.get("closed") or len(pts) < 3 or abs(_signed_area(pts)) < _tol.POINT:
            warnings.append("Contorno de face aberto/degenerado foi ignorado na cavidade.")
            return
        islands = []
        for isl in chain.get("islands", []) or []:
            ipts = [coord.to_wcs_xy(x, y, ctx) for x, y in isl]
            if len(ipts) >= 3 and abs(_signed_area(ipts)) > _tol.POINT:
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
        if len(pts) < 3 or abs(_signed_area(pts)) < _tol.POINT:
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
    extra_in = _boundary_extra_offset(geometry)
    if abs(extra_in) > _tol.EPS:
        # Offset adicional da fronteira: positivo afasta a ferramenta da linha
        # para dentro da área (contorno encolhe, ilhas crescem).
        for reg in regions:
            reg["boundary"] = _safe_offset(reg["boundary"], -extra_in, warnings)
            reg["islands"] = [_safe_offset(lp, extra_in, warnings) for lp in reg.get("islands") or []]
    return regions, warnings


def _boundary_extra_offset(geometry: Any) -> float:
    try:
        return float(geometry.get("boundary_extra_offset", 0.0) or 0.0) if isinstance(geometry, dict) else 0.0
    except (TypeError, ValueError):
        return 0.0


def _safe_offset(loop: list[tuple[float, float]], dist: float,
                 warnings: list[str]) -> list[tuple[float, float]]:
    try:
        return offset_contour(loop, dist)
    except ToolpathError as exc:
        msg = f"Offset adicional da fronteira não aplicado: {exc}"
        if msg not in warnings:
            warnings.append(msg)
        return list(loop)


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
                if len(poly) >= 3 and abs(_signed_area(poly)) > _tol.POINT:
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
                and _polyline_min_distance([p], False, polys[0]) > _tol.LINEAR:
            return False
        for isl in polys[1:]:
            if len(isl) >= 3 and _point_in_polygon(p, isl) \
                    and _polyline_min_distance([p], False, isl) > _tol.LINEAR:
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
    if stepover <= _tol.EPS or len(inner_boundary) < 3:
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
    if span <= _tol.EPS:
        return []
    nrows = max(1, int(math.ceil(span / stepover - _tol.EPS)))
    step = span / nrows
    rows: list[list[tuple[float, float]]] = []  # por linha: segmentos (x0, x1)
    row_y: list[float] = []
    eps = _tol.POINT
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
        segs = [(xs[k], xs[k + 1]) for k in range(0, len(xs) - 1, 2) if xs[k + 1] - xs[k] > _tol.LINEAR]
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
                    if abs(start_x - end[0]) > 3.0 * step + _tol.POINT:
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
            if len(pts) < 3 or abs(_signed_area(pts)) < _tol.POINT:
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
    if stepover <= _tol.EPS:
        raise ToolpathError("O passo lateral precisa ser maior que zero para Cavidade 2D.")
    tool_radius = float(tool.get("diameter", 0.0)) / 2.0
    if tool_radius <= 0.0:
        raise ToolpathError("A ferramenta selecionada tem diâmetro zero.")
    if stepover >= 2.0 * tool_radius - _tol.EPS:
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
        if top <= floor_z + _tol.EPS:
            top = max(float(ctx.get("model_top", 0.0)), floor_z + _tol.POINT)
        if top <= floor_z + _tol.EPS:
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
                if _polyline_edge_distance(loop, True, expanded) < _tol.LINEAR:
                    return False
                if any(_point_in_polygon(p, expanded) for p in loop):
                    return False
                if _polyline_edge_distance(loop, True, island) < clearance_margin - _tol.LINEAR:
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
                    if _polyline_edge_distance(loop, True, expanded_islands[j]) < _tol.LINEAR:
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
        if rest_machining_p and rest_tool_dia_p > 2.0 * tool_radius + _tol.POINT:
            # Rest 2D real: só a sobra da ferramenta anterior (booleana de áreas).
            from .rest2d import rest_chains
            try:
                rest = rest_chains(boundary, islands, tool_radius, rest_tool_dia_p / 2.0,
                                   clearance_margin, stepover)
            except Exception as exc:  # pragma: no cover - OCC instável
                rest = None
                warnings.append(f"{prefix}: Rest 2D falhou ({exc}); usinando a cavidade inteira.")
            if rest is not None:
                if not rest["chains"]:
                    warnings.append(f"{prefix}: sem sobra da ferramenta Ø{rest_tool_dia_p:.2f} — nada a usinar.")
                    continue
                raster = False
                loops = [pts for pts, closed in rest["chains"] if closed]
                raster_chains = [pts for pts, closed in rest["chains"] if not closed]
                rest_extra_p += len(rest["chains"])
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
            if pocket_corner_radius > _tol.EPS:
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
            (keep_down or (pattern_cont and last_z != 0.0 and abs(last_z - z) < _tol.EPS))
            and last_z != 0.0
            and (pattern_cont or math.hypot(start[0] - last_x, start[1] - last_y) <= keep_down_distance + _tol.EPS)
            # Ligação baixa só se a reta não atravessar ilha/parede.
            and _raster_link_ok((last_x, last_y), (start[0], start[1]), guard or [])
        )
        if last_z != 0.0 and not can_keep and last_z < retract - _tol.EPS:
            _add_move(moves, "retract", last_x, last_y, retract)
            last_z = retract
        if can_keep:
            lift_z = min(retract, max(last_z, z_from) + keep_down_lift)
            if pattern_cont and not keep_down:
                lift_z = max(last_z, z_from)
            if abs(lift_z - last_z) > _tol.EPS:
                _add_guarded_link(moves, last_x, last_y, lift_z)
            _add_guarded_link(moves, start[0], start[1], lift_z)
            if lift_z > z_from + _tol.EPS:
                _add_move(moves, "plunge", start[0], start[1], z_from)
        else:
            _add_rapid(moves, start[0], start[1], retract)
            if retract > z_from + _tol.EPS:
                _add_move(moves, "plunge", start[0], start[1], z_from)
        if use_ramp and not closed and len(loop) >= 2:
            # Linha aberta (zigue-zague/paralelo): rampa vai-e-volta no 1º trecho,
            # volta ao início na profundidade e corta a linha inteira (sem sobra).
            p0, p1 = loop[0], loop[1]
            seg = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
            run = max(2.0 * tool_radius, ramp_length if ramp_length > 0 else 2.0 * tool_radius)
            if seg > run and seg > _tol.EPS:
                t = run / seg
                p1 = (p0[0] + (p1[0] - p0[0]) * t, p0[1] + (p1[1] - p0[1]) * t)
            if math.hypot(p1[0] - p0[0], p1[1] - p0[1]) > _tol.POINT and ramp_type != "none":
                rtype = "zigzag" if ramp_type == "helix" else ramp_type
                _ex, _ey, _px, _py, ln, _ed = _append_path_ramp(
                    moves, [p0, p1], True, z_from, z, rtype, ramp_angle, ramp_length, tool_radius
                )
                cut_length += ln
            elif z_from > z + _tol.EPS:
                _add_move(moves, "plunge", start[0], start[1], z)
            ex, ey, _px, _py, ln, _ed = _append_flat_loop(moves, loop, False, z, 0.0)
            cut_length += ln
        elif use_ramp:
            ex, ey, _px, _py, ln, _ed = _append_path_ramp(
                moves, loop, closed, z_from, z, ramp_type, ramp_angle, ramp_length, tool_radius
            )
            cut_length += ln
        else:
            if z_from > z + _tol.EPS:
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
        if z_from > z + _tol.EPS:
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
                if z_from > z + _tol.EPS:
                    z_from = min(z_from, retract)
                flags = plan.get("closed") or [True] * len(plan["loops"])
                for loop, closed in zip(plan["loops"], flags):
                    emit_loop(loop, z, z_from, False, closed, plan.get("guard"))
                    total_loops += 1
                    z_from = z

    report_progress(84, "Emitindo movimentos da cavidade…")
    if not initialized:
        raise ToolpathError("Nenhum percurso de cavidade foi gerado.")
    if last_z < retract - _tol.EPS:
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
