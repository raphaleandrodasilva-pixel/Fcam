"""Pós-processador Fanuc para torneamento (programa próprio, X em diâmetro)."""

from __future__ import annotations

from typing import Any

from .. import coords as coord
from .. import links as linkmod
from .. import operation_params as op
from .. import post_validation as pv
from .. import operations
from .. import units as unit_util
from ..toolpath import operation_toolpath
from . import toolpath as lt


class LathePostError(RuntimeError):
    """Falha ao gerar G-code de torneamento."""


def _fmt(value: Any, min_dec: int = 1) -> str:
    try:
        v = float(value)
    except (TypeError, ValueError):
        v = 0.0
    if abs(v) < 5e-10:
        v = 0.0
    text = f"{v:.3f}".rstrip("0").rstrip(".")
    if "." not in text:
        text += "." + "0" * min_dec
    elif len(text.split(".")[1]) < min_dec:
        text += "0" * (min_dec - len(text.split(".")[1]))
    if text == "-0.0":
        text = "0.0"
    return text


def _feed(value: Any) -> str:
    try:
        v = float(value)
    except (TypeError, ValueError):
        v = 0.2
    text = f"{v:.3f}".rstrip("0").rstrip(".")
    return text or "0.2"


def _resolve_unit(unit: str | None, setup: Any) -> tuple[str, float]:
    raw = unit if unit is not None else getattr(setup, "ProgramUnit", "mm")
    try:
        unit_v = unit_util.normalize_unit(raw, default="mm")
    except ValueError as exc:
        raise LathePostError(str(exc)) from exc
    return unit_v, unit_util.unit_factor(unit_v)


def _resolve_wcs(wcs: str | None, setup: Any) -> str:
    raw = wcs if wcs not in (None, "") else getattr(setup, "WCSName", "G54")
    try:
        return coord.normalize_wcs_name(raw, default="G54")
    except coord.CoordinateError as exc:
        raise LathePostError(str(exc)) from exc


def _validate_links(operation: Any, data: dict[str, Any], strict_links: bool = False) -> list[str]:
    try:
        return linkmod.validate_for_post(operation, data, strict_unknown=bool(strict_links))
    except linkmod.LinkSafetyError as exc:
        raise LathePostError(str(exc)) from exc


def _validate_emission(operation: Any, kind: str, data: dict[str, Any],
                       ts: dict[str, Any]) -> None:
    try:
        params = op.merge_parameters(operation.Proxy.get_parameters(operation))
        pv.validate_all(operation, data, list(data.get("moves") or []), ts["setup"],
                        ts["tool"], params, "turning")
    except pv.PostValidationError as exc:
        raise LathePostError(str(exc)) from exc


def _validate(operation: Any, strict_links: bool = False) -> tuple[str, dict[str, Any]]:
    kind = str(getattr(operation, "Kind", "") or "")
    label = str(getattr(operation, "Label", "Operação") or "Operação")
    if not kind.startswith("lathe_"):
        raise LathePostError(f'"{label}" não é uma operação de torneamento.')
    try:
        from ..op_state import refresh_status as _refresh_status
        _refresh_status(operation)
    except Exception:
        pass
    status = str(getattr(operation, "Status", "Rascunho") or "Rascunho")
    message = str(getattr(operation, "StatusMessage", "") or "")
    if getattr(operation, "Suppressed", False):
        raise LathePostError(f'"{label}" está suprimida; reative-a antes de gerar G-code.')
    if status == "Erro":
        raise LathePostError(
            f'"{label}" está com erro e não pode gerar G-code.'
            + (f" Motivo: {message}" if message else "")
        )
    if status == "Desatualizada":
        raise LathePostError(f'"{label}" está desatualizada; regenere antes de pós-processar.')
    if status != "Gerada":
        raise LathePostError(f'"{label}" ainda não foi gerada; gere a trajetória antes de pós-processar.')
    data = operation_toolpath(operation)
    moves = data.get("moves") if isinstance(data, dict) else None
    if not isinstance(moves, list) or not moves:
        raise LathePostError(f'"{label}" não tem movimentos de trajetória.')
    try:
        from .. import post_profiles as pp
        prof = pp.profile_for_setup(getattr(operation, "Setup", None))
    except KeyError as exc:
        raise LathePostError(str(exc)) from exc
    if prof.get("engine") != "native" or not pp.profile_supports_family(prof, "turning"):
        raise LathePostError(
            f"O pós-processador '{prof.get('label')}' não suporta torneamento; use o Fanuc nativo."
        )
    _validate_links(operation, data, strict_links)
    return kind, data


