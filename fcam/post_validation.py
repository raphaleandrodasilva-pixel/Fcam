"""Descritor de capacidades e validação pré-emissão dos pós Fanuc (Marco 3).

Cada pós declara o que suporta e a validação roda antes de montar as linhas do
G-code. Casos não suportados param com mensagem clara; não há fallback silencioso
para ciclos/movimentos desconhecidos.
"""

from __future__ import annotations

import json
import math
from typing import Any

from . import models


class PostValidationError(RuntimeError):
    """Falha de validação que impede a emissão do G-code."""


CAPABILITIES: dict[str, dict[str, Any]] = {
    "milling": {
        "id": "fanuc_mill", "units": ("mm", "in"), "decimal_precision": 3,
        "arc_format": "I/J/K", "planes": ("G17", "G18", "G19"),
        "cycles": ("G81", "G82", "G83", "G73", "G84", "G74", "G85", "G86", "G89", "G76"),
        "return_planes": ("G98", "G99"), "axis_limits": "AxisLimitsJson (mm)",
        "start": "%, O, unidade/planos, T/M06/G43, S/M03, refrigeração, WCS",
        "end": "G40, G00 Z seguro, M09, M05, retorno Z, M30, %",
        "move_types": ("rapid", "retract", "cut", "ramp", "plunge", "lead_in",
                       "lead_out", "link", "dwell", "tap", "arc_cw", "arc_ccw",
                       "thread_pass"),
    },
    "turning": {
        "id": "fanuc_lathe", "units": ("mm", "in"), "decimal_precision": 3,
        "arc_format": "I/K", "planes": ("G18",), "cycles": ("G76",),
        "return_planes": ("G99",), "axis_limits": "AxisLimitsJson (mm)",
        "start": "%, O, unidade/G18/G99, G28, T, WCS, G50/G96-G97/M03, M08",
        "end": "M09, M05, G28 U0 W0, M30, %",
        "move_types": ("rapid", "retract", "cut", "ramp", "plunge", "lead_in",
                       "lead_out", "link", "dwell", "tap", "arc_cw", "arc_ccw",
                       "thread_pass"),
    },
    "wire": {
        "id": "fanuc_wire", "units": ("mm", "in"), "decimal_precision": 3,
        "arc_format": "I/J", "planes": ("G17",), "cycles": (),
        "return_planes": (), "axis_limits": "AxisLimitsJson (mm)",
        "start": "%, O, unidade/G17, G92, M60, G41/G42 opcional",
        "end": "G40, M50, G00 X0 Y0, M30, %",
        "move_types": ("rapid", "retract", "cut", "ramp", "plunge", "lead_in",
                       "lead_out", "link", "dwell", "tap", "arc_cw", "arc_ccw",
                       "thread_pass", "program_stop"),
    },
}

_DRILL_CYCLE_CODES = {
    "drill": "G81", "peck": "G83", "chip_break": "G73", "tap": "G84",
    "ream": "G85", "bore": "G86/G89", "counterbore": "G82",
    "tap_left": "G74", "fine_bore": "G76",
}


def capabilities_for(family: str) -> dict[str, Any]:
    try:
        return dict(CAPABILITIES[str(family)])
    except KeyError as exc:
        raise PostValidationError(f"Família de pós desconhecida: {family!r}.") from exc


def validate_tool(operation: Any, family: str, tool: dict[str, Any] | None) -> None:
    tool_obj = getattr(operation, "Tool", None)
    if family == "wire":
        # No fio a ferramenta é o próprio fio (parâmetros de passes); não exige fresa.
        return
    if tool_obj is None or not isinstance(tool, dict) or not tool:
        raise PostValidationError("Operação sem ferramenta válida para pós-processar.")
    try:
        errors = models.validate_tool(tool)
    except Exception as exc:
        raise PostValidationError(f"Não foi possível validar a ferramenta: {exc}") from exc
    if errors:
        raise PostValidationError("Ferramenta inválida: " + "; ".join(errors[:4]))


def validate_moves(moves: Any, family: str) -> None:
    caps = capabilities_for(family)
    allowed = set(caps["move_types"])
    if not isinstance(moves, list) or not moves:
        raise PostValidationError("A operação não tem movimentos para pós-processar.")
    for idx, mv in enumerate(moves):
        if not isinstance(mv, dict):
            raise PostValidationError(f"Movimento {idx} inválido (esperado objeto de movimento).")
        typ = str(mv.get("type", "cut"))
        if typ not in allowed:
            raise PostValidationError(
                f"Movimento {idx} tem tipo não suportado pelo pós {caps['id']}: {typ!r}."
            )
        for key in ("x", "y", "z", "i", "j", "k", "u", "v"):
            if key not in mv or mv.get(key) is None:
                continue
            try:
                val = float(mv[key])
            except (TypeError, ValueError) as exc:
                raise PostValidationError(
                    f"Movimento {idx}: coordenada {key.upper()} inválida ({mv[key]!r})."
                ) from exc
            if not math.isfinite(val):
                raise PostValidationError(f"Movimento {idx}: coordenada {key.upper()} não finita.")
        if typ not in ("dwell", "program_stop"):
            for key in ("x", "y", "z"):
                if key not in mv or mv.get(key) is None:
                    raise PostValidationError(
                        f"Movimento {idx} ({typ}) está sem coordenada {key.upper()}."
                    )


