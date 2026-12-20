"""Barra em abas estilo Fusion para a bancada Fcam (Fresamento, Torneamento, Fio)."""

from __future__ import annotations

from typing import Any

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:  # pragma: no cover
    from PySide2 import QtCore, QtGui, QtWidgets  # type: ignore

from . import operations
from .icons import icon_path

_RIBBON: dict[str, Any] = {"toolbar": None, "menu": None, "menu_created": False}


def _op_item(kind: str, label: str | None = None, short: str | None = None) -> dict[str, str]:
    spec = operations.OP_TYPES.get(kind, {})
    short_labels = {
        "mill_adaptive": "Adaptive", "mill_pocket_2d": "Cavidade\n2D", "mill_face": "Facear",
        "mill_contour_2d": "Contorno\n2D", "mill_slot": "Canal", "mill_trace": "Trace",
        "mill_chamfer_2d": "Chanfro", "mill_engrave": "Engrave",
        "mill_3d_roughing": "Cavidade\n3D", "mill_3d_parallel": "Paralelo",
        "mill_3d_waterline": "Contorno\n3D", "mill_3d_horizontal": "Horizontal",
        "mill_3d_scallop": "Scallop", "mill_3d_pencil": "Pencil", "mill_3d_rest": "Sobra",
        "mill_3d_steep_shallow": "Aço e raso", "mill_3d_spiral": "Espiral",
        "mill_3d_radial": "Radial", "mill_3d_ramp": "Rampa\n3D",
        "mill_3d_project": "Projeção\n3D", "mill_3d_pocket": "Cavidade\n3D",
        "mill_drill": "Furação", "mill_bore": "Helicoidal", "mill_circle": "Circular",
        "mill_thread": "Roscar",
        "lathe_face": "Facear", "lathe_profile": "Perfil\nexterno", "lathe_bore": "Mandrilar",
        "lathe_groove": "Canal", "lathe_partoff": "Corte", "lathe_thread": "Rosca",
        "lathe_drill": "Furar\ncentro",
        "wire_contour": "Contorno", "wire_nocore": "Sem\nretalho",
        "wire_taper": "Cônico", "wire_4axis": "4 eixos",
    }
    return {
        "command": f"Fcam_Op_{kind}", "kind": kind,
        "label": label or str(spec.get("label", kind)),
        "short": short or short_labels.get(kind) or str(spec.get("label", kind)),
        "icon": str(spec.get("icon", "fcam_operation")),
    }


def _cmd_item(command: str, label: str, icon: str, short: str | None = None) -> dict[str, str]:
    return {"command": command, "label": label, "short": short or label, "icon": icon}


def _group(title: str, items: list[dict[str, str]], show: int | None = None) -> dict[str, Any]:
    """Grupo da faixa; ``show`` limita os botões visíveis (restantes vão no menu)."""
    return {"title": title, "items": list(items),
            "show": len(items) if show is None else max(1, min(int(show), len(items)))}


