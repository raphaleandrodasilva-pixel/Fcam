"""Adaptador para executar os pós-processadores do FreeCAD CAM no Fcam.

Converte os movimentos neutros do Fcam para ``Path.Command`` e chama o script
de pós escolhido em um job temporário (sem criar objetos no documento). Erros
do script ou recursos fora do perfil viram ``PostError`` com mensagem clara.
"""

from __future__ import annotations

import math
from types import SimpleNamespace
from typing import Any

from . import operation_params as op
from . import post_profiles as pp
from . import units as unit_util
from .toolpath import operation_toolpath


def _post_error(message: str) -> Exception:
    from .post import PostError
    return PostError(message)


def _validate_profile_operation(operation: Any, profile: dict[str, Any], *, unit: str | None,
                                wcs: str | None) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """Valida a operação e devolve (pf, params, moves) já com rotação de WCS bloqueada."""
    from . import coords as coord
    from . import operations
    from . import post as postmod

    kind = str(getattr(operation, "Kind", "") or "")
    label = str(getattr(operation, "Label", "Operação") or "Operação")
    if not kind:
        raise _post_error(f"{label}: objeto selecionado não é uma operação CAM.")
    if kind.startswith("lathe_"):
        family = "turning"
    elif kind.startswith("wire_"):
        family = "wire"
    else:
        family = "milling"
    if not pp.profile_supports_family(profile, family):
        fac = {"milling": "fresamento", "turning": "torneamento", "wire": "fio"}.get(family, family)
        raise _post_error(
            f"O pós-processador '{profile['label']}' não suporta operações de {fac}. "
            "Escolha outro perfil no Setup ou use o Fanuc nativo."
        )
    if getattr(operation, "Suppressed", False):
        raise _post_error(f'Operação "{label}" está suprimida; reative-a antes de gerar G-code.')
    try:
        from .op_state import refresh_status as _refresh_status
        _refresh_status(operation)
    except Exception:
        pass
    status = str(getattr(operation, "Status", "Rascunho") or "Rascunho")
    message = str(getattr(operation, "StatusMessage", "") or "")
    if status == "Erro":
        raise _post_error(f'Operação "{label}" está com erro e não pode gerar G-code.' +
                          (f" Motivo: {message}" if message else ""))
    if status == "Desatualizada":
        raise _post_error(f'Operação "{label}" está desatualizada; regenere antes de pós-processar.')
    if status != "Gerada":
        raise _post_error(f'Operação "{label}" ainda não foi gerada; gere a trajetória antes de pós-processar.')
    data = operation_toolpath(operation)
    moves = data.get("moves") if isinstance(data, dict) else None
    if not isinstance(moves, list) or not moves:
        raise _post_error(f'Operação "{label}" não tem movimentos de trajetória.')
    setup = getattr(operation, "Setup", None)
    tool_obj = getattr(operation, "Tool", None)
    if tool_obj is None:
        raise _post_error(f'Operação "{label}" não tem ferramenta selecionada.')
    try:
        tool = tool_obj.Proxy.get_tool_data(tool_obj)
    except Exception as exc:
        raise _post_error(f'Não foi possível ler a ferramenta da operação "{label}": {exc}') from exc
    params = op.merge_parameters(operation.Proxy.get_parameters(operation))
    try:
        postmod._validate_links(operation, data, False)
        postmod._validate_emission(operation, data, moves, setup, tool, params)
    except Exception as exc:
        from .post import PostError
        if isinstance(exc, PostError):
            raise
        raise _post_error(str(exc)) from exc
    if hasattr(setup, "WCSRotation") and not coord._rotation_is_identity(getattr(setup, "WCSRotation", None)):
        if not profile.get("wcs_rotation"):
            raise _post_error(
                f"O pós-processador '{profile['label']}' não suporta WCS rotacionado/inclinado. "
                "Use o Fanuc nativo (compensação por coordenadas) ou zere a rotação do WCS no Setup."
            )
        raise _post_error(
            "WCS rotacionado ainda não é suportado pelo adaptador FreeCAD CAM; "
            "use o pós Fanuc nativo ou zere a rotação do WCS."
        )
    try:
        pf = postmod._resolve_post_fields(
            setup, operation, program_number=None, comment=None, wcs=wcs, unit=unit,
            safe_z=None, default_label=label,
        )
    except Exception as exc:
        from .post import PostError
        if isinstance(exc, PostError):
            raise
        raise _post_error(str(exc)) from exc
    if pf["unit"] not in tuple(profile.get("units") or ()):
        raise _post_error(
            f"O pós-processador '{profile['label']}' suporta apenas as unidades "
            f"{', '.join(profile.get('units') or ())} (programa pedido em {pf['unit']})."
        )
    if pf["unit"] != "mm":
        raise _post_error(
            f"O pós-processador '{profile['label']}' está habilitado apenas em mm (G21) nesta versão. "
            "Use o Fanuc nativo para G20 ou altere a unidade do programa do Setup."
        )
    return pf, params, moves


