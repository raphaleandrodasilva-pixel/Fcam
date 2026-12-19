"""Motor de simulação sem interface (camada Simulation).

Entrada única: operações geradas (mesmo setup) → trajetória + ferramenta + bruto.
Saída: material restante, comparação peça × bruto simulado em mm (sobra e
invasão, com as posições piores) e, opcionalmente, colisões de haste/suporte.

Fresamento usa o mapa de alturas (HeightmapRemoval); torno usa o perfil de
revolução (LatheRemoval). A janela de simulação (playback) continua com a
animação; este módulo é o mesmo cálculo para testes, relatórios e validação.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from . import compare as simcompare
from . import material as simmat
from . import path as simpath
from . import scene as simscene

try:
    import numpy as np
except Exception:  # pragma: no cover
    np = None  # type: ignore

DEFAULT_RESOLUTION = 1.0
DEFAULT_TOLERANCE = 0.05
MAX_REPORTED_POINTS = 20


@dataclass
class SimulationResult:
    family: str = "milling"
    material: Any = None
    points: list[dict[str, Any]] = field(default_factory=list)
    operations: list[Any] = field(default_factory=list)
    tolerance: float = DEFAULT_TOLERANCE
    # Comparação peça × bruto simulado
    stats: dict[str, Any] = field(default_factory=dict)        # % ok / sobra / invasão
    max_stock: float = 0.0          # maior sobra sobre a peça (mm)
    max_gouge: float = 0.0          # maior invasão da peça (mm)
    stock_points: list[dict[str, Any]] = field(default_factory=list)   # piores sobras
    gouge_points: list[dict[str, Any]] = field(default_factory=list)   # piores invasões
    collisions: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.max_gouge <= self.tolerance + 1e-9 and not self.collisions

    def summary(self) -> str:
        parts = [f"Invasão máx. {self.max_gouge:.3f} mm", f"sobra máx. {self.max_stock:.3f} mm"]
        if self.stats:
            parts.append(f"{self.stats.get('ok_pct', 0.0):.0f}% na tolerância")
        if self.collisions:
            parts.append(f"{len(self.collisions)} colisão(ões)")
        return "; ".join(parts) + "."


def _tool_data(operation: Any) -> dict[str, Any]:
    tool_obj = getattr(operation, "Tool", None)
    try:
        return dict(tool_obj.Proxy.get_tool_data(tool_obj)) if tool_obj is not None else {}
    except Exception:
        return {}


def operation_context(operation: Any) -> dict[str, Any]:
    """Contexto por operação usado pelo material e pela checagem de colisão."""
    setup = getattr(operation, "Setup", None)
    model = getattr(setup, "Model", None) if setup is not None else None
    tool = _tool_data(operation)
    kind = str(getattr(operation, "Kind", "") or "")
    try:
        mode = str(operation.Proxy.get_parameters(operation).get("passes", {}).get("thread_mode", "") or "")
    except Exception:
        mode = ""
    return {
        "operation": operation, "setup": setup, "tool": tool,
        "holder": dict(tool.get("holder") or {}),
        "part_shape": getattr(model, "Shape", None) if model is not None else None,
        "stock_shape": simscene.stock_shape_for_setup(setup) if setup is not None else None,
        "family": "turning" if kind.startswith("lathe_") else "milling",
        "mode": mode,
    }


def combined_points(operations: list[Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Pontos de todas as operações em sequência (com source_op) e o contexto de cada operação."""
    points: list[dict[str, Any]] = []
    contexts: list[dict[str, Any]] = []
    for oi, op in enumerate(operations):
        contexts.append(operation_context(op))
        path = simpath.build_path(op)
        for pi, pt in enumerate(path.get("points", [])):
            q = dict(pt)
            q["source_op"] = oi
            q["source_index"] = pi
            q["index"] = len(points)
            points.append(q)
    return points, contexts


def _new_material(ctx: dict[str, Any], resolution: float) -> Any:
    if ctx["family"] == "turning":
        from ..lathe import geo as lgeo
        lc = lgeo.setup_context(ctx["setup"], None)
        return simmat.LatheRemoval(lc["cx"], lc["cy"], lc["face_z"], lc["stock_radius"],
                                   lc["stock_top"], lc["stock_bottom"], resolution=resolution,
                                   operation_kind=str(getattr(ctx["operation"], "Kind", "") or ""))
    if ctx.get("stock_shape") is None:
        return None
    return simmat.HeightmapRemoval(ctx["stock_shape"], resolution=resolution)


