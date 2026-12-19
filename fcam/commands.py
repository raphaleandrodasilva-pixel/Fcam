"""Comandos e barra de ferramentas da workbench Fcam."""

from __future__ import annotations

from typing import Any

import FreeCAD as App
import FreeCADGui as Gui

from . import document as camdoc
from . import operations
from .icons import icon_path
from . import ui_messages as _uimsg  # noqa: E402

# Mantidos para compatibilidade com consumidores antigos; a barra visível é a
# faixa em abas de fcam/ribbon.py.
TOOLBAR = ["Fcam_NewJob", "Fcam_NewSetup", "Fcam_NewOperation", "Fcam_ToolManager", "Fcam_Simulate", "Fcam_PostFanuc"]
MENU = ["Fcam_NewJob", "Fcam_NewSetup", "Fcam_NewOperation", "Fcam_ToolManager", "Fcam_Simulate", "Fcam_PostFanuc",
        "Fcam_PostManager", "Fcam_MachineManager", "Separator", "Fcam_Diagnostics"]

_COMMAND_CLASSES: dict[str, Any] = {}
FAMILY_DEFAULT_SETUP_TYPE = {"milling": "Milling", "turning": "Turning", "wire": "Wire"}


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
        body = next(
            (parent for parent in getattr(obj, "InList", []) if str(getattr(parent, "TypeId", "")) == "PartDesign::Body"),
            None,
        )
        return (body if body is not None else obj), box
    return None


def _command_resources(label: str, tooltip: str, icon: str) -> dict[str, str]:
    path = icon_path(icon)
    return {"MenuText": label, "ToolTip": tooltip, "Pixmap": path, "Icon": path}


def command_available(command: str) -> bool:
    cls = _COMMAND_CLASSES.get(command)
    if cls is not None:
        try:
            return bool(cls().IsActive()) if isinstance(cls, type) else bool(cls.IsActive())
        except Exception:
            return True
    if command.startswith("Fcam_Op_"):
        return operations.is_implemented(command[len("Fcam_Op_"):])
    return True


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


def _new_setup(default_operation_type: str = "Milling", label: str = "Novo setup") -> Any | None:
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
        default_operation_type=default_operation_type, parent=None, freecad_gui=Gui,
    )
    if dialog.exec_() and dialog.created_setup is not None:
        setup = dialog.created_setup
        try:
            job.ActiveSetup = setup
        except Exception:
            pass
        _status(f'{setup.Label} criado. Estoque: {float(setup.StockLength):.1f} × {float(setup.StockWidth):.1f} × {float(setup.StockHeight):.1f} mm.')
        return setup
    return None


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
        _new_setup("Milling")


class NewSetupTurningCommand(NewSetupCommand):
    def GetResources(self) -> dict[str, str]:
        return _command_resources(
            "Novo setup de torno",
            "Criar um setup de torneamento (eixo Z, bruto cilíndrico, placa e zero na face).",
            "fcam_setup",
        )

    def Activated(self) -> None:
        _new_setup("Turning")


class NewSetupWireCommand(NewSetupCommand):
    def GetResources(self) -> dict[str, str]:
        return _command_resources(
            "Novo setup de fio",
            "Criar um setup de erosão a fio (espessura, zero e planos dos guias).",
            "fcam_setup",
        )

    def Activated(self) -> None:
        _new_setup("Wire")


def _open_tool_manager(category: str | None = None) -> None:
    from .library import shared_catalog
    from .tool_manager import ToolManagerDialog

    catalog = shared_catalog()
    dialog = ToolManagerDialog(catalog, parent=None, freecad_gui=Gui)
    if category is not None:
        try:
            keys = list(dialog._category_keys)
            if category in keys:
                dialog.category_list.setCurrentRow(keys.index(category))
        except Exception:
            pass
    dialog.exec()
    if catalog.load_error:
        _status(catalog.load_error, 10000)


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
        _open_tool_manager(None)


class ToolManagerTurningCommand(ToolManagerCommand):
    def GetResources(self) -> dict[str, str]:
        return _command_resources(
            "Ferramentas de torno",
            "Abrir o gerenciador de ferramentas filtrado em Torneamento.",
            "fcam_tool_manager",
        )

    def Activated(self) -> None:
        _open_tool_manager("turning")


class WireTechCommand(ToolManagerCommand):
    def GetResources(self) -> dict[str, str]:
        return _command_resources(
            "Fio e tecnologia",
            "Abrir ferramentas/tecnologia de fio (diâmetro, folga de faísca e tabela de passadas).",
            "fcam_tool_manager",
        )

    def Activated(self) -> None:
        _open_tool_manager("wire")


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
        from .operation_editor import new_operation_dialog

        doc = _active_doc()
        job = camdoc.ensure_job(doc)
        dialog = new_operation_dialog(doc, job, parent=None, freecad_gui=Gui)
        if dialog.exec_() and dialog.created_operation is not None:
            op_obj = dialog.created_operation
            _status(f'Operação "{op_obj.Label}" criada.')


