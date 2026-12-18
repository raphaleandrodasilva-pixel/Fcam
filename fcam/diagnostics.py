"""Diagnóstico de compatibilidade do Fcam com a versão instalada do FreeCAD.

Testa os pontos que dependem de detalhes do FreeCAD (motor do Adaptive,
OpenCASCADE, painéis da interface, menu, seleção, Measure) e grava um log com
OK / FALHOU / AVISO. Rode depois de atualizar o FreeCAD e envie o log.
"""

from __future__ import annotations

import os
import platform
import sys
import time
import traceback
from typing import Any, Callable

import FreeCAD as App

Result = tuple[str, str, str]  # (nome, status, detalhe)


def _check(results: list[Result], name: str, fn: Callable[[], str | None]) -> None:
    try:
        detail = fn()
        if isinstance(detail, str) and detail.startswith("AVISO:"):
            results.append((name, "AVISO", detail[6:].strip()))
        else:
            results.append((name, "OK", detail or ""))
    except Exception as exc:
        tb = traceback.format_exc(limit=3).strip().splitlines()
        results.append((name, "FALHOU", f"{type(exc).__name__}: {exc} | {tb[-2].strip() if len(tb) > 1 else ''}"))


# ------------------------------------------------------------------ núcleo
def _adaptive_engine() -> str:
    import area  # type: ignore

    if not hasattr(area, "Adaptive2d") or not hasattr(area, "AdaptiveOperationType"):
        raise RuntimeError("area.Adaptive2d/AdaptiveOperationType não existe")
    a2d = area.Adaptive2d()
    for attr in ("toolDiameter", "stepOverFactor", "tolerance", "Execute"):
        if not hasattr(a2d, attr):
            raise RuntimeError(f"Adaptive2d sem '{attr}'")
    return "motor do Adaptive disponível"


def _part_tool_solids() -> str:
    from .sim import collision as simcol

    tool = {"type": "flat_end_mill", "diameter": 6.0, "flute_length": 15.0,
            "overall_length": 50.0, "shank_diameter": 6.0}
    solids = simcol.group_solids(simcol.tool_solids_for_pose(tool, (0.0, 0.0, 0.0)))
    if solids.get("cut") is None:
        raise RuntimeError("sólido de corte não gerado")
    vol = float(solids["cut"].Volume)
    if vol <= 0:
        raise RuntimeError("volume do corte inválido")
    return f"sólidos da ferramenta ok (corte {vol:.0f} mm³)"


def _part_booleans() -> str:
    import Part

    box = Part.makeBox(10, 10, 10)
    cyl = Part.makeCylinder(3, 20, App.Vector(5, 5, -5))
    common = box.common(cyl)
    dist = box.distToShape(Part.makeBox(1, 1, 1, App.Vector(15, 0, 0)))[0]
    if common.Volume <= 0 or abs(dist - 5.0) > 1e-6:
        raise RuntimeError("booleano/distância com resultado inesperado")
    edge = cyl.Edges[0]
    if not hasattr(edge, "discretize"):
        raise RuntimeError("Edge.discretize ausente")
    return "booleanos, distToShape e discretize ok"


def _modules() -> str:
    missing = []
    for name in ("fcam.toolpath", "fcam.strategies_extra", "fcam.links", "fcam.post",
                 "fcam.area_adaptive", "fcam.sim.verify", "fcam.sim.playback"):
        try:
            __import__(name)
        except Exception as exc:
            missing.append(f"{name} ({exc})")
    if missing:
        raise RuntimeError("; ".join(missing))
    return "módulos do FCam importam"


# --------------------------------------------------------------- interface
def _qt() -> Any:
    try:
        from PySide6 import QtWidgets
    except ImportError:  # pragma: no cover
        from PySide2 import QtWidgets  # type: ignore
    return QtWidgets


def _tasks_panel() -> str:
    from . import ribbon

    dock = ribbon._tasks_dock()
    if dock is None:
        raise RuntimeError("dock 'Tasks' não encontrado (esconder Tasks não vai funcionar)")
    return "dock 'Tasks' encontrado"


def _overlay() -> str:
    import FreeCADGui as Gui

    win = Gui.getMainWindow()
    names = {str(w.metaObject().className()) for w in win.findChildren(_qt().QWidget)}
    if not any("OverlayTabWidget" in n for n in names):
        return "AVISO: nenhum Gui::OverlayTabWidget (modo overlay desligado ou renomeado)"
    return "painéis overlay encontrados"


