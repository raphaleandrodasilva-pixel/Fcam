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
    # Estilo vem da folha comum (theme.LIGHT_QSS, #FcamUserDefaultButton) e o
    # menu só é criado no clique: são ~150 botões por diálogo de operação.
    button = QtWidgets.QToolButton()
    button.setText("⋮")
    button.setObjectName("FcamUserDefaultButton")
    button.setAutoRaise(True)
    button.setCursor(QtCore.Qt.PointingHandCursor)
    button.setFixedWidth(18)
    button.setFocusPolicy(QtCore.Qt.NoFocus)
    button.clicked.connect(lambda: _show_menu(button, binding))
    _update_look(button, binding, repolish=False)
    return button


def _show_menu(button: Any, binding: _Binding) -> None:
    menu = QtWidgets.QMenu(button)
    try:
        from . import ui_messages
        ui_messages.style_light_menu(menu)
    except Exception:
        pass
    stored = binding.stored()
    act_save = menu.addAction("Salvar como padrão do usuário")
    act_apply = menu.addAction("Aplicar padrão do usuário")
    act_apply.setEnabled(bool(stored))
    act_remove = menu.addAction("Remover padrão do usuário")
    act_remove.setEnabled(bool(stored))
    if stored:
        menu.addSeparator()
        text = ", ".join(_display(w, v) for _k, w, v in stored)
        info = menu.addAction(f"Padrão atual: {text}")
        info.setEnabled(False)
    chosen = menu.exec(button.mapToGlobal(QtCore.QPoint(0, button.height())))
    if chosen is act_save:
        binding.save()
    elif chosen is act_apply:
        binding.apply()
    elif chosen is act_remove:
        binding.remove()
    if chosen in (act_save, act_remove):
        _update_look(button, binding)
    menu.deleteLater()


def _update_look(button: Any, binding: _Binding, repolish: bool = True) -> None:
    try:
        has = bool(binding.stored())
        button.setProperty("hasDefault", has)
        if repolish:
            button.style().unpolish(button)
            button.style().polish(button)
        button.setToolTip(
            "Padrão do usuário salvo para este campo (vale para itens novos)."
            if has else
            "Padrão do usuário: salvar este valor para itens novos."
        )
    except Exception:
        pass


def attach(fields: Iterable[tuple[str, Any]], scope: Any, anchor: Any | None = None) -> Any | None:
    """Coloca um botão ⋮ depois de ``anchor`` (padrão: último campo).

    ``fields`` são pares (chave, widget) salvos juntos pelo mesmo botão (ex.:
    referência + deslocamento de uma altura). Chamar depois que o widget já
    estiver no layout do diálogo.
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
    return button


def register(owner: Any, fields: Iterable[tuple[str, Any]], scope: Any, anchor: Any | None = None) -> None:
    """Registra campos para o botão ⋮ (o botão é criado depois, por aba)."""
    fields = [(str(k), w) for k, w in fields if w is not None]
    if not fields:
        return
    owner.__dict__.setdefault("_fcam_ud_entries", []).append(
        {"fields": fields, "scope": scope, "anchor": anchor or fields[-1][1], "done": False}
    )


def register_attributes(owner: Any, names: Iterable[str], scope: Any) -> None:
    """Registra ``owner.<nome>`` para o botão ⋮ (chave = nome do atributo)."""
    for name in names:
        widget = getattr(owner, name, None)
        if widget is not None:
            register(owner, [(name, widget)], scope)


def install_buttons(owner: Any, tabs: Any | None = None) -> None:
    """Cria os botões ⋮ dos campos registrados.

    Com ``tabs``, só os da aba visível agora; os das outras abas são criados
    quando a aba é aberta pela primeira vez (abrir o diálogo fica rápido).
    """
    entries = list(getattr(owner, "_fcam_ud_entries", []) or [])

    def attach_entry(entry: dict[str, Any]) -> None:
        if entry["done"]:
            return
        entry["done"] = True
        try:
            attach(entry["fields"], entry["scope"], anchor=entry["anchor"])
        except Exception:
            pass

    if tabs is None:
        for entry in entries:
            attach_entry(entry)
        return
    def inside(page: Any, widget: Any) -> bool:
        try:
            return page is not None and page.isAncestorOf(widget)
        except Exception:
            return False

    # Campos fora de qualquer aba: já.
    pages = [tabs.widget(i) for i in range(tabs.count())]
    for entry in entries:
        if not any(inside(p, entry["anchor"]) for p in pages):
            attach_entry(entry)

    def attach_page(index: int) -> None:
        # Pelo widget da aba (o editor insere/remove abas conforme o tipo).
        page = tabs.widget(index)
        for entry in entries:
            if not entry["done"] and inside(page, entry["anchor"]):
                attach_entry(entry)

    attach_page(tabs.currentIndex())
    tabs.currentChanged.connect(attach_page)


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


def stored_setup_heights() -> dict[str, dict[str, Any]]:
    """Alturas salvas como padrão no Setup (botão ⋮), para setups criados sem a janela."""
    out: dict[str, dict[str, Any]] = {}
    for key in ("clearance", "retract", "feed", "top", "bottom"):
        ref = get_default("setup", f"height_{key}_from")
        off = get_default("setup", f"height_{key}_offset")
        entry: dict[str, Any] = {}
        if isinstance(ref, dict) and ref.get("data") and ref.get("data") != "face":
            entry["from"] = str(ref["data"])
        if off is not None:
            try:
                entry["offset"] = float(off)
            except (TypeError, ValueError):
                pass
        if entry:
            out[key] = entry
    return out


def apply_all(owner: Any, scope: str | None = None) -> bool:
    """Aplica os padrões salvos a todos os campos registrados (itens novos)."""
    changed = False
    for entry in list(getattr(owner, "_fcam_ud_entries", []) or []):
        sc = entry["scope"]
        sc = str(sc() if callable(sc) else sc)
        if scope is not None and sc != scope:
            continue
        for key, widget in entry["fields"]:
            value = get_default(sc, key)
            if value is not None:
                changed = write_widget(widget, value) or changed
    return changed
