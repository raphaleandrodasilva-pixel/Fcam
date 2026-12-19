"""Interpolação de movimentos (retas, arcos G2/G3 e hélices) e escolha por clique."""

from __future__ import annotations

import math
from typing import Any, Callable


def _num(d: dict[str, Any], key: str, default: float = 0.0) -> float:
    try:
        return float(d.get(key, default) or 0.0)
    except (TypeError, ValueError):
        return default


def point_on_move(move: dict[str, Any], previous: dict[str, Any], t: float,
                  origin: tuple[float, float, float] = (0.0, 0.0, 0.0)) -> tuple[float, float, float]:
    """Ponto (X,Y,Z globais) no parâmetro t (0..1) do movimento."""
    t = max(0.0, min(1.0, float(t)))
    x0, y0, z0 = _num(previous, "x"), _num(previous, "y"), _num(previous, "z")
    x1, y1, z1 = _num(move, "x"), _num(move, "y"), _num(move, "z")
    ox, oy, oz = origin
    mtype = str(move.get("type", "cut"))
    arc_meta = str(move.get("arc", ""))
    is_arc = bool(arc_meta) or mtype in ("arc_cw", "arc_ccw")
    if is_arc and ("i" in move or "j" in move or "k" in move):
        i, j, k = _num(move, "i"), _num(move, "j"), _num(move, "k")
        plane = str(move.get("plane") or move.get("arc_plane") or "").upper()
        if plane not in ("G17", "G18", "G19"):
            if "k" in move and "j" not in move:
                plane = "G18"  # torno: X(raio)/Z
            elif "k" in move and "i" not in move:
                plane = "G19"  # fresamento: Y/Z
            else:
                plane = "G17"
        ccw = arc_meta in ("arc_ccw", "ccw", "G03") or mtype == "arc_ccw"
        if plane == "G18":
            cx, cy, cz = x0 + i, y0, z0 + k
            v0 = (x0 - cx, z0 - cz)
            v1 = (x1 - cx, z1 - cz)
            a0 = math.atan2(v0[1], v0[0])
            a1 = math.atan2(v1[1], v1[0])
            r = math.hypot(v0[0], v0[1])
            if r <= 1e-9:
                return (x1 + ox, y1 + oy, z1 + oz)
            if ccw:
                while a1 <= a0 + 1e-9:
                    a1 += 2.0 * math.pi
            else:
                while a1 >= a0 - 1e-9:
                    a1 -= 2.0 * math.pi
            a = a0 + (a1 - a0) * t
            return (cx + r * math.cos(a) + ox, cy + oy,
                    cz + r * math.sin(a) + oz)
        if plane == "G19":
            cx, cy, cz = x0, y0 + j, z0 + k
            v0 = (y0 - cy, z0 - cz)
            v1 = (y1 - cy, z1 - cz)
            a0 = math.atan2(v0[1], v0[0])
            a1 = math.atan2(v1[1], v1[0])
            r = math.hypot(v0[0], v0[1])
            if r <= 1e-9:
                return (x1 + ox, y1 + oy, z1 + oz)
            if ccw:
                while a1 <= a0 + 1e-9:
                    a1 += 2.0 * math.pi
            else:
                while a1 >= a0 - 1e-9:
                    a1 -= 2.0 * math.pi
            a = a0 + (a1 - a0) * t
            return (x0 + (x1 - x0) * t + ox, cy + r * math.cos(a) + oy,
                    cz + r * math.sin(a) + oz)
        cx, cy, cz = x0 + i, y0 + j, z0
        v0 = (x0 - cx, y0 - cy)
        v1 = (x1 - cx, y1 - cy)
        a0 = math.atan2(v0[1], v0[0])
        a1 = math.atan2(v1[1], v1[0])
        r = math.hypot(v0[0], v0[1])
        if r <= 1e-9:
            return (x1 + ox, y1 + oy, z1 + oz)
        if ccw:
            while a1 <= a0 + 1e-9:
                a1 += 2.0 * math.pi
        else:
            while a1 >= a0 - 1e-9:
                a1 -= 2.0 * math.pi
        a = a0 + (a1 - a0) * t
        return (cx + r * math.cos(a) + ox, cy + r * math.sin(a) + oy,
                z0 + (z1 - z0) * t + oz)
    return (x0 + (x1 - x0) * t + ox, y0 + (y1 - y0) * t + oy, z0 + (z1 - z0) * t + oz)


