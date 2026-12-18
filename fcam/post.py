"""Pós-processador Fanuc para as trajetórias neutras do Fcam.

Só gera G-code de operação no estado "Gerada". Operações com erro,
desatualizadas ou em rascunho são recusadas com mensagem clara.
"""

from __future__ import annotations

from typing import Any

from . import coords as coord
from . import links as linkmod
from . import operation_params as op
from . import operations
from . import post_validation as pv
from . import units as unit_util
from .toolpath import operation_toolpath, stock_context_for_setup


class PostError(RuntimeError):
    """Falha ao gerar o G-code (operação não liberada ou dados inválidos)."""


def _validate_links(operation: Any, data: dict[str, Any], strict_links: bool = False) -> list[str]:
    try:
        return linkmod.validate_for_post(operation, data, strict_unknown=bool(strict_links))
    except linkmod.LinkSafetyError as exc:
        raise PostError(str(exc)) from exc


def _validate_emission(operation: Any, data: dict[str, Any], moves: list[dict[str, Any]],
                       setup: Any, tool: dict[str, Any], params: dict[str, Any]) -> None:
    try:
        pv.validate_all(operation, data, moves, setup, tool, params, "milling")
    except pv.PostValidationError as exc:
        raise PostError(str(exc)) from exc


def _num(value: float, decimals: int = 3) -> str:
    text = f"{float(value):.{decimals}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    if text in ("-0", ""):
        text = "0"
    return text


def _safe_comment(text: str) -> str:
    return str(text or "").replace("(", "[").replace(")", "]").replace("\n", " ").strip()


_VALID_WCS = ("G54", "G55", "G56", "G57", "G58", "G59")


def _resolve_post_fields(setup: Any, operation: Any, *, program_number: int | None,
                         comment: str | None, wcs: str | None, unit: str | None,
                         safe_z: float | None, default_label: str) -> dict[str, Any]:
    try:
        coord.validate_setup_frame(setup)
    except coord.CoordinateError as exc:
        raise PostError(str(exc)) from exc
    if program_number is None:
        try:
            program_number = int(getattr(setup, "ProgramNumber", 0) or 0)
        except Exception:
            program_number = 0
        if not program_number:
            digits = "".join(ch for ch in str(getattr(operation, "Label", "") or "") if ch.isdigit())
            program_number = int(digits[:4]) if digits else 1
    program_number = max(1, min(9999, int(program_number)))
    comment_value = comment
    if comment_value is None:
        setup_comment = str(getattr(setup, "ProgramComment", "") or "").strip()
        comment_value = setup_comment or default_label
    wcs_value = str(wcs or "").strip().upper()
    if wcs_value not in _VALID_WCS:
        wcs_value = str(getattr(setup, "WCSName", "G54") or "G54").strip().upper()
    if wcs_value not in _VALID_WCS:
        wcs_value = "G54"
    try:
        unit_value = unit_util.normalize_unit(unit, default="")
    except ValueError:
        unit_value = ""
    if unit_value not in ("mm", "in"):
        try:
            unit_value = unit_util.normalize_unit(getattr(setup, "ProgramUnit", "mm"), default="mm")
        except ValueError:
            unit_value = "mm"
    if unit_value not in ("mm", "in"):
        unit_value = "mm"
    factor = unit_util.unit_factor(unit_value)
    safe = None
    if safe_z is not None:
        try:
            safe = float(safe_z)
        except Exception:
            safe = None
    if safe is None:
        try:
            safe = float(getattr(setup, "SafeZ", 0.0)) if setup is not None and getattr(setup, "SafeZ", None) is not None else None
        except Exception:
            safe = None
    return {
        "program_number": program_number, "comment": str(comment_value or ""),
        "wcs": wcs_value, "unit": unit_value, "factor": factor,
        "unit_code": unit_util.unit_code(unit_value), "safe_z": safe,
    }


def _check_native_profile(profile: dict[str, Any], setup: Any, unit: str | None) -> None:
    if unit is not None and str(unit) not in tuple(profile.get("units") or ()):
        raise PostError(
            f"O pós-processador '{profile.get('label', profile.get('id'))}' não suporta a unidade "
            f"{unit!r}. Unidades suportadas: {', '.join(profile.get('units') or ())}."
        )


