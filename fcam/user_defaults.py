"""Padrões do usuário por campo (botão ⋮ ao lado do valor, estilo Fusion).

Cada campo registrado ganha um botão ⋮ com o menu:
  - Salvar como padrão do usuário
  - Aplicar padrão do usuário
  - Remover padrão do usuário

Os padrões ficam nas preferências do FreeCAD
(``BaseApp/Preferences/Mod/Fcam/UserDefaults/<escopo>``) e são aplicados só em
itens novos (novo setup / nova operação); itens existentes não mudam.
"""

from __future__ import annotations

import json
from typing import Any, Iterable

try:
    from PySide6 import QtCore, QtWidgets
except ImportError:  # pragma: no cover
    from PySide2 import QtCore, QtWidgets  # type: ignore

PARAM_ROOT = "User parameter:BaseApp/Preferences/Mod/Fcam/UserDefaults"

# ------------------------------------------------------------ armazenamento
def _group(scope: str) -> Any | None:
    try:
        import FreeCAD as App  # type: ignore
        return App.ParamGet(PARAM_ROOT + "/" + str(scope))
    except Exception:
        return None


def get_default(scope: str, key: str) -> Any | None:
    grp = _group(scope)
    if grp is None:
        return None
    try:
        raw = grp.GetString(key, "")
    except Exception:
        return None
    if not raw:
        return None
    try:
        return json.loads(raw)
    except Exception:
        return None


def set_default(scope: str, key: str, value: Any) -> None:
    grp = _group(scope)
    if grp is not None:
        grp.SetString(key, json.dumps(value))


def remove_default(scope: str, key: str) -> None:
    grp = _group(scope)
    if grp is not None:
        try:
            grp.RemString(key)
        except Exception:
            pass


# ------------------------------------------------------------ valor do widget
def read_widget(widget: Any) -> Any | None:
    if isinstance(widget, QtWidgets.QDoubleSpinBox):
        return float(widget.value())
    if isinstance(widget, QtWidgets.QSpinBox):
        return int(widget.value())
    if isinstance(widget, QtWidgets.QCheckBox):
        return bool(widget.isChecked())
    if isinstance(widget, QtWidgets.QComboBox):
        data = widget.currentData()
        if data is not None:
            try:
                json.dumps(data)
                return {"data": data}
            except Exception:
                pass
        return {"text": widget.currentText()}
    if isinstance(widget, QtWidgets.QLineEdit):
        return str(widget.text())
    return None


def write_widget(widget: Any, value: Any) -> bool:
    try:
        if isinstance(widget, QtWidgets.QDoubleSpinBox):
            widget.setValue(float(value))
        elif isinstance(widget, QtWidgets.QSpinBox):
            widget.setValue(int(value))
        elif isinstance(widget, QtWidgets.QCheckBox):
            widget.setChecked(bool(value))
        elif isinstance(widget, QtWidgets.QComboBox):
            if not isinstance(value, dict):
                return False
            idx = widget.findData(value["data"]) if "data" in value else -1
            if idx < 0 and "text" in value:
                idx = widget.findText(str(value["text"]))
            if idx < 0:
                return False
            widget.setCurrentIndex(idx)
        elif isinstance(widget, QtWidgets.QLineEdit):
            widget.setText(str(value))
        else:
            return False
        return True
    except Exception:
        return False


def _display(widget: Any, value: Any) -> str:
    if isinstance(widget, QtWidgets.QComboBox) and isinstance(value, dict):
        if "data" in value:
            idx = widget.findData(value["data"])
            if idx >= 0:
                return widget.itemText(idx)
        return str(value.get("text", value.get("data", "")))
    if isinstance(widget, QtWidgets.QCheckBox):
        return "marcado" if value else "desmarcado"
    if isinstance(widget, QtWidgets.QDoubleSpinBox):
        try:
            return widget.textFromValue(float(value)) + widget.suffix()
        except Exception:
            return str(value)
    return str(value)


