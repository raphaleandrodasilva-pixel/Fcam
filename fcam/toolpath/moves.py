"""Construção de movimentos: rápidos, ligações, rampas, abas e preparação da operação."""

from __future__ import annotations

from .. import tolerances as _tol

import math
from typing import Any

from .. import operation_params as op
from .errors import ToolpathError  # noqa: F401
from .geometry import stock_context_for_setup  # noqa: F401


def _mv(type_: str, x: float, y: float, z: float) -> dict[str, Any]:
    return {"type": type_, "x": round(float(x), 4), "y": round(float(y), 4), "z": round(float(z), 4)}


def _add_rapid(moves: list[dict[str, Any]], x: float, y: float, z: float) -> None:
    if moves:
        last = moves[-1]
        if (last["type"] == "rapid" and abs(last["x"] - x) < _tol.LINEAR and
                abs(last["y"] - y) < _tol.LINEAR and abs(last["z"] - z) < _tol.LINEAR):
            return
    moves.append(_mv("rapid", x, y, z))


def _add_move(moves: list[dict[str, Any]], type_: str, x: float, y: float, z: float) -> None:
    if moves:
        last = moves[-1]
        if abs(last["x"] - x) < 1e-5 and abs(last["y"] - y) < 1e-5 and abs(last["z"] - z) < 1e-5:
            return
    moves.append(_mv(type_, x, y, z))


def _add_arc_move(moves: list[dict[str, Any]], type_: str, x: float, y: float, z: float,
                  i: float, j: float, kind: str) -> None:
    """Movimento em arco (G02/G03) com I/J relativos ao ponto anterior."""
    mv = _mv(type_, x, y, z)
    mv.update({"arc": kind, "i": round(float(i), 4), "j": round(float(j), 4)})
    moves.append(mv)


def _add_guarded_link(moves: list[dict[str, Any]], x: float, y: float, z: float) -> None:
    """Ligação em avanço cujo trajeto o próprio gerador já provou livre
    (não é rebaixada a retração quando a verificação geral fica UNKNOWN)."""
    n = len(moves)
    _add_move(moves, "link", x, y, z)
    if len(moves) > n:
        moves[-1]["guarded"] = True


# ---------------------------------------------------------------------------
# Rampa acompanhando o percurso (sem sair do contorno)
# ---------------------------------------------------------------------------

def _path_segments(points: list[tuple[float, float]], closed: bool) -> list[tuple[tuple[float, float], tuple[float, float], float]]:
    segs = []
    n = len(points)
    count = n if closed else n - 1
    for i in range(count):
        a = points[i]
        b = points[(i + 1) % n]
        length = math.hypot(b[0] - a[0], b[1] - a[1])
        if length > _tol.EPS:
            segs.append((a, b, length))
    return segs


def _path_total_length(points: list[tuple[float, float]], closed: bool) -> float:
    return sum(seg[2] for seg in _path_segments(points, closed))


def _path_between(points: list[tuple[float, float]], closed: bool, start_dist: float,
                  span: float) -> list[tuple[float, float]]:
    """Pontos ao longo do percurso de start_dist até start_dist+span."""
    segs = _path_segments(points, closed)
    if not segs:
        return list(points[:1])
    total = sum(seg[2] for seg in segs)
    if total <= _tol.EPS:
        return [points[0]]
    if closed:
        start_dist = start_dist % total
        span = max(0.0, min(span, total))
    else:
        start_dist = max(0.0, min(total, start_dist))
        span = max(0.0, min(span, total - start_dist))
    # localiza o segmento inicial
    acc = 0.0
    seg_idx = 0
    offset = 0.0
    for i, (_a, _b, length) in enumerate(segs):
        if start_dist <= acc + length + 1e-12:
            seg_idx = i
            offset = max(0.0, start_dist - acc)
            break
        acc += length
    pts: list[tuple[float, float]] = []
    if span <= 1e-12:
        a, b, length = segs[seg_idx]
        t = min(1.0, max(0.0, offset / length))
        return [(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)]
    remaining = span
    guard = 0
    while remaining > _tol.EPS and guard < len(segs) * 4 + 10:
        guard += 1
        a, b, length = segs[seg_idx]
        avail = max(0.0, length - offset)
        take = min(remaining, avail)
        if not pts:
            t0 = min(1.0, max(0.0, offset / length))
            pts.append((a[0] + (b[0] - a[0]) * t0, a[1] + (b[1] - a[1]) * t0))
        t1 = min(1.0, max(0.0, (offset + take) / length))
        end_pt = (a[0] + (b[0] - a[0]) * t1, a[1] + (b[1] - a[1]) * t1)
        if not pts or math.hypot(end_pt[0] - pts[-1][0], end_pt[1] - pts[-1][1]) > 1e-7:
            pts.append(end_pt)
        remaining -= take
        if remaining <= _tol.EPS:
            break
        seg_idx += 1
        if seg_idx >= len(segs):
            if not closed:
                break
            seg_idx = 0
        offset = 0.0
    return pts


