"""Geração de percursos de erosão a fio (W1–W4).

W1: contorno 2 eixos com passes, compensação no controle (G41/G42+D) ou no CAM,
    entrada/saída por furo, ponte de retenção e aviso de raio de canto.
W2: cônico de ângulo constante (para dentro/fora, referência superior/inferior).
W3: 4 eixos com perfis superior/inferior sincronizados e limite de ângulo.
W4: sem retalho (offsets concêntricos até consumir o miolo).
"""

from __future__ import annotations

import math
from typing import Any

from .. import coords as coord
from .. import operation_params as op
from .. import toolpath as tpv
from ..toolpath import ToolpathError
from . import geo


def _geometry_refs(geometry: Any, key: str = "contour") -> list[Any]:
    if not isinstance(geometry, dict):
        return []
    block = geometry.get(key)
    if isinstance(block, dict) and isinstance(block.get("refs"), list):
        return list(block["refs"])
    if isinstance(block, list):
        return list(block)
    direct = geometry.get("refs") if key == "contour" else None
    return list(direct) if isinstance(direct, list) else []


def _prepare(operation: Any, doc: Any | None = None) -> tuple[Any, Any, Any, dict[str, Any], dict[str, float]]:
    doc = doc or operation.Document
    setup = getattr(operation, "Setup", None)
    if setup is None:
        raise ToolpathError("A operação de fio não tem Setup.")
    if str(getattr(setup, "OperationType", "Milling") or "Milling") != "Wire":
        raise ToolpathError("A operação de fio precisa de um Setup do tipo Fio (Wire).")
    tool_obj = getattr(operation, "Tool", None)
    tool = None
    if tool_obj is not None:
        try:
            tool = tool_obj.Proxy.get_tool_data(tool_obj)
        except Exception as exc:
            raise ToolpathError(f"Não foi possível ler a ferramenta da operação de fio: {exc}") from exc
    params = op.merge_parameters(operation.Proxy.get_parameters(operation))
    ctx = geo.setup_context(setup)
    stock_ctx = tpv.stock_context_for_setup(setup)
    errors = op.validate_parameters(params, tool, stock_ctx, require_tool=False, setup=setup)
    if errors:
        raise ToolpathError("; ".join(errors[:3]), code="E_PARAM", field=(getattr(errors, "fields", None) or [""])[0])
    return doc, setup, tool, params, ctx


def _pass_table(params: dict[str, Any], geometry: dict[str, Any]) -> list[dict[str, Any]]:
    passes_cfg = params.get("passes", {})
    wire_r = float(passes_cfg.get("wire_diameter", 0.25)) / 2.0
    gap = float(passes_cfg.get("wire_gap", 0.03))
    base = wire_r + gap
    stock = max(0.0, float(passes_cfg.get("wire_stock", 0.1)))
    condition = str(passes_cfg.get("wire_condition", "C1") or "C1")
    feed = float(passes_cfg.get("wire_feed", 6.0) or 6.0)
    d0 = int(passes_cfg.get("wire_offset_number", 1) or 1)
    base_dir = "ccw" if str(geometry.get("direction", "climb") or "climb") == "climb" else "cw"
    alternate = bool(params.get("passes", {}).get("wire_alternate_skim", True))
    explicit = passes_cfg.get("wire_passes") or []
    rows: list[dict[str, Any]] = []
    if isinstance(explicit, list) and explicit:
        for i, row in enumerate(explicit):
            if not isinstance(row, dict):
                continue
            extra = max(0.0, float(row.get("offset", 0.0) or 0.0))
            skim = bool(row.get("skim", False))
            direction = str(row.get("direction", "") or "")
            if direction not in ("cw", "ccw"):
                direction = ("cw" if (alternate and skim and i % 2 == 0) else "ccw")
            rows.append({
                "offset": round(base + extra, 4), "stock_extra": round(extra, 4),
                "d_number": int(row.get("d_number", d0 + i) or 0),
                "condition": str(row.get("condition", condition) or condition),
                "feed": max(0.01, float(row.get("feed", feed) or feed)),
                "skim": skim, "direction": direction, "kind": "skim" if skim else "rough",
            })
        return rows
    # Tabela padrão: desbaste + skims com D diferentes; alterna sentido nos skims.
    rows.append({
        "offset": round(base + stock, 4), "stock_extra": round(stock, 4),
        "d_number": d0, "condition": condition, "feed": feed,
        "skim": False, "direction": base_dir, "kind": "rough",
    })
    skim_n = max(0, int(passes_cfg.get("wire_skim_passes", 2) or 0))
    for i in range(skim_n):
        extra = stock * (skim_n - 1 - i) / float(skim_n) if skim_n > 0 else 0.0
        if i == skim_n - 1:
            extra = 0.0
        direction = base_dir
        if alternate and (i % 2 == 0):
            direction = "cw" if base_dir == "ccw" else "ccw"
        rows.append({
            "offset": round(base + extra, 4), "stock_extra": round(max(0.0, extra), 4),
            "d_number": d0 + i + 1, "condition": condition, "feed": feed,
            "skim": True, "direction": direction, "kind": "skim",
        })
    return rows


def _path_offset_for_pass(geometry: dict[str, Any], total_offset: float, comp: str) -> float:
    """Offset geométrico aplicado ao contorno: zero no controle; sinal no CAM."""
    if comp != "cam":
        return 0.0
    side = str(geometry.get("side", "outside") or "outside")
    sign = -1.0 if side == "inside" else 1.0
    return sign * float(total_offset)


def _interp_guide(top: tuple[float, float], bottom: tuple[float, float],
                  z: float, ctx: dict[str, float]) -> tuple[float, float]:
    zt, zb = ctx["piece_top"], ctx["piece_bottom"]
    denom = zt - zb
    if abs(denom) < 1e-12:
        return top
    ratio = (float(z) - zb) / denom
    return (bottom[0] + (top[0] - bottom[0]) * ratio,
            bottom[1] + (top[1] - bottom[1]) * ratio)


