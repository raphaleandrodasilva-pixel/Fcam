"""Cadastro de máquinas CNC (camada Application).

A máquina é o objeto que liga o Setup ao pós e às checagens de segurança:
tipo (fresa/torno/fio), eixos, cursos, limites de rotação/avanço, trocador
(magazine ou torre), sistemas de coordenadas disponíveis, posição/tempo de
troca, pós associado e parâmetros de segurança.

O Setup guarda o nome (ou id) da máquina no campo "Máquina". Texto que não
corresponde a nenhuma máquina cadastrada continua aceito (só descritivo).
Arquivo do usuário: <dados do FCam>/machines.json.
"""

from __future__ import annotations

import copy
import json
import math
import re
from typing import Any

MACHINE_TYPES = {"mill": "Centro de usinagem / fresadora", "lathe": "Torno CNC", "wire": "Eletroerosão a fio"}
CHANGER_TYPES = {"manual": "Manual", "magazine": "Magazine", "turret": "Torre"}
LINEAR_AXES = ("X", "Y", "Z")
ROTARY_AXES = ("A", "B", "C")
ALL_WCS = tuple(f"G{n}" for n in range(54, 60))

DEFAULT_MACHINE: dict[str, Any] = {
    "id": "",
    "name": "",
    "type": "mill",
    "axes": 3,
    "travel": {"X": [0.0, 0.0], "Y": [0.0, 0.0], "Z": [0.0, 0.0]},   # [0,0] = sem limite
    "rotary": {},                       # {"A": [-120, 120]} em graus
    "max_rpm": 0,                       # 0 = sem limite
    "max_feed": 0.0,                    # mm/min, 0 = sem limite
    "rapid_feed": 0.0,                  # mm/min (estimativa de tempo)
    "tool_changer": {"type": "magazine", "capacity": 0, "change_time": 0.0,
                     "change_position": {"X": None, "Y": None, "Z": None}},
    "wcs": list(ALL_WCS),
    "post_profile": "",
    "safety": {"safe_z": None, "home_before_change": True, "max_tool_length": 0.0,
               "max_tool_diameter": 0.0},
    "notes": "",
}


class MachineError(ValueError):
    """Cadastro de máquina inválido."""


def _f(v: Any, default: float = 0.0) -> float:
    try:
        x = float(v)
        return x if math.isfinite(x) else default
    except (TypeError, ValueError):
        return default


def _opt(v: Any) -> float | None:
    if v is None or v == "":
        return None
    try:
        x = float(v)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", str(name or "").strip().lower()).strip("_")
    return s or "maquina"


