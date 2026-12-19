"""Pós-processador Heidenhain Klartext (TNC 640/620) nativo do Fcam.

Estratégia: a seção de cada operação é gerada pelo pós nativo (mesmas
validações de status, ligações, emissão e WCS) e depois traduzida bloco a
bloco do formato ISO interno para Klartext:

  G00/G01      -> L X.. Y.. Z.. R0 FMAX / F..
  G02/G03 G17  -> CC X.. Y.. + C X.. Y.. DR-/DR+ ; hélice -> CC + CP IPA.. IZ.. DR±
  G02/G03 G18/G19 -> segmentos L dentro de 0,005 mm
  G41/G42/G40  -> RL/RR/R0 no próximo bloco L/C
  T.. M06      -> TOOL CALL n Z S..
  G04 P..      -> CYCL DEF 9.0/9.1 (temporização)
  furação      -> CYCL DEF 200/201/202/203/207 + L .. M99 (gerado em post.py)

Referência: HEIDENHAIN TNC 640 Klartext User's Manual 892903 (01/2021).
Os parâmetros Q dos ciclos 201/202/203/207 seguem o manual de ciclos; confira
no simulador da máquina antes do primeiro uso.
"""

from __future__ import annotations

import math
import re
from typing import Any

from . import post as _post
from . import post_profiles as _pp
from .post import PostError, _num, _resolve_post_fields

_WORD = re.compile(r"([A-Z])(-?\d+(?:\.\d+)?)")


def _fmt(value: float) -> str:
    text = _num(value)
    return text if text.startswith("-") else "+" + text


def _words(line: str) -> dict[str, float]:
    return {k: float(v) for k, v in _WORD.findall(line)}


def _safe_text(text: str) -> str:
    import unicodedata
    plain = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^A-Za-z0-9_ .,:/+\-]", "", plain).strip()


def _program_name(text: str, number: int) -> str:
    name = re.sub(r"[^A-Za-z0-9_]", "_", str(text or "").strip())[:24].strip("_")
    return name or f"FCAM{int(number):04d}"


