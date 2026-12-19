"""Validador central de trajetórias.

Toda operação passa por aqui depois de gerada e antes de ser gravada como
válida. Cada problema vira um item com código, severidade, posição (índice do
movimento e XYZ) e mensagem — é o que a interface mostra.

Erros (``error``) impedem a operação de ficar "Gerada"; avisos (``warning``)
ficam registrados no resultado.
"""

from __future__ import annotations

import math
from typing import Any

from .. import tolerances as tol

CUT_TYPES = ("cut", "plunge", "ramp", "lead_in", "lead_out", "link", "tap")

# Códigos (estáveis: testes e interface dependem deles).
E_EMPTY = "E_EMPTY"            # nenhum movimento
E_NAN = "E_NAN"                # coordenada NaN/infinita
E_ARC = "E_ARC"                # arco com raio inconsistente (G2/G3 inválido)
E_RAPID_LOW = "E_RAPID_LOW"    # rápido horizontal dentro da zona de corte
E_FEED = "E_FEED"              # avanço/RPM zero com movimentos de corte
W_BELOW_STOCK = "W_BELOW_STOCK"  # corte muito abaixo do fundo do bruto
W_ABOVE_CLEARANCE = "W_ABOVE_CLEARANCE"  # corte acima do plano de segurança

MESSAGES = {
    E_EMPTY: "A trajetória não tem movimentos.",
    E_NAN: "Coordenada inválida (NaN/infinita) no movimento {move}.",
    E_ARC: "Arco G2/G3 inválido no movimento {move}: raio no início {r0:.4f} mm e no fim {r1:.4f} mm.",
    E_RAPID_LOW: ("Movimento rápido em Z {z:.3f} dentro da zona de corte (topo {top:.3f}) "
                  "no movimento {move}: risco de colisão."),
    E_FEED: "{what} é zero, mas a operação tem movimentos de corte.",
    W_BELOW_STOCK: ("Corte {depth:.2f} mm abaixo do fundo do bruto (Z {z:.3f}) no movimento {move}: "
                    "confira mesa e fixação."),
    W_ABOVE_CLEARANCE: "Movimento de corte acima do plano de segurança (Z {z:.3f}) no movimento {move}.",
}


def _issue(code: str, severity: str, move: int | None = None,
           xyz: tuple[float, float, float] | None = None, **fmt: Any) -> dict[str, Any]:
    data = dict(fmt)
    if move is not None:
        data.setdefault("move", move + 1)
    try:
        msg = MESSAGES[code].format(**data)
    except (KeyError, IndexError, ValueError):
        msg = MESSAGES.get(code, code)
    out: dict[str, Any] = {"code": code, "severity": severity, "message": msg}
    if move is not None:
        out["move"] = int(move)
    if xyz is not None:
        out["xyz"] = [round(float(v), 4) for v in xyz]
    return out


def _finite(*vals: Any) -> bool:
    try:
        return all(math.isfinite(float(v)) for v in vals)
    except (TypeError, ValueError):
        return False