def _decorate(move: dict[str, Any], top_pt: tuple[float, float], bottom_pt: tuple[float, float],
              ctx: dict[str, float], *, z_move: float | None = None) -> dict[str, Any]:
    if z_move is not None:
        move["z"] = round(float(z_move), 4)
    move["top_xy"] = [round(float(top_pt[0]), 4), round(float(top_pt[1]), 4)]
    move["bottom_xy"] = [round(float(bottom_pt[0]), 4), round(float(bottom_pt[1]), 4)]
    gu = _interp_guide(top_pt, bottom_pt, ctx["guide_upper"], ctx)
    gl = _interp_guide(top_pt, bottom_pt, ctx["guide_lower"], ctx)
    move["guide_upper"] = [round(gu[0], 4), round(gu[1], 4)]
    move["guide_lower"] = [round(gl[0], 4), round(gl[1], 4)]
    return move


def _taper_profiles(path_pts: list[tuple[float, float]], closed: bool, ctx: dict[str, float],
                    params: dict[str, Any]) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
    passes_cfg = params.get("passes", {})
    angle = float(passes_cfg.get("wire_taper_angle", 0.0) or 0.0)
    if angle <= 1e-9:
        return list(path_pts), list(path_pts)
    mode = str(passes_cfg.get("wire_taper_mode", "inward") or "inward")
    ref = str(passes_cfg.get("wire_taper_reference", "upper") or "upper")
    delta = ctx["thickness"] * math.tan(math.radians(angle))
    pts = list(path_pts)
    normals = geo.normals_for_path(pts, closed)
    if closed and geo.signed_area(pts) < 0.0:
        # em polígono horário a normal à esquerda aponta para fora; inverte
        normals = [(-nx, -ny) for nx, ny in normals]
    sign = 1.0 if mode == "inward" else -1.0
    other = [(pts[i][0] + normals[i][0] * delta * sign, pts[i][1] + normals[i][1] * delta * sign)
             for i in range(len(pts))]
    if ref == "upper":
        return pts, other
    return other, pts


def _entry_exit_hole(operation: Any, geometry: dict[str, Any], ctx: dict[str, float],
                     linking: dict[str, Any]) -> tuple[float, float] | None:
    hd = geometry.get("start_hole") if isinstance(geometry, dict) else None
    if isinstance(hd, dict):
        try:
            return (float(hd.get("x", 0.0)), float(hd.get("y", 0.0)))
        except (TypeError, ValueError):
            pass
    entry = linking.get("entry") if isinstance(linking, dict) else None
    if isinstance(entry, dict) and entry.get("mode") in ("absolute", "point"):
        try:
            return coord.to_wcs_xy(float(entry.get("x", 0.0)), float(entry.get("y", 0.0)), ctx)
        except (TypeError, ValueError):
            pass
    return None


def _emit_path_moves(path_pts: list[tuple[float, float]], closed: bool,
                     top_pts: list[tuple[float, float]], bottom_pts: list[tuple[float, float]],
                     ctx: dict[str, float], *, z_move: float,
                     hole: tuple[float, float] | None, entry_type: str, entry_radius: float,
                     move_type: str = "cut") -> tuple[list[dict[str, Any]], float]:
    """Cria movimentos de um trecho (já com top/bottom por ponto)."""
    moves: list[dict[str, Any]] = []
    pts = list(path_pts)
    tops = list(top_pts)
    bots = list(bottom_pts)
    if closed and pts and (abs(pts[0][0] - pts[-1][0]) > 1e-9 or abs(pts[0][1] - pts[-1][1]) > 1e-9):
        pts = pts + [pts[0]]
        tops = tops + [tops[0]]
        bots = bots + [bots[0]]
    if len(pts) < 2:
        return moves, 0.0
    cut_len = 0.0
    if hole is not None and entry_type in ("line", "arc"):
        lead_in = geo.make_lead_move(hole, pts[0], entry_type, entry_radius, "lead_in")
        _decorate(lead_in, hole, hole, ctx, z_move=z_move)
        moves.append(lead_in)
    # primeiro ponto no percurso
    first = tpv._mv(move_type, pts[0][0], pts[0][1], z_move)
    _decorate(first, tops[0], bots[0], ctx, z_move=z_move)
    if moves and moves[-1]["type"] == "lead_in":
        # ponto inicial do corte já é o destino do lead
        pass
    else:
        moves.append(first)
    prev = pts[0]
    for i in range(1, len(pts)):
        mv = tpv._mv(move_type, pts[i][0], pts[i][1], z_move)
        _decorate(mv, tops[i], bots[i], ctx, z_move=z_move)
        moves.append(mv)
        cut_len += math.hypot(pts[i][0] - prev[0], pts[i][1] - prev[1])
        prev = pts[i]
    if hole is not None and entry_type in ("line", "arc"):
        lead_out = geo.make_lead_move(pts[-1], hole, entry_type, entry_radius, "lead_out")
        _decorate(lead_out, hole, hole, ctx, z_move=z_move)
        moves.append(lead_out)
    return moves, cut_len


def _add_uv_fields(moves: list[dict[str, Any]], top_seq: list[tuple[float, float]],
                   bottom_seq: list[tuple[float, float]]) -> None:
    for i, mv in enumerate(moves):
        if mv.get("type") not in ("cut", "lead_in", "lead_out"):
            continue
        if i < len(top_seq) and i < len(bottom_seq):
            mv["u"] = round(top_seq[i][0] - bottom_seq[i][0], 4)
            mv["v"] = round(top_seq[i][1] - bottom_seq[i][1], 4)


