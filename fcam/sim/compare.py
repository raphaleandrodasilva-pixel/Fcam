"""E5 — comparação do bruto restante com a peça (verde/azul/vermelho)."""

from __future__ import annotations

import math
from typing import Any

import FreeCAD as App
import Part

try:
    import numpy as np
except Exception:  # pragma: no cover
    np = None  # type: ignore

OK_COLOR = (0.18, 0.78, 0.42)      # verde: dentro da tolerância
STOCK_COLOR = (0.20, 0.52, 0.95)   # azul: sobremetal restante
GOUGE_COLOR = (0.90, 0.18, 0.18)   # vermelho: invasão da peça


def _stats(classes: list[int]) -> dict[str, Any]:
    total = max(1, len(classes))
    ok = sum(1 for c in classes if c == 0)
    stock = sum(1 for c in classes if c == 1)
    gouge = sum(1 for c in classes if c == 2)
    return {
        "total": len(classes), "ok": ok, "stock": stock, "gouge": gouge,
        "ok_pct": 100.0 * ok / total, "stock_pct": 100.0 * stock / total,
        "gouge_pct": 100.0 * gouge / total,
    }


def _class_vertex(h: float, top: float | None, zmin: float, tol: float) -> int:
    if top is not None and math.isfinite(top):
        if h < top - tol:
            return 2
        if h > top + tol:
            return 1
        return 0
    return 0 if h <= zmin + tol else 1


def heightmap_target(material: Any, part_shape: Any) -> dict[str, Any] | None:
    """Altura superior da peça em cada vértice da grade do mapa de alturas."""
    if part_shape is None or material is None:
        return None
    try:
        if part_shape.isNull():
            return None
    except Exception:
        pass
    nx, ny = int(material.nx), int(material.ny)
    xs = [float(material.xmin + ix * material.resolution) for ix in range(nx)]
    ys = [float(material.ymin + iy * material.resolution) for iy in range(ny)]
    if np is None:
        tops: list[list[float | None]] = [[None] * nx for _ in range(ny)]
        try:
            verts, facets = part_shape.tessellate(0.25)
        except Exception:
            return None
        pts = [(float(v.x), float(v.y), float(v.z)) for v in verts]
        for facet in facets:
            if len(facet) < 3:
                continue
            a, b, c = pts[facet[0]], pts[facet[1]], pts[facet[2]]
            den = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
            if abs(den) < 1e-12:
                continue
            for iy, gy in enumerate(ys):
                for ix, gx in enumerate(xs):
                    w0 = ((b[1] - c[1]) * (gx - c[0]) + (c[0] - b[0]) * (gy - c[1])) / den
                    w1 = ((c[1] - a[1]) * (gx - c[0]) + (a[0] - c[0]) * (gy - c[1])) / den
                    w2 = 1.0 - w0 - w1
                    if w0 >= -1e-7 and w1 >= -1e-7 and w2 >= -1e-7:
                        z = w0 * a[2] + w1 * b[2] + w2 * c[2]
                        cur = tops[iy][ix]
                        if cur is None or z > cur:
                            tops[iy][ix] = z
        return {"top": tops}
    top = np.full((ny, nx), np.nan, dtype=float)
    present = np.zeros((ny, nx), dtype=bool)
    try:
        verts, facets = part_shape.tessellate(0.25)
    except Exception:
        return None
    pts = [(float(v.x), float(v.y), float(v.z)) for v in verts]
    for facet in facets:
        if len(facet) < 3:
            continue
        for k in range(1, len(facet) - 1):
            a, b, c = pts[facet[0]], pts[facet[k]], pts[facet[k + 1]]
            den = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
            if abs(den) < 1e-12:
                continue
            xmin = min(a[0], b[0], c[0]); xmax = max(a[0], b[0], c[0])
            ymin = min(a[1], b[1], c[1]); ymax = max(a[1], b[1], c[1])
            ix0 = max(0, int(math.floor((xmin - material.xmin) / material.resolution)))
            ix1 = min(nx - 1, int(math.ceil((xmax - material.xmin) / material.resolution)))
            iy0 = max(0, int(math.floor((ymin - material.ymin) / material.resolution)))
            iy1 = min(ny - 1, int(math.ceil((ymax - material.ymin) / material.resolution)))
            if ix0 > ix1 or iy0 > iy1:
                continue
            gx = material._xs[ix0:ix1 + 1][None, :]
            gy = material._ys[iy0:iy1 + 1][:, None]
            w0 = ((b[1] - c[1]) * (gx - c[0]) + (c[0] - b[0]) * (gy - c[1])) / den
            w1 = ((c[1] - a[1]) * (gx - c[0]) + (a[0] - c[0]) * (gy - c[1])) / den
            w2 = 1.0 - w0 - w1
            mask = (w0 >= -1e-7) & (w1 >= -1e-7) & (w2 >= -1e-7)
            if not bool(mask.any()):
                continue
            z = w0 * a[2] + w1 * b[2] + w2 * c[2]
            sub = top[iy0:iy1 + 1, ix0:ix1 + 1]
            sub_mask = present[iy0:iy1 + 1, ix0:ix1 + 1]
            take = mask & (~sub_mask | (z > sub))
            if bool(take.any()):
                sub[take] = z[take]
                sub_mask[take] = True
    return {"top": top}