def open_operation_for_kind(kind: str, *, parent: Any | None = None, freecad_gui: Any | None = None) -> Any | None:
    """Abre o painel já na estratégia, garantindo setup compatível com a família."""
    kind = str(kind or "")
    if not operations.is_valid_kind(kind):
        _status(f"Estratégia desconhecida: {kind}", 6000)
        return None
    if not operations.is_implemented(kind):
        _status(f'"{operations.op_type_label(kind)}" está em desenvolvimento.', 6000)
        return None
    family = operations.op_family(kind)
    doc = _active_doc()
    job = camdoc.ensure_job(doc)
    compatible = camdoc.compatible_setups(job, family)
    active = getattr(job, "ActiveSetup", None)
    if active is None or not camdoc.setup_compatible(active, family):
        if compatible:
            job.ActiveSetup = compatible[0]
        else:
            # Sem setup compatível: abre o painel de setup já com o tipo certo.
            from .setup_editor import SetupDialog

            selected = _selected_shape()
            default_model = selected[0] if selected is not None else None
            default_stock = None
            if selected is not None:
                box = selected[1]
                default_stock = (box.XLength + 4.0, box.YLength + 4.0, box.ZLength + 2.0)
            setup_dialog = SetupDialog(
                doc, job, None, default_model=default_model, default_stock=default_stock,
                default_operation_type=FAMILY_DEFAULT_SETUP_TYPE.get(family, "Milling"),
                parent=parent, freecad_gui=freecad_gui,
            )
            if not setup_dialog.exec_() or setup_dialog.created_setup is None:
                return None
            job.ActiveSetup = setup_dialog.created_setup
    from .operation_editor import new_operation_dialog

    dialog = new_operation_dialog(
        doc, job, parent=parent, freecad_gui=freecad_gui,
        initial_kind=kind, family=family,
    )
    if dialog.exec_() and dialog.created_operation is not None:
        op_obj = dialog.created_operation
        _status(f'Operação "{op_obj.Label}" criada.')
        return op_obj
    return None


class StrategyCommand:
    kind = ""

    def GetResources(self) -> dict[str, str]:
        spec = operations.OP_TYPES.get(self.kind, {})
        label = operations.op_type_label(self.kind)
        return _command_resources(label, f"Nova operação: {label}", str(spec.get("icon", "fcam_operation")))

    def IsActive(self) -> bool:
        return operations.is_implemented(self.kind)

    def Activated(self) -> None:
        open_operation_for_kind(self.kind, parent=None, freecad_gui=Gui)


def _selected_operation() -> Any | None:
    try:
        selection = Gui.Selection.getSelection()
    except Exception:
        selection = []
    for obj in selection:
        if camdoc._is_operation(obj):
            return obj
    doc = App.ActiveDocument
    if doc is None:
        return None
    job = camdoc.find_job(doc)
    if job is None:
        return None
    ops = camdoc.job_operations(job)
    return ops[-1] if ops else None


class PostManagerCommand:
    def GetResources(self) -> dict[str, str]:
        return _command_resources(
            "Pós-processadores",
            "Gerenciar pós-processadores por tipo de máquina e fabricante; criar o perfil da sua máquina.",
            "machine_mill",
        )

    def IsActive(self) -> bool:
        return True

    def Activated(self) -> None:
        from .post_manager import open_post_manager
        open_post_manager(Gui.getMainWindow())


class MachineManagerCommand:
    def GetResources(self) -> dict[str, str]:
        return _command_resources(
            "Máquinas",
            "Cadastro de máquinas CNC: cursos, rotação, trocador, WCS, pós e limites de segurança.",
            "machine_mill",
        )

    def IsActive(self) -> bool:
        return True

    def Activated(self) -> None:
        from .machine_manager import open_machine_manager
        open_machine_manager(Gui.getMainWindow())


class DiagnosticsCommand:
    def GetResources(self) -> dict[str, str]:
        return _command_resources(
            "Diagnóstico de compatibilidade",
            "Testa os pontos do FCam que dependem da versão do FreeCAD e grava um log (OK/FALHOU).",
            "verify",
        )

    def IsActive(self) -> bool:
        return True

    def Activated(self) -> None:
        try:
            from . import diagnostics

            results, path = diagnostics.run_diagnostics()
            failed = [r for r in results if r[1] == "FALHOU"]
            text = f"{len(results) - len(failed)} OK, {len(failed)} falharam.\nLog: {path}"
            if failed:
                text += "\n\n" + "\n".join(f"• {n}: {d}" for n, _s, d in failed[:10])
            try:
                from PySide6 import QtWidgets
            except ImportError:  # pragma: no cover
                from PySide2 import QtWidgets  # type: ignore
            _uimsg.information(Gui.getMainWindow(), "Diagnóstico FCam", text)
        except Exception as exc:
            _status(f"Não foi possível rodar o diagnóstico: {exc}", 8000)