def _ramp_distance(drop: float, angle_deg: float, path_len: float, closed: bool) -> float:
    ang = math.radians(max(0.2, min(45.0, angle_deg)))
    dist = drop / max(math.tan(ang), _tol.POINT)
    max_span = path_len * (0.5 if closed else 0.85)
    return max(0.2, min(dist, max_span))


def _ramp_behind_closed(points: list[tuple[float, float]], closed: bool,
                        x: float, y: float) -> tuple[list[tuple[float, float]], float, float]:
    """Rotaciona o percurso para começar no vértice mais próximo de (x,y)."""
    if not points:
        return points, 0.0, 0.0
    if not closed:
        return points, 0.0, 0.0
    idx = min(range(len(points)), key=lambda i: (points[i][0] - x) ** 2 + (points[i][1] - y) ** 2)
    return points[idx:] + points[:idx], points[0][0], points[0][1]


def _append_path_ramp(moves: list[dict[str, Any]], path: list[tuple[float, float]], closed: bool,
                      z_from: float, z: float, ramp_type: str, angle: float,
                      ramp_length: float, tool_radius: float,
                      start_dist: float = 0.0) -> tuple[float, float, float, float, float, float]:
    """Desce de z_from até z acompanhando o percurso; depois corta o percurso a z.

    Devolve (x_fim, y_fim, x_anterior, y_anterior, comprimento_cortado, dist_fim).
    """
    total = _path_total_length(path, closed)
    if total <= _tol.EPS:
        return path[0][0], path[0][1], path[0][0], path[0][1], 0.0, 0.0
    drop = z_from - z
    cut_len = 0.0
    last_xy = path[0]
    prev_xy = path[0]
    if drop <= _tol.EPS:
        ramp_span = 0.0
    elif ramp_type == "none":
        ramp_span = 0.0
    else:
        if ramp_type == "helix":
            # hélice segue o percurso com descida gradual (segura dentro do offset)
            run = max(0.5, min(float(ramp_length) if ramp_length > 0 else 2.0, total * 0.5))
            ramp_span = max(0.2, min(run, total * 0.5))
        else:
            ramp_span = _ramp_distance(drop, angle, total, closed)
    # pontos da rampa (amostrados ao longo do percurso para descida gradual)
    if ramp_span > _tol.EPS:
        raw_pts = _path_between(path, closed, start_dist, ramp_span)
        if len(raw_pts) >= 2:
            cum = [0.0]
            for i in range(1, len(raw_pts)):
                cum.append(cum[-1] + math.hypot(raw_pts[i][0] - raw_pts[i - 1][0],
                                                raw_pts[i][1] - raw_pts[i - 1][1]))
            total_raw = cum[-1]
            # Mantém todos os vértices do percurso (não corta cantos) e acrescenta
            # pontos intermediários para a descida gradual.
            targets = sorted(set([round(c, 9) for c in cum]
                                 + [round(total_raw * i / 8, 9) for i in range(9)]))
            rpts = []
            rdist = []
            for target in targets:
                j = 1
                while j < len(cum) and cum[j] < target - 1e-12:
                    j += 1
                if j >= len(cum):
                    pt = raw_pts[-1]
                elif abs(cum[j] - cum[j - 1]) < 1e-12:
                    pt = raw_pts[j]
                else:
                    t = max(0.0, min(1.0, (target - cum[j - 1]) / (cum[j] - cum[j - 1])))
                    pt = (raw_pts[j - 1][0] + (raw_pts[j][0] - raw_pts[j - 1][0]) * t,
                          raw_pts[j - 1][1] + (raw_pts[j][1] - raw_pts[j - 1][1]) * t)
                if rpts and math.hypot(pt[0] - rpts[-1][0], pt[1] - rpts[-1][1]) < _tol.EPS and target > 1e-12:
                    rdist[-1] = target
                    continue
                rpts.append(pt)
                rdist.append(target)
        else:
            rpts = raw_pts * 2 if raw_pts else [path[0], path[0]]
            total_raw = 0.0
            rdist = [0.0] * len(rpts)
        for idx, (qx, qy) in enumerate(rpts):
            if total_raw > 1e-12:
                frac = rdist[idx] / total_raw
            else:
                frac = idx / max(1, len(rpts) - 1)
            zz = z_from - drop * frac
            if idx == len(rpts) - 1:
                zz = z
            moves.append(_mv("ramp", qx, qy, zz))
            if idx > 0:
                cut_len += math.hypot(qx - prev_xy[0], qy - prev_xy[1])
                prev_xy = last_xy
            last_xy = (qx, qy)
    # corte a z
    cut_start = start_dist + ramp_span
    if closed:
        cut_span = total
    else:
        cut_span = max(0.0, total - cut_start)
    if cut_span > _tol.EPS:
        cpts = _path_between(path, closed, cut_start, cut_span)
        # se não houve rampa, garante primeiro ponto no início do percurso
        for idx, (qx, qy) in enumerate(cpts):
            if idx == 0 and ramp_span > _tol.EPS:
                continue
            _add_move(moves, "cut", qx, qy, z)
            if idx > 0:
                cut_len += math.hypot(qx - prev_xy[0], qy - prev_xy[1])
                prev_xy = last_xy
            last_xy = (qx, qy)
        if len(cpts) == 1:
            last_xy = cpts[0]
    end_dist = (start_dist + ramp_span + (total if closed else max(0.0, total - start_dist - ramp_span)))
    if closed:
        end_dist = end_dist % total if total > _tol.EPS else 0.0
    return last_xy[0], last_xy[1], prev_xy[0], prev_xy[1], cut_len, end_dist