def _is_arc(move: dict[str, Any]) -> bool:
    return bool(str(move.get("arc", ""))) or str(move.get("type", "")) in ("arc_cw", "arc_ccw")


def _arc_steps(move: dict[str, Any], previous: dict[str, Any], base_steps: int = 48) -> int:
    mtype = str(move.get("type", "cut"))
    arc_meta = str(move.get("arc", ""))
    if not _is_arc(move):
        return 1
    if "k" in move or "i" in move:
        pass
    # hélices/arcos: passos suficientes para manter a curva suave
    return max(8, int(base_steps))


def _expand_thread_moves(operation: Any, moves: list[dict[str, Any]], data: dict[str, Any]) -> list[dict[str, Any]]:
    """Converte thread_pass (G76) no movimento real da ferramenta para a simulação.

    No torno quem gira é a peça: a ferramenta entra até a profundidade final e
    corre ao longo de Z. Cada ponto leva os dados da rosca (passo, entradas,
    ângulo) para a remoção desenhar o filete helicoidal.
    """
    out: list[dict[str, Any]] = []
    for mv in moves:
        if str(mv.get("type", "")) != "thread_pass":
            out.append(mv)
            continue
        pitch = max(0.05, _num(mv, "thread_pitch", _num(data, "thread_pitch", 1.5)))
        length = _num(data, "thread_length", abs(_num(mv, "z")))
        starts = max(1, int(_num(data, "thread_starts", 1)))
        mode = str(mv.get("thread_mode", data.get("thread_mode", "external")) or "external")
        angle = _num(mv, "thread_angle", 60.0) or 60.0
        height = _num(mv, "thread_height", 0.6134 * pitch) or 0.6134 * pitch
        r_cut = _num(mv, "x")
        z_end = _num(mv, "z")
        z_start = z_end + length
        meta = {"pitch": pitch, "starts": starts, "angle": angle, "mode": mode,
                "z0": min(z_start, z_end), "z1": max(z_start, z_end), "r_cut": r_cut, "height": height}
        out_r = r_cut + 2.0 * height if mode != "internal" else max(0.0, r_cut - 2.0 * height)
        feed = mv.get("feed", pitch)
        out.append({"type": "rapid", "x": out_r, "y": 0.0, "z": z_start})
        out.append({"type": "cut", "x": r_cut, "y": 0.0, "z": z_start, "feed": feed, "thread": meta})
        out.append({"type": "cut", "x": r_cut, "y": 0.0, "z": z_end, "feed": feed, "thread": meta})
        out.append({"type": "retract", "x": out_r, "y": 0.0, "z": z_end})
    return out


