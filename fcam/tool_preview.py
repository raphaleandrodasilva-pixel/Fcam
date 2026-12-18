"""Prévia 3D temporária da ferramenta ao clicar na árvore (Coin3D, sem alterar o documento)."""

from __future__ import annotations

import os
from typing import Any

import FreeCAD as App

try:
    from pivy import coin
except Exception:  # pragma: no cover
    coin = None  # type: ignore

_SCENE: Any = None
_CURRENT: dict[str, Any] = {"tool": None, "label": None}
_OBSERVER: Any = None


def _active_view() -> Any:
    try:
        import FreeCADGui as Gui
        if Gui.ActiveDocument is None:
            return None
        return Gui.ActiveDocument.ActiveView
    except Exception:
        return None


def _ensure_scene() -> Any:
    global _SCENE
    view = _active_view()
    if view is None or coin is None:
        return None
    try:
        from .sim import scene as simscene
    except Exception:
        return None
    # Reaproveita a cena se a vista ativa continua a mesma.
    try:
        current_view = getattr(_SCENE, "view", None) if _SCENE is not None else None
        if _SCENE is not None and current_view is view and _SCENE.available():
            return _SCENE
        if _SCENE is not None:
            try:
                _SCENE.cleanup()
            except Exception:
                pass
        _SCENE = simscene.CoinScene(view)
        return _SCENE
    except Exception:
        return None


def clear() -> None:
    global _SCENE
    _CURRENT.update({"tool": None, "label": None})
    if _SCENE is not None:
        try:
            _SCENE.cleanup()
        except Exception:
            pass
        _SCENE = None


def preview_tool(tool: Any) -> bool:
    """Desenha a ferramenta selecionada no viewport na origem do Setup (ou 0,0,0)."""
    if str(os.environ.get("QT_QPA_PLATFORM", "")).lower() in ("offscreen", "minimal"):
        return False
    if tool is None or not hasattr(tool, "Definition"):
        clear()
        return False
    scene = _ensure_scene()
    if scene is None or not scene.available():
        return False
    try:
        import FreeCAD as _App
        from . import document as camdoc
        from .sim import collision as simcol
        from .sim import scene as simscene
    except Exception:
        return False
    try:
        data = tool.Proxy.get_tool_data(tool)
    except Exception:
        return False
    if not isinstance(data, dict) or not data:
        clear()
        return False
    # Família e setup para posicionar a prévia junto ao modelo/WCS ativo.
    family = "milling"
    kind = str(data.get("type", "") or "")
    if kind.startswith("lathe_") or str(data.get("family", "")) == "turning":
        family = "turning"
    setup = None
    try:
        doc = getattr(tool, "Document", None)
        job = camdoc.find_job(doc) if doc is not None else None
        setup = getattr(job, "ActiveSetup", None) if job is not None else None
        if setup is not None:
            op_type = str(getattr(setup, "OperationType", "Milling") or "Milling")
            if op_type in ("Turning", "MillTurn") and str(data.get("tool_type", "") or "").startswith("lathe"):
                family = "turning"
        origin = (0.0, 0.0, 0.0)
        if setup is not None:
            from . import coords as coord
            ctx = coord.context_for_setup(setup)
            origin = (float(ctx.get("origin_x", 0.0)), float(ctx.get("origin_y", 0.0)),
                      float(ctx.get("origin_z", 0.0)))
    except Exception:
        origin = (0.0, 0.0, 0.0)
    holder = simcol.ensure_holder(data, None, ask=False)
    try:
        solids = simcol.tool_solids_for_pose(data, origin, family=family, holder=holder,
                                             tool_type=str(data.get("type", "") or ""))
        grouped = simcol.group_solids(solids)
    except Exception:
        grouped = {}
    ok = False
    colors = {"cut": (1.0, 0.54, 0.12), "shank": (0.78, 0.82, 0.86), "holder": (0.33, 0.38, 0.43)}
    trans = {"cut": 0.15, "shank": 0.20, "holder": 0.25}
    for name in ("cut", "shank", "holder"):
        shape = grouped.get(name)
        if shape is None:
            try:
                scene.set_empty(f"tool_preview_{name}")
            except Exception:
                pass
            continue
        try:
            verts, tris = simscene.shape_mesh(shape, tolerance=0.4)
        except Exception:
            verts, tris = [], []
        if verts and tris:
            # A malha já está na posição global (origin): translação zero.
            scene.set_tool_mesh(f"tool_preview_{name}", ("preview", getattr(tool, "Name", "")),
                                verts, tris, colors[name], trans[name], (0.0, 0.0, 0.0), visible=True)
            ok = True
    _CURRENT.update({"tool": tool, "label": str(data.get("name", "") or getattr(tool, "Label", ""))})
    return ok


class _ToolSelectionObserver:
    """Observador de seleção do FreeCAD: clique em ferramenta mostra a prévia."""

    def _update(self, doc_name: str = "") -> None:
        try:
            import FreeCADGui as Gui
            selection = list(Gui.Selection.getSelection() or [])
        except Exception:
            selection = []
        tool = None
        for obj in selection:
            if hasattr(obj, "Definition") and hasattr(obj, "Number") and hasattr(obj, "ToolName"):
                tool = obj
                break
        if tool is not None:
            try:
                preview_tool(tool)
            except Exception:
                pass
        else:
            clear()

    def addSelection(self, doc: str, obj: str = "", sub: str = "", pnt: Any = None) -> None:  # noqa: N802
        self._update(doc)

    def removeSelection(self, doc: str, obj: str = "", sub: str = "", pnt: Any = None) -> None:  # noqa: N802
        self._update(doc)

    def setSelection(self, doc: str) -> None:  # noqa: N802
        self._update(doc)

    def clearSelection(self, doc: str) -> None:  # noqa: N802
        self._update(doc)


def install() -> None:
    """Instala o observador de seleção uma vez (quando a GUI está ativa)."""
    global _OBSERVER
    if _OBSERVER is not None or not getattr(App, "GuiUp", False):
        return
    try:
        import FreeCADGui as Gui
        # O observador fica guardado no módulo FreeCAD (sobrevive ao recarrega):
        # remove o da carga anterior para não acumular instâncias antigas.
        stale = getattr(App, "_fcam_tool_observer", None)
        if stale is not None:
            try:
                Gui.Selection.removeObserver(stale)
            except Exception:
                pass
        _OBSERVER = _ToolSelectionObserver()
        Gui.Selection.addObserver(_OBSERVER)
        App._fcam_tool_observer = _OBSERVER
    except Exception:
        _OBSERVER = None


def remove_observer() -> None:
    global _OBSERVER
    if _OBSERVER is None:
        return
    try:
        import FreeCADGui as Gui
        Gui.Selection.removeObserver(_OBSERVER)
    except Exception:
        pass
    if getattr(App, "_fcam_tool_observer", None) is _OBSERVER:
        App._fcam_tool_observer = None
    _OBSERVER = None
    clear()
