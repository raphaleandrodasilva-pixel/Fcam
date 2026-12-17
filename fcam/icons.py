"""Acesso aos ícones SVG da workbench (sem depender de Qt)."""

from __future__ import annotations

from pathlib import Path

from .paths import ICONS_DIR


def icon_path(name: str) -> str:
    """Caminho absoluto do ícone; devolve o ícone da workbench se faltar."""
    clean = str(name or "")
    for suffix in (".svg", ".png"):
        if clean.endswith(suffix):
            clean = clean[: -len(suffix)]
    if clean == "fcam_workbench":
        svg = ICONS_DIR / "fcam_workbench.svg"
        if svg.exists():
            return str(svg)
    path = ICONS_DIR / f"{clean}.svg"
    if path.exists():
        return str(path)
    fallback_png = ICONS_DIR / "Fcam.png"
    if fallback_png.exists():
        return str(fallback_png)
    return str(ICONS_DIR / "fcam_workbench.svg")


def icon_exists(name: str) -> bool:
    clean = str(name or "").removesuffix(".svg")
    return (ICONS_DIR / f"{clean}.svg").exists()


def available_icons() -> list[str]:
    return sorted(p.stem for p in Path(ICONS_DIR).glob("*.svg"))