def build_path(operation: Any, moves: list[dict[str, Any]] | None = None,
               origin: list[float] | None = None, arc_steps: int = 48) -> dict[str, Any]:
    """Devolve segmentos lineares (WCS e globais), pontos e metadados para UI."""
    from ..toolpath import operation_toolpath

    data = operation_toolpath(operation) if moves is None else {}
    if moves is None:
        moves = data.get("moves", [])
    moves = list(moves or [])
    if origin is None:
        origin = data.get("origin") or [0.0, 0.0, 0.0]
    origin_t = (float(origin[0]), float(origin[1]), float(origin[2]))
    if str(getattr(operation, "Kind", "") or "").startswith("lathe_thread"):
        moves = _expand_thread_moves(operation, moves, data)
    if not moves:
        return {"segments": [], "points": [], "moves": [], "origin": origin_t, "data": data}
    # Ponto inicial: recua no primeiro movimento ou primeiro ponto.
    first = moves[0]
    points: list[dict[str, Any]] = []
    segments: list[dict[str, Any]] = []
    prev = {"type": "start", "x": _num(first, "x"), "y": _num(first, "y"), "z": _num(first, "z")}
    # Se o primeiro movimento não parte do zero, cria um ponto inicial no primeiro destino.
    start_prev = dict(first)
    start_prev["type"] = "start"
    # usar origem do primeiro movimento (antes dele) em (0,0) não é necessário para clique
    prev = start_prev
    g_start = point_on_move(prev, prev, 0.0, origin_t)
    points.append({"index": 0, "x": g_start[0] - origin_t[0], "y": g_start[1] - origin_t[1],
                   "z": g_start[2] - origin_t[2],
                   "global": g_start, "move": -1, "t": 0.0, "type": "start"})
    for mi, mv in enumerate(moves):
        steps = 1
        if _is_arc(mv):
            steps = max(4, int(arc_steps))
        for i in range(1, steps + 1):
            t = i / steps
            g = point_on_move(mv, prev, t, origin_t)
            p_global_prev = point_on_move(mv, prev, 0.0, origin_t)
            wcs = (g[0] - origin_t[0], g[1] - origin_t[1], g[2] - origin_t[2])
            pt_item = {
                "index": len(points), "x": round(wcs[0], 6), "y": round(wcs[1], 6), "z": round(wcs[2], 6),
                "global": g, "move": mi, "t": t,
                "type": str(mv.get("type", "cut")), "feed": mv.get("feed"),
            }
            for extra_key in ("guide_upper", "guide_lower", "top_xy", "bottom_xy", "u", "v", "pass_index", "code",
                              "thread"):
                if extra_key in mv:
                    pt_item[extra_key] = mv.get(extra_key)
            points.append(pt_item)
            if len(points) >= 2:
                p0 = points[-2]
                segments.append({
                    "index": len(segments),
                    "a": p0["global"], "b": g,
                    "move": mi, "t0": p0.get("t", 0.0), "t1": t,
                    "type": str(mv.get("type", "cut")), "feed": mv.get("feed"),
                    "wcs_a": (p0["x"], p0["y"], p0["z"]),
                    "wcs_b": (round(wcs[0], 6), round(wcs[1], 6), round(wcs[2], 6)),
                    "p0": p0, "p1": points[-1],
                })
        prev = mv
    return {
        "segments": segments, "points": points, "moves": moves,
        "origin": origin_t, "data": data, "first_point": points[0] if points else None,
    }


def nearest_path_point(path: dict[str, Any], project_fn: Callable[[tuple[float, float, float]], tuple[float, float]],
                       click: tuple[float, float], max_px: float = 8.0) -> dict[str, Any] | None:
    """Acha o segmento mais próximo do clique (na projeção) e devolve o ponto interpolado."""
    best = None
    for seg in path.get("segments", []):
        try:
            s0 = project_fn(seg["a"])
            s1 = project_fn(seg["b"])
        except Exception:
            continue
        if s0 is None or s1 is None:
            continue
        dx, dy = s1[0] - s0[0], s1[1] - s0[1]
        L2 = dx * dx + dy * dy
        if L2 <= 1e-12:
            t = 0.0
        else:
            t = ((click[0] - s0[0]) * dx + (click[1] - s0[1]) * dy) / L2
            t = max(0.0, min(1.0, t))
        qx, qy = s0[0] + dx * t, s0[1] + dy * t
        dist = math.hypot(click[0] - qx, click[1] - qy)
        if best is None or dist < best["distance"]:
            a, b = seg["a"], seg["b"]
            wcs_a, wcs_b = seg["wcs_a"], seg["wcs_b"]
            wcs = tuple(wcs_a[k] + (wcs_b[k] - wcs_a[k]) * t for k in range(3))
            world = tuple(a[k] + (b[k] - a[k]) * t for k in range(3))
            best = {
                "distance": dist, "t": t, "segment": seg,
                "point": world, "wcs": wcs,
                "point_index": int(seg["p0"].get("index", 0)),
            }
    if best is None or best["distance"] > float(max_px):
        return None
    return best


