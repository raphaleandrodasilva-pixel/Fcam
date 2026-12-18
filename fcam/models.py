"""Modelo de ferramenta: tipos, materiais, normalização e validação.

Ferramentas são dicionários simples (serializáveis em JSON). Este módulo é
puro Python e é a única fonte das regras de geometria e dos dados de corte.
"""

from __future__ import annotations

import copy
import math
import uuid
from typing import Any, Iterable

LIBRARY_FORMAT = "fcam-tools"
LIBRARY_VERSION = 1
MAX_TOOL_NUMBER = 9999

CATEGORIES: list[dict[str, str]] = [
    {"key": "milling", "label": "Fresamento", "color": "#2F8CFF"},
    {"key": "drilling", "label": "Furação", "color": "#2EC4B6"},
    {"key": "threading", "label": "Rosqueamento", "color": "#9B7BFF"},
    {"key": "turning", "label": "Torneamento", "color": "#FF9A3C"},
    {"key": "wire", "label": "Fio", "color": "#3DDC97"},
]
CATEGORY_BY_KEY = {c["key"]: c for c in CATEGORIES}

# Campos de geometria que cada tipo usa no formulário.
_MILL_FIELDS = [
    "diameter",
    "corner_radius",
    "flute_length",
    "overall_length",
    "shank_diameter",
    "flutes",
    "neck_diameter",
    "neck_length",
]

_LATHE_FIELDS = [
    "diameter",
    "corner_radius",
    "tip_angle",
    "lead_angle",
    "width",
    "min_bore_diameter",
    "insert_shape",
    "hand",
    "tip_orientation",
    "flute_length",
    "overall_length",
    "shank_diameter",
    "flutes",
    "offset_number",
]

TOOL_TYPES: dict[str, dict[str, Any]] = {
    "flat_end_mill": {
        "label": "Fresa de topo reta",
        "category": "milling",
        "icon": "mill_contour",
        "fields": _MILL_FIELDS,
        "defaults": {"corner_radius": 0.0, "flutes": 4, "tip_angle": 90.0},
    },
    "ball_end_mill": {
        "label": "Fresa de topo esférica",
        "category": "milling",
        "icon": "mill_pocket",
        "fields": _MILL_FIELDS,
        "defaults": {"flutes": 2, "tip_angle": 90.0},
        "ball": True,
    },
    "bull_nose_end_mill": {
        "label": "Fresa de canto arredondado",
        "category": "milling",
        "icon": "mill_contour",
        "fields": _MILL_FIELDS,
        "defaults": {"corner_radius": 1.0, "flutes": 4, "tip_angle": 90.0},
    },
    "chamfer_mill": {
        "label": "Fresa de chanfro",
        "category": "milling",
        "icon": "mill_chamfer",
        "fields": [
            "diameter",
            "tip_angle",
            "flute_length",
            "overall_length",
            "shank_diameter",
            "flutes",
        ],
        "defaults": {"tip_angle": 90.0, "flutes": 4},
    },
    "drill": {
        "label": "Broca",
        "category": "drilling",
        "icon": "mill_drill",
        "fields": [
            "diameter",
            "tip_angle",
            "flute_length",
            "overall_length",
            "shank_diameter",
            "flutes",
        ],
        "defaults": {"tip_angle": 118.0, "flutes": 2},
    },
    "tap": {
        "label": "Macho",
        "category": "threading",
        "icon": "mill_drill",
        "fields": [
            "diameter",
            "pitch",
            "flute_length",
            "overall_length",
            "shank_diameter",
            "flutes",
        ],
        "defaults": {"pitch": 1.0, "flutes": 3},
    },
    "thread_mill": {
        "label": "Fresa para rosca",
        "category": "threading",
        "icon": "mill_drill",
        "fields": [
            "diameter",
            "pitch",
            "flute_length",
            "overall_length",
            "shank_diameter",
            "flutes",
        ],
        "defaults": {"pitch": 1.0, "flutes": 4},
    },
    "lathe_external": {
        "label": "Torno externo",
        "category": "turning",
        "icon": "lathe_profile",
        "fields": _LATHE_FIELDS,
        "defaults": {"corner_radius": 0.4, "tip_angle": 80.0, "lead_angle": 90.0,
                     "width": 0.0, "min_bore_diameter": 0.0, "flute_length": 60.0,
                     "overall_length": 120.0, "shank_diameter": 20.0, "flutes": 1,
                     "tip_orientation": 3},
    },
    "lathe_internal": {
        "label": "Torno interno (barra)",
        "category": "turning",
        "icon": "lathe_face",
        "fields": _LATHE_FIELDS,
        "defaults": {"diameter": 8.0, "corner_radius": 0.4, "tip_angle": 80.0,
                     "lead_angle": 90.0, "width": 0.0, "min_bore_diameter": 16.0,
                     "flute_length": 60.0, "overall_length": 140.0, "shank_diameter": 16.0,
                     "flutes": 1, "tip_orientation": 2, "hand": "left"},
    },
    "lathe_groove_tool": {
        "label": "Canal / corte (torno)",
        "category": "turning",
        "icon": "lathe_groove",
        "fields": _LATHE_FIELDS,
        "defaults": {"diameter": 3.0, "corner_radius": 0.2, "tip_angle": 90.0,
                     "lead_angle": 90.0, "width": 3.0, "min_bore_diameter": 0.0,
                     "flute_length": 20.0, "overall_length": 120.0, "shank_diameter": 16.0,
                     "flutes": 1, "tip_orientation": 3},
    },
    "lathe_thread_tool": {
        "label": "Rosca (torno)",
        "category": "turning",
        "icon": "lathe_thread",
        "fields": _LATHE_FIELDS,
        "defaults": {"diameter": 6.0, "corner_radius": 0.1, "tip_angle": 60.0,
                     "lead_angle": 90.0, "width": 0.0, "min_bore_diameter": 0.0,
                     "flute_length": 30.0, "overall_length": 120.0, "shank_diameter": 16.0,
                     "flutes": 1, "tip_orientation": 3, "pitch": 1.5},
    },
    "lathe_center_drill": {
        "label": "Broca de centro (torno)",
        "category": "turning",
        "icon": "mill_drill",
        "fields": _LATHE_FIELDS,
        "defaults": {"diameter": 4.0, "corner_radius": 0.0, "tip_angle": 90.0,
                     "lead_angle": 90.0, "width": 0.0, "min_bore_diameter": 0.0,
                     "flute_length": 20.0, "overall_length": 80.0, "shank_diameter": 8.0,
                     "flutes": 2, "tip_orientation": 3},
    },
    "wire": {
        "label": "Fio (erosão)",
        "category": "wire",
        "icon": "wire_contour",
        "fields": ["diameter", "flute_length", "overall_length", "shank_diameter"],
        "defaults": {"diameter": 0.25, "flute_length": 20.0, "overall_length": 60.0,
                     "shank_diameter": 0.25},
    },
}