def _prepare_native_moves(profile: dict[str, Any], setup: Any,
                          moves: list[dict[str, Any]]) -> list[dict[str, Any]]:
    try:
        rot = coord.setup_rotation_matrix(setup)
    except coord.CoordinateError as exc:
        raise PostError(str(exc)) from exc
    if coord.is_identity_matrix(rot):
        return moves
    if not profile.get("wcs_rotation"):
        raise PostError(
            f"O pós-processador '{profile.get('label', profile.get('id'))}' não suporta "
            "WCS rotacionado/inclinado. Zere a rotação do WCS no Setup ou use um perfil compatível."
        )
    try:
        return coord.transform_moves_for_post(setup, moves)
    except coord.CoordinateError as exc:
        raise PostError(str(exc)) from exc


def fanuc_gcode(operation: Any, *, program_number: int | None = None,
                comment: str | None = None, wcs: str | None = None,
                unit: str | None = None, safe_z: float | None = None,
                strict_links: bool = False) -> str:
    """Devolve o programa G-code Fanuc da operação (estado Gerada obrigatório)."""
    if getattr(operation, "Suppressed", False):
        raise PostError("A operação está suprimida; reative-a antes de gerar G-code.")
    kind = str(getattr(operation, "Kind", ""))
    try:
        from . import post_profiles as _profiles
        _profile = _profiles.profile_for_setup(getattr(operation, "Setup", None))
    except KeyError as exc:
        raise PostError(str(exc)) from exc
    if _profile.get("engine") == "freecad":
        from . import post_freecad
        return post_freecad.freecad_gcode(
            operation, program_number=program_number, comment=comment, wcs=wcs,
            unit=unit, safe_z=safe_z, strict_links=strict_links,
        )
    if kind.startswith("lathe_"):
        from .lathe.post import LathePostError, fanuc_lathe_gcode
        try:
            return fanuc_lathe_gcode(operation, program_number=program_number, comment=comment,
                                     wcs=wcs, unit=unit, safe_z=safe_z, strict_links=strict_links)
        except LathePostError as exc:
            raise PostError(str(exc)) from exc
    if kind.startswith("wire_"):
        from .wire.post import WirePostError, fanuc_wire_gcode
        try:
            return fanuc_wire_gcode(operation, program_number=program_number, comment=comment,
                                    wcs=wcs, unit=unit, safe_z=safe_z, strict_links=strict_links)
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
    link_warnings = _validate_links(operation, data, strict_links)
    setup = getattr(operation, "Setup", None)
    tool_obj = getattr(operation, "Tool", None)
    if tool_obj is None:
        raise PostError("A operação não tem ferramenta selecionada.")
    try:
        tool = tool_obj.Proxy.get_tool_data(tool_obj)
    except Exception as exc:
        raise PostError(f"Não foi possível ler a ferramenta: {exc}") from exc
    params = op.merge_parameters(operation.Proxy.get_parameters(operation))
    pf = _resolve_post_fields(setup, operation, program_number=program_number, comment=comment,
                              wcs=wcs, unit=unit, safe_z=safe_z,
                              default_label=str(getattr(operation, "Label", "Fcam")))
    _check_native_profile(_profile, setup, pf["unit"])
    moves = _prepare_native_moves(_profile, setup, moves)
    _validate_emission(operation, data, moves, setup, tool, params)
    ctx = stock_context_for_setup(setup)
    heights = op.resolved_heights(params, ctx, setup)
    cutting = params.get("cutting", {})
    feed_rate = max(1.0, op.effective_feed_rate(params, tool))
    plunge_feed = max(1.0, float(cutting.get("plunge_feed", 0.0)) or feed_rate * 0.5)
    ramp_feed = max(1.0, float(cutting.get("ramp_feed", 0.0)) or feed_rate * 0.6)
    lead_in_feed = max(1.0, float(cutting.get("lead_in_feed", 0.0) or 0.0) or feed_rate)
    lead_out_feed = max(1.0, float(cutting.get("lead_out_feed", 0.0) or 0.0) or feed_rate)
    retract_feed = max(0.0, float(cutting.get("retract_feed", 0.0) or 0.0))
    transition_feed = max(1.0, float(cutting.get("transition_feed", 0.0) or 0.0) or feed_rate)
    program_number = pf["program_number"]
    wcs_name = pf["wcs"]
    factor = pf["factor"]
    clearance = float(pf["safe_z"]) if pf["safe_z"] is not None else float(heights.get("clearance", 10.0))
    retract = float(heights.get("retract", clearance if pf["safe_z"] is None else float(heights.get("clearance", 10.0))))
    def n(value: Any, decimals: int = 3) -> str:
        return _num(float(value) * factor, decimals)
    tool_number = int(getattr(tool_obj, "Number", tool.get("number", 1)) or 1)
    rpm = op.effective_rpm(params, tool)
    coolant = str(cutting.get("coolant", "flood") or "off")
    coolant_on, coolant_off = {
        "flood": ("M08", "M09"),
        "mist": ("M07", "M09"),
        "air": ("M07", "M09"),
        "through_tool": ("M08", "M09"),
        "off": ("", ""),
    }.get(coolant, ("M08", "M09"))
    lines: list[str] = ["%"]
    lines.append(f"O{program_number:04d} ({_safe_comment(pf['comment'])})")
    lines.append(f"({_safe_comment(operations.op_type_label(kind))} - FCam)")
    lines.append(f"{pf['unit_code']} G17 G40 G49 G80 G90 G94")
    lines.append(f"({_safe_comment(tool.get('name', 'Ferramenta'))} D{n(tool.get('diameter', 0.0))} {pf['unit']})")
    lines.append(f"G00 Z{n(clearance)}")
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
    if kind in ("mill_contour_2d", "mill_chamfer_2d", "mill_slot", "mill_trace", "mill_engrave") and compensation in ("in_control", "wear", "inverse_wear"):
        direction = str(params.get("geometry", {}).get("direction", "climb"))
        comp_code = "G41" if direction == "climb" else "G42"

    if kind == "mill_drill" and isinstance(data.get("hole_list"), list) and data["hole_list"]:
        cycle = str(data.get("cycle", "drill"))
        passes_cfg = params.get("passes", {})
        ret_plane = str(passes_cfg.get("drill_return_plane", "G99") or "G99")
        if ret_plane not in ("G98", "G99"):
            ret_plane = "G99"
        lines.append(ret_plane)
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
            lines.append(f"G00 X{n(x)} Y{n(y)} Z{n(clearance)}")
            lines.append(f"G00 Z{n(r_plane)}")
            dwell_ms = int(round(max(0.0, float(passes_cfg.get("dwell_time", 0.0) or 0.0)) * 1000.0))
            template = str(passes_cfg.get("drill_template", "custom") or "custom")
            if template == "spot_drill":
                dwell_ms = max(dwell_ms, 500)
            elif template == "drill_bore":
                dwell_ms = max(dwell_ms, 250)
            elif template == "drill_counterbore":
                dwell_ms = max(dwell_ms, 500)
            if cycle == "peck":
                lines.append(f"G83 X{n(x)} Y{n(y)} Z{n(z)} Q{n(q)} R{n(r_plane)} F{n(plunge_feed, 1)}")
            elif cycle == "chip_break":
                lines.append(f"G73 X{n(x)} Y{n(y)} Z{n(z)} Q{n(q)} R{n(r_plane)} F{n(plunge_feed, 1)}")
            elif cycle == "tap":
                lines.append(f"G84 X{n(x)} Y{n(y)} Z{n(z)} R{n(r_plane)} F{n(tap_feed, 1)}")
            elif cycle == "ream":
                lines.append(f"G85 X{n(x)} Y{n(y)} Z{n(z)} R{n(r_plane)} F{n(plunge_feed, 1)}")
            elif cycle == "bore":
                code = "G89" if dwell_ms > 0 else "G86"
                extra = f" P{dwell_ms}" if dwell_ms > 0 else ""
                lines.append(f"{code} X{n(x)} Y{n(y)} Z{n(z)} R{n(r_plane)}{extra} F{n(plunge_feed, 1)}")
            elif cycle == "counterbore":
                extra = f" P{dwell_ms}" if dwell_ms > 0 else ""
                lines.append(f"G82 X{n(x)} Y{n(y)} Z{n(z)} R{n(r_plane)}{extra} F{n(plunge_feed, 1)}")
            else:
                extra = f" P{dwell_ms}" if dwell_ms > 0 else ""
                lines.append(f"G81 X{n(x)} Y{n(y)} Z{n(z)} R{n(r_plane)}{extra} F{n(plunge_feed, 1)}")
            lines.append(f"G00 Z{n(clearance)}")
        lines.append("G80")
    else:
        comp_active = False
        active_plane = "G17"
        for mv in moves:
            mtype = str(mv.get("type", "cut"))
            x, y, z = float(mv.get("x", 0.0)), float(mv.get("y", 0.0)), float(mv.get("z", 0.0))
            if mtype == "dwell":
                ms = int(round(max(0.0, float(mv.get("seconds", 0.0) or 0.0)) * 1000.0))
                if ms > 0:
                    lines.append(f"G04 P{ms}")
                continue
            if mtype in ("rapid", "retract"):
                if mtype == "retract" and retract_feed > 1e-9:
                    lines.append(f"G01 X{n(x)} Y{n(y)} Z{n(z)} F{n(retract_feed, 1)}")
                else:
                    lines.append(f"G00 X{n(x)} Y{n(y)} Z{n(z)}")
                continue
            if comp_code and mtype in ("cut", "lead_in", "ramp") and not comp_active:
                lines.append(f"{comp_code} D{tool_number:02d}")
                comp_active = True
            if mtype in ("plunge", "tap"):
                feed = plunge_feed
            elif mtype == "ramp":
                feed = ramp_feed
            elif mtype == "lead_in":
                feed = lead_in_feed
            elif mtype == "lead_out":
                feed = lead_out_feed
            elif mtype == "link":
                feed = transition_feed
            else:
                feed = feed_rate
            arc_meta = str(mv.get("arc", ""))
            if arc_meta or mtype in ("arc_cw", "arc_ccw"):
                code = "G02" if (arc_meta in ("cw", "arc_cw", "G02") or mtype == "arc_cw") else "G03"
                plane = str(mv.get("plane") or mv.get("arc_plane") or active_plane or "G17").upper()
                prefix = ""
                if plane != active_plane:
                    prefix = plane + " "
                    active_plane = plane
                if plane == "G18":
                    ai = mv.get("i", 0.0)
                    ak = mv.get("k", 0.0)
                    lines.append(
                        f"{prefix}{code} X{n(x)} Z{n(z)} I{n(ai)} K{n(ak)} F{n(feed, 1)}"
                    )
                elif plane == "G19":
                    aj = mv.get("j", 0.0)
                    ak = mv.get("k", 0.0)
                    lines.append(
                        f"{prefix}{code} Y{n(y)} Z{n(z)} J{n(aj)} K{n(ak)} F{n(feed, 1)}"
                    )
                else:
                    ai = mv.get("i", mv.get("cx", 0.0))
                    aj = mv.get("j", mv.get("cy", 0.0))
                    lines.append(
                        f"{prefix}{code} X{n(x)} Y{n(y)} Z{n(z)} I{n(ai)} J{n(aj)} F{n(feed, 1)}"
                    )
            else:
                lines.append(f"G01 X{n(x)} Y{n(y)} Z{n(z)} F{n(feed, 1)}")
        if active_plane != "G17":
            lines.append("G17")
        if comp_active:
            lines.append("G40")

    lines.append(f"G00 Z{n(clearance)}")
    if coolant_off:
        lines.append(coolant_off)
    if rpm > 0:
        lines.append("M05")
    lines.append("G91 G28 Z0")
    lines.append("G90")
    lines.append("M30")
    lines.append("%")
    return "\n".join(lines) + "\n"


