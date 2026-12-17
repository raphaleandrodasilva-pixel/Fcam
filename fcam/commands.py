"""Comandos e barras de ferramentas da workbench Fcam."""

from __future__ import annotations

from typing import Any

import FreeCAD as App
import FreeCADGui as Gui

from . import document as camdoc
from .icons import icon_path

TOOLBAR = ["Fcam_NewJob", "Fcam_NewSetup", "Fcam_NewOperation", "Fcam_ToolManager"]
MENU = ["Fcam_NewJob", "Fcam_NewSetup", "Fcam_NewOperation", "Fcam_ToolManager"]


def _status(message: str, timeout: int = 7000) -> None:
    try:
        window = Gui.getMainWindow()
        if window is not None and window.statusBar() is not None:
            window.statusBar().showMessage(message, timeout)
    except Exception:
        pass


def _active_doc() -> Any:
    doc = App.ActiveDocument
    if doc is None:
        doc = App.newDocument("Fcam")
    return doc


def _selected_shape() -> tuple[Any, Any] | None:
    """Primeiro objeto selecionado com Shape válida (corpo/peça do CAD)."""
    try:
        selection = Gui.Selection.getSelectionEx()
    except Exception:
        return None
    for sel in selection:
        obj = sel.Object
        if hasattr(obj, "StockLength") or hasattr(obj, "Definition") or hasattr(obj, "Kind") or hasattr(obj, "ActiveSetup"):
            continue
        shape = getattr(obj, "Shape", None)
        if shape is None:
            continue
        try:
            if shape.isNull():
                continue
            solids = getattr(shape, "Solids", None)
            if solids is not None and len(solids) == 0:
                continue
            box = shape.BoundBox
            if box.XLength <= 0.0 or box.YLength <= 0.0 or box.ZLength <= 0.0:
                continue
        except Exception:
            continue
        # Se o usuário selecionou um recurso dentro de um Body (ex.: Pad),
        # o modelo do setup é o Body correspondente.
        body = next(
            (parent for parent in getattr(obj, "InList", []) if str(getattr(parent, "TypeId", "")) == "PartDesign::Body"),
            None,
        )
        return (body if body is not None else obj), box
    return None


def _command_resources(label: str, tooltip: str, icon: str) -> dict[str, str]:
    """Recursos de comando do FreeCAD.

    O FreeCAD usa "Pixmap" para o ícone na barra de ferramentas; "Icon" é
    mantido para versões/consumidores que leem esse nome.
    """
    path = icon_path(icon)
    return {"MenuText": label, "ToolTip": tooltip, "Pixmap": path, "Icon": path}


class NewJobCommand:
    def GetResources(self) -> dict[str, str]:
        return _command_resources(
            "Novo trabalho CAM",
            "Criar um trabalho CAM (setup, ferramentas e operações) no documento ativo",
            "fcam_job",
        )

    def IsActive(self) -> bool:
        return True

    def Activated(self) -> None:
        doc = _active_doc()
        job = camdoc.create_job(doc)
        _status(f'Trabalho CAM "{job.Label}" criado. Adicione um setup e as ferramentas.')


class NewSetupCommand:
    def GetResources(self) -> dict[str, str]:
        return _command_resources(
            "Novo setup",
            "Abrir o painel de setup. Se houver um corpo selecionado, o estoque inicial usa as medidas dele.",
            "fcam_setup",
        )

    def IsActive(self) -> bool:
        return True

    def Activated(self) -> None:
        from .setup_editor import SetupDialog

        doc = _active_doc()
        job = camdoc.ensure_job(doc)
        selected = _selected_shape()
        default_model = selected[0] if selected is not None else None
        default_stock = None
        if selected is not None:
            box = selected[1]
            default_stock = (box.XLength + 4.0, box.YLength + 4.0, box.ZLength + 2.0)
        dialog = SetupDialog(
            doc, job, None, default_model=default_model, default_stock=default_stock,
            parent=None, freecad_gui=Gui,
        )
        if dialog.exec_() and dialog.created_setup is not None:
            setup = dialog.created_setup
            _status(f'{setup.Label} criado. Estoque: {float(setup.StockLength):.1f} × {float(setup.StockWidth):.1f} × {float(setup.StockHeight):.1f} mm.')


class NewOperationCommand:
    def GetResources(self) -> dict[str, str]:
        return _command_resources(
            "Nova operação",
            "Abrir o painel de operação: ferramenta, geometria, alturas, passes e ligações",
            "mill_contour",
        )

    def IsActive(self) -> bool:
        return True

    def Activated(self) -> None:
        from .operation_editor import OperationDialog

        doc = _active_doc()
        job = camdoc.ensure_job(doc)
        dialog = OperationDialog(doc, job, None, parent=None, freecad_gui=Gui)
        if dialog.exec_() and dialog.created_operation is not None:
            op_obj = dialog.created_operation
            _status(f'Operação "{op_obj.Label}" criada como rascunho. A geração de trajetória entra na próxima etapa do núcleo 2,5D.')


class ToolManagerCommand:
    def GetResources(self) -> dict[str, str]:
        return _command_resources(
            "Gerenciador de ferramentas",
            "Abrir a biblioteca de ferramentas: criar, duplicar, editar, importar e exportar",
            "fcam_tool_manager",
        )

    def IsActive(self) -> bool:
        return True

    def Activated(self) -> None:
        from .library import shared_catalog
        from .tool_manager import ToolManagerDialog

        catalog = shared_catalog()
        window = Gui.getMainWindow()
        dialog = ToolManagerDialog(catalog, parent=None, freecad_gui=Gui)
        dialog.exec()
        if catalog.load_error:
            _status(catalog.load_error, 10000)


def register_commands() -> None:
    existing = set(Gui.listCommands())
    commands = {
        "Fcam_NewJob": NewJobCommand,
        "Fcam_NewSetup": NewSetupCommand,
        "Fcam_NewOperation": NewOperationCommand,
        "Fcam_ToolManager": ToolManagerCommand,
    }
    for name, cls in commands.items():
        if name not in existing:
            Gui.addCommand(name, cls())
