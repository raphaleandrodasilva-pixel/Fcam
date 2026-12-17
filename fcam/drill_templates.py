"""P3 — modelos reutilizáveis de furação: sequência centro + furo + rosca em operações reais."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any

from . import document as camdoc
from . import models
from . import operation_params as opp
from . import toolpath as tpv

TEMPLATE_FORMAT = "fcam-drill-templates"
TEMPLATE_VERSION = 1


class DrillTemplateError(RuntimeError):
    """Falha ao salvar/aplicar um modelo de furação."""


def default_templates_path() -> Path:
    try:
        import FreeCAD as App

        root = Path(App.getUserAppDataDir()) / "Fcam"
    except Exception:
        root = Path.home() / ".local" / "share" / "Fcam"
    return root / "drill_templates.json"


def _load_payload(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"format": TEMPLATE_FORMAT, "version": TEMPLATE_VERSION, "templates": {}}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise DrillTemplateError(f"Arquivo de modelos inválido ({path.name}): {exc}") from exc
    if not isinstance(payload, dict) or payload.get("format") != TEMPLATE_FORMAT:
        raise DrillTemplateError(f"Formato de modelos desconhecido em {path.name}.")
    if int(payload.get("version", 0)) > TEMPLATE_VERSION:
        raise DrillTemplateError("Versão de modelos mais nova que a suportada.")
    if not isinstance(payload.get("templates"), dict):
        payload["templates"] = {}
    return payload


def _save_payload(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    try:
        temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temp, path)
    except Exception as exc:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        raise DrillTemplateError(f"Não foi possível gravar {path}: {exc}") from exc


def list_drill_templates(path: str | os.PathLike[str] | None = None) -> dict[str, dict[str, Any]]:
    payload = _load_payload(Path(path) if path else default_templates_path())
    return {str(k): copy.deepcopy(v) for k, v in payload.get("templates", {}).items() if isinstance(v, dict)}


def save_drill_template(name: str, template: dict[str, Any], path: str | os.PathLike[str] | None = None) -> Path:
    name = str(name or "").strip()
    if not name:
        raise DrillTemplateError("Informe um nome para o modelo de furação.")
    ops = template.get("operations") if isinstance(template, dict) else None
    if not isinstance(ops, list) or not ops:
        raise DrillTemplateError("O modelo de furação precisa de pelo menos uma operação.")
    data = copy.deepcopy(template)
    data["name"] = name
    file_path = Path(path) if path else default_templates_path()
    payload = _load_payload(file_path)
    payload["templates"][name] = data
    _save_payload(file_path, payload)
    return file_path


def delete_drill_template(name: str, path: str | os.PathLike[str] | None = None) -> None:
    file_path = Path(path) if path else default_templates_path()
    payload = _load_payload(file_path)
    payload["templates"].pop(str(name), None)
    _save_payload(file_path, payload)


def template_from_operation(operation: Any, *, name: str = "") -> dict[str, Any]:
    """Monta um modelo a partir de uma operação de furação (ferramenta + passes + geometria de referência)."""
    tool_obj = getattr(operation, "Tool", None)
    if tool_obj is None:
        raise DrillTemplateError("A operação não tem ferramenta para salvar no modelo.")
    tool = tool_obj.Proxy.get_tool_data(tool_obj)
    params = opp.merge_parameters(operation.Proxy.get_parameters(operation))
    geom = operation.Proxy.get_geometry(operation)
    return {
        "name": name,
        "operations": [{
            "role": "drill",
            "kind": "mill_drill",
            "tool": copy.deepcopy(tool),
            "passes": copy.deepcopy(params.get("passes", {})),
            "cutting": copy.deepcopy(params.get("cutting", {})),
            "heights": copy.deepcopy(params.get("heights", {})),
            "geometry": {
                "holes_source": copy.deepcopy((geom or {}).get("holes_source", {})),
                "same_diameter": bool((geom or {}).get("same_diameter", False)),
                "diameter_min": float((geom or {}).get("diameter_min", 0.0) or 0.0),
                "diameter_max": float((geom or {}).get("diameter_max", 1000.0) or 1000.0),
            },
        }],
    }


def builtin_spot_drill_thread_template(*, drill_tool: dict[str, Any] | None = None,
                                       tap_tool: dict[str, Any] | None = None,
                                       spot_depth: float = 1.0,
                                       peck_depth: float = 2.0) -> dict[str, Any]:
    """Modelo padrão com três operações reais: centro (spot), furo e rosca."""
    drill = copy.deepcopy(drill_tool) if drill_tool else models.empty_tool("drill")
    if not drill.get("name"):
        drill.update({"name": "Broca do modelo", "number": 21, "diameter": drill.get("diameter", 6.0),
                      "tip_angle": 118.0, "flute_length": 30.0, "overall_length": 80.0,
                      "shank_diameter": drill.get("diameter", 6.0), "flutes": 2,
                      "cutting_data": [{"material": "mild_steel", "rpm": 1200, "feed_per_tooth": 0.05,
                                        "stepdown": 2.0, "stepover": 0.0, "coolant": "flood"}]})
    drill = models.normalize_tool(drill)
    dia = float(drill.get("diameter", 6.0) or 6.0)
    spot = models.empty_tool("drill")
    spot.update({"name": f"Broca de centro Ø{max(1.0, dia * 0.5):.1f}", "number": 20,
                 "diameter": max(1.0, round(dia * 0.5, 2)), "tip_angle": 90.0,
                 "flute_length": 20.0, "overall_length": 70.0,
                 "shank_diameter": max(1.0, round(dia * 0.5, 2)), "flutes": 2,
                 "cutting_data": [{"material": "mild_steel", "rpm": 1800, "feed_per_tooth": 0.03,
                                   "stepdown": 2.0, "stepover": 0.0, "coolant": "flood"}]})
    tap = copy.deepcopy(tap_tool) if tap_tool else models.empty_tool("tap")
    if not tap.get("name"):
        tap.update({"name": f"Macho M{max(3.0, dia):.0f}", "number": 22, "type": "tap",
                    "diameter": dia, "pitch": float(tap.get("pitch", 1.5) or 1.5),
                    "flute_length": 30.0, "overall_length": 80.0,
                    "shank_diameter": dia, "flutes": 3,
                    "cutting_data": [{"material": "mild_steel", "rpm": 500, "feed_per_tooth": 0.02,
                                      "stepdown": 2.0, "stepover": 0.0, "coolant": "flood"}]})
    tap = models.normalize_tool(tap)
    return {
        "name": "Centro + furo + rosca",
        "operations": [
            {"role": "spot", "kind": "mill_drill", "tool": spot,
             "passes": {"drill_cycle": "drill", "dwell_time": 0.5, "spot_depth": float(spot_depth)}},
            {"role": "drill", "kind": "mill_drill", "tool": drill,
             "passes": {"drill_cycle": "peck", "peck_depth": float(peck_depth), "drill_tip_through": False}},
            {"role": "thread", "kind": "mill_drill", "tool": tap,
             "passes": {"drill_cycle": "tap"}},
        ],
    }


def template_from_rows(name: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Monta um modelo multi-passo a partir de linhas (papel, ciclo, Ø, peck, dwell)."""
    name = str(name or "").strip()
    if not name:
        raise DrillTemplateError("Informe um nome para o modelo de furação.")
    ops: list[dict[str, Any]] = []
    for idx, row in enumerate(rows or []):
        if not isinstance(row, dict):
            continue
        role = str(row.get("role", "drill") or "drill").strip().lower()
        if role not in ("spot", "drill", "thread"):
            role = "drill"
        cycle = str(row.get("cycle", "") or "").strip().lower()
        if cycle not in ("drill", "peck", "tap", "chip_break"):
            cycle = "tap" if role == "thread" else ("drill" if role == "spot" else "peck")
        if role == "spot":
            cycle = "drill"
        if role == "thread":
            cycle = "tap"
        try:
            dia = max(0.1, float(row.get("diameter", 6.0) or 6.0))
        except (TypeError, ValueError):
            dia = 6.0
        try:
            peck = max(0.1, float(row.get("peck_depth", 2.0) or 2.0))
        except (TypeError, ValueError):
            peck = 2.0
        try:
            dwell = max(0.0, float(row.get("dwell_time", 0.0) or 0.0))
        except (TypeError, ValueError):
            dwell = 0.0
        if role == "thread":
            try:
                pitch = max(0.1, float(row.get("pitch", row.get("peck_depth", 1.5)) or 1.5))
            except (TypeError, ValueError):
                pitch = 1.5
            tool = models.empty_tool("tap")
            tool.update({
                "name": f"Macho M{dia:g} passo {pitch:g}", "number": 20 + idx,
                "diameter": dia, "pitch": pitch, "flute_length": 30.0,
                "overall_length": 80.0, "shank_diameter": dia, "flutes": 3,
                "cutting_data": [{"material": "mild_steel", "rpm": 500,
                                  "feed_per_tooth": 0.02, "stepdown": peck,
                                  "stepover": 0.0, "coolant": "flood"}],
            })
        else:
            tool = models.empty_tool("drill")
            tool.update({
                "name": f"Broca Ø{dia:g}", "number": 20 + idx,
                "diameter": dia, "tip_angle": 90.0 if role == "spot" else 118.0,
                "flute_length": 25.0, "overall_length": 80.0,
                "shank_diameter": dia, "flutes": 2,
                "cutting_data": [{"material": "mild_steel",
                                  "rpm": 1800 if role == "spot" else 1200,
                                  "feed_per_tooth": 0.03 if role == "spot" else 0.05,
                                  "stepdown": peck, "stepover": 0.0, "coolant": "flood"}],
            })
        tool = models.normalize_tool(tool)
        tool["id"] = f"template-{role}-{idx}"
        passes: dict[str, Any] = {
            "drill_cycle": cycle, "peck_depth": peck,
            "dwell_time": dwell if role != "spot" else max(0.5, dwell),
            "multiple_depths": False, "pre_drill_entry": False,
            "drill_tip_through": False, "drill_order": "selection",
            "drill_template": "custom",
        }
        ops.append({
            "role": role, "kind": "mill_drill", "tool": tool, "passes": passes,
        })
    if not ops:
        raise DrillTemplateError("O modelo de furação precisa de pelo menos um passo.")
    return {"name": name, "operations": ops}