TABS: list[dict[str, Any]] = [
    {
        "title": "Fresamento",
        "groups": [
            _group("Configurar", [
                _cmd_item("Fcam_NewSetup", "Novo setup", "fcam_setup", "Novo\nsetup"),
                _cmd_item("Fcam_ToolManager", "Ferramentas", "fcam_tool_manager", "Ferramentas"),
                _cmd_item("Fcam_PostManager", "Pós-processadores", "machine_mill", "Pós-\nprocessadores"),
                _cmd_item("Fcam_MachineManager", "Máquinas", "machine_mill", "Máquinas"),
            ]),
            _group("2D", [_op_item(k) for k in (
                "mill_adaptive", "mill_pocket_2d", "mill_face", "mill_contour_2d",
                "mill_slot", "mill_trace", "mill_chamfer_2d", "mill_engrave",
            )], show=4),
            _group("3D", [_op_item(k) for k in (
                "mill_3d_roughing", "mill_3d_parallel", "mill_3d_waterline",
                "mill_3d_horizontal", "mill_3d_scallop", "mill_3d_pencil", "mill_3d_rest",
                "mill_3d_steep_shallow", "mill_3d_spiral", "mill_3d_radial",
                "mill_3d_ramp", "mill_3d_project",
            )], show=3),
            _group("Furação", [_op_item(k) for k in ("mill_drill", "mill_circle", "mill_thread")], show=2),
            _group("Ações", [
                _cmd_item("Fcam_VerifyPosition", "Verificar posição", "verify", "Verificar\nposição"),
                _cmd_item("Fcam_Simulate", "Simular", "simulate", "Simular"),
                _cmd_item("Fcam_PostFanuc", "G-code", "tools_export", "G-code"),
            ]),
        ],
    },
    {
        "title": "Torneamento",
        "groups": [
            _group("Configurar", [
                _cmd_item("Fcam_NewSetupTurning", "Novo setup de torno", "fcam_setup", "Setup\ntorno"),
                _cmd_item("Fcam_ToolManagerTurning", "Ferramentas de torno", "fcam_tool_manager", "Ferramentas"),
                _cmd_item("Fcam_PostManager", "Pós-processadores", "machine_lathe", "Pós-\nprocessadores"),
                _cmd_item("Fcam_MachineManager", "Máquinas", "machine_lathe", "Máquinas"),
            ]),
            # As 6 estratégias do grupo Torneamento ficam sempre visíveis (sem menu).
            _group("Torneamento", [_op_item(k) for k in (
                "lathe_face", "lathe_profile", "lathe_bore", "lathe_groove",
                "lathe_partoff", "lathe_thread",
            )], show=6),
            _group("Furação", [_op_item("lathe_drill")]),
            _group("Ações", [
                _cmd_item("Fcam_VerifyPosition", "Verificar posição", "verify", "Verificar\nposição"),
                _cmd_item("Fcam_Simulate", "Simular", "simulate", "Simular"),
                _cmd_item("Fcam_PostFanuc", "G-code", "tools_export", "G-code"),
            ]),
        ],
    },
    {
        "title": "Fio (erosão)",
        "groups": [
            _group("Configurar", [
                _cmd_item("Fcam_NewSetupWire", "Novo setup de fio", "fcam_setup", "Setup\nfio"),
                _cmd_item("Fcam_WireTech", "Fio e tecnologia", "fcam_tool_manager", "Ferramentas"),
                _cmd_item("Fcam_PostManager", "Pós-processadores", "machine_wire", "Pós-\nprocessadores"),
                _cmd_item("Fcam_MachineManager", "Máquinas", "machine_wire", "Máquinas"),
            ]),
            _group("2 eixos", [_op_item(k) for k in ("wire_contour", "wire_nocore")]),
            _group("Cônico e 4 eixos", [_op_item(k) for k in ("wire_taper", "wire_4axis")]),
            _group("Ações", [
                _cmd_item("Fcam_VerifyPosition", "Verificar posição", "verify", "Verificar\nposição"),
                _cmd_item("Fcam_Simulate", "Simular", "simulate", "Simular"),
                _cmd_item("Fcam_PostFanuc", "G-code", "tools_export", "G-code"),
            ]),
        ],
    },
]


def _command_available(command: str) -> bool:
    try:
        from . import commands

        return bool(commands.command_available(command))
    except Exception:
        return True


def _run_command(command: str) -> None:
    try:
        import FreeCADGui as Gui

        Gui.runCommand(command)
    except Exception:
        pass