def normalize_machine(data: dict[str, Any] | None) -> dict[str, Any]:
    """Completa com os padrões e converte tipos (nunca levanta exceção)."""
    m = copy.deepcopy(DEFAULT_MACHINE)
    src = data if isinstance(data, dict) else {}
    m["name"] = str(src.get("name", "") or "").strip()
    m["id"] = str(src.get("id", "") or "").strip() or slug(m["name"])
    m["type"] = src.get("type") if src.get("type") in MACHINE_TYPES else "mill"
    m["axes"] = max(2, min(9, int(_f(src.get("axes"), 3 if m["type"] != "lathe" else 2)) or 3))
    travel = src.get("travel") if isinstance(src.get("travel"), dict) else {}
    for ax in LINEAR_AXES:
        span = travel.get(ax) or travel.get(ax.lower())
        if isinstance(span, dict):
            span = [span.get("min"), span.get("max")]
        if isinstance(span, (list, tuple)) and len(span) == 2:
            m["travel"][ax] = [_f(span[0]), _f(span[1])]
    rotary = src.get("rotary") if isinstance(src.get("rotary"), dict) else {}
    m["rotary"] = {}
    for ax in ROTARY_AXES:
        span = rotary.get(ax) or rotary.get(ax.lower())
        if isinstance(span, (list, tuple)) and len(span) == 2:
            m["rotary"][ax] = [_f(span[0]), _f(span[1])]
    m["max_rpm"] = max(0, int(_f(src.get("max_rpm"))))
    m["max_feed"] = max(0.0, _f(src.get("max_feed")))
    m["rapid_feed"] = max(0.0, _f(src.get("rapid_feed")))
    tc = src.get("tool_changer") if isinstance(src.get("tool_changer"), dict) else {}
    m["tool_changer"]["type"] = tc.get("type") if tc.get("type") in CHANGER_TYPES else (
        "turret" if m["type"] == "lathe" else "magazine")
    m["tool_changer"]["capacity"] = max(0, int(_f(tc.get("capacity"))))
    m["tool_changer"]["change_time"] = max(0.0, _f(tc.get("change_time")))
    pos = tc.get("change_position") if isinstance(tc.get("change_position"), dict) else {}
    m["tool_changer"]["change_position"] = {ax: _opt(pos.get(ax)) for ax in LINEAR_AXES}
    wcs = src.get("wcs")
    if isinstance(wcs, (list, tuple)):
        m["wcs"] = [str(w).strip().upper() for w in wcs if str(w).strip()]
    m["post_profile"] = str(src.get("post_profile", "") or "")
    sf = src.get("safety") if isinstance(src.get("safety"), dict) else {}
    m["safety"] = {
        "safe_z": _opt(sf.get("safe_z")),
        "home_before_change": bool(sf.get("home_before_change", True)),
        "max_tool_length": max(0.0, _f(sf.get("max_tool_length"))),
        "max_tool_diameter": max(0.0, _f(sf.get("max_tool_diameter"))),
    }
    m["notes"] = str(src.get("notes", "") or "")
    return m


def validate_machine(data: dict[str, Any]) -> list[str]:
    """Erros do cadastro (lista vazia = válido)."""
    m = normalize_machine(data)
    errors: list[str] = []
    if not m["name"]:
        errors.append("Informe o nome da máquina.")
    for ax, (lo, hi) in m["travel"].items():
        if lo > hi:
            errors.append(f"Curso do eixo {ax}: mínimo maior que o máximo.")
    for ax, (lo, hi) in m["rotary"].items():
        if lo > hi:
            errors.append(f"Rotação do eixo {ax}: mínimo maior que o máximo.")
    if m["type"] == "lathe" and m["rotary"]:
        pass  # eixo C em torno é permitido
    if m["axes"] < 3 + len(m["rotary"]) and m["type"] == "mill":
        errors.append("Número de eixos menor que os eixos lineares + rotativos cadastrados.")
    bad = [w for w in m["wcs"] if not re.fullmatch(r"G5[4-9](\.1 ?P\d+)?|G54\.1P\d+", w)]
    if bad:
        errors.append(f"Sistema(s) de coordenadas inválido(s): {', '.join(bad)}.")
    if m["post_profile"]:
        try:
            from .post_profiles import all_profiles
            if m["post_profile"] not in all_profiles():
                errors.append(f"Pós '{m['post_profile']}' não existe.")
        except Exception:
            pass
    return errors


def travel_limits(machine: dict[str, Any] | None) -> dict[str, tuple[float, float]]:
    """Cursos efetivos (eixos com [0,0] ficam sem limite)."""
    if not machine:
        return {}
    out = {}
    for ax, (lo, hi) in normalize_machine(machine)["travel"].items():
        if not (abs(lo) < 1e-12 and abs(hi) < 1e-12):
            out[ax] = (float(lo), float(hi))
    return out


# ---------------------------------------------------------------------------
# Armazenamento
# ---------------------------------------------------------------------------
_CACHE: list[dict[str, Any]] | None = None


def _user_file():
    from .paths import user_data_dir
    return user_data_dir() / "machines.json"


def load_machines(*, path: Any = None) -> list[dict[str, Any]]:
    global _CACHE
    if path is None and _CACHE is not None:
        return copy.deepcopy(_CACHE)
    try:
        raw = json.loads((path or _user_file()).read_text(encoding="utf-8"))
    except Exception:
        raw = []
    items = [normalize_machine(it) for it in (raw if isinstance(raw, list) else []) if isinstance(it, dict)]
    if path is None:
        _CACHE = copy.deepcopy(items)
    return items


