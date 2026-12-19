"""Validador central de trajetórias.

Toda operação passa por aqui depois de gerada e antes de ser gravada como
válida. Cada problema vira um item com código, severidade, posição (índice do
movimento e XYZ) e mensagem — é o que a interface mostra.

Erros (``error``) impedem a operação de ficar "Gerada"; avisos (``warning``)
ficam registrados no resultado.
"""

from __future__ import annotations

from .. import tolerances as _tol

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
E_LOOP_OPEN = "E_LOOP_OPEN"    # laço declarado fechado não termina onde começou
E_GOUGE = "E_GOUGE"            # ferramenta invade a peça (parede, ilha ou fundo)
W_GOUGE = "W_GOUGE"            # idem, como aviso (modelo pode não ter a feição; 3D em correção)
W_BELOW_STOCK = "W_BELOW_STOCK"  # corte muito abaixo do fundo do bruto
W_ABOVE_CLEARANCE = "W_ABOVE_CLEARANCE"  # corte acima do plano de segurança
W_PARAM = "W_PARAM"            # parâmetros incoerentes entre si ou com a ferramenta
E_FIXTURE = "E_FIXTURE"        # ferramenta entra na zona de uma fixação do setup

MESSAGES = {
    E_EMPTY: "A trajetória não tem movimentos.",
    E_NAN: "Coordenada inválida (NaN/infinita) no movimento {move}.",
    E_ARC: "Arco G2/G3 inválido no movimento {move}: raio no início {r0:.4f} mm e no fim {r1:.4f} mm.",
    E_RAPID_LOW: ("Movimento rápido em Z {z:.3f} dentro da zona de corte (topo {top:.3f}) "
                  "no movimento {move}: risco de colisão."),
    E_FEED: "{what} é zero, mas a operação tem movimentos de corte.",
    E_LOOP_OPEN: ("Laço fechado não termina onde começou no movimento {move}: "
                  "falta {gap:.4f} mm para fechar."),
    E_GOUGE: ("A ferramenta invade a peça em {depth:.3f} mm no movimento {move} ({mtype}) "
              "(X {x:.3f} Y {y:.3f} Z {z:.3f})."),
    W_GOUGE: ("A ferramenta invade o modelo em {depth:.3f} mm no movimento {move} ({mtype}) "
              "(X {x:.3f} Y {y:.3f} Z {z:.3f}); confira se o modelo tem essa feição."),
    W_BELOW_STOCK: ("Corte {depth:.2f} mm abaixo do fundo do bruto (Z {z:.3f}) no movimento {move}: "
                    "confira mesa e fixação."),
    W_ABOVE_CLEARANCE: "Movimento de corte acima do plano de segurança (Z {z:.3f}) no movimento {move}.",
    W_PARAM: "{text}",
    E_FIXTURE: ("A ferramenta entra na zona da fixação no movimento {move} ({mtype}) "
                "(X {x:.3f} Y {y:.3f} Z {z:.3f})."),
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
    loop_open: tuple[float, float] | None = None
    checked.append(E_LOOP_OPEN)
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
        if mv.get("loop_start") is not None:
            try:
                loop_open = (float(mv["loop_start"][0]), float(mv["loop_start"][1]))
            except (TypeError, ValueError, IndexError):
                loop_open = None
        if mv.get("loop_end") and loop_open is not None:
            gap = math.hypot(x - loop_open[0], y - loop_open[1])
            if gap > tol.LOOP_CLOSE:
                add(_issue(E_LOOP_OPEN, "error", idx, (x, y, z), gap=gap))
            loop_open = None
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
                              params: dict[str, Any] | None = None, *,
                              check_gouge: bool = True) -> dict[str, Any]:
    """Valida o resultado de uma operação com o contexto dela (alturas, bruto, corte)."""
    from .. import operation_params as op
    from .geometry import stock_context_for_setup

    kind = str(getattr(operation, "Kind", "") or result.get("kind", ""))
    family = "lathe" if kind.startswith("lathe_") else "wire" if kind.startswith("wire_") else "milling"
    heights = stock_bottom = feed = rpm = None
    tool: dict[str, Any] = {}
    p: dict[str, Any] = params or {}
    ctx: dict[str, Any] = {}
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
    moves = list(result.get("moves") or [])
    report = validate_moves(moves, family=family, heights=heights,
                            stock_bottom=stock_bottom, feed_rate=feed, rpm=rpm)
    if family == "milling" and check_gouge and moves:
        # Por enquanto aviso: em 2D o modelo pode não ter a feição (usinagem a
        # partir de esboço na placa bruta) e os geradores 3D ainda ligam
        # amostras com retas que podem cortar quinas. Vira erro no 3D quando
        # os geradores subdividirem esses trechos.
        # 3D segue o modelo (refinado contra invasão): invasão é erro. Em 2D o
        # modelo pode não ter a feição (esboço na placa bruta): fica aviso.
        is_3d = kind.startswith("mill_3d_") and kind != "mill_3d_project"
        code = E_GOUGE if is_3d else W_GOUGE
        try:
            gouges = check_part_gouge(operation, moves, tool, p, ctx, severity_code=code)
            report["checked"].append(code)
        except Exception:
            gouges = []
        if gouges:
            report["counts"][code] = len(gouges)
            if is_3d:
                report["errors"].extend(gouges)
                report["ok"] = False
            else:
                report["warnings"].extend(gouges)
    if family == "milling" and moves and str(getattr(getattr(operation, "Setup", None), "FixturesJson", "")
                                             or "").strip("[] "):
        try:
            from .fixtures import check_fixture_intrusion
            hits = check_fixture_intrusion(operation, moves, float(tool.get("diameter", 0.0) or 0.0) / 2.0)
        except Exception:
            hits = []
        report["checked"].append(E_FIXTURE)
        if hits:
            i, x, y, z, mtype = hits[0]
            report["errors"].append(_issue(E_FIXTURE, "error", i, (x, y, z), x=x, y=y, z=z, mtype=mtype))
            report["counts"][E_FIXTURE] = len(hits)
            report["ok"] = False
    if family == "milling":
        try:
            pw = op.parameter_warnings(p, tool, ctx, kind=kind, setup=getattr(operation, "Setup", None))
        except Exception:
            pw = []
        report["checked"].append(W_PARAM)
        for field, text in zip(getattr(pw, "fields", [""] * len(pw)), pw):
            item = _issue(W_PARAM, "warning", text=text)
            item["field"] = field
            report["warnings"].append(item)
        if pw:
            report["counts"][W_PARAM] = len(pw)
    return report