def _ensure_tool(doc: Any, job: Any, setup: Any, spec: dict[str, Any], used_numbers: set[int]) -> Any:
    """Usa uma ferramenta compatível existente ou cria cópia do modelo no documento."""
    spec = copy.deepcopy(spec)
    spec["id"] = spec.get("id") or ""
    # Tenta reutilizar ferramenta existente de mesmo tipo/diâmetro/passo.
    for tool_obj in camdoc.job_tools(job):
        try:
            data = tool_obj.Proxy.get_tool_data(tool_obj)
        except Exception:
            continue
        if (str(data.get("type")) == str(spec.get("type")) and
                abs(float(data.get("diameter", 0.0)) - float(spec.get("diameter", 0.0))) < 1e-6 and
                abs(float(data.get("pitch", 0.0)) - float(spec.get("pitch", 0.0))) < 1e-6):
            return tool_obj
    # Cria cópia no documento com número livre.
    used_numbers = set(used_numbers)
    number = int(spec.get("number", 0) or 0)
    if number <= 0 or number in used_numbers:
        number = max(used_numbers, default=0) + 1
    spec["number"] = number
    if not str(spec.get("name", "")).strip():
        spec["name"] = str(spec.get("type", "Ferramenta"))
    spec["id"] = models.new_tool_id()
    spec = models.normalize_tool(spec)
    errors = models.validate_tool(spec)
    if errors:
        raise DrillTemplateError("Ferramenta do modelo inválida: " + "; ".join(errors[:3]))
    obj = camdoc.add_tool(doc, spec, job, setup=setup)
    used_numbers.add(number)
    return obj


