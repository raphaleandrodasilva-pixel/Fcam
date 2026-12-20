"""Arrastar operações na árvore para reordenar o programa (bancada FCam).

O arrasto nativo do FreeCAD falha em dois casos: soltando entre duas linhas o
alvo vira o Setup e o FreeCAD barra com "Dependency loop" (a operação depende
do Setup); e, durante o arrasto, o Qt expande sozinho os itens sob o cursor
(a árvore do Body abria). Este filtro trata o arrasto de operações do FCam
antes do FreeCAD:

- qualquer ponto da linha de uma operação vale: metade de cima solta antes,
  metade de baixo solta depois;
- soltar no Setup manda para o começo do programa;
- nada é expandido e itens recolhidos continuam recolhidos.

Arrastos que não são de operações do FCam seguem o comportamento normal.
"""

from __future__ import annotations

from typing import Any

try:
    from PySide6 import QtCore, QtWidgets
except ImportError:  # pragma: no cover
    from PySide2 import QtCore, QtWidgets  # type: ignore

_STATE: dict[str, Any] = {"filters": []}
# Diagnóstico do arrasto: caminho de um arquivo de log ("" = desligado).
_LOG = ""


def _log(msg: str) -> None:
    if not _LOG:
        return
    try:
        import time
        with open(_LOG, "a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%H:%M:%S')} {msg}\n")
    except Exception:
        pass


def _dragged_operations() -> list[Any]:
    try:
        import FreeCADGui as Gui
        from . import document as camdoc
        sel = list(Gui.Selection.getSelection() or [])
    except Exception:
        return []
    ops = [o for o in sel if camdoc._is_operation(o)]
    if not ops or len(ops) != len(sel):
        return []
    setup = getattr(ops[0], "Setup", None)
    if setup is None or any(getattr(o, "Setup", None) is not setup for o in ops):
        return []
    return ops


def _setup_ops(setup: Any) -> list[Any]:
    from . import document as camdoc
    job = next((o for o in getattr(setup, "InList", []) or [] if camdoc._is_job(o)), None)
    job = job or camdoc.find_job(getattr(setup, "Document", None))
    if job is None:
        return []
    return [o for o in camdoc.job_operations(job) if getattr(o, "Setup", None) is setup]


def _target_at(tree: Any, pos: Any, dragged: list[Any]) -> tuple[Any, bool]:
    """(operação alvo, soltar depois dela) para o ponto do viewport; (None, False) se inválido."""
    item = tree.itemAt(pos)
    if item is None:
        return None, False
    label = str(item.text(0))
    setup = getattr(dragged[0], "Setup", None)
    ops = _setup_ops(setup)
    if setup is not None and label == str(getattr(setup, "Label", "")):
        first = next((o for o in ops if o not in dragged), None)
        return first, False
    for op in ops:
        if str(getattr(op, "Label", "")) == label:
            if op in dragged:
                return None, False
            rect = tree.visualItemRect(item)
            return op, pos.y() > rect.center().y()
    return None, False


def _collapsed_items(tree: Any) -> list[Any]:
    out = []
    it = QtWidgets.QTreeWidgetItemIterator(tree)
    while it.value() is not None:
        item = it.value()
        if item.childCount() and not item.isExpanded():
            out.append(item)
        it += 1
    return out


def _restore_collapsed(items: list[Any], keep: list[Any]) -> None:
    for item in items:
        try:
            if item.isExpanded() and item not in keep:
                item.setExpanded(False)
        except Exception:
            pass  # item recriado/removido pela árvore


