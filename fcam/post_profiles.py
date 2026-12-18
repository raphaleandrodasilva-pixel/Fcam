"""Catálogo de perfis de máquina/pós-processador do Fcam.

Cada perfil declara o motor de emissão (Fanuc nativo do Fcam ou script de
pós-processamento do FreeCAD CAM), as famílias de usinagem e unidades que
suporta e capacidades adicionais. Recursos não suportados são bloqueados antes
de emitir G-code.
"""

from __future__ import annotations

from typing import Any

DEFAULT_PROFILE = "fanuc"

# id -> especificação imutável (use dict(...) ao consumir/alterar).
PROFILES: dict[str, dict[str, Any]] = {
    "fanuc": {
        "id": "fanuc",
        "label": "Fanuc / Fcam nativo (fresa, torno e fio)",
        "engine": "native",
        "script": "",
        "families": ("milling", "turning", "wire"),
        "units": ("mm", "in"),
        "tilt": False,          # G68.2/rotativos não são inventados sem perfil dedicado
        "wcs_rotation": True,   # rotação de WCS compensada em coordenadas (sem arcos)
        "arcs": ("G17", "G18", "G19"),
        "cycles": True,
        "description": (
            "Pós nativo Fcam com validação de emissão, WCS por Setup, ciclos de furação, "
            "arcos por plano e unidades mm/polegada."
        ),
    },
    "grbl": {
        "id": "grbl",
        "label": "GRBL — FreeCAD CAM",
        "engine": "freecad",
        "script": "grbl",
        "families": ("milling",),
        "units": ("mm",),
        "tilt": False,
        "wcs_rotation": False,
        "arcs": ("G17",),
        "cycles": False,
        "description": "Script grbl_post do FreeCAD CAM (fresamento, mm).",
    },
    "linuxcnc": {
        "id": "linuxcnc",
        "label": "LinuxCNC — FreeCAD CAM",
        "engine": "freecad",
        "script": "linuxcnc",
        "families": ("milling",),
        "units": ("mm",),
        "tilt": False,
        "wcs_rotation": False,
        "arcs": ("G17",),
        "cycles": False,
        "description": "Script linuxcnc_post do FreeCAD CAM (fresamento, mm).",
    },
    "mach3_mach4": {
        "id": "mach3_mach4",
        "label": "Mach3/Mach4 — FreeCAD CAM",
        "engine": "freecad",
        "script": "mach3_mach4",
        "families": ("milling",),
        "units": ("mm",),
        "tilt": False,
        "wcs_rotation": False,
        "arcs": ("G17",),
        "cycles": False,
        "description": "Script mach3_mach4_post do FreeCAD CAM (fresamento, mm).",
    },
    "heidenhain": {
        "id": "heidenhain",
        "label": "Heidenhain — FreeCAD CAM",
        "engine": "freecad",
        "script": "heidenhain",
        "families": ("milling",),
        "units": ("mm",),
        "tilt": False,
        "wcs_rotation": False,
        "arcs": ("G17",),
        "cycles": False,
        "description": "Script heidenhain_post do FreeCAD CAM (fresamento, mm).",
    },
}

PROFILE_ORDER = ("fanuc", "grbl", "linuxcnc", "mach3_mach4", "heidenhain")


def normalize_profile(value: Any, default: str = DEFAULT_PROFILE) -> str:
    text = str(value or "").strip().lower()
    if not text:
        text = default
    if text not in PROFILES:
        raise ValueError(
            f"Pós-processador desconhecido: {value!r}. Disponíveis: {', '.join(PROFILE_ORDER)}."
        )
    return text


def get_profile(profile_id: Any) -> dict[str, Any]:
    try:
        pid = normalize_profile(profile_id)
    except ValueError as exc:
        raise KeyError(str(exc)) from exc
    return dict(PROFILES[pid])


def profile_for_setup(setup: Any) -> dict[str, Any]:
    raw = getattr(setup, "PostProcessor", DEFAULT_PROFILE) if setup is not None else DEFAULT_PROFILE
    try:
        pid = normalize_profile(raw)
    except ValueError as exc:
        raise KeyError(str(exc)) from exc
    return dict(PROFILES[pid])


def profile_supports_setup(profile: dict[str, Any], operation_type: Any) -> bool:
    op_type = str(operation_type or "Milling")
    families = tuple(profile.get("families") or ())
    if op_type == "Milling":
        return "milling" in families
    if op_type == "Turning":
        return "turning" in families
    if op_type == "Wire":
        return "wire" in families
    if op_type == "MillTurn":
        return "milling" in families and "turning" in families
    return False


def profile_supports_family(profile: dict[str, Any], family: Any) -> bool:
    return str(family or "milling") in tuple(profile.get("families") or ())


def choices_for_operation_type(operation_type: Any) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for pid in PROFILE_ORDER:
        prof = PROFILES[pid]
        if profile_supports_setup(prof, operation_type):
            out.append((pid, str(prof["label"])))
    if not out:
        out.append((DEFAULT_PROFILE, str(PROFILES[DEFAULT_PROFILE]["label"])))
    return out


def validate_profile_for_setup(profile_id: Any, operation_type: Any, unit: Any = None) -> dict[str, Any]:
    try:
        profile = get_profile(profile_id)
    except KeyError as exc:
        raise ValueError(str(exc)) from exc
    if not profile_supports_setup(profile, operation_type):
        raise ValueError(
            f"O pós-processador '{profile['label']}' não suporta o Setup {operation_type!r}. "
            f"Famílias suportadas: {', '.join(profile.get('families') or ())}."
        )
    if unit is not None:
        unit_s = str(unit or "mm").strip().lower()
        if unit_s not in tuple(profile.get("units") or ()):
            raise ValueError(
                f"O pós-processador '{profile['label']}' não suporta a unidade {unit_s!r}. "
                f"Unidades suportadas: {', '.join(profile.get('units') or ())}."
            )
    return profile


def profile_label(profile_id: Any) -> str:
    try:
        return str(get_profile(profile_id).get("label") or profile_id)
    except KeyError:
        return str(profile_id or DEFAULT_PROFILE)


def list_profiles() -> list[dict[str, Any]]:
    return [dict(PROFILES[pid]) for pid in PROFILE_ORDER]