def _style_ribbon(toolbar: QtWidgets.QToolBar) -> None:
    toolbar.setStyleSheet(
        "QToolBar { background:#F8FAFC; border:none; border-bottom:1px solid #D3DCE6; spacing:0; padding:0; }"
        "QTabWidget::pane { border:none; background:#F8FAFC; }"
        "QTabBar::tab { background:#EEF3F8; color:#33475E; border:1px solid #D3DCE6; border-bottom:none;"
        " padding:7px 16px; margin-right:3px; border-top-left-radius:6px; border-top-right-radius:6px;"
        " font-weight:600; font-size:12px; min-width:72px; }"
        "QTabBar::tab:selected { background:#FFFFFF; color:#0B6FD6; border-bottom:2px solid #0B6FD6; }"
        "QToolButton { border:1px solid transparent; border-radius:6px; background:transparent; color:#26384B;"
        " padding:2px 3px; font-size:11px; }"
        "QToolButton:hover { background:#E8F2FF; border-color:#B9D5F5; }"
        "QToolButton:disabled { color:#9AA8B7; }"
        "QToolButton::menu-indicator { image:none; }"
        "QLabel#RibbonGroupTitle { color:#64748B; font-size:11px; font-weight:600; padding-top:1px; }"
        "QFrame#RibbonGroup { background:transparent; }"
        "QFrame#RibbonSeparator { background:#D3DCE6; max-width:1px; min-width:1px; margin:8px 4px; }"
    )


def _make_group(group: dict[str, Any], owner: QtWidgets.QWidget | None = None) -> QtWidgets.QWidget:
    title, items, show_n = group["title"], group["items"], int(group.get("show", len(group["items"])))
    frame = QtWidgets.QFrame()
    frame.setObjectName("RibbonGroup")
    layout = QtWidgets.QVBoxLayout(frame)
    layout.setContentsMargins(5, 3, 5, 1)
    layout.setSpacing(1)
    row = QtWidgets.QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(2)
    visible_items = items[:show_n]
    for item in visible_items:
        btn = QtWidgets.QToolButton(frame)
        btn.setObjectName(f"RibbonBtn_{item['command']}")
        btn.setToolButtonStyle(QtCore.Qt.ToolButtonTextUnderIcon)
        btn.setIcon(QtGui.QIcon(icon_path(item["icon"])))
        btn.setIconSize(QtCore.QSize(40, 40))
        display = str(item.get("short") or item.get("label") or "")
        btn.setText(display)
        btn.ensurePolished()
        fm = btn.fontMetrics()
        # Largura suficiente para a linha mais longa; nada de texto cortado.
        line_widths = [fm.horizontalAdvance(line) for line in display.split("\n")] or [fm.horizontalAdvance(display)]
        text_w = max(line_widths) + 18
        btn.setFixedSize(max(70, text_w), 80)
        btn.setToolTip(str(item["label"]))
        available = _command_available(item["command"])
        btn.setEnabled(available)
        if not available:
            btn.setToolTip("em desenvolvimento")
        btn.clicked.connect(lambda _checked=False, c=item["command"]: _run_command(c))
        row.addWidget(btn)
    if len(items) > len(visible_items):
        menu_btn = QtWidgets.QToolButton(frame)
        menu_btn.setObjectName(f"RibbonMenu_{title}")
        menu_btn.setText("▾")
        menu_btn.setToolTip(f"Todos os itens: {title}")
        menu_btn.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        menu_btn.setFixedSize(24, 80)
        menu = QtWidgets.QMenu(menu_btn)
        for item in items:
            act = menu.addAction(QtGui.QIcon(icon_path(item["icon"])), str(item.get("label", "")))
            available = _command_available(item["command"])
            act.setEnabled(available)
            if not available:
                act.setToolTip("em desenvolvimento")
            act.triggered.connect(lambda _checked=False, c=item["command"]: _run_command(c))
        menu_btn.setMenu(menu)
        row.addWidget(menu_btn)
    row.addStretch(1)
    layout.addLayout(row)
    label = QtWidgets.QLabel(title)
    label.setObjectName("RibbonGroupTitle")
    label.setAlignment(QtCore.Qt.AlignHCenter | QtCore.Qt.AlignVCenter)
    label.setMinimumHeight(14)
    layout.addWidget(label)
    return frame