class _TreeDropFilter(QtCore.QObject):
    def __init__(self, tree: Any):
        super().__init__(tree.viewport())
        self.tree = tree
        self._collapsed: list[Any] = []

    def _pos(self, ev: Any) -> Any:
        try:
            return ev.position().toPoint()
        except Exception:
            return ev.pos()

    def eventFilter(self, _obj: Any, ev: Any) -> bool:  # noqa: N802
        t = ev.type()
        if t not in (QtCore.QEvent.DragEnter, QtCore.QEvent.DragMove, QtCore.QEvent.Drop):
            return False
        name = {QtCore.QEvent.DragEnter: "enter", QtCore.QEvent.DragMove: "move",
                QtCore.QEvent.Drop: "drop"}.get(t, str(t))
        try:
            src = ev.source()
            if src is not self.tree:
                if name != "move":
                    _log(f"{name}: origem não é esta árvore ({type(src).__name__ if src is not None else None})")
                return False
        except Exception as exc:
            _log(f"{name}: erro lendo origem {exc}")
            return False
        ops = _dragged_operations()
        if not ops:
            if name != "move":
                try:
                    import FreeCADGui as Gui
                    sel = [getattr(o, "Label", "?") for o in Gui.Selection.getSelection()]
                except Exception:
                    sel = "?"
                _log(f"{name}: seleção não é de operações do mesmo setup: {sel}")
            return False
        if t == QtCore.QEvent.Drop:
            _tg, _af = _target_at(self.tree, self._pos(ev), ops)
            it = self.tree.itemAt(self._pos(ev))
            _log(f"drop: ops={[o.Label for o in ops]} item={it.text(0) if it else None} "
                 f"alvo={getattr(_tg, 'Label', None)} depois={_af}")
        if t == QtCore.QEvent.DragEnter:
            self._collapsed = _collapsed_items(self.tree)
            ev.acceptProposedAction()
            return True
        target, after = _target_at(self.tree, self._pos(ev), ops)
        if t == QtCore.QEvent.DragMove:
            if target is not None:
                ev.acceptProposedAction()
            else:
                ev.ignore()
            self._autoscroll(self._pos(ev))
            return True
        # Drop: reordena e não deixa o FreeCAD/Qt mexer na árvore.
        ev.setDropAction(QtCore.Qt.IgnoreAction)
        ev.accept()
        if target is not None:
            QtCore.QTimer.singleShot(0, lambda o=list(ops), tg=target, af=after: self._apply(o, tg, af))
        return True

    def _autoscroll(self, pos: Any) -> None:
        try:
            bar = self.tree.verticalScrollBar()
            h = self.tree.viewport().height()
            if pos.y() < 16:
                bar.setValue(bar.value() - 1)
            elif pos.y() > h - 16:
                bar.setValue(bar.value() + 1)
        except Exception:
            pass

    def _apply(self, ops: list[Any], target: Any, after: bool) -> None:
        from . import document as camdoc
        anchor, aft = target, after
        moved = False
        for op in ops:
            ok = camdoc.move_operation_relative(op, anchor, after=aft)
            _log(f"mover {op.Label} {'depois de' if aft else 'antes de'} {anchor.Label}: {ok}")
            if ok:
                moved = True
                anchor, aft = op, True
        try:
            setup = getattr(ops[0], "Setup", None)
            _log("ordem agora: " + ", ".join(o.Label for o in _setup_ops(setup)))
        except Exception:
            pass
        collapsed = self._collapsed
        self._collapsed = []
        if moved:
            camdoc._reselect_operation_after_drop(ops[0])
        # A árvore pode reexpandir ao reler os filhos/seleção: devolve o estado.
        keep = []
        for delay in (0, 150):
            QtCore.QTimer.singleShot(delay, lambda c=collapsed, k=keep: _restore_collapsed(c, k))


def _trees() -> list[Any]:
    try:
        import FreeCADGui as Gui
        mw = Gui.getMainWindow()
        return [w for w in mw.findChildren(QtWidgets.QTreeWidget)
                if w.metaObject().className() == "Gui::TreeWidget"]
    except Exception:
        return []


def install() -> None:
    """Liga o filtro nas árvores do FreeCAD (ao entrar na bancada FCam)."""
    uninstall()
    try:
        import FreeCADGui as Gui
        old = getattr(Gui, "_fcam_tree_filters", None) or []
        for tree, flt in old:  # versão anterior do módulo (recarregar o FCam)
            try:
                tree.viewport().removeEventFilter(flt)
            except Exception:
                pass
    except Exception:
        Gui = None  # type: ignore
    filters = []
    for tree in _trees():
        try:
            flt = _TreeDropFilter(tree)
            tree.viewport().installEventFilter(flt)
            filters.append((tree, flt))
        except Exception:
            continue
    _STATE["filters"] = filters
    _log(f"install: {len(filters)} árvore(s) com filtro")
    if Gui is not None:
        Gui._fcam_tree_filters = filters


def uninstall() -> None:
    for tree, flt in _STATE.get("filters") or []:
        try:
            tree.viewport().removeEventFilter(flt)
        except Exception:
            pass
    _STATE["filters"] = []
    try:
        import FreeCADGui as Gui
        Gui._fcam_tree_filters = []
    except Exception:
        pass
