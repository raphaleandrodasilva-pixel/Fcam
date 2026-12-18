"""Pós-processador Fanuc para erosão a fio (arquivo próprio, primeiro alvo Fanuc).

Usa G92 (posição inicial), G01/G02/G03, G41/G42/G40 com D no controle,
G51/G52/G50 para cônico, U/V em 4 eixos, M60 (enfiamento), M50 (corte do fio)
e M00/M01 para a parada programada da ponte. Códigos de condição de corte e
enfiamento variam por fabricante/modelo; a condição da tabela sai como
comentário e pode ser ajustada no pós da máquina.
"""

from __future__ import annotations

from typing import Any

from .. import coords as coord
from .. import links as linkmod
from .. import operation_params as op
from .. import operations
from .. import post_validation as pv
from .. import units as unit_util
from ..toolpath import operation_toolpath


class WirePostError(RuntimeError):
    """Falha ao gerar o G-code de fio."""


def _num(value: float, decimals: int = 3) -> str:
    text = f"{float(value):.{decimals}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    if text in ("-0", ""):
        text = "0"
    return text


def _safe(text: str) -> str:
    return str(text or "").replace("(", "[").replace(")", "]").replace("\n", " ").strip()


def _resolve_unit(unit: str | None, setup: Any) -> tuple[str, float]:
    try:
        coord.validate_setup_frame(setup)
    except coord.CoordinateError as exc:
        raise WirePostError(str(exc)) from exc
    raw = unit if unit is not None else getattr(setup, "ProgramUnit", "mm")
    try:
        unit_v = unit_util.normalize_unit(raw, default="mm")
    except ValueError as exc:
        raise WirePostError(str(exc)) from exc
    return unit_v, unit_util.unit_factor(unit_v)


def _validate_links(operation: Any, data: dict[str, Any], strict_links: bool = False) -> list[str]:
    try:
        return linkmod.validate_for_post(operation, data, strict_unknown=bool(strict_links))
    except linkmod.LinkSafetyError as exc:
        raise WirePostError(str(exc)) from exc


def _validate_wire(operation: Any, strict_links: bool = False) -> dict[str, Any]:
    kind = str(getattr(operation, "Kind", "") or "")
    if not kind.startswith("wire_"):
        raise WirePostError("Objeto selecionado não é uma operação de fio.")
    status = str(getattr(operation, "Status", "Rascunho") or "Rascunho")
    msg = str(getattr(operation, "StatusMessage", "") or "")
    if getattr(operation, "Suppressed", False):
        raise WirePostError("A operação de fio está suprimida; reative-a antes de gerar G-code.")
    if status == "Erro":
        raise WirePostError(
            "A operação de fio está com erro e não pode gerar G-code."
            + (f" Motivo: {msg}" if msg else "")
        )
    if status == "Desatualizada":
        raise WirePostError("A operação de fio está desatualizada; regenere a trajetória antes de pós-processar.")
    if status != "Gerada":
        raise WirePostError("A operação de fio ainda não foi gerada; gere a trajetória antes de pós-processar.")
    data = operation_toolpath(operation)
    passes = data.get("wire_passes") if isinstance(data, dict) else None
    if not isinstance(passes, list) or not passes:
        raise WirePostError("A operação de fio não tem passadas para pós-processar.")
    _validate_links(operation, data, strict_links)
    try:
        setup = getattr(operation, "Setup", None)
        params = op.merge_parameters(operation.Proxy.get_parameters(operation))
        moves = list(data.get("moves") or [])
        if not moves:
            for pinfo in data.get("wire_passes", []) or []:
                if isinstance(pinfo, dict):
                    moves.extend(pinfo.get("moves") or [])
        pv.validate_all(operation, data, moves, setup, None, params, "wire")
    except pv.PostValidationError as exc:
        raise WirePostError(str(exc)) from exc
    return data


def incomplete_gcode_reason(operation: Any) -> str:
    """Motivo para pedir confirmação antes do G-code (vazio = completo)."""
    try:
        data = operation_toolpath(operation)
    except Exception:
        return ""
    if not isinstance(data, dict):
        return ""
    if data.get("incomplete"):
        return str(data.get("incomplete_reason") or "Trajetória marcada como incompleta.")
    if str(getattr(operation, "Kind", "") or "") == "wire_nocore":
        wire = data.get("wire") if isinstance(data.get("wire"), dict) else {}
        consumed = data.get("core_consumed", wire.get("core_consumed", True))
        if not bool(consumed):
            return "No-core atingiu o limite de passadas antes de consumir todo o miolo."
    return ""