def _moves_to_commands(operation: Any, moves: list[dict[str, Any]], params: dict[str, Any],
                       tool: dict[str, Any], pf: dict[str, Any],
                       profile: dict[str, Any] | None = None) -> list[Any]:
    import Path
    cutting = params.get("cutting", {}) if isinstance(params, dict) else {}
    feed_rate = max(1.0, op.effective_feed_rate(params, tool))
    plunge_feed = max(1.0, float(cutting.get("plunge_feed", 0.0)) or feed_rate * 0.5)
    ramp_feed = max(1.0, float(cutting.get("ramp_feed", 0.0)) or feed_rate * 0.6)
    lead_in_feed = max(1.0, float(cutting.get("lead_in_feed", 0.0) or 0.0) or feed_rate)
    lead_out_feed = max(1.0, float(cutting.get("lead_out_feed", 0.0) or 0.0) or feed_rate)
    retract_feed = max(0.0, float(cutting.get("retract_feed", 0.0) or 0.0))
    transition_feed = max(1.0, float(cutting.get("transition_feed", 0.0) or 0.0) or feed_rate)
    factor = float(pf.get("factor", 1.0) or 1.0)
    cmds: list[Any] = []
    for mv in moves:
        if not isinstance(mv, dict):
            continue
        mtype = str(mv.get("type", "cut"))
        params_d: dict[str, float] = {}
        for key in ("x", "y", "z", "i", "j", "k"):
            if key in mv and mv.get(key) is not None:
                try:
                    val = float(mv.get(key))
                except (TypeError, ValueError):
                    continue
                if math.isfinite(val):
                    params_d[key.upper()] = round(val * factor, 6)
        if mtype == "dwell":
            secs = max(0.0, float(mv.get("seconds", 0.0) or 0.0))
            if secs > 0.0:
                cmds.append(Path.Command("G4", {"P": round(secs, 3)}))
            continue
        if mtype in ("rapid", "retract"):
            if mtype == "retract" and retract_feed > 1e-9:
                params_d["F"] = round(retract_feed * factor, 3)
                cmds.append(Path.Command("G1", params_d))
            else:
                cmds.append(Path.Command("G0", params_d))
            continue
        arc_meta = str(mv.get("arc", "") or "")
        if arc_meta or mtype in ("arc_cw", "arc_ccw"):
            code = "G2" if (arc_meta in ("cw", "arc_cw", "G02") or mtype == "arc_cw") else "G3"
            plane = str(mv.get("plane") or mv.get("arc_plane") or "G17").upper()
            arcs_allowed = tuple((profile or {}).get("arcs") or ("G17",))
            if plane not in arcs_allowed:
                raise _post_error(
                    f"O pós-processador '{(profile or {}).get('label', '')}' não suporta arcos no plano "
                    f"{plane}; use Fanuc nativo ou remova o arco."
                )
            if plane == "G18":
                # Path.Command espera Y como eixo normal; G18 usa X/Z e I/K.
                params_d.pop("Y", None)
            elif plane == "G19":
                # G19 usa Y/Z e J/K; remove X para não poluir a linha.
                params_d.pop("X", None)
            if "F" not in params_d:
                params_d["F"] = round(retract_feed * factor if mtype == "retract" and retract_feed > 1e-9 else feed_rate * factor, 3)
            else:
                params_d["F"] = round(max(1.0, float(params_d.get("F", feed_rate * factor))) * factor, 3)
            cmds.append(Path.Command(code, params_d))
            continue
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
        params_d["F"] = round(feed * factor, 3)
        cmds.append(Path.Command("G1", params_d))
    return cmds


class _FcOp:
    """Satisfaz o contrato de operação usado pelos scripts do FreeCAD CAM."""

    def __init__(self, label: str, name: str, commands: list[Any], tool_controller: Any):
        import FreeCAD
        import Path
        self.Label = label
        self.Name = name
        self.Path = Path.Path(commands)
        self.Suppressed = False
        self.Active = True
        self.ToolController = tool_controller
        self.Proxy = None
        self.Placement = FreeCAD.Placement()
        self.State = []
        self.CoolantMode = "None"
        self.TypeId = "Path::FeaturePython"

    def isActive(self) -> bool:
        return True


