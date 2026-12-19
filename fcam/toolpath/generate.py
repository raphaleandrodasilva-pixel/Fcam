"""Despacho da geração por tipo de operação, políticas de ligação e cache da trajetória."""

from __future__ import annotations

import copy
import json
import math
from typing import Any

from .. import links as linkmod
from .. import operation_params as op
from .errors import GenerationCancelled, ToolpathError  # noqa: F401
from .progress import report_progress  # noqa: F401
from .geometry import stock_context_for_setup  # noqa: F401
from .moves import _mv  # noqa: F401
from .geometry import _tangent_lead_arc  # noqa: F401
from .masks import _apply_extra_move_masks, _move_mask_checker  # noqa: F401
from .contour import generate_contour_toolpath  # noqa: F401
from .face import generate_face_toolpath  # noqa: F401
from .pocket import generate_pocket_toolpath  # noqa: F401
from .drill import generate_drill_toolpath  # noqa: F401
from .entry import apply_entry_point, apply_pre_drill_entry  # noqa: F401


class _Rest3DProxy:
    def __init__(self, params: dict[str, Any], geometry: dict[str, Any]):
        self._params = copy.deepcopy(params)
        self._geometry = copy.deepcopy(geometry)

    def get_parameters(self, _operation: Any = None) -> dict[str, Any]:
        return copy.deepcopy(self._params)

    def get_geometry(self, _operation: Any = None) -> dict[str, Any]:
        return copy.deepcopy(self._geometry)


class _Rest3DOperation:
    Kind = "mill_3d_rest"

    def __init__(self, operation: Any, params: dict[str, Any], geometry: dict[str, Any], label: str):
        self.Document = operation.Document
        self.Setup = getattr(operation, "Setup", None)
        self.Tool = getattr(operation, "Tool", None)
        self.Label = label
        self.Proxy = _Rest3DProxy(params, geometry)


