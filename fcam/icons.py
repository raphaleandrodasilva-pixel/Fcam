"""Acesso aos ícones SVG da workbench (sem depender de Qt)."""

from __future__ import annotations

from pathlib import Path

from .paths import ICONS_DIR


ICON_SETS = {
    "auto": "Automático (segue o tema do FreeCAD)",
    "light": "Claro (para tema claro)",
    "dark": "Escuro (para tema escuro)",
    "svg": "Clássico (SVG)",
}


def icon_set_preference() -> str:
    try:
        import FreeCAD as App  # type: ignore
        value = App.ParamGet("User parameter:BaseApp/Preferences/Mod/Fcam").GetString("IconSet", "auto")
    except Exception:
        value = "auto"
    return value if value in ICON_SETS else "auto"


def _theme_is_dark() -> bool:
    try:
        try:
            from PySide6 import QtGui, QtWidgets  # type: ignore
        except ImportError:  # pragma: no cover
            from PySide2 import QtGui, QtWidgets  # type: ignore
        app = QtWidgets.QApplication.instance()
        if app is None:
            return False
        return app.palette().color(QtGui.QPalette.Window).lightness() < 128
    except Exception:
        return False


def active_icon_set() -> str:
    """'light', 'dark' ou 'svg' conforme a preferência (auto = tema do FreeCAD)."""
    pref = icon_set_preference()
    if pref == "auto":
        return "dark" if _theme_is_dark() else "light"
    return pref


def icon_path(name: str) -> str:
    """Caminho absoluto do ícone; devolve o ícone da workbench se faltar."""
    clean = str(name or "")
    for suffix in (".svg", ".png"):
        if clean.endswith(suffix):
            clean = clean[: -len(suffix)]
    chosen = active_icon_set()
    if chosen in ("light", "dark"):
        themed = ICONS_DIR / chosen / f"{clean}.png"
        if themed.exists():
            return str(themed)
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


def badged_icon_path(base: str, badge: str | None) -> str:
    """Ícone do tipo com selo de estado no canto inferior direito (estilo Fusion).

    Gera um PNG em cache (tipo + estado). Sem Qt/GUI (FreeCADCmd), devolve ""
    para o chamador usar o ícone simples.
    """
    base_path = icon_path(base)
    if not badge:
        return base_path
    import tempfile

    cache_dir = Path(tempfile.gettempdir()) / "fcam_icon_cache"
    out = cache_dir / f"{Path(base_path).parent.name}_{Path(base_path).stem}__{badge}.png"
    if out.exists():
        return str(out)
    try:
        from PySide import QtCore, QtGui  # type: ignore
    except Exception:
        try:
            from PySide6 import QtCore, QtGui  # type: ignore
        except Exception:
            return ""
    try:
        app = QtGui.QGuiApplication.instance()
        if app is None or not isinstance(app, QtGui.QGuiApplication):
            return ""
        size = 64
        pix = QtGui.QPixmap(size, size)
        pix.fill(QtCore.Qt.transparent)
        painter = QtGui.QPainter(pix)
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
        painter.drawPixmap(0, 0, QtGui.QIcon(base_path).pixmap(size, size))
        b = 30
        painter.setPen(QtCore.Qt.NoPen)
        painter.setBrush(QtGui.QColor(255, 255, 255))
        painter.drawEllipse(size - b - 1, size - b - 1, b + 2, b + 2)
        painter.drawPixmap(size - b, size - b, QtGui.QIcon(icon_path(badge)).pixmap(b, b))
        painter.end()
        cache_dir.mkdir(parents=True, exist_ok=True)
        if pix.save(str(out), "PNG"):
            return str(out)
    except Exception:
        pass
    return ""