def _arc_axes(plane: str) -> tuple[str, str, str, str]:
    if plane == "G17":
        return "x", "y", "i", "j"
    if plane == "G18":
        return "x", "z", "i", "k"
    if plane == "G19":
        return "y", "z", "j", "k"
    raise PostValidationError(f"Plano de arco não suportado: {plane!r}.")


def validate_arcs(moves: list[dict[str, Any]], family: str, *,
                  tolerance: float = 0.01) -> None:
    caps = capabilities_for(family)
    planes = set(caps["planes"])
    default_plane = "G18" if family == "turning" else "G17"
    tol = max(1e-4, float(tolerance or 0.01))
    prev: dict[str, Any] | None = None
    for idx, mv in enumerate(moves):
        typ = str(mv.get("type", "cut"))
        arc_meta = str(mv.get("arc", "") or "")
        is_arc = bool(arc_meta) or typ in ("arc_cw", "arc_ccw")
        if not is_arc:
            prev = mv
            continue
        if prev is None:
            raise PostValidationError(f"Arco no movimento {idx} sem ponto inicial.")
        plane = str(mv.get("plane") or mv.get("arc_plane") or default_plane).upper()
        if plane not in ("G17", "G18", "G19"):
            raise PostValidationError(f"Plano inválido no arco do movimento {idx}: {plane!r}.")
        if plane not in planes:
            raise PostValidationError(
                f"Arco no movimento {idx} no plano {plane} não é suportado pelo pós {caps['id']} "
                f"(planos suportados: {', '.join(sorted(planes))})."
            )
        a0, a1, o0, o1 = _arc_axes(plane)
        x0 = float(prev.get(a0, 0.0)); y0 = float(prev.get(a1, 0.0))
        x1 = float(mv.get(a0, 0.0)); y1 = float(mv.get(a1, 0.0))
        try:
            i0 = float(mv.get(o0, 0.0) or 0.0)
            i1 = float(mv.get(o1, 0.0) or 0.0)
        except (TypeError, ValueError) as exc:
            raise PostValidationError(f"Movimento {idx}: offset de centro de arco inválido.") from exc
        cx, cy = x0 + i0, y0 + i1
        r0 = math.hypot(x0 - cx, y0 - cy)
        r1 = math.hypot(x1 - cx, y1 - cy)
        if not math.isfinite(r0) or not math.isfinite(r1):
            raise PostValidationError(f"Arco no movimento {idx} tem raio não finito.")
        if r0 <= tol:
            raise PostValidationError(
                f"Arco degenerado no movimento {idx}: raio nulo/centro coincidente com o início."
            )
        if abs(r1 - r0) > max(2.0 * tol, 1e-3):
            raise PostValidationError(
                f"Arco inválido no movimento {idx}: raio inicial {r0:.4f} difere do raio final "
                f"{r1:.4f} além da tolerância {tol:.4f} mm."
            )
        if math.hypot(x1 - x0, y1 - y0) <= 1e-12 and abs(i0) + abs(i1) <= tol:
            raise PostValidationError(
                f"Arco degenerado no movimento {idx}: pontos coincidentes e centro sem raio."
            )
        prev = mv


def axis_limits(setup: Any) -> dict[str, tuple[float, float]]:
    """Limites de curso: AxisLimitsJson do Setup ou, se vazio, o curso da máquina cadastrada."""
    raw = getattr(setup, "AxisLimitsJson", "") if setup is not None else ""
    if not raw or not str(raw).strip():
        try:
            from .machines import machine_for_setup, travel_limits
            return travel_limits(machine_for_setup(setup))
        except Exception:
            return {}
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except Exception as exc:
        raise PostValidationError(f"AxisLimitsJson inválido: {exc}") from exc
    if not isinstance(data, dict):
        raise PostValidationError("AxisLimitsJson precisa ser um objeto JSON {X:[min,max], ...}.")
    out: dict[str, tuple[float, float]] = {}
    for axis, span in data.items():
        key = str(axis).strip().upper()
        if key not in ("X", "Y", "Z"):
            raise PostValidationError(f"Limite de eixo inválido: {axis!r} (use X, Y ou Z).")
        if isinstance(span, dict):
            lo, hi = span.get("min"), span.get("max")
        elif isinstance(span, (list, tuple)) and len(span) == 2:
            lo, hi = span[0], span[1]
        else:
            raise PostValidationError(f"Limite do eixo {key} deve ser [min, max] ou {{min,max}}.")
        try:
            lo_f, hi_f = float(lo), float(hi)
        except (TypeError, ValueError) as exc:
            raise PostValidationError(f"Limite do eixo {key} inválido.") from exc
        if not (math.isfinite(lo_f) and math.isfinite(hi_f)) or lo_f > hi_f:
            raise PostValidationError(f"Limite do eixo {key} inválido: min > max ou não finito.")
        out[key] = (lo_f, hi_f)
    return out