def apply_points(material: Any, points: list[dict[str, Any]], contexts: list[dict[str, Any]]) -> None:
    for i, src in enumerate(points):
        p = dict(src)
        oi = int(p.get("source_op", 0) or 0)
        if i > 0 and points[i - 1].get("source_op") == p.get("source_op"):
            prev = points[i - 1]
            p["prev"] = {"x": prev.get("x", 0.0), "y": prev.get("y", 0.0), "z": prev.get("z", 0.0)}
            p["prev_global"] = tuple(prev.get("global", (0.0, 0.0, 0.0)))
        material.apply_point(p, contexts[max(0, min(len(contexts) - 1, oi))], op_index=oi)
    material.applied_index = len(points) - 1


def _heightmap_deviation(material: Any, part_shape: Any, tol: float, target: Any = None) -> dict[str, Any]:
    if target is None:
        target = simcompare.heightmap_target(material, part_shape)
    comp = simcompare.classify_heightmap(material, target, tol) if target is not None else None
    out: dict[str, Any] = {"stats": dict(comp["stats"]) if comp else {}, "max_stock": 0.0,
                           "max_gouge": 0.0, "stock_points": [], "gouge_points": []}
    if target is None or np is None:
        return out
    h = np.asarray(material.heights, dtype=float)
    top = np.asarray(target.get("top"), dtype=float)
    present = np.isfinite(top)
    if not present.any():
        return out
    dev = np.where(present, h - np.where(present, top, 0.0), np.nan)   # + sobra, − invasão
    res = float(material.resolution)

    def worst(values: Any, sign: float) -> list[dict[str, Any]]:
        flat = np.where(np.isfinite(values), values * sign, -np.inf).ravel()
        n = int(min(MAX_REPORTED_POINTS, np.sum(flat > tol)))
        if n <= 0:
            return []
        idx = np.argpartition(-flat, n - 1)[:n]
        idx = idx[np.argsort(-flat[idx])]
        nx = int(material.nx)
        items = []
        for k in idx:
            iy, ix = divmod(int(k), nx)
            items.append({"x": float(material.xmin + ix * res), "y": float(material.ymin + iy * res),
                          "z": float(h[iy, ix]), "value": round(float(flat[k]), 4)})
        return items

    out["max_stock"] = max(0.0, float(np.nanmax(dev)))
    out["max_gouge"] = max(0.0, float(-np.nanmin(dev)))
    out["stock_points"] = worst(dev, 1.0)
    out["gouge_points"] = worst(dev, -1.0)
    return out


def _lathe_deviation(material: Any, part_shape: Any, tol: float, target: Any = None) -> dict[str, Any]:
    if target is None:
        target = simcompare.lathe_target(material, part_shape)
    comp = simcompare.classify_lathe(material, target, tol) if target is not None else None
    out: dict[str, Any] = {"stats": dict(comp["stats"]) if comp else {}, "max_stock": 0.0,
                           "max_gouge": 0.0, "stock_points": [], "gouge_points": []}
    if target is None:
        return out
    nz = int(material.nz)
    zmin, zmax = float(material.zmin), float(material.zmax)
    stock_items: list[dict[str, Any]] = []
    gouge_items: list[dict[str, Any]] = []
    for i in range(nz):
        po = float(target["outer"][i])
        pi = float(target["inner"][i])
        if po <= 0.0 and pi <= 0.0:
            continue
        z = zmin + (zmax - zmin) * i / max(1, nz - 1)
        ro, ri = float(material.outer[i]), float(material.inner[i])
        left = max(ro - po, pi - ri if pi > 0.0 else 0.0)        # sobra radial
        gouge = max(po - ro, ri - pi)                             # invasão radial
        if left > tol:
            stock_items.append({"z": z, "radius": ro, "value": round(left, 4)})
        if gouge > tol:
            gouge_items.append({"z": z, "radius": ro, "value": round(gouge, 4)})
        out["max_stock"] = max(out["max_stock"], left)
        out["max_gouge"] = max(out["max_gouge"], gouge)
    out["stock_points"] = sorted(stock_items, key=lambda d: -d["value"])[:MAX_REPORTED_POINTS]
    out["gouge_points"] = sorted(gouge_items, key=lambda d: -d["value"])[:MAX_REPORTED_POINTS]
    return out


