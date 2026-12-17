"""Pós-processador Fanuc para torneamento (programa próprio, X em diâmetro)."""

from __future__ import annotations

from typing import Any

from .. import operations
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


def _validate(operation: Any) -> tuple[str, dict[str, Any]]:
    kind = str(getattr(operation, "Kind", "") or "")
    label = str(getattr(operation, "Label", "Operação") or "Operação")
    if not kind.startswith("lathe_"):
        raise LathePostError(f'"{label}" não é uma operação de torneamento.')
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
    return kind, data


def _tool_setup(operation: Any) -> dict[str, Any]:
    setup = getattr(operation, "Setup", None)
    tool_obj = getattr(operation, "Tool", None)
    if tool_obj is None:
        raise LathePostError("A operação de torneamento não tem ferramenta selecionada.")
    try:
        tool = tool_obj.Proxy.get_tool_data(tool_obj)
    except Exception as exc:
        raise LathePostError(f"Não foi possível ler a ferramenta: {exc}") from exc
    cd = lt._cutting_data(tool)
    number = max(1, int(getattr(tool_obj, "Number", tool.get("number", 1)) or 1))
    offset = int(tool.get("offset_number", 0) or 0) or number
    return {
        "setup": setup, "tool": tool, "cd": cd, "number": number, "offset": offset,
        "t_code": f"T{number:02d}{offset:02d}",
    }


def _spindle_lines(ts: dict[str, Any], force_rpm: int | None = None) -> list[str]:
    cd = ts["cd"]
    lines = [f"G50 S{int(cd['max_rpm'])}"]
    if force_rpm is not None:
        lines.append(f"G97 S{int(force_rpm)} M03")
    elif cd["speed_mode"] == "rpm" and cd["rpm"] > 0:
        lines.append(f"G97 S{int(cd['rpm'])} M03")
    else:
        lines.append(f"G96 S{int(round(cd['surface_speed']))} M03")
    if cd["coolant"] != "off":
        lines.append("M08")
    return lines


def _coolant_off(ts: dict[str, Any]) -> list[str]:
    return ["M09"] if ts["cd"]["coolant"] != "off" else []


def _move_lines(moves: list[dict[str, Any]], ts: dict[str, Any]) -> list[str]:
    default_feed = ts["cd"]["feed_per_rev"]
    lines: list[str] = []
    for mv in moves:
        mtype = str(mv.get("type", "cut"))
        x = float(mv.get("x", 0.0))
        z = float(mv.get("z", 0.0))
        xd = 2.0 * x
        feed = mv.get("feed", default_feed)
        if mtype in ("rapid", "retract"):
            lines.append(f"G00 X{_fmt(xd)} Z{_fmt(z)}")
        elif mtype == "dwell":
            ms = int(round(max(0.0, float(mv.get("seconds", 0.0) or 0.0)) * 1000.0))
            if ms > 0:
                lines.append(f"G04 P{ms}")
        elif mtype in ("arc_cw", "arc_ccw", "cut", "lead_in", "lead_out", "ramp", "plunge", "tap") and mv.get("arc"):
            pass
        elif mtype in ("arc_cw", "arc_ccw"):
            code = "G02" if mtype == "arc_cw" else "G03"
            i = float(mv.get("i", 0.0))
            k = float(mv.get("k", 0.0))
            lines.append(f"{code} X{_fmt(xd)} Z{_fmt(z)} I{_fmt(i, 3)} K{_fmt(k, 3)} F{_feed(feed)}")
        elif mtype == "thread_pass":
            # Ciclo de rosca Fanuc G76 em duas linhas (ver T5).
            lines.append(str(mv.get("g76_line1", "")))
            lines.append(str(mv.get("g76_line2", "")))
        else:
            lines.append(f"G01 X{_fmt(xd)} Z{_fmt(z)} F{_feed(feed)}")
    return lines


def _operation_lines(operation: Any, index: int | None = None) -> tuple[list[str], dict[str, Any], dict[str, Any]]:
    kind, data = _validate(operation)
    ts = _tool_setup(operation)
    prefix = f"{index}. " if index is not None else ""
    lines = [f"({prefix}{str(getattr(operation, 'Label', 'Operação')).replace('(', '[').replace(')', ']')} - {operations.op_type_label(kind)})"]
    lines.append(ts["t_code"])
    force_rpm = int(data.get("rpm", 0)) if kind == "lathe_thread" else None
    if kind == "lathe_thread" and not force_rpm:
        force_rpm = ts["cd"]["rpm"] or min(ts["cd"]["max_rpm"], 1200)
    lines.extend(_spindle_lines(ts, force_rpm=force_rpm))
    lines.extend(_move_lines(data.get("moves", []), ts))
    # G76 can't be inside G01 context; generator emits only thread passes.
    lines.extend(_coolant_off(ts))
    lines.append("M05")
    return lines, ts, data