# ------------------------------------------------------------ botão ⋮
class _Binding:
    def __init__(self, fields: list[tuple[str, Any]], scope: Any) -> None:
        self.fields = fields
        self._scope = scope

    def scope(self) -> str:
        return str(self._scope() if callable(self._scope) else self._scope)

    def stored(self) -> list[tuple[str, Any, Any]]:
        scope = self.scope()
        out = []
        for key, widget in self.fields:
            value = get_default(scope, key)
            if value is not None:
                out.append((key, widget, value))
        return out

    def save(self) -> None:
        scope = self.scope()
        for key, widget in self.fields:
            value = read_widget(widget)
            if value is not None:
                set_default(scope, key, value)

    def apply(self) -> bool:
        changed = False
        for _key, widget, value in self.stored():
            changed = write_widget(widget, value) or changed
        return changed

    def remove(self) -> None:
        scope = self.scope()
        for key, _widget in self.fields:
            remove_default(scope, key)


class _VisibilitySync(QtCore.QObject):
    """Mantém o contêiner (campo + ⋮) e o rótulo do formulário seguindo o campo.

    O código existente esconde/mostra/desabilita o próprio campo; como agora ele
    está dentro de um contêiner, replicamos isso para o contêiner e o rótulo.
    """

    def __init__(self, anchor: Any, container: Any, button: Any, label: Any | None) -> None:
        super().__init__(anchor)
        self._anchor = anchor
        self._container = container
        self._button = button
        self._label = label

    def eventFilter(self, obj: Any, event: Any) -> bool:
        try:
            et = event.type()
            if et in (QtCore.QEvent.HideToParent, QtCore.QEvent.ShowToParent):
                visible = et == QtCore.QEvent.ShowToParent
                self._container.setVisible(visible)
                if self._label is not None:
                    self._label.setVisible(visible)
            elif et == QtCore.QEvent.EnabledChange:
                self._button.setEnabled(self._anchor.isEnabled())
        except Exception:
            pass
        return False


def _find_layout_with(layout: Any, widget: Any) -> Any | None:
    if layout is None:
        return None
    try:
        if layout.indexOf(widget) >= 0:
            return layout
        for i in range(layout.count()):
            child = layout.itemAt(i).layout()
            found = _find_layout_with(child, widget)
            if found is not None:
                return found
    except Exception:
        return None
    return None


def _make_button(binding: _Binding) -> Any:
    button = QtWidgets.QToolButton()
    button.setText("⋮")
    button.setObjectName("FcamUserDefaultButton")
    button.setAutoRaise(True)
    button.setCursor(QtCore.Qt.PointingHandCursor)
    button.setFixedWidth(18)
    button.setFocusPolicy(QtCore.Qt.NoFocus)
    button.setPopupMode(QtWidgets.QToolButton.InstantPopup)
    button.setStyleSheet(
        "QToolButton#FcamUserDefaultButton { border:none; color:#62748A; font-size:15px;"
        " font-weight:700; padding:0px; }"
        "QToolButton#FcamUserDefaultButton:hover { color:#0B6FD6; background:#E7F1FC; border-radius:3px; }"
        "QToolButton#FcamUserDefaultButton::menu-indicator { image:none; width:0px; }"
    )
    menu = QtWidgets.QMenu(button)

    def refresh() -> None:
        menu.clear()
        stored = binding.stored()
        act_save = menu.addAction("Salvar como padrão do usuário")
        act_save.triggered.connect(lambda: (binding.save(), _update_look(button, binding)))
        act_apply = menu.addAction("Aplicar padrão do usuário")
        act_apply.setEnabled(bool(stored))
        act_apply.triggered.connect(binding.apply)
        act_remove = menu.addAction("Remover padrão do usuário")
        act_remove.setEnabled(bool(stored))
        act_remove.triggered.connect(lambda: (binding.remove(), _update_look(button, binding)))
        if stored:
            menu.addSeparator()
            text = ", ".join(_display(w, v) for _k, w, v in stored)
            info = menu.addAction(f"Padrão atual: {text}")
            info.setEnabled(False)

    menu.aboutToShow.connect(refresh)
    button.setMenu(menu)
    _update_look(button, binding)
    return button