def deviation(material: Any, part_shape: Any, tolerance: float, *, target: Any = None) -> dict[str, Any]:
    """Sobra/invasão em mm do material simulado contra a peça (alvo pode vir em cache)."""
    if isinstance(material, simmat.LatheRemoval):
        return _lathe_deviation(material, part_shape, tolerance, target)
    return _heightmap_deviation(material, part_shape, tolerance, target)


def fixture_issues(points: list[dict[str, Any]], context_fn: Any, setup: Any, *, stride: int = 1,
                   progress: Any = None) -> list[dict[str, Any]]:
    """Colisões de corte/haste/suporte com as fixações do setup (fresa)."""
    fixture = fixture_compound(setup)
    if fixture is None or not points:
        return []
    from . import pathcheck

    def fctx(i: int) -> dict[str, Any]:
        return dict(context_fn(i), part_shape=fixture)

    scanner = pathcheck.PathCollisionScanner(points, fctx, part_shape=fixture, stride=max(1, int(stride)),
                                             progress=progress)
    out = []
    for it in scanner.scan():
        if it.get("kind") in ("cut", "shank", "holder"):
            item = dict(it)
            item["target"] = "fixação"
            item["label"] = f"Fixação: {it.get('label', '')}"
            out.append(item)
    return out


def simulate(operations: list[Any], *, resolution: float = DEFAULT_RESOLUTION,
             tolerance: float = DEFAULT_TOLERANCE, check_collisions: bool = False,
             collision_stride: int = 1) -> SimulationResult:
    """Simula as operações (na ordem) e compara o bruto final com a peça."""
    ops = [o for o in operations if o is not None and not getattr(o, "Suppressed", False)]
    result = SimulationResult(operations=ops, tolerance=max(0.0, float(tolerance)))
    if not ops:
        result.warnings.append("Nenhuma operação para simular.")
        return result
    points, contexts = combined_points(ops)
    result.points = points
    first = contexts[0]
    result.family = first["family"]
    if not points:
        result.warnings.append("As operações não têm trajetória gerada.")
        return result
    try:
        material = _new_material(first, resolution)
    except Exception as exc:
        material = None
        result.warnings.append(f"Não foi possível criar o bruto da simulação: {exc}")
    if material is None:
        if not result.warnings:
            result.warnings.append("O setup não tem bruto para simular.")
        return result
    result.material = material
    apply_points(material, points, contexts)
    result.warnings.extend(str(w) for w in (material.warnings or []))
    part = first.get("part_shape")
    if part is not None:
        if result.family == "turning":
            dev = _lathe_deviation(material, part, result.tolerance)
        else:
            dev = _heightmap_deviation(material, part, result.tolerance)
        result.stats = dev["stats"]
        result.max_stock = float(dev["max_stock"])
        result.max_gouge = float(dev["max_gouge"])
        result.stock_points = dev["stock_points"]
        result.gouge_points = dev["gouge_points"]
    else:
        result.warnings.append("O setup não tem modelo: comparação com a peça indisponível.")
    if check_collisions:
        from . import pathcheck
        scanner = pathcheck.PathCollisionScanner(
            points, lambda i: contexts[max(0, min(len(contexts) - 1, int(points[i].get("source_op", 0) or 0)))],
            part_shape=part, stride=max(1, int(collision_stride)))
        try:
            result.collisions = [it for it in scanner.scan() if it.get("kind") in ("shank", "holder")]
        except Exception as exc:
            result.warnings.append(f"Checagem de colisão falhou: {exc}")
    if check_collisions and result.family == "milling":
        try:
            result.collisions.extend(fixture_issues(
                points, lambda i: contexts[max(0, min(len(contexts) - 1, int(points[i].get("source_op", 0) or 0)))],
                first.get("setup"), stride=collision_stride))
        except Exception as exc:
            result.warnings.append(f"Checagem de colisão com fixações falhou: {exc}")
    return result


def fixture_compound(setup: Any) -> Any:
    """Sólidos das fixações do setup (globais), ou None."""
    try:
        from ..toolpath.fixtures import fixture_zones
        shapes = [z["shape"] for z in fixture_zones(setup) if z.get("shape") is not None]
    except Exception:
        return None
    if not shapes:
        return None
    import Part
    return shapes[0] if len(shapes) == 1 else Part.makeCompound(shapes)