def _append_flat_loop(moves: list[dict[str, Any]], path: list[tuple[float, float]], closed: bool,
                      z: float, start_dist: float = 0.0) -> tuple[float, float, float, float, float, float]:
    total = _path_total_length(path, closed)
    if total <= _tol.EPS:
        return path[0][0], path[0][1], path[0][0], path[0][1], 0.0, 0.0
    pts = _path_between(path, closed, start_dist, total if closed else max(0.0, total - start_dist))
    cut_len = 0.0
    if len(pts) < 2:
        return pts[0][0], pts[0][1], pts[0][0], pts[0][1], 0.0, start_dist
    prev = pts[0]
    second_last = pts[0]
    last = pts[0]
    first_idx = len(moves)
    for qx, qy in pts[1:]:
        _add_move(moves, "cut", qx, qy, z)
        cut_len += math.hypot(qx - prev[0], qy - prev[1])
        second_last = prev
        prev = (qx, qy)
        last = (qx, qy)
    if closed and len(moves) - first_idx >= 2:
        # Laço fechado declarado: o validador confere se termina onde começou.
        moves[first_idx]["loop_start"] = [round(pts[0][0], 4), round(pts[0][1], 4)]
        moves[-1]["loop_end"] = True
    end_dist = (start_dist + (total if closed else max(0.0, total - start_dist)))
    if closed and total > _tol.EPS:
        end_dist %= total
    return last[0], last[1], second_last[0], second_last[1], cut_len, end_dist


# ---------------------------------------------------------------------------
# Preparação comum
# ---------------------------------------------------------------------------

def _prepare_operation(operation: Any, doc: Any | None = None) -> tuple[Any, Any, dict[str, Any], dict[str, Any], dict[str, float]]:
    doc = doc or operation.Document
    setup = getattr(operation, "Setup", None)
    tool_obj = getattr(operation, "Tool", None)
    if tool_obj is None:
        raise ToolpathError("Selecione uma ferramenta na operação.")
    try:
        tool = tool_obj.Proxy.get_tool_data(tool_obj)
    except Exception as exc:
        raise ToolpathError(f"Não foi possível ler a ferramenta: {exc}") from exc
    params = op.merge_parameters(operation.Proxy.get_parameters(operation))
    ctx = stock_context_for_setup(setup)
    errors = op.validate_parameters(params, tool, ctx, setup=setup)
    if errors:
        raise ToolpathError("; ".join(errors[:3]), code="E_PARAM", field=(getattr(errors, "fields", None) or [""])[0])
    return doc, setup, tool, params, ctx


