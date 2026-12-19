"""Biblioteca inteligente de dados de corte (camada Application).

- Catálogo de materiais com velocidade de corte (Vc), avanço por dente (fz)
  relativo ao diâmetro e profundidades recomendadas (ap/ae) por tipo de passe.
- Cálculo de rotação/avanço: n = 1000·Vc/(π·D), F = n·fz·Z, com correção de
  afinamento de cavaco quando ae < D/2 e limite de rotação (ferramenta/máquina).
- Histórico de uso por ferramenta (arquivo do usuário).
- Presets de ferramentas de torno com geometria e orientação.

Os valores são PONTOS DE PARTIDA conservadores de manuais genéricos; o dado
da própria ferramenta (linha de dados de corte do fabricante) sempre vence.
"""

from __future__ import annotations

import datetime as _dt
import json
import math
from typing import Any

# Material da ferramenta → fator sobre a Vc de metal duro.
TOOL_MATERIALS = {"carbide": ("Metal duro", 1.0), "hss": ("Aço rápido (HSS)", 0.3),
                  "cobalt": ("HSS-Co", 0.4), "ceramic": ("Cerâmica", 2.5)}

# Vc (m/min) para metal duro em fresamento; fz como fração do diâmetro
# (fz = fz_ratio·D, limitado a fz_max); ap/ae como fração do diâmetro.
# Torno: vc_turn (m/min) e f_turn (mm/rot) de desbaste/acabamento.
WORK_MATERIALS: dict[str, dict[str, Any]] = {
    "aluminium_6061": {"label": "Alumínio 6061", "iso": "N", "vc": 400.0, "fz_ratio": 0.008, "fz_max": 0.15,
                       "vc_turn": 400.0, "f_turn": (0.30, 0.10)},
    "mild_steel":     {"label": "Aço carbono", "iso": "P", "vc": 180.0, "fz_ratio": 0.005, "fz_max": 0.10,
                       "vc_turn": 220.0, "f_turn": (0.25, 0.10)},
    "stainless_304":  {"label": "Aço inox 304", "iso": "M", "vc": 110.0, "fz_ratio": 0.004, "fz_max": 0.08,
                       "vc_turn": 150.0, "f_turn": (0.20, 0.08)},
    "cast_iron":      {"label": "Ferro fundido", "iso": "K", "vc": 150.0, "fz_ratio": 0.005, "fz_max": 0.12,
                       "vc_turn": 200.0, "f_turn": (0.30, 0.10)},
    "brass":          {"label": "Latão", "iso": "N", "vc": 250.0, "fz_ratio": 0.007, "fz_max": 0.12,
                       "vc_turn": 300.0, "f_turn": (0.25, 0.08)},
    "copper":         {"label": "Cobre", "iso": "N", "vc": 200.0, "fz_ratio": 0.006, "fz_max": 0.10,
                       "vc_turn": 250.0, "f_turn": (0.20, 0.08)},
    "plastics_pom":   {"label": "POM", "iso": "N", "vc": 300.0, "fz_ratio": 0.012, "fz_max": 0.25,
                       "vc_turn": 300.0, "f_turn": (0.25, 0.10)},
    "acrylic":        {"label": "Acrílico", "iso": "N", "vc": 250.0, "fz_ratio": 0.010, "fz_max": 0.20,
                       "vc_turn": 250.0, "f_turn": (0.20, 0.08)},
    "hdpe":           {"label": "HDPE", "iso": "N", "vc": 300.0, "fz_ratio": 0.012, "fz_max": 0.25,
                       "vc_turn": 300.0, "f_turn": (0.25, 0.10)},
    "softwood":       {"label": "Madeira macia", "iso": "-", "vc": 500.0, "fz_ratio": 0.015, "fz_max": 0.40,
                       "vc_turn": 400.0, "f_turn": (0.30, 0.15)},
    "hardwood":       {"label": "Madeira dura", "iso": "-", "vc": 400.0, "fz_ratio": 0.012, "fz_max": 0.30,
                       "vc_turn": 350.0, "f_turn": (0.25, 0.12)},
    "mdf":            {"label": "MDF", "iso": "-", "vc": 450.0, "fz_ratio": 0.012, "fz_max": 0.30,
                       "vc_turn": 350.0, "f_turn": (0.25, 0.12)},
}

