"""Pós-processador Fanuc para as trajetórias neutras do Fcam.

Só gera G-code de operação no estado "Gerada". Operações com erro,
desatualizadas ou em rascunho são recusadas com mensagem clara.
"""

from __future__ import annotations

from typing import Any

from . import operation_params as op
from . import operations
from .toolpath import operation_toolpath, stock_context_for_setup


class PostError(RuntimeError):
    """Falha ao gerar o G-code (operação não liberada ou dados inválidos)."""


def _num(value: float, decimals: int = 3) -> str:
    text = f"{float(value):.{decimals}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    if text in ("-0", ""):
        text = "0"
    return text


def _safe_comment(text: str) -> str:
    return str(text or "").replace("(", "[").replace(")", "]").replace("\n", " ").strip()


def fanuc_gcode(operation: Any, *, program_number: int | None = None) -> str:
    """Devolve o programa G-code Fanuc da operação (estado Gerada obrigatório)."""
    kind = str(getattr(operation, "Kind", ""))
    if kind.startswith("lathe_"):
        from .lathe.post import LathePostError, fanuc_lathe_gcode
        try:
            return fanuc_lathe_gcode(operation, program_number=program_number)
        except LathePostError as exc:
            raise PostError(str(exc)) from exc
    if kind.startswith("wire_"):
        from .wire.post import WirePostError, fanuc_wire_gcode
        try:
            return fanuc_wire_gcode(operation, program_number=program_number)
        except WirePostError as exc:
            raise PostError(str(exc)) from exc
    if not kind:
        raise PostError("Objeto selecionado não é uma operação CAM.")
    status = str(getattr(operation, "Status", "Rascunho") or "Rascunho")
    message = str(getattr(operation, "StatusMessage", "") or "")
    if status == "Erro":
        raise PostError(
            "A operação está com erro e não pode gerar G-code. Corrija a geometria/parâmetros e regenere."
            + (f" Motivo: {message}" if message else "")
        )
    if status == "Desatualizada":
        raise PostError(
            "A operação está desatualizada e não pode gerar G-code. Regenere a trajetória antes de pós-processar."
        )
    if status != "Gerada":
        raise PostError("A operação ainda não foi gerada; gere a trajetória antes de pós-processar.")
    data = operation_toolpath(operation)
    moves = data.get("moves") if isinstance(data, dict) else None
    if not isinstance(moves, list) or not moves:
        raise PostError("A operação não tem movimentos de trajetória para pós-processar.")
    setup = getattr(operation, "Setup", None)
    tool_obj = getattr(operation, "Tool", None)
    if tool_obj is None:
        raise PostError("A operação não tem ferramenta selecionada.")
    try:
        tool = tool_obj.Proxy.get_tool_data(tool_obj)
    except Exception as exc:
        raise PostError(f"Não foi possível ler a ferramenta: {exc}") from exc
    params = op.merge_parameters(operation.Proxy.get_parameters(operation))
    ctx = stock_context_for_setup(setup)
    heights = op.resolved_heights(params, ctx, setup)
    cutting = params.get("cutting", {})
    flutes = max(1, int(tool.get("flutes", 1) or 1))
    feed_rate = max(1.0, float(cutting.get("rpm", 0)) * flutes * float(cutting.get("feed_per_tooth", 0.0)))
    plunge_feed = max(1.0, float(cutting.get("plunge_feed", 0.0)) or feed_rate * 0.5)
    ramp_feed = max(1.0, float(cutting.get("ramp_feed", 0.0)) or feed_rate * 0.6)
    clearance = float(heights.get("clearance", 10.0))
    retract = float(heights.get("retract", clearance))
    wcs_name = str(getattr(setup, "WCSName", "G54") or "G54")
    if wcs_name not in ("G54", "G55", "G56", "G57", "G58", "G59"):
        wcs_name = "G54"
    tool_number = int(getattr(tool_obj, "Number", tool.get("number", 1)) or 1)
    rpm = max(0, int(cutting.get("rpm", 0)))
    coolant = str(cutting.get("coolant", "flood") or "off")
    coolant_on, coolant_off = {
        "flood": ("M08", "M09"),
        "mist": ("M07", "M09"),
        "air": ("M07", "M09"),
        "through_tool": ("M08", "M09"),
        "off": ("", ""),
    }.get(coolant, ("M08", "M09"))
    if program_number is None:
        digits = "".join(ch for ch in str(getattr(operation, "Label", "")) if ch.isdigit())
        program_number = int(digits[:4]) if digits else 1
    program_number = max(1, min(9999, int(program_number)))
    lines: list[str] = ["%"]
    lines.append(f"O{program_number:04d} ({_safe_comment(getattr(operation, 'Label', 'Fcam'))})")
    lines.append(f"({_safe_comment(operations.op_type_label(kind))} - Fcam CAM)")
    lines.append("G21 G17 G40 G49 G80 G90 G94")
    lines.append(f"({_safe_comment(tool.get('name', 'Ferramenta'))} D{_num(tool.get('diameter', 0.0))} mm)")
    lines.append(f"G00 Z{_num(clearance)}")
    lines.append(f"T{tool_number:02d} M06")
    lines.append(f"G43 H{tool_number:02d}")
    if rpm > 0:
        lines.append(f"S{rpm} M03")
    if coolant_on:
        lines.append(coolant_on)
    lines.append(wcs_name)

    # Compensação no controle/desgaste: emite G41/G42 ao redor do primeiro corte.
    compensation = str(params.get("geometry", {}).get("compensation", "off"))
    comp_code = ""
    if kind in ("mill_contour_2d", "mill_chamfer_2d", "mill_slot", "mill_trace", "mill_engrave") and compensation in ("in_control", "wear"):
        direction = str(params.get("geometry", {}).get("direction", "climb"))
        comp_code = "G41" if direction == "climb" else "G42"

    if kind == "mill_drill" and isinstance(data.get("hole_list"), list) and data["hole_list"]:
        cycle = str(data.get("cycle", "drill"))
        passes_cfg = params.get("passes", {})
        q = float(passes_cfg.get("peck_depth", 2.0) or 2.0)
        tap_feed = feed_rate
        try:
            pitch = float(tool.get("pitch", 0.0) or 0.0)
            if pitch > 0.0 and rpm > 0:
                tap_feed = rpm * pitch
        except Exception:
            tap_feed = feed_rate
        r_plane = float(retract)
        for hole in data["hole_list"]:
            x = float(hole.get("x", 0.0))
            y = float(hole.get("y", 0.0))
            z = float(hole.get("bottom_z", heights.get("bottom", 0.0)))
            lines.append(f"G00 X{_num(x)} Y{_num(y)} Z{_num(clearance)}")
            lines.append(f"G00 Z{_num(r_plane)}")
            dwell_ms = int(round(max(0.0, float(passes_cfg.get("dwell_time", 0.0) or 0.0)) * 1000.0))
            template = str(passes_cfg.get("drill_template", "custom") or "custom")
            if template == "spot_drill":
                dwell_ms = max(dwell_ms, 500)
            elif template == "drill_bore":
                dwell_ms = max(dwell_ms, 250)
            elif template == "drill_counterbore":
                dwell_ms = max(dwell_ms, 500)
            if cycle == "peck":
                lines.append(f"G83 X{_num(x)} Y{_num(y)} Z{_num(z)} Q{_num(q)} R{_num(r_plane)} F{_num(plunge_feed, 1)}")
            elif cycle == "chip_break":
                lines.append(f"G73 X{_num(x)} Y{_num(y)} Z{_num(z)} Q{_num(q)} R{_num(r_plane)} F{_num(plunge_feed, 1)}")
            elif cycle == "tap":
                lines.append(f"G84 X{_num(x)} Y{_num(y)} Z{_num(z)} R{_num(r_plane)} F{_num(tap_feed, 1)}")
            elif cycle == "ream":
                lines.append(f"G85 X{_num(x)} Y{_num(y)} Z{_num(z)} R{_num(r_plane)} F{_num(plunge_feed, 1)}")
            elif cycle == "bore":
                code = "G89" if dwell_ms > 0 else "G86"
                extra = f" P{dwell_ms}" if dwell_ms > 0 else ""
                lines.append(f"{code} X{_num(x)} Y{_num(y)} Z{_num(z)} R{_num(r_plane)}{extra} F{_num(plunge_feed, 1)}")
            elif cycle == "counterbore":
                extra = f" P{dwell_ms}" if dwell_ms > 0 else ""
                lines.append(f"G82 X{_num(x)} Y{_num(y)} Z{_num(z)} R{_num(r_plane)}{extra} F{_num(plunge_feed, 1)}")
            else:
                extra = f" P{dwell_ms}" if dwell_ms > 0 else ""
                lines.append(f"G81 X{_num(x)} Y{_num(y)} Z{_num(z)} R{_num(r_plane)}{extra} F{_num(plunge_feed, 1)}")
            lines.append(f"G00 Z{_num(clearance)}")
        lines.append("G80")
    else:
        comp_active = False
        for mv in moves:
            mtype = str(mv.get("type", "cut"))
            x, y, z = float(mv.get("x", 0.0)), float(mv.get("y", 0.0)), float(mv.get("z", 0.0))
            if mtype == "dwell":
                ms = int(round(max(0.0, float(mv.get("seconds", 0.0) or 0.0)) * 1000.0))
                if ms > 0:
                    lines.append(f"G04 P{ms}")
                continue
            if mtype in ("rapid", "retract"):
                lines.append(f"G00 X{_num(x)} Y{_num(y)} Z{_num(z)}")
                continue
            if comp_code and mtype in ("cut", "lead_in", "ramp") and not comp_active:
                lines.append(f"{comp_code} D{tool_number:02d}")
                comp_active = True
            if mtype in ("plunge", "tap"):
                feed = plunge_feed
            elif mtype == "ramp":
                feed = ramp_feed
            else:
                feed = feed_rate
            arc_meta = str(mv.get("arc", ""))
            if arc_meta or mtype in ("arc_cw", "arc_ccw"):
                code = "G02" if (arc_meta in ("cw", "arc_cw", "G02") or mtype == "arc_cw") else "G03"
                ai = mv.get("i", mv.get("cx", 0.0))
                aj = mv.get("j", mv.get("cy", 0.0))
                lines.append(
                    f"{code} X{_num(x)} Y{_num(y)} Z{_num(z)} I{_num(ai)} J{_num(aj)} F{_num(feed, 1)}"
                )
            else:
                lines.append(f"G01 X{_num(x)} Y{_num(y)} Z{_num(z)} F{_num(feed, 1)}")
        if comp_active:
            lines.append("G40")

    lines.append(f"G00 Z{_num(clearance)}")
    if coolant_off:
        lines.append(coolant_off)
    if rpm > 0:
        lines.append("M05")
    lines.append("G91 G28 Z0")
    lines.append("G90")
    lines.append("M30")
    lines.append("%")
    return "\n".join(lines) + "\n"