def _wire_common(operation: Any, doc: Any | None, kind: str) -> dict[str, Any]:
    doc, setup, tool, params, ctx = _prepare(operation, doc)
    geometry = operation.Proxy.get_geometry(operation) or {}
    if not isinstance(geometry, dict):
        geometry = {}
    refs = _geometry_refs(geometry, "contour")
    profiles = geo.resolve_profiles(doc, refs, ctx, label="contorno do fio",
                                    expand=not tpv.is_open_chain(geometry.get("contour")))
    main = profiles[0]
    passes_cfg = params.get("passes", {})
    linking = params.get("linking", {})
    passes = _pass_table(params, geometry)
    comp = str(passes_cfg.get("wire_compensation", "control") or "control")
    wire_r = float(passes_cfg.get("wire_diameter", 0.25)) / 2.0
    gap = float(passes_cfg.get("wire_gap", 0.03))
    offset_base = wire_r + gap
    side = str(geometry.get("side", "outside") or "outside")
    entry_type = str(passes_cfg.get("wire_entry_type", "line") or "line")
    entry_radius = float(passes_cfg.get("wire_entry_radius", 2.0) or 0.0)
    hole = _entry_exit_hole(operation, geometry, ctx, linking)
    bridge_enabled = bool(passes_cfg.get("wire_bridge", False))
    bridge_length_req = float(passes_cfg.get("wire_bridge_length", 3.0) or 0.0)
    bridge_stop = str(passes_cfg.get("wire_bridge_stop", "M00") or "M00")
    warnings: list[str] = []
    corner_marks: list[dict[str, Any]] = []
    corner_compensation: dict[str, Any] = {"applied": False, "radius": 0.0, "corners": 0}
    max_offset = max((p["offset"] for p in passes), default=offset_base)
    # Aviso de canto: raio de arco/fillet menor que o offset do fio, com
    # localização dos cantos para marcar no viewport.
    try:
        corner_marks = geo.small_arc_info_in_refs(doc, refs, max_offset)
        min_arc_r = geo.min_arc_radius_in_refs(doc, refs)
        if corner_marks:
            z_mark = float(ctx.get("piece_top", 0.0))
            for mk in corner_marks:
                mk["z"] = round(z_mark, 4)
            small_r = min(float(mk["radius"]) for mk in corner_marks)
            warnings.append(
                f"Raio interno do contorno ({small_r:.3f} mm) é menor que o offset do fio "
                f"({max_offset:.3f} mm); verifique o canto (pode exigir raio >= offset)."
            )
        elif min_arc_r is not None and min_arc_r < max_offset - 1e-9:
            warnings.append(
                f"Raio interno do contorno ({min_arc_r:.3f} mm) é menor que o offset do fio ({max_offset:.3f} mm); "
                "verifique o canto (pode exigir raio >= offset)."
            )
    except Exception:
        pass
    # Perfil de trabalho para W1/W2
    ref_pts = main["points"]
    closed = bool(main["closed"])
    # E7: tolerância/suavização uniformes também no fio.
    try:
        tol_w = float(passes_cfg.get("tolerance", 0.01) or 0.0)
        sm_w = int(passes_cfg.get("smoothing", 0) or 0)
        if (tol_w > 0.010001 or sm_w > 0) and len(ref_pts) >= 3:
            smoothed = tpv._apply_smoothing(list(ref_pts), tol_w, sm_w, closed)
            if len(smoothed) >= (3 if closed else 2):
                ref_pts = smoothed
    except Exception:
        pass
    # E6: no cônico com tratamento "conical", arredonda os cantos do perfil
    # com raio de compensação (mantém a diferença entre os planos).
    try:
        taper_angle_local = float(passes_cfg.get("wire_taper_angle", 0.0) or 0.0)
        corner_treatment = str(passes_cfg.get("wire_corner_treatment", "sharp") or "sharp")
        if kind == "wire_taper" and closed and taper_angle_local > 1e-9 and corner_treatment == "conical" and len(ref_pts) >= 3:
            delta_corner = abs(ctx.get("thickness", 0.0) * math.tan(math.radians(taper_angle_local)))
            r_corner = max(offset_base, delta_corner * 0.5)
            rounded, comp_info = geo.round_closed_corners(ref_pts, r_corner)
            ref_pts = rounded
            corner_compensation = dict(comp_info)
            corner_compensation["treatment"] = "conical"
            corner_compensation["delta"] = round(delta_corner, 4)
        elif kind == "wire_taper" and closed and taper_angle_local > 1e-9 and corner_treatment == "conical":
            corner_compensation = {"applied": False, "radius": 0.0, "corners": 0, "treatment": "conical"}
    except Exception:
        corner_compensation = {"applied": False, "radius": 0.0, "corners": 0}
    path_centers: list[list[tuple[float, float]]] = []
    pass_infos: list[dict[str, Any]] = []
    for p in passes:
        off = _path_offset_for_pass(geometry, p["offset"], comp)
        try:
            path = geo.offset_profile(ref_pts, closed, off) if abs(off) > 1e-12 else list(ref_pts)
        except ToolpathError as exc:
            raise ToolpathError(f"Passada do fio (offset {p['offset']:.3f} mm): {exc}") from exc
        if p["direction"] == "cw":
            # inverte o sentido do percurso mantendo o offset geométrico
            path = list(reversed(path))
        path_centers.append(path)
        pass_infos.append(dict(p))

    result_passes: list[dict[str, Any]] = []
    flat_moves: list[dict[str, Any]] = []
    total_cut = 0.0
    z_ref = ctx["piece_top"]  # referência de desenho; perfis carregam top/bottom reais
    bridge_meta = None
    bridge_pass: dict[str, Any] | None = None
    for idx, (path, pinfo) in enumerate(zip(path_centers, pass_infos)):
        # Caminho a cortar (com ponte, se ativada e contorno fechado)
        segments: list[tuple[list[tuple[float, float]], bool, str]] = []
        if bridge_enabled and closed and kind in ("wire_contour", "wire_taper"):
            perim = geo.perimeter(path, True)
            blen = min(max(0.0, bridge_length_req), perim * 0.45)
            if bridge_length_req > perim * 0.45 + 1e-9:
                warnings.append("Comprimento da ponte limitado a 45% do perímetro do contorno.")
            if blen > 1e-6:
                rev = (pinfo["direction"] == "cw")
                reg = geo.arc_points(path, True, blen / 2.0, perim - blen)
                brg = geo.arc_points(path, True, perim - blen / 2.0, blen)
                if rev:
                    reg = list(reversed(reg))
                    brg = list(reversed(brg))
                segments.append((reg, False, "regular"))
                if bridge_pass is None:
                    bp = dict(pinfo)
                    bp["kind"] = "bridge"
                    bp["d_number"] = pinfo["d_number"]
                    bridge_pass = {"info": bp, "path": path, "bridge_pts": brg}
                    bridge_meta = {
                        "length": round(blen, 4), "stop": bridge_stop,
                        "cut_separate": True, "start": [round(brg[0][0], 4), round(brg[0][1], 4)],
                        "end": [round(brg[-1][0], 4), round(brg[-1][1], 4)],
                    }
            else:
                segments.append((path, True, "regular"))
        else:
            segments.append((path, True if closed else False, "regular"))
        pmoves: list[dict[str, Any]] = []
        pcut = 0.0
        for seg_path, seg_closed, seg_kind in segments:
            top_pts, bot_pts = _taper_profiles(seg_path, seg_closed, ctx, params)
            if pinfo["direction"] == "cw" and closed:
                # path já foi invertido; perfis acompanham a ordem do path
                pass
            seg_z = ctx["piece_top"] if str(passes_cfg.get("wire_taper_reference", "upper") or "upper") == "upper" else ctx["piece_bottom"]
            if kind == "wire_taper" and float(passes_cfg.get("wire_taper_angle", 0.0) or 0.0) > 0.0:
                seg_z = ctx["piece_top"] if str(passes_cfg.get("wire_taper_reference", "upper")) == "upper" else ctx["piece_bottom"]
            else:
                seg_z = z_ref
            # se a entrada/saída só deve ocorrer antes do primeiro trecho e depois do último
            seg_hole = hole if (seg_kind == "regular" and pinfo is pass_infos[idx]) else None
            chunk, ln = _emit_path_moves(
                seg_path, seg_closed, top_pts, bot_pts, ctx, z_move=seg_z,
                hole=seg_hole, entry_type=entry_type, entry_radius=entry_radius,
            )
            if chunk and not pmoves and chunk[0].get("type") == "lead_in":
                pass
            pmoves.extend(chunk)
            pcut += ln
        # rápido até o início da passada: no furo quando há lead-in, senão no primeiro ponto
        if pmoves and pmoves[0].get("type") == "lead_in" and hole is not None:
            first_xy = hole
        else:
            first_xy = (pmoves[0]["x"], pmoves[0]["y"]) if pmoves else (path[0][0], path[0][1])
        rapid = tpv._mv("rapid", first_xy[0], first_xy[1], z_ref)
        _decorate(rapid, first_xy, first_xy, ctx, z_move=z_ref)
        pmoves.insert(0, rapid)
        # remove eventual duplicata de primeiro ponto
        clean_moves = [pmoves[0]]
        for mv in pmoves[1:]:
            last = clean_moves[-1]
            if (abs(mv.get("x", 0.0) - last.get("x", 0.0)) < 1e-9 and
                    abs(mv.get("y", 0.0) - last.get("y", 0.0)) < 1e-9 and
                    mv.get("type") == last.get("type") == "cut" and "arc" not in mv and "arc" not in last):
                continue
            clean_moves.append(mv)
        pass_dict = {
            "kind": pinfo["kind"], "direction": pinfo["direction"],
            "offset": pinfo["offset"], "stock_extra": pinfo.get("stock_extra", 0.0),
            "d_number": pinfo["d_number"], "condition": pinfo["condition"], "feed": pinfo["feed"],
            "compensation": comp, "moves": clean_moves,
        }
        if comp == "control":
            pass_dict["compensation_code"] = "G41" if pinfo["direction"] == "ccw" else "G42"
            pass_dict["compensation_d"] = int(pinfo["d_number"])
        else:
            pass_dict["compensation_code"] = ""
        result_passes.append(pass_dict)
        total_cut += pcut
    # Ponte: parada programada antes do corte final separado
    if bridge_pass is not None and bridge_meta is not None:
        pinfo = bridge_pass["info"]
        brg_path = bridge_pass["bridge_pts"]
        top_pts, bot_pts = _taper_profiles(brg_path, False, ctx, params)
        seg_z = ctx["piece_top"] if str(passes_cfg.get("wire_taper_reference", "upper")) == "upper" else ctx["piece_bottom"]
        if kind != "wire_taper" or float(passes_cfg.get("wire_taper_angle", 0.0) or 0.0) <= 1e-9:
            seg_z = z_ref
        pmoves, pcut = _emit_path_moves(
            brg_path, False, top_pts, bot_pts, ctx, z_move=seg_z,
            hole=hole, entry_type=entry_type, entry_radius=entry_radius,
        )
        if pmoves and pmoves[0].get("type") == "lead_in" and hole is not None:
            first_xy = hole
        else:
            first_xy = (pmoves[0]["x"], pmoves[0]["y"]) if pmoves else (brg_path[0][0], brg_path[0][1])
        rapid = tpv._mv("rapid", first_xy[0], first_xy[1], z_ref)
        _decorate(rapid, first_xy, first_xy, ctx, z_move=z_ref)
        pmoves.insert(0, rapid)
        pass_dict = {
            "kind": "bridge", "direction": pinfo["direction"],
            "offset": pinfo["offset"], "stock_extra": pinfo.get("stock_extra", 0.0),
            "d_number": pinfo["d_number"], "condition": pinfo["condition"], "feed": pinfo["feed"],
            "compensation": comp, "moves": pmoves,
            "stop_before": bridge_stop,
        }
        if comp == "control":
            pass_dict["compensation_code"] = "G41" if pinfo["direction"] == "ccw" else "G42"
            pass_dict["compensation_d"] = int(pinfo["d_number"])
        result_passes.append(pass_dict)
        total_cut += pcut
    # Flatten moves, com marcador de parada programada antes da ponte
    for pi, p in enumerate(result_passes):
        if p.get("stop_before"):
            stop_mv = tpv._mv("program_stop", p["moves"][0]["x"] if p["moves"] else 0.0,
                              p["moves"][0]["y"] if p["moves"] else 0.0, z_ref)
            stop_mv["code"] = str(p["stop_before"])
            _decorate(stop_mv, (stop_mv["x"], stop_mv["y"]), (stop_mv["x"], stop_mv["y"]), ctx, z_move=z_ref)
            flat_moves.append(stop_mv)
        for mv in p["moves"]:
            m2 = dict(mv)
            m2["pass_index"] = pi
            flat_moves.append(m2)
    # limites de eixos/ângulo
    taper_angle = float(passes_cfg.get("wire_taper_angle", 0.0) or 0.0)
    if taper_angle > 1e-9:
        max_machine = float(passes_cfg.get("wire_max_angle", 30.0) or 30.0)
        if taper_angle > max_machine + 1e-9:
            raise ToolpathError(
                f"Ângulo cônico do fio ({taper_angle:.2f}°) excede o ângulo máximo da máquina ({max_machine:.2f}°)."
            )
    passes_summary = []
    for p in result_passes:
        passes_summary.append({k: v for k, v in p.items() if k != "moves"} | {"moves": len(p["moves"])})
    wire_meta = {
        "setup": geo.wire_setup_summary(ctx),
        "compensation": comp,
        "side": side,
        "wire_diameter": round(wire_r * 2.0, 4),
        "gap": round(gap, 4),
        "offset_base": round(offset_base, 4),
        "offset": round(max((p["offset"] for p in passes), default=offset_base), 4),
        "entry_type": entry_type,
        "entry_radius": entry_radius,
        "start_hole": [round(hole[0], 4), round(hole[1], 4)] if hole is not None else None,
        "taper_angle": taper_angle,
        "taper_mode": str(passes_cfg.get("wire_taper_mode", "inward")),
        "taper_reference": str(passes_cfg.get("wire_taper_reference", "upper")),
        "corner_treatment": str(passes_cfg.get("wire_corner_treatment", "sharp")),
        "bridge": bridge_meta,
        "max_angle_deg": round(taper_angle, 4),
        "max_machine_angle": float(passes_cfg.get("wire_max_angle", 30.0) or 30.0),
        "corner_marks": corner_marks,
        "corner_compensation": corner_compensation,
        "g92": [round((hole[0] if hole is not None else 0.0), 4),
                round((hole[1] if hole is not None else 0.0), 4)],
    }
    return {
        "doc": doc, "setup": setup, "tool": tool, "params": params, "ctx": ctx,
        "geometry": geometry, "closed": closed, "boundary": ref_pts,
        "passes": result_passes, "pass_summaries": passes_summary,
        "moves": flat_moves, "cut_length": round(total_cut, 3),
        "warnings": warnings, "wire_meta": wire_meta,
        "corner_marks": corner_marks, "corner_compensation": corner_compensation,
    }