# Engajamento recomendado (fração do diâmetro): ap axial, ae radial.
PASS_TYPES: dict[str, dict[str, Any]] = {
    "rough":    {"label": "Desbaste convencional", "ap": 0.5, "ae": 0.5, "vc_factor": 1.0, "fz_factor": 1.0},
    "adaptive": {"label": "Desbaste adaptativo (HSM)", "ap": 2.0, "ae": 0.10, "vc_factor": 1.1, "fz_factor": 1.0},
    "slot":     {"label": "Canal cheio", "ap": 0.3, "ae": 1.0, "vc_factor": 0.8, "fz_factor": 0.8},
    "finish":   {"label": "Acabamento", "ap": 1.0, "ae": 0.05, "vc_factor": 1.2, "fz_factor": 0.7},
    "drill":    {"label": "Furação", "ap": 0.0, "ae": 1.0, "vc_factor": 0.6, "fz_factor": 1.0},
}
# Materiais duros reduzem a profundidade axial recomendada.
_AP_FACTOR_BY_ISO = {"N": 1.0, "P": 0.8, "K": 0.8, "M": 0.6, "-": 1.2}


def rpm_from_vc(vc: float, diameter: float) -> float:
    """n = 1000·Vc/(π·D) (rpm); D em mm, Vc em m/min."""
    d = float(diameter)
    return 0.0 if d <= 0.0 else 1000.0 * float(vc) / (math.pi * d)


def vc_from_rpm(rpm: float, diameter: float) -> float:
    return math.pi * float(diameter) * float(rpm) / 1000.0


def chip_thinning_factor(ae: float, diameter: float, limit: float = 2.0) -> float:
    """Fator de aumento do fz para manter a espessura de cavaco quando ae < D/2."""
    d = float(diameter)
    a = float(ae)
    if d <= 0.0 or a <= 0.0 or a >= d / 2.0:
        return 1.0
    return min(limit, d / (2.0 * math.sqrt(a * (d - a))))


def recommend(tool: dict[str, Any], material: str, pass_type: str = "rough", *,
              tool_material: str | None = None, max_rpm: float = 0.0,
              ae: float | None = None) -> dict[str, Any]:
    """Dados de corte recomendados para fresar/furar com a ferramenta no material.

    Se a ferramenta já tem uma linha de dados para o material, ela é usada
    (``source="ferramenta"``); senão vem do catálogo (``source="catálogo"``).
    """
    mat = WORK_MATERIALS.get(material)
    if mat is None:
        raise ValueError(f"Material desconhecido: {material!r}.")
    pt = PASS_TYPES.get(pass_type) or PASS_TYPES["rough"]
    d = max(0.0, float(tool.get("diameter", 0.0) or 0.0))
    z = max(1, int(tool.get("flutes", 1) or 1))
    notes: list[str] = []
    row = next((r for r in (tool.get("cutting_data") or []) if r.get("material") == material), None)
    tm = tool_material or str(tool.get("tool_material", "") or "carbide")
    tm_factor = TOOL_MATERIALS.get(tm, TOOL_MATERIALS["carbide"])[1]
    if row and (float(row.get("rpm", 0) or 0) > 0 or float(row.get("surface_speed", 0) or 0) > 0):
        source = "ferramenta"
        vc = float(row.get("surface_speed", 0.0) or 0.0) or vc_from_rpm(float(row["rpm"]), d)
        fz = float(row.get("feed_per_tooth", 0.0) or 0.0)
        if fz <= 0.0:
            fz = min(mat["fz_max"], mat["fz_ratio"] * d) * pt["fz_factor"]
    else:
        source = "catálogo"
        vc = mat["vc"] * tm_factor * pt["vc_factor"]
        fz = min(mat["fz_max"], max(0.005, mat["fz_ratio"] * d)) * pt["fz_factor"]
    ae_mm = float(ae) if ae is not None else pt["ae"] * d
    ae_mm = min(ae_mm, d) if d > 0 else ae_mm
    ap_mm = pt["ap"] * d * _AP_FACTOR_BY_ISO.get(mat["iso"], 1.0)
    flute = float(tool.get("flute_length", 0.0) or 0.0)
    if flute > 0.0 and ap_mm > flute:
        ap_mm = flute
        notes.append("ap limitado ao comprimento de corte da ferramenta.")
    thin = chip_thinning_factor(ae_mm, d) if pass_type != "drill" else 1.0
    if thin > 1.0 + 1e-6:
        notes.append(f"fz aumentado {thin:.2f}× pelo afinamento de cavaco (ae pequeno).")
    fz_eff = fz * thin
    rpm = rpm_from_vc(vc, d)
    limits = [float(x) for x in (max_rpm, (row or {}).get("max_rpm", 0) or 0) if float(x or 0) > 0]
    if limits and rpm > min(limits):
        rpm = min(limits)
        notes.append(f"Rotação limitada a {rpm:.0f} rpm (ferramenta/máquina); Vc efetiva menor.")
    flutes_feed = 1 if pass_type == "drill" else z
    feed = rpm * fz_eff * flutes_feed
    return {
        "material": material, "pass_type": pass_type, "source": source,
        "vc": round(vc_from_rpm(rpm, d) if d > 0 else vc, 1),
        "rpm": int(round(rpm)), "fz": round(fz_eff, 4), "feed": round(feed, 0),
        "ap": round(ap_mm, 2), "ae": round(ae_mm, 2), "notes": notes,
    }


