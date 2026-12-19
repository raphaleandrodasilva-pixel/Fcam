"""Contrato das estratégias CAM.

Toda estratégia é registrada aqui (tipo de operação → função) e o que ela
devolve passa por ``normalize_result`` antes do validador central:

    StrategyInput  →  estratégia  →  resultado normalizado  →  validador

Migração gradual: as estratégias ainda recebem ``(operation, doc)``; o
``StrategyInput`` já reúne a entrada padronizada (ferramenta, parâmetros
mesclados, contexto do bruto, alturas, geometria) para as que forem migradas.
"""

from __future__ import annotations

import importlib
import math
from dataclasses import dataclass, field
from typing import Any, Callable

from .errors import ToolpathError

# Tipos de movimento conhecidos (fresamento, furação, torno e fio).
MOVE_TYPES = frozenset({
    "rapid", "cut", "plunge", "retract", "link", "ramp", "lead_in", "lead_out",
    "dwell", "tap", "program_stop", "thread_pass", "feed", "line", "arc", "start",
})

E_CONTRACT = "E_CONTRACT"
W_CONTRACT_TYPE = "W_CONTRACT_TYPE"

# tipo de operação → (módulo relativo ao pacote fcam, função)
_REGISTRY: dict[str, tuple[str, str]] = {
    "mill_contour_2d": ("fcam.toolpath.contour", "generate_contour_toolpath"),
    "mill_chamfer_2d": ("fcam.toolpath.contour", "generate_contour_toolpath"),
    "mill_slot": ("fcam.toolpath.contour", "generate_contour_toolpath"),
    "mill_face": ("fcam.toolpath.face", "generate_face_toolpath"),
    "mill_pocket_2d": ("fcam.toolpath.pocket", "generate_pocket_toolpath"),
    "mill_drill": ("fcam.toolpath.drill", "generate_drill_toolpath"),
    "mill_bore": ("fcam.strategies_extra", "generate_bore_toolpath"),
    "mill_circle": ("fcam.strategies_extra", "generate_circle_toolpath"),
    "mill_thread": ("fcam.strategies_extra", "generate_thread_toolpath"),
    "mill_trace": ("fcam.strategies_extra", "generate_trace_toolpath"),
    "mill_engrave": ("fcam.strategies_extra", "generate_engrave_toolpath"),
    "mill_adaptive": ("fcam.strategies_extra", "generate_adaptive_toolpath"),
    "mill_3d_parallel": ("fcam.mill3d.toolpath", "generate_parallel_toolpath"),
    "mill_3d_waterline": ("fcam.mill3d.toolpath", "generate_waterline_toolpath"),
    "mill_3d_roughing": ("fcam.mill3d.toolpath", "generate_roughing_toolpath"),
}
for _k in ("mill_3d_horizontal", "mill_3d_scallop", "mill_3d_pencil", "mill_3d_rest"):
    _REGISTRY[_k] = ("fcam.mill3d.toolpath", "generate_d5_toolpath")
for _k in ("mill_3d_steep_shallow", "mill_3d_spiral", "mill_3d_radial",
           "mill_3d_ramp", "mill_3d_project", "mill_3d_pocket"):
    _REGISTRY[_k] = ("fcam.mill3d.strategies", "generate_d6_toolpath")


def register_strategy(kind: str, module: str, func: str) -> None:
    """Registra (ou troca) a estratégia de um tipo de operação."""
    _REGISTRY[str(kind)] = (module, func)


def strategy_for(kind: str) -> Callable[[Any, Any], dict[str, Any]]:
    """Função geradora do tipo; famílias torno/fio têm um despachante próprio."""
    kind = str(kind or "")
    if kind in _REGISTRY:
        mod, fn = _REGISTRY[kind]
    elif kind.startswith("wire_"):
        mod, fn = "fcam.wire.toolpath", "generate_wire_toolpath"
    elif kind.startswith("lathe_"):
        mod, fn = "fcam.lathe.toolpath", "generate_lathe"
    else:
        from .. import operations
        raise ToolpathError(
            f"A geração de trajetória para “{operations.op_type_label(kind)}” ainda não foi implementada nesta família."
        )
    return getattr(importlib.import_module(mod), fn)