MATERIALS: dict[str, str] = {
    "aluminium_6061": "Alumínio 6061",
    "mild_steel": "Aço carbono",
    "stainless_304": "Aço inox 304",
    "cast_iron": "Ferro fundido",
    "brass": "Latão",
    "plastics_pom": "POM",
    "acrylic": "Acrílico",
    "hdpe": "HDPE",
    "softwood": "Madeira macia",
    "hardwood": "Madeira dura",
    "mdf": "MDF",
    "copper": "Cobre",
}

# Códigos M (liga, desliga) emitidos pelo pós Fanuc para cada refrigeração.
COOLANT_M_CODES: dict[str, tuple[str, str]] = {
    "off": ("", ""),
    "flood": ("M08", "M09"),
    "mist": ("M07", "M09"),
    "air": ("M07", "M09"),
    "through_tool": ("M08", "M09"),
}

COOLANTS: dict[str, str] = {
    "off": "Sem refrigeração",
    "flood": "Inundação (M08)",
    "mist": "Névoa",
    "air": "Ar comprimido (M07)",
    "through_tool": "Pela ferramenta",
}

DEFAULT_CUTTING_ROW: dict[str, Any] = {
    "material": "aluminium_6061",
    "rpm": 6000,
    "feed_per_tooth": 0.04,
    "stepdown": 2.0,
    "stepover": 0.0,
    "coolant": "flood",
}

TOOL_TEMPLATE: dict[str, Any] = {
    "id": "",
    "name": "",
    "number": 1,
    "type": "flat_end_mill",
    "vendor": "",
    "product_code": "",
    "description": "",
    "notes": "",
    "favorite": False,
    "diameter": 6.0,
    "corner_radius": 0.0,
    "flute_length": 16.0,
    "overall_length": 55.0,
    "shank_diameter": 6.0,
    "flutes": 4,
    "tip_angle": 90.0,
    "neck_diameter": 0.0,
    "neck_length": 0.0,
    "pitch": 1.0,
    "insert_shape": "diamond_80",
    "lead_angle": 90.0,
    "hand": "right",
    "tip_orientation": 3,
    "width": 0.0,
    "min_bore_diameter": 0.0,
    "offset_number": 0,
    "holder": {"name": "", "diameter": 0.0, "length": 0.0, "gauge_length": 0.0},
    "cutting_data": [],
}