def write_gcode(operation: Any, path: str, *, program_number: int | None = None) -> str:
    kind = str(getattr(operation, "Kind", "") or "")
    if kind.startswith("lathe_"):
        from .lathe.post import write_lathe_gcode
        return write_lathe_gcode(operation, path, program_number=program_number)
    if kind.startswith("wire_"):
        from .wire.post import WirePostError, write_wire_gcode
        try:
            return write_wire_gcode(operation, path, program_number=program_number)
        except WirePostError as exc:
            raise PostError(str(exc)) from exc
    text = fanuc_gcode(operation, program_number=program_number)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return text


def _operation_section(operation: Any, index: int | None = None) -> list[str]:
    """Linhas de uma operação para o programa composto (sem cabeçalho/rodapé do programa)."""
    kind = str(getattr(operation, "Kind", ""))
    label = str(getattr(operation, "Label", "Operação"))
    if not kind:
        raise PostError(f"{label}: objeto selecionado não é uma operação CAM.")
    if kind.startswith("wire_"):
        from .wire.post import WirePostError, wire_section_lines
        try:
            return wire_section_lines(operation, index=index)
        except WirePostError as exc:
            raise PostError(str(exc)) from exc
    status = str(getattr(operation, "Status", "Rascunho") or "Rascunho")
    message = str(getattr(operation, "StatusMessage", "") or "")
    if status == "Erro":
        raise PostError(
            f'Operação "{label}" está com erro e não pode entrar no programa.'
            + (f" Motivo: {message}" if message else "")
        )
    if status == "Desatualizada":
        raise PostError(f'Operação "{label}" está desatualizada; regenere antes de pós-processar o programa.')
    if status != "Gerada":
        raise PostError(f'Operação "{label}" ainda não foi gerada; gere a trajetória antes de pós-processar.')
    data = operation_toolpath(operation)
    moves = data.get("moves") if isinstance(data, dict) else None
    if not isinstance(moves, list) or not moves:
        raise PostError(f'Operação "{label}" não tem movimentos de trajetória.')
    setup = getattr(operation, "Setup", None)
    tool_obj = getattr(operation, "Tool", None)
    if tool_obj is None:
        raise PostError(f'Operação "{label}" não tem ferramenta selecionada.')
    try:
        tool = tool_obj.Proxy.get_tool_data(tool_obj)
    except Exception as exc:
        raise PostError(f'Não foi possível ler a ferramenta da operação "{label}": {exc}') from exc
    params = op.merge_parameters(operation.Proxy.get_parameters(operation))
    ctx = stock_context_for_setup(setup)
    heights = op.resolved_heights(params, ctx, setup)
    cutting = params.get("cutting", {})
    flutes = max(1, int(tool.get("flutes", 1) or 1))
    feed_rate = max(1.0, float(cutting.get("rpm", 0)) * flutes * float(cutting.get("feed_per_tooth", 0.0)))
    plunge_feed = max(1.0, float(cutting.get("plunge_feed", 0.0)) or feed_rate * 0.5)
    ramp_feed = max(1.0, float(cutting.get("ramp_feed", 0.0)) or feed_rate * 0.6)
    clearance = float(heights.get("clearance", 10.0))
    retract = float(heights.get("retract", clearance))
    wcs_name = str(getattr(setup, "WCSName", "G54") or "G54")
    if wcs_name not in ("G54", "G55", "G56", "G57", "G58", "G59"):
        wcs_name = "G54"
    tool_number = int(getattr(tool_obj, "Number", tool.get("number", 1)) or 1)
    rpm = max(0, int(cutting.get("rpm", 0)))
    coolant = str(cutting.get("coolant", "flood") or "off")
    coolant_on, coolant_off = {
        "flood": ("M08", "M09"),
        "mist": ("M07", "M09"),
        "air": ("M07", "M09"),
        "through_tool": ("M08", "M09"),
        "off": ("", ""),
    }.get(coolant, ("M08", "M09"))
    prefix = f"{index}. " if index is not None else ""
    lines = [f"({prefix}{_safe_comment(label)} - {_safe_comment(operations.op_type_label(kind))})"]
    lines.append(f"({_safe_comment(tool.get('name', 'Ferramenta'))} D{_num(tool.get('diameter', 0.0))} mm)")
    lines.append(f"G00 Z{_num(clearance)}")
    lines.append(f"T{tool_number:02d} M06")
    lines.append(f"G43 H{tool_number:02d}")
    if rpm > 0:
        lines.append(f"S{rpm} M03")
    if coolant_on:
        lines.append(coolant_on)
    lines.append(wcs_name)
    compensation = str(params.get("geometry", {}).get("compensation", "off"))
    comp_code = ""
    if kind in ("mill_contour_2d", "mill_chamfer_2d", "mill_slot", "mill_trace", "mill_engrave") and compensation in ("in_control", "wear"):
        direction = str(params.get("geometry", {}).get("direction", "climb"))
        comp_code = "G41" if direction == "climb" else "G42"
    if kind == "mill_drill" and isinstance(data.get("hole_list"), list) and data["hole_list"]:
        cycle = str(data.get("cycle", "drill"))
        passes_cfg = params.get("passes", {})
        q = float(passes_cfg.get("peck_depth", 2.0) or 2.0)
        tap_feed = feed_rate
        try:
            pitch = float(tool.get("pitch", 0.0) or 0.0)
            if pitch > 0.0 and rpm > 0:
                tap_feed = rpm * pitch
        except Exception:
            tap_feed = feed_rate
        r_plane = float(retract)
        for hole in data["hole_list"]:
            x = float(hole.get("x", 0.0))
            y = float(hole.get("y", 0.0))
            z = float(hole.get("bottom_z", heights.get("bottom", 0.0)))
            lines.append(f"G00 X{_num(x)} Y{_num(y)} Z{_num(clearance)}")
            lines.append(f"G00 Z{_num(r_plane)}")
            dwell_ms = int(round(max(0.0, float(passes_cfg.get("dwell_time", 0.0) or 0.0)) * 1000.0))
            template = str(passes_cfg.get("drill_template", "custom") or "custom")
            if template == "spot_drill":
                dwell_ms = max(dwell_ms, 500)
            elif template == "drill_bore":
                dwell_ms = max(dwell_ms, 250)
            elif template == "drill_counterbore":
                dwell_ms = max(dwell_ms, 500)
            if cycle == "peck":
                lines.append(f"G83 X{_num(x)} Y{_num(y)} Z{_num(z)} Q{_num(q)} R{_num(r_plane)} F{_num(plunge_feed, 1)}")
            elif cycle == "chip_break":
                lines.append(f"G73 X{_num(x)} Y{_num(y)} Z{_num(z)} Q{_num(q)} R{_num(r_plane)} F{_num(plunge_feed, 1)}")
            elif cycle == "tap":
                lines.append(f"G84 X{_num(x)} Y{_num(y)} Z{_num(z)} R{_num(r_plane)} F{_num(tap_feed, 1)}")
            elif cycle == "ream":
                lines.append(f"G85 X{_num(x)} Y{_num(y)} Z{_num(z)} R{_num(r_plane)} F{_num(plunge_feed, 1)}")
            elif cycle == "bore":
                code = "G89" if dwell_ms > 0 else "G86"
                extra = f" P{dwell_ms}" if dwell_ms > 0 else ""
                lines.append(f"{code} X{_num(x)} Y{_num(y)} Z{_num(z)} R{_num(r_plane)}{extra} F{_num(plunge_feed, 1)}")
            elif cycle == "counterbore":
                extra = f" P{dwell_ms}" if dwell_ms > 0 else ""
                lines.append(f"G82 X{_num(x)} Y{_num(y)} Z{_num(z)} R{_num(r_plane)}{extra} F{_num(plunge_feed, 1)}")
            else:
                extra = f" P{dwell_ms}" if dwell_ms > 0 else ""
                lines.append(f"G81 X{_num(x)} Y{_num(y)} Z{_num(z)} R{_num(r_plane)}{extra} F{_num(plunge_feed, 1)}")
            lines.append(f"G00 Z{_num(clearance)}")
        lines.append("G80")
    else:
        comp_active = False
        for mv in moves:
            mtype = str(mv.get("type", "cut"))
            x, y, z = float(mv.get("x", 0.0)), float(mv.get("y", 0.0)), float(mv.get("z", 0.0))
            if mtype == "dwell":
                ms = int(round(max(0.0, float(mv.get("seconds", 0.0) or 0.0)) * 1000.0))
                if ms > 0:
                    lines.append(f"G04 P{ms}")
                continue
            if mtype in ("rapid", "retract"):
                lines.append(f"G00 X{_num(x)} Y{_num(y)} Z{_num(z)}")
                continue
            if comp_code and mtype in ("cut", "lead_in", "ramp") and not comp_active:
                lines.append(f"{comp_code} D{tool_number:02d}")
                comp_active = True
            if mtype in ("plunge", "tap"):
                feed = plunge_feed
            elif mtype == "ramp":
                feed = ramp_feed
            else:
                feed = feed_rate
            arc_meta = str(mv.get("arc", ""))
            if arc_meta or mtype in ("arc_cw", "arc_ccw"):
                code = "G02" if (arc_meta in ("cw", "arc_cw", "G02") or mtype == "arc_cw") else "G03"
                ai = mv.get("i", mv.get("cx", 0.0))
                aj = mv.get("j", mv.get("cy", 0.0))
                lines.append(
                    f"{code} X{_num(x)} Y{_num(y)} Z{_num(z)} I{_num(ai)} J{_num(aj)} F{_num(feed, 1)}"
                )
            else:
                lines.append(f"G01 X{_num(x)} Y{_num(y)} Z{_num(z)} F{_num(feed, 1)}")
        if comp_active:
            lines.append("G40")
    lines.append(f"G00 Z{_num(clearance)}")
    if coolant_off:
        lines.append(coolant_off)
    if rpm > 0:
        lines.append("M05")
    return lines