def build_ribbon(parent: Any) -> QtWidgets.QToolBar:
    toolbar = QtWidgets.QToolBar("FCam", parent)
    toolbar.setObjectName("FcamRibbonToolbar")
    toolbar.setMovable(False)
    toolbar.setFloatable(False)
    toolbar.setIconSize(QtCore.QSize(40, 40))
    _style_ribbon(toolbar)
    tabs = QtWidgets.QTabWidget()
    tabs.setObjectName("FcamRibbonTabs")
    tabs.setDocumentMode(True)
    tabs.setElideMode(QtCore.Qt.ElideNone)
    try:
        tabs.tabBar().setExpanding(False)
    except Exception:
        pass
    for tab in TABS:
        page = QtWidgets.QWidget()
        page.setObjectName(f"RibbonTab_{tab['title']}")
        page_layout = QtWidgets.QVBoxLayout(page)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.setSpacing(0)
        scroll = QtWidgets.QScrollArea()
        scroll.setObjectName(f"RibbonScroll_{tab['title']}")
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAsNeeded)
        scroll.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet(
            "QScrollArea { background:transparent; border:none; }"
            "QScrollArea > QWidget > QWidget { background:transparent; }"
            "QScrollBar:horizontal { height:8px; background:#EEF3F8; margin:0; }"
            "QScrollBar::handle:horizontal { background:#B6C3D2; border-radius:4px; min-width:24px; }"
            "QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width:0; }"
        )
        content = QtWidgets.QWidget()
        content.setObjectName(f"RibbonContent_{tab['title']}")
        row = QtWidgets.QHBoxLayout(content)
        row.setContentsMargins(6, 2, 6, 0)
        row.setSpacing(0)
        groups = tab["groups"]
        for gi, group in enumerate(groups):
            row.addWidget(_make_group(group, content))
            if gi < len(groups) - 1:
                sep = QtWidgets.QFrame()
                sep.setObjectName("RibbonSeparator")
                sep.setFrameShape(QtWidgets.QFrame.VLine)
                row.addWidget(sep)
        row.addStretch(1)
        content.adjustSize()
        ch = max(96, int(content.sizeHint().height()) + 10)
        scroll.setFixedHeight(ch)
        scroll.setWidget(content)
        page_layout.addWidget(scroll)
        tabs.addTab(page, tab["title"])
    toolbar.addWidget(tabs)
    try:
        # Não impor largura mínima maior que a janela: a faixa ocupa a própria
        # linha inteira (addToolBarBreak em show_ribbon) e acompanha o FreeCAD.
        toolbar.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        toolbar.setMinimumWidth(0)
    except Exception:
        pass
    return toolbar


