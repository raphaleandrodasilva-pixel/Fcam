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
from . import models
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


def _profile_dialect(profile: dict[str, Any] | None) -> str:
    return str((profile or {}).get("dialect") or "fanuc")


def _profile_opts(profile: dict[str, Any] | None) -> dict[str, Any]:
    from . import post_profiles as _pp
    return _pp.profile_options(profile or {})


def _spindle_code(kind: str, data: dict[str, Any], profile: dict[str, Any] | None) -> str:
    """M04 para rosca à esquerda (G74 exige fuso reverso), exceto Heidenhain (Q239<0)."""
    if kind == "mill_drill" and str(data.get("cycle", "")) == "tap_left" \
            and _profile_dialect(profile) != "heidenhain":
        return "M04"
    return "M03"


_HH_SHIFT_DIR = {"-X": 1, "-Y": 2, "+X": 3, "+Y": 4}


def _hh_signed(text: str) -> str:
    return text if text.startswith("-") else "+" + text


def _heidenhain_cycle_block(cycle: str, *, n: Any, top: float, bottom: float, r_z: float,
                            clearance: float, ret_plane: str, q: float, dwell_s: float,
                            plunge_feed: float, pitch: float, chip_retract: float,
                            shift_dir: str) -> list[str]:
    """CYCL DEF Heidenhain (linhas '@HH'/'@HHC' traduzidas pelo pós Klartext)."""
    depth = bottom - top
    q200 = max(0.0, r_z - top)
    q204 = max(0.0, clearance - top) if ret_plane == "G98" else 0.0
    f = n(plunge_feed, 0)
    common_top = [("Q200", _hh_signed(n(q200)), "SET-UP CLEARANCE"),
                  ("Q201", _hh_signed(n(depth)), "DEPTH")]
    tail = [("Q203", _hh_signed(n(top)), "SURFACE COORDINATE"),
            ("Q204", _hh_signed(n(q204)), "2ND SET-UP CLEARANCE")]
    dwell = _num(max(0.0, dwell_s), 2)
    if cycle == "ream":
        head = "CYCL DEF 201 REAMING"
        rows = common_top + [("Q206", _hh_signed(f), "FEED RATE FOR PLNGNG"),
                             ("Q211", _hh_signed(dwell), "DWELL TIME AT DEPTH"),
                             ("Q208", _hh_signed(f), "RETRACTION FEED RATE")] + tail
    elif cycle in ("bore", "fine_bore"):
        head = "CYCL DEF 202 BORING"
        q214 = _HH_SHIFT_DIR.get(shift_dir, 1) if cycle == "fine_bore" else 0
        rows = common_top + [("Q206", _hh_signed(f), "FEED RATE FOR PLNGNG"),
                             ("Q211", _hh_signed(dwell), "DWELL TIME AT DEPTH"),
                             ("Q208", "+0", "RETRACTION FEED RATE")] + tail + [
                             ("Q214", f"+{q214}", "DISENGAGING DIRECTN"),
                             ("Q336", "+0", "ANGLE OF SPINDLE")]
    elif cycle in ("tap", "tap_left"):
        head = "CYCL DEF 207 RIGID TAPPING"
        p = n(pitch, 4)
        rows = common_top + [("Q239", ("-" + p) if cycle == "tap_left" else _hh_signed(p), "THREAD PITCH")] + tail
    elif cycle == "chip_break":
        head = "CYCL DEF 203 UNIVERSAL DRILLING"
        rows = common_top + [("Q206", _hh_signed(f), "FEED RATE FOR PLNGNG"),
                             ("Q202", _hh_signed(n(q)), "PLUNGING DEPTH"),
                             ("Q210", "+0", "DWELL TIME AT TOP")] + tail + [
                             ("Q212", "+0", "DECREMENT"),
                             ("Q213", "+99", "NR OF BREAKS"),
                             ("Q205", "+0", "MIN. PLUNGING DEPTH"),
                             ("Q211", _hh_signed(dwell), "DWELL TIME AT DEPTH"),
                             ("Q208", "+0", "RETRACTION FEED RATE"),
                             ("Q256", _hh_signed(n(chip_retract)), "DIST FOR CHIP BRKNG"),
                             ("Q395", "+0", "DEPTH REFERENCE")]
    else:
        # drill / peck / counterbore: ciclo 200 (pica-pau com Q202 < profundidade).
        head = "CYCL DEF 200 DRILLING"
        step = q if cycle == "peck" else abs(depth)
        rows = common_top + [("Q206", _hh_signed(f), "FEED RATE FOR PLNGNG"),
                             ("Q202", _hh_signed(n(step)), "PLUNGING DEPTH"),
                             ("Q210", "+0", "DWELL TIME AT TOP")] + tail + [
                             ("Q211", _hh_signed(dwell), "DWELL TIME AT DEPTH"),
                             ("Q395", "+0", "DEPTH REFERENCE")]
    out = [f"@HH {head} ~"]
    for i, (key, val, label) in enumerate(rows):
        sep = "" if i == len(rows) - 1 else " ~"
        out.append(f"@HHC   {key}={val} ;{label}{sep}")
    return out


