"""Conversões de unidade usadas pelo núcleo e pelos pós-processadores.

Convenção interna do Fcam: comprimentos em milímetros (mm) e ângulos em
graus. A conversão para polegada acontece somente na saída do programa NC.
"""

from __future__ import annotations

MM_PER_INCH = 25.4
FT_PER_M = 3.280839895013123
SUPPORTED_UNITS = ("mm", "in")
UNIT_CODES = {"mm": "G21", "in": "G20"}


def normalize_unit(unit: object, default: str = "mm") -> str:
    """Devolve ``"mm"`` ou ``"in"``; valor inválido explícito levanta erro."""
    text = str(unit or "").strip().lower()
    if not text:
        return default
    if text not in SUPPORTED_UNITS:
        raise ValueError(f"Unidade de programa inválida: {unit!r} (use 'mm' ou 'in').")
    return text


def unit_code(unit: str) -> str:
    return UNIT_CODES[normalize_unit(unit)]


def unit_factor(unit: str) -> float:
    """Fator multiplicativo de mm para a unidade do programa."""
    return 1.0 if normalize_unit(unit) == "mm" else (1.0 / MM_PER_INCH)


def mm_to_unit(value: float, unit: str) -> float:
    return float(value) * unit_factor(unit)


def unit_to_mm(value: float, unit: str) -> float:
    return float(value) / unit_factor(unit)


def surface_speed_to_unit(value_m_min: float, unit: str) -> float:
    """Velocidade de corte: m/min em G21 e ft/min em G20."""
    return float(value_m_min) * (1.0 if normalize_unit(unit) == "mm" else FT_PER_M)