class _FcToolController:
    def __init__(self, label: str, number: int, rpm: int, coolant: str):
        self.Label = label
        self.Name = f"TC_{number}"
        self.ToolNumber = int(max(1, number))
        self.SpindleSpeed = int(max(0, rpm))
        self.SpindleDir = "Forward" if rpm > 0 else "Off"
        self.CoolantMode = {
            "flood": "Flood", "mist": "Mist", "air": "Air", "through_tool": "Flood",
        }.get(str(coolant or "off").lower(), "None")
        self.HorizRapid = 100.0
        self.VertRapid = 100.0
        self.Path = None
        self.Tool = None
        self.Proxy = None


class _FcJob:
    """Job mínimo para o PostProcessor do FreeCAD CAM."""

    def __init__(self, label: str, operations: list[Any], wcs: str, clearance: float):
        self.Label = label
        self.Name = "FcamPostJob"
        self.Document = None
        self.OrderOutputBy = "Operation"
        self.SplitOutput = False
        self.PostProcessorArgs = ""
        self.PostProcessorOutputFile = ""
        self.Fixtures = [str(wcs or "G54")]
        self.Operations = SimpleNamespace(Group=list(operations))
        self.Stock = SimpleNamespace(Shape=SimpleNamespace(BoundBox=SimpleNamespace(ZMax=0.0)))
        self.SetupSheet = SimpleNamespace(ClearanceHeightOffset=SimpleNamespace(Value=float(clearance)))
        self.Machine = None


def _run_freecad_post(profile: dict[str, Any], job: Any) -> str:
    try:
        from Path.Post.Processor import PostProcessorFactory
    except Exception as exc:
        raise _post_error(
            "Os pós-processadores do FreeCAD CAM não estão disponíveis neste ambiente "
            f"(módulo Path.Post.Processor não carregou): {exc}"
        ) from exc
    script = str(profile.get("script") or "")
    try:
        pp_obj = PostProcessorFactory.get_post_processor(job, script)
    except Exception as exc:
        raise _post_error(
            f"Não foi possível carregar o pós-processador '{profile['label']}' "
            f"({script}): {exc}"
        ) from exc
    if pp_obj is None or isinstance(pp_obj, Exception):
        raise _post_error(
            f"Pós-processador do FreeCAD CAM '{script}' não encontrado. "
            "Verifique a instalação do FreeCAD CAM (Path/Post/scripts)."
        )
    try:
        sections = pp_obj.export()
    except Exception as exc:
        raise _post_error(
            f"O pós-processador '{profile['label']}' falhou ao gerar o G-code: {exc}"
        ) from exc
    if not sections:
        raise _post_error(f"O pós-processador '{profile['label']}' não retornou G-code.")
    parts: list[str] = []
    for _name, text in sections:
        if text is None:
            continue
        text = str(text)
        if text:
            parts.append(text)
    if not parts:
        raise _post_error(f"O pós-processador '{profile['label']}' retornou G-code vazio.")
    out = "\n".join(part.rstrip("\n") for part in parts)
    return out + "\n"


def freecad_gcode(operation: Any, *, program_number: int | None = None, comment: str | None = None,
                  wcs: str | None = None, unit: str | None = None,
                  safe_z: float | None = None, strict_links: bool = False) -> str:
    setup = getattr(operation, "Setup", None)
    try:
        profile = pp.profile_for_setup(setup)
    except KeyError as exc:
        raise _post_error(str(exc)) from exc
    if profile.get("engine") != "freecad":
        raise _post_error(f"Perfil '{profile['id']}' não é um pós FreeCAD CAM.")
    pf, params, moves = _validate_profile_operation(operation, profile, unit=unit, wcs=wcs)
    tool_obj = getattr(operation, "Tool", None)
    try:
        tool = tool_obj.Proxy.get_tool_data(tool_obj) if tool_obj is not None else {}
    except Exception:
        tool = {}
    tool_no = int(getattr(tool_obj, "Number", tool.get("number", 1)) or 1)
    rpm = op.effective_rpm(params, tool)
    cutting = params.get("cutting", {}) if isinstance(params, dict) else {}
    coolant = str(cutting.get("coolant", "flood") or "off")
    tc = _FcToolController(str(tool.get("name", f"T{tool_no}")), tool_no, int(rpm), coolant)
    commands = _moves_to_commands(operation, moves, params, tool, pf, profile)
    if not commands:
        raise _post_error("A operação não gerou comandos para o pós-processador do FreeCAD CAM.")
    fc_op = _FcOp(str(getattr(operation, "Label", "Operação")), str(getattr(operation, "Name", "Op")),
                  commands, tc)
    try:
        from .toolpath import stock_context_for_setup
        ctx = stock_context_for_setup(setup)
        clearance = float(ctx.get("stock_top", 0.0) - ctx.get("origin_z", 0.0))
    except Exception:
        clearance = float(pf.get("safe_z", 10.0) or 10.0)
    job = _FcJob("Fcam", [fc_op], pf.get("wcs", "G54"), clearance)
    return _run_freecad_post(profile, job)