def _drill_cycle_lines(data: dict[str, Any], params: dict[str, Any], tool: dict[str, Any], *,
                       rpm: float, feed_rate: float, plunge_feed: float, clearance: float,
                       retract: float, heights: dict[str, Any], n: Any,
                       profile: dict[str, Any] | None = None) -> list[str]:
    """Ciclos fixos de furação: modal por grupo de furos com o mesmo plano R.

    - G99 volta ao plano R entre furos do grupo; G98 ao nível inicial (clearance).
    - Mudança de plano R (furos em alturas diferentes): G80, sobe ao clearance e recomeça.
    - Espera no fundo usa G82 (G81 não aceita P); mandrilar com espera usa G89.
    - G84/G74 exigem passo do macho. Roscamento síncrono conforme o dialeto:
      Fanuc/Siemens ISO: M29 S + F=rpm×passo; Mitsubishi: F=passo ,R1;
      Mazak: F=passo H100. Heidenhain: CYCL DEF 200-207 + M99 por furo.
    """
    dialect = _profile_dialect(profile)
    opts = _profile_opts(profile)
    cycle = str(data.get("cycle", "drill"))
    passes_cfg = params.get("passes", {})
    ret_plane = str(data.get("return_plane") or passes_cfg.get("drill_return_plane", "G99") or "G99")
    if ret_plane not in ("G98", "G99"):
        ret_plane = "G99"
    q = float(passes_cfg.get("peck_depth", 2.0) or 2.0)
    chip_retract = float(passes_cfg.get("chip_break_retract", 1.0) or 0.0)
    shift = max(0.0, float(passes_cfg.get("bore_shift", 0.2) or 0.0))
    shift_dir = str(passes_cfg.get("bore_shift_dir", "-X") or "-X")
    try:
        dwell_s = float(data.get("dwell_time", passes_cfg.get("dwell_time", 0.0)) or 0.0)
    except (TypeError, ValueError):
        dwell_s = 0.0
    dwell_ms = int(round(max(0.0, dwell_s) * 1000.0))
    is_tap = cycle in ("tap", "tap_left")
    pitch = 0.0
    tap_feed = 0.0
    if is_tap:
        pitch = float(tool.get("pitch", 0.0) or 0.0)
        if pitch <= 0.0 or rpm <= 0:
            raise PostError("Roscar (G84/G74): macho sem passo ou rotação; não é seguro gerar o G-code.")
        if dialect == "okuma":
            raise PostError(
                "O perfil Okuma (rascunho) ainda não gera roscamento; use o Fanuc/ISO da máquina "
                "ou programe o ciclo manualmente."
            )
        tap_feed = float(rpm) * pitch
    if is_tap and dialect == "grbl":
        raise PostError("GRBL não sincroniza o fuso: roscamento com macho não é suportado. "
                        "Use fresamento de rosca (Rosca fresada) ou outro perfil.")
    if is_tap and dialect == "fagor":
        raise PostError("Fagor (rascunho): o G84 da Fagor usa parâmetros próprios do manual de ciclos, "
                        "ainda não conferido. Use Rosca fresada ou programe o G84 na máquina.")
    if cycle == "fine_bore" and dialect in ("grbl", "linuxcnc", "mach", "fagor"):
        raise PostError("Mandrilamento fino (G76 com orientação do fuso) não existe neste comando; "
                        "use 'Mandrilar' (G86/G89) ou 'Alargar' (G85).")
    if dialect == "fagor" and cycle == "drill" and dwell_s <= 0:
        # Fagor 8060/8065: G81 Z<plano de referência> I<profundidade> (absolutos em G90).
        out_f: list[str] = [f"G00 Z{n(clearance)}"]
        first = True
        for hole in data["hole_list"]:
            x = float(hole.get("x", 0.0))
            y = float(hole.get("y", 0.0))
            z = float(hole.get("bottom_z", heights.get("bottom", 0.0)))
            r = float(hole.get("r_z", retract))
            if first:
                out_f.append(f"G00 X{n(x)} Y{n(y)}")
                out_f.append(f"{ret_plane} G81 X{n(x)} Y{n(y)} Z{n(r)} I{n(z)} F{n(plunge_feed, 1)}")
                first = False
            else:
                out_f.append(f"X{n(x)} Y{n(y)} Z{n(r)} I{n(z)}")
        out_f += ["G80", f"G00 Z{n(clearance)}"]
        return out_f
    if dialect in ("grbl", "fagor"):
        return _expanded_drill_lines(data, cycle=cycle, ret_plane=ret_plane, clearance=clearance,
                                     retract=retract, heights=heights, n=n, q=q,
                                     chip_retract=chip_retract, dwell_s=dwell_s,
                                     plunge_feed=plunge_feed,
                                     dwell_word="K" if dialect == "fagor" else "P")
    if is_tap and dialect == "linuxcnc" and str(opts.get("tap_mode", "rigid")) != "floating":
        # LinuxCNC: roscamento rígido G33.1 (sai invertendo o fuso; K = passo).
        out_l: list[str] = [f"G00 Z{n(clearance)}"]
        for hole in data["hole_list"]:
            x = float(hole.get("x", 0.0))
            y = float(hole.get("y", 0.0))
            z = float(hole.get("bottom_z", heights.get("bottom", 0.0)))
            r = float(hole.get("r_z", retract))
            out_l += [f"G00 X{n(x)} Y{n(y)}", f"G00 Z{n(r)}", f"G33.1 Z{n(z)} K{n(pitch, 4)}"]
            if ret_plane == "G98":
                out_l.append(f"G00 Z{n(clearance)}")
        out_l.append(f"G00 Z{n(clearance)}")
        return out_l
    if dialect == "heidenhain":
        out: list[str] = []
        key = None
        for hole in data["hole_list"]:
            x = float(hole.get("x", 0.0))
            y = float(hole.get("y", 0.0))
            z = float(hole.get("bottom_z", heights.get("bottom", 0.0)))
            r = float(hole.get("r_z", retract))
            top = float(hole.get("top_z", r))
            k = (round(top, 4), round(z, 4), round(r, 4))
            if k != key:
                if key is None:
                    out.append(f"G00 Z{n(clearance)}")
                out.extend(_heidenhain_cycle_block(
                    cycle, n=n, top=top, bottom=z, r_z=r, clearance=clearance,
                    ret_plane=ret_plane, q=q, dwell_s=dwell_s, plunge_feed=plunge_feed,
                    pitch=pitch, chip_retract=chip_retract, shift_dir=shift_dir))
                key = k
            out.append(f"@HH L X{_hh_signed(n(x))} Y{_hh_signed(n(y))} R0 FMAX M99")
        out.append(f"G00 Z{n(clearance)}")
        return out
    p_word = f" P{dwell_ms}" if dwell_ms > 0 else ""
    rigid = str(opts.get("tap_mode", "rigid")) != "floating"
    tap_code = "G74" if cycle == "tap_left" else "G84"
    if cycle == "peck":
        code, extra, feed = "G83", f" Q{n(q)}", plunge_feed
    elif cycle == "chip_break":
        code, extra, feed = "G73", f" Q{n(q)}", plunge_feed
    elif is_tap:
        if rigid and dialect == "mitsubishi":
            code, extra, feed = tap_code, " ,R1", None
        elif rigid and dialect == "mazak":
            code, extra, feed = tap_code, " H100", None
        else:
            code, extra, feed = tap_code, "", tap_feed
    elif cycle == "ream":
        code, extra, feed = "G85", "", plunge_feed
    elif cycle == "bore":
        code, extra, feed = ("G89", p_word, plunge_feed) if dwell_ms > 0 else ("G86", "", plunge_feed)
    elif cycle == "fine_bore":
        code, extra, feed = "G76", f"{p_word} Q{n(shift)}", plunge_feed
    elif cycle == "counterbore":
        code, extra, feed = "G82", p_word, plunge_feed
    else:
        code, extra, feed = ("G82", p_word, plunge_feed) if dwell_ms > 0 else ("G81", "", plunge_feed)
    # Mitsubishi/Mazak síncrono: F é o passo (mm/volta), não mm/min.
    f_word = f" F{n(pitch, 4)}" if feed is None else f" F{n(feed, 1)}"
    out = []
    active_r: float | None = None
    last_z: float | None = None
    for hole in data["hole_list"]:
        x = float(hole.get("x", 0.0))
        y = float(hole.get("y", 0.0))
        z = float(hole.get("bottom_z", heights.get("bottom", 0.0)))
        r = float(hole.get("r_z", retract))
        if active_r is None or abs(r - active_r) > 1e-6:
            if active_r is not None:
                out.append("G80")
            out.append(f"G00 Z{n(clearance)}")
            out.append(f"G00 X{n(x)} Y{n(y)}")
            if is_tap and rigid and dialect in ("fanuc", "siemens_iso"):
                # Fanuc / Sinumerik ISO: roscamento rígido exige M29 S.. antes do G84/G74.
                out.append(f"M29 S{int(round(float(rpm)))}")
            out.append(f"{ret_plane} {code} X{n(x)} Y{n(y)} Z{n(z)} R{n(r)}{extra}{f_word}")
            active_r, last_z = r, z
        else:
            zw = f" Z{n(z)}" if last_z is None or abs(z - last_z) > 1e-6 else ""
            out.append(f"X{n(x)} Y{n(y)}{zw}")
            last_z = z
    out.append("G80")
    out.append(f"G00 Z{n(clearance)}")
    return out


