"""Caixas de mensagem claras do FCam.

Com o tema escuro do FreeCAD, os avisos/perguntas do FCam (QMessageBox
estáticas) saíam escuros e pouco legíveis ao lado das janelas claras do FCam.
Estas funções substituem ``QMessageBox.warning/information/question/critical``
e ``QInputDialog.getText`` no código do FCam, sempre com o visual claro.
Não há filtro global de eventos (custo em todo evento do FreeCAD) e as
mensagens do restante do FreeCAD não são alteradas.
"""

from __future__ import annotations

from typing import Any

try:
    from PySide6 import QtGui, QtWidgets
except ImportError:  # pragma: no cover
    from PySide2 import QtGui, QtWidgets  # type: ignore

LIGHT_QSS = """
QMessageBox, QInputDialog { background-color:#FFFFFF; }
QMessageBox QLabel, QInputDialog QLabel { color:#1F2D3D; background:transparent; }
QMessageBox QPushButton, QInputDialog QPushButton {
    background-color:#F3F6FA; color:#1F2D3D; border:1px solid #C5D0DB; border-radius:6px;
    padding:5px 16px; min-width:72px; }
QMessageBox QPushButton:hover, QInputDialog QPushButton:hover { background-color:#E6EEF8; border-color:#0B6FD6; }
QMessageBox QPushButton:default, QInputDialog QPushButton:default {
    background-color:#0B6FD6; color:#FFFFFF; border-color:#0B6FD6; }
QInputDialog QLineEdit { background:#FFFFFF; color:#1F2D3D; border:1px solid #C5D0DB;
    border-radius:5px; padding:3px 6px; selection-background-color:#DCEBFB; selection-color:#1F2D3D; }
QProgressDialog { background-color:#FFFFFF; }
QProgressDialog QLabel { color:#1F2D3D; background:transparent; }
QProgressDialog QPushButton { background-color:#F3F6FA; color:#1F2D3D; border:1px solid #C5D0DB;
    border-radius:6px; padding:5px 16px; }
QProgressDialog QProgressBar { background:#EEF2F6; color:#1F2D3D; border:1px solid #C5D0DB;
    border-radius:5px; text-align:center; }
QProgressDialog QProgressBar::chunk { background:#0B6FD6; border-radius:4px; }
QMessageBox QTextEdit { background:#F7F9FC; color:#1F2D3D; border:1px solid #D3DCE6; }
"""

_MB = QtWidgets.QMessageBox
# Estáticas originais: se alguém as substituir (testes, setup oculto silencioso),
# as funções daqui delegam para a substituta em vez de abrir uma caixa modal.
_ORIG = {name: _MB.__dict__.get(name) for name in ("warning", "information", "critical", "question")}
_ORIG_GET_TEXT = QtWidgets.QInputDialog.__dict__.get("getText")


def _patched(cls: Any, name: str, orig: Any) -> Any:
    cur = cls.__dict__.get(name)
    return None if cur is orig else getattr(cls, name)


def _light_palette() -> QtGui.QPalette:
    pal = QtGui.QPalette()
    white, text = QtGui.QColor("#FFFFFF"), QtGui.QColor("#1F2D3D")
    for role, color in ((QtGui.QPalette.Window, white), (QtGui.QPalette.Base, white),
                        (QtGui.QPalette.AlternateBase, QtGui.QColor("#F3F6FA")),
                        (QtGui.QPalette.WindowText, text), (QtGui.QPalette.Text, text),
                        (QtGui.QPalette.Button, QtGui.QColor("#F3F6FA")), (QtGui.QPalette.ButtonText, text),
                        (QtGui.QPalette.Highlight, QtGui.QColor("#0B6FD6")),
                        (QtGui.QPalette.HighlightedText, white)):
        pal.setColor(role, color)
    return pal


def style_light(box: Any) -> Any:
    """Aplica o visual claro numa caixa de diálogo criada à mão."""
    box.setPalette(_light_palette())
    box.setStyleSheet(LIGHT_QSS)
    return box


def _parent(parent: Any) -> Any:
    if parent is not None:
        return parent
    try:
        import FreeCADGui as Gui  # type: ignore
        return Gui.getMainWindow()
    except Exception:
        return None


def _box(icon: Any, parent: Any, title: str, text: str, buttons: Any, default: Any) -> Any:
    box = _MB(icon, str(title), str(text), buttons, _parent(parent))
    if default is not None and default != _MB.NoButton:
        box.setDefaultButton(default)
    style_light(box)
    box.exec()
    clicked = box.clickedButton()
    result = box.standardButton(clicked) if clicked is not None else _MB.NoButton
    if result == _MB.NoButton and box.escapeButton() is not None:
        result = box.standardButton(box.escapeButton())
    return result


def warning(parent: Any, title: str, text: str, buttons: Any = _MB.Ok, default: Any = None) -> Any:
    alt = _patched(_MB, "warning", _ORIG["warning"])
    if alt is not None:
        return alt(parent, title, text)
    return _box(_MB.Warning, parent, title, text, buttons, default)


def information(parent: Any, title: str, text: str, buttons: Any = _MB.Ok, default: Any = None) -> Any:
    alt = _patched(_MB, "information", _ORIG["information"])
    if alt is not None:
        return alt(parent, title, text)
    return _box(_MB.Information, parent, title, text, buttons, default)


def critical(parent: Any, title: str, text: str, buttons: Any = _MB.Ok, default: Any = None) -> Any:
    alt = _patched(_MB, "critical", _ORIG["critical"])
    if alt is not None:
        return alt(parent, title, text)
    return _box(_MB.Critical, parent, title, text, buttons, default)


def question(parent: Any, title: str, text: str, buttons: Any = None, default: Any = None) -> Any:
    alt = _patched(_MB, "question", _ORIG["question"])
    if alt is not None:
        return alt(parent, title, text)
    if buttons is None:
        buttons = _MB.Yes | _MB.No
    return _box(_MB.Question, parent, title, text, buttons, default)


def get_text(parent: Any, title: str, label: str, echo: Any = None, text: str = "") -> tuple[str, bool]:
    alt = _patched(QtWidgets.QInputDialog, "getText", _ORIG_GET_TEXT)
    if alt is not None:
        return alt(parent, title, label, text=text)
    dlg = QtWidgets.QInputDialog(_parent(parent))
    dlg.setWindowTitle(str(title))
    dlg.setLabelText(str(label))
    dlg.setTextValue(str(text or ""))
    style_light(dlg)
    ok = bool(dlg.exec())
    return str(dlg.textValue()), ok


MENU_QSS = """
QMenu { background-color:#FFFFFF; color:#1F2D3D; border:1px solid #C5D0DB; padding:4px; }
QMenu::item { padding:6px 22px 6px 12px; border-radius:4px; color:#1F2D3D; }
QMenu::item:selected { background-color:#DCEBFB; color:#0B3E73; }
QMenu::item:disabled { color:#5D6B7A; }
QMenu::separator { height:1px; background:#E1E7EE; margin:4px 6px; }
"""


def style_light_menu(menu: Any) -> Any:
    """Menu suspenso claro (o tema escuro do FreeCAD deixava o texto ilegível)."""
    menu.setStyleSheet(MENU_QSS)
    return menu