def _wire_pass_lines(pass_info: dict[str, Any], wire_meta: dict[str, Any],
                     *, factor: float = 1.0, unit: str = "mm") -> list[str]:
    lines: list[str] = []
    comp = str(pass_info.get("compensation", wire_meta.get("compensation", "control")))
    code = str(pass_info.get("compensation_code", "") or "")
    d_num = int(pass_info.get("compensation_d", pass_info.get("d_number", 0)) or 0)
    cond = _safe(str(pass_info.get("condition", "C1") or "C1"))
    feed = max(0.01, float(pass_info.get("feed", 6.0) or 6.0))
    kind = str(pass_info.get("kind", "rough"))
    d_txt = f" D{d_num:02d}" if comp == "control" else " CAM"
    lines.append(
        f"(PASSADA {kind.upper()} OFF {_num(float(pass_info.get('offset', 0.0)) * factor)}{d_txt} "
        f"COND {cond} DIR {str(pass_info.get('direction', 'ccw')).upper()})"
    )
    stop_before = str(pass_info.get("stop_before", "") or "")
    if stop_before:
        lines.append(f"{stop_before} (PARADA PROGRAMADA - PONTE)")
    comp_active = False
    # Nunca compensar duas vezes: no modo CAM não emite G41/G42/D.
    if comp == "control" and code in ("G41", "G42"):
        lines.append(f"{code} D{d_num:02d}")
        comp_active = True
    for mv in pass_info.get("moves", []):
        mtype = str(mv.get("type", "cut"))
        xf = float(mv.get("x", 0.0)) * factor
        yf = float(mv.get("y", 0.0)) * factor
        if mtype in ("rapid", "retract"):
            lines.append(f"G00 X{_num(xf)} Y{_num(yf)}")
            continue
        if mtype in ("program_stop", "dwell"):
            if mtype == "program_stop":
                lines.append(str(mv.get("code", "M00")))
            continue
        uv = ""
        if "u" in mv or "v" in mv:
            uv = f" U{_num(float(mv.get('u', 0.0)) * factor)} V{_num(float(mv.get('v', 0.0)) * factor)}"
        arc = str(mv.get("arc", "") or "")
        if arc or mtype in ("arc_cw", "arc_ccw"):
            g = "G02" if arc in ("cw", "arc_cw", "G02") or mtype == "arc_cw" else "G03"
            i = float(mv.get("i", 0.0) or 0.0) * factor
            j = float(mv.get("j", 0.0) or 0.0) * factor
            lines.append(
                f"{g} X{_num(xf)} Y{_num(yf)}{uv} I{_num(i)} J{_num(j)} F{_num(feed * factor, 2)}"
            )
        else:
            lines.append(f"G01 X{_num(xf)} Y{_num(yf)}{uv} F{_num(feed * factor, 2)}")
    if comp_active:
        lines.append("G40")
    return lines


def wire_section_lines(operation: Any, index: int | None = None,
                       *, unit: str | None = None, strict_links: bool = False) -> list[str]:
    data = _validate_wire(operation, strict_links)
    meta = data.get("wire") or {}
    setup = getattr(operation, "Setup", None)
    unit_v, factor = _resolve_unit(unit, setup)
    label = _safe(getattr(operation, "Label", "Operação"))
    kind = str(getattr(operation, "Kind", "") or "")
    prefix = f"{index}. " if index is not None else ""
    lines = [f"({prefix}{label} - {_safe(operations.op_type_label(kind))})"]
    reason = incomplete_gcode_reason(operation)
    if reason:
        lines.append(f"(AVISO: {_safe(reason)})")
    setup_m = meta.get("setup") or {}
    diam = float(meta.get("wire_diameter", 0.25) or 0.25)
    lines.append(
        f"(FIO D{_num(diam * factor)} GAP {_num(float(meta.get('gap', 0.0)) * factor)} "
        f"ESP {_num(float(setup_m.get('thickness', 0.0)) * factor)} "
        f"GUIAS Z{_num(float(setup_m.get('guide_upper', 0.0)) * factor)}/"
        f"Z{_num(float(setup_m.get('guide_lower', 0.0)) * factor)})"
    )
    g92 = meta.get("g92") or [0.0, 0.0]
    lines.append(f"G92 X{_num(float(g92[0]) * factor)} Y{_num(float(g92[1]) * factor)}")
    lines.append("M60 (ENFIAR FIO)")
    taper = float(meta.get("taper_angle", 0.0) or 0.0)
    taper_on = False
    if taper > 1e-9 or kind == "wire_taper":
        mode = str(meta.get("taper_mode", "inward") or "inward")
        # G51 = cônico para dentro / referência superior; G52 = para fora / alternativa
        gcode = "G51" if mode != "outward" else "G52"
        lines.append(f"{gcode} A{_num(taper)}")
        taper_on = True
    for pass_info in data.get("wire_passes", []):
        lines.extend(_wire_pass_lines(pass_info, meta, factor=factor, unit=unit_v))
    if taper_on:
        lines.append("G50")
    lines.append("M50 (CORTAR FIO)")
    return lines


