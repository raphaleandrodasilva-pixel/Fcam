"""Cabeçalho informativo do programa: lista de ferramentas e tempos de usinagem.

Gera textos de comentário (sem delimitadores) a partir das operações; cada pós
envolve no formato do comando. Tudo configurável por perfil de pós
(``post_profiles.OPTION_DEFAULTS``):

- header_tools: liga/desliga a lista de ferramentas;
- header_tool_fields: campos e ordem (number, name, type, diameter, corner_radius,
  length, flutes, offsets);
- header_times: liga/desliga os tempos;
- header_time_mode: "total" ou "per_operation" (cada operação + total);
- header_comment_style: "paren" → (TEXTO) | "semicolon" → ; TEXTO;
- header_uppercase: comentários em maiúsculas (comandos antigos);
- header_comment_max: limite de caracteres por comentário (0 = sem limite).
"""

from __future__ import annotations

import unicodedata
from typing import Any

TOOL_FIELDS = {
    "number": "Número (T)",
    "name": "Nome",
    "type": "Tipo",
    "diameter": "Diâmetro",
    "corner_radius": "Raio de canto",
    "length": "Comprimento total",
    "flutes": "Nº de cortes",
    "offsets": "Corretores H/D",
}
DEFAULT_TOOL_FIELDS = ["number", "diameter", "corner_radius", "type", "name"]
TIME_MODES = {"total": "Só o total", "per_operation": "Por operação + total"}
COMMENT_STYLES = {"paren": "(comentário)", "semicolon": "; comentário"}


def _num(v: Any) -> str:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return "0"
    s = f"{x:.3f}".rstrip("0").rstrip(".")
    return s if s not in ("-0", "") else "0"


def _ascii(text: str) -> str:
    """Comandos CNC costumam rejeitar acentos/parênteses dentro de comentários."""
    t = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode("ascii")
    return t.replace("(", "[").replace(")", "]").replace(";", ",")


def format_duration(seconds: float) -> str:
    s = max(0, int(round(float(seconds or 0.0))))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}h{m:02d}m{sec:02d}s" if h else f"{m}m{sec:02d}s"


def _tool_data(op: Any) -> dict[str, Any]:
    tool_obj = getattr(op, "Tool", None)
    try:
        return dict(tool_obj.Proxy.get_tool_data(tool_obj)) if tool_obj is not None else {}
    except Exception:
        return {}


def _tool_text(tool: dict[str, Any], fields: list[str]) -> str:
    parts: list[str] = []
    for f in fields:
        if f == "number":
            parts.append(f"T{int(tool.get('number', 0) or 0)}")
        elif f == "name" and tool.get("name"):
            parts.append(str(tool["name"]))
        elif f == "type":
            try:
                from .models import tool_type_label
                parts.append(tool_type_label(tool))
            except Exception:
                parts.append(str(tool.get("type", "")))
        elif f == "diameter":
            parts.append(f"D{_num(tool.get('diameter', 0.0))}")
        elif f == "corner_radius" and float(tool.get("corner_radius", 0.0) or 0.0) > 0.0:
            parts.append(f"R{_num(tool.get('corner_radius'))}")
        elif f == "length" and float(tool.get("overall_length", 0.0) or 0.0) > 0.0:
            parts.append(f"L{_num(tool.get('overall_length'))}")
        elif f == "flutes" and int(tool.get("flutes", 0) or 0) > 0:
            parts.append(f"Z{int(tool['flutes'])}")
        elif f == "offsets":
            n = int(tool.get("offset_number", 0) or 0) or int(tool.get("number", 0) or 0)
            parts.append(f"H{n} D{n}")
    return " ".join(p for p in parts if p)


def header_comments(operations: list[Any], options: dict[str, Any]) -> list[str]:
    """Textos (sem delimitadores) do bloco de ferramentas/tempos."""
    ops = [o for o in (operations or []) if o is not None and not getattr(o, "Suppressed", False)]
    if not ops:
        return []
    out: list[str] = []
    if options.get("header_tools", True):
        fields = [f for f in (options.get("header_tool_fields") or DEFAULT_TOOL_FIELDS) if f in TOOL_FIELDS]
        seen: set[Any] = set()
        tools: list[dict[str, Any]] = []
        for op in ops:
            t = _tool_data(op)
            if not t:
                continue
            key = (t.get("number"), t.get("id") or t.get("name"))
            if key in seen:
                continue
            seen.add(key)
            tools.append(t)
        if tools:
            out.append("FERRAMENTAS")
            out.extend(_tool_text(t, fields) for t in sorted(tools, key=lambda t: int(t.get("number", 0) or 0)))
    if options.get("header_times", True):
        try:
            from .times import estimate_operation_time
        except Exception:
            estimate_operation_time = None  # type: ignore
        if estimate_operation_time is not None:
            total = 0.0
            per_op: list[str] = []
            for op in ops:
                try:
                    secs = float(estimate_operation_time(op).get("seconds", 0.0) or 0.0)
                except Exception:
                    secs = 0.0
                total += secs
                t = _tool_data(op)
                per_op.append(f"{getattr(op, 'Label', 'Op')} T{int(t.get('number', 0) or 0)} {format_duration(secs)}")
            if options.get("header_time_mode", "per_operation") == "per_operation":
                out.append("TEMPOS ESTIMADOS")
                out.extend(per_op)
            out.append(f"TEMPO TOTAL ESTIMADO {format_duration(total)}")
    return out


def wrap_comment(text: str, options: dict[str, Any]) -> str:
    t = _ascii(text)
    if options.get("header_uppercase", False):
        t = t.upper()
    limit = int(options.get("header_comment_max", 0) or 0)
    if limit > 0:
        t = t[:limit]
    if str(options.get("header_comment_style", "paren")) == "semicolon":
        return f"; {t}"
    return f"({t})"


def header_lines(operations: list[Any], options: dict[str, Any]) -> list[str]:
    return [wrap_comment(t, options) for t in header_comments(operations, options)]
