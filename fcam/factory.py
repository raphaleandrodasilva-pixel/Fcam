"""Bibliotecas de fábrica: cópia de segurança zipada e restauração.

Os originais (biblioteca padrão de ferramentas e perfis de pós embutidos)
ficam num zip escondido dentro do app: ``resources/.factory/fcam_fabrica.zip``.
O usuário edita ferramentas/pós de fábrica direto; as edições vão para os
arquivos do usuário e o original nunca é sobrescrito. "Restaurar" (em
Preferências → FCam) descarta as edições dos itens de fábrica, mantendo o que
o usuário criou, e antes guarda um backup zip dos arquivos do usuário.
Se o arquivo da biblioteca padrão sumir/corromper, ele é recuperado do zip.
"""

from __future__ import annotations

import json
import time
import zipfile
from pathlib import Path
from typing import Any

from .paths import STARTER_LIBRARY, user_data_dir

FACTORY_ZIP = Path(__file__).resolve().parent.parent / "resources" / ".factory" / "fcam_fabrica.zip"
_TOOLS_MEMBER = "ferramentas/starter_library.json"
_POSTS_MEMBER = "pos/perfis_fabrica.json"


def build_factory_zip(path: Path | None = None) -> Path:
    """Gera o zip de fábrica a partir do estado atual do pacote (uso do desenvolvedor)."""
    from . import post_profiles as pp
    target = Path(path) if path else FACTORY_ZIP
    target.parent.mkdir(parents=True, exist_ok=True)
    posts = {pid: dict(pp.PROFILES[pid]) for pid in pp.PROFILE_ORDER}
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(_TOOLS_MEMBER, STARTER_LIBRARY.read_text(encoding="utf-8"))
        zf.writestr(_POSTS_MEMBER, json.dumps(posts, ensure_ascii=False, indent=2, default=list))
        zf.writestr("LEIAME.txt", "Originais de fábrica do FCam (não editar). "
                                  "Usado por Preferências → FCam → Restaurar bibliotecas.\n")
    return target


def factory_starter_text() -> str | None:
    try:
        with zipfile.ZipFile(FACTORY_ZIP) as zf:
            return zf.read(_TOOLS_MEMBER).decode("utf-8")
    except Exception:
        return None


def ensure_starter_library() -> bool:
    """Recupera a biblioteca padrão do zip se o arquivo sumiu ou está ilegível. True = recuperou."""
    try:
        json.loads(STARTER_LIBRARY.read_text(encoding="utf-8"))
        return False
    except Exception:
        text = factory_starter_text()
        if not text:
            return False
        try:
            STARTER_LIBRARY.parent.mkdir(parents=True, exist_ok=True)
            STARTER_LIBRARY.write_text(text, encoding="utf-8")
            return True
        except OSError:
            return False


def backup_user_files() -> Path | None:
    """Zip com os arquivos do usuário (ferramentas, pós, fotos) antes de restaurar."""
    root = user_data_dir()
    files = [p for p in root.rglob("*") if p.is_file() and "backups" not in p.parts]
    if not files:
        return None
    dest = root / "backups" / f"antes_de_restaurar_{time.strftime('%Y%m%d_%H%M%S')}.zip"
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in files:
            zf.write(p, p.relative_to(root).as_posix())
    return dest


def restore_libraries(tools: bool = True, posts: bool = True) -> dict[str, Any]:
    """Volta os itens de fábrica ao original. Mantém o que o usuário criou."""
    result: dict[str, Any] = {"backup": None, "tools": 0, "posts": 0, "starter_recovered": False}
    result["backup"] = str(backup_user_files() or "")
    result["starter_recovered"] = ensure_starter_library()
    if tools:
        from . import library
        catalog = library.shared_catalog()
        catalog.reload()
        result["tools"] = catalog.restore_all_builtins()
        library.reset_shared_catalog()
    if posts:
        from . import post_profiles as pp
        result["posts"] = pp.restore_all_builtins()
    return result
