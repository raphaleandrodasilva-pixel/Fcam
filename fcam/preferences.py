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
    "AdaptiveFast": (True, "Adaptive rápido (tolerância mínima 0,05 mm no motor)",
                     "Desligado usa a tolerância da operação sem limite: mais preciso e bem mais lento."),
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
        layout.addStretch(1)

    def loadSettings(self) -> None:  # noqa: N802
        for key, cb in self._checks.items():
            cb.setChecked(get_bool(key))
        for key, sp in self._spins.items():
            sp.setValue(get_float(key))

    def saveSettings(self) -> None:  # noqa: N802
        for key, cb in self._checks.items():
            set_bool(key, cb.isChecked())
        for key, sp in self._spins.items():
            set_float(key, sp.value())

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


_REGISTERED = False


def register_page() -> None:
    """Registra a página em Editar → Preferências (uma vez por sessão)."""
    global _REGISTERED
    if _REGISTERED or getattr(App, "_fcam_pref_page", False):
        return
    try:
        import FreeCADGui as Gui

        Gui.addPreferencePage(FcamPreferencePage, "FCam")
        _REGISTERED = True
        App._fcam_pref_page = True
    except Exception:
        pass
