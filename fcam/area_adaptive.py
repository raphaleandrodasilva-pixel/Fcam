"""Adaptador para o ``area.Adaptive2d`` nativo do FreeCAD (P5).

O algoritmo C++ de Adaptive Clearing do módulo CAM do FreeCAD é usado de
verdade quando disponível. O Fcam só traduz polígonos neutros (listas de
pontos XY) para a API do ``area`` e converte as curvas de volta para
segmentos de corte/ligação; se o módulo não existir, quem chama usa o
algoritmo próprio com aviso.
"""

from __future__ import annotations

import math
from typing import Any


class AreaUnavailable(RuntimeError):
    """``area.Adaptive2d`` não está disponível nesta instalação."""


class AreaExecutionError(RuntimeError):
    """``area.Adaptive2d`` recusou ou falhou ao processar a região."""


def _module() -> Any:
    try:
        import area  # type: ignore
    except Exception as exc:  # pragma: no cover - ambiente sem o módulo
        raise AreaUnavailable(f"módulo area do FreeCAD indisponível: {exc}") from exc
    if not hasattr(area, "Adaptive2d") or not hasattr(area, "AdaptiveOperationType"):
        raise AreaUnavailable("esta versão do FreeCAD não expõe area.Adaptive2d.")
    return area


def available() -> bool:
    try:
        _module()
        return True
    except AreaUnavailable:
        return False


def _clean_loop(points: Any, tol: float = 1e-5) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for p in points or []:
        try:
            x, y = float(p[0]), float(p[1])
        except Exception:
            continue
        if not (math.isfinite(x) and math.isfinite(y)):
            continue
        if not out or math.hypot(x - out[-1][0], y - out[-1][1]) > tol:
            out.append((x, y))
    if len(out) > 1 and math.hypot(out[0][0] - out[-1][0], out[0][1] - out[-1][1]) <= tol:
        out.pop()
    return out


def _to_loops(loops: list[list[tuple[float, float]]]) -> list[list[list[float]]]:
    out: list[list[list[float]]] = []
    for loop in loops:
        clean = _clean_loop(loop)
        if len(clean) >= 3 and abs(_signed_area(clean)) > 1e-9:
            out.append([[x, y] for x, y in clean])
    return out


def _signed_area(points: list[tuple[float, float]]) -> float:
    area = 0.0
    n = len(points)
    for i in range(n):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % n]
        area += x1 * y2 - x2 * y1
    return area / 2.0


def _stock_rect(loop: list[tuple[float, float]], margin: float) -> list[list[float]]:
    xs = [p[0] for p in loop]
    ys = [p[1] for p in loop]
    xmin, xmax, ymin, ymax = min(xs) - margin, max(xs) + margin, min(ys) - margin, max(ys) + margin
    return [[xmin, ymin], [xmax, ymin], [xmax, ymax], [xmin, ymax]]