def fanuc_program(operations_list: Any, *, job: Any | None = None,
                  program_number: int | None = None) -> str:
    """Gera um único programa Fanuc com as operações informadas, na ordem dada."""
    ops = [o for o in (operations_list or [])]
    if not ops:
        raise PostError("Nenhuma operação selecionada para pós-processar.")
    kinds = [str(getattr(o, "Kind", "") or "") for o in ops]
    if all(k.startswith("wire_") for k in kinds):
        from .wire.post import WirePostError, fanuc_wire_program
        try:
            return fanuc_wire_program(ops, job=job, program_number=program_number)
        except WirePostError as exc:
            raise PostError(str(exc)) from exc
    if all(k.startswith("lathe_") for k in kinds):
        from .lathe.post import LathePostError, fanuc_lathe_program
        try:
            return fanuc_lathe_program(ops, job=job, program_number=program_number)
        except LathePostError as exc:
            raise PostError(str(exc)) from exc
    if any(k.startswith("lathe_") for k in kinds):
        raise PostError("Não misture operações de fresamento e torneamento no mesmo programa; gere arquivos separados.")
    if any(k.startswith("wire_") for k in kinds) and not all(k.startswith("wire_") for k in kinds):
        raise PostError("Não misture operações de fio e fresamento no mesmo programa; gere arquivos separados.")
    # Valida todas antes de gerar qualquer saída (não sai programa parcial).
    sections: list[tuple[Any, list[str]]] = []
    for idx, operation in enumerate(ops, start=1):
        sections.append((operation, _operation_section(operation, idx)))
    label = str(getattr(job, "Label", "") or "Programa Fcam")
    if program_number is None:
        digits = "".join(ch for ch in label if ch.isdigit())
        if not digits:
            for operation in ops:
                digits = "".join(ch for ch in str(getattr(operation, "Label", "")) if ch.isdigit())
                if digits:
                    break
        program_number = int(digits[:4]) if digits else 1
    program_number = max(1, min(9999, int(program_number)))
    lines = [
        "%",
        f"O{program_number:04d} ({_safe_comment(label)})",
        f"({len(ops)} OPERACAO(OES) - Fcam CAM)",
        "G21 G17 G40 G49 G80 G90 G94",
    ]
    for _op, section in sections:
        lines.extend(section)
    lines.append("G91 G28 Z0")
    lines.append("G90")
    lines.append("M30")
    lines.append("%")
    return "\n".join(lines) + "\n"


def write_program(operations_list: Any, path: str, *, job: Any | None = None,
                  program_number: int | None = None) -> str:
    ops = [o for o in (operations_list or [])]
    if ops and all(str(getattr(o, "Kind", "") or "").startswith("lathe_") for o in ops):
        from .lathe.post import write_lathe_program
        return write_lathe_program(ops, path, job=job, program_number=program_number)
    if ops and all(str(getattr(o, "Kind", "") or "").startswith("wire_") for o in ops):
        from .wire.post import write_wire_program
        return write_wire_program(ops, path, job=job, program_number=program_number)
    text = fanuc_program(operations_list, job=job, program_number=program_number)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return text