_MOVE_INFO_CACHE: dict[Any, tuple[Any, tuple]] = {}


def _move_info_base(operation: Any) -> tuple:
    """Percurso, ferramenta e F/S da operação, com cache (a barra roda a cada quadro)."""
    from .. import operation_params as opp
    from ..toolpath import operation_toolpath

    tp = str(getattr(operation, "ToolpathJson", "") or "")
    prm = str(getattr(operation, "ParametersJson", "") or "")
    tool_obj = getattr(operation, "Tool", None)
    sig = (len(tp), tp[:64], tp[-64:], len(prm), hash(prm), str(getattr(operation, "Status", "")),
           getattr(tool_obj, "Name", None), hash(str(getattr(tool_obj, "Definition", "") or ""))
           if tool_obj is not None else None)
    key = getattr(operation, "Name", None) or id(operation)
    hit = _MOVE_INFO_CACHE.get(key)
    if hit is not None and hit[0] == sig:
        return hit[1]
    data = operation_toolpath(operation)
    tool = {}
    try:
        tool = tool_obj.Proxy.get_tool_data(tool_obj) if tool_obj is not None else {}
    except Exception:
        tool = {}
    params = opp.merge_parameters(operation.Proxy.get_parameters(operation))
    base = (data, tool, params, opp.effective_rpm(params, tool), opp.effective_feed_rate(params, tool))
    if len(_MOVE_INFO_CACHE) > 64:
        _MOVE_INFO_CACHE.clear()
    _MOVE_INFO_CACHE[key] = (sig, base)
    return base


def move_info(operation: Any, move_index: int, point_index: int, total_points: int) -> dict[str, Any]:
    """Dados da barra de informação V1/V2 (operação, ferramenta, ponto, tipo, F, S)."""
    data, tool, params, rpm, feed = _move_info_base(operation)
    moves = data.get("moves", []) if isinstance(data, dict) else []
    kind = str(getattr(operation, "Kind", "") or "")
    tool_obj = getattr(operation, "Tool", None)
    if kind.startswith("lathe_"):
        rows = tool.get("cutting_data") or []
        row = rows[0] if rows else {}
        feed = float(row.get("feed_per_rev", data.get("feed_per_rev", 0.2)) or 0.2)
        rpm = int(row.get("rpm", 0) or 0) or int(data.get("rpm", 0) or 0) or rpm
    if kind.startswith("wire_"):
        feed = float(params.get("passes", {}).get("wire_feed", 6.0) or 6.0)
        rpm = 0
        if not tool:
            wd = float(params.get("passes", {}).get("wire_diameter", 0.25) or 0.25)
            tool = {"name": f"Fio Ø{wd:g}", "diameter": wd, "number": 0}
    if move_index < 0:
        move_index = 0
    mv = moves[min(move_index, len(moves) - 1)] if moves else {}
    mtype = str(mv.get("type", "cut"))
    label = {
        "cut": "Corte", "rapid": "Rápido", "retract": "Rápido", "plunge": "Mergulho",
        "ramp": "Rampa", "lead_in": "Entrada", "lead_out": "Saída", "tap": "Rosca",
        "thread_pass": "Rosca", "dwell": "Temporização", "link": "Ligação",
    }.get(mtype, mtype.capitalize())
    tool_label = str(tool.get("name", getattr(tool_obj, "ToolName", "") if tool_obj is not None else "") or "—")
    return {
        "operation": str(getattr(operation, "Label", "Operação")),
        "family": "turning" if kind.startswith("lathe_") else ("wire" if kind.startswith("wire_") else "milling"),
        "tool": tool_label,
        "tool_number": int(getattr(tool_obj, "Number", tool.get("number", 0)) or 0),
        "tool_diameter": float(tool.get("diameter", 0.0) or 0.0),
        "point_index": int(point_index),
        "total_points": int(total_points),
        "move_index": int(move_index),
        "move_label": label,
        "feed": feed,
        "rpm": rpm,
        "kind": kind,
    }
