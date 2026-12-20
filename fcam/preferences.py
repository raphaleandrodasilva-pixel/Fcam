"""Preferências do Fcam (Editar → Preferências → FCam).

Os recursos que dependem de detalhes internos da interface do FreeCAD podem
ser desligados aqui: se uma versão nova do FreeCAD mudar algo, o usuário
desliga o recurso sem mexer no código até o ajuste ser feito.
"""

from __future__ import annotations

from typing import Any

import FreeCAD as App

PARAM_PATH = "User parameter:BaseApp/Preferences/Mod/Fcam"

# chave -> (tipo, padrão, rótulo, dica)
BOOL_PREFS: dict[str, tuple[bool, str, str]] = {
    "HideTasks": (True, "Esconder o painel Tasks na bancada FCam",
                  "O painel de tarefas nativo só aparece quando um comando do FreeCAD (Measure, Sketcher…) precisa dele."),
    "FilterContextMenu": (True, "Menu do botão direito só com comandos do FCam",
                          "Na bancada FCam, remove do menu de contexto os itens padrão do FreeCAD."),
    "HideOutputDuringTasks": (True, "Esconder Relatório/console enquanto o Measure está aberto",
                              "No modo overlay o FreeCAD mostra o painel de baixo junto com o painel de tarefas."),
    "VerifySelectableTool": (True, "Verificar posição: ferramenta selecionável (medir) e ímã de arestas",
                             "A ferramenta vira sólidos temporários no documento para medir com o Measure."),
    "CamOnlyProperties": (True, "Esconder o painel de propriedades na bancada FCam",
                          "Na bancada FCam a edição é feita nos diálogos do FCam; o painel de propriedades "
                          "do FreeCAD volta ao trocar de bancada."),
    "AdaptiveFast": (True, "Adaptive rápido (tolerância mínima 0,05 mm no motor)",
                     "Desligado usa a tolerância da operação sem limite: mais preciso e bem mais lento."),
    "AutoRegenerate": (True, "Regenerar operações ao editar o modelo",
                       "Ao alterar a peça, refaz os links das faces/arestas e recalcula as operações. "
                       "Links perdidos são listados para reselecionar."),
    "ShowToolpathBoundary": (False, "Mostrar a fronteira (contorno rosa) junto com o caminho",
                             "Desenha no 3D o contorno da área usinada calculada pela operação."),
    "CollisionToolModel": (True, "Novas operações: colisão com a ferramenta modelada",
                           "Desligado, novas operações checam colisão só pelo diâmetro (sem haste/suporte)."),
}
FLOAT_PREFS: dict[str, tuple[float, float, float, str]] = {
    # chave -> (padrão, mínimo, máximo, rótulo)
    "PlayerSpeed": (4.0, 0.25, 50.0, "Velocidade inicial do player (simulação/verificação)"),
}


def _grp() -> Any:
    return App.ParamGet(PARAM_PATH)


def get_bool(key: str) -> bool:
    default = BOOL_PREFS.get(key, (True, "", ""))[0]
    try:
        return bool(_grp().GetBool(key, default))
    except Exception:
        return bool(default)


def set_bool(key: str, value: bool) -> None:
    try:
        _grp().SetBool(key, bool(value))
    except Exception:
        pass


def get_float(key: str) -> float:
    default, lo, hi, _label = FLOAT_PREFS.get(key, (0.0, -1e9, 1e9, ""))
    try:
        value = float(_grp().GetFloat(key, default))
    except Exception:
        value = float(default)
    return max(lo, min(hi, value))


def set_float(key: str, value: float) -> None:
    try:
        _grp().SetFloat(key, float(value))
    except Exception:
        pass


def get_string(key: str, default: str = "") -> str:
    try:
        return str(_grp().GetString(key, default))
    except Exception:
        return default


def set_string(key: str, value: str) -> None:
    try:
        _grp().SetString(key, str(value))
    except Exception:
        pass