def recommend_turning(material: str, pass_type: str = "rough", *, diameter: float = 0.0,
                      max_rpm: float = 0.0) -> dict[str, Any]:
    """Torno: Vc constante (G96), avanço por rotação e limite de rotação (G50)."""
    mat = WORK_MATERIALS.get(material)
    if mat is None:
        raise ValueError(f"Material desconhecido: {material!r}.")
    rough = pass_type != "finish"
    vc = mat["vc_turn"] * (1.0 if rough else 1.2)
    f = mat["f_turn"][0 if rough else 1]
    ap = (2.0 if rough else 0.3) * _AP_FACTOR_BY_ISO.get(mat["iso"], 1.0)
    rpm = rpm_from_vc(vc, diameter) if diameter > 0 else 0.0
    if max_rpm and rpm > max_rpm:
        rpm = float(max_rpm)
    return {"material": material, "pass_type": "rough" if rough else "finish",
            "vc": round(vc, 1), "feed_per_rev": f, "depth_of_cut": round(ap, 2),
            "rpm_at_diameter": int(round(rpm)), "max_rpm": int(max_rpm or 0)}


def cutting_row(tool: dict[str, Any], material: str, pass_type: str = "rough", **kw: Any) -> dict[str, Any]:
    """Linha de dados de corte (formato de models.cutting_data) a partir da recomendação."""
    rec = recommend(tool, material, pass_type, **kw)
    return {"material": material, "rpm": rec["rpm"], "feed_per_tooth": rec["fz"],
            "stepdown": rec["ap"], "stepover": rec["ae"], "coolant": "flood",
            "surface_speed": rec["vc"]}


# ---------------------------------------------------------------------------
# Presets de ferramentas de torno (geometria + orientação)
# ---------------------------------------------------------------------------
LATHE_PRESETS: dict[str, dict[str, Any]] = {
    "cnmg_ext_rough": {"label": "Externo desbaste CNMG 120408 (80°, R0,8)", "type": "lathe_external",
                       "insert_shape": "diamond_80", "corner_radius": 0.8, "lead_angle": 95.0,
                       "tip_orientation": 3, "hand": "right"},
    "dnmg_ext_finish": {"label": "Externo acabamento DNMG 150404 (55°, R0,4)", "type": "lathe_external",
                        "insert_shape": "diamond_55", "corner_radius": 0.4, "lead_angle": 93.0,
                        "tip_orientation": 3, "hand": "right"},
    "vbmt_ext_copy": {"label": "Copiar perfil VBMT 160404 (35°, R0,4)", "type": "lathe_external",
                      "insert_shape": "diamond_55", "corner_radius": 0.4, "lead_angle": 93.0,
                      "tip_orientation": 3, "hand": "neutral"},
    "ccmt_int_bore": {"label": "Interno (barra) CCMT 09T304 (80°, R0,4)", "type": "lathe_internal",
                      "insert_shape": "diamond_80", "corner_radius": 0.4, "lead_angle": 95.0,
                      "tip_orientation": 2, "hand": "right", "min_bore_diameter": 16.0},
    "groove_3mm": {"label": "Canal 3 mm (R0,2)", "type": "lathe_groove_tool", "insert_shape": "groove",
                   "width": 3.0, "corner_radius": 0.2, "tip_orientation": 3},
    "partoff_2mm": {"label": "Corte (bedame) 2 mm", "type": "lathe_groove_tool", "insert_shape": "groove",
                    "width": 2.0, "corner_radius": 0.1, "tip_orientation": 3},
    "thread_ext_60": {"label": "Rosca externa 60° (métrica)", "type": "lathe_thread_tool",
                      "insert_shape": "thread", "tip_angle": 60.0, "corner_radius": 0.1,
                      "tip_orientation": 3, "pitch": 1.5},
    "thread_int_60": {"label": "Rosca interna 60° (métrica)", "type": "lathe_thread_tool",
                      "insert_shape": "thread", "tip_angle": 60.0, "corner_radius": 0.1,
                      "tip_orientation": 2, "pitch": 1.5, "min_bore_diameter": 12.0},
}