def _audit_rapids(moves: list[dict[str, Any]], retract: float, clearance: float) -> None:
    for mv in moves:
        if mv.get("type") == "rapid" and float(mv.get("z", 0.0)) < float(retract) - _tol.LINEAR:
            raise ToolpathError(
                "Rápido abaixo do plano de retração detectado na trajetória; operação cancelada."
            )
        if mv.get("type") == "rapid" and float(mv.get("z", 0.0)) > float(clearance) + _tol.LINEAR:
            raise ToolpathError("Rápido acima do plano de clearance detectado na trajetória.")


def _kind_is_chamfer(kind: str) -> bool:
    return kind == "mill_chamfer_2d"


def _contour_clockwise(kind: str, geometry: dict[str, Any], side: str) -> bool:
    climb = str(geometry.get("direction", "climb")) != "conventional"
    if side == "outside":
        return climb       # M3 concordante externo = horário
    if side == "inside":
        return not climb   # M3 concordante interno = anti-horário
    return False


def _finish_offsets(rough_offset: float, side: str, finish_passes: int, finish_stepover: float) -> list[float]:
    """Offsets radiais das passadas (sempre afastados >= raio+sobremetal)."""
    count = max(1, int(finish_passes))
    sign = 1.0 if side == "outside" else (-1.0 if side == "inside" else 0.0)
    out = []
    for k in range(count):
        out.append(rough_offset + sign * k * max(0.0, float(finish_stepover)))
    return out


def _effective_bottom(top: float, bottom: float, stock_axial: float, label: str = "operação") -> float:
    if stock_axial < 0.0:
        raise ToolpathError("O sobremetal axial não pode ser negativo.")
    target = bottom + stock_axial
    if target >= top - _tol.EPS:
        raise ToolpathError(
            f"O sobremetal axial ({stock_axial:.2f} mm) é maior ou igual à profundidade total da {label}."
        )
    return target


def _tab_centers(total: float, passes_cfg: dict[str, Any], warnings: list[str] | None = None) -> list[float]:
    if total <= _tol.EPS:
        return []
    mode = str(passes_cfg.get("tab_mode", "count") or "count")
    if mode == "positions":
        raw = str(passes_cfg.get("tab_positions", "") or "")
        tokens = [tok for tok in raw.replace(";", ",").replace(" ", ",").split(",") if tok.strip()]
        centers: list[float] = []
        for tok in tokens:
            try:
                ang = float(tok.strip())
            except ValueError:
                if warnings is not None:
                    warnings.append(f"Posição de aba inválida ignorada: {tok!r}.")
                continue
            centers.append((ang % 360.0) / 360.0 * total)
        return centers
    try:
        count = max(0, int(passes_cfg.get("tab_count", 0) or 0))
        start_ang = float(passes_cfg.get("tab_angle", 0.0) or 0.0)
    except (TypeError, ValueError):
        count, start_ang = 0, 0.0
    if count <= 0:
        return []
    return [(((start_ang + 360.0 * i / count) % 360.0) / 360.0) * total for i in range(count)]


def _tab_intervals(total: float, centers: list[float], width: float) -> list[tuple[float, float]]:
    width = max(0.0, min(float(width), total * 0.9 / max(1, len(centers)) if centers else 0.0))
    if width <= _tol.EPS or not centers:
        return []
    half = width / 2.0
    intervals: list[tuple[float, float]] = []
    for c in sorted(centers):
        lo, hi = c - half, c + half
        if lo < 0.0:
            intervals.append((0.0, max(0.0, hi)))
            intervals.append((total + lo, total))
        elif hi > total:
            intervals.append((lo, total))
            intervals.append((0.0, hi - total))
        else:
            intervals.append((lo, hi))
    # Mescla intervalos sobrepostos
    intervals.sort()
    merged: list[tuple[float, float]] = []
    for lo, hi in intervals:
        if hi - lo <= _tol.EPS:
            continue
        if merged and lo <= merged[-1][1] + _tol.EPS:
            merged[-1] = (merged[-1][0], max(merged[-1][1], hi))
        else:
            merged.append((lo, hi))
    return merged