def registered_kinds() -> list[str]:
    return sorted(_REGISTRY)


@dataclass
class StrategyInput:
    """Entrada padronizada de uma estratégia."""
    kind: str
    operation: Any
    doc: Any
    setup: Any
    tool: dict[str, Any]
    params: dict[str, Any]
    ctx: dict[str, Any]
    heights: dict[str, float]
    geometry: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_operation(cls, operation: Any, doc: Any | None = None) -> "StrategyInput":
        from .. import operation_params as op
        from .geometry import stock_context_for_setup
        doc = doc or operation.Document
        setup = getattr(operation, "Setup", None)
        tool_obj = getattr(operation, "Tool", None)
        tool = tool_obj.Proxy.get_tool_data(tool_obj) if tool_obj is not None else {}
        params = op.merge_parameters(operation.Proxy.get_parameters(operation))
        ctx = stock_context_for_setup(setup)
        heights = op.resolved_heights(params, ctx, setup)
        try:
            geometry = operation.Proxy.get_geometry(operation)
        except Exception:
            geometry = {}
        return cls(str(getattr(operation, "Kind", "") or ""), operation, doc, setup, tool or {},
                   params, ctx, heights, geometry if isinstance(geometry, dict) else {})


def _num(v: Any) -> bool:
    try:
        return math.isfinite(float(v))
    except (TypeError, ValueError):
        return False


def normalize_result(kind: str, raw: Any) -> dict[str, Any]:
    """Confere a estrutura e padroniza o resultado de uma estratégia.

    Estrutura inválida → ToolpathError [E_CONTRACT] (defeito da estratégia).
    Tipo de movimento desconhecido → aviso [W_CONTRACT_TYPE].
    """
    if not isinstance(raw, dict):
        raise ToolpathError(f"[{E_CONTRACT}] A estratégia {kind} não devolveu um resultado (dict).")
    moves = raw.get("moves")
    if not isinstance(moves, list):
        raise ToolpathError(f"[{E_CONTRACT}] A estratégia {kind} não devolveu a lista de movimentos.")
    unknown: set[str] = set()
    for idx, mv in enumerate(moves):
        if not isinstance(mv, dict) or "type" not in mv:
            raise ToolpathError(f"[{E_CONTRACT}] Movimento {idx + 1} de {kind} sem tipo.")
        for key in ("x", "y", "z"):
            if key in mv and not isinstance(mv[key], (int, float)):
                if not _num(mv[key]):
                    raise ToolpathError(f"[{E_CONTRACT}] Movimento {idx + 1} de {kind}: {key} não numérico.")
                mv[key] = float(mv[key])
        if str(mv["type"]) not in MOVE_TYPES:
            unknown.add(str(mv["type"]))
    res = dict(raw)
    res.setdefault("kind", kind)
    warns = res.get("warnings")
    res["warnings"] = [str(w) for w in warns] if isinstance(warns, (list, tuple)) else ([] if warns is None else [str(warns)])
    if unknown:
        res["warnings"].append(f"[{W_CONTRACT_TYPE}] Tipos de movimento não reconhecidos: {', '.join(sorted(unknown))}.")
    try:
        res["passes"] = int(res.get("passes", 0) or 0)
    except (TypeError, ValueError):
        res["passes"] = 0
    try:
        res["cut_length"] = float(res.get("cut_length", 0.0) or 0.0)
    except (TypeError, ValueError):
        res["cut_length"] = 0.0
    lv = res.get("levels")
    res["levels"] = [float(z) for z in lv if _num(z)] if isinstance(lv, (list, tuple)) else []
    res["contract"] = 1
    return res