def _expanded_drill_lines(data: dict[str, Any], *, cycle: str, ret_plane: str, clearance: float,
                          retract: float, heights: dict[str, Any], n: Any, q: float,
                          chip_retract: float, dwell_s: float, plunge_feed: float,
                          dwell_word: str = "P") -> list[str]:
    """Furação sem ciclo fixo (GRBL): mesmos movimentos do ciclo em G00/G01."""
    out = [f"G00 Z{n(clearance)}"]
    f = f" F{n(plunge_feed, 1)}"
    feed_out = cycle in ("ream", "bore")
    for hole in data["hole_list"]:
        x = float(hole.get("x", 0.0))
        y = float(hole.get("y", 0.0))
        z = float(hole.get("bottom_z", heights.get("bottom", 0.0)))
        r = float(hole.get("r_z", retract))
        top = float(hole.get("top_z", r))
        out += [f"G00 X{n(x)} Y{n(y)}", f"G00 Z{n(r)}"]
        if cycle in ("peck", "chip_break") and q > 0:
            cur = min(r, top)
            first = True
            while cur > z + 1e-6:
                nxt = max(z, cur - q)
                if not first:
                    # volta rápido até perto de onde parou (0,5 mm de folga)
                    out.append(f"G00 Z{n(min(r, cur + 0.5))}")
                out.append(f"G01 Z{n(nxt)}{f}")
                first = False
                cur = nxt
                if cur > z + 1e-6:
                    out.append(f"G00 Z{n(r)}" if cycle == "peck" else f"G00 Z{n(min(r, cur + max(0.1, chip_retract)))}")
        else:
            out.append(f"G01 Z{n(z)}{f}")
        if dwell_s > 0:
            out.append(f"G04 {dwell_word}{n(dwell_s, 2)}")
        out.append(f"G01 Z{n(r)}{f}" if feed_out else f"G00 Z{n(r)}")
        if ret_plane == "G98":
            out.append(f"G00 Z{n(clearance)}")
    out.append(f"G00 Z{n(clearance)}")
    return out