def classify_heightmap(material: Any, target: dict[str, Any] | None,
                       tolerance: float) -> dict[str, Any] | None:
    if target is None:
        return None
    tol = max(0.0, float(tolerance or 0.0))
    nx, ny = int(material.nx), int(material.ny)
    zmin = float(material.zmin)
    if np is not None:
        h = material.heights
        top = target.get("top")
        present = np.isfinite(top)
        sz = np.full((ny, nx), 0, dtype=int)
        gouge = present & (h < top - tol)
        stock = (present & (h > top + tol)) | ((~present) & (h > zmin + tol))
        sz[gouge] = 2
        sz[stock & ~gouge] = 1
        classes = [int(v) for v in sz.ravel().tolist()]
        cell_colors = np.empty((ny, nx, 3), dtype=float)
        cell_colors[sz == 0] = OK_COLOR
        cell_colors[sz == 1] = STOCK_COLOR
        cell_colors[sz == 2] = GOUGE_COLOR
        return {"classes": sz, "cell_colors": cell_colors, "stats": _stats(classes)}
    classes_grid: list[list[int]] = []
    colors_grid: list[list[tuple[float, float, float]]] = []
    all_cls: list[int] = []
    top_grid = target.get("top") or [[None] * nx for _ in range(ny)]
    for iy in range(ny):
        row_cls = []
        row_col = []
        for ix in range(nx):
            t = top_grid[iy][ix]
            c = _class_vertex(float(material.heights[iy][ix]), t, zmin, tol)
            row_cls.append(c)
            row_col.append((OK_COLOR, STOCK_COLOR, GOUGE_COLOR)[c])
            all_cls.append(c)
        classes_grid.append(row_cls)
        colors_grid.append(row_col)
    return {"classes": classes_grid, "cell_colors": colors_grid, "stats": _stats(all_cls)}


def _wire_radius(wire: Any, cx: float, cy: float) -> float | None:
    rs: list[float] = []
    try:
        for edge in getattr(wire, "Edges", []) or []:
            try:
                pts = edge.discretize(Deflection=0.25)
            except Exception:
                pts = []
            for p in pts:
                r = math.hypot(float(p.x) - cx, float(p.y) - cy)
                if math.isfinite(r):
                    rs.append(r)
        if not rs:
            for v in getattr(wire, "Vertexes", []) or []:
                r = math.hypot(float(v.Point.x) - cx, float(v.Point.y) - cy)
                if math.isfinite(r):
                    rs.append(r)
    except Exception:
        return None
    if not rs:
        return None
    return max(rs)


def lathe_target(material: Any, part_shape: Any) -> dict[str, Any] | None:
    """Perfil externo/interno alvo da peça em cada fatia Z do LatheRemoval."""
    if part_shape is None or material is None:
        return None
    nz = int(material.nz)
    zmin, zmax = float(material.zmin), float(material.zmax)
    cx, cy = float(material.cx), float(material.cy)
    outer: list[float] = []
    inner: list[float] = []
    for i in range(nz):
        z = zmin + (zmax - zmin) * i / max(1, nz - 1)
        ro = 0.0
        ri = 0.0
        try:
            wires = part_shape.slice(App.Vector(0.0, 0.0, 1.0), z) or []
        except Exception:
            wires = []
        radii = []
        for w in wires:
            r = _wire_radius(w, cx, cy)
            if r is not None and math.isfinite(r):
                radii.append(r)
        if radii:
            radii.sort()
            ro = max(radii)
            ri = min(radii) if len(radii) > 1 else 0.0
        outer.append(ro)
        inner.append(ri)
    return {"outer": outer, "inner": inner}


def classify_lathe(material: Any, target: dict[str, Any] | None,
                   tolerance: float) -> dict[str, Any] | None:
    if target is None:
        return None
    tol = max(0.0, float(tolerance or 0.0))
    nz = int(material.nz)
    slice_colors: list[tuple[float, float, float]] = []
    classes: list[int] = []
    t_outer = target.get("outer") or []
    t_inner = target.get("inner") or []
    for i in range(nz):
        ro = float(material.outer[i])
        ri = float(material.inner[i])
        po = float(t_outer[i]) if i < len(t_outer) else 0.0
        pi = float(t_inner[i]) if i < len(t_inner) else 0.0
        if po <= 0.0 and pi <= 0.0:
            c = 0 if ro <= tol else 1
        else:
            ext_inv = ro < po - tol
            ext_left = ro > po + tol
            int_inv = ri > pi + tol
            int_left = ri < pi - tol
            if ext_inv or int_inv:
                c = 2
            elif ext_left or int_left:
                c = 1
            else:
                c = 0
        classes.append(c)
        slice_colors.append((OK_COLOR, STOCK_COLOR, GOUGE_COLOR)[c])
    return {"classes": classes, "slice_colors": slice_colors, "stats": _stats(classes)}
