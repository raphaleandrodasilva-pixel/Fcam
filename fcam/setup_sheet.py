"""Folha de setup em HTML com ferramentas, operações, tempos e vistas."""

from __future__ import annotations

import html
from pathlib import Path
from typing import Any

from . import document as camdoc
from . import models, operations
from .times import estimate_operation_time, estimate_setup_time, format_duration


def _esc(value: Any) -> str:
    return html.escape(str(value if value is not None else ""))


def generate_setup_sheet_html(job: Any, *, view_image: str | None = None) -> str:
    setups = camdoc.job_setups(job)
    tools = camdoc.job_tools(job)
    ops = camdoc.job_operations(job)
    parts: list[str] = [
        "<!DOCTYPE html>",
        "<html lang='pt-BR'><head><meta charset='utf-8'>",
        f"<title>Folha de setup — {_esc(getattr(job, 'Label', 'Trabalho CAM'))}</title>",
        "<style>",
        "body{font-family:Arial,Helvetica,sans-serif;margin:24px;color:#1e293b;background:#f8fafc}",
        "h1{font-size:22px;margin:0 0 4px}h2{font-size:16px;margin:22px 0 8px;color:#0b55a8}",
        "table{border-collapse:collapse;width:100%;background:#fff;margin-bottom:12px}",
        "th,td{border:1px solid #d3dce6;padding:6px 8px;font-size:12px;text-align:left}",
        "th{background:#eef3f8;color:#334155}.muted{color:#64748b;font-size:12px}",
        ".total{font-weight:700;color:#0b6fd6}",
        "</style></head><body>",
        f"<h1>{_esc(getattr(job, 'Label', 'Trabalho CAM'))}</h1>",
        f"<p class='muted'>Folha de setup FCam — {len(setups)} setup(s), {len(tools)} ferramenta(s), {len(ops)} operação(ões)</p>",
    ]
    total_all = 0.0
    for setup in setups:
        est = estimate_setup_time(setup, ops)
        total_all += float(est["seconds"])
        parts.append(
            f"<h2>Setup: {_esc(getattr(setup, 'Label', 'Setup'))} — "
            f"{_esc(getattr(setup, 'OperationType', 'Milling'))} · WCS {_esc(getattr(setup, 'WCSName', 'G54'))} "
            f"— tempo estimado: {_esc(est['text'])}</h2>"
        )
        parts.append(
            f"<p class='muted'>Máquina: {_esc(getattr(setup, 'Machine', '') or '—')} · "
            f"Fixação: {_esc(getattr(setup, 'Fixture', '') or '—')} · "
            f"Zero WCS: ({float(setup.WCSOrigin.x):g}, {float(setup.WCSOrigin.y):g}, {float(setup.WCSOrigin.z):g}) mm</p>"
        )
        setup_ops = [o for o in ops if getattr(o, "Setup", None) is setup]
        setup_tools = [t for t in tools if t in getattr(setup, "ToolsGroup", setup).Group] if getattr(setup, "ToolsGroup", None) is not None else []
        seen = {t.Name for t in setup_tools}
        for o in setup_ops:
            t = getattr(o, "Tool", None)
            if t is not None and t.Name not in seen:
                setup_tools.append(t)
                seen.add(t.Name)
        parts.append("<table><tr><th>T</th><th>Ferramenta</th><th>Tipo</th><th>Ø (mm)</th><th>Corte (mm)</th><th>Canais</th></tr>")
        for t in setup_tools:
            try:
                data = t.Proxy.get_tool_data(t)
            except Exception:
                data = {}
            parts.append(
                "<tr><td>T{:02d}</td><td>{}</td><td>{}</td><td>{:g}</td><td>{:g}</td><td>{}</td></tr>".format(
                    int(getattr(t, "Number", data.get("number", 0)) or 0),
                    _esc(getattr(t, "ToolName", data.get("name", ""))),
                    _esc(models.tool_type_label(data) if data else getattr(t, "ToolType", "")),
                    float(data.get("diameter", getattr(t, "Diameter", 0.0)) or 0.0),
                    float(data.get("flute_length", getattr(t, "FluteLength", 0.0)) or 0.0),
                    int(data.get("flutes", getattr(t, "Flutes", 0)) or 0),
                )
            )
        parts.append("</table>")
        parts.append("<table><tr><th>Operação</th><th>Tipo</th><th>Ferramenta</th><th>Estado</th><th>Tempo estimado</th></tr>")
        for o in setup_ops:
            est_op = estimate_operation_time(o)
            tool_label = getattr(getattr(o, "Tool", None), "Label", "—")
            state = str(getattr(o, "Status", "")) + (" (suprimida)" if getattr(o, "Suppressed", False) else "")
            parts.append(
                f"<tr><td>{_esc(getattr(o, 'Label', ''))}</td>"
                f"<td>{_esc(operations.op_type_label(getattr(o, 'Kind', '')))}</td>"
                f"<td>{_esc(tool_label)}</td><td>{_esc(state)}</td>"
                f"<td>{_esc(format_duration(est_op['seconds']))}</td></tr>"
            )
        parts.append("</table>")
    parts.append(f"<p class='total'>Tempo total estimado do trabalho: {_esc(format_duration(total_all))}</p>")
    parts.append("<h2>Vistas</h2>")
    if view_image:
        parts.append(f"<p><img src='{_esc(Path(view_image).name)}' alt='Vista do setup' style='max-width:100%;border:1px solid #d3dce6'></p>")
        parts.append(f"<p class='muted'>Imagem da vista: {_esc(Path(view_image).name)}</p>")
    else:
        parts.append(
            "<p class='muted'>Sem captura de vista embutida nesta geração (o ambiente sem GL não fornece imagem do viewport). "
            "Use a árvore/visualização do FreeCAD para as vistas dos setups.</p>"
        )
    parts.append("</body></html>")
    return "\n".join(parts) + "\n"


def write_setup_sheet(job: Any, path: str | Path, *, view_image: str | None = None) -> str:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = generate_setup_sheet_html(job, view_image=view_image)
    path.write_text(text, encoding="utf-8")
    return text