def _tool_setup(operation: Any) -> dict[str, Any]:
    setup = getattr(operation, "Setup", None)
    try:
        coord.validate_setup_frame(setup)
    except coord.CoordinateError as exc:
        raise LathePostError(str(exc)) from exc
    tool_obj = getattr(operation, "Tool", None)
    if tool_obj is None:
        raise LathePostError("A operação de torneamento não tem ferramenta selecionada.")
    try:
        tool = tool_obj.Proxy.get_tool_data(tool_obj)
    except Exception as exc:
        raise LathePostError(f"Não foi possível ler a ferramenta: {exc}") from exc
    cd = lt._cutting_data(tool)
    raw_mode = str(cd.get("speed_mode", "css") or "css").lower()
    if raw_mode not in ("css", "rpm"):
        raise LathePostError(
            f"Modo de velocidade do torno inválido: {cd.get('speed_mode')!r} (use 'css' ou 'rpm')."
        )
    if setup is not None:
        op_type = str(getattr(setup, "OperationType", "") or "")
        if op_type == "Turning":
            # Torno: o Setup manda usar velocidade de corte constante (G96).
            cd["speed_mode"] = "css"
        elif op_type == "MillTurn":
            try:
                from .. import operation_params as _op
                _p = _op.merge_parameters(operation.Proxy.get_parameters(operation))
                sm = str((_p.get("cutting") or {}).get("speed_mode", "") or "")
                if sm == "surface_speed":
                    cd["speed_mode"] = "css"
                elif sm == "rpm":
                    cd["speed_mode"] = "rpm"
            except Exception:
                pass
    number = max(1, int(getattr(tool_obj, "Number", tool.get("number", 1)) or 1))
    offset = int(tool.get("offset_number", 0) or 0) or number
    return {
        "setup": setup, "tool": tool, "cd": cd, "number": number, "offset": offset,
        "t_code": f"T{number:02d}{offset:02d}",
    }


def _spindle_lines(ts: dict[str, Any], force_rpm: int | None = None,
                   *, unit: str = "mm") -> list[str]:
    cd = ts["cd"]
    mode = str(cd.get("speed_mode", "css") or "css").lower()
    if mode not in ("css", "rpm"):
        raise LathePostError(
            f"Modo de velocidade do torno inválido: {cd.get('speed_mode')!r} (use 'css' ou 'rpm')."
        )
    lines = [f"G50 S{int(cd['max_rpm'])}"]
    if force_rpm is not None:
        lines.append(f"G97 S{int(force_rpm)} M03")
    elif mode == "rpm":
        if cd["rpm"] <= 0:
            raise LathePostError(
                "Modo RPM fixo (G97) sem RPM configurado; informe o RPM ou use velocidade constante (G96)."
            )
        lines.append(f"G97 S{int(cd['rpm'])} M03")
    else:
        speed = unit_util.surface_speed_to_unit(cd["surface_speed"], unit)
        lines.append(f"G96 S{int(round(speed))} M03")
    if cd["coolant"] != "off":
        lines.append("M08")
    return lines


def _coolant_off(ts: dict[str, Any]) -> list[str]:
    return ["M09"] if ts["cd"]["coolant"] != "off" else []