def _build_menu(main_window: Any) -> Any:
    menu_bar = main_window.menuBar()
    target = None
    for action in menu_bar.actions():
        if action.text().replace("&", "").strip() == "FCam" and action.menu() is not None:
            target = action.menu()
            break
    created = False
    if target is None:
        target = menu_bar.addMenu("FCam")
        created = True
    target.clear()
    fresh = target.addMenu("Fresamento")
    for group_name, kinds in (("2D", ("mill_adaptive", "mill_pocket_2d", "mill_face", "mill_contour_2d",
                                      "mill_slot", "mill_trace", "mill_chamfer_2d", "mill_engrave")),
                              ("3D", ("mill_3d_roughing", "mill_3d_parallel", "mill_3d_waterline",
                                      "mill_3d_horizontal", "mill_3d_scallop", "mill_3d_pencil", "mill_3d_rest",
                                      "mill_3d_steep_shallow", "mill_3d_spiral", "mill_3d_radial",
                                      "mill_3d_ramp", "mill_3d_project")),
                              ("Furação", ("mill_drill", "mill_circle", "mill_thread"))):
        sub = fresh.addMenu(group_name)
        for kind in kinds:
            item = _op_item(kind)
            act = sub.addAction(QtGui.QIcon(icon_path(item["icon"])), item["label"])
            available = _command_available(item["command"])
            act.setEnabled(available)
            if not available:
                act.setToolTip("em desenvolvimento")
            act.triggered.connect(lambda _checked=False, c=item["command"]: _run_command(c))
    turn = target.addMenu("Torneamento")
    for kind in ("lathe_face", "lathe_profile", "lathe_bore", "lathe_groove",
                 "lathe_partoff", "lathe_thread", "lathe_drill"):
        item = _op_item(kind)
        act = turn.addAction(QtGui.QIcon(icon_path(item["icon"])), item["label"])
        available = _command_available(item["command"])
        act.setEnabled(available)
        if not available:
            act.setToolTip("em desenvolvimento")
        act.triggered.connect(lambda _checked=False, c=item["command"]: _run_command(c))
    wire = target.addMenu("Fio")
    for kind in ("wire_contour", "wire_nocore", "wire_taper", "wire_4axis"):
        item = _op_item(kind)
        act = wire.addAction(QtGui.QIcon(icon_path(item["icon"])), item["label"])
        available = _command_available(item["command"])
        act.setEnabled(available)
        if not available:
            act.setToolTip("em desenvolvimento")
        act.triggered.connect(lambda _checked=False, c=item["command"]: _run_command(c))
    _RIBBON["menu_created"] = created
    return target


def _ensure_ribbon_row(main_window: Any, toolbar: Any, orig_width: int = 0) -> None:
    """Garante a faixa numa linha própria de largura total após o FreeCAD ativar.

    O FreeCAD reposiciona/restaura as barras depois do Activated(); neste
    momento a faixa pode voltar a dividir a linha com as barras nativas e
    alargar a janela. Re-dockar com um break restaura a linha inteira.
    """
    if _RIBBON.get("toolbar") is not toolbar or main_window is None:
        return
    try:
        if toolbar.parentWidget() is None:
            return
        pos = toolbar.mapTo(main_window, QtCore.QPoint(0, 0))
        full = pos.x() <= 1 and toolbar.width() >= main_window.width() - 8
        if not full:
            main_window.removeToolBar(toolbar)
            main_window.addToolBarBreak(QtCore.Qt.TopToolBarArea)
            main_window.addToolBar(QtCore.Qt.TopToolBarArea, toolbar)
            _RIBBON["broke"] = True
            toolbar.show()
        if orig_width > 0 and not main_window.isMaximized() and main_window.width() > orig_width + 4:
            try:
                min_w = max(orig_width, int(main_window.minimumSizeHint().width()))
                if main_window.width() > min_w + 4:
                    main_window.resize(min_w, main_window.height())
            except Exception:
                pass
    except Exception:
        pass


def _tasks_dock() -> Any | None:
    """Dock nativo "Tasks" do FreeCAD (painel de tarefas)."""
    try:
        import FreeCADGui as Gui

        win = Gui.getMainWindow()
        if win is None:
            return None
        for dw in win.findChildren(QtWidgets.QDockWidget):
            if str(dw.objectName()) == "Tasks" or str(dw.windowTitle()) == "Tasks":
                return dw
    except Exception:
        pass
    return None


def _native_task_active() -> bool:
    """Há um diálogo de tarefa nativo aberto (Measure, Sketcher...)?"""
    try:
        import FreeCADGui as Gui

        return bool(Gui.Control.activeDialog())
    except Exception:
        return False


def _all_overlay_panels() -> list[Any]:
    try:
        import FreeCADGui as Gui

        win = Gui.getMainWindow()
        return [tw for tw in win.findChildren(QtWidgets.QTabWidget)
                if "Overlay" in str(tw.metaObject().className())]
    except Exception:
        return []