def _emit_tabbed_loop(moves: list[dict[str, Any]], path: list[tuple[float, float]], z: float,
                      tab_top: float, intervals: list[tuple[float, float]], shape: str) -> tuple[float, float, float, float, float]:
    """Percorre um laço fechado levantando a ferramenta sobre as abas (formas retangular/arredondada/triangular)."""
    total = _path_total_length(path, True)
    cut_len = 0.0
    last = path[0]
    prev = path[0]

    def emit_pts(pts: list[tuple[float, float]], zz: float) -> None:
        nonlocal cut_len, last, prev
        for qx, qy in pts:
            if math.hypot(qx - last[0], qy - last[1]) <= 1e-8 and abs(zz - z) < 1e-8:
                continue
            _add_move(moves, "cut", qx, qy, zz)
            cut_len += math.hypot(qx - last[0], qy - last[1])
            prev = last
            last = (qx, qy)

    cursor = 0.0
    for lo, hi in intervals:
        if lo > cursor + _tol.EPS:
            seg = _path_between(path, True, cursor, lo - cursor)
            if len(seg) == 1:
                seg = [seg[0]]
            emit_pts(seg, z)
        # atravessa a aba
        p_s = _path_between(path, True, lo, 0.0)[0]
        p_e = _path_between(path, True, hi - 1e-7, 0.0)[0]
        p_mid = _path_between(path, True, (lo + hi) / 2.0, 0.0)[0]
        _add_move(moves, "cut", p_s[0], p_s[1], z)
        if shape == "triangular":
            _add_move(moves, "ramp", p_mid[0], p_mid[1], tab_top)
            _add_move(moves, "ramp", p_e[0], p_e[1], z)
            cut_len += math.hypot(p_mid[0] - p_s[0], p_mid[1] - p_s[1]) + 1.5 * math.hypot(p_e[0] - p_mid[0], p_e[1] - p_mid[1])
            prev = p_mid
            last = p_e
        elif shape == "round":
            _add_move(moves, "plunge", p_s[0], p_s[1], tab_top)
            dx, dy = p_e[0] - p_s[0], p_e[1] - p_s[1]
            chord = math.hypot(dx, dy)
            if chord > _tol.EPS:
                nx, ny = -dy / chord, dx / chord
                bulge = chord * 0.35
                for k in range(1, 5):
                    t = k / 5.0
                    bx = p_s[0] + (p_e[0] - p_s[0]) * t + nx * bulge * math.sin(math.pi * t)
                    by = p_s[1] + (p_e[1] - p_s[1]) * t + ny * bulge * math.sin(math.pi * t)
                    _add_move(moves, "cut", bx, by, tab_top + 0.0)
                    cut_len += math.hypot(bx - last[0], by - last[1])
                    prev, last = last, (bx, by)
            _add_move(moves, "cut", p_e[0], p_e[1], tab_top)
            _add_move(moves, "plunge", p_e[0], p_e[1], z)
            cut_len += chord
            prev = last
            last = p_e
        else:
            _add_move(moves, "plunge", p_s[0], p_s[1], tab_top)
            _add_move(moves, "cut", p_e[0], p_e[1], tab_top)
            _add_move(moves, "plunge", p_e[0], p_e[1], z)
            cut_len += math.hypot(p_e[0] - p_s[0], p_e[1] - p_s[1])
            prev = p_s
            last = p_e
        cursor = hi
    if cursor < total - _tol.EPS:
        seg = _path_between(path, True, cursor, total - cursor)
        emit_pts(seg, z)
    # fecha no ponto inicial do laço
    if math.hypot(last[0] - path[0][0], last[1] - path[0][1]) > 1e-8:
        _add_move(moves, "cut", path[0][0], path[0][1], z)
        cut_len += math.hypot(path[0][0] - last[0], path[0][1] - last[1])
        prev, last = last, path[0]
    return last[0], last[1], prev[0], prev[1], cut_len


# ---------------------------------------------------------------------------
# Contorno 2D / Chanfro 2D / Canal
# ---------------------------------------------------------------------------