class _Translator:
    """Converte as linhas ISO internas do Fcam em blocos Klartext."""

    def __init__(self, tol: float = 0.005) -> None:
        self.blocks: list[str] = []
        self.x: float | None = None
        self.y: float | None = None
        self.z: float | None = None
        self.radius = "R0"          # compensação ativa
        self.pending_r: str | None = None
        self.pending_m: list[str] = []
        self.plane = "G17"
        self.tol = tol
        self.last_cc = ""

    # ------------------------------------------------------------ saída
    def _emit(self, text: str) -> None:
        self.blocks.append(text)

    def _center(self, cx: float, cy: float) -> None:
        cc = f"CC X{_fmt(cx)} Y{_fmt(cy)}"
        if cc != self.last_cc:
            self._emit(cc)
            self.last_cc = cc

    def _attach_back(self, mcode: str) -> None:
        """M5/M9 vão no último bloco L, se houver; senão viram bloco próprio."""
        for i in range(len(self.blocks) - 1, -1, -1):
            blk = self.blocks[i]
            if blk.startswith("@"):
                continue
            if blk.startswith("L ") and " M99" not in blk:
                self.blocks[i] = blk + f" {mcode}"
                return
            break
        z = self.z if self.z is not None else 0.0
        self._emit(f"L Z{_fmt(z)} R0 FMAX {mcode}")

    def _linear(self, x: float | None, y: float | None, z: float | None, feed: str,
                rapid_r0: bool = False) -> None:
        parts = []
        if x is not None and (self.x is None or abs(x - self.x) > 1e-9):
            parts.append(f"X{_fmt(x)}")
        if y is not None and (self.y is None or abs(y - self.y) > 1e-9):
            parts.append(f"Y{_fmt(y)}")
        if z is not None and (self.z is None or abs(z - self.z) > 1e-9):
            parts.append(f"Z{_fmt(z)}")
        if not parts and not self.pending_m and self.pending_r is None:
            return
        if not parts:
            # Bloco sem movimento só para levar M/compensação: repete Z.
            parts.append(f"Z{_fmt(self.z if self.z is not None else 0.0)}")
        r_word = ""
        if self.pending_r is not None:
            r_word = f" {self.pending_r}"
            self.radius = self.pending_r
            self.pending_r = None
        elif rapid_r0 and self.radius == "R0":
            r_word = " R0"
        m_word = "".join(f" {m}" for m in self.pending_m)
        self.pending_m = []
        self._emit(f"L {' '.join(parts)}{r_word} {feed}{m_word}")
        if x is not None:
            self.x = x
        if y is not None:
            self.y = y
        if z is not None:
            self.z = z

    def _arc(self, words: dict[str, float], cw: bool, plane: str, feed: str) -> None:
        if self.x is None or self.y is None or self.z is None:
            raise PostError("Heidenhain: arco sem posição inicial conhecida.")
        sx, sy, sz = self.x, self.y, self.z
        ex = words.get("X", sx)
        ey = words.get("Y", sy)
        ez = words.get("Z", sz)
        if plane == "G17" and abs(ez - sz) <= 1e-9:
            cx = sx + words.get("I", 0.0)
            cy = sy + words.get("J", 0.0)
            self._center(cx, cy)
            r_word = ""
            if self.pending_r is not None:
                r_word = f" {self.pending_r}"
                self.radius = self.pending_r
                self.pending_r = None
            m_word = "".join(f" {m}" for m in self.pending_m)
            self.pending_m = []
            self._emit(f"C X{_fmt(ex)} Y{_fmt(ey)} DR{'-' if cw else '+'}{r_word} {feed}{m_word}".rstrip())
            self.x, self.y = ex, ey
            return
        if plane == "G17":
            # Hélice: CC + CP com ângulo polar incremental (IPA) e Z incremental (IZ).
            cx = sx + words.get("I", 0.0)
            cy = sy + words.get("J", 0.0)
            t0 = math.atan2(sy - cy, sx - cx)
            t1 = math.atan2(ey - cy, ex - cx)
            sweep = math.degrees(t1 - t0)
            if cw:
                while sweep >= -1e-9:
                    sweep -= 360.0
            else:
                while sweep <= 1e-9:
                    sweep += 360.0
            self._center(cx, cy)
            r_word = ""
            if self.pending_r is not None:
                r_word = f" {self.pending_r}"
                self.radius = self.pending_r
                self.pending_r = None
            m_word = "".join(f" {m}" for m in self.pending_m)
            self.pending_m = []
            self._emit(f"CP IPA{_fmt(sweep)} IZ{_fmt(ez - sz)} DR{'-' if cw else '+'}{r_word} {feed}{m_word}".rstrip())
            self.x, self.y, self.z = ex, ey, ez
            return
        # Arco em G18/G19: segmentos lineares dentro da tolerância.
        if plane == "G18":
            a0, b0, a1, b1 = sz, sx, ez, ex
            ca, cb = sz + words.get("K", 0.0), sx + words.get("I", 0.0)
        elif plane == "G19":
            a0, b0, a1, b1 = sy, sz, ey, ez
            ca, cb = sy + words.get("J", 0.0), sz + words.get("K", 0.0)
        else:
            a0, b0, a1, b1 = sx, sy, ex, ey
            ca, cb = sx + words.get("I", 0.0), sy + words.get("J", 0.0)
        r = math.hypot(a0 - ca, b0 - cb)
        t0 = math.atan2(b0 - cb, a0 - ca)
        t1 = math.atan2(b1 - cb, a1 - ca)
        ccw = not cw
        if plane == "G18":
            # Em G18 (ZX visto de +Y) o sentido G02/G03 é invertido no par (Z, X).
            ccw = cw
        sweep = t1 - t0
        if ccw and sweep <= 1e-12:
            sweep += 2.0 * math.pi
        if not ccw and sweep >= -1e-12:
            sweep -= 2.0 * math.pi
        if r <= 1e-9:
            steps = 1
        else:
            dtheta = 2.0 * math.acos(max(-1.0, min(1.0, 1.0 - self.tol / r)))
            steps = max(2, int(math.ceil(abs(sweep) / max(dtheta, 1e-3))))
        for k in range(1, steps + 1):
            f = k / steps
            t = t0 + sweep * f
            pa, pb = ca + r * math.cos(t), cb + r * math.sin(t)
            if plane == "G18":
                nz, nx, ny = pa, pb, sy + (ey - sy) * f
            elif plane == "G19":
                ny, nz, nx = pa, pb, sx + (ex - sx) * f
            else:
                nx, ny, nz = pa, pb, sz + (ez - sz) * f
            if k == steps:
                nx, ny, nz = ex, ey, ez
            self._linear(nx, ny, nz, feed)

    # ------------------------------------------------------------ entrada
    def feed(self, lines: list[str], rpm_hint: dict[str, int]) -> None:
        i = 0
        while i < len(lines):
            ln = lines[i].strip()
            i += 1
            if not ln:
                continue
            if ln.startswith("@HHC "):
                self._emit("@" + ln[5:])        # continuação de CYCL DEF (sem número)
                continue
            if ln.startswith("@HH "):
                body = ln[4:]
                if body.startswith("L "):
                    w = _words(body.replace("+", ""))
                    self.x, self.y = w.get("X", self.x), w.get("Y", self.y)
                    if " M99" in body:
                        self.z = None   # o ciclo termina na distância de segurança
                self._emit(body)
                continue
            if ln.startswith("("):
                self._emit("; " + _safe_text(ln.strip("()")))
                continue
            m = re.match(r"^T(\d+) M06$", ln)
            if m:
                tn = int(m.group(1))
                rpm = rpm_hint.get(str(i), 0)
                self._emit(f"TOOL CALL {tn} Z" + (f" S{rpm}" if rpm > 0 else ""))
                continue
            if re.match(r"^G4[34] H\d+$", ln) or ln in ("G80", "G17"):
                if ln == "G17":
                    self.plane = "G17"
                continue
            m = re.match(r"^S(\d+) M0([34])$", ln)
            if m:
                self.pending_m.append(f"M{m.group(2)}")
                continue
            if ln in ("M07", "M08", "M7", "M8"):
                self.pending_m.append("M" + ln.lstrip("M0"))
                continue
            if ln in ("M09", "M05", "M9", "M5"):
                self._attach_back("M" + ln.lstrip("M0"))
                continue
            if _post._WCS_LINE.match(ln):
                self._emit(f"; ORIGEM {ln}: ative o preset correspondente na tabela de presets")
                continue
            m = re.match(r"^(G4[12]) D\d+$", ln)
            if m:
                self.pending_r = "RL" if m.group(1) == "G41" else "RR"
                continue
            if ln == "G40":
                self.pending_r = "R0"
                continue
            m = re.match(r"^G04 P(\d+)$", ln)
            if m:
                sec = int(m.group(1)) / 1000.0
                self._emit("CYCL DEF 9.0 DWELL TIME")
                self._emit(f"CYCL DEF 9.1 DWELL {_num(sec, 2)}")
                continue
            plane = None
            m = re.match(r"^(G1[789]) (G0[23] .*)$", ln)
            if m:
                plane = m.group(1)
                self.plane = plane
                ln = m.group(2)
            w = _words(ln)
            code = ln.split(" ", 1)[0]
            if code == "G00":
                self._linear(w.get("X"), w.get("Y"), w.get("Z"), "FMAX", rapid_r0=True)
                continue
            if code == "G01":
                f = w.get("F")
                self._linear(w.get("X"), w.get("Y"), w.get("Z"), f"F{_num(f, 0)}" if f else "F")
                continue
            if code in ("G02", "G03"):
                f = w.get("F")
                self._arc(w, code == "G02", plane or self.plane, f"F{_num(f, 0)}" if f else "")
                continue
            raise PostError(f"Heidenhain: bloco não suportado na tradução: {ln!r}")
        if self.pending_r == "R0":
            self.pending_r = None