_NUMERIC_FIELDS = (
    "diameter",
    "corner_radius",
    "flute_length",
    "overall_length",
    "shank_diameter",
    "tip_angle",
    "neck_diameter",
    "neck_length",
    "pitch",
    "lead_angle",
    "width",
    "min_bore_diameter",
)
_INT_FIELDS = ("number", "flutes", "tip_orientation", "offset_number")
_HOLDER_NUMERIC = ("diameter", "length", "gauge_length")


class ToolValidationError(ValueError):
    """Erro de validação de uma ferramenta, com todas as mensagens."""

    def __init__(self, errors: Iterable[str]):
        self.errors = list(errors)
        super().__init__("\n".join(self.errors))


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number):
        return default
    return number


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return default


def new_tool_id() -> str:
    return uuid.uuid4().hex


def tool_category(tool: dict[str, Any]) -> str:
    spec = TOOL_TYPES.get(str(tool.get("type", "")), {})
    return str(spec.get("category", "milling"))


def tool_type_label(tool: dict[str, Any]) -> str:
    spec = TOOL_TYPES.get(str(tool.get("type", "")), {})
    return str(spec.get("label", tool.get("type", "?")))


def tool_icon_name(tool: dict[str, Any]) -> str:
    spec = TOOL_TYPES.get(str(tool.get("type", "")), {})
    return str(spec.get("icon", "fcam_tool"))


def empty_tool(tool_type: str = "flat_end_mill") -> dict[str, Any]:
    """Ferramenta nova, ainda sem id, com valores iniciais coerentes."""
    if tool_type not in TOOL_TYPES:
        tool_type = "flat_end_mill"
    tool = copy.deepcopy(TOOL_TEMPLATE)
    spec = TOOL_TYPES[tool_type]
    tool["type"] = tool_type
    for key, value in spec.get("defaults", {}).items():
        tool[key] = value
    diameter = tool["diameter"]
    if spec.get("ball"):
        tool["corner_radius"] = diameter / 2.0
    if tool_type == "bull_nose_end_mill":
        tool["corner_radius"] = min(tool["corner_radius"], diameter / 2.0)
    return tool


def normalize_tool(data: dict[str, Any]) -> dict[str, Any]:
    """Completa campos ausentes e converte tipos, sem julgar valores."""
    if not isinstance(data, dict):
        raise ToolValidationError(["A ferramenta precisa ser um objeto."])
    tool = copy.deepcopy(TOOL_TEMPLATE)
    for key, value in data.items():
        if key in tool or key in ("holder", "cutting_data"):
            tool[key] = copy.deepcopy(value)

    tool_type = str(tool.get("type", "flat_end_mill"))
    tool["type"] = tool_type
    tool["name"] = str(tool.get("name", "")).strip()
    tool["vendor"] = str(tool.get("vendor", "") or "").strip()
    tool["product_code"] = str(tool.get("product_code", "") or "").strip()
    tool["description"] = str(tool.get("description", "") or "").strip()
    tool["notes"] = str(tool.get("notes", "") or "").strip()
    tool["favorite"] = bool(tool.get("favorite", False))
    tool["id"] = str(tool.get("id", "") or "")
    tool["insert_shape"] = str(tool.get("insert_shape", "diamond_80") or "diamond_80")
    tool["hand"] = str(tool.get("hand", "right") or "right")

    for key in _NUMERIC_FIELDS:
        tool[key] = _as_float(tool.get(key), 0.0)
    for key in _INT_FIELDS:
        tool[key] = _as_int(tool.get(key), 0)

    holder = tool.get("holder")
    if not isinstance(holder, dict):
        holder = {}
    normalized_holder = {
        "name": str(holder.get("name", "") or "").strip(),
        "diameter": _as_float(holder.get("diameter"), 0.0),
        "length": _as_float(holder.get("length"), 0.0),
        "gauge_length": _as_float(holder.get("gauge_length"), 0.0),
    }
    tool["holder"] = normalized_holder

    rows = tool.get("cutting_data")
    if not isinstance(rows, list):
        rows = []
    normalized_rows = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        normalized_rows.append(
            {
                "material": str(row.get("material", "aluminium_6061") or ""),
                "rpm": max(0, _as_int(row.get("rpm"), 0)),
                "feed_per_tooth": max(0.0, _as_float(row.get("feed_per_tooth"), 0.0)),
                "stepdown": max(0.0, _as_float(row.get("stepdown"), 0.0)),
                "stepover": max(0.0, _as_float(row.get("stepover"), 0.0)),
                "coolant": str(row.get("coolant", "flood") or "off"),
                "surface_speed": max(0.0, _as_float(row.get("surface_speed"), 0.0)),
                "feed_per_rev": max(0.0, _as_float(row.get("feed_per_rev"), 0.0)),
                "max_rpm": max(0, _as_int(row.get("max_rpm"), 0)),
                "depth_of_cut": max(0.0, _as_float(row.get("depth_of_cut"), 0.0)),
                "speed_mode": str(row.get("speed_mode", "css") or "css"),
                "rpm": max(0, _as_int(row.get("rpm"), 0)),
            }
        )
    tool["cutting_data"] = normalized_rows

    spec = TOOL_TYPES.get(tool_type)
    if spec and spec.get("ball"):
        # Fresa esférica tem raio de canto igual ao raio da ferramenta.
        tool["corner_radius"] = tool["diameter"] / 2.0
    elif "corner_radius" not in (spec.get("fields", []) if spec else []):
        tool["corner_radius"] = 0.0

    return tool