class VerifyPositionCommand:
    def GetResources(self) -> dict[str, str]:
        return _command_resources(
            "Verificar posição",
            "Inspecionar o percurso: clique no caminho para posicionar a ferramenta, setas navegam, Esc sai.",
            "verify",
        )

    def IsActive(self) -> bool:
        return True

    def Activated(self) -> None:
        op = _selected_operation()
        if op is None:
            _status("Selecione uma operação CAM na árvore para verificar posição.", 6000)
            return
        try:
            from .sim import verify_position

            verify_position(op)
        except Exception as exc:
            _status(f"Não foi possível abrir a verificação de posição: {exc}", 8000)


class SimulateCommand:
    def GetResources(self) -> dict[str, str]:
        return _command_resources(
            "Simular trajetória",
            "Simular a operação selecionada com a ferramenta antes de liberar o G-code",
            "simulate",
        )

    def IsActive(self) -> bool:
        return True

    def Activated(self) -> None:
        from .sim.playback import simulate_3d

        op = _selected_operation()
        if op is None:
            _status("Selecione uma operação CAM na árvore para simular.", 6000)
            return
        try:
            window = Gui.getMainWindow()
            simulate_3d(op, parent=window, install_events=True, ask_holder=True)
            _status("Simulação 3D aberta na vista; use o painel à direita e Esc para sair.", 7000)
        except Exception as exc:
            _status(f"Não foi possível abrir a simulação 3D: {exc}", 8000)


class PostFanucCommand:
    def GetResources(self) -> dict[str, str]:
        return _command_resources(
            "Gerar G-code",
            "Pós-processar a operação selecionada com o pós-processador do setup (somente operação Gerada)",
            "tools_export",
        )

    def IsActive(self) -> bool:
        return True

    def Activated(self) -> None:
        from PySide6 import QtWidgets
        from .post import PostError, write_gcode

        op = _selected_operation()
        if op is None:
            _status("Selecione uma operação CAM na árvore para gerar o G-code.", 6000)
            return
        try:
            from .post import fanuc_gcode
            from .post_dialog import PostDialog

            dlg = PostDialog(None, operation=op)
            if dlg.exec_() != QtWidgets.QDialog.Accepted:
                return
            opts = dlg.values()
            fanuc_gcode(op, **opts)
        except PostError as exc:
            _uimsg.warning(None, "Não foi possível gerar o G-code", str(exc))
            return
        except Exception as exc:
            _uimsg.warning(None, "Não foi possível gerar o G-code", str(exc))
            return
        try:
            if str(getattr(op, "Kind", "") or "").startswith("wire_"):
                from .wire.post import incomplete_gcode_reason
                reason = incomplete_gcode_reason(op)
                if reason:
                    ans = _uimsg.question(
                        None, "G-code de fio incompleto",
                        reason + "\n\nGerar o G-code mesmo assim?",
                        QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
                        QtWidgets.QMessageBox.No,
                    )
                    if ans != QtWidgets.QMessageBox.Yes:
                        _status("Geração de G-code cancelada: trajetória incompleta.", 6000)
                        return
        except Exception:
            pass
        try:
            from . import post_profiles as _pp
            _prof = _pp.profile_for_setup(getattr(op, "Setup", None))
        except Exception:
            _prof = {}
        _ext = _pp.file_extension(_prof) if _prof else ".nc"
        default_name = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(op.Label)) + _ext
        path, _filter = QtWidgets.QFileDialog.getSaveFileName(
            None, f"Salvar programa — {_prof.get('label', 'Fanuc')}", default_name,
            "Programa CNC (*.nc *.tap *.gcode *.h *.mpf);;Todos os arquivos (*)"
        )
        if not path:
            return
        try:
            write_gcode(op, path, **opts)
            try:
                from .cutting_data import record_program_usage
                record_program_usage([op], path)
            except Exception:
                pass
            _status(f'Programa de "{op.Label}" salvo em {path}.', 8000)
        except Exception as exc:
            _uimsg.warning(None, "Não foi possível salvar o G-code", str(exc))


def register_commands() -> None:
    existing = set(Gui.listCommands())
    commands: dict[str, Any] = {
        "Fcam_NewJob": NewJobCommand,
        "Fcam_NewSetup": NewSetupCommand,
        "Fcam_NewSetupTurning": NewSetupTurningCommand,
        "Fcam_NewSetupWire": NewSetupWireCommand,
        "Fcam_NewOperation": NewOperationCommand,
        "Fcam_ToolManager": ToolManagerCommand,
        "Fcam_ToolManagerTurning": ToolManagerTurningCommand,
        "Fcam_WireTech": WireTechCommand,
        "Fcam_VerifyPosition": VerifyPositionCommand,
        "Fcam_Simulate": SimulateCommand,
        "Fcam_PostFanuc": PostFanucCommand,
        "Fcam_Diagnostics": DiagnosticsCommand,
        "Fcam_PostManager": PostManagerCommand,
        "Fcam_MachineManager": MachineManagerCommand,
    }
    for kind in operations.OP_TYPES:
        commands[f"Fcam_Op_{kind}"] = type(f"StrategyCommand_{kind}", (StrategyCommand,), {"kind": kind})
    _COMMAND_CLASSES.clear()
    _COMMAND_CLASSES.update(commands)
    for name, cls in commands.items():
        if name not in existing:
            Gui.addCommand(name, cls())
