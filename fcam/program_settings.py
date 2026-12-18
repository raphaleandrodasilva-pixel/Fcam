"""Campos de programa/NC compartilhados pelo Setup e pelo diálogo de pós."""

from __future__ import annotations

from typing import Any

WCS_CHOICES = ["G54", "G55", "G56", "G57", "G58", "G59"]
UNITS = {"mm": "Milímetros (G21)", "in": "Polegadas (G20)"}


def program_options_from_setup(setup: Any | None = None, *, label: str = "") -> dict[str, Any]:
    try:
        number = int(getattr(setup, "ProgramNumber", 0) or 0)
    except Exception:
        number = 0
    if not number:
        digits = "".join(ch for ch in str(label or "") if ch.isdigit())
        number = int(digits[:4]) if digits else 1001
    number = max(1, min(9999, number))
    comment = str(getattr(setup, "ProgramComment", "") or "").strip() or str(label or "")
    wcs = str(getattr(setup, "WCSName", "G54") or "G54").strip().upper()
    if wcs not in WCS_CHOICES:
        wcs = "G54"
    unit = str(getattr(setup, "ProgramUnit", "mm") or "mm").strip().lower()
    if unit not in UNITS:
        unit = "mm"
    return {"program_number": number, "comment": comment, "wcs": wcs, "unit": unit}


def apply_program_options(setup: Any | None, options: dict[str, Any]) -> None:
    if setup is None or not isinstance(options, dict):
        return
    try:
        setup.ProgramNumber = max(1, min(9999, int(options.get("program_number", 1001))))
    except Exception:
        pass
    if hasattr(setup, "ProgramComment") and "comment" in options:
        setup.ProgramComment = str(options.get("comment", "") or "").strip()
    wcs = str(options.get("wcs", "") or "").upper()
    if wcs in WCS_CHOICES and hasattr(setup, "WCSName"):
        setup.WCSName = wcs
    unit = str(options.get("unit", "") or "").lower()
    if unit in UNITS and hasattr(setup, "ProgramUnit"):
        setup.ProgramUnit = unit