class FcamPreferencePage:
    """Página Python de preferências (interface esperada pelo FreeCAD:
    atributo ``form`` e métodos ``loadSettings``/``saveSettings``)."""

    def __init__(self, parent: Any = None):
        try:
            from PySide6 import QtCore, QtWidgets
        except ImportError:  # pragma: no cover
            from PySide2 import QtCore, QtWidgets  # type: ignore

        self.form = QtWidgets.QWidget(parent)
        self.form.setWindowTitle("FCam")
        layout = QtWidgets.QVBoxLayout(self.form)

        ui_box = QtWidgets.QGroupBox("Interface (desligue se algo parar de funcionar após atualizar o FreeCAD)")
        ui_lay = QtWidgets.QVBoxLayout(ui_box)
        def_box = QtWidgets.QGroupBox("Padrões")
        def_lay = QtWidgets.QFormLayout(def_box)
        self._checks: dict[str, Any] = {}
        for key, (_default, label, tip) in BOOL_PREFS.items():
            cb = QtWidgets.QCheckBox(label)
            cb.setToolTip(tip)
            self._checks[key] = cb
            if key in ("AdaptiveFast", "CollisionToolModel"):
                def_lay.addRow(cb)
            else:
                ui_lay.addWidget(cb)
        self._spins: dict[str, Any] = {}
        for key, (_default, lo, hi, label) in FLOAT_PREFS.items():
            sp = QtWidgets.QDoubleSpinBox()
            sp.setRange(lo, hi)
            sp.setDecimals(2)
            sp.setSingleStep(0.5)
            sp.setSuffix("x")
            self._spins[key] = sp
            def_lay.addRow(label, sp)
        from .icons import ICON_SETS
        self._icon_combo = QtWidgets.QComboBox()
        for key, label in ICON_SETS.items():
            self._icon_combo.addItem(label, key)
        self._icon_combo.setToolTip("Conjunto de ícones do FCam. A troca vale ao reabrir as janelas; "
                                    "a árvore e a barra atualizam ao trocar de bancada ou reiniciar.")
        ui_lay.addWidget(QtWidgets.QLabel("Conjunto de ícones"))
        ui_lay.addWidget(self._icon_combo)
        layout.addWidget(ui_box)
        layout.addWidget(def_box)

        diag_box = QtWidgets.QGroupBox("Compatibilidade")
        diag_lay = QtWidgets.QVBoxLayout(diag_box)
        info = QtWidgets.QLabel(
            "Depois de atualizar o FreeCAD, rode o diagnóstico: ele testa os pontos sensíveis "
            "do FCam e grava um log com OK/FALHOU.")
        info.setWordWrap(True)
        btn = QtWidgets.QPushButton("Rodar diagnóstico de compatibilidade")
        btn.clicked.connect(self._run_diagnostics)
        self._diag_label = QtWidgets.QLabel("")
        self._diag_label.setWordWrap(True)
        self._diag_label.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        diag_lay.addWidget(info)
        diag_lay.addWidget(btn)
        diag_lay.addWidget(self._diag_label)
        layout.addWidget(diag_box)

        lib_box = QtWidgets.QGroupBox("Bibliotecas de fábrica")
        lib_lay = QtWidgets.QVBoxLayout(lib_box)
        lib_info = QtWidgets.QLabel(
            "Ferramentas e pós-processadores de fábrica podem ser editados direto; os originais "
            "ficam guardados num arquivo protegido do FCam. Restaurar desfaz as suas edições nos "
            "itens de fábrica e mantém o que você criou (antes é feito um backup zip).")
        lib_info.setWordWrap(True)
        lib_lay.addWidget(lib_info)
        row = QtWidgets.QHBoxLayout()
        b_tools = QtWidgets.QPushButton("Restaurar ferramentas de fábrica")
        b_tools.clicked.connect(lambda: self._restore(tools=True, posts=False))
        b_posts = QtWidgets.QPushButton("Restaurar pós-processadores de fábrica")
        b_posts.clicked.connect(lambda: self._restore(tools=False, posts=True))
        b_all = QtWidgets.QPushButton("Restaurar tudo")
        b_all.clicked.connect(lambda: self._restore(tools=True, posts=True))
        for b in (b_tools, b_posts, b_all):
            row.addWidget(b)
        lib_lay.addLayout(row)
        self._lib_label = QtWidgets.QLabel("")
        self._lib_label.setWordWrap(True)
        self._lib_label.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        lib_lay.addWidget(self._lib_label)
        layout.addWidget(lib_box)
        layout.addStretch(1)

    def loadSettings(self) -> None:  # noqa: N802
        for key, cb in self._checks.items():
            cb.setChecked(get_bool(key))
        for key, sp in self._spins.items():
            sp.setValue(get_float(key))
        from .icons import icon_set_preference
        idx = self._icon_combo.findData(icon_set_preference())
        self._icon_combo.setCurrentIndex(max(0, idx))

    def saveSettings(self) -> None:  # noqa: N802
        for key, cb in self._checks.items():
            set_bool(key, cb.isChecked())
        for key, sp in self._spins.items():
            set_float(key, sp.value())
        try:
            from . import property_filter, ribbon
            if ribbon._RIBBON.get("active"):
                property_filter.activate()
        except Exception:
            pass
        old_set = _grp().GetString("IconSet", "auto")
        new_set = str(self._icon_combo.currentData() or "auto")
        _grp().SetString("IconSet", new_set)
        if new_set != old_set:
            _refresh_icons()

    def _restore(self, tools: bool, posts: bool) -> None:
        try:
            from PySide6 import QtWidgets
        except ImportError:  # pragma: no cover
            from PySide2 import QtWidgets  # type: ignore
        from . import ui_messages
        what = "ferramentas e pós-processadores" if tools and posts else (
            "ferramentas" if tools else "pós-processadores")
        ans = ui_messages.question(
            self.form, "Restaurar bibliotecas de fábrica",
            f"Desfazer as suas edições nos {what} de fábrica?\n"
            "O que você criou é mantido e um backup é salvo antes.")
        if ans != QtWidgets.QMessageBox.Yes:
            return
        try:
            from . import factory
            res = factory.restore_libraries(tools=tools, posts=posts)
            parts = []
            if tools:
                parts.append(f"{res['tools']} ferramenta(s) restaurada(s)")
            if posts:
                parts.append(f"{res['posts']} pós-processador(es) restaurado(s)")
            text = ", ".join(parts) + "."
            if res.get("starter_recovered"):
                text += " Biblioteca padrão recuperada do arquivo de fábrica."
            if res.get("backup"):
                text += f" Backup: {res['backup']}"
            self._lib_label.setText(text)
        except Exception as exc:
            self._lib_label.setText(f"Não foi possível restaurar: {exc}")

    def _run_diagnostics(self) -> None:
        try:
            from . import diagnostics

            results, path = diagnostics.run_diagnostics()
            failed = [r for r in results if r[1] == "FALHOU"]
            text = (f"{len(results) - len(failed)} OK, {len(failed)} falharam. Log: {path}")
            if failed:
                text += "\n" + "\n".join(f"• {name}: {detail}" for name, _st, detail in failed[:8])
            self._diag_label.setText(text)
        except Exception as exc:
            self._diag_label.setText(f"Não foi possível rodar o diagnóstico: {exc}")