_WCS_LINE = __import__("re").compile(r"^G5[4-9](?:\.1 P(\d+))?$")


def _finish_iso(lines: list[str], profile: dict[str, Any] | None, operations: Any = None) -> list[str]:
    """Aplica o dialeto ISO do perfil e as opções do usuário ao programa Fanuc nativo.

    Atua só sobre linhas que o próprio pós emite (formato conhecido).
    """
    import re
    dialect = _profile_dialect(profile)
    opts = _profile_opts(profile)
    out: list[str] = []
    skip_g90_fagor = False
    for ln in lines:
        if dialect == "mazak":
            m = re.match(r"^T(\d+) M06$", ln)
            if m:
                ln = f"T{m.group(1)} T00 M06"
        elif dialect == "okuma":
            m = re.match(r"^G43 H(\d+)$", ln)
            if m:
                ln = f"G56 H{m.group(1)}"
            m = _WCS_LINE.match(ln)
            if m:
                if m.group(1):
                    raise PostError("Okuma: deslocamentos G54.1 Pn não são mapeados; use G54 a G59 (G15 H1 a H6).")
                ln = f"G15 H{int(ln[2]) - 3}"
            ln = ln.replace(" G49 ", " ")
            if ln in ("G91 G28 Z0", "G28 G91 Z0"):
                continue
        elif dialect == "fagor":
            if ln == "%":
                continue
            m = re.match(r"^O(\d+) (\(.*\))$", ln)
            if m:
                out.append(f"%FCAM{m.group(1)}")
                ln = m.group(2)
            if re.match(r"^G43 H\d+$", ln):
                continue
            if ln in ("G91 G28 Z0", "G28 G91 Z0"):
                skip_g90_fagor = True
                continue
            if ln == "G90" and skip_g90_fagor:
                skip_g90_fagor = False
                continue
            ln = ln.replace("G21 ", "G71 ").replace("G20 ", "G70 ").replace(" G49 ", " ")
            ln = re.sub(r"G04 P(\d+)", lambda mm: f"G04 K{_num(int(mm.group(1)) / 1000.0, 3)}", ln)
            if re.search(r"\bG73\b", ln):
                raise PostError("Fagor: G73 é rotação de coordenadas nesta família; o quebra-cavaco é expandido.")
        elif dialect in ("grbl", "linuxcnc", "mach"):
            if ln == "%" and dialect == "grbl":
                continue
            m = re.match(r"^O\d+ (\(.*\))$", ln)
            if m:
                ln = m.group(1)
            if dialect in ("grbl", "linuxcnc"):
                # GRBL/LinuxCNC: P do G04 é em segundos (o Fanuc usa milissegundos).
                ln = re.sub(r"G04 P(\d+)$", lambda mm: f"G04 P{_num(int(mm.group(1)) / 1000.0, 3)}", ln)
            if dialect == "grbl":
                if re.search(r"\bG4[12]\b", ln):
                    raise PostError("GRBL não tem compensação de raio (G41/G42): use compensação "
                                    "'no computador' na operação.")
                m = re.match(r"^T(\d+) M06$", ln)
                if m:
                    out.append(f"(TROCA MANUAL: T{m.group(1)})")
                    ln = "M00"
                elif re.match(r"^G43 H\d+$", ln):
                    continue
                ln = ln.replace(" G49 ", " ")
        elif dialect == "siemens_iso":
            if ln == "%":
                continue
            m = re.match(r"^O\d+ (\(.*\))$", ln)
            if m:
                out.append("G291")
                ln = m.group(1)
        out.append(ln)
    if not opts.get("home_return", True):
        cleaned: list[str] = []
        skip_g90 = False
        for ln in out:
            if ln in ("G91 G28 Z0", "G28 G91 Z0"):
                skip_g90 = True
                continue
            if skip_g90 and ln == "G90":
                skip_g90 = False
                continue
            skip_g90 = False
            cleaned.append(ln)
        out = cleaned
    end_code = str(opts.get("end_code") or "M30").strip() or "M30"
    if end_code != "M30":
        out = [end_code if ln == "M30" else ln for ln in out]
    header = [str(x) for x in (opts.get("header_lines") or []) if str(x).strip()]
    if operations:
        try:
            from .post_header import header_lines as _info_lines
            header = _info_lines(list(operations), opts) + header
        except Exception:
            pass
    if header:
        idx = next((i for i, ln in enumerate(out) if ln.startswith(("G20 ", "G21 "))), None)
        if idx is None:
            # Dialeto sem G20/G21 literal: logo após %, número O e comentários iniciais.
            idx = -1
            for i, ln in enumerate(out):
                if ln == "%" or re.match(r"^O\d+", ln) or ln.startswith(("(", ";")):
                    idx = i
                else:
                    break
        out[idx + 1:idx + 1] = header
    footer = [str(x) for x in (opts.get("footer_lines") or []) if str(x).strip()]
    if footer:
        idx = max((i for i, ln in enumerate(out) if ln == end_code), default=None)
        if idx is not None:
            out[idx:idx] = footer
    if opts.get("line_numbers"):
        step = max(1, int(opts.get("line_step", 10) or 10))
        num = 0
        numbered: list[str] = []
        for ln in out:
            if ln == "%" or re.match(r"^O\d+", ln) or ln == "G291":
                numbered.append(ln)
                continue
            num += step
            numbered.append(f"N{num} {ln}")
        out = numbered
    return out