def lathe_tool_from_preset(preset_id: str, *, number: int = 1, material: str = "mild_steel") -> dict[str, Any]:
    from . import models
    p = LATHE_PRESETS.get(preset_id)
    if p is None:
        raise ValueError(f"Preset de torno desconhecido: {preset_id!r}.")
    tool = models.empty_tool(p["type"])
    tool.update({k: v for k, v in p.items() if k not in ("label",)})
    tool.update({"name": p["label"], "number": int(number), "flutes": 1})
    if p["type"] != "lathe_thread_tool":
        r = recommend_turning(material, "finish" if "finish" in preset_id else "rough")
        tool["cutting_data"] = [{"material": material, "surface_speed": r["vc"], "feed_per_rev": r["feed_per_rev"],
                                 "depth_of_cut": r["depth_of_cut"], "speed_mode": "css", "max_rpm": 3000,
                                 "rpm": 0, "feed_per_tooth": 0.0, "stepdown": r["depth_of_cut"],
                                 "stepover": 0.0, "coolant": "flood"}]
    return models.normalize_tool(tool)


# ---------------------------------------------------------------------------
# Histórico de uso
# ---------------------------------------------------------------------------
MAX_HISTORY_PER_TOOL = 200


def _history_file():
    from .paths import user_data_dir
    return user_data_dir() / "tool_usage.json"


def load_history(*, path: Any = None) -> dict[str, list[dict[str, Any]]]:
    try:
        data = json.loads((path or _history_file()).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def record_usage(tool: dict[str, Any], *, operation_kind: str, material: str = "", rpm: float = 0.0,
                 feed: float = 0.0, cut_seconds: float = 0.0, cut_length: float = 0.0,
                 program: str = "", path: Any = None, when: str | None = None) -> None:
    """Acrescenta um uso da ferramenta (chamado ao gravar o G-code)."""
    key = str(tool.get("id") or tool.get("name") or "")
    if not key:
        return
    hist = load_history(path=path)
    items = hist.setdefault(key, [])
    items.append({
        "when": when or _dt.datetime.now().isoformat(timespec="seconds"),
        "tool": str(tool.get("name", "")), "operation": operation_kind, "material": material,
        "rpm": round(float(rpm or 0.0)), "feed": round(float(feed or 0.0), 1),
        "cut_seconds": round(float(cut_seconds or 0.0), 1), "cut_length": round(float(cut_length or 0.0), 1),
        "program": program,
    })
    del items[:-MAX_HISTORY_PER_TOOL]
    target = path or _history_file()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(hist, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass


def usage_summary(tool: dict[str, Any], *, path: Any = None) -> dict[str, Any]:
    key = str(tool.get("id") or tool.get("name") or "")
    items = load_history(path=path).get(key, [])
    total_s = sum(float(i.get("cut_seconds", 0.0) or 0.0) for i in items)
    by_mat: dict[str, int] = {}
    for i in items:
        if i.get("material"):
            by_mat[i["material"]] = by_mat.get(i["material"], 0) + 1
    return {"uses": len(items), "cut_minutes": round(total_s / 60.0, 1),
            "cut_length_m": round(sum(float(i.get("cut_length", 0.0) or 0.0) for i in items) / 1000.0, 2),
            "materials": by_mat, "last": items[-1] if items else None}


def record_program_usage(operations: Any, program_path: str = "", *, path: Any = None) -> int:
    """Registra no histórico o uso de cada ferramenta do programa gravado. Devolve quantos."""
    import os
    count = 0
    for op in list(operations or []):
        if getattr(op, "Suppressed", False):
            continue
        tool_obj = getattr(op, "Tool", None)
        try:
            tool = tool_obj.Proxy.get_tool_data(tool_obj) if tool_obj is not None else None
        except Exception:
            tool = None
        if not tool:
            continue
        material = ""
        rpm = feed = secs = length = 0.0
        try:
            from . import operation_params as opp
            params = opp.merge_parameters(op.Proxy.get_parameters(op))
            material = str(params.get("cutting", {}).get("material", "") or "")
            rpm = float(opp.effective_rpm(params, tool))
            feed = float(opp.effective_feed_rate(params, tool))
        except Exception:
            pass
        try:
            from .times import estimate_operation_time
            est = estimate_operation_time(op)
            secs = float(est.get("cut_seconds", 0.0) or 0.0)
        except Exception:
            pass
        try:
            from .toolpath import operation_toolpath
            length = float(operation_toolpath(op).get("cut_length", 0.0) or 0.0)
        except Exception:
            pass
        record_usage(tool, operation_kind=str(getattr(op, "Kind", "") or ""), material=material, rpm=rpm,
                     feed=feed, cut_seconds=secs, cut_length=length,
                     program=os.path.basename(str(program_path or "")), path=path)
        count += 1
    return count