def _show_tasks_for_dialog() -> None:
    """Mostra o Tasks enquanto um comando nativo usa o painel de tarefas.

    No modo overlay o FreeCAD reexibe outros painéis junto (ex.: Report View
    embaixo, modo "Task show"); esses voltam a ser escondidos."""
    dock = _tasks_dock()
    task_panels = _tasks_overlay_panels(dock) if dock is not None else []
    def _only_output(tw: Any) -> bool:
        try:
            texts = [str(tw.tabText(i)).lower() for i in range(tw.count())]
            return bool(texts) and all(("report" in t or "relat" in t or "python" in t) for t in texts)
        except Exception:
            return False

    others_hidden = [tw for tw in _all_overlay_panels()
                     if tw not in task_panels and (not tw.isVisible() or _only_output(tw))]
    if not _pref("HideOutputDuringTasks"):
        others_hidden = []
    _RIBBON["tasks_rehide"] = others_hidden
    for tw in task_panels:
        try:
            tw.show()
        except Exception:
            pass
    if dock is not None:
        try:
            dock.show()
            dock.raise_()
        except Exception:
            pass

    def rehide() -> None:
        for tw in others_hidden:
            try:
                if tw.isVisible():
                    tw.hide()
            except Exception:
                pass

    for delay in (0, 150, 400):
        QtCore.QTimer.singleShot(delay, rehide)


def _poll_task_dialog() -> None:
    if not _RIBBON.get("active"):
        timer = _RIBBON.pop("tasks_poll", None)
        if timer is not None:
            timer.stop()
        _RIBBON["tasks_for_dialog"] = False
        return
    active = _native_task_active()
    if active and not _RIBBON.get("tasks_for_dialog"):
        _RIBBON["tasks_for_dialog"] = True
        _show_tasks_for_dialog()
    elif active:
        # O FreeCAD reexibe painéis overlay (ex.: Report View embaixo) enquanto
        # o diálogo nativo está aberto: mantém escondidos os que já estavam.
        for tw in _RIBBON.get("tasks_rehide") or []:
            try:
                if tw.isVisible():
                    tw.hide()
            except Exception:
                pass
    elif not active and _RIBBON.get("tasks_for_dialog"):
        _RIBBON["tasks_for_dialog"] = False
        _RIBBON["tasks_rehide"] = []
        _hide_tasks_force()


def _start_task_poll() -> None:
    if _RIBBON.get("tasks_poll") is not None:
        return
    try:
        timer = QtCore.QTimer()
        timer.setInterval(300)
        timer.timeout.connect(_poll_task_dialog)
        timer.start()
        _RIBBON["tasks_poll"] = timer
    except Exception:
        pass


class _OverlayTasksGuard(QtCore.QObject):
    """Mantém escondido o painel overlay do Tasks enquanto a bancada FCam está
    ativa (o gerenciador de overlay do FreeCAD tenta reexibi-lo)."""

    def eventFilter(self, obj: Any, event: Any) -> bool:  # noqa: N802
        try:
            if (event.type() == QtCore.QEvent.Show and _RIBBON.get("active")
                    and not _native_task_active()):
                QtCore.QTimer.singleShot(0, obj.hide)
        except Exception:
            pass
        return False


_OVERLAY_GUARD: Any = None


def _tasks_overlay_panels(dock: Any) -> list[Any]:
    """Painéis do modo overlay (Gui::OverlayTabWidget) que só contêm o Tasks."""
    try:
        import FreeCADGui as Gui

        win = Gui.getMainWindow()
    except Exception:
        return []
    panels: list[Any] = []
    for tw in win.findChildren(QtWidgets.QTabWidget):
        try:
            if "Overlay" not in str(tw.metaObject().className()):
                continue
            texts = [str(tw.tabText(i)) for i in range(tw.count())]
            widgets = [tw.widget(i) for i in range(tw.count())]
            if not texts:
                continue
            only_tasks = all(t == "Tasks" or w is dock for t, w in zip(texts, widgets))
            if only_tasks:
                panels.append(tw)
        except Exception:
            continue
    return panels