def _apply_3d_rest_option(operation: Any, result: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    passes = params.get("passes", {}) if isinstance(params.get("passes"), dict) else {}
    if not bool(passes.get("rest_machining", False)):
        return result
    tool_obj = getattr(operation, "Tool", None)
    try:
        tool = tool_obj.Proxy.get_tool_data(tool_obj) if tool_obj is not None else {}
    except Exception:
        tool = {}
    dia = float(tool.get("diameter", 0.0) or 0.0)
    try:
        prev_d = float(passes.get("rest_tool_diameter", 0.0) or 0.0)
    except (TypeError, ValueError):
        prev_d = 0.0
    if dia <= 0.0 or prev_d <= dia + 1e-6:
        return result
    try:
        from ..mill3d import toolpath as tp3
        p = copy.deepcopy(params)
        p.setdefault("passes", {})["rest_previous_diameter"] = prev_d
        p["passes"].setdefault("rest_threshold", 0.05)
        geometry = operation.Proxy.get_geometry(operation)
        wrapper = _Rest3DOperation(operation, p, geometry if isinstance(geometry, dict) else {},
                                   f"{getattr(operation, 'Label', 'Operação')} (Rest)")
        rest = tp3.generate_rest_toolpath(wrapper, operation.Document)
    except Exception as exc:
        warns = list(result.get("warnings", []) or [])
        warns.append(f"Rest 3D não gerou passe extra: {exc}")
        result = dict(result)
        result["warnings"] = warns
        return result
    extra_moves = list(rest.get("moves") or [])
    if not extra_moves:
        return result
    result = dict(result)
    moves = list(result.get("moves") or [])
    moves.extend(extra_moves)
    result["moves"] = moves
    result["cut_length"] = round(float(result.get("cut_length", 0.0) or 0.0) + float(rest.get("cut_length", 0.0) or 0.0), 3)
    result["rest_passes"] = int(rest.get("passes", 0) or 0)
    result["rest_previous_diameter"] = prev_d
    warns = list(result.get("warnings", []) or []) + list(rest.get("warnings", []) or [])
    result["warnings"] = warns
    return result


def _demote_unsafe_stay_down(operation: Any, result: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    """"Permanecer abaixo" seguro: ligação em avanço que bate na peça (UNSAFE)
    ou que não pôde ser verificada (UNKNOWN, sem prova do gerador) vira
    retração → rápido → descida, só naquele trecho."""
    moves = list(result.get("moves") or [])
    if not moves:
        return result

    def _bad(mv: dict[str, Any]) -> bool:
        st = str(mv.get("link_state", ""))
        if st == linkmod.UNSAFE:
            return True
        return st == linkmod.UNKNOWN and not mv.get("guarded")

    if not any(str(m.get("type", "")) == "link" and _bad(m) for m in moves):
        return result
    reasons = []
    for m in moves:
        if str(m.get("type", "")) == "link" and _bad(m):
            rs = str(m.get("link_reason", "") or m.get("link_state", ""))
            if rs and rs not in reasons:
                reasons.append(rs)
    try:
        setup = getattr(operation, "Setup", None)
        ctx = stock_context_for_setup(setup)
        retract = float(op.resolved_heights(params, ctx, setup).get("retract", 0.0))
    except Exception:
        return result
    out: list[dict[str, Any]] = []
    demoted = 0
    i = 0
    n = len(moves)
    while i < n:
        mv = moves[i]
        if str(mv.get("type", "")) != "link":
            out.append(mv)
            i += 1
            continue
        j = i
        while j + 1 < n and str(moves[j + 1].get("type", "")) == "link":
            j += 1
        run = moves[i:j + 1]
        if not any(_bad(m) for m in run) or not out:
            out.extend(run)
            i = j + 1
            continue
        prev = out[-1]
        last = run[-1]
        if float(prev.get("z", 0.0)) < retract - 1e-9:
            out.append(_mv("retract", float(prev["x"]), float(prev["y"]), retract))
        out.append(_mv("rapid", float(last["x"]), float(last["y"]), max(retract, float(prev.get("z", 0.0)))))
        if float(last.get("z", 0.0)) < retract - 1e-9:
            out.append(_mv("plunge", float(last["x"]), float(last["y"]), float(last["z"])))
        demoted += 1
        i = j + 1
    res = dict(result)
    res["moves"] = [{k: v for k, v in m.items() if k not in ("link_state", "link_reason")} for m in out]
    try:
        res = linkmod.annotate_result(operation, res)
    except Exception:
        pass
    warns = list(res.get("warnings") or [])
    warns.append(
        f"Permanecer abaixo: {demoted} ligação(ões) por baixo trocada(s) por retração "
        "(colisão com a peça ou trajeto sem verificação geométrica)."
    )
    res["warnings"] = warns
    res["stay_down_demoted"] = demoted
    res["stay_down_reasons"] = reasons[:5]
    return res


def _apply_link_policy(operation: Any, result: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    """Aplica a política de retração somente com ligações verificadas CLEAR.

    A política pedida e o resultado efetivo ficam explícitos no resultado/status.
    Em ``minimal``/``shortest`` a redução é candidata; se qualquer ligação ficar
    UNSAFE ou UNKNOWN, a retração configurada é mantida (conservadora).
    """
    linking = params.get("linking", {}) if isinstance(params.get("linking"), dict) else {}
    policy = str(linking.get("retract_policy", "full") or "full")
    try:
        safe = max(0.0, float(linking.get("safe_distance", 2.0) or 0.0))
    except (TypeError, ValueError):
        safe = 2.0

    preview_only = bool(getattr(operation, "FcamPreview", False))

    def _finalize(res: dict[str, Any], *, applied: bool, reason: str) -> dict[str, Any]:
        try:
            # Prévia ao vivo: sem verificação de ligações/colisão (cara); ela roda
            # ao criar/salvar a operação e antes do pós.
            out = dict(res) if preview_only else linkmod.annotate_result(operation, res)
            if not preview_only:
                out = _demote_unsafe_stay_down(operation, out, params)
        except Exception as exc:
            out = dict(res)
            warns = list(out.get("warnings") or [])
            warns.append(f"Verificação de ligações indisponível: {exc}")
            out["warnings"] = warns
            out["link_counts"] = {"CLEAR": 0, "UNSAFE": 0, "UNKNOWN": 0}
        out["retract_policy"] = policy
        out["retract_policy_safe_distance"] = safe
        out["retract_policy_applied"] = bool(applied)
        out["retract_policy_reason"] = reason
        return out

    if preview_only:
        return _finalize(result, applied=False, reason="prévia: ligações não verificadas")
    if policy not in ("minimal", "shortest"):
        return _finalize(result, applied=False, reason="política completa (altura de retração configurada)")
    if safe <= 1e-9:
        return _finalize(result, applied=False, reason="distância de segurança zero; retração completa mantida")
    moves = list(result.get("moves") or [])
    if not moves:
        return result
    try:
        setup = getattr(operation, "Setup", None)
        ctx = stock_context_for_setup(setup)
        heights = op.resolved_heights(params, ctx, setup)
        retract = float(heights.get("retract", 0.0) or 0.0)
    except Exception:
        return _finalize(result, applied=False, reason="altura de retração indisponível; retração completa mantida")
    cut_types = {"cut", "ramp", "arc_cw", "arc_ccw", "lead_in", "lead_out"}
    n = len(moves)
    prev_cut = [None] * n
    last_z = None
    for idx, mv in enumerate(moves):
        if str(mv.get("type", "")) in cut_types:
            last_z = float(mv.get("z", 0.0))
        prev_cut[idx] = last_z
    next_cut = [None] * n
    nxt_z = None
    for idx in range(n - 1, -1, -1):
        mv = moves[idx]
        if str(mv.get("type", "")) in cut_types:
            nxt_z = float(mv.get("z", 0.0))
        next_cut[idx] = nxt_z
    # Cada trecho entre blocos de corte é uma ligação; ligações reduzidas que
    # ficarem UNSAFE/UNKNOWN voltam à retração completa individualmente.
    gap_of = [0] * n
    gap = 0
    for idx, mv in enumerate(moves):
        if str(mv.get("type", "")) in cut_types:
            if idx + 1 < n and str(moves[idx + 1].get("type", "")) not in cut_types:
                gap += 1
        gap_of[idx] = gap

    def _build(keep_full: set[int]) -> tuple[list[dict[str, Any]], list[int], set[int]]:
        out_l: list[dict[str, Any]] = []
        origin: list[int] = []
        reduced: set[int] = set()
        for idx, mv in enumerate(moves):
            typ = str(mv.get("type", ""))
            if typ in ("retract", "rapid") and gap_of[idx] not in keep_full:
                z = float(mv.get("z", 0.0))
                pz, nz = prev_cut[idx], next_cut[idx]
                if abs(z - retract) <= 1e-5 and pz is not None and nz is not None:
                    travel = min(retract, max(pz, nz) + safe)
                    if travel < retract - 1e-5:
                        nm = dict(mv)
                        nm["z"] = round(travel, 4)
                        # Rápido baixo provado CLEAR pelo módulo de ligações (senão é
                        # revertido à retração completa): o validador confia nele.
                        nm["verified_link"] = True
                        reduced.add(gap_of[idx])
                        if typ == "retract" and policy == "shortest":
                            continue
                        out_l.append(nm)
                        origin.append(idx)
                        continue
            out_l.append(mv)
            origin.append(idx)
        return out_l, origin, reduced

    keep_full: set[int] = set()
    out, origin, reduced = _build(keep_full)
    if not reduced:
        return _finalize(result, applied=False, reason="nenhuma retração candidata à redução")
    total = len(reduced)
    last_detail = ""
    for _round in range(4):
        candidate = dict(result)
        candidate["moves"] = out
        candidate_ann = _finalize(candidate, applied=True, reason=f"política {policy} aplicada com ligações CLEAR")
        bad = {
            gap_of[origin[j]]
            for j, mv in enumerate(candidate_ann.get("moves") or [])
            if j < len(origin) and str(mv.get("link_state", "CLEAR")) in ("UNSAFE", "UNKNOWN")
        }
        bad &= reduced
        last_detail = linkmod.summary_text(candidate_ann.get("link_counts") or {})
        if not bad:
            kept = len(reduced)
            if kept < total:
                candidate_ann["retract_policy_reason"] = (
                    f"política {policy} aplicada em {kept} de {total} ligações; "
                    f"{total - kept} mantiveram a retração completa (sem prova CLEAR)"
                )
            return candidate_ann
        keep_full |= bad
        out, origin, reduced = _build(keep_full)
        if not reduced:
            break
    return _finalize(
        result, applied=False,
        reason=f"retração completa mantida: candidato {policy} ficou {last_detail} (sem prova CLEAR)",
    )

def _apply_entry_exit_links(operation: Any, result: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    """Insere movimentos de entrada/saída (lead-in/out) em Adaptive e 3D."""
    linking = params.get("linking", {}) if isinstance(params.get("linking"), dict) else {}
    in_type = str(linking.get("lead_in_type", "none") or "none")
    out_type = str(linking.get("lead_out_type", "none") or "none")
    try:
        in_size = max(0.0, float(linking.get("lead_in_size", 0.0) or 0.0)) if in_type != "none" else 0.0
        out_size = max(0.0, float(linking.get("lead_out_size", 0.0) or 0.0)) if out_type != "none" else 0.0
    except (TypeError, ValueError):
        return result
    if in_size <= 1e-9 and out_size <= 1e-9:
        return result
    moves = list(result.get("moves") or [])
    if not moves:
        return result
    cut_types = {"cut", "ramp", "arc_cw", "arc_ccw"}
    try:
        mask_ok = _move_mask_checker(operation, getattr(operation, "Document", None))
    except Exception:
        mask_ok = None

    surf_ok = _surface_clear_checker(operation, params)

    def pt_ok(x: float, y: float, z: float | None) -> bool:
        if mask_ok is not None and not mask_ok(x, y):
            return False
        return surf_ok is None or z is None or surf_ok(x, y, z)

    def seg_ok(x0: float, y0: float, x1: float, y1: float, z: float | None = None) -> bool:
        # Extensões de entrada/saída não podem entrar em Check/Avoid/Trim nem,
        # em 3D, na peça (a entrada/saída fica na Z do ponto de corte).
        if mask_ok is None and surf_ok is None:
            return True
        return all(pt_ok(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, z) for t in (0.0, 0.25, 0.5, 0.75, 1.0))

    in_sweep = float(linking.get("lead_in_sweep_angle", 90.0) or 90.0)
    out_sweep = float(linking.get("lead_out_sweep_angle", 90.0) or 90.0)

    def arc_ok(st: tuple[float, float], en: tuple[float, float], ai: float, aj: float, ak: str,
               z: float | None = None) -> bool:
        if mask_ok is None and surf_ok is None:
            return True
        cx, cy = st[0] + ai, st[1] + aj
        r = math.hypot(ai, aj)
        a0 = math.atan2(st[1] - cy, st[0] - cx)
        a1 = math.atan2(en[1] - cy, en[0] - cx)
        if ak == "arc_ccw" and a1 < a0:
            a1 += 2 * math.pi
        if ak == "arc_cw" and a1 > a0:
            a1 -= 2 * math.pi
        return all(pt_ok(cx + r * math.cos(a0 + (a1 - a0) * t / 6), cy + r * math.sin(a0 + (a1 - a0) * t / 6), z)
                   for t in range(7))

    out: list[dict[str, Any]] = []
    changed = False
    i = 0
    n = len(moves)
    while i < n:
        mv = moves[i]
        if str(mv.get("type", "")) in cut_types and (i == 0 or str(moves[i - 1].get("type", "")) not in cut_types):
            j = i
            while j + 1 < n and str(moves[j + 1].get("type", "")) in cut_types:
                j += 1
            block = [dict(m) for m in moves[i:j + 1]]
            if in_size > 0.0 and len(block) >= 2 and out:
                p0, p1 = block[0], block[1]
                dx = float(p1.get("x", 0.0)) - float(p0.get("x", 0.0))
                dy = float(p1.get("y", 0.0)) - float(p0.get("y", 0.0))
                L = math.hypot(dx, dy)
                prev = out[-1]
                if L > 1e-9 and str(prev.get("type", "")) in ("plunge", "rapid", "link", "retract") and abs(float(prev.get("z", 0.0)) - float(p0.get("z", 0.0))) < 1e-5:
                    ux, uy = dx / L, dy / L
                    ax = float(p0.get("x", 0.0)) - ux * in_size
                    ay = float(p0.get("y", 0.0)) - uy * in_size
                lead_mv = None
                if (in_type == "arc" and L > 1e-9 and str(prev.get("type", "")) in ("plunge", "rapid", "link", "retract")
                        and abs(float(prev.get("z", 0.0)) - float(p0.get("z", 0.0))) < 1e-5):
                    pxy = (float(p0.get("x", 0.0)), float(p0.get("y", 0.0)))
                    for left in (True, False):  # lado livre de Check/Avoid/Trim
                        st, _e, ai, aj, ak = _tangent_lead_arc(pxy, (ux, uy), in_size, in_sweep, left, True)
                        if arc_ok(st, pxy, ai, aj, ak, float(p0.get("z", 0.0))):
                            ax, ay = st
                            lead_mv = {"type": "lead_in", "x": round(pxy[0], 4), "y": round(pxy[1], 4),
                                       "z": float(p0.get("z", 0.0)), "arc": ak, "i": round(ai, 4), "j": round(aj, 4)}
                            break
                if lead_mv is None and (L > 1e-9 and str(prev.get("type", "")) in ("plunge", "rapid", "link", "retract")
                        and abs(float(prev.get("z", 0.0)) - float(p0.get("z", 0.0))) < 1e-5
                        and seg_ok(ax, ay, float(p0.get("x", 0.0)), float(p0.get("y", 0.0)),
                                   float(p0.get("z", 0.0)))):
                    lead_mv = {"type": "lead_in", "x": round(float(p0.get("x", 0.0)), 4),
                               "y": round(float(p0.get("y", 0.0)), 4), "z": float(p0.get("z", 0.0))}
                if lead_mv is not None:
                    prev["x"] = round(ax, 4)
                    prev["y"] = round(ay, 4)
                    block.insert(0, lead_mv)
                    changed = True
            if out_size > 0.0:
                cut_idx = [k for k, m in enumerate(block) if str(m.get("type", "")) in cut_types]
                if len(cut_idx) >= 2:
                    a, b = block[cut_idx[-2]], block[cut_idx[-1]]
                    dx = float(b.get("x", 0.0)) - float(a.get("x", 0.0))
                    dy = float(b.get("y", 0.0)) - float(a.get("y", 0.0))
                    L = math.hypot(dx, dy)
                    if L > 1e-9:
                        ux, uy = dx / L, dy / L
                        ex = float(b.get("x", 0.0)) + ux * out_size
                        ey = float(b.get("y", 0.0)) + uy * out_size
                    out_mv = None
                    if L > 1e-9 and out_type == "arc":
                        bxy = (float(b.get("x", 0.0)), float(b.get("y", 0.0)))
                        for left in (True, False):
                            _s, en, ai, aj, ak = _tangent_lead_arc(bxy, (ux, uy), out_size, out_sweep, left, False)
                            if arc_ok(bxy, en, ai, aj, ak, float(b.get("z", 0.0))):
                                out_mv = {"type": "lead_out", "x": round(en[0], 4), "y": round(en[1], 4),
                                          "z": float(b.get("z", 0.0)), "arc": ak, "i": round(ai, 4), "j": round(aj, 4)}
                                break
                    if out_mv is None and L > 1e-9 and seg_ok(float(b.get("x", 0.0)), float(b.get("y", 0.0)), ex, ey,
                                                              float(b.get("z", 0.0))):
                        out_mv = {"type": "lead_out", "x": round(ex, 4), "y": round(ey, 4), "z": float(b.get("z", 0.0))}
                    if out_mv is not None:
                        block.insert(cut_idx[-1] + 1, out_mv)
                        changed = True
            out.extend(block)
            i = j + 1
        else:
            out.append(mv)
            i += 1
    if changed:
        result = dict(result)
        result["moves"] = out
    return result


def _apply_pattern_offset(operation: Any, result: dict[str, Any]) -> dict[str, Any]:
    try:
        ox = float(getattr(operation, "PatternOffsetX", 0.0) or 0.0)
        oy = float(getattr(operation, "PatternOffsetY", 0.0) or 0.0)
    except (TypeError, ValueError):
        return result
    if abs(ox) <= 1e-12 and abs(oy) <= 1e-12:
        return result
    moves = []
    for mv in result.get("moves") or []:
        nm = dict(mv)
        if "x" in nm:
            nm["x"] = round(float(nm.get("x", 0.0)) + ox, 4)
        if "y" in nm:
            nm["y"] = round(float(nm.get("y", 0.0)) + oy, 4)
        moves.append(nm)
    result = dict(result)
    result["moves"] = moves
    result["pattern_offset"] = [round(ox, 4), round(oy, 4)]
    return result


def _surface_clear_checker(operation: Any, params: dict[str, Any]):
    """3D: função (x, y, z) -> a ponta em z não invade a peça (drop-cutter)."""
    kind = str(getattr(operation, "Kind", "") or "")
    if not kind.startswith("mill_3d_"):
        return None
    try:
        from ..mill3d import base as m3
        from . import validate as _val
        setup = getattr(operation, "Setup", None)
        shape = getattr(getattr(setup, "Model", None), "Shape", None)
        tool_obj = getattr(operation, "Tool", None)
        if shape is None or tool_obj is None:
            return None
        ctx = stock_context_for_setup(setup)
        if ctx.get("rotation_identity", True) is False:
            return None
        stock_s = max(0.0, float(params.get("passes", {}).get("stock_3d", 0.0) or 0.0))
        cutter = m3.cutter_from_tool(tool_obj.Proxy.get_tool_data(tool_obj), stock_s)
        origin = (float(ctx.get("origin_x", 0.0)), float(ctx.get("origin_y", 0.0)), float(ctx.get("origin_z", 0.0)))
        mesh = _val._gouge_mesh(shape, origin)
    except Exception:
        return None

    def ok(x: float, y: float, z: float) -> bool:
        return z >= m3.effective_to_real(m3.drop_cutter(mesh, cutter, x, y), stock_s) - 0.01

    return ok


def _refine_3d_gouges(operation: Any, result: dict[str, Any]) -> dict[str, Any]:
    """Subdivide trechos 3D que cortariam a peça entre duas amostras."""
    try:
        from ..mill3d import base as m3
        from ..mill3d.refine import refine_moves
        from . import validate as _val
        setup = getattr(operation, "Setup", None)
        model = getattr(setup, "Model", None) if setup is not None else None
        shape = getattr(model, "Shape", None) if model is not None else None
        tool_obj = getattr(operation, "Tool", None)
        if shape is None or tool_obj is None:
            return result
        ctx = stock_context_for_setup(setup)
        if ctx.get("rotation_identity", True) is False:
            return result
        p = op.merge_parameters(operation.Proxy.get_parameters(operation))
        stock_s = max(0.0, float(p.get("passes", {}).get("stock_3d", 0.0) or 0.0))
        tool = tool_obj.Proxy.get_tool_data(tool_obj)
        cutter = m3.cutter_from_tool(tool, stock_s)
        origin = (float(ctx.get("origin_x", 0.0)), float(ctx.get("origin_y", 0.0)), float(ctx.get("origin_z", 0.0)))
        mesh = _val._gouge_mesh(shape, origin)
        tol = max(0.005, float(p.get("passes", {}).get("tolerance", 0.01) or 0.01))
        moves, n = refine_moves(list(result["moves"]), mesh, cutter, stock_s, tol)
    except Exception:
        return result
    if n:
        result = dict(result)
        result["moves"] = moves
        result["refined_points"] = n
    return result


def generate_operation(operation: Any) -> dict[str, Any]:
    """Gera e grava a trajetória na operação; nunca levanta exceção."""
    doc = operation.Document
    try:
        kind = str(getattr(operation, "Kind", ""))
        report_progress(4, "Preparando operação…")
        try:
            report_progress(8, "Resolvendo geometria e parâmetros…")
        except Exception:
            pass
        if kind in ("mill_contour_2d", "mill_chamfer_2d", "mill_slot"):
            result = generate_contour_toolpath(operation, doc)
        elif kind == "mill_face":
            result = generate_face_toolpath(operation, doc)
        elif kind == "mill_pocket_2d":
            result = generate_pocket_toolpath(operation, doc)
        elif kind == "mill_drill":
            result = generate_drill_toolpath(operation, doc)
        elif kind == "mill_bore":
            from ..strategies_extra import generate_bore_toolpath
            result = generate_bore_toolpath(operation, doc)
        elif kind == "mill_circle":
            from ..strategies_extra import generate_circle_toolpath
            result = generate_circle_toolpath(operation, doc)
        elif kind == "mill_thread":
            from ..strategies_extra import generate_thread_toolpath
            result = generate_thread_toolpath(operation, doc)
        elif kind == "mill_trace":
            from ..strategies_extra import generate_trace_toolpath
            result = generate_trace_toolpath(operation, doc)
        elif kind == "mill_engrave":
            from ..strategies_extra import generate_engrave_toolpath
            result = generate_engrave_toolpath(operation, doc)
        elif kind == "mill_adaptive":
            from ..strategies_extra import generate_adaptive_toolpath
            result = generate_adaptive_toolpath(operation, doc)
        elif kind == "mill_3d_parallel":
            from ..mill3d.toolpath import generate_parallel_toolpath
            result = generate_parallel_toolpath(operation, doc)
        elif kind == "mill_3d_waterline":
            from ..mill3d.toolpath import generate_waterline_toolpath
            result = generate_waterline_toolpath(operation, doc)
        elif kind == "mill_3d_roughing":
            from ..mill3d.toolpath import generate_roughing_toolpath
            result = generate_roughing_toolpath(operation, doc)
        elif kind in ("mill_3d_horizontal", "mill_3d_scallop", "mill_3d_pencil", "mill_3d_rest"):
            from ..mill3d import toolpath as tp3
            result = tp3.generate_d5_toolpath(operation, doc)
        elif kind in ("mill_3d_steep_shallow", "mill_3d_spiral", "mill_3d_radial",
                      "mill_3d_ramp", "mill_3d_project", "mill_3d_pocket"):
            from ..mill3d import strategies as m3s
            result = m3s.generate_d6_toolpath(operation, doc)
        elif kind.startswith("wire_"):
            from ..wire.toolpath import generate_wire_toolpath
            result = generate_wire_toolpath(operation, doc)
        elif kind.startswith("lathe_"):
            from ..lathe.toolpath import generate_lathe
            result = generate_lathe(operation, doc)
        else:
            from .. import operations
            raise ToolpathError(
                f"A geração de trajetória para “{operations.op_type_label(kind)}” ainda não foi implementada nesta família."
            )
        if kind in ("mill_adaptive", "mill_pocket_2d", "mill_contour_2d", "mill_chamfer_2d", "mill_slot"):
            result = apply_pre_drill_entry(operation, result)
            result = apply_entry_point(operation, result)
            result["ok"] = True
        if kind.startswith("mill_3d_"):
            try:
                from ..mill3d import base as m3base
                if not m3base.ocl_available():
                    result["backend"] = "fcam"   # motor próprio validado: sem aviso
                else:
                    result["backend"] = "opencamlib"
                    warns = list(result.get("warnings", []) or [])
                    warns.insert(0, m3base.opencamlib_unvalidated_warning())
                    result["warnings"] = warns
            except Exception:
                pass
        if result.get("moves") and (
            kind in ("mill_pocket_2d", "mill_adaptive", "mill_contour_2d", "mill_chamfer_2d", "mill_slot")
            or kind.startswith("wire_")
        ):
            result = _apply_extra_move_masks(operation, doc, result)
        try:
            _p = op.merge_parameters(operation.Proxy.get_parameters(operation))
            if result.get("moves"):
                if kind.startswith("mill_3d_") and kind != "mill_3d_rest":
                    result = _apply_3d_rest_option(operation, result, _p)
                result = _apply_link_policy(operation, result, _p)
                if kind == "mill_adaptive" or kind.startswith("mill_3d_"):
                    result = _apply_entry_exit_links(operation, result, _p)
                result = _apply_pattern_offset(operation, result)
            result.setdefault("tolerance", float(_p.get("passes", {}).get("tolerance", 0.01) or 0.0))
            result.setdefault("smoothing", int(_p.get("passes", {}).get("smoothing", 0) or 0))
        except Exception:
            pass
        if kind.startswith("mill_3d_") and kind != "mill_3d_project" and result.get("moves"):
            result = _refine_3d_gouges(operation, result)
        # Validador central: toda operação passa por ele antes de ficar "Gerada".
        from .validate import validate_operation_result
        try:
            _pv = op.merge_parameters(operation.Proxy.get_parameters(operation))
        except Exception:
            _pv = None
        report = validate_operation_result(
            operation, result, _pv,
            check_gouge=not getattr(operation, "skip_heavy_validation", False))
        result["validation"] = report
        if not report["ok"]:
            first = report["errors"][0]
            extra = sum(report["counts"].values()) - 1
            raise ToolpathError(f"[{first['code']}] {first['message']}"
                                + (f" (+{extra} problema(s))" if extra > 0 else ""))
        if report["warnings"]:
            warns = list(result.get("warnings", []) or [])
            warns.extend(f"[{w['code']}] {w['message']}" for w in report["warnings"])
            result["warnings"] = warns
        report_progress(92, "Gravando trajetória na operação…")
        operation.ToolpathJson = json.dumps(result, ensure_ascii=False)
        operation.Status = "Gerada"
        if kind == "mill_drill":
            msg = f"{result['holes']} furo(s), {len(result['moves'])} movimentos, {result['cut_length']:.1f} mm de furação"
        elif kind == "mill_face":
            msg = (
                f"{result['passes']} nível(is), {result.get('passes_lateral', 0)} passe(s) lateral(is), "
                f"{len(result['moves'])} movimentos, {result['cut_length']:.1f} mm de corte"
            )
        elif kind == "mill_pocket_2d":
            msg = (
                f"{result['passes']} passe(s), {result.get('loops', 0)} laço(s), {len(result['moves'])} movimentos, "
                f"{result['cut_length']:.1f} mm de corte"
            )
        else:
            msg = f"{result['passes']} passe(s), {len(result['moves'])} movimentos, {result['cut_length']:.1f} mm de corte"
        if result.get("link_counts"):
            msg += (" · Retração: " + str(result.get("retract_policy", "full"))
                    + " (" + linkmod.summary_text(result["link_counts"]) + ")")
        if result.get("warnings"):
            msg += " — aviso: " + result["warnings"][0]
        operation.StatusMessage = msg
        doc.recompute()
        report_progress(100, "Trajetória gerada.")
        return {"ok": True, **result}
    except ToolpathError as exc:
        cancelled = isinstance(exc, GenerationCancelled)
        operation.ToolpathJson = "[]"
        operation.Status = "Rascunho" if cancelled else "Erro"
        operation.StatusMessage = ("Geração cancelada pelo usuário." if cancelled else str(exc))
        doc.recompute()
        result = {"ok": False, "error": operation.StatusMessage}
        if cancelled:
            result["cancelled"] = True
        return result
    except Exception as exc:
        operation.ToolpathJson = "[]"
        operation.Status = "Erro"
        operation.StatusMessage = f"Erro interno ao gerar trajetória: {exc}"
        doc.recompute()
        return {"ok": False, "error": operation.StatusMessage}


def operation_toolpath(operation: Any) -> dict[str, Any]:
    try:
        data = json.loads(getattr(operation, "ToolpathJson", "") or "[]")
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}