def validate_tool(tool: dict[str, Any]) -> list[str]:
    """Valida uma ferramenta já normalizada e devolve as mensagens de erro."""
    errors: list[str] = []
    tool_type = tool.get("type")
    spec = TOOL_TYPES.get(str(tool_type))
    if spec is None:
        errors.append(f"Tipo de ferramenta desconhecido: {tool_type!r}.")
        return errors

    if not str(tool.get("name", "")).strip():
        errors.append("O nome da ferramenta é obrigatório.")
    number = tool.get("number")
    if not isinstance(number, int) or not (1 <= number <= MAX_TOOL_NUMBER):
        errors.append(f"O número da ferramenta precisa estar entre 1 e {MAX_TOOL_NUMBER}.")

    diameter = float(tool.get("diameter", 0.0))
    if diameter <= 0.0:
        errors.append("O diâmetro precisa ser maior que zero.")

    fields = set(spec.get("fields", []))
    if "corner_radius" in fields:
        radius = float(tool.get("corner_radius", 0.0))
        if radius < 0.0:
            errors.append("O raio de canto não pode ser negativo.")
        if radius > diameter / 2.0 + 1e-9:
            errors.append("O raio de canto não pode ser maior que o raio da ferramenta.")
        if spec.get("ball") and diameter > 0 and abs(radius - diameter / 2.0) > 1e-6:
            errors.append("Na fresa esférica o raio de canto é igual ao raio da ferramenta.")

    flute_length = float(tool.get("flute_length", 0.0))
    overall_length = float(tool.get("overall_length", 0.0))
    if flute_length <= 0.0:
        errors.append("O comprimento de corte precisa ser maior que zero.")
    if overall_length <= 0.0:
        errors.append("O comprimento total precisa ser maior que zero.")
    if flute_length > 0.0 and overall_length > 0.0 and flute_length > overall_length + 1e-9:
        errors.append("O comprimento de corte não pode ser maior que o comprimento total.")
    if float(tool.get("shank_diameter", 0.0)) <= 0.0:
        errors.append("O diâmetro da haste precisa ser maior que zero.")

    flutes = tool.get("flutes")
    if not isinstance(flutes, int) or not (1 <= flutes <= 12):
        errors.append("O número de canais precisa estar entre 1 e 12.")

    if "tip_angle" in fields:
        angle = float(tool.get("tip_angle", 0.0))
        if not (10.0 <= angle <= 180.0):
            errors.append("O ângulo da ponta precisa estar entre 10° e 180°.")
    if "pitch" in fields and float(tool.get("pitch", 0.0)) <= 0.0:
        errors.append("O passo da rosca precisa ser maior que zero.")
    if spec.get("category") == "turning":
        if float(tool.get("corner_radius", 0.0)) < 0.0:
            errors.append("O raio de ponta não pode ser negativo.")
        if not (10.0 <= float(tool.get("tip_angle", 60.0)) <= 180.0):
            errors.append("O ângulo de ponta precisa estar entre 10° e 180°.")
        if not (0.0 < float(tool.get("lead_angle", 90.0)) <= 180.0):
            errors.append("O ângulo de posição precisa estar entre 0° e 180°.")
        if int(tool.get("tip_orientation", 3)) not in range(1, 10):
            errors.append("A orientação da ponta precisa estar entre 1 e 9.")
        if tool.get("hand") not in ("right", "left", "neutral"):
            errors.append("A mão da ferramenta de torno precisa ser direita, esquerda ou neutra.")
        if float(tool.get("width", 0.0)) < 0.0 or float(tool.get("min_bore_diameter", 0.0)) < 0.0:
            errors.append("Largura e diâmetro mínimo da barra não podem ser negativos.")
        if tool.get("type") == "lathe_groove_tool" and float(tool.get("width", 0.0)) <= 0.0:
            errors.append("A ferramenta de canal/corte precisa de largura maior que zero.")

    if "neck_diameter" in fields:
        neck_d = float(tool.get("neck_diameter", 0.0))
        neck_l = float(tool.get("neck_length", 0.0))
        if neck_d < 0.0 or neck_l < 0.0:
            errors.append("As dimensões do pescoço não podem ser negativas.")
        if neck_d > 0.0:
            if neck_l <= 0.0:
                errors.append("Informe o comprimento do pescoço ou zere o diâmetro do pescoço.")
            if diameter > 0.0 and neck_d >= diameter:
                errors.append("O pescoço precisa ser mais fino que a ferramenta.")

    holder = tool.get("holder") or {}
    for key in ("diameter", "length", "gauge_length"):
        if float(holder.get(key, 0.0)) < 0.0:
            errors.append("As dimensões do suporte não podem ser negativas.")
    if float(holder.get("diameter", 0.0)) > 0.0 and float(holder.get("length", 0.0)) <= 0.0:
        errors.append("Informe o comprimento do suporte ou zere o diâmetro do suporte.")

    for index, row in enumerate(tool.get("cutting_data", []), start=1):
        if row.get("material") not in MATERIALS:
            errors.append(f"Linha {index} dos dados de corte: material desconhecido.")
        if row.get("coolant") not in COOLANTS:
            errors.append(f"Linha {index} dos dados de corte: refrigeração desconhecida.")
        if int(row.get("rpm", 0)) < 0:
            errors.append(f"Linha {index} dos dados de corte: rotação negativa.")
        for key, label in (
            ("feed_per_tooth", "avanço por dente"),
            ("stepdown", "profundidade"),
            ("stepover", "passo lateral"),
            ("surface_speed", "velocidade de corte"),
            ("feed_per_rev", "avanço por rotação"),
            ("depth_of_cut", "profundidade de corte"),
        ):
            if float(row.get(key, 0.0)) < 0.0:
                errors.append(f"Linha {index} dos dados de corte: {label} negativo.")
    return errors