def _rpm_hints(lines: list[str]) -> dict[str, int]:
    """Rotação de cada troca (linha S.. M03 logo depois do T.. M06)."""
    hints: dict[str, int] = {}
    for idx, ln in enumerate(lines):
        if re.match(r"^T\d+ M06$", ln.strip()):
            for nxt in lines[idx + 1: idx + 5]:
                m = re.match(r"^S(\d+) M0[34]$", nxt.strip())
                if m:
                    hints[str(idx + 1)] = int(m.group(1))
                    break
    return hints


def _blk_form(setup: Any, factor: float) -> list[str]:
    try:
        from . import toolpath as tpv
        ctx = tpv.stock_context_for_setup(setup)
        x0, x1, y0, y1 = tpv._stock_xy_bounds_wcs(setup, ctx)
        z0, z1 = float(ctx["stock_bottom"]), float(ctx["stock_top"])
    except Exception:
        return []
    f = factor
    return [f"BLK FORM 0.1 Z X{_fmt(x0 * f)} Y{_fmt(y0 * f)} Z{_fmt(z0 * f)}",
            f"BLK FORM 0.2 X{_fmt(x1 * f)} Y{_fmt(y1 * f)} Z{_fmt(z1 * f)}"]


def _check_ops(ops: list[Any]) -> None:
    for operation in ops:
        kind = str(getattr(operation, "Kind", "") or "")
        if not kind.startswith("mill_"):
            raise PostError("O pós Heidenhain Klartext só gera operações de fresamento.")