def _generate_taper(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    base = _wire_common(operation, doc, "wire_taper")
    meta = base["wire_meta"]
    return {
        "kind": "wire_taper", "moves": base["moves"], "warnings": base["warnings"],
        "origin": [round(base["ctx"]["origin_x"], 4), round(base["ctx"]["origin_y"], 4), 0.0],
        "passes": len(base["passes"]), "wire_passes": base["passes"],
        "wire_pass_info": base["pass_summaries"],
        "cut_length": base["cut_length"], "wire": meta,
        "levels": [round(base["ctx"]["piece_bottom"], 4), round(base["ctx"]["piece_top"], 4)],
        "taper_angle": meta["taper_angle"], "taper_mode": meta["taper_mode"],
        "taper_reference": meta["taper_reference"], "corner_treatment": meta["corner_treatment"],
        "offset": meta["offset"], "compensation": meta["compensation"],
        "corner_marks": base.get("corner_marks", []),
        "corner_compensation": base.get("corner_compensation", {}),
    }


def _generate_contour(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    base = _wire_common(operation, doc, "wire_contour")
    meta = base["wire_meta"]
    return {
        "kind": "wire_contour", "moves": base["moves"], "warnings": base["warnings"],
        "origin": [round(base["ctx"]["origin_x"], 4), round(base["ctx"]["origin_y"], 4), 0.0],
        "passes": len(base["passes"]), "wire_passes": base["passes"],
        "wire_pass_info": base["pass_summaries"],
        "cut_length": base["cut_length"], "wire": meta,
        "levels": [round(base["ctx"]["piece_bottom"], 4), round(base["ctx"]["piece_top"], 4)],
        "offset": meta["offset"], "compensation": meta["compensation"],
        "bridge": meta["bridge"], "closed": base["closed"],
        "corner_marks": base.get("corner_marks", []),
        "corner_compensation": base.get("corner_compensation", {}),
    }


def _generate_4axis(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    doc, setup, tool, params, ctx = _prepare(operation, doc)
    geometry = operation.Proxy.get_geometry(operation) or {}
    if not isinstance(geometry, dict):
        geometry = {}
    passes_cfg = params.get("passes", {})
    warnings: list[str] = []
    # perfis superior/inferior
    up_refs = _geometry_refs(geometry, "upper_refs") or _geometry_refs(geometry, "upper")
    low_refs = _geometry_refs(geometry, "lower_refs") or _geometry_refs(geometry, "lower")
    if up_refs and low_refs:
        up_prof = geo.resolve_profiles(doc, up_refs, ctx, label="perfil superior",
                                       expand=not tpv.is_open_chain(geometry.get("upper")))[0]
        low_prof = geo.resolve_profiles(doc, low_refs, ctx, label="perfil inferior",
                                        expand=not tpv.is_open_chain(geometry.get("lower")))[0]
    else:
        refs = _geometry_refs(geometry, "contour")
        profiles = geo.resolve_profiles(doc, refs, ctx, label="perfis de 4 eixos",
                                        expand=not tpv.is_open_chain(geometry.get("contour")))
        if len(profiles) < 2:
            raise ToolpathError(
                "4 eixos: selecione dois perfis fechados (inferior e superior) ou informe upper_refs/lower_refs."
            )
        low_prof, up_prof = profiles[0], profiles[1]
    if not low_prof["closed"] or not up_prof["closed"]:
        raise ToolpathError("4 eixos: os perfis inferior e superior precisam ser contornos fechados.")
    low_base = geo.orient_ccw(low_prof["points"], True)
    up_base = geo.orient_ccw(up_prof["points"], True)
    try:
        tol_w = float(passes_cfg.get("tolerance", 0.01) or 0.0)
        sm_w = int(passes_cfg.get("smoothing", 0) or 0)
        if tol_w > 0.010001 or sm_w > 0:
            low_s = tpv._apply_smoothing(list(low_base), tol_w, sm_w, True)
            up_s = tpv._apply_smoothing(list(up_base), tol_w, sm_w, True)
            if len(low_s) >= 3 and len(up_s) >= 3:
                low_base, up_base = low_s, up_s
    except Exception:
        pass
    passes = _pass_table(params, geometry)
    comp = str(passes_cfg.get("wire_compensation", "control") or "control")
    side = str(geometry.get("side", "outside") or "outside")
    sign = -1.0 if side == "inside" else 1.0
    max_machine = float(passes_cfg.get("wire_max_angle", 30.0) or 30.0)
    sync_pt = geometry.get("sync_point")
    if isinstance(sync_pt, dict):
        try:
            sync_pt = (float(sync_pt.get("x", 0.0)), float(sync_pt.get("y", 0.0)))
        except Exception:
            sync_pt = None
    elif isinstance(sync_pt, (list, tuple)) and len(sync_pt) >= 2:
        try:
            sync_pt = (float(sync_pt[0]), float(sync_pt[1]))
        except Exception:
            sync_pt = None
    else:
        sync_pt = None
    entry_type = str(passes_cfg.get("wire_entry_type", "line") or "line")
    entry_radius = float(passes_cfg.get("wire_entry_radius", 2.0) or 0.0)
    hole = _entry_exit_hole(operation, geometry, ctx, params.get("linking", {}))
    bridge_enabled = bool(passes_cfg.get("wire_bridge", False))
    if bridge_enabled:
        warnings.append("Ponte de retenção não é aplicada no contorno de 4 eixos.")
    result_passes: list[dict[str, Any]] = []
    flat_moves: list[dict[str, Any]] = []
    total_cut = 0.42
    total_cut = 0.0
    max_angle_seen = 0.0
    sync_info: dict[str, Any] = {"mode": "sync_point" if sync_pt else "auto", "point": sync_pt}
    for idx, p in enumerate(passes):
        # offset de cada perfil (CAM) ou nominal (controle)
        off = sign * p["offset"] if comp == "cam" else 0.0
        try:
            low_p = geo.offset_profile(low_base, True, off) if abs(off) > 1e-12 else low_base
            up_p = geo.offset_profile(up_base, True, off) if abs(off) > 1e-12 else up_base
        except ToolpathError as exc:
            raise ToolpathError(f"4 eixos: offset da passada falhou ({exc}).") from exc
        low_pts, up_pts, sync_info = geo.synchronize_profiles(low_p, up_p, sync_pt)
        count = len(low_pts)
        if p["direction"] == "cw":
            low_pts = list(reversed(low_pts))
            up_pts = list(reversed(up_pts))
        # ângulo máximo entre os perfis nos planos da peça
        angles = []
        for up, lo in zip(up_pts, low_pts):
            horiz = math.hypot(up[0] - lo[0], up[1] - lo[1])
            angles.append(math.degrees(math.atan2(horiz, ctx["thickness"])))
        pass_max = max(angles) if angles else 0.0
        max_angle_seen = max(max_angle_seen, pass_max)
        if pass_max > max_machine + 1e-9:
            raise ToolpathError(
                f"4 eixos: ângulo máximo entre perfis ({pass_max:.2f}°) excede o limite da máquina ({max_machine:.2f}°)."
            )
        # movimentos do percurso (fecha o laço repetindo o primeiro ponto)
        z_move = ctx["piece_top"]
        # usa guias/top/bottom com perfil superior = up_pts (Z topo), inferior = low_pts (Z fundo)
        pth = low_pts + [low_pts[0]]
        tops = up_pts + [up_pts[0]]
        bots = low_pts + [low_pts[0]]
        pmoves, ln = _emit_path_moves(
            pth, False, tops, bots, ctx, z_move=z_move,
            hole=hole, entry_type=entry_type, entry_radius=entry_radius,
        )
        # acrescenta u/v (diferença para o guia superior) nos cortes
        cut_seq = [m for m in pmoves if m.get("type") == "cut"]
        _add_uv_fields(cut_seq, tops, bots)
        if pmoves and pmoves[0].get("type") == "lead_in" and hole is not None:
            first_xy = hole
        else:
            first_xy = (pmoves[0]["x"], pmoves[0]["y"]) if pmoves else (pth[0][0], pth[0][1])
        rapid = tpv._mv("rapid", first_xy[0], first_xy[1], z_move)
        _decorate(rapid, first_xy, first_xy, ctx, z_move=z_move)
        pmoves.insert(0, rapid)
        pass_dict = {
            "kind": p["kind"], "direction": p["direction"], "offset": p["offset"],
            "stock_extra": p.get("stock_extra", 0.0), "d_number": p["d_number"],
            "condition": p["condition"], "feed": p["feed"], "compensation": comp,
            "moves": pmoves, "max_angle_deg": round(pass_max, 4),
        }
        if comp == "control":
            pass_dict["compensation_code"] = "G41" if p["direction"] == "ccw" else "G42"
            pass_dict["compensation_d"] = int(p["d_number"])
        else:
            pass_dict["compensation_code"] = ""
        result_passes.append(pass_dict)
        total_cut += ln
    for pi, p in enumerate(result_passes):
        for mv in p["moves"]:
            m2 = dict(mv)
            m2["pass_index"] = pi
            flat_moves.append(m2)
    wire_r = float(passes_cfg.get("wire_diameter", 0.25)) / 2.0
    gap = float(passes_cfg.get("wire_gap", 0.03))
    meta = {
        "setup": geo.wire_setup_summary(ctx), "compensation": comp, "side": side,
        "wire_diameter": round(wire_r * 2.0, 4), "gap": round(gap, 4),
        "offset_base": round(wire_r + gap, 4),
        "offset": round(max((p["offset"] for p in passes), default=wire_r + gap), 4),
        "entry_type": entry_type, "entry_radius": entry_radius,
        "start_hole": [round(hole[0], 4), round(hole[1], 4)] if hole is not None else None,
        "taper_angle": float(math.degrees(max_angle_seen)), "taper_mode": "4axis",
        "taper_reference": "sync", "corner_treatment": str(passes_cfg.get("wire_corner_treatment", "sharp")),
        "bridge": None, "max_angle_deg": round(max_angle_seen, 4), "max_machine_angle": max_machine,
        "sync": sync_info, "g92": [round((hole[0] if hole is not None else 0.0), 4),
                                    round((hole[1] if hole is not None else 0.0), 4)],
    }
    return {
        "kind": "wire_4axis", "moves": flat_moves, "warnings": warnings,
        "origin": [round(ctx["origin_x"], 4), round(ctx["origin_y"], 4), 0.0],
        "passes": len(result_passes), "wire_passes": result_passes,
        "cut_length": round(total_cut, 3), "wire": meta,
        "levels": [round(ctx["piece_bottom"], 4), round(ctx["piece_top"], 4)],
        "max_angle_deg": round(max_angle_seen, 4), "sync": sync_info,
        "offset": meta["offset"], "compensation": comp,
    }


def _generate_nocore(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    doc, setup, tool, params, ctx = _prepare(operation, doc)
    geometry = operation.Proxy.get_geometry(operation) or {}
    if not isinstance(geometry, dict):
        geometry = {}
    refs = _geometry_refs(geometry, "contour")
    profiles = geo.resolve_profiles(doc, refs, ctx, label="contorno sem retalho",
                                    expand=not tpv.is_open_chain(geometry.get("contour")))
    main = profiles[0]
    if not main["closed"]:
        raise ToolpathError("Sem retalho (no-core): selecione um contorno fechado.")
    poly = geo.orient_ccw(main["points"], True)
    passes_cfg = params.get("passes", {})
    try:
        tol_w = float(passes_cfg.get("tolerance", 0.01) or 0.0)
        sm_w = int(passes_cfg.get("smoothing", 0) or 0)
        if tol_w > 0.010001 or sm_w > 0:
            poly_s = tpv._apply_smoothing(list(poly), tol_w, sm_w, True)
            if len(poly_s) >= 3:
                poly = poly_s
    except Exception:
        pass
    wire_r = float(passes_cfg.get("wire_diameter", 0.25)) / 2.0
    gap = float(passes_cfg.get("wire_gap", 0.03))
    stock = max(0.0, float(passes_cfg.get("wire_stock", 0.1) or 0.0))
    base = wire_r + gap
    comp = str(passes_cfg.get("wire_compensation", "control") or "control")
    condition = str(passes_cfg.get("wire_condition", "C1") or "C1")
    feed = float(passes_cfg.get("wire_feed", 6.0) or 6.0)
    d0 = int(passes_cfg.get("wire_offset_number", 1) or 1)
    step_req = float(passes_cfg.get("wire_nocore_stepover", 2.0) or 2.0)
    max_passes = max(1, int(passes_cfg.get("wire_nocore_max_passes", 60) or 60))
    kerf_r = wire_r + gap
    # Para não deixar miolo solto, o espaço entre centros deve ser <= 2*kerf_r.
    eff_step = max(0.02, min(step_req, 1.9 * max(0.02, kerf_r)))
    entry_type = str(passes_cfg.get("wire_entry_type", "line") or "line")
    entry_radius = float(passes_cfg.get("wire_entry_radius", 2.0) or 0.0)
    hole = _entry_exit_hole(operation, geometry, ctx, params.get("linking", {}))
    warnings: list[str] = []
    if step_req > eff_step + 1e-9:
        warnings.append(
            f"Passo sem retalho ajustado de {step_req:.3f} para {eff_step:.3f} mm para sobrepor o corte e não soltar o miolo."
        )
    loops: list[tuple[float, list[tuple[float, float]]]] = []
    d_start = (base + stock) if comp == "cam" else 0.0
    k = 0
    failed_at = None
    while k < max_passes:
        distance = d_start + k * eff_step
        try:
            lp = geo.offset_profile(poly, True, -distance) if distance > 1e-12 else list(poly)
            if len(lp) < 3 or abs(geo.signed_area(lp)) <= 1e-3:
                failed_at = distance
                break
            loops.append((distance, lp))
        except ToolpathError:
            failed_at = distance
            break
        k += 1
    if not loops:
        raise ToolpathError("Sem retalho: não foi possível gerar o primeiro offset interno.")
    core_consumed = failed_at is not None
    incomplete = failed_at is None
    incomplete_reason = ""
    if incomplete:
        incomplete_reason = (
            f"Sem retalho: limite de {max_passes} passada(s) atingido antes de consumir todo o miolo."
        )
        warnings.append(incomplete_reason)
    # laço central final para garantir consumo do miolo
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    cx, cy = sum(xs) / len(xs), sum(ys) / len(ys)
    r_core = max(0.05, min(0.5, kerf_r * 0.25))
    center_loop = tpv._circle_polygon(cx, cy, r_core, 16)
    loops.append((-1.0, center_loop))
    result_passes: list[dict[str, Any]] = []
    flat_moves: list[dict[str, Any]] = []
    total_cut = 0.0
    z_ref = ctx["piece_top"]
    for pi, (distance, lp) in enumerate(loops):
        direction = "ccw" if (pi % 2 == 0) else "cw"
        if direction == "cw":
            lp = list(reversed(lp))
        top_pts, bot_pts = lp, lp
        pmoves, ln = _emit_path_moves(
            lp, True, top_pts, bot_pts, ctx, z_move=z_ref,
            hole=hole if pi == 0 else None, entry_type=entry_type, entry_radius=entry_radius,
        )
        if pmoves and pmoves[0].get("type") == "lead_in" and hole is not None and pi == 0:
            first_xy = hole
        else:
            first_xy = (pmoves[0]["x"], pmoves[0]["y"]) if pmoves else (lp[0][0], lp[0][1])
        rapid = tpv._mv("rapid", first_xy[0], first_xy[1], z_ref)
        _decorate(rapid, first_xy, first_xy, ctx, z_move=z_ref)
        pmoves.insert(0, rapid)
        actual_offset = (abs(distance) if distance >= 0.0 else 0.0)
        item = {
            "kind": "core" if distance < 0.0 else "nocore",
            "direction": direction,
            "offset": round(actual_offset, 4) if distance >= 0.0 else round(base, 4),
            "stock_extra": 0.0,
            "d_number": d0 + pi,
            "condition": condition, "feed": feed, "compensation": comp,
            "moves": pmoves,
        }
        if comp == "control":
            item["compensation_code"] = "G41" if direction == "ccw" else "G42"
            item["compensation_d"] = int(d0 + pi)
        else:
            item["compensation_code"] = ""
        result_passes.append(item)
        total_cut += ln
    for pi, p in enumerate(result_passes):
        for mv in p["moves"]:
            m2 = dict(mv)
            m2["pass_index"] = pi
            flat_moves.append(m2)
    meta = {
        "setup": geo.wire_setup_summary(ctx), "compensation": comp,
        "side": "inside", "wire_diameter": round(wire_r * 2.0, 4), "gap": round(gap, 4),
        "offset_base": round(base, 4), "offset": round(base + stock, 4),
        "entry_type": entry_type, "entry_radius": entry_radius,
        "start_hole": [round(hole[0], 4), round(hole[1], 4)] if hole is not None else None,
        "taper_angle": 0.0, "taper_mode": "inward", "taper_reference": "upper",
        "corner_treatment": str(passes_cfg.get("wire_corner_treatment", "sharp")),
        "bridge": None, "max_angle_deg": 0.0,
        "max_machine_angle": float(passes_cfg.get("wire_max_angle", 30.0) or 30.0),
        "core_consumed": bool(core_consumed), "nocore_stepover": round(eff_step, 4),
        "nocore_passes": len(loops), "core_radius": round(r_core, 4),
        "incomplete": bool(incomplete), "incomplete_reason": incomplete_reason,
        "g92": [round((hole[0] if hole is not None else 0.0), 4),
                round((hole[1] if hole is not None else 0.0), 4)],
    }
    return {
        "kind": "wire_nocore", "moves": flat_moves, "warnings": warnings,
        "origin": [round(ctx["origin_x"], 4), round(ctx["origin_y"], 4), 0.0],
        "passes": len(result_passes), "wire_passes": result_passes,
        "cut_length": round(total_cut, 3), "wire": meta,
        "levels": [round(ctx["piece_bottom"], 4), round(ctx["piece_top"], 4)],
        "offsets": [round(d, 4) for d, _lp in loops],
        "core_consumed": bool(core_consumed), "nocore_stepover": round(eff_step, 4),
        "incomplete": bool(incomplete), "incomplete_reason": incomplete_reason,
        "offset": meta["offset"], "compensation": comp,
    }


def generate_wire_toolpath(operation: Any, doc: Any | None = None) -> dict[str, Any]:
    kind = str(getattr(operation, "Kind", "") or "")
    if kind == "wire_contour":
        return _generate_contour(operation, doc)
    if kind == "wire_taper":
        return _generate_taper(operation, doc)
    if kind == "wire_4axis":
        return _generate_4axis(operation, doc)
    if kind == "wire_nocore":
        return _generate_nocore(operation, doc)
    raise ToolpathError(f"Estratégia de fio não suportada: {kind}")