def write_gcode(operation: Any, path: str, *, program_number: int | None = None,
                comment: str | None = None, wcs: str | None = None,
                unit: str | None = None, safe_z: float | None = None,
                strict_links: bool = False) -> str:
    kind = str(getattr(operation, "Kind", "") or "")
    try:
        from . import post_profiles as _profiles
        _profile = _profiles.profile_for_setup(getattr(operation, "Setup", None))
    except KeyError as exc:
        raise PostError(str(exc)) from exc
    if _profile.get("engine") == "freecad":
        from . import post_freecad
        return post_freecad.write_freecad_gcode(
            operation, path, program_number=program_number, comment=comment, wcs=wcs,
            unit=unit, safe_z=safe_z, strict_links=strict_links,
        )
    if kind.startswith("lathe_"):
        from .lathe.post import write_lathe_gcode
        return write_lathe_gcode(operation, path, program_number=program_number, comment=comment,
                                 wcs=wcs, unit=unit, safe_z=safe_z, strict_links=strict_links)
    if kind.startswith("wire_"):
        from .wire.post import WirePostError, write_wire_gcode
        try:
            return write_wire_gcode(operation, path, program_number=program_number, comment=comment,
                                    wcs=wcs, unit=unit, safe_z=safe_z, strict_links=strict_links)
        except WirePostError as exc:
            raise PostError(str(exc)) from exc
    text = fanuc_gcode(operation, program_number=program_number, comment=comment, wcs=wcs,
                       unit=unit, safe_z=safe_z, strict_links=strict_links)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return text