def _move_lines(moves: list[dict[str, Any]], ts: dict[str, Any],
                *, factor: float = 1.0, unit: str = "mm") -> list[str]:
    default_feed = ts["cd"]["feed_per_rev"]
    lines: list[str] = []
    for mv in moves:
        mtype = str(mv.get("type", "cut"))
        x = float(mv.get("x", 0.0))
        z = float(mv.get("z", 0.0))
        # O percurso neutro guarda x em raio. O pós converte para diâmetro uma
        # única vez aqui, junto com a unidade do programa.
        xd = 2.0 * x
        feed = mv.get("feed", default_feed)
        xf = _fmt(xd * factor)
        zf = _fmt(z * factor)
        if mtype in ("rapid", "retract"):
            lines.append(f"G00 X{xf} Z{zf}")
        elif mtype == "dwell":
            ms = int(round(max(0.0, float(mv.get("seconds", 0.0) or 0.0)) * 1000.0))
            if ms > 0:
                lines.append(f"G04 P{ms}")
        elif mtype in ("arc_cw", "arc_ccw"):
            code = "G02" if mtype == "arc_cw" else "G03"
            i = float(mv.get("i", 0.0))
            k = float(mv.get("k", 0.0))
            lines.append(
                f"{code} X{xf} Z{zf} I{_fmt(i * factor, 3)} K{_fmt(k * factor, 3)} "
                f"F{_feed(float(feed) * factor)}"
            )
        elif mtype == "thread_pass":
            if unit != "mm":
                raise LathePostError(
                    "Rosca G76 em polegadas não é suportada com segurança porque o formato "
                    "de P/Q/R varia entre controles; gere em G21 (mm) ou ajuste o pós da máquina."
                )
            # Compatibilidade com trajetórias antigas salvas em .FCStd: se o
            # movimento ainda traz as linhas prontas, reaproveita; nos movimentos
            # novos o pós monta o G76 a partir dos campos neutros (x em raio).
            if mv.get("g76_line1") and mv.get("g76_line2"):
                lines.append(str(mv.get("g76_line1", "")))
                lines.append(str(mv.get("g76_line2", "")))
            else:
                lines.append(_g76_line1(mv))
                lines.append(_g76_line2(mv, factor))
        else:
            lines.append(f"G01 X{xf} Z{zf} F{_feed(float(feed) * factor)}")
    return lines


def _g76_line1(mv: dict[str, Any]) -> str:
    finish = max(1, min(99, int(mv.get("thread_finish_passes", 1) or 1)))
    chamfer = max(0, min(99, int(mv.get("thread_chamfer", 0) or 0)))
    angle = int(round(float(mv.get("thread_angle", 60.0) or 60.0)))
    return f"G76 P{finish:02d}{chamfer:02d}{angle:02d} Q100 R0.05"


def _g76_line2(mv: dict[str, Any], factor: float = 1.0) -> str:
    # G76 usa X em diâmetro; o movimento neutro traz x em raio.
    x_dia = float(mv.get("x", 0.0)) * 2.0
    z = float(mv.get("z", 0.0))
    height = float(mv.get("thread_height", 0.0) or 0.0)
    feed = float(mv.get("feed", mv.get("thread_pitch", 0.0)) or 0.0)
    p_value = int(round(height * 1000.0))
    if abs(factor - 1.0) < 1e-12:
        return f"G76 X{x_dia:.2f} Z{z:.1f} P{p_value} Q300 F{feed:.3g}"
    return f"G76 X{x_dia * factor:.2f} Z{z * factor:.1f} P{p_value} Q300 F{feed * factor:.3g}"


def _operation_lines(operation: Any, index: int | None = None,
                     *, unit: str | None = None, wcs: str | None = None,
                     strict_links: bool = False) -> tuple[list[str], dict[str, Any], dict[str, Any]]:
    kind, data = _validate(operation, strict_links)
    ts = _tool_setup(operation)
    unit_v, factor = _resolve_unit(unit, ts["setup"])
    _validate_emission(operation, kind, data, ts)
    wcs_v = _resolve_wcs(wcs, ts["setup"])
    prefix = f"{index}. " if index is not None else ""
    lines = [f"({prefix}{str(getattr(operation, 'Label', 'Operação')).replace('(', '[').replace(')', ']')} - {operations.op_type_label(kind)})"]
    lines.append(ts["t_code"])
    lines.append(wcs_v)
    force_rpm = int(data.get("rpm", 0)) if kind == "lathe_thread" else None
    if kind == "lathe_thread" and not force_rpm:
        force_rpm = ts["cd"]["rpm"] or min(ts["cd"]["max_rpm"], 1200)
    lines.extend(_spindle_lines(ts, force_rpm=force_rpm, unit=unit_v))
    lines.extend(_move_lines(data.get("moves", []), ts, factor=factor, unit=unit_v))
    # G76 can't be inside G01 context; generator emits only thread passes.
    lines.extend(_coolant_off(ts))
    lines.append("M05")
    return lines, ts, data


