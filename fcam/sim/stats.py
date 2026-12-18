"""Estatísticas da trajetória para simulação/tempos (núcleo, sem GUI).

Substitui a janela 2D legada ``fcam/simulation.py``: a simulação visual é a
3D em ``fcam/sim/playback.py``; aqui ficam só os números usados por testes,
tempos e relatórios.
"""

from __future__ import annotations

from typing import Any

from .. import operation_params as op
from ..toolpath import operation_toolpath, stock_context_for_setup


def _dist(a: dict[str, Any], b: dict[str, Any]) -> float:
    return ((float(a.get("x", 0.0)) - float(b.get("x", 0.0))) ** 2 +
            (float(a.get("y", 0.0)) - float(b.get("y", 0.0))) ** 2 +
            (float(a.get("z", 0.0)) - float(b.get("z", 0.0))) ** 2) ** 0.5


def simulate_operation(operation: Any) -> dict[str, Any]:
    """Calcula estatísticas e valida rápido/retração da trajetória gerada."""
    data = operation_toolpath(operation)
    moves = data.get("moves") if isinstance(data, dict) else None
    result: dict[str, Any] = {
        "ok": False, "error": "", "moves": moves if isinstance(moves, list) else [],
        "move_count": 0, "cut_length": 0.0, "rapid_length": 0.0, "plunge_length": 0.0,
        "ramp_length": 0.0, "duration_s": 0.0, "levels": [], "warnings": [],
        "rapid_below_retract": False,
        "retract_policy": data.get("retract_policy") if isinstance(data, dict) else None,
        "retract_policy_applied": bool(data.get("retract_policy_applied", False)) if isinstance(data, dict) else False,
        "link_counts": dict(data.get("link_counts") or {}) if isinstance(data, dict) else {},
    }
    if not isinstance(moves, list) or not moves:
        result["error"] = "A operação não tem trajetória gerada para simular."
        return result
    setup = getattr(operation, "Setup", None)
    ctx = stock_context_for_setup(setup)
    params = op.merge_parameters(operation.Proxy.get_parameters(operation))
    heights = op.resolved_heights(params, ctx, setup)
    retract = float(heights.get("retract", 0.0))
    tool_obj = getattr(operation, "Tool", None)
    try:
        tool = tool_obj.Proxy.get_tool_data(tool_obj) if tool_obj is not None else {}
    except Exception:
        tool = {}
    cutting = params.get("cutting", {})
    feed_rate = max(1.0, op.effective_feed_rate(params, tool))
    plunge_feed = max(1.0, float(cutting.get("plunge_feed", 0.0)) or feed_rate * 0.5)
    ramp_feed = max(1.0, float(cutting.get("ramp_feed", 0.0)) or feed_rate * 0.6)
    rapid_feed = 5000.0
    cut_len = rapid_len = plunge_len = ramp_len = 0.0
    duration = 0.0
    for prev, cur in zip(moves, moves[1:]):
        seg = _dist(prev, cur)
        typ = str(cur.get("type", "cut"))
        if typ == "dwell":
            duration += max(0.0, float(cur.get("seconds", 0.0) or 0.0))
            continue
        if typ == "rapid":
            rapid_len += seg
            duration += seg / rapid_feed * 60.0
            if float(cur.get("z", 0.0)) < retract - 1e-4:
                result["rapid_below_retract"] = True
        elif typ == "retract":
            duration += seg / rapid_feed * 60.0
        elif typ in ("plunge", "tap"):
            plunge_len += seg
            duration += seg / plunge_feed * 60.0
        elif typ == "ramp":
            ramp_len += seg
            duration += seg / ramp_feed * 60.0
        else:
            cut_len += seg
            duration += seg / feed_rate * 60.0
    link_unsafe = int((result.get("link_counts") or {}).get("UNSAFE", 0) or 0)
    result.update({
        "ok": (not result["rapid_below_retract"]) and link_unsafe == 0,
        "move_count": len(moves),
        "cut_length": round(cut_len, 3),
        "rapid_length": round(rapid_len, 3),
        "plunge_length": round(plunge_len, 3),
        "ramp_length": round(ramp_len, 3),
        "duration_s": round(duration, 2),
        "levels": data.get("levels", []),
        "warnings": list(data.get("warnings", []) or []),
        "tool": {
            "name": tool.get("name", ""), "diameter": float(tool.get("diameter", 0.0)),
            "radius": float(tool.get("diameter", 0.0)) / 2.0,
        },
    })
    if result["rapid_below_retract"]:
        result["error"] = "Rápido abaixo do plano de retração detectado na simulação."
    elif link_unsafe:
        result["error"] = (
            f"{link_unsafe} ligação(ões) UNSAFE detectada(s) na verificação de colisão das ligações."
        )
    return result