def _hide_tasks_overlay(dock: Any) -> None:
    global _OVERLAY_GUARD
    panels = _tasks_overlay_panels(dock)
    if not panels:
        return
    if _OVERLAY_GUARD is None:
        _OVERLAY_GUARD = _OverlayTasksGuard()
    hidden = _RIBBON.setdefault("tasks_overlay_hidden", [])
    for tw in panels:
        try:
            if tw.isVisible() and tw not in hidden:
                hidden.append(tw)
            tw.installEventFilter(_OVERLAY_GUARD)
            tw.hide()
        except Exception:
            pass


def _restore_tasks_overlay() -> None:
    for tw in _RIBBON.pop("tasks_overlay_hidden", []) or []:
        try:
            if _OVERLAY_GUARD is not None:
                tw.removeEventFilter(_OVERLAY_GUARD)
            tw.show()
        except Exception:
            pass


def _guard_tasks_dock(*_args: Any) -> None:
    """Se algum comando nativo tentar reabrir o dock Tasks na bancada FCam, esconde."""
    if not _RIBBON.get("active"):
        return
    try:
        QtCore.QTimer.singleShot(0, _hide_tasks_force)
    except Exception:
        _hide_tasks_force()


def _pref(key: str) -> bool:
    try:
        from . import preferences

        return preferences.get_bool(key)
    except Exception:
        return True


def _hide_tasks_force() -> None:
    if not _RIBBON.get("active") or _native_task_active() or not _pref("HideTasks"):
        return
    dock = _tasks_dock()
    if dock is None:
        return
    try:
        if dock.isVisible():
            dock.hide()
    except Exception:
        pass
    _hide_tasks_overlay(dock)


def _hide_tasks_dock() -> None:
    """Esconde o painel Tasks nativo somente enquanto a bancada FCam está ativa."""
    if not _pref("HideTasks"):
        return
    dock = _tasks_dock()
    if dock is None:
        return
    if "tasks_was_visible" not in _RIBBON:
        try:
            _RIBBON["tasks_was_visible"] = bool(dock.isVisible())
        except Exception:
            _RIBBON["tasks_was_visible"] = False
    try:
        if not _RIBBON.get("tasks_guard_connected"):
            dock.visibilityChanged.connect(_guard_tasks_dock)
            _RIBBON["tasks_guard_connected"] = True
    except Exception:
        pass
    _start_task_poll()
    if _native_task_active():
        return
    try:
        dock.hide()
    except Exception:
        pass
    _hide_tasks_overlay(dock)


def _restore_tasks_dock() -> None:
    timer = _RIBBON.pop("tasks_poll", None)
    if timer is not None:
        try:
            timer.stop()
        except Exception:
            pass
    _RIBBON["tasks_for_dialog"] = False
    _restore_tasks_overlay()
    dock = _tasks_dock()
    was_visible = bool(_RIBBON.pop("tasks_was_visible", False))
    if dock is not None and was_visible:
        try:
            dock.show()
        except Exception:
            pass