def freecad_program(operations_list: Any, *, job: Any | None = None,
                    program_number: int | None = None, comment: str | None = None,
                    wcs: str | None = None, unit: str | None = None,
                    safe_z: float | None = None, strict_links: bool = False) -> str:
    ops = [o for o in (operations_list or []) if not getattr(o, "Suppressed", False)]
    if not ops:
        raise _post_error("Nenhuma operação ativa selecionada para pós-processar (suprimidas são ignoradas).")
    profiles: list[tuple[dict[str, Any], Any]] = []
    for operation in ops:
        setup = getattr(operation, "Setup", None)
        try:
            profile = pp.profile_for_setup(setup)
        except KeyError as exc:
            raise _post_error(str(exc)) from exc
        if profile.get("engine") != "freecad":
            raise _post_error(
                "Não é possível misturar operações com pós-processadores diferentes "
                f"({profile['label']} e Fanuc nativo). Separe os setups/programas."
            )
        profiles.append((profile, setup))
    first = profiles[0][0]
    if any(p.get("id") != first.get("id") for p, _ in profiles):
        raise _post_error(
            "As operações usam pós-processadores diferentes; "
            "gere um programa por perfil ou ajuste todos os Setups para o mesmo pós."
        )
    # Valida todas antes de emitir qualquer comando.
    records: list[tuple[Any, dict[str, Any], dict[str, Any], list[dict[str, Any]], dict[str, Any]]] = []
    for operation in ops:
        pf, params, moves = _validate_profile_operation(operation, first, unit=unit, wcs=wcs)
        records.append((operation, pf, params, moves, {}))
    pf0 = records[0][1]
    wcs_values = {str(rec[1].get("wcs", "G54")) for rec in records}
    if len(wcs_values) > 1:
        raise _post_error(
            "O pós-processador do FreeCAD CAM usa um único WCS por programa; "
            "as operações selecionadas usam " + ", ".join(sorted(wcs_values)) +
            ". Gere programas separados ou use o mesmo WCS."
        )
    clearance = 10.0
    try:
        from .toolpath import stock_context_for_setup
        ctx = stock_context_for_setup(getattr(ops[0], "Setup", None))
        clearance = float(ctx.get("stock_top", 0.0) - ctx.get("origin_z", 0.0))
        if pf0.get("safe_z") is not None:
            clearance = float(pf0["safe_z"])
    except Exception:
        pass
    fc_ops: list[Any] = []
    for idx, (operation, pf, params, moves, _extra) in enumerate(records, start=1):
        tool_obj = getattr(operation, "Tool", None)
        try:
            tool = tool_obj.Proxy.get_tool_data(tool_obj) if tool_obj is not None else {}
        except Exception:
            tool = {}
        tool_no = int(getattr(tool_obj, "Number", tool.get("number", 1)) or 1)
        rpm = op.effective_rpm(params, tool)
        cutting = params.get("cutting", {}) if isinstance(params, dict) else {}
        coolant = str(cutting.get("coolant", "flood") or "off")
        tc = _FcToolController(str(tool.get("name", f"T{tool_no}")), tool_no, int(rpm), coolant)
        commands = _moves_to_commands(operation, moves, params, tool, pf, first)
        if not commands:
            raise _post_error(f'A operação "{getattr(operation, "Label", idx)}" não gerou comandos.')
        fc_ops.append(_FcOp(str(getattr(operation, "Label", f"Operação {idx}")),
                            str(getattr(operation, "Name", f"Op{idx}")), commands, tc))
    fc_job = _FcJob(str(getattr(job, "Label", "") or "Fcam"), fc_ops, pf0.get("wcs", "G54"), clearance)
    text = _run_freecad_post(first, fc_job)
    return text


def write_freecad_gcode(operation: Any, path: str, **kwargs: Any) -> str:
    text = freecad_gcode(operation, **kwargs)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return text


def write_freecad_program(operations_list: Any, path: str, **kwargs: Any) -> str:
    text = freecad_program(operations_list, **kwargs)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return text
