"""Locais de arquivos da workbench.

Dentro do FreeCAD os dados do usuário ficam em UserAppData (no snap isso
aponta para ~/snap/freecad/common). Fora dele, FCAM_USER_DIR ou o diretório
padrão de dados do usuário são usados, o que mantém os testes isolados.
"""

from __future__ import annotations

import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
REPO_DIR = PACKAGE_DIR.parent
RESOURCES_DIR = REPO_DIR / "resources"
ICONS_DIR = RESOURCES_DIR / "icons"
TOOLS_DIR = RESOURCES_DIR / "tools"
STARTER_LIBRARY = TOOLS_DIR / "starter_library.json"


def user_data_dir() -> Path:
    env = os.environ.get("FCAM_USER_DIR")
    if env:
        return Path(env).expanduser()
    try:
        import FreeCAD  # type: ignore

        return Path(FreeCAD.getUserAppDataDir()) / "Fcam"
    except Exception:
        return Path.home() / ".local" / "share" / "Fcam"


def user_library_path() -> Path:
    return user_data_dir() / "libraries" / "user.fctools"