def fanuc_wire_gcode(operation: Any, *, program_number: int | None = None,
                     comment: str | None = None, wcs: str | None = None,
                     unit: str | None = None, safe_z: float | None = None,
                     strict_links: bool = False) -> str:
    data = _validate_wire(operation, strict_links)
    meta = data.get("wire") or {}
    setup = getattr(operation, "Setup", None)
    unit_v, _factor = _resolve_unit(unit, setup)
    label = _safe(getattr(operation, "Label", "Fcam Fio"))
    kind = str(getattr(operation, "Kind", "") or "")
    if program_number is None:
        program_number = int(getattr(setup, "ProgramNumber", 0) or 0)
        if not program_number:
            digits = "".join(ch for ch in str(getattr(operation, "Label", "")) if ch.isdigit())
            program_number = int(digits[:4]) if digits else 1
    program_number = max(1, min(9999, int(program_number)))
    if comment is None:
        comment = str(getattr(setup, "ProgramComment", "") or "").strip() or str(getattr(operation, "Label", "Fcam Fio"))
    unit_code = unit_util.unit_code(unit_v)
    lines = ["%"]
    lines.append(f"O{program_number:04d} ({_safe(str(comment))})")
    lines.append(f"({_safe(operations.op_type_label(kind))} - FCam FIO)")
    lines.append(f"{unit_code} G17 G49 G80 G90 G94")
    lines.extend(wire_section_lines(operation, unit=unit_v, strict_links=strict_links))
    lines.append("G00 X0 Y0")
    lines.append("M30")
    lines.append("%")
    return "\n".join(lines) + "\n"


def write_wire_gcode(operation: Any, path: str, *, program_number: int | None = None,
                     comment: str | None = None, wcs: str | None = None,
                     unit: str | None = None, safe_z: float | None = None,
                     strict_links: bool = False) -> str:
    text = fanuc_wire_gcode(operation, program_number=program_number, comment=comment,
                            wcs=wcs, unit=unit, safe_z=safe_z, strict_links=strict_links)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return text


def fanuc_wire_program(operations_list: Any, *, job: Any | None = None,
                       program_number: int | None = None, comment: str | None = None,
                       wcs: str | None = None, unit: str | None = None,
                       safe_z: float | None = None, strict_links: bool = False) -> str:
    ops = [o for o in (operations_list or []) if not getattr(o, "Suppressed", False)]
    if not ops:
        raise WirePostError("Nenhuma operação ativa de fio selecionada para pós-processar.")
    setup0 = getattr(ops[0], "Setup", None) or getattr(job, "ActiveSetup", None)
    unit_v, _factor = _resolve_unit(unit, setup0)
    if unit is None:
        for op in ops:
            setup_i = getattr(op, "Setup", None) or setup0
            u_i, _f = _resolve_unit(None, setup_i)
            if u_i != unit_v:
                raise WirePostError(
                    "As operações do programa de fio usam unidades diferentes (G20/G21); "
                    "gere programas separados ou informe a unidade explicitamente."
                )
    if program_number is None:
        program_number = int(getattr(setup0, "ProgramNumber", 0) or 0)
        if not program_number:
            digits = "".join(ch for ch in str(getattr(job, "Label", "") or "") if ch.isdigit())
            if not digits:
                for o in ops:
                    digits = "".join(ch for ch in str(getattr(o, "Label", "")) if ch.isdigit())
                    if digits:
                        break
            program_number = int(digits[:4]) if digits else 1
    program_number = max(1, min(9999, int(program_number)))
    if comment is None:
        comment = str(getattr(setup0, "ProgramComment", "") or "").strip() or str(getattr(job, "Label", "Programa Fio") or "Programa Fio")
    unit_code = unit_util.unit_code(unit_v)
    label = _safe(str(comment))
    lines = ["%", f"O{program_number:04d} ({label})", f"({len(ops)} OPERACAO(OES) - FCam FIO)",
             f"{unit_code} G17 G49 G80 G90 G94"]
    for idx, operation in enumerate(ops, start=1):
        lines.extend(wire_section_lines(operation, index=idx, unit=unit_v, strict_links=strict_links))
    lines.extend(["G00 X0 Y0", "M30", "%"])
    return "\n".join(lines) + "\n"


def write_wire_program(operations_list: Any, path: str, *, job: Any | None = None,
                       program_number: int | None = None, comment: str | None = None,
                       wcs: str | None = None, unit: str | None = None,
                       safe_z: float | None = None, strict_links: bool = False) -> str:
    text = fanuc_wire_program(operations_list, job=job, program_number=program_number,
                              comment=comment, wcs=wcs, unit=unit, safe_z=safe_z,
                              strict_links=strict_links)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return text