def _refresh_icons() -> None:
    """Reaplica ícones na árvore e na ribbon depois de trocar o conjunto."""
    try:
        for doc in App.listDocuments().values():
            for obj in doc.Objects:
                vo = getattr(obj, "ViewObject", None)
                if vo is not None and str(type(getattr(vo, "Proxy", None)).__module__).startswith("fcam"):
                    try:
                        vo.signalChangeIcon()
                    except Exception:
                        pass
    except Exception:
        pass
    try:
        from . import ribbon
        if ribbon._RIBBON.get("active"):
            ribbon.hide_ribbon(restore_tasks=False)
            ribbon.show_ribbon()
    except Exception:
        pass


_REGISTERED = False


def register_page() -> None:
    """Registra a página em Editar → Preferências (uma vez por sessão)."""
    global _REGISTERED
    if _REGISTERED or getattr(App, "_fcam_pref_page", False):
        return
    try:
        import FreeCADGui as Gui

        # O FreeCAD procura o ícone do grupo como "preferences-<grupo>" no caminho de ícones.
        try:
            from .paths import ICONS_DIR
            Gui.addIconPath(str(ICONS_DIR / "prefs"))
        except Exception:
            pass
        Gui.addPreferencePage(FcamPreferencePage, "FCam")
        _REGISTERED = True
        App._fcam_pref_page = True
    except Exception:
        pass