def _task_control() -> str:
    import FreeCADGui as Gui

    Gui.Control.activeDialog()
    return "Gui.Control.activeDialog ok"


def _context_menu() -> str:
    QtWidgets = _qt()
    if not hasattr(QtWidgets.QApplication, "activePopupWidget"):
        raise RuntimeError("QApplication.activePopupWidget ausente")
    from . import document as camdoc

    for name in ("_keep_only_fcam_actions", "_fcam_workbench_active"):
        if not hasattr(camdoc, name):
            raise RuntimeError(f"{name} ausente")
    return "poda do menu de contexto disponível"


def _selection_api() -> str:
    import FreeCADGui as Gui

    missing = [n for n in ("addSelection", "clearSelection", "getSelectionEx", "setPreselection",
                           "clearPreselection", "addObserver", "removeObserver", "isSelected")
               if not hasattr(Gui.Selection, n)]
    if missing:
        raise RuntimeError("Gui.Selection sem: " + ", ".join(missing))
    return "API de seleção completa"


def _view_api() -> str:
    import FreeCADGui as Gui

    doc = Gui.ActiveDocument
    if doc is None:
        return "AVISO: sem documento aberto — abra um para testar a vista 3D"
    view = doc.ActiveView
    missing = [n for n in ("addEventCallbackPivy", "removeEventCallbackPivy", "getPointOnViewport",
                           "getObjectInfo", "getViewDirection", "getSceneGraph")
               if not hasattr(view, n)]
    if missing:
        raise RuntimeError("vista 3D sem: " + ", ".join(missing))
    from pivy import coin  # noqa: F401

    return "vista 3D/pivy ok"


def _measure() -> str:
    import FreeCADGui as Gui

    if "Std_Measure" not in Gui.listCommands():
        return "AVISO: comando Std_Measure não encontrado"
    return "Std_Measure disponível"


def _preferences() -> str:
    from . import preferences

    return "preferências: " + ", ".join(
        f"{k}={'sim' if preferences.get_bool(k) else 'não'}" for k in preferences.BOOL_PREFS)


# ------------------------------------------------------------------ geral
def _versions() -> str:
    ver = ".".join(str(v) for v in App.Version()[:3])
    try:
        import PySide6

        qt = "PySide6 " + PySide6.__version__
    except Exception:
        qt = "PySide2"
    return f"FreeCAD {ver} · Python {platform.python_version()} · {qt} · {platform.system()}"


def run_diagnostics(path: str | None = None) -> tuple[list[Result], str]:
    results: list[Result] = []
    _check(results, "Versões", _versions)
    _check(results, "Módulos do FCam", _modules)
    _check(results, "Motor do Adaptive (area.Adaptive2d)", _adaptive_engine)
    _check(results, "OpenCASCADE: booleanos e distância", _part_booleans)
    _check(results, "Sólidos da ferramenta", _part_tool_solids)
    _check(results, "Preferências", _preferences)
    if getattr(App, "GuiUp", False):
        _check(results, "Painel Tasks", _tasks_panel)
        _check(results, "Painéis overlay", _overlay)
        _check(results, "Diálogo de tarefas (Gui.Control)", _task_control)
        _check(results, "Menu de contexto", _context_menu)
        _check(results, "API de seleção", _selection_api)
        _check(results, "Vista 3D (eventos/projeção)", _view_api)
        _check(results, "Measure", _measure)
    else:
        results.append(("Interface", "AVISO", "FreeCAD sem interface: testes de interface pulados"))

    if path is None:
        path = os.path.join(App.getUserAppDataDir(), "fcam_diagnostico.txt")
    lines = [f"Diagnóstico FCam — {time.strftime('%Y-%m-%d %H:%M:%S')}", ""]
    for name, status, detail in results:
        lines.append(f"[{status:6}] {name}: {detail}")
    failed = sum(1 for r in results if r[1] == "FALHOU")
    lines += ["", f"Total: {len(results)} · falharam: {failed}"]
    try:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    except Exception:
        path = ""
    try:
        App.Console.PrintMessage("\n".join(lines) + "\n")
    except Exception:
        print("\n".join(lines), file=sys.stdout)
    return results, path
