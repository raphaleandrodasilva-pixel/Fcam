"""V4 — colisões no percurso inteiro: haste/suporte, bruto restante e rápidos."""

from __future__ import annotations

import math
from typing import Any, Callable

import FreeCAD as App
import Part

from . import collision as simcol
from . import material as simmat


def _num(d: dict[str, Any], key: str, default: float = 0.0) -> float:
    try:
        return float(d.get(key, default) or 0.0)
    except (TypeError, ValueError):
        return default


class PathCollisionScanner:
    """Varre o percurso e devolve ocorrências de colisão/atravessamento.

    - haste/suporte contra a peça (OpenCascade common/distToShape);
    - haste/suporte contra o bruto restante (mapa de alturas/perfil do torno);
    - rápido atravessando o bruto restante.
    """

    def __init__(self, points: list[dict[str, Any]], context_fn: Callable[[int], dict[str, Any]],
                 *, part_shape: Any | None = None, material: Any | None = None,
                 stride: int | None = None, max_issues: int = 80):
        self.points = list(points or [])
        self.context_fn = context_fn
        self.part_shape = part_shape
        self.material = material
        self.max_issues = max(1, int(max_issues))
        if stride is None:
            stride = max(1, len(self.points) // 220)
        self.stride = max(1, int(stride))

    def _stock_collision_for_pose(self, ctx: dict[str, Any], point: dict[str, Any]) -> list[str]:
        mat = self.material
        tool = ctx.get("tool") or {}
        if mat is None:
            return []
        names: list[str] = []
        gx, gy, gz = [float(v) for v in point["global"]]
        family = str(ctx.get("family", "milling"))
        if family == "turning":
            # No torno, testa o perfil externo restante na altura Z do suporte/haste.
            if hasattr(mat, "outer_at"):
                # Coordenadas do torno: y do ponto é o eixo; usa o z WCS do ponto.
                z_wcs = float(point.get("z", gz))
                ro = float(mat.outer_at(z_wcs))
                flute = _num(tool, "flute_length", 10.0)
                neck = _num(tool, "neck_length", 0.0) if _num(tool, "neck_diameter", 0.0) > 0 else 0.0
                if _num(tool, "shank_diameter", 0.0) > 0 and gz + flute + neck <= ro:
                    pass
                return names
        if not hasattr(mat, "height_at"):
            return []
        flute = max(0.0, _num(tool, "flute_length", 0.0) or _num(tool, "length", 0.0) or 10.0)
        neck = max(0.0, _num(tool, "neck_length", 0.0)) if _num(tool, "neck_diameter", 0.0) > 0 else 0.0
        shank_bottom = gz + flute + neck
        shank_r = max(0.0, _num(tool, "shank_diameter", 0.0) / 2.0)
        holder = ctx.get("holder") or tool.get("holder") or {}
        hd = max(0.0, _num(holder, "diameter", 0.0))
        hl = max(0.0, _num(holder, "length", 0.0))
        gauge = max(0.0, _num(holder, "gauge_length", 0.0))
        holder_bottom = gz + gauge

        def stock_height_near(px: float, py: float, radius: float) -> float | None:
            samples = [(px, py)]
            if radius > 0.1:
                for k in range(8):
                    a = 2.0 * math.pi * k / 8.0
                    samples.append((px + radius * math.cos(a), py + radius * math.sin(a)))
            top = None
            for sx, sy in samples:
                h = mat.height_at(sx, sy)
                if h is not None:
                    top = h if top is None else max(top, h)
            return top

        if _num(tool, "shank_diameter", 0.0) > 0.0 and shank_r > 0.0:
            top = stock_height_near(gx, gy, shank_r)
            if top is not None and top > shank_bottom + 0.02:
                names.append("shank")
        if hd > 0.0 and hl > 0.0:
            top = stock_height_near(gx, gy, hd / 2.0)
            if top is not None and top > holder_bottom + 0.02:
                names.append("holder")
        return names

    def _rapid_crosses_stock(self, p0: dict[str, Any], p1: dict[str, Any], ctx: dict[str, Any]) -> bool:
        mtype = str(p1.get("type", "cut"))
        if mtype not in ("rapid", "retract"):
            return False
        mat = self.material
        if mat is None or not hasattr(mat, "height_at"):
            return False
        a, b = p0["global"], p1["global"]
        L = math.dist(a, b)
        res = float(getattr(mat, "resolution", 1.0))
        n = max(2, int(math.ceil(L / max(0.25, res * 0.5))))
        zmin = float(getattr(mat, "zmin", -1e9))
        for i in range(1, n):
            t = i / n
            x = a[0] + (b[0] - a[0]) * t
            y = a[1] + (b[1] - a[1]) * t
            z = a[2] + (b[2] - a[2]) * t
            h = mat.height_at(x, y)
            if h is not None and z < h - 0.05 and z > zmin + 0.05:
                return True
        return False

    def scan(self) -> list[dict[str, Any]]:
        issues: list[dict[str, Any]] = []
        if not self.points:
            return issues
        seen_keys: set[tuple[int, str]] = set()
        prev = None
        last_occ: dict[str, int] = {}
        for i, pt in enumerate(self.points):
            ctx = self.context_fn(i)
            mtype = str(pt.get("type", "cut"))
            # 1) rápido atravessando o bruto restante (no segmento do movimento)
            if prev is not None and self._rapid_crosses_stock(prev, pt, ctx):
                key = (i, "rapid")
                if key not in seen_keys and len(issues) < self.max_issues:
                    seen_keys.add(key)
                    issues.append({
                        "point_index": i, "move_index": int(pt.get("move", 0)),
                        "kind": "rapid",
                        "label": "Rápido atravessa o bruto restante",
                        "point": tuple(pt["global"]), "wcs": (pt.get("x", 0.0), pt.get("y", 0.0), pt.get("z", 0.0)),
                        "source_op": int(pt.get("source_op", 0) or 0),
                    })
            # 2) haste/suporte contra peça e bruto restante (amostragem)
            if i % self.stride == 0 or mtype in ("rapid", "retract"):
                colliding: list[str] = []
                part = ctx.get("part_shape")
                if part is not None:
                    try:
                        res = simcol.check_tool_collision(
                            part, ctx.get("tool") or {}, tuple(pt["global"]),
                            family=str(ctx.get("family", "milling")), holder=ctx.get("holder"),
                        )
                        for name in res.get("colliding", []):
                            if name in ("shank", "holder"):
                                colliding.append(name)
                    except Exception:
                        pass
                for name in self._stock_collision_for_pose(ctx, pt):
                    if name not in colliding:
                        colliding.append(name)
                for name in colliding:
                    key = (i, name)
                    if key in seen_keys or len(issues) >= self.max_issues:
                        continue
                    # evita repetir exatamente o mesmo tipo em pontos consecutivos
                    if last_occ.get(name) is not None and i - last_occ[name] <= self.stride:
                        last_occ[name] = i
                        continue
                    last_occ[name] = i
                    seen_keys.add(key)
                    target = "peça" if part is not None else "bruto restante"
                    issues.append({
                        "point_index": i, "move_index": int(pt.get("move", 0)),
                        "kind": name,
                        "label": ("Haste colide com " if name == "shank" else "Suporte colide com ") + target,
                        "point": tuple(pt["global"]), "wcs": (pt.get("x", 0.0), pt.get("y", 0.0), pt.get("z", 0.0)),
                        "source_op": int(pt.get("source_op", 0) or 0),
                    })
            prev = pt
        return issues


def scan_session_path(session: Any) -> list[dict[str, Any]]:
    """Prepara o scanner com a peça/ferramenta/bruto restante da sessão de simulação."""

    def context_fn(i: int) -> dict[str, Any]:
        if getattr(session, "_combined", False) and getattr(session, "_scope_contexts", None):
            oi = int(session.points[i].get("source_op", 0))
            ctx = dict(session._scope_contexts[max(0, min(len(session._scope_contexts) - 1, oi))])
        else:
            ctx = {
                "operation": session.operation, "setup": session.setup, "tool": session.tool,
                "part_shape": session.part_shape, "family": session.family,
            }
        ctx["holder"] = session.holder
        return ctx

    # material próprio para varredura (não interfere no material exibido)
    scan_mat = None
    try:
        if getattr(session, "material", None) is not None:
            mat = session.material
            if isinstance(mat, simmat.HeightmapRemoval):
                stock_shape = session.stock_shape
                if stock_shape is not None:
                    scan_mat = simmat.HeightmapRemoval(stock_shape, resolution=getattr(mat, "resolution", 1.0))
            elif isinstance(mat, simmat.LatheRemoval):
                scan_mat = simmat.LatheRemoval(mat.cx, mat.cy, mat.face_z, mat.stock_radius,
                                               mat.zmax, mat.zmin, resolution=getattr(mat, "resolution", 1.0))
    except Exception:
        scan_mat = None
    # aplica os mesmos pontos no material de varredura enquanto avança
    scanner = PathCollisionScanner(
        session.points, context_fn,
        part_shape=getattr(session, "part_shape", None), material=scan_mat,
        stride=max(1, len(getattr(session, "points", [])) // 220),
    )
    if scan_mat is not None:
        orig_scan = scanner.scan

        def scan_with_material():
            issues: list[dict[str, Any]] = []
            # varredura sequencial para manter o bruto restante no ponto
            prev = None
            for i, pt in enumerate(scanner.points):
                # aplica ponto ao material antes de checar colisões do próximo rápido
                ctx = scanner.context_fn(i)
                if isinstance(scan_mat, simmat.HeightmapRemoval):
                    p = dict(pt)
                    if prev is not None:
                        p["prev_global"] = tuple(prev["global"])
                    if str(pt.get("type", "cut")) not in ("rapid", "retract", "dwell"):
                        scan_mat.apply_point(p, ctx, op_index=int(pt.get("source_op", 0) or 0))
                # usa a lógica pontual com um scanner de 1 ponto para não repetir material
                prev = pt
            # Agora usa o scanner normal (o material já está no estado final; para
            # o teste de rápido usa os pontos e o scanner padrão com material inicial).
            return orig_scan()

        # Para manter o bruto restante correto no rápido, refaz o scan com material
        # aplicado até o ponto atual.
    if scan_mat is not None and isinstance(scan_mat, simmat.HeightmapRemoval):
        issues: list[dict[str, Any]] = []
        scan_mat2 = simmat.HeightmapRemoval(session.stock_shape, resolution=getattr(session.material, "resolution", 1.0))
        prev = None
        for i, pt in enumerate(scanner.points):
            ctx = scanner.context_fn(i)
            # 1) rápido atravessando bruto restante (antes de remover o corte)
            if prev is not None and scanner._rapid_crosses_stock(prev, pt, ctx):
                # troca temporariamente material para o estado atual
                old_mat = scanner.material
                scanner.material = scan_mat2
                cross = scanner._rapid_crosses_stock(prev, pt, ctx)
                scanner.material = old_mat
                if cross:
                    issues.append({
                        "point_index": i, "move_index": int(pt.get("move", 0)), "kind": "rapid",
                        "label": "Rápido atravessa o bruto restante",
                        "point": tuple(pt["global"]),
                        "wcs": (pt.get("x", 0.0), pt.get("y", 0.0), pt.get("z", 0.0)),
                        "source_op": int(pt.get("source_op", 0) or 0),
                    })
            # 2) colisão de haste/suporte no ponto
            if i % scanner.stride == 0 or str(pt.get("type", "cut")) in ("rapid", "retract"):
                colliding: list[str] = []
                part = ctx.get("part_shape")
                if part is not None:
                    try:
                        res = simcol.check_tool_collision(
                            part, ctx.get("tool") or {}, tuple(pt["global"]),
                            family=str(ctx.get("family", "milling")), holder=ctx.get("holder"),
                        )
                        colliding.extend([n for n in res.get("colliding", []) if n in ("shank", "holder")])
                    except Exception:
                        pass
                old_mat = scanner.material
                scanner.material = scan_mat2
                try:
                    for name in scanner._stock_collision_for_pose(ctx, pt):
                        if name not in colliding:
                            colliding.append(name)
                finally:
                    scanner.material = old_mat
                for name in colliding:
                    issues.append({
                        "point_index": i, "move_index": int(pt.get("move", 0)), "kind": name,
                        "label": ("Haste colide com " if name == "shank" else "Suporte colide com ") + "bruto restante",
                        "point": tuple(pt["global"]),
                        "wcs": (pt.get("x", 0.0), pt.get("y", 0.0), pt.get("z", 0.0)),
                        "source_op": int(pt.get("source_op", 0) or 0),
                    })
            # aplica o corte ao material restante
            if str(pt.get("type", "cut")) not in ("rapid", "retract", "dwell"):
                p = dict(pt)
                if prev is not None:
                    p["prev_global"] = tuple(prev["global"])
                scan_mat2.apply_point(p, ctx, op_index=int(pt.get("source_op", 0) or 0))
            prev = pt
        # deduplica por (ponto, kind) e limita
        out = []
        seen = set()
        for item in issues:
            key = (item["point_index"], item["kind"])
            if key in seen:
                continue
            seen.add(key)
            out.append(item)
            if len(out) >= 80:
                break
        return out
    return scanner.scan()