def _update_look(button: Any, binding: _Binding) -> None:
    try:
        has = bool(binding.stored())
        button.setProperty("hasDefault", has)
        button.setStyleSheet(
            button.styleSheet().split("/*look*/")[0]
            + "/*look*/"
            + ("QToolButton#FcamUserDefaultButton { color:#0B6FD6; }" if has else "")
        )
        button.setToolTip(
            "Padrão do usuário salvo para este campo (vale para itens novos)."
            if has else
            "Padrão do usuário: salvar este valor para itens novos."
        )
    except Exception:
        pass


def attach(fields: Iterable[tuple[str, Any]], scope: Any, anchor: Any | None = None,
           owner: Any | None = None) -> Any | None:
    """Coloca um botão ⋮ depois de ``anchor`` (padrão: último campo).

    ``fields`` são pares (chave, widget) salvos juntos pelo mesmo botão (ex.:
    referência + deslocamento de uma altura). Chamar depois que o widget já
    estiver no layout do diálogo. ``owner`` (o diálogo) guarda os vínculos
    para ``apply_all``.
    """
    fields = [(str(k), w) for k, w in fields if w is not None]
    if not fields:
        return None
    anchor = anchor or fields[-1][1]
    parent = anchor.parentWidget()
    if parent is None:
        return None
    layout = _find_layout_with(parent.layout(), anchor)
    if layout is None:
        return None
    binding = _Binding(fields, scope)
    label = None
    if isinstance(layout, QtWidgets.QFormLayout):
        try:
            label = layout.labelForField(anchor)
        except Exception:
            label = None
    container = QtWidgets.QWidget(parent)
    box = QtWidgets.QHBoxLayout(container)
    box.setContentsMargins(0, 0, 0, 0)
    box.setSpacing(2)
    item = layout.replaceWidget(anchor, container)
    if item is None:
        container.deleteLater()
        return None
    box.addWidget(anchor, 1)
    button = _make_button(binding)
    box.addWidget(button)
    container.setVisible(not anchor.isHidden())
    sync = _VisibilitySync(anchor, container, button, label)
    anchor.installEventFilter(sync)
    button.setEnabled(anchor.isEnabled())
    if owner is not None:
        try:
            lst = owner.__dict__.setdefault("_fcam_user_defaults", [])
            lst.append(binding)
        except Exception:
            pass
    return button


def attach_attributes(owner: Any, names: Iterable[str], scope: Any, prefix: str = "") -> None:
    """Atalho: anexa ⋮ a cada atributo ``owner.<nome>`` (chave = nome)."""
    for name in names:
        widget = getattr(owner, name, None)
        if widget is None:
            continue
        try:
            attach([(prefix + name, widget)], scope, owner=owner)
        except Exception:
            pass


def input_attribute_names(owner: Any, exclude: Iterable[str] = (), exclude_parts: Iterable[str] = ()) -> list[str]:
    """Nomes dos atributos de ``owner`` que são campos de entrada suportados."""
    exclude = set(exclude)
    parts = tuple(exclude_parts)
    out = []
    for name, value in list(vars(owner).items()):
        if name.startswith("_") or name in exclude or any(p in name for p in parts):
            continue
        if isinstance(value, (QtWidgets.QSpinBox, QtWidgets.QDoubleSpinBox, QtWidgets.QComboBox,
                              QtWidgets.QCheckBox, QtWidgets.QLineEdit)):
            out.append(name)
    return out


def apply_all(owner: Any, scope: str | None = None) -> bool:
    """Aplica os padrões salvos a todos os campos ⋮ do diálogo (itens novos)."""
    changed = False
    for binding in list(getattr(owner, "_fcam_user_defaults", []) or []):
        if scope is not None and binding.scope() != scope:
            continue
        changed = binding.apply() or changed
    return changed