def _operation_section(operation: Any, index: int | None = None, *,
                       program_number: int | None = None, comment: str | None = None,
                       wcs: str | None = None, unit: str | None = None,
                       safe_z: float | None = None, strict_links: bool = False) -> list[str]:
    """Linhas de uma operação para o programa composto (sem cabeçalho/rodapé do programa)."""
    kind = str(getattr(operation, "Kind", ""))
    label = str(getattr(operation, "Label", "Operação"))
    if not kind:
        raise PostError(f"{label}: objeto selecionado não é uma operação CAM.")
    if getattr(operation, "Suppressed", False):
        raise PostError(f'Operação "{label}" está suprimida.')
    if kind.startswith("wire_"):
        from .wire.post import WirePostError, wire_section_lines
        try:
            return wire_section_lines(operation, index=index, unit=unit, strict_links=strict_links)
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
    link_warnings = _validate_links(operation, data, strict_links)
    setup = getattr(operation, "Setup", None)
    tool_obj = getattr(operation, "Tool", None)
    if tool_obj is None:
        raise PostError(f'Operação "{label}" não tem ferramenta selecionada.')
    try:
        tool = tool_obj.Proxy.get_tool_data(tool_obj)
    except Exception as exc:
        raise PostError(f'Não foi possível ler a ferramenta da operação "{label}": {exc}') from exc
    params = op.merge_parameters(operation.Proxy.get_parameters(operation))
    pf = _resolve_post_fields(setup, operation, program_number=program_number, comment=comment,
                              wcs=wcs, unit=unit, safe_z=safe_z, default_label=label)
    try:
        from . import post_profiles as _profiles
        _profile = _profiles.profile_for_setup(setup)
    except KeyError as exc:
        raise PostError(str(exc)) from exc
    _check_native_profile(_profile, setup, pf["unit"])
    moves = _prepare_native_moves(_profile, setup, moves)
    _validate_emission(operation, data, moves, setup, tool, params)
    ctx = stock_context_for_setup(setup)
    heights = op.resolved_heights(params, ctx, setup)
    cutting = params.get("cutting", {})
    feed_rate = max(1.0, op.effective_feed_rate(params, tool))
    plunge_feed = max(1.0, float(cutting.get("plunge_feed", 0.0)) or feed_rate * 0.5)
    ramp_feed = max(1.0, float(cutting.get("ramp_feed", 0.0)) or feed_rate * 0.6)
    lead_in_feed = max(1.0, float(cutting.get("lead_in_feed", 0.0) or 0.0) or feed_rate)
    lead_out_feed = max(1.0, float(cutting.get("lead_out_feed", 0.0) or 0.0) or feed_rate)
    retract_feed = max(0.0, float(cutting.get("retract_feed", 0.0) or 0.0))
    transition_feed = max(1.0, float(cutting.get("transition_feed", 0.0) or 0.0) or feed_rate)
    wcs_name = pf["wcs"]
    factor = pf["factor"]
    clearance = float(pf["safe_z"]) if pf["safe_z"] is not None else float(heights.get("clearance", 10.0))
    retract = float(heights.get("retract", clearance if pf["safe_z"] is None else float(heights.get("clearance", 10.0))))
    def n(value: Any, decimals: int = 3) -> str:
        return _num(float(value) * factor, decimals)
    tool_number = int(getattr(tool_obj, "Number", tool.get("number", 1)) or 1)
    rpm = op.effective_rpm(params, tool)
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
    lines.append(f"({_safe_comment(tool.get('name', 'Ferramenta'))} D{n(tool.get('diameter', 0.0))} {pf['unit']})")
    lines.append(f"G00 Z{n(clearance)}")
    lines.append(f"T{tool_number:02d} M06")
    lines.append(f"G43 H{tool_number:02d}")
    if rpm > 0:
        lines.append(f"S{rpm} M03")
    if coolant_on:
        lines.append(coolant_on)
    lines.append(wcs_name)
    compensation = str(params.get("geometry", {}).get("compensation", "off"))
    comp_code = ""
    if kind in ("mill_contour_2d", "mill_chamfer_2d", "mill_slot", "mill_trace", "mill_engrave") and compensation in ("in_control", "wear", "inverse_wear"):
        direction = str(params.get("geometry", {}).get("direction", "climb"))
        comp_code = "G41" if direction == "climb" else "G42"
    if kind == "mill_drill" and isinstance(data.get("hole_list"), list) and data["hole_list"]:
        cycle = str(data.get("cycle", "drill"))
        passes_cfg = params.get("passes", {})
        ret_plane = str(passes_cfg.get("drill_return_plane", "G99") or "G99")
        if ret_plane not in ("G98", "G99"):
            ret_plane = "G99"
        lines.append(ret_plane)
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
            lines.append(f"G00 X{n(x)} Y{n(y)} Z{n(clearance)}")
            lines.append(f"G00 Z{n(r_plane)}")
            dwell_ms = int(round(max(0.0, float(passes_cfg.get("dwell_time", 0.0) or 0.0)) * 1000.0))
            template = str(passes_cfg.get("drill_template", "custom") or "custom")
            if template == "spot_drill":
                dwell_ms = max(dwell_ms, 500)
            elif template == "drill_bore":
                dwell_ms = max(dwell_ms, 250)
            elif template == "drill_counterbore":
                dwell_ms = max(dwell_ms, 500)
            if cycle == "peck":
                lines.append(f"G83 X{n(x)} Y{n(y)} Z{n(z)} Q{n(q)} R{n(r_plane)} F{n(plunge_feed, 1)}")
            elif cycle == "chip_break":
                lines.append(f"G73 X{n(x)} Y{n(y)} Z{n(z)} Q{n(q)} R{n(r_plane)} F{n(plunge_feed, 1)}")
            elif cycle == "tap":
                lines.append(f"G84 X{n(x)} Y{n(y)} Z{n(z)} R{n(r_plane)} F{n(tap_feed, 1)}")
            elif cycle == "ream":
                lines.append(f"G85 X{n(x)} Y{n(y)} Z{n(z)} R{n(r_plane)} F{n(plunge_feed, 1)}")
            elif cycle == "bore":
                code = "G89" if dwell_ms > 0 else "G86"
                extra = f" P{dwell_ms}" if dwell_ms > 0 else ""
                lines.append(f"{code} X{n(x)} Y{n(y)} Z{n(z)} R{n(r_plane)}{extra} F{n(plunge_feed, 1)}")
            elif cycle == "counterbore":
                extra = f" P{dwell_ms}" if dwell_ms > 0 else ""
                lines.append(f"G82 X{n(x)} Y{n(y)} Z{n(z)} R{n(r_plane)}{extra} F{n(plunge_feed, 1)}")
            else:
                extra = f" P{dwell_ms}" if dwell_ms > 0 else ""
                lines.append(f"G81 X{n(x)} Y{n(y)} Z{n(z)} R{n(r_plane)}{extra} F{n(plunge_feed, 1)}")
            lines.append(f"G00 Z{n(clearance)}")
        lines.append("G80")
    else:
        comp_active = False
        active_plane = "G17"
        for mv in moves:
            mtype = str(mv.get("type", "cut"))
            x, y, z = float(mv.get("x", 0.0)), float(mv.get("y", 0.0)), float(mv.get("z", 0.0))
            if mtype == "dwell":
                ms = int(round(max(0.0, float(mv.get("seconds", 0.0) or 0.0)) * 1000.0))
                if ms > 0:
                    lines.append(f"G04 P{ms}")
                continue
            if mtype in ("rapid", "retract"):
                if mtype == "retract" and retract_feed > 1e-9:
                    lines.append(f"G01 X{n(x)} Y{n(y)} Z{n(z)} F{n(retract_feed, 1)}")
                else:
                    lines.append(f"G00 X{n(x)} Y{n(y)} Z{n(z)}")
                continue
            if comp_code and mtype in ("cut", "lead_in", "ramp") and not comp_active:
                lines.append(f"{comp_code} D{tool_number:02d}")
                comp_active = True
            if mtype in ("plunge", "tap"):
                feed = plunge_feed
            elif mtype == "ramp":
                feed = ramp_feed
            elif mtype == "lead_in":
                feed = lead_in_feed
            elif mtype == "lead_out":
                feed = lead_out_feed
            elif mtype == "link":
                feed = transition_feed
            else:
                feed = feed_rate
            arc_meta = str(mv.get("arc", ""))
            if arc_meta or mtype in ("arc_cw", "arc_ccw"):
                code = "G02" if (arc_meta in ("cw", "arc_cw", "G02") or mtype == "arc_cw") else "G03"
                plane = str(mv.get("plane") or mv.get("arc_plane") or active_plane or "G17").upper()
                prefix = ""
                if plane != active_plane:
                    prefix = plane + " "
                    active_plane = plane
                if plane == "G18":
                    ai = mv.get("i", 0.0)
                    ak = mv.get("k", 0.0)
                    lines.append(
                        f"{prefix}{code} X{n(x)} Z{n(z)} I{n(ai)} K{n(ak)} F{n(feed, 1)}"
                    )
                elif plane == "G19":
                    aj = mv.get("j", 0.0)
                    ak = mv.get("k", 0.0)
                    lines.append(
                        f"{prefix}{code} Y{n(y)} Z{n(z)} J{n(aj)} K{n(ak)} F{n(feed, 1)}"
                    )
                else:
                    ai = mv.get("i", mv.get("cx", 0.0))
                    aj = mv.get("j", mv.get("cy", 0.0))
                    lines.append(
                        f"{prefix}{code} X{n(x)} Y{n(y)} Z{n(z)} I{n(ai)} J{n(aj)} F{n(feed, 1)}"
                    )
            else:
                lines.append(f"G01 X{n(x)} Y{n(y)} Z{n(z)} F{n(feed, 1)}")
        if active_plane != "G17":
            lines.append("G17")
        if comp_active:
            lines.append("G40")
    lines.append(f"G00 Z{n(clearance)}")
    if coolant_off:
        lines.append(coolant_off)
    if rpm > 0:
        lines.append("M05")
    return lines


