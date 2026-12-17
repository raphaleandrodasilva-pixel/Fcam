"""Estimativa de tempo de usinagem por operação e por setup."""

from __future__ import annotations

import math
from typing import Any

from . import operation_params as op
from .toolpath import operation_toolpath

RAPID_MM_PER_MIN = 6000.0


def format_duration(seconds: float) -> str:
    try:
        sec = max(0.0, float(seconds or 0.0))
    except (TypeError, ValueError):
        sec = 0.0
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(round(sec % 60))
    if s == 60:
        m += 1
        s = 0
    if m == 60:
        h += 1
        m = 0
    if h > 0:
        return f"{h}h {m:02d}min {s:02d}s"
    if m > 0:
        return f"{m}min {s:02d}s"
    return f"{s}s"


def _feed_rates(params: dict[str, Any], tool: dict[str, Any]) -> dict[str, float]:
    cutting = params.get("cutting", {}) if isinstance(params.get("cutting"), dict) else {}
    try:
        flutes = max(1, int(tool.get("flutes", 1) or 1))
    except Exception:
        flutes = 1
    rpm = float(cutting.get("rpm", 0.0) or 0.0)
    fpt = float(cutting.get("feed_per_tooth", 0.0) or 0.0)
    cut = rpm * flutes * fpt
    if cut <= 1e-6:
        cut = 800.0
    plunge = float(cutting.get("plunge_feed", 0.0) or 0.0) or cut * 0.5
    ramp = float(cutting.get("ramp_feed", 0.0) or 0.0) or cut * 0.6
    lead_in = float(cutting.get("lead_in_feed", 0.0) or 0.0) or cut
    lead_out = float(cutting.get("lead_out_feed", 0.0) or 0.0) or cut
    transition = float(cutting.get("transition_feed", 0.0) or 0.0) or cut
    retract = float(cutting.get("retract_feed", 0.0) or 0.0)
    return {
        "cut": max(1.0, cut), "plunge": max(1.0, plunge), "ramp": max(1.0, ramp),
        "lead_in": max(1.0, lead_in), "lead_out": max(1.0, lead_out),
        "transition": max(1.0, transition), "retract": max(0.0, retract),
    }


def estimate_moves_time(moves: list[dict[str, Any]], params: dict[str, Any],
                        tool: dict[str, Any]) -> dict[str, Any]:
    rates = _feed_rates(params, tool)
    seconds = 0.0
    cut_seconds = 0.0
    rapid_seconds = 0.0
    prev: dict[str, Any] | None = None
    for mv in moves or []:
        typ = str(mv.get("type", "cut"))
        if typ == "dwell":
            try:
                seconds += max(0.0, float(mv.get("seconds", 0.0) or 0.0))
            except (TypeError, ValueError):
                pass
            continue
        if prev is None:
            prev = mv
            continue
        dx = float(mv.get("x", 0.0)) - float(prev.get("x", 0.0))
        dy = float(mv.get("y", 0.0)) - float(prev.get("y", 0.0))
        dz = float(mv.get("z", 0.0)) - float(prev.get("z", 0.0))
        dist = math.sqrt(dx * dx + dy * dy + dz * dz)
        if typ in ("rapid", "retract"):
            if typ == "retract" and rates["retract"] > 1e-6:
                rate = rates["retract"]
            else:
                rate = RAPID_MM_PER_MIN
            t = dist / rate * 60.0
            seconds += t
            rapid_seconds += t
        elif typ in ("plunge", "tap"):
            t = dist / rates["plunge"] * 60.0
            seconds += t
            cut_seconds += t
        elif typ == "ramp":
            t = dist / rates["ramp"] * 60.0
            seconds += t
            cut_seconds += t
        elif typ == "lead_in":
            t = dist / rates["lead_in"] * 60.0
            seconds += t
            cut_seconds += t
        elif typ == "lead_out":
            t = dist / rates["lead_out"] * 60.0
            seconds += t
            cut_seconds += t
        elif typ == "link":
            t = dist / rates["transition"] * 60.0
            seconds += t
            cut_seconds += t
        else:
            t = dist / rates["cut"] * 60.0
            seconds += t
            cut_seconds += t
        prev = mv
    return {
        "seconds": round(seconds, 3),
        "cut_seconds": round(cut_seconds, 3),
        "rapid_seconds": round(rapid_seconds, 3),
        "moves": len(moves or []),
    }


def estimate_operation_time(operation: Any) -> dict[str, Any]:
    data = operation_toolpath(operation)
    moves = data.get("moves") if isinstance(data, dict) else []
    if not isinstance(moves, list) or not moves:
        return {"seconds": 0.0, "cut_seconds": 0.0, "rapid_seconds": 0.0, "moves": 0}
    tool_obj = getattr(operation, "Tool", None)
    try:
        tool = tool_obj.Proxy.get_tool_data(tool_obj) if tool_obj is not None else {}
    except Exception:
        tool = {}
    try:
        params = op.merge_parameters(operation.Proxy.get_parameters(operation))
    except Exception:
        params = {}
    out = estimate_moves_time(moves, params, tool)
    out["text"] = format_duration(out["seconds"])
    return out


def estimate_setup_time(setup: Any, operations_list: list[Any] | None = None) -> dict[str, Any]:
    from . import document as camdoc

    operations = list(operations_list or [])
    job = None
    for obj in getattr(setup, "InList", []) or []:
        if camdoc._is_job(obj):
            job = obj
            break
    if job is not None:
        operations = [o for o in camdoc.job_operations(job) if getattr(o, "Setup", None) is setup]
    entries: list[dict[str, Any]] = []
    total = 0.0
    for operation in operations:
        if getattr(operation, "Suppressed", False):
            continue
        est = estimate_operation_time(operation)
        sec = float(est.get("seconds", 0.0) or 0.0)
        total += sec
        entries.append({
            "label": str(getattr(operation, "Label", "Operação")),
            "kind": str(getattr(operation, "Kind", "")),
            "seconds": sec,
            "text": format_duration(sec),
        })
    return {"seconds": round(total, 3), "text": format_duration(total), "operations": entries}