def _finish_lathe(text: str, profile: dict[str, Any] | None, operations: Any = None) -> str:
    """Traduz o programa de torno Fanuc nativo para o dialeto do perfil."""
    import re
    dialect = _profile_dialect(profile)
    out: list[str] = []
    for ln in text.splitlines():
        if ln.startswith(("G20 ", "G21 ")) and ln.endswith("G99") and dialect in ("okuma", "fagor"):
            ln = ln[:-3] + "G95"          # avanço por rotação
            if dialect == "okuma":
                ln = ln.replace(" G80", "")  # G80 no OSP-L = fim de contorno LAP
        if re.match(r"^G76 ", ln) and dialect in ("okuma", "fagor"):
            name = "Okuma" if dialect == "okuma" else "Fagor"
            raise PostError(f"{name}: o ciclo de rosca G76 (Fanuc) não existe neste comando; "
                            "use o pós Fanuc/Siemens ou programe a rosca no comando.")
        if dialect == "okuma":
            if ln == "G28 U0 W0":
                ln = "(VA AO PONTO DE TROCA DA MAQUINA - CONFIRA)"
            m = re.match(r"^T(\d{2})(\d{2})$", ln)
            if m:  # OSP: T + corretor + ferramenta + raio de ponta
                ln = f"T{m.group(2)}{m.group(1)}{m.group(2)}"
            if _WCS_LINE.match(ln):
                ln = "(ZERO-PECA DEFINIDO NO COMANDO)"
            ln = re.sub(r"^G04 P(\d+)$", lambda mm: f"G04 F{_num(int(mm.group(1)) / 1000.0, 3)}", ln)
        elif dialect == "fagor":
            if ln == "G28 U0 W0":
                continue
            m = re.match(r"^T(\d{2})(\d{2})$", ln)
            if m:
                ln = f"T{int(m.group(1))} D{int(m.group(2))}"
            ln = re.sub(r"^G50 S(\d+)$", r"G192 S\1", ln)
        elif dialect == "siemens_iso":
            # ISO Turning 6FC5398-5BP40: G04 X em segundos (P sem decimais).
            ln = re.sub(r"^G04 P(\d+)$", lambda mm: f"G04 X{_num(int(mm.group(1)) / 1000.0, 3)}", ln)
        out.append(ln)
    return "\n".join(_finish_iso(out, profile, operations)) + "\n"