def fanuc_program(operations_list: Any, *, job: Any | None = None,
                  program_number: int | None = None, comment: str | None = None,
                  wcs: str | None = None, unit: str | None = None,
                  safe_z: float | None = None, strict_links: bool = False) -> str:
    """Gera um único programa Fanuc com as operações informadas, na ordem dada."""
    ops = [o for o in (operations_list or []) if not getattr(o, "Suppressed", False)]
    if not ops:
        raise PostError("Nenhuma operação ativa selecionada para pós-processar (suprimidas são ignoradas).")
    try:
        from . import post_profiles as _profiles
        _profs = [_profiles.profile_for_setup(getattr(o, "Setup", None)) for o in ops]
    except KeyError as exc:
        raise PostError(str(exc)) from exc
    if any(p.get("engine") == "freecad" for p in _profs):
        if any(p.get("engine") != "freecad" for p in _profs):
            raise PostError(
                "Não é possível misturar operações com pós-processadores diferentes no mesmo programa; "
                "gere programas separados."
            )
        from . import post_freecad
        return post_freecad.freecad_program(
            ops, job=job, program_number=program_number, comment=comment, wcs=wcs,
            unit=unit, safe_z=safe_z, strict_links=strict_links,
        )
    kinds = [str(getattr(o, "Kind", "") or "") for o in ops]
    if all(k.startswith("wire_") for k in kinds):
        from .wire.post import WirePostError, fanuc_wire_program
        try:
            return fanuc_wire_program(ops, job=job, program_number=program_number, comment=comment,
                                      wcs=wcs, unit=unit, safe_z=safe_z, strict_links=strict_links)
        except WirePostError as exc:
            raise PostError(str(exc)) from exc
    if all(k.startswith("lathe_") for k in kinds):
        from .lathe.post import LathePostError, fanuc_lathe_program
        try:
            return fanuc_lathe_program(ops, job=job, program_number=program_number, comment=comment,
                                       wcs=wcs, unit=unit, safe_z=safe_z, strict_links=strict_links)
        except LathePostError as exc:
            raise PostError(str(exc)) from exc
    if any(k.startswith("lathe_") for k in kinds):
        raise PostError("Não misture operações de fresamento e torneamento no mesmo programa; gere arquivos separados.")
    if any(k.startswith("wire_") for k in kinds) and not all(k.startswith("wire_") for k in kinds):
        raise PostError("Não misture operações de fio e fresamento no mesmo programa; gere arquivos separados.")
    # Valida todas antes de gerar qualquer saída (não sai programa parcial).
    setup0 = getattr(ops[0], "Setup", None) or getattr(job, "ActiveSetup", None)
    label = str(getattr(job, "Label", "") or "Programa Fcam")
    pf = _resolve_post_fields(setup0, ops[0], program_number=program_number, comment=comment,
                              wcs=wcs, unit=unit, safe_z=safe_z, default_label=label)
    program_number = pf["program_number"]
    # Unidades: um único cabeçalho G20/G21 vale para o programa inteiro.
    if unit is None:
        for operation in ops:
            setup_i = getattr(operation, "Setup", None) or setup0
            try:
                unit_i = unit_util.normalize_unit(getattr(setup_i, "ProgramUnit", None), default="mm")
            except ValueError as exc:
                raise PostError(str(exc)) from exc
            if unit_i != pf["unit"]:
                raise PostError(
                    "As operações do programa usam unidades diferentes (G20/G21); "
                    "gere programas separados ou informe a unidade explicitamente."
                )
    # WCS por setup: sem override explícito, cada seção usa o WCS do seu Setup.
    # Um mesmo código G5x não pode representar origens de Setup diferentes.
    effective_wcs = None
    if wcs:
        try:
            effective_wcs = coord.normalize_wcs_name(wcs)
        except coord.CoordinateError as exc:
            raise PostError(str(exc)) from exc
    if effective_wcs is None:
        seen_wcs: dict[str, tuple[float, float, float]] = {}
        for operation in ops:
            setup_i = getattr(operation, "Setup", None) or setup0
            try:
                wcs_i = coord.normalize_wcs_name(getattr(setup_i, "WCSName", "G54"), default="G54")
            except coord.CoordinateError as exc:
                raise PostError(str(exc)) from exc
            vec = getattr(setup_i, "WCSOrigin", None)
            origin_i = (float(vec.x), float(vec.y), float(vec.z)) if vec is not None else (0.0, 0.0, 0.0)
            if wcs_i in seen_wcs and any(abs(origin_i[k] - seen_wcs[wcs_i][k]) > 1e-6 for k in range(3)):
                raise PostError(
                    f"O deslocamento {wcs_i} é usado por setups com WCSOrigin diferentes; "
                    "use o mesmo zero ou deslocamentos de trabalho distintos antes de juntar as operações."
                )
            seen_wcs.setdefault(wcs_i, origin_i)
    else:
        # Override explícito de WCS só é seguro se todos os setups compartilharem a mesma origem.
        origins: set[tuple[float, float, float]] = set()
        for operation in ops:
            setup_i = getattr(operation, "Setup", None) or setup0
            vec = getattr(setup_i, "WCSOrigin", None)
            origin_i = (round(float(vec.x), 6), round(float(vec.y), 6), round(float(vec.z), 6)) if vec is not None else (0.0, 0.0, 0.0)
            origins.add(origin_i)
        if len(origins) > 1:
            raise PostError(
                f"Não é possível forçar {effective_wcs} para setups com origens diferentes "
                "(WCSOrigin distintos). Gere programas separados ou use o WCS de cada setup."
            )
    sections: list[tuple[Any, list[str]]] = []
    for idx, operation in enumerate(ops, start=1):
        sections.append((operation, _operation_section(
            operation, idx, program_number=program_number, comment=pf["comment"],
            wcs=effective_wcs, unit=pf["unit"], safe_z=safe_z, strict_links=strict_links)))
    lines = [
        "%",
        f"O{program_number:04d} ({_safe_comment(pf['comment'])})",
        f"({len(ops)} OPERACAO(OES) - FCam)",
        f"{pf['unit_code']} G17 G40 G49 G80 G90 G94",
    ]
    for _op, section in sections:
        lines.extend(section)
    lines.append("G91 G28 Z0")
    lines.append("G90")
    lines.append("M30")
    lines.append("%")
    return "\n".join(lines) + "\n"