def compute_adaptive_paths(
    boundary: list[tuple[float, float]],
    islands: list[list[tuple[float, float]]] | None = None,
    *,
    tool_diameter: float,
    stepover_factor: float,
    tolerance: float = 0.01,
    stock_to_leave: float = 0.0,
    helix_diameter: float | None = None,
    helix_min_diameter: float | None = None,
    keep_tool_down_ratio: float = 3.0,
    force_inside_out: bool = False,
    finishing_profile: bool = False,
    cleared_area: list[list[tuple[float, float]]] | None = None,
    op_type: str = "ClearingInside",
    progress: Any = None,
) -> dict[str, Any]:
    """Executa ``area.Adaptive2d`` e devolve curvas categorizadas em XY.

    ``boundary`` é o contorno externo da região a remover (ClearingInside);
    ``islands`` são ilhas internas preservadas. O bruto passado ao C++ é
    apenas uma caixa que contém o contorno com folga (usado para recorte).
    """
    area_mod = _module()
    if tool_diameter <= 0.0:
        raise AreaExecutionError("Diâmetro de ferramenta inválido para area.Adaptive2d.")
    if not (0.01 <= float(stepover_factor) <= 0.95):
        raise AreaExecutionError("Stepover fora da faixa aceita pelo area.Adaptive2d.")
    outer = _clean_loop(boundary)
    if len(outer) < 3 or abs(_signed_area(outer)) <= 1e-9:
        raise AreaExecutionError("Contorno externo degenerado para área Adaptive.")
    loops = [outer] + [lp for lp in (_clean_loop(i) for i in (islands or []))
                       if len(lp) >= 3 and abs(_signed_area(lp)) > 1e-9]
    # O contorno externo e as ilhas são passados como geometria (path2d) e uma
    # caixa envolvente folgada como "bruto" (stock2d). O Adaptive2d recorta e
    # aplica raio da ferramenta + sobremetal.
    path2d = _to_loops(loops)
    if not path2d:
        raise AreaExecutionError("Nenhum polígono válido para área Adaptive.")
    stock2d = [_stock_rect(outer, max(10.0, tool_diameter * 2.0))]
    cleared2d = _to_loops([_clean_loop(c) for c in (cleared_area or [])])
    try:
        op_enum = getattr(area_mod.AdaptiveOperationType, str(op_type))
    except Exception:
        op_enum = area_mod.AdaptiveOperationType.ClearingInside
    a2d = area_mod.Adaptive2d()
    a2d.stepOverFactor = float(stepover_factor)
    a2d.toolDiameter = float(tool_diameter)
    helix_d = float(helix_diameter or tool_diameter * 0.8)
    helix_min = float(helix_min_diameter or max(0.5, tool_diameter * 0.1))
    a2d.helixRampTargetDiameter = max(0.2, helix_d)
    a2d.helixRampMinDiameter = max(0.1, min(helix_min, helix_d))
    a2d.keepToolDownDistRatio = max(0.0, float(keep_tool_down_ratio))
    a2d.stockToLeave = max(0.0, float(stock_to_leave))
    a2d.tolerance = max(0.001, float(tolerance))
    a2d.forceInsideOut = bool(force_inside_out)
    a2d.finishingProfile = bool(finishing_profile)
    a2d.opType = op_enum
    aborted: list[BaseException] = []

    def _on_progress(_paths: Any) -> bool:
        # Chamado pelo C++ a cada trecho: mantém a interface viva e permite
        # cancelar (devolver True interrompe o Adaptive2d).
        if progress is None:
            return False
        try:
            progress()
            return False
        except BaseException as exc:  # cancelamento pelo usuário
            aborted.append(exc)
            return True

    try:
        results = list(a2d.Execute(stock2d, path2d, cleared2d, _on_progress))
    except Exception as exc:
        if aborted:
            raise aborted[0]
        raise AreaExecutionError(f"area.Adaptive2d falhou: {exc}") from exc
    if aborted:
        raise aborted[0]
    if not results:
        raise AreaExecutionError("area.Adaptive2d não devolveu resultados.")

    motion = getattr(area_mod, "AdaptiveMotionType", None)
    cutting = getattr(motion, "Cutting", 0) if motion is not None else 0
    link_clear = getattr(motion, "LinkClear", 1) if motion is not None else 1
    link_not_clear = getattr(motion, "LinkNotClear", 2) if motion is not None else 2
    parsed: list[dict[str, Any]] = []
    for res in results:
        flags = {
            "start_point_not_found": bool(getattr(res, "StartPointNotFound", False)),
            "lead_path_failed": bool(getattr(res, "LeadPathFailed", False)),
            "uncleared_area_remains": bool(getattr(res, "UnclearedAreaRemains", False)),
            "too_many_failed_engagements": bool(getattr(res, "TooManyFailedEngagements", False)),
            "failed_finishing_pass": bool(getattr(res, "FailedToSetUpFinishingPass", False)),
        }
        paths: list[dict[str, Any]] = []
        for item in list(getattr(res, "AdaptivePaths", []) or []):
            try:
                mtype, raw_pts = item[0], item[1]
            except Exception:
                continue
            pts: list[tuple[float, float]] = []
            for p in raw_pts or []:
                try:
                    x, y = float(p[0]), float(p[1])
                except Exception:
                    continue
                if math.isfinite(x) and math.isfinite(y):
                    pts.append((x, y))
            if not pts:
                continue
            if mtype == cutting:
                kind = "cut"
            elif mtype == link_clear:
                kind = "link_clear"
            elif mtype == link_not_clear:
                kind = "link_not_clear"
            else:
                kind = "link_clear"
            paths.append({"kind": kind, "points": pts})
        start = getattr(res, "StartPoint", None)
        helix_pt = getattr(res, "HelixCenterPoint", None)
        try:
            start_xy = [float(start[0]), float(start[1])] if start is not None else None
        except Exception:
            start_xy = None
        try:
            helix_xy = [float(helix_pt[0]), float(helix_pt[1])] if helix_pt is not None else None
        except Exception:
            helix_xy = None
        parsed.append({
            "start": start_xy,
            "helix_center": helix_xy,
            "return_motion": int(getattr(res, "ReturnMotionType", 0) or 0),
            "cleared_area": float(getattr(res, "ClearedArea", 0.0) or 0.0),
            "flags": flags,
            "paths": paths,
        })
    if not any(r["paths"] for r in parsed):
        raise AreaExecutionError(
            "area.Adaptive2d não encontrou ponto de entrada seguro (verifique espaço para a ferramenta)."
        )
    return {"backend": "area", "results": parsed}