def validate_limits(setup: Any, moves: list[dict[str, Any]], family: str) -> None:
    limits = axis_limits(setup)
    if not limits:
        return
    for idx, mv in enumerate(moves):
        typ = str(mv.get("type", "cut"))
        if typ in ("dwell", "program_stop"):
            continue
        x = float(mv.get("x", 0.0)); y = float(mv.get("y", 0.0)); z = float(mv.get("z", 0.0))
        machine = {"X": (2.0 * x if family == "turning" else x), "Y": y, "Z": z}
        for axis, (lo, hi) in limits.items():
            val = machine[axis]
            if val < lo - 1e-9 or val > hi + 1e-9:
                raise PostValidationError(
                    f"Movimento {idx}: coordenada {axis}={val:.3f} mm fora do limite "
                    f"configurado [{lo:g}, {hi:g}] mm."
                )


def validate_cycles(operation: Any, data: dict[str, Any], params: dict[str, Any] | None,
                    family: str) -> None:
    caps = capabilities_for(family)
    kind = str(getattr(operation, "Kind", "") or data.get("kind", "") or "")
    if family == "milling" and kind == "mill_drill":
        passes_cfg = (params or {}).get("passes", {}) if isinstance(params, dict) else {}
        cycle = str(data.get("cycle", passes_cfg.get("drill_cycle", "drill")) or "drill")
        code = _DRILL_CYCLE_CODES.get(cycle)
        if not code:
            raise PostValidationError(f"Ciclo de furação não suportado pelo pós: {cycle!r}.")
        bad_codes = [c for c in code.split("/") if c not in caps["cycles"]]
        if bad_codes:
            raise PostValidationError(
                f"Ciclo {cycle!r} ({code}) não suportado pelo pós {caps['id']}."
            )
        ret_plane = str(passes_cfg.get("drill_return_plane", data.get("return_plane", "G99")) or "G99").upper()
        if ret_plane not in caps["return_planes"]:
            raise PostValidationError(
                f"Plano de retorno inválido para furação: {ret_plane!r} (use G98 ou G99)."
            )
    elif family == "turning" and kind == "lathe_thread":
        if "G76" not in caps["cycles"]:
            raise PostValidationError("O pós de torneamento não declara suporte ao ciclo G76.")
    elif family == "wire":
        if not isinstance(data.get("wire_passes"), list) or not data.get("wire_passes"):
            raise PostValidationError("A operação de fio não tem passadas válidas.")


def validate_machine(setup: Any, tool: dict[str, Any] | None, params: dict[str, Any] | None,
                     family: str) -> list[str]:
    """Confere a operação contra a máquina cadastrada do Setup; erros bloqueiam, avisos voltam."""
    try:
        from .machines import check_operation, machine_for_setup
        machine = machine_for_setup(setup)
    except Exception:
        return []
    if not machine:
        return []
    rpm = feed = 0.0
    if isinstance(params, dict) and family != "wire":
        try:
            from . import operation_params as op
            merged = op.merge_parameters(params)
            rpm = float(op.effective_rpm(merged, tool))
            feed = float(op.effective_feed_rate(merged, tool))
        except Exception:
            pass
    errors, warns = check_operation(machine, family=family, rpm=rpm, feed=feed, tool=tool,
                                    wcs=str(getattr(setup, "WCSName", "") or ""))
    if errors:
        raise PostValidationError(errors[0])
    return warns


def validate_all(operation: Any, data: dict[str, Any], moves: list[dict[str, Any]],
                 setup: Any, tool: dict[str, Any] | None, params: dict[str, Any] | None,
                 family: str) -> None:
    """Validação completa antes de montar linhas de G-code."""
    validate_tool(operation, family, tool)
    validate_moves(moves, family)
    passes_cfg = (params or {}).get("passes", {}) if isinstance(params, dict) else {}
    tol = float(passes_cfg.get("tolerance", 0.01) or 0.01) if isinstance(passes_cfg, dict) else 0.01
    validate_arcs(moves, family, tolerance=tol)
    validate_limits(setup, moves, family)
    validate_machine(setup, tool, params, family)
    validate_cycles(operation, data, params, family)