def write_program(operations_list: Any, path: str, *, job: Any | None = None,
                  program_number: int | None = None, comment: str | None = None,
                  wcs: str | None = None, unit: str | None = None,
                  safe_z: float | None = None, strict_links: bool = False) -> str:
    ops = [o for o in (operations_list or []) if not getattr(o, "Suppressed", False)]
    try:
        from . import post_profiles as _profiles
        _profs = [_profiles.profile_for_setup(getattr(o, "Setup", None)) for o in ops]
    except KeyError as exc:
        raise PostError(str(exc)) from exc
    if any(p.get("engine") == "freecad" for p in _profs):
        from . import post_freecad
        return post_freecad.write_freecad_program(
            ops, path, job=job, program_number=program_number, comment=comment, wcs=wcs,
            unit=unit, safe_z=safe_z, strict_links=strict_links,
        )
    if ops and all(str(getattr(o, "Kind", "") or "").startswith("lathe_") for o in ops):
        from .lathe.post import write_lathe_program
        return write_lathe_program(ops, path, job=job, program_number=program_number,
                                   comment=comment, wcs=wcs, unit=unit, safe_z=safe_z,
                                   strict_links=strict_links)
    if ops and all(str(getattr(o, "Kind", "") or "").startswith("wire_") for o in ops):
        from .wire.post import write_wire_program
        return write_wire_program(ops, path, job=job, program_number=program_number,
                                  comment=comment, wcs=wcs, unit=unit, safe_z=safe_z,
                                  strict_links=strict_links)
    text = fanuc_program(operations_list, job=job, program_number=program_number,
                         comment=comment, wcs=wcs, unit=unit, safe_z=safe_z,
                         strict_links=strict_links)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return text