def fanuc_lathe_gcode(operation: Any, *, program_number: int | None = None,
                      comment: str | None = None, wcs: str | None = None,
                      unit: str | None = None, safe_z: float | None = None,
                      strict_links: bool = False) -> str:
    kind, data = _validate(operation, strict_links)
    ts = _tool_setup(operation)
    setup = ts["setup"]
    unit_v, factor = _resolve_unit(unit, setup)
    _validate_emission(operation, kind, data, ts)
    if program_number is None:
        num = int(getattr(setup, "ProgramNumber", 1001) or 1001)
        program_number = num
    program_number = max(1, min(9999, int(program_number)))
    if comment is None:
        comment = str(getattr(setup, "ProgramComment", "") or "").strip() or str(getattr(operation, "Label", "Fcam"))
    unit_code = unit_util.unit_code(unit_v)
    wcs_v = _resolve_wcs(wcs, setup)
    lines = ["%", f"O{program_number:04d} ({str(comment).replace('(', '[').replace(')', ']')})"]
    lines.append(f"{unit_code} G18 G40 G80 G99")
    lines.append("G28 U0 W0")
    lines.append(ts["t_code"])
    lines.append(wcs_v)
    force_rpm = int(data.get("rpm", 0)) if kind == "lathe_thread" else None
    if kind == "lathe_thread" and not force_rpm:
        force_rpm = ts["cd"]["rpm"] or min(ts["cd"]["max_rpm"], 1200)
    lines.extend(_spindle_lines(ts, force_rpm=force_rpm, unit=unit_v))
    lines.extend(_move_lines(data.get("moves", []), ts, factor=factor, unit=unit_v))
    lines.extend(_coolant_off(ts))
    lines.append("M05")
    lines.append("G28 U0 W0")
    lines.append("M30")
    lines.append("%")
    return "\n".join(lines) + "\n"


def fanuc_lathe_program(operations_list: Any, *, job: Any | None = None,
                        program_number: int | None = None, comment: str | None = None,
                        wcs: str | None = None, unit: str | None = None,
                        safe_z: float | None = None, strict_links: bool = False) -> str:
    ops = [o for o in (operations_list or []) if not getattr(o, "Suppressed", False)]
    if not ops:
        raise LathePostError("Nenhuma operação ativa selecionada para pós-processar.")
    setup0 = getattr(ops[0], "Setup", None) or getattr(job, "ActiveSetup", None)
    unit_v, _factor = _resolve_unit(unit, setup0)
    if unit is None:
        for op in ops:
            setup_i = getattr(op, "Setup", None) or setup0
            u_i, _f = _resolve_unit(None, setup_i)
            if u_i != unit_v:
                raise LathePostError(
                    "As operações do programa de torno usam unidades diferentes (G20/G21); "
                    "gere programas separados ou informe a unidade explicitamente."
                )
    if program_number is None:
        program_number = int(getattr(setup0, "ProgramNumber", 0) or 0)
        if not program_number:
            digits = "".join(ch for ch in str(getattr(job, "Label", "") or "") if ch.isdigit())
            program_number = int(digits[:4]) if digits else 1001
    program_number = max(1, min(9999, int(program_number)))
    if comment is None:
        comment = str(getattr(setup0, "ProgramComment", "") or "").strip() or str(getattr(job, "Label", "Programa") or "Programa")
    unit_code = unit_util.unit_code(unit_v)
    # Valida todas antes de montar saída (não gera programa parcial).
    lines = ["%", f"O{program_number:04d} ({str(comment).replace('(', '[').replace(')', ']')})"]
    lines.append(f"{unit_code} G18 G40 G80 G99")
    lines.append("G28 U0 W0")
    for idx, op in enumerate(ops, start=1):
        if str(getattr(op, "Kind", "") or "").startswith("lathe_"):
            sec, _ts, _data = _operation_lines(op, idx, unit=unit_v, wcs=wcs, strict_links=strict_links)
            lines.extend(sec)
        else:
            raise LathePostError("Programa de torno aceita somente operações de torneamento.")
    lines.append("G28 U0 W0")
    lines.append("M30")
    lines.append("%")
    return "\n".join(lines) + "\n"


def write_lathe_gcode(operation: Any, path: str, *, program_number: int | None = None,
                      comment: str | None = None, wcs: str | None = None,
                      unit: str | None = None, safe_z: float | None = None,
                      strict_links: bool = False) -> str:
    text = fanuc_lathe_gcode(operation, program_number=program_number, comment=comment,
                             wcs=wcs, unit=unit, safe_z=safe_z, strict_links=strict_links)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return text


def write_lathe_program(operations_list: Any, path: str, *, job: Any | None = None,
                        program_number: int | None = None, comment: str | None = None,
                        wcs: str | None = None, unit: str | None = None,
                        safe_z: float | None = None, strict_links: bool = False) -> str:
    text = fanuc_lathe_program(operations_list, job=job, program_number=program_number,
                               comment=comment, wcs=wcs, unit=unit, safe_z=safe_z,
                               strict_links=strict_links)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return text
