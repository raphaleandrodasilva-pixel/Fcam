"""Painel de propriedades do FreeCAD escondido na bancada FCam.

(Histórico: antes aparecia só para elementos do CAM; agora toda edição é
feita nos diálogos do FCam.)

Na bancada FCam, clicar na peça (Body, Pocket, Pad…) enchia o painel de
propriedades com dados do Part Design: poluição visual para quem está
programando. Com este filtro o painel de propriedades só aparece quando a
seleção é um elemento do FCam (trabalho, setup, WCS, ferramenta, operação,
caminho/prévia). Fora da bancada (ou com a preferência desligada) nada muda.
"""

from __future__ import annotations

from typing import Any

_STATE: dict[str, Any] = {"observer": None, "active": False}


def is_fcam_object(obj: Any) -> bool:
    """Objeto criado pelo FCam (proxy do pacote fcam ou nome Fcam*)."""
    if obj is None:
        return False
    try:
        if str(getattr(obj, "Name", "")).startswith("Fcam"):
            return True
        proxy = getattr(obj, "Proxy", None)
        if proxy is not None and str(type(proxy).__module__ or "").startswith("fcam"):
            return True
        # Prévia de trajetória dentro de uma pasta do FCam.
        for parent in getattr(obj, "InList", []) or []:
            if str(getattr(parent, "Name", "")).startswith("FcamPreview"):
                return True
    except Exception:
        return False
    return False


def _property_views() -> list[Any]:
    try:
        import FreeCADGui as Gui
        mw = Gui.getMainWindow()
        try:
            from PySide6 import QtWidgets
        except ImportError:  # pragma: no cover
            from PySide2 import QtWidgets  # type: ignore
        return [w for w in mw.findChildren(QtWidgets.QWidget)
                if w.metaObject().className() == "Gui::PropertyView"]
    except Exception:
        return []


def _set_visible(visible: bool) -> None:
    for w in _property_views():
        try:
            if w.isVisible() != visible:
                w.setVisible(visible)
        except Exception:
            pass


def _selection_is_fcam() -> bool:
    try:
        import FreeCADGui as Gui
        sel = Gui.Selection.getSelection()
    except Exception:
        return False
    return bool(sel) and all(is_fcam_object(o) for o in sel)


def refresh() -> None:
    # Na bancada FCam a edição é feita nos diálogos do FCam: o painel de
    # propriedades do FreeCAD fica sempre escondido (volta ao sair da bancada).
    if _STATE["active"]:
        _set_visible(False)


class _Observer:
    def _later(self) -> None:
        try:
            try:
                from PySide6 import QtCore
            except ImportError:  # pragma: no cover
                from PySide2 import QtCore  # type: ignore
            QtCore.QTimer.singleShot(0, refresh)
        except Exception:
            refresh()

    def addSelection(self, *_a: Any) -> None:  # noqa: N802
        self._later()

    def removeSelection(self, *_a: Any) -> None:  # noqa: N802
        self._later()

    def setSelection(self, *_a: Any) -> None:  # noqa: N802
        self._later()

    def clearSelection(self, *_a: Any) -> None:  # noqa: N802
        self._later()


def _enabled_by_preference() -> bool:
    try:
        from . import preferences
        return preferences.get_bool("CamOnlyProperties")
    except Exception:
        return True


def activate() -> None:
    """Liga o filtro (chamado ao entrar na bancada FCam)."""
    if not _enabled_by_preference():
        deactivate()
        return
    import FreeCADGui as Gui
    # Observador de uma versão anterior do módulo (recarregar o FCam) ainda
    # registrado: remove, senão a regra antiga continua mostrando o painel.
    old = getattr(Gui, "_fcam_property_observer", None)
    if old is not None and old is not _STATE["observer"]:
        try:
            Gui.Selection.removeObserver(old)
        except Exception:
            pass
        Gui._fcam_property_observer = None
    if _STATE["observer"] is None:
        obs = _Observer()
        try:
            Gui.Selection.addObserver(obs)
            _STATE["observer"] = obs
            Gui._fcam_property_observer = obs
        except Exception:
            return
    _STATE["active"] = True
    refresh()


def deactivate() -> None:
    """Desliga o filtro e devolve o painel de propriedades (ao sair da bancada)."""
    obs = _STATE.get("observer")
    if obs is not None:
        try:
            import FreeCADGui as Gui
            Gui.Selection.removeObserver(obs)
        except Exception:
            pass
    _STATE["observer"] = None
    _STATE["active"] = False
    try:
        import FreeCADGui as Gui
        Gui._fcam_property_observer = None
    except Exception:
        pass
    _set_visible(True)