def _finish_wire(text: str, profile: dict[str, Any] | None, operations: Any = None) -> str:
    """Checa limites da máquina de fio do perfil e aplica as opções do usuário."""
    import re
    max_taper = float((profile or {}).get("max_taper") or 0.0)
    if max_taper > 0:
        for m in re.finditer(r"^G5[12] A(-?[\d.]+)", text, re.M):
            if abs(float(m.group(1))) > max_taper + 1e-9:
                raise PostError(f"Conicidade de {m.group(1)}° acima do limite da máquina ({_num(max_taper)}°).")
    return "\n".join(_finish_iso(text.splitlines(), profile, operations)) + "\n"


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
    if _profile.get("engine") == "heidenhain":
        from . import post_heidenhain
        return post_heidenhain.heidenhain_gcode(
            operation, program_number=program_number, comment=comment, wcs=wcs,
            unit=unit, safe_z=safe_z, strict_links=strict_links,
        )
    if _profile.get("engine") == "freecad":
        from . import post_freecad
        return post_freecad.freecad_gcode(
            operation, program_number=program_number, comment=comment, wcs=wcs,
            unit=unit, safe_z=safe_z, strict_links=strict_links,
        )
    if kind.startswith("lathe_"):
        from .lathe.post import LathePostError, fanuc_lathe_gcode
        try:
            return _finish_lathe(fanuc_lathe_gcode(operation, program_number=program_number, comment=comment,
                                     wcs=wcs, unit=unit, safe_z=safe_z, strict_links=strict_links), _profile, [operation])
        except LathePostError as exc:
            raise PostError(str(exc)) from exc
    if kind.startswith("wire_"):
        from .wire.post import WirePostError, fanuc_wire_gcode
        try:
            return _finish_wire(fanuc_wire_gcode(operation, program_number=program_number, comment=comment,
                                    wcs=wcs, unit=unit, safe_z=safe_z, strict_links=strict_links), _profile, [operation])
        except WirePostError as exc:
            raise PostError(str(exc)) from exc
    if not kind:
        raise PostError("Objeto selecionado não é uma operação CAM.")
    try:
        from .op_state import refresh_status as _refresh_status
        _refresh_status(operation)
    except Exception:
        pass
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
    coolant_on, coolant_off = models.COOLANT_M_CODES.get(coolant, ("M08", "M09"))
    lines: list[str] = ["%"]
    lines.append(f"O{program_number:04d} ({_safe_comment(pf['comment'])})")
    lines.append(f"({_safe_comment(operations.op_type_label(kind))} - FCam)")
    lines.append(f"{pf['unit_code']} G17 G40 G49 G80 G90 G94")
    lines.append(f"({_safe_comment(tool.get('name', 'Ferramenta'))} D{n(tool.get('diameter', 0.0))} {pf['unit']})")
    lines.append(f"G00 Z{n(clearance)}")
    lines.append(f"T{tool_number:02d} M06")
    lines.append(f"G43 H{tool_number:02d}")
    if rpm > 0:
        lines.append(f"S{rpm} {_spindle_code(kind, data, _profile)}")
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
        lines.extend(_drill_cycle_lines(data, params, tool, rpm=rpm, feed_rate=feed_rate,
                                        plunge_feed=plunge_feed, clearance=clearance,
                                        retract=retract, heights=heights, n=n,
                                        profile=_profile))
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
    return "\n".join(_finish_iso(lines, _profile, [operation])) + "\n"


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
    if _profile.get("engine") == "heidenhain":
        from . import post_heidenhain
        return post_heidenhain.write_heidenhain_gcode(
            operation, path, program_number=program_number, comment=comment, wcs=wcs,
            unit=unit, safe_z=safe_z, strict_links=strict_links,
        )
    if _profile.get("engine") == "freecad":
        from . import post_freecad
        return post_freecad.write_freecad_gcode(
            operation, path, program_number=program_number, comment=comment, wcs=wcs,
            unit=unit, safe_z=safe_z, strict_links=strict_links,
        )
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
    try:
        from .op_state import refresh_status as _refresh_status
        _refresh_status(operation)
    except Exception:
        pass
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
    coolant_on, coolant_off = models.COOLANT_M_CODES.get(coolant, ("M08", "M09"))
    prefix = f"{index}. " if index is not None else ""
    lines = [f"({prefix}{_safe_comment(label)} - {_safe_comment(operations.op_type_label(kind))})"]
    lines.append(f"({_safe_comment(tool.get('name', 'Ferramenta'))} D{n(tool.get('diameter', 0.0))} {pf['unit']})")
    lines.append(f"G00 Z{n(clearance)}")
    lines.append(f"T{tool_number:02d} M06")
    lines.append(f"G43 H{tool_number:02d}")
    if rpm > 0:
        lines.append(f"S{rpm} {_spindle_code(kind, data, _profile)}")
    if coolant_on:
        lines.append(coolant_on)
    lines.append(wcs_name)
    compensation = str(params.get("geometry", {}).get("compensation", "off"))
    comp_code = ""
    if kind in ("mill_contour_2d", "mill_chamfer_2d", "mill_slot", "mill_trace", "mill_engrave") and compensation in ("in_control", "wear", "inverse_wear"):
        direction = str(params.get("geometry", {}).get("direction", "climb"))
        comp_code = "G41" if direction == "climb" else "G42"
    if kind == "mill_drill" and isinstance(data.get("hole_list"), list) and data["hole_list"]:
        lines.extend(_drill_cycle_lines(data, params, tool, rpm=rpm, feed_rate=feed_rate,
                                        plunge_feed=plunge_feed, clearance=clearance,
                                        retract=retract, heights=heights, n=n,
                                        profile=_profile))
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
    if len({str(p.get("id")) for p in _profs}) > 1:
        raise PostError(
            "Não é possível misturar operações com pós-processadores diferentes no mesmo programa; "
            "gere programas separados."
        )
    if _profs and _profs[0].get("engine") == "heidenhain":
        from . import post_heidenhain
        return post_heidenhain.heidenhain_program(
            ops, job=job, program_number=program_number, comment=comment, wcs=wcs,
            unit=unit, safe_z=safe_z, strict_links=strict_links,
        )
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
            return _finish_wire(fanuc_wire_program(ops, job=job, program_number=program_number, comment=comment,
                                      wcs=wcs, unit=unit, safe_z=safe_z, strict_links=strict_links), _profs[0], ops)
        except WirePostError as exc:
            raise PostError(str(exc)) from exc
    if all(k.startswith("lathe_") for k in kinds):
        from .lathe.post import LathePostError, fanuc_lathe_program
        try:
            return _finish_lathe(fanuc_lathe_program(ops, job=job, program_number=program_number, comment=comment,
                                       wcs=wcs, unit=unit, safe_z=safe_z, strict_links=strict_links), _profs[0], ops)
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
    return "\n".join(_finish_iso(lines, _profs[0] if _profs else None, ops)) + "\n"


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
    if _profs and _profs[0].get("engine") == "heidenhain":
        from . import post_heidenhain
        return post_heidenhain.write_heidenhain_program(
            ops, path, job=job, program_number=program_number, comment=comment, wcs=wcs,
            unit=unit, safe_z=safe_z, strict_links=strict_links,
        )
    if any(p.get("engine") == "freecad" for p in _profs):
        from . import post_freecad
        return post_freecad.write_freecad_program(
            ops, path, job=job, program_number=program_number, comment=comment, wcs=wcs,
            unit=unit, safe_z=safe_z, strict_links=strict_links,
        )
    text = fanuc_program(operations_list, job=job, program_number=program_number,
                         comment=comment, wcs=wcs, unit=unit, safe_z=safe_z,
                         strict_links=strict_links)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return text