def save_machines(items: list[dict[str, Any]], *, path: Any = None) -> None:
    global _CACHE
    norm = [normalize_machine(it) for it in items]
    ids = [m["id"] for m in norm]
    if len(set(ids)) != len(ids):
        raise MachineError("Há máquinas com o mesmo identificador.")
    for m in norm:
        errs = validate_machine(m)
        if errs:
            raise MachineError(f"{m['name'] or m['id']}: {errs[0]}")
    target = path or _user_file()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(norm, ensure_ascii=False, indent=2), encoding="utf-8")
    if path is None:
        _CACHE = copy.deepcopy(norm)


def find_machine(key: Any, machines: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
    """Procura por id ou nome (sem diferenciar maiúsculas)."""
    k = str(key or "").strip().lower()
    if not k:
        return None
    for m in (machines if machines is not None else load_machines()):
        if m["id"].lower() == k or m["name"].lower() == k:
            return m
    return None


def machine_for_setup(setup: Any, machines: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
    return find_machine(getattr(setup, "Machine", "") if setup is not None else "", machines)


# ---------------------------------------------------------------------------
# Checagens usadas pelo pós
# ---------------------------------------------------------------------------
def check_operation(machine: dict[str, Any] | None, *, family: str, rpm: float = 0.0,
                    feed: float = 0.0, tool: dict[str, Any] | None = None,
                    wcs: str = "") -> tuple[list[str], list[str]]:
    """(erros, avisos) da operação contra a máquina."""
    errors: list[str] = []
    warns: list[str] = []
    if not machine:
        return errors, warns
    m = normalize_machine(machine)
    fam_type = {"milling": "mill", "turning": "lathe", "wire": "wire"}.get(family, family)
    if fam_type in MACHINE_TYPES and m["type"] != fam_type:
        errors.append(f"A máquina '{m['name']}' é {MACHINE_TYPES[m['type']].lower()}, "
                      f"mas a operação é de {MACHINE_TYPES[fam_type].lower()}.")
    if m["max_rpm"] and rpm > m["max_rpm"] + 1e-9:
        errors.append(f"Rotação {rpm:g} rpm acima do máximo da máquina ({m['max_rpm']} rpm).")
    if m["max_feed"] and feed > m["max_feed"] + 1e-9:
        warns.append(f"Avanço {feed:g} mm/min acima do máximo da máquina ({m['max_feed']:g} mm/min); "
                     "o comando vai limitar.")
    tool = tool or {}
    cap = int(m["tool_changer"]["capacity"])
    try:
        number = int(tool.get("number", 0) or 0)
    except (TypeError, ValueError):
        number = 0
    if cap and number > cap:
        errors.append(f"Ferramenta T{number} não existe no {CHANGER_TYPES[m['tool_changer']['type']].lower()} "
                      f"(capacidade {cap}).")
    sf = m["safety"]
    if sf["max_tool_length"] and _f(tool.get("overall_length")) > sf["max_tool_length"] + 1e-9:
        errors.append(f"Ferramenta com {_f(tool.get('overall_length')):g} mm de comprimento; "
                      f"a máquina aceita até {sf['max_tool_length']:g} mm.")
    if sf["max_tool_diameter"] and _f(tool.get("diameter")) > sf["max_tool_diameter"] + 1e-9:
        errors.append(f"Ferramenta Ø{_f(tool.get('diameter')):g} mm acima do máximo da máquina "
                      f"(Ø{sf['max_tool_diameter']:g} mm).")
    w = str(wcs or "").strip().upper()
    if w and m["wcs"] and w not in m["wcs"]:
        errors.append(f"Sistema de coordenadas {w} não disponível na máquina ({', '.join(m['wcs'])}).")
    return errors, warns