def apply_drill_template(doc: Any, job: Any, setup: Any, template: dict[str, Any] | str,
                         geometry: dict[str, Any], *, path: str | os.PathLike[str] | None = None,
                         base_params: dict[str, Any] | None = None,
                         same_diameter: bool | None = None) -> list[Any]:
    """Cria as operações reais do modelo (spot/furo/rosca), gera e devolve a lista."""
    if isinstance(template, str):
        templates = list_drill_templates(path)
        if template not in templates:
            raise DrillTemplateError(f'Modelo de furação "{template}" não encontrado.')
        template = templates[template]
    if not isinstance(template, dict) or not isinstance(template.get("operations"), list):
        raise DrillTemplateError("Modelo de furação inválido.")
    operations_specs = template.get("operations") or []
    if not operations_specs:
        raise DrillTemplateError("O modelo de furação não tem operações.")
    geom = copy.deepcopy(geometry) if isinstance(geometry, dict) else {}
    source = geom.get("holes_source") if isinstance(geom.get("holes_source"), dict) else {}
    refs = source.get("refs") if isinstance(source, dict) else None
    if not refs and geom.get("contour"):
        refs = geom["contour"].get("refs") if isinstance(geom.get("contour"), dict) else None
    if not refs:
        raise DrillTemplateError("Selecione a face/arestas dos furos antes de aplicar o modelo.")
    holes = geom.get("holes") if isinstance(geom.get("holes"), list) else None
    if not holes:
        holes = tpv.detect_holes(doc, refs)
    if not holes:
        raise DrillTemplateError("Nenhum furo detectado na seleção para aplicar o modelo.")
    same = bool(geom.get("same_diameter", False)) if same_diameter is None else bool(same_diameter)
    d_min = float(geom.get("diameter_min", 0.0) or 0.0)
    d_max = float(geom.get("diameter_max", 1000.0) or 1000.0)
    if d_max < d_min:
        d_min, d_max = d_max, d_min
    filtered = [h for h in holes if d_min - 1e-6 <= float(h.get("diameter", 0.0)) <= d_max + 1e-6]
    if not filtered:
        raise DrillTemplateError("Nenhum furo na faixa de diâmetro selecionada.")
    used_numbers = {int(getattr(t, "Number", 0)) for t in camdoc.job_tools(job)}
    created: list[Any] = []
    try:
        for idx, spec in enumerate(operations_specs):
            if not isinstance(spec, dict):
                continue
            role = str(spec.get("role", "drill") or "drill")
            tool_spec = spec.get("tool")
            if not isinstance(tool_spec, dict):
                raise DrillTemplateError(f"Operação {idx + 1} do modelo sem ferramenta.")
            tool_obj = _ensure_tool(doc, job, setup, tool_spec, used_numbers)
            used_numbers.add(int(getattr(tool_obj, "Number", 0)))
            tool_data = tool_obj.Proxy.get_tool_data(tool_obj)
            params = opp.default_parameters(tool_data, tpv.stock_context_for_setup(setup))
            if isinstance(base_params, dict):
                for grp in ("cutting", "heights", "linking", "geometry"):
                    if isinstance(base_params.get(grp), dict):
                        params[grp].update(copy.deepcopy(base_params[grp]))
            if isinstance(spec.get("cutting"), dict):
                params["cutting"].update(copy.deepcopy(spec["cutting"]))
            if isinstance(spec.get("heights"), dict):
                params["heights"].update(copy.deepcopy(spec["heights"]))
            passes = copy.deepcopy(params.get("passes", {}))
            spec_passes = copy.deepcopy(spec.get("passes", {})) if isinstance(spec.get("passes"), dict) else {}
            spot_depth = float(spec_passes.pop("spot_depth", 0.0) or 0.0) if role == "spot" else 0.0
            passes.update(spec_passes)
            # profundidade/altura específica de cada passo do modelo
            if role == "spot":
                passes.setdefault("dwell_time", 0.5)
                if float(passes.get("dwell_time", 0.0) or 0.0) <= 0.0:
                    passes["dwell_time"] = 0.5
            if role == "drill":
                passes.setdefault("drill_cycle", "peck")
            if role == "thread":
                passes["drill_cycle"] = "tap"
            params["passes"] = passes
            # Valida antes de criar a operação: nunca corrigir campo inválido em silêncio.
            ctx = tpv.stock_context_for_setup(setup)
            errs = opp.validate_parameters(params, tool_data, ctx, setup=setup)
            if errs:
                raise DrillTemplateError(
                    f"Operação {idx + 1} do modelo tem parâmetros inválidos: " + "; ".join(errs[:3])
                )
            # Geometria dos furos; spot usa fundo raso próprio.
            op_holes = copy.deepcopy(filtered)
            if role == "spot" and spot_depth > 0.0:
                for h in op_holes:
                    try:
                        top = float(h.get("top_z", 0.0))
                        h["bottom_z"] = top - spot_depth
                    except Exception:
                        pass
            op_geom = {
                "holes_source": {"refs": [list(r) for r in refs]},
                "holes": op_holes,
                "diameter_min": d_min, "diameter_max": d_max, "same_diameter": same,
            }
            label = {"spot": "Centro", "drill": "Furo", "thread": "Roscar"}.get(role, "Furação")
            op = camdoc.add_operation(
                doc, str(spec.get("kind", "mill_drill")), job=job, setup=setup, tool=tool_obj,
                label=label, parameters=params,
            )
            op.Proxy.set_geometry(op, op_geom)
            res = tpv.generate_operation(op)
            if not res.get("ok"):
                raise DrillTemplateError(
                    f'Operação "{op.Label}" do modelo falhou ao gerar: {res.get("error", "erro")}'
                )
            created.append(op)
        return created
    except Exception:
        # nunca deixa sequência parcial criada em silêncio
        for op in created:
            try:
                camdoc.delete_operation(op)
            except Exception:
                pass
        raise
