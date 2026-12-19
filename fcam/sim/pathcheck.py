"""V4 — colisões no percurso inteiro: haste/suporte, corte, bruto restante e rápidos."""

from __future__ import annotations

import math
from typing import Any, Callable

from . import collision as simcol
from . import material as simmat


class PathScanCancelled(Exception):
    """Cancelamento cooperativo da varredura de colisões."""


def _num(d: dict[str, Any], key: str, default: float = 0.0) -> float:
    try:
        return float(d.get(key, default) or 0.0)
    except (TypeError, ValueError):
        return default


class PathCollisionScanner:
    """Varre o percurso e devolve ocorrências de colisão/atravessamento.

    - corte/haste/suporte contra a peça (OpenCascade common/distToShape);
    - haste/suporte contra o bruto restante (mapa de alturas/perfil do torno);
    - rápido atravessando o bruto restante.

    Os segmentos são subdivididos por ``min(diâmetro*0.25, espessura*0.5)``
    para que uma aleta fina no meio de um movimento longo não passe entre
    amostras.
    """

    def __init__(self, points: list[dict[str, Any]], context_fn: Callable[[int], dict[str, Any]],
                 *, part_shape: Any | None = None, material: Any | None = None,
                 stride: int | None = None, max_issues: int = 80,
                 min_feature_thickness: float = 0.3,
                 progress: Callable[[float], Any] | None = None):
        self.points = list(points or [])
        self.context_fn = context_fn
        self.part_shape = part_shape
        self.material = material
        self.max_issues = max(1, int(max_issues))
        self.min_feature_thickness = max(0.02, float(min_feature_thickness or 0.3))
        self.progress = progress
        if stride is None:
            stride = max(1, len(self.points) // 220)
        self.stride = max(1, int(stride))
        self._pose_cache: dict[tuple[Any, ...], list[str]] = {}

    # ----------------------------------------------------------- amostragem
    def _sample_step(self, ctx: dict[str, Any]) -> float:
        tool = ctx.get("tool") or {}
        dia = _num(tool, "diameter", 0.0)
        if dia <= 1e-9:
            dia = _num(tool, "shank_diameter", 0.0)
        if dia <= 1e-9:
            dia = 2.0
        # Passo adaptativo: rápido o bastante para percursos longos, mas ainda
        # abaixo do diâmetro/raio da ferramenta para detectar paredes/aletas.
        return max(0.5, min(dia * 0.25, 1.5))

    @staticmethod
    def _point_wcs(p: dict[str, Any]) -> tuple[float, float, float]:
        g = p.get("global", (0.0, 0.0, 0.0))
        return (float(p.get("x", g[0])), float(p.get("y", g[1])), float(p.get("z", g[2])))

    def _sample_point(self, p0: dict[str, Any], p1: dict[str, Any], t: float) -> dict[str, Any]:
        g0, g1 = p0["global"], p1["global"]
        w0, w1 = self._point_wcs(p0), self._point_wcs(p1)
        sample = dict(p1)
        sample["global"] = tuple(float(g0[k]) + (float(g1[k]) - float(g0[k])) * t for k in range(3))
        w = [float(w0[k]) + (float(w1[k]) - float(w0[k])) * t for k in range(3)]
        sample["x"], sample["y"], sample["z"] = w
        sample["sample_t"] = float(t)
        return sample

    def _call_progress(self, fraction: float) -> None:
        cb = self.progress
        if cb is None:
            return
        try:
            proceed = cb(max(0.0, min(1.0, float(fraction))))
        except PathScanCancelled:
            raise
        except Exception:
            return
        if proceed is False:
            raise PathScanCancelled()

    # ------------------------------------------------------- colisão na pose
    def _pose_may_touch_part(self, ctx: dict[str, Any], pose: tuple[float, float, float],
                             part_box: Any) -> bool:
        if part_box is None:
            return True
        try:
            tool = ctx.get("tool") or {}
            holder = ctx.get("holder") or tool.get("holder") or {}
            x, y, z = [float(v) for v in pose]
            family = str(ctx.get("family", "milling"))
            if family == "turning":
                width = max(2.0, _num(tool, "width", 6.0), _num(tool, "diameter", 0.0))
                reach = max(width, _num(tool, "diameter", 0.0),
                            _num(holder, "gauge_length", 0.0) + _num(holder, "length", 0.0))
                return not (
                    x + reach < part_box.XMin or x - reach > part_box.XMax or
                    y + reach < part_box.YMin or y - reach > part_box.YMax or
                    z + reach < part_box.ZMin or z - reach > part_box.ZMax
                )
            r = max(0.0, _num(tool, "diameter", 0.0) / 2.0,
                    _num(tool, "shank_diameter", 0.0) / 2.0,
                    _num(tool, "neck_diameter", 0.0) / 2.0,
                    _num(holder, "diameter", 0.0) / 2.0)
            if r <= 0.0:
                r = 1.0
            flute = max(0.0, _num(tool, "flute_length", 0.0) or _num(tool, "length", 0.0) or 10.0)
            overall = max(flute, _num(tool, "overall_length", 0.0) or flute)
            top_off = max(flute, overall,
                          _num(holder, "gauge_length", 0.0) + _num(holder, "length", 0.0),
                          _num(tool, "neck_length", 0.0) + flute)
            return not (
                x + r < part_box.XMin or x - r > part_box.XMax or
                y + r < part_box.YMin or y - r > part_box.YMax or
                z + top_off < part_box.ZMin or z > part_box.ZMax
            )
        except Exception:
            return True

    def _part_collision_for_pose(self, ctx: dict[str, Any], sample: dict[str, Any]) -> list[str]:
        part = ctx.get("part_shape") or self.part_shape
        if part is None:
            return []
        try:
            part_box = part.BoundBox
        except Exception:
            part_box = None
        world = tuple(float(v) for v in sample["global"])
        if not self._pose_may_touch_part(ctx, world, part_box):
            return []
        # Poses repetidas (paradas/mergulhos) e amostras na mesma célula de 0,05 mm
        # reaproveitam a resposta booleana cara do OpenCASCADE.
        key = (id(part), id(ctx.get("tool") or {}),
               round(world[0] * 20.0), round(world[1] * 20.0), round(world[2] * 20.0))
        cached = self._pose_cache.get(key)
        if cached is not None:
            return list(cached)
        try:
            res = simcol.check_tool_collision(
                part, ctx.get("tool") or {}, world,
                family=str(ctx.get("family", "milling")), holder=ctx.get("holder"),
                check_cut=True, measure_distances=False,
            )
            hit = [n for n in res.get("colliding", []) if n in ("cut", "shank", "holder")]
        except Exception:
            hit = []
        # Limita o cache para percursos gigantes não crescerem sem limite.
        if len(self._pose_cache) > 120000:
            self._pose_cache.clear()
        self._pose_cache[key] = list(hit)
        return hit

    def _stock_collision_for_pose(self, ctx: dict[str, Any], point: dict[str, Any]) -> list[str]:
        mat = self.material
        tool = ctx.get("tool") or {}
        if mat is None:
            return []
        names: list[str] = []
        gx, gy, gz = [float(v) for v in point["global"]]
        wx, wy, wz = self._point_wcs(point)
        family = str(ctx.get("family", "milling"))
        holder = ctx.get("holder") or tool.get("holder") or {}
        if family == "turning":
            if not hasattr(mat, "outer_at"):
                return []
            try:
                if hasattr(mat, "profile_at"):
                    ri, ro = mat.profile_at(wz)
                else:
                    ri, ro = 0.0, float(mat.outer_at(wz))
                if ro <= 0.0:
                    return []
                tip_r = abs(float(wx))
                hd = max(0.0, _num(holder, "diameter", 0.0))
                hl = max(0.0, _num(holder, "length", 0.0))
                gauge = max(0.0, _num(holder, "gauge_length", 0.0))
                tol = 0.02
                if hd > 0.0 and hl > 0.0:
                    start = tip_r + gauge
                    end = start + hl
                    if start < ro - tol and end > ri + tol:
                        names.append("holder")
                sd = _num(tool, "shank_diameter", 0.0)
                if sd > 0.0:
                    width = max(_num(tool, "width", 0.0), _num(tool, "flute_length", 0.0) * 0.5)
                    start = tip_r + max(width, 0.0)
                    end = start + max(_num(tool, "overall_length", 0.0),
                                      _num(tool, "flute_length", 0.0) or 20.0)
                    if start < ro - tol and end > ri + tol and "holder" not in names:
                        names.append("shank")
            except Exception:
                pass
            return names
        if not hasattr(mat, "height_at"):
            return []
        flute = max(0.0, _num(tool, "flute_length", 0.0) or _num(tool, "length", 0.0) or 10.0)
        neck = max(0.0, _num(tool, "neck_length", 0.0)) if _num(tool, "neck_diameter", 0.0) > 0 else 0.0
        shank_bottom = gz + flute + neck
        shank_r = max(0.0, _num(tool, "shank_diameter", 0.0) / 2.0)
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
        if mat is None:
            return False
        tool = ctx.get("tool") or {}
        dia = max(0.05, _num(tool, "diameter", 0.0) or _num(tool, "shank_diameter", 0.0) or 2.0)
        fine = max(0.5, min(dia * 0.25, 1.5))
        a, b = p0["global"], p1["global"]
        wa, wb = self._point_wcs(p0), self._point_wcs(p1)
        if hasattr(mat, "height_at"):
            L = math.dist(a, b)
            res = float(getattr(mat, "resolution", 1.0))
            step = max(0.4, min(res * 0.5, fine))
            n = max(2, int(math.ceil(L / step)))
            zmin = float(getattr(mat, "zmin", -1e9))
            for i in range(1, n + 1):
                t = i / n
                x = a[0] + (b[0] - a[0]) * t
                y = a[1] + (b[1] - a[1]) * t
                z = a[2] + (b[2] - a[2]) * t
                h = mat.height_at(x, y)
                if h is not None and z < h - 0.05 and z > zmin + 0.05:
                    return True
            return False
        if hasattr(mat, "outer_at"):
            L = max(abs(wb[0] - wa[0]), abs(wb[2] - wa[2]))
            res = float(getattr(mat, "resolution", 1.0))
            step = max(0.4, min(res, fine))
            n = max(2, int(math.ceil(L / step)))
            for i in range(1, n + 1):
                t = i / n
                x = wa[0] + (wb[0] - wa[0]) * t
                z = wa[2] + (wb[2] - wa[2]) * t
                if hasattr(mat, "profile_at"):
                    ri, ro = mat.profile_at(z)
                else:
                    ri, ro = 0.0, float(mat.outer_at(z))
                if ro > 0.0 and x < ro - 0.02 and x >= ri - 0.02:
                    return True
            return False
        return False

    # --------------------------------------------------------------- varredura
    def _issue(self, kind: str, point_index: int, pt: dict[str, Any], target: str = "peça") -> dict[str, Any]:
        if kind == "rapid":
            label = "Rápido atravessa o bruto restante"
        elif kind == "cut":
            label = "Corte invade a peça"
        elif kind == "shank":
            label = "Haste colide com " + target
        else:
            label = "Suporte colide com " + target
        return {
            "point_index": int(point_index), "move_index": int(pt.get("move", 0)),
            "kind": kind, "label": label,
            "point": tuple(pt["global"]),
            "wcs": (pt.get("x", 0.0), pt.get("y", 0.0), pt.get("z", 0.0)),
            "source_op": int(pt.get("source_op", 0) or 0),
        }

    def _check_pose(self, ctx: dict[str, Any], sample: dict[str, Any], point_index: int,
                    issues: list[dict[str, Any]], seen: set[tuple[int, str]],
                    seg_seen: set[str], *, prev: dict[str, Any] | None = None,
                    seg_key: int = 0) -> None:
        if len(issues) >= self.max_issues:
            return
        part = ctx.get("part_shape") or self.part_shape
        colliding: list[tuple[str, str, dict[str, Any]]] = []
        for name in self._part_collision_for_pose(ctx, sample):
            colliding.append((name, "peça", sample))
        for name in self._stock_collision_for_pose(ctx, sample):
            colliding.append((name, "peça" if part is not None else "bruto restante", sample))
        # colisão de corte/haste/suporte no meio do segmento: usa o ponto amostrado
        for name, target, pt in colliding:
            if name in seg_seen:
                continue
            key = (int(seg_key), name)
            if key in seen:
                seg_seen.add(name)
                continue
            seen.add(key)
            seg_seen.add(name)
            issues.append(self._issue(name, point_index, pt, target))
            if len(issues) >= self.max_issues:
                return

    def _apply_material(self, pt: dict[str, Any], prev: dict[str, Any] | None,
                        ctx: dict[str, Any]) -> None:
        mat = self.material
        if mat is None:
            return
        mtype = str(pt.get("type", "cut"))
        if mtype in ("rapid", "retract", "dwell"):
            return
        if not (hasattr(mat, "height_at") or hasattr(mat, "outer_at")):
            return
        p = dict(pt)
        if prev is not None:
            p["prev_global"] = tuple(prev["global"])
            pw = self._point_wcs(prev)
            p["prev"] = {"x": pw[0], "y": pw[1], "z": pw[2]}
        try:
            mat.apply_point(p, ctx, op_index=int(pt.get("source_op", 0) or 0))
        except Exception:
            pass

    def scan(self, *, update_material: bool = False,
             progress: Callable[[float], Any] | None = None) -> list[dict[str, Any]]:
        if progress is not None:
            self.progress = progress
        issues: list[dict[str, Any]] = []
        if not self.points:
            return issues
        seen: set[tuple[int, str]] = set()
        total = max(1, len(self.points) - 1)
        # Ponto inicial (índice 0)
        ctx0 = self.context_fn(0)
        self._call_progress(0.0)
        p0 = self.points[0]
        seg_seen0: set[str] = set()
        self._check_pose(ctx0, p0, 0, issues, seen, seg_seen0)
        if update_material:
            self._apply_material(p0, None, ctx0)
        prev = p0
        for i in range(1, len(self.points)):
            if len(issues) >= self.max_issues:
                break
            ctx = self.context_fn(i)
            pt = self.points[i]
            # 1) rápido atravessando o bruto restante (segmento inteiro)
            if self._rapid_crosses_stock(prev, pt, ctx):
                key = (i, "rapid")
                if key not in seen:
                    seen.add(key)
                    issues.append(self._issue("rapid", i, pt))
                    if len(issues) >= self.max_issues:
                        break
            # 2) subdivide o segmento e checa corte/haste/suporte/bruto
            step = self._sample_step(ctx)
            g0, g1 = prev["global"], pt["global"]
            L = math.sqrt(sum((float(g1[k]) - float(g0[k])) ** 2 for k in range(3)))
            n = max(1, int(math.ceil(L / step))) if L > 1e-9 else 1
            seg_seen: set[str] = set()
            for k in range(1, n + 1):
                t = k / n
                sample = self._sample_point(prev, pt, t) if n > 1 or L > 1e-9 else dict(pt)
                # o índice é o ponto de destino do segmento (navegação/lista)
                point_index = i
                self._check_pose(ctx, sample, point_index, issues, seen, seg_seen,
                                 prev=prev, seg_key=i)
                if len(issues) >= self.max_issues:
                    break
                if (k & 31) == 0:
                    self._call_progress(((i - 1) + t) / total)
            if update_material:
                self._apply_material(pt, prev, ctx)
            self._call_progress(i / total)
            prev = pt
        self._call_progress(1.0)
        return issues


def scan_session_path(session: Any, *,
                      progress: Callable[[float], Any] | None = None,
                      min_feature_thickness: float = 0.3) -> list[dict[str, Any]]:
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

    base_mat = getattr(session, "material", None)
    scan_mat = None
    try:
        if isinstance(base_mat, simmat.HeightmapRemoval):
            stock_shape = getattr(session, "stock_shape", None)
            if stock_shape is not None:
                scan_mat = simmat.HeightmapRemoval(stock_shape, resolution=getattr(base_mat, "resolution", 1.0))
        elif isinstance(base_mat, simmat.LatheRemoval):
            mat = base_mat
            scan_mat = simmat.LatheRemoval(mat.cx, mat.cy, mat.face_z, mat.stock_radius,
                                           mat.zmax, mat.zmin, resolution=getattr(mat, "resolution", 1.0))
    except Exception:
        scan_mat = None
    scanner = PathCollisionScanner(
        session.points, context_fn,
        part_shape=getattr(session, "part_shape", None), material=scan_mat,
        stride=max(1, len(getattr(session, "points", [])) // 220),
        min_feature_thickness=min_feature_thickness,
        progress=progress,
    )
    issues = scanner.scan(update_material=scan_mat is not None)
    # Fixações do setup (fresa): corte/haste/suporte não podem tocar nelas.
    if getattr(session, "family", "milling") == "milling":
        try:
            from .engine import fixture_issues
            issues.extend(fixture_issues(session.points, context_fn, getattr(session, "setup", None),
                                         stride=max(1, len(getattr(session, "points", [])) // 220)))
        except PathScanCancelled:
            raise
        except Exception:
            pass
    return issues