def _assemble(ops: list[Any], *, name: str, setup0: Any, pf: dict[str, Any],
              sections: list[list[str]], profile: dict[str, Any]) -> str:
    unit_word = "INCH" if pf["unit"] == "in" else "MM"
    tr = _Translator(tol=0.005 * float(pf["factor"]) if pf["unit"] == "in" else 0.005)
    for section in sections:
        tr.feed(section, _rpm_hints(section))
    opts = _pp.profile_options(profile)
    body = list(_blk_form(setup0, pf["factor"]))
    body.append(f"; {_safe_text(pf['comment'])} - FCam")
    try:
        from .post_header import header_comments
        # Klartext: comentário é bloco "; texto" (sem parênteses).
        body.extend("; " + _safe_text(t) for t in header_comments(ops, opts))
    except Exception:
        pass
    body.extend(str(x) for x in (opts.get("header_lines") or []) if str(x).strip())
    body.extend(tr.blocks)
    body.extend(str(x) for x in (opts.get("footer_lines") or []) if str(x).strip())
    clear = tr.z if tr.z is not None else 0.0
    end_code = str(opts.get("end_code") or "M30").strip() or "M30"
    body.append(f"L Z{_fmt(clear)} R0 FMAX {end_code}")
    out = [f"0 BEGIN PGM {name} {unit_word}"]
    n = 0
    for blk in body:
        if blk.startswith("@"):
            out.append(blk[1:])
            continue
        n += 1
        out.append(f"{n} {blk}")
    out.append(f"{n + 1} END PGM {name} {unit_word}")
    return "\n".join(out) + "\n"


def heidenhain_gcode(operation: Any, *, program_number: int | None = None,
                     comment: str | None = None, wcs: str | None = None,
                     unit: str | None = None, safe_z: float | None = None,
                     strict_links: bool = False, name: str | None = None) -> str:
    if getattr(operation, "Suppressed", False):
        raise PostError("A operação está suprimida; reative-a antes de gerar o programa.")
    _check_ops([operation])
    setup = getattr(operation, "Setup", None)
    profile = _pp.profile_for_setup(setup)
    pf = _resolve_post_fields(setup, operation, program_number=program_number, comment=comment,
                              wcs=wcs, unit=unit, safe_z=safe_z,
                              default_label=str(getattr(operation, "Label", "Fcam")))
    section = _post._operation_section(operation, None, program_number=pf["program_number"],
                                       comment=pf["comment"], wcs=wcs, unit=pf["unit"],
                                       safe_z=safe_z, strict_links=strict_links)
    pname = name or _program_name(pf["comment"], pf["program_number"])
    return _assemble([operation], name=pname, setup0=setup, pf=pf, sections=[section], profile=profile)


def heidenhain_program(operations_list: Any, *, job: Any | None = None,
                       program_number: int | None = None, comment: str | None = None,
                       wcs: str | None = None, unit: str | None = None,
                       safe_z: float | None = None, strict_links: bool = False,
                       name: str | None = None) -> str:
    ops = [o for o in (operations_list or []) if not getattr(o, "Suppressed", False)]
    if not ops:
        raise PostError("Nenhuma operação ativa selecionada para pós-processar (suprimidas são ignoradas).")
    _check_ops(ops)
    setup0 = getattr(ops[0], "Setup", None) or getattr(job, "ActiveSetup", None)
    profile = _pp.profile_for_setup(setup0)
    label = str(getattr(job, "Label", "") or "Programa Fcam")
    pf = _resolve_post_fields(setup0, ops[0], program_number=program_number, comment=comment,
                              wcs=wcs, unit=unit, safe_z=safe_z, default_label=label)
    sections = []
    for idx, operation in enumerate(ops, start=1):
        sections.append(_post._operation_section(
            operation, idx, program_number=pf["program_number"], comment=pf["comment"],
            wcs=wcs, unit=pf["unit"], safe_z=safe_z, strict_links=strict_links))
    pname = name or _program_name(pf["comment"], pf["program_number"])
    return _assemble(ops, name=pname, setup0=setup0, pf=pf, sections=sections, profile=profile)


def _name_from_path(path: str) -> str:
    import os
    return _program_name(os.path.splitext(os.path.basename(str(path)))[0], 1)


def write_heidenhain_gcode(operation: Any, path: str, **kwargs: Any) -> str:
    text = heidenhain_gcode(operation, name=_name_from_path(path), **kwargs)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return text


def write_heidenhain_program(operations_list: Any, path: str, **kwargs: Any) -> str:
    text = heidenhain_program(operations_list, name=_name_from_path(path), **kwargs)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return text