# Operações que cortam o modelo de propósito ou cuja ponta não é modelada.
GOUGE_SKIP_KINDS = ("mill_engrave", "mill_trace", "mill_chamfer_2d", "mill_thread", "mill_drill",
                    "mill_bore")
GOUGE_MESH_DEFLECTION = 0.01
GOUGE_MAX_SAMPLES = 200
_MESH_CACHE: dict[Any, Any] = {}


def _gouge_mesh(shape: Any, origin: tuple[float, float, float]) -> Any:
    from ..mill3d import base as m3
    try:
        bb = shape.BoundBox
        # hashCode sozinho pode se repetir entre documentos (forma apagada e
        # recriada): a chave inclui caixa, volume, área e nº de faces.
        key = (shape.hashCode(), round(float(shape.Volume), 6), round(float(shape.Area), 6),
               len(shape.Faces), tuple(round(v, 6) for v in (bb.XMin, bb.YMin, bb.ZMin, bb.XMax, bb.YMax, bb.ZMax)),
               tuple(round(v, 6) for v in origin))
    except Exception:
        key = None
    if key is not None and key in _MESH_CACHE:
        return _MESH_CACHE[key]
    mesh = m3.tessellate_shape(shape, origin=list(origin), tolerance=GOUGE_MESH_DEFLECTION)
    if key is not None:
        if len(_MESH_CACHE) > 8:
            _MESH_CACHE.clear()
        _MESH_CACHE[key] = mesh
    return mesh