def validate_moves(moves: list[dict[str, Any]], *, family: str = "milling",
                   heights: dict[str, float] | None = None,
                   stock_bottom: float | None = None,
                   feed_rate: float | None = None, rpm: float | None = None,
                   max_issues_per_code: int = 5) -> dict[str, Any]:
    """Confere a lista de movimentos; devolve o relatório de validação."""
    issues: list[dict[str, Any]] = []
    counts: dict[str, int] = {}

    def add(item: dict[str, Any]) -> None:
        code = item["code"]
        counts[code] = counts.get(code, 0) + 1
        if counts[code] <= max_issues_per_code:
            issues.append(item)

    checked = [E_EMPTY, E_NAN]
    if not moves:
        add(_issue(E_EMPTY, "error"))
        return _report(issues, counts, checked)
    milling = family == "milling"
    top = clearance = None
    if milling and heights:
        top = float(heights.get("top", 0.0))
        clearance = float(heights.get("clearance", 0.0))
        checked += [E_RAPID_LOW, W_ABOVE_CLEARANCE]
    if milling:
        checked.append(E_ARC)
    if milling and stock_bottom is not None:
        checked.append(W_BELOW_STOCK)
    prev: tuple[float, float, float] | None = None
    has_cut = False
    for idx, mv in enumerate(moves):
        x, y, z = mv.get("x", 0.0), mv.get("y", 0.0), mv.get("z", 0.0)
        if not _finite(x, y, z) or not _finite(mv.get("i", 0.0), mv.get("j", 0.0)):
            add(_issue(E_NAN, "error", idx))
            prev = None
            continue
        x, y, z = float(x), float(y), float(z)
        mtype = str(mv.get("type", ""))
        if mtype in CUT_TYPES and mtype != "link":
            has_cut = True
        if milling and prev is not None:
            if mv.get("arc") and ("i" in mv or "j" in mv):
                cx = prev[0] + float(mv.get("i", 0.0))
                cy = prev[1] + float(mv.get("j", 0.0))
                r0 = math.hypot(prev[0] - cx, prev[1] - cy)
                r1 = math.hypot(x - cx, y - cy)
                if abs(r0 - r1) > tol.ARC_RADIUS:
                    add(_issue(E_ARC, "error", idx, (x, y, z), r0=r0, r1=r1))
            if top is not None and mtype == "rapid" and not mv.get("verified_link"):
                horizontal = math.hypot(x - prev[0], y - prev[1]) > tol.LINEAR
                if horizontal and min(z, prev[2]) < top - tol.LINEAR:
                    add(_issue(E_RAPID_LOW, "error", idx, (x, y, z), z=min(z, prev[2]), top=top))
        if milling and mtype in CUT_TYPES:
            if clearance is not None and z > clearance + tol.LINEAR and mtype != "link":
                add(_issue(W_ABOVE_CLEARANCE, "warning", idx, (x, y, z), z=z))
            if stock_bottom is not None and z < stock_bottom - tol.BELOW_STOCK_WARN:
                add(_issue(W_BELOW_STOCK, "warning", idx, (x, y, z), z=z, depth=stock_bottom - z))
        prev = (x, y, z)
    if milling and has_cut:
        checked.append(E_FEED)
        if feed_rate is not None and feed_rate <= 0.0:
            add(_issue(E_FEED, "error", what="O avanço de corte"))
        if rpm is not None and rpm <= 0.0:
            add(_issue(E_FEED, "error", what="A rotação (RPM)"))
    return _report(issues, counts, checked)


def _report(issues: list[dict[str, Any]], counts: dict[str, int], checked: list[str]) -> dict[str, Any]:
    errors = [i for i in issues if i["severity"] == "error"]
    warnings = [i for i in issues if i["severity"] == "warning"]
    return {"ok": not errors, "errors": errors, "warnings": warnings,
            "counts": counts, "checked": checked}


def validate_operation_result(operation: Any, result: dict[str, Any],
                              params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Valida o resultado de uma operação com o contexto dela (alturas, bruto, corte)."""
    from .. import operation_params as op
    from .geometry import stock_context_for_setup

    kind = str(getattr(operation, "Kind", "") or result.get("kind", ""))
    family = "lathe" if kind.startswith("lathe_") else "wire" if kind.startswith("wire_") else "milling"
    heights = stock_bottom = feed = rpm = None
    if family == "milling":
        try:
            setup = getattr(operation, "Setup", None)
            ctx = stock_context_for_setup(setup)
            p = params if params is not None else op.merge_parameters(operation.Proxy.get_parameters(operation))
            heights = op.resolved_heights(p, ctx, setup)
            stock_bottom = float(ctx.get("stock_bottom")) if ctx.get("stock_bottom") is not None else None
            tool_obj = getattr(operation, "Tool", None)
            tool = tool_obj.Proxy.get_tool_data(tool_obj) if tool_obj is not None else {}
            rpm = float(op.effective_rpm(p, tool))
            feed = float(op.effective_feed_rate(p, tool))
        except Exception:
            pass
    return validate_moves(list(result.get("moves") or []), family=family, heights=heights,
                          stock_bottom=stock_bottom, feed_rate=feed, rpm=rpm)


def summary_text(report: dict[str, Any]) -> str:
    """Resumo curto para a barra de status/árvore."""
    ne, nw = len(report.get("errors", [])), len(report.get("warnings", []))
    if ne:
        return f"{ne} erro(s) de validação: " + report["errors"][0]["message"]
    if nw:
        return f"{nw} aviso(s) de validação"
    return "Trajetória validada"
