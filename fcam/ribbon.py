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


def _op_item(kind: str, label: str | None = None) -> dict[str, str]:
    spec = operations.OP_TYPES.get(kind, {})
    return {
        "command": f"Fcam_Op_{kind}", "kind": kind,
        "label": label or str(spec.get("label", kind)),
        "icon": str(spec.get("icon", "fcam_operation")),
    }


def _cmd_item(command: str, label: str, icon: str) -> dict[str, str]:
    return {"command": command, "label": label, "icon": icon}


TABS: list[dict[str, Any]] = [
    {
        "title": "Fresamento",
        "groups": [
            ("Configurar", [
                _cmd_item("Fcam_NewJob", "Novo trabalho", "fcam_job"),
                _cmd_item("Fcam_NewSetup", "Novo setup", "fcam_setup"),
                _cmd_item("Fcam_ToolManager", "Ferramentas", "fcam_tool_manager"),
            ]),
            ("2D", [_op_item(k) for k in (
                "mill_adaptive", "mill_pocket_2d", "mill_face", "mill_contour_2d",
                "mill_slot", "mill_trace", "mill_chamfer_2d", "mill_engrave",
            )]),
            ("3D", [_op_item(k) for k in (
                "mill_3d_roughing", "mill_3d_parallel", "mill_3d_waterline",
                "mill_3d_horizontal", "mill_3d_scallop", "mill_3d_pencil", "mill_3d_rest",
            )]),
            ("Furação", [_op_item(k) for k in ("mill_drill", "mill_bore", "mill_circle", "mill_thread")]),
            ("Ações", [
                _cmd_item("Fcam_VerifyPosition", "Verificar posição", "verify"),
                _cmd_item("Fcam_Simulate", "Simular", "simulate"),
                _cmd_item("Fcam_PostFanuc", "G-code", "tools_export"),
            ]),
        ],
    },
    {
        "title": "Torneamento",
        "groups": [
            ("Configurar", [
                _cmd_item("Fcam_NewJob", "Novo trabalho", "fcam_job"),
                _cmd_item("Fcam_NewSetupTurning", "Novo setup de torno", "fcam_setup"),
                _cmd_item("Fcam_ToolManagerTurning", "Ferramentas de torno", "fcam_tool_manager"),
            ]),
            ("Torneamento", [_op_item(k) for k in (
                "lathe_face", "lathe_profile", "lathe_bore", "lathe_groove",
                "lathe_partoff", "lathe_thread",
            )]),
            ("Furação", [_op_item("lathe_drill")]),
            ("Ações", [
                _cmd_item("Fcam_VerifyPosition", "Verificar posição", "verify"),
                _cmd_item("Fcam_Simulate", "Simular", "simulate"),
                _cmd_item("Fcam_PostFanuc", "G-code", "tools_export"),
            ]),
        ],
    },
    {
        "title": "Fio",
        "groups": [
            ("Configurar", [
                _cmd_item("Fcam_NewJob", "Novo trabalho", "fcam_job"),
                _cmd_item("Fcam_NewSetupWire", "Novo setup de fio", "fcam_setup"),
                _cmd_item("Fcam_WireTech", "Fio e tecnologia", "fcam_tool_manager"),
            ]),
            ("2 eixos", [_op_item(k) for k in ("wire_contour", "wire_nocore")]),
            ("Cônico e 4 eixos", [_op_item(k) for k in ("wire_taper", "wire_4axis")]),
            ("Ações", [
                _cmd_item("Fcam_VerifyPosition", "Verificar posição", "verify"),
                _cmd_item("Fcam_Simulate", "Simular", "simulate"),
                _cmd_item("Fcam_PostFanuc", "G-code", "tools_export"),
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
        " padding:6px 16px; margin-right:2px; border-top-left-radius:6px; border-top-right-radius:6px; font-weight:600; }"
        "QTabBar::tab:selected { background:#FFFFFF; color:#0B6FD6; border-bottom:2px solid #0B6FD6; }"
        "QToolButton { border:1px solid transparent; border-radius:6px; background:transparent; color:#26384B;"
        " padding:2px 4px; }"
        "QToolButton:hover { background:#E8F2FF; border-color:#B9D5F5; }"
        "QToolButton:disabled { color:#9AA8B7; }"
        "QToolButton::menu-indicator { image:none; }"
        "QLabel#RibbonGroupTitle { color:#64748B; font-size:11px; font-weight:600; }"
        "QFrame#RibbonGroup { background:transparent; }"
        "QFrame#RibbonSeparator { background:#D3DCE6; max-width:1px; min-width:1px; margin:8px 4px; }"
    )


def _make_group(group: dict[str, Any], owner: QtWidgets.QWidget | None = None) -> QtWidgets.QWidget:
    title, items = group
    frame = QtWidgets.QFrame()
    frame.setObjectName("RibbonGroup")
    layout = QtWidgets.QVBoxLayout(frame)
    layout.setContentsMargins(6, 4, 6, 2)
    layout.setSpacing(2)
    row = QtWidgets.QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(4)
    for item in items[:3]:
        btn = QtWidgets.QToolButton(frame)
        btn.setObjectName(f"RibbonBtn_{item['command']}")
        btn.setToolButtonStyle(QtCore.Qt.ToolButtonTextUnderIcon)
        btn.setIcon(QtGui.QIcon(icon_path(item["icon"])))
        btn.setIconSize(QtCore.QSize(28, 28))
        btn.setText(item["label"])
        btn.setFixedSize(82, 58)
        btn.setToolTip(item["label"])
        available = _command_available(item["command"])
        btn.setEnabled(available)
        if not available:
            btn.setToolTip("em desenvolvimento")
        btn.clicked.connect(lambda _checked=False, c=item["command"]: _run_command(c))
        row.addWidget(btn)
    menu_btn = QtWidgets.QToolButton(frame)
    menu_btn.setObjectName(f"RibbonMenu_{title}")
    menu_btn.setText("▾")
    menu_btn.setToolTip(f"Todos os itens: {title}")
    menu_btn.setPopupMode(QtWidgets.QToolButton.InstantPopup)
    menu_btn.setFixedSize(22, 58)
    menu = QtWidgets.QMenu(menu_btn)
    for item in items:
        act = menu.addAction(QtGui.QIcon(icon_path(item["icon"])), item["label"])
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
    layout.addWidget(label)
    return frame


def build_ribbon(parent: Any) -> QtWidgets.QToolBar:
    toolbar = QtWidgets.QToolBar("Fcam CAM", parent)
    toolbar.setObjectName("FcamRibbonToolbar")
    toolbar.setMovable(False)
    toolbar.setFloatable(False)
    toolbar.setIconSize(QtCore.QSize(28, 28))
    _style_ribbon(toolbar)
    tabs = QtWidgets.QTabWidget()
    tabs.setObjectName("FcamRibbonTabs")
    tabs.setDocumentMode(True)
    for tab in TABS:
        page = QtWidgets.QWidget()
        page.setObjectName(f"RibbonTab_{tab['title']}")
        row = QtWidgets.QHBoxLayout(page)
        row.setContentsMargins(6, 2, 6, 0)
        row.setSpacing(0)
        groups = tab["groups"]
        for gi, group in enumerate(groups):
            row.addWidget(_make_group(group, page))
            if gi < len(groups) - 1:
                sep = QtWidgets.QFrame()
                sep.setObjectName("RibbonSeparator")
                sep.setFrameShape(QtWidgets.QFrame.VLine)
                row.addWidget(sep)
        row.addStretch(1)
        tabs.addTab(page, tab["title"])
    toolbar.addWidget(tabs)
    return toolbar


def _build_menu(main_window: Any) -> Any:
    menu_bar = main_window.menuBar()
    target = None
    for action in menu_bar.actions():
        if action.text().replace("&", "").strip() == "Fcam CAM" and action.menu() is not None:
            target = action.menu()
            break
    created = False
    if target is None:
        target = menu_bar.addMenu("Fcam CAM")
        created = True
    target.clear()
    fresh = target.addMenu("Fresamento")
    for group_name, kinds in (("2D", ("mill_adaptive", "mill_pocket_2d", "mill_face", "mill_contour_2d",
                                      "mill_slot", "mill_trace", "mill_chamfer_2d", "mill_engrave")),
                              ("3D", ("mill_3d_roughing", "mill_3d_parallel", "mill_3d_waterline",
                                      "mill_3d_horizontal", "mill_3d_scallop", "mill_3d_pencil", "mill_3d_rest")),
                              ("Furação", ("mill_drill", "mill_bore", "mill_circle", "mill_thread"))):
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


def show_ribbon() -> Any | None:
    try:
        main_window = QtWidgets.QApplication.activeWindow()
        import FreeCADGui as Gui

        main_window = Gui.getMainWindow()
    except Exception:
        main_window = None
    if main_window is None:
        return None
    hide_ribbon()
    toolbar = build_ribbon(main_window)
    try:
        main_window.addToolBar(QtCore.Qt.TopToolBarArea, toolbar)
    except Exception:
        toolbar.show()
    toolbar.show()
    _RIBBON["toolbar"] = toolbar
    try:
        _RIBBON["menu"] = _build_menu(main_window)
        if _RIBBON["menu"] is not None:
            _RIBBON["menu"].menuAction().setVisible(True)
    except Exception:
        pass
    return toolbar


def hide_ribbon() -> None:
    toolbar = _RIBBON.get("toolbar")
    if toolbar is not None:
        try:
            toolbar.hide()
            toolbar.setParent(None)
            toolbar.deleteLater()
        except Exception:
            pass
    _RIBBON["toolbar"] = None
    menu = _RIBBON.get("menu")
    if menu is not None and _RIBBON.get("menu_created"):
        try:
            menu.menuAction().setVisible(False)
        except Exception:
            pass
    _RIBBON["menu"] = None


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