def show_ribbon() -> Any | None:
    try:
        main_window = QtWidgets.QApplication.activeWindow()
        import FreeCADGui as Gui

        main_window = Gui.getMainWindow()
    except Exception:
        main_window = None
    if main_window is None:
        return None
    hide_ribbon(restore_tasks=False)
    try:
        orig_width = int(main_window.width())
    except Exception:
        orig_width = 0
    toolbar = build_ribbon(main_window)
    try:
        # Coloca a faixa numa linha própria, de largura total, abaixo das barras
        # nativas do FreeCAD (sem dividir a linha nem empurrar a janela).
        main_window.addToolBarBreak(QtCore.Qt.TopToolBarArea)
        main_window.addToolBar(QtCore.Qt.TopToolBarArea, toolbar)
        _RIBBON["broke"] = True
    except Exception:
        toolbar.show()
    toolbar.show()
    _RIBBON["toolbar"] = toolbar
    _RIBBON["orig_width"] = orig_width
    # O FreeCAD restaura as barras nativas depois do Activated(): re-docka em
    # seguida (e de novo após o layout assentar) para a faixa não ser espremida.
    try:
        # Re-docka depois que o FreeCAD termina de montar as barras nativas.
        QtCore.QTimer.singleShot(250, lambda: _ensure_ribbon_row(main_window, toolbar, orig_width))
        QtCore.QTimer.singleShot(700, lambda: _ensure_ribbon_row(main_window, toolbar, orig_width))
    except Exception:
        pass
    try:
        _RIBBON["menu"] = _build_menu(main_window)
        if _RIBBON["menu"] is not None:
            _RIBBON["menu"].menuAction().setVisible(True)
    except Exception:
        pass
    _RIBBON["active"] = True
    try:
        from . import property_filter
        property_filter.activate()
    except Exception:
        pass
    try:
        from . import tree_reorder
        tree_reorder.install()
    except Exception:
        pass
    _hide_tasks_dock()
    try:
        QtCore.QTimer.singleShot(0, _hide_tasks_dock)
        QtCore.QTimer.singleShot(250, _hide_tasks_dock)
        QtCore.QTimer.singleShot(700, _hide_tasks_dock)
    except Exception:
        pass
    return toolbar


def finalize_ribbon() -> None:
    """Re-docka a faixa depois que o FreeCAD termina de ativar a bancada.

    Chamado por um timer único no InitGui (fora do Activated) para a faixa
    ocupar a linha inteira sem dividir espaço com as barras nativas.
    """
    toolbar = _RIBBON.get("toolbar")
    try:
        import FreeCADGui as Gui
        main_window = Gui.getMainWindow()
    except Exception:
        main_window = None
    if toolbar is not None and main_window is not None:
        _ensure_ribbon_row(main_window, toolbar, int(_RIBBON.get("orig_width", 0) or 0))


def hide_ribbon(*, restore_tasks: bool = True) -> None:
    try:
        from . import property_filter
        property_filter.deactivate()
    except Exception:
        pass
    try:
        from . import tree_reorder
        tree_reorder.uninstall()
    except Exception:
        pass
    toolbar = _RIBBON.get("toolbar")
    if toolbar is not None:
        try:
            if _RIBBON.get("broke"):
                win = toolbar.parentWidget()
                while win is not None and not hasattr(win, "removeToolBarBreak"):
                    win = win.parentWidget()
                if win is not None:
                    win.removeToolBarBreak(toolbar)
        except Exception:
            pass
        try:
            toolbar.hide()
            toolbar.setParent(None)
            toolbar.deleteLater()
        except Exception:
            pass
    _RIBBON["toolbar"] = None
    _RIBBON["broke"] = False
    menu = _RIBBON.get("menu")
    if menu is not None and _RIBBON.get("menu_created"):
        try:
            menu.menuAction().setVisible(False)
        except Exception:
            pass
    _RIBBON["menu"] = None
    _RIBBON["active"] = False
    if restore_tasks:
        _restore_tasks_dock()


def ribbon_toolbar() -> Any | None:
    return _RIBBON.get("toolbar")


def ribbon_snapshot(path: str, tab_index: int = 0) -> bool:
    """Salva captura da barra (usada em testes/aceite)."""
    toolbar = _RIBBON.get("toolbar")
    if toolbar is None:
        return False
    tabs = toolbar.findChild(QtWidgets.QTabWidget, "FcamRibbonTabs")
    if tabs is not None:
        tabs.setCurrentIndex(max(0, min(tabs.count() - 1, int(tab_index))))
        QtWidgets.QApplication.processEvents()
    return bool(toolbar.grab().save(str(path)))