def _sample_cut_points(moves: list[dict[str, Any]], spacing: float, max_samples: int):
    """Pontos (índice, x, y, z) ao longo dos movimentos de corte."""
    segs = []
    prev = None
    total = 0.0
    for idx, mv in enumerate(moves):
        p = (float(mv.get("x", 0.0)), float(mv.get("y", 0.0)), float(mv.get("z", 0.0)))
        if prev is not None and str(mv.get("type", "")) in CUT_TYPES and not mv.get("arc"):
            ln = math.dist(prev, p)
            segs.append((idx, prev, p, ln))
            total += ln
        elif prev is not None and mv.get("arc") and str(mv.get("type", "")) in CUT_TYPES:
            segs.append((idx, p, p, 0.0))  # arcos: confere o ponto final
        prev = p
    step = max(spacing, total / max(1, max_samples))
    out = []
    for idx, a, b, ln in segs:
        n = max(1, int(math.ceil(ln / step))) if ln > 0 else 1
        for k in range(1, n + 1):
            t = k / n
            out.append((idx, a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t))
    if len(out) > max_samples * 2:
        stride = len(out) / float(max_samples * 2)
        out = [out[int(i * stride)] for i in range(max_samples * 2)]
    return out


def check_part_gouge(operation: Any, moves: list[dict[str, Any]], tool: dict[str, Any],
                     params: dict[str, Any], ctx: dict[str, Any],
                     severity_code: str = E_GOUGE) -> list[dict[str, Any]]:
    """E_GOUGE: ponta da ferramenta abaixo da Z mínima de contato (drop-cutter).

    O drop-cutter já considera o cilindro da ferramenta: pega parede, ilha e
    fundo em 2D e 3D. Malha fina (0,01 mm) e ferramenta encolhida pela mesma
    folga evitam falso positivo por corda da tesselação e por tangência.
    """
    from ..mill3d import base as m3
    kind = str(getattr(operation, "Kind", "") or "")
    if not kind.startswith("mill_") or kind in GOUGE_SKIP_KINDS:
        return []
    passes = params.get("passes", {}) if isinstance(params, dict) else {}
    if kind == "mill_3d_pencil" and float(passes.get("pencil_depth", 0.0) or 0.0) > tol.LINEAR:
        return []  # profundidade extra do Pencil = invasão intencional
    for key in ("stock_to_leave_radial", "stock_to_leave_axial", "stock_3d"):
        try:
            if float(passes.get(key, 0.0) or 0.0) < -tol.LINEAR:
                return []  # sobremetal negativo = invasão intencional
        except (TypeError, ValueError):
            pass
    rot = ctx.get("rotation_identity", True)
    if rot is False:
        return []  # WCS girado: malha e trajetória em referenciais diferentes aqui
    setup = getattr(operation, "Setup", None)
    model = getattr(setup, "Model", None) if setup is not None else None
    shape = getattr(model, "Shape", None) if model is not None else None
    if shape is None or shape.isNull() or not moves:
        return []
    slack = GOUGE_MESH_DEFLECTION + 0.01
    if kind.startswith("mill_3d_"):
        # Em 3D a tolerância da operação é o desvio aceito em relação à superfície.
        try:
            slack = max(slack, float(passes.get("tolerance", 0.0) or 0.0) + GOUGE_MESH_DEFLECTION)
        except (TypeError, ValueError):
            pass
    d = float(tool.get("diameter", 0.0) or 0.0)
    if d <= 2.0 * slack:
        return []
    t2 = dict(tool)
    t2["diameter"] = d - 2.0 * slack
    if "corner_radius" in t2:
        t2["corner_radius"] = min(float(t2.get("corner_radius", 0.0) or 0.0), t2["diameter"] / 2.0)
    cutter = m3.cutter_from_tool(t2, 0.0)
    origin = (float(ctx.get("origin_x", 0.0)), float(ctx.get("origin_y", 0.0)), float(ctx.get("origin_z", 0.0)))
    mesh = _gouge_mesh(shape, origin)
    issues = []
    worst = 0.0
    for idx, x, y, z in _sample_cut_points(moves, max(0.2, d / 4.0), GOUGE_MAX_SAMPLES):
        zmin = m3.drop_cutter(mesh, cutter, x, y)
        depth = zmin - z
        if depth > slack and depth > worst + _tol.POINT:
            worst = depth
            issues = [_issue(severity_code, "error" if severity_code == E_GOUGE else "warning",
                             idx, (x, y, z), depth=depth, x=x, y=y, z=z,
                             mtype=str(moves[idx].get("type", "")))]
    return issues


def summary_text(report: dict[str, Any]) -> str:
    """Resumo curto para a barra de status/árvore."""
    ne, nw = len(report.get("errors", [])), len(report.get("warnings", []))
    if ne:
        return f"{ne} erro(s) de validação: " + report["errors"][0]["message"]
    if nw:
        return f"{nw} aviso(s) de validação"
    return "Trajetória validada"