def tool_warnings(tool: dict[str, Any]) -> list[str]:
    """Avisos que não impedem salvar, mas o usuário deve ver."""
    warnings: list[str] = []
    if not tool.get("cutting_data"):
        warnings.append("Sem dados de corte cadastrados.")
    if float(tool.get("diameter", 0.0)) > float(tool.get("shank_diameter", 0.0)) + 1e-9 and not (
        float(tool.get("neck_diameter", 0.0)) > 0.0
    ):
        warnings.append("A haste é mais fina que o diâmetro de corte; verifique o pescoço.")
    holder = tool.get("holder") or {}
    gauge = float(holder.get("gauge_length", 0.0))
    overall = float(tool.get("overall_length", 0.0))
    if gauge > 0.0 and overall > 0.0 and gauge > overall:
        warnings.append("A projeção do suporte é maior que o comprimento total da ferramenta.")
    return warnings


def check_unique(
    tool: dict[str, Any],
    existing: Iterable[dict[str, Any]],
    *,
    ignore_id: str | None = None,
) -> list[str]:
    errors: list[str] = []
    name = str(tool.get("name", "")).strip().casefold()
    number = tool.get("number")
    own_id = ignore_id if ignore_id is not None else tool.get("id")
    for other in existing:
        if own_id and other.get("id") == own_id:
            continue
        if name and str(other.get("name", "")).strip().casefold() == name:
            errors.append(f'Já existe uma ferramenta chamada "{other.get("name", "")}".')
        if number == other.get("number"):
            errors.append(
                f'O número T{int(number):02d} já é usado por "{other.get("name", "")}".'
            )
    return errors