def fanuc_lathe_gcode(operation: Any, *, program_number: int | None = None,
                      comment: str | None = None, wcs: str | None = None,
                      unit: str | None = None, safe_z: float | None = None) -> str:
    kind, data = _validate(operation)
    ts = _tool_setup(operation)
    setup = ts["setup"]
    if program_number is None:
        num = int(getattr(setup, "ProgramNumber", 1001) or 1001)
        program_number = num
    program_number = max(1, min(9999, int(program_number)))
    if comment is None:
        comment = str(getattr(setup, "ProgramComment", "") or "").strip() or str(getattr(operation, "Label", "Fcam"))
    unit_v = str(unit or getattr(setup, "ProgramUnit", "mm") or "mm").lower()
    unit_code = "G20" if unit_v == "in" else "G21"
    lines = ["%", f"O{program_number:04d} ({str(comment).replace('(', '[').replace(')', ']')})"]
    lines.append(f"{unit_code} G18 G40 G80 G99")
    lines.append("G28 U0 W0")
    lines.append(ts["t_code"])
    force_rpm = int(data.get("rpm", 0)) if kind == "lathe_thread" else None
    if kind == "lathe_thread" and not force_rpm:
        force_rpm = ts["cd"]["rpm"] or min(ts["cd"]["max_rpm"], 1200)
    lines.extend(_spindle_lines(ts, force_rpm=force_rpm))
    lines.extend(_move_lines(data.get("moves", []), ts))
    lines.extend(_coolant_off(ts))
    lines.append("M05")
    lines.append("G28 U0 W0")
    lines.append("M30")
    lines.append("%")
    return "\n".join(lines) + "\n"


def fanuc_lathe_program(operations_list: Any, *, job: Any | None = None,
                        program_number: int | None = None, comment: str | None = None,
                        wcs: str | None = None, unit: str | None = None,
                        safe_z: float | None = None) -> str:
    ops = [o for o in (operations_list or []) if not getattr(o, "Suppressed", False)]
    if not ops:
        raise LathePostError("Nenhuma operação ativa selecionada para pós-processar.")
    setup0 = getattr(ops[0], "Setup", None) or getattr(job, "ActiveSetup", None)
    if program_number is None:
        program_number = int(getattr(setup0, "ProgramNumber", 0) or 0)
        if not program_number:
            digits = "".join(ch for ch in str(getattr(job, "Label", "") or "") if ch.isdigit())
            program_number = int(digits[:4]) if digits else 1001
    program_number = max(1, min(9999, int(program_number)))
    if comment is None:
        comment = str(getattr(setup0, "ProgramComment", "") or "").strip() or str(getattr(job, "Label", "Programa") or "Programa")
    unit_v = str(unit or getattr(setup0, "ProgramUnit", "mm") or "mm").lower()
    unit_code = "G20" if unit_v == "in" else "G21"
    # Valida todas antes de montar saída (não gera programa parcial).
    lines = ["%", f"O{program_number:04d} ({str(comment).replace('(', '[').replace(')', ']')})"]
    lines.append(f"{unit_code} G18 G40 G80 G99")
    lines.append("G28 U0 W0")
    for idx, op in enumerate(ops, start=1):
        if str(getattr(op, "Kind", "") or "").startswith("lathe_"):
            sec, _ts, _data = _operation_lines(op, idx)
            lines.extend(sec)
        else:
            raise LathePostError("Programa de torno aceita somente operações de torneamento.")
    lines.append("G28 U0 W0")
    lines.append("M30")
    lines.append("%")
    return "\n".join(lines) + "\n"


def write_lathe_gcode(operation: Any, path: str, *, program_number: int | None = None,
                      comment: str | None = None, wcs: str | None = None,
                      unit: str | None = None, safe_z: float | None = None) -> str:
    text = fanuc_lathe_gcode(operation, program_number=program_number, comment=comment,
                             wcs=wcs, unit=unit, safe_z=safe_z)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return text


def write_lathe_program(operations_list: Any, path: str, *, job: Any | None = None,
                        program_number: int | None = None, comment: str | None = None,
                        wcs: str | None = None, unit: str | None = None,
                        safe_z: float | None = None) -> str:
    text = fanuc_lathe_program(operations_list, job=job, program_number=program_number,
                               comment=comment, wcs=wcs, unit=unit, safe_z=safe_z)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return text
