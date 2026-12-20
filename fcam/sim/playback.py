"""V2: simulação 3D na vista do FreeCAD com painel de controle estilo Fusion."""

from __future__ import annotations

import math
from typing import Any

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:  # pragma: no cover
    from PySide2 import QtCore, QtGui, QtWidgets  # type: ignore

import FreeCAD as App
import FreeCADGui as Gui

from .. import document as camdoc
from ..icons import icon_path
from . import collision as simcol
from . import material as simmat
from . import path as simpath
from . import scene as simscene
from . import verify as simverify

try:
    from pivy import coin
except Exception:  # pragma: no cover
    coin = None  # type: ignore


_PANEL_STYLE = (
    "QWidget#FcamSimPanel { background:#FFFFFF; border:1px solid #C7D2DF; border-radius:10px; }"
    "QWidget#FcamSimPanel QLabel { color:#26384B; font-size:12px; }"
    "QWidget#FcamSimPanel QLabel#SimSection { color:#52657A; font-weight:700; font-size:11px; }"
    "QWidget#FcamSimPanel QCheckBox { color:#26384B; font-size:12px; spacing:5px; }"
    "QWidget#FcamSimPanel QRadioButton { color:#26384B; font-size:12px; spacing:4px; }"
    "QWidget#FcamSimPanel QComboBox { background:#FFFFFF; color:#26384B; border:1px solid #C7D2DF;"
    " border-radius:4px; padding:3px 6px; }"
    "QPushButton { background:#FFFFFF; color:#26384B; border:1px solid #C7D2DF; border-radius:5px;"
    " padding:4px 8px; }"
    "QPushButton:hover { background:#E8F2FF; border-color:#8CBEEE; }"
    "QPushButton#SimPlay { background:#0B6FD6; color:#FFFFFF; border-color:#0B6FD6; font-weight:700; }"
)
_BAR_STYLE = (
    "QWidget#FcamSimPlayback { background:#FFFFFF; border:1px solid #C7D2DF; border-radius:10px; }"
    "QPushButton { background:#FFFFFF; color:#26384B; border:1px solid #C7D2DF; border-radius:5px;"
    " padding:3px 7px; font-weight:700; min-width:0px; }"
    "QPushButton#SimPlay { background:#0B6FD6; color:#FFFFFF; border-color:#0B6FD6; }"
    "QLabel { color:#26384B; font-size:12px; }"
    "QSlider::groove:horizontal { height:5px; background:#DCE6F2; border-radius:2px; }"
    "QSlider::sub-page:horizontal { background:#0B6FD6; border-radius:2px; }"
    "QSlider::handle:horizontal { width:12px; margin:-4px 0; border-radius:6px; background:#0B6FD6; }"
)


# Níveis de velocidade da reprodução (pontos avançados por quadro).
SPEED_LEVELS = (("Lenta", 1.0), ("Normal", 4.0), ("Rápida", 12.0), ("Muito rápida", 30.0))


class SimControlPanel(QtWidgets.QWidget):
    def __init__(self, session: Any, parent: Any):
        super().__init__(parent)
        self.session = session
        self.setObjectName("FcamSimPanel")
        self.setAttribute(QtCore.Qt.WA_StyledBackground, True)
        self.setStyleSheet(_PANEL_STYLE)
        self.setFixedWidth(286)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(2)
        title = QtWidgets.QLabel("Simulação")
        title.setStyleSheet("font-size:14px; font-weight:700; color:#0B6FD6;")
        layout.addWidget(title)

        def section(text: str) -> None:
            lbl = QtWidgets.QLabel(text)
            lbl.setObjectName("SimSection")
            layout.addSpacing(3)
            layout.addWidget(lbl)

        section("MOSTRAR")
        self.show_tool_check = QtWidgets.QCheckBox("Ferramenta")
        self.show_shank_check = QtWidgets.QCheckBox("Haste")
        self.show_holder_check = QtWidgets.QCheckBox("Suporte")
        self.show_part_check = QtWidgets.QCheckBox("Peça")
        self.show_stock_check = QtWidgets.QCheckBox("Bruto")
        show_grid = QtWidgets.QGridLayout()
        show_grid.setContentsMargins(0, 0, 0, 0)
        show_grid.setHorizontalSpacing(6)
        show_grid.setVerticalSpacing(1)
        for idx, cb in enumerate((self.show_tool_check, self.show_shank_check, self.show_holder_check,
                                  self.show_part_check, self.show_stock_check)):
            cb.setChecked(True)
            cb.toggled.connect(self._on_option_changed)
            show_grid.addWidget(cb, idx // 2, idx % 2)
        layout.addLayout(show_grid)

        section("BRUTO")
        self.stock_solid_radio = QtWidgets.QRadioButton("Sólido")
        self.stock_transparent_radio = QtWidgets.QRadioButton("Transparente")
        self.stock_hidden_radio = QtWidgets.QRadioButton("Oculto")
        self.stock_transparent_radio.setChecked(True)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(6)
        self.stock_mode_group_qt = QtWidgets.QButtonGroup(self)
        self.stock_mode_group_qt.setExclusive(True)
        for rb in (self.stock_solid_radio, self.stock_transparent_radio, self.stock_hidden_radio):
            self.stock_mode_group_qt.addButton(rb)
            rb.toggled.connect(self._on_option_changed)
            row.addWidget(rb)
        row.addStretch(1)
        layout.addLayout(row)
        color_row = QtWidgets.QHBoxLayout()
        color_row.setSpacing(4)
        color_row.addWidget(QtWidgets.QLabel("Cor"))
        self.stock_color_combo = QtWidgets.QComboBox()
        self.stock_color_combo.setToolTip("Cor do bruto ainda não usinado (fica salva para as próximas simulações).")
        for label, rgb in simmat.STOCK_PALETTE:
            self.stock_color_combo.addItem(self._swatch(rgb), label, simmat.color_to_hex(rgb))
        self.stock_color_combo.addItem("Outra…", "custom")
        self._select_stock_color(simmat.color_to_hex(simmat.STOCK_COLOR))
        self.stock_color_combo.currentIndexChanged.connect(self._on_stock_color_changed)
        color_row.addWidget(self.stock_color_combo, 1)
        layout.addLayout(color_row)
        res_row = QtWidgets.QHBoxLayout()
        res_row.setSpacing(4)
        res_row.addWidget(QtWidgets.QLabel("Qualidade"))
        self.quality_combo = QtWidgets.QComboBox()
        for label, key in (("Fina", "fine"), ("Média", "medium"), ("Grossa", "coarse"),
                           ("Personalizada", "custom")):
            self.quality_combo.addItem(label, key)
        self.quality_combo.setCurrentIndex(1)
        self.quality_combo.setToolTip(
            "Detalhe da remoção de material. Fina: paredes e furos mais lisos, mais lenta. "
            "Grossa: mais rápida, bordas serrilhadas. Personalizada: informe a resolução em mm.")
        self.quality_combo.currentIndexChanged.connect(self._on_quality_changed)
        res_row.addWidget(self.quality_combo, 1)
        self.resolution_spin = QtWidgets.QDoubleSpinBox()
        self.resolution_spin.setRange(0.1, 20.0)
        self.resolution_spin.setDecimals(2)
        self.resolution_spin.setSingleStep(0.25)
        self.resolution_spin.setValue(1.0)
        self.resolution_spin.setSuffix(" mm")
        self.resolution_spin.setToolTip("Resolução do mapa de alturas (3 eixos) / perfil do torno.")
        self.resolution_spin.valueChanged.connect(self._on_resolution_changed)
        res_row.addWidget(self.resolution_spin)
        self.resolution_spin.setVisible(False)
        layout.addLayout(res_row)
        self.material_warning_label = QtWidgets.QLabel("")
        self.material_warning_label.setWordWrap(True)
        self.material_warning_label.setFixedWidth(260)
        self.material_warning_label.setStyleSheet("color:#8A5A00; font-size:10px;")
        self.material_warning_label.setSizePolicy(QtWidgets.QSizePolicy.Preferred, QtWidgets.QSizePolicy.Minimum)
        layout.addWidget(self.material_warning_label)

        section("COMPARAÇÃO")
        compare_row = QtWidgets.QHBoxLayout()
        compare_row.setSpacing(4)
        self.compare_check = QtWidgets.QCheckBox("Comparar com a peça")
        self.compare_check.setToolTip(
            "Compara o bruto restante com a peça: verde = ok, azul = sobremetal, vermelho = invasão."
        )
        self.compare_check.toggled.connect(self._on_option_changed)
        compare_row.addWidget(self.compare_check)
        compare_row.addStretch(1)
        compare_row.addWidget(QtWidgets.QLabel("tol."))
        self.compare_tol_spin = QtWidgets.QDoubleSpinBox()
        self.compare_tol_spin.setRange(0.001, 10.0)
        self.compare_tol_spin.setDecimals(3)
        self.compare_tol_spin.setSingleStep(0.01)
        self.compare_tol_spin.setValue(0.05)
        self.compare_tol_spin.setSuffix(" mm")
        self.compare_tol_spin.setFixedWidth(84)
        self.compare_tol_spin.setToolTip("Tolerância da comparação em mm (verde dentro, azul acima, vermelho abaixo).")
        self.compare_tol_spin.valueChanged.connect(self._on_option_changed)
        compare_row.addWidget(self.compare_tol_spin)
        layout.addLayout(compare_row)
        self.compare_info_label = QtWidgets.QLabel("")
        self.compare_info_label.setWordWrap(True)
        self.compare_info_label.setStyleSheet("color:#33475E; font-size:10px;")
        self.compare_info_label.setVisible(False)
        layout.addWidget(self.compare_info_label)

        section("TRAJETÓRIA")
        self.path_all_radio = QtWidgets.QRadioButton("Toda")
        self.path_current_radio = QtWidgets.QRadioButton("Até a posição atual")
        self.path_hidden_radio = QtWidgets.QRadioButton("Oculta")
        self.path_all_radio.setChecked(True)
        self.path_mode_group_qt = QtWidgets.QButtonGroup(self)
        self.path_mode_group_qt.setExclusive(True)
        path_row = QtWidgets.QHBoxLayout()
        path_row.setSpacing(4)
        for rb in (self.path_all_radio, self.path_current_radio, self.path_hidden_radio):
            self.path_mode_group_qt.addButton(rb)
            rb.toggled.connect(self._on_option_changed)
            path_row.addWidget(rb)
        path_row.addStretch(1)
        layout.addLayout(path_row)
        self.show_rapids_check = QtWidgets.QCheckBox("Mostrar rápidos")
        self.show_rapids_check.setChecked(True)
        self.show_rapids_check.toggled.connect(self._on_option_changed)
        layout.addWidget(self.show_rapids_check)

        section("ALCANCE")
        self.scope_combo = QtWidgets.QComboBox()
        self.scope_combo.addItem("Operação selecionada", "selected")
        self.scope_combo.addItem("Todas as operações do setup", "setup")
        self.scope_combo.currentIndexChanged.connect(self._on_scope_changed)
        layout.addWidget(self.scope_combo)

        section("OCORRÊNCIAS")
        self.issues_list = QtWidgets.QListWidget()
        self.issues_list.setMaximumHeight(58)
        self.issues_list.setStyleSheet(
            "QListWidget { background:#F8FAFC; color:#26384B; border:1px solid #D7E0EA; border-radius:4px; font-size:11px; }"
            "QListWidget::item { padding:2px 4px; }"
        )
        self.issues_list.itemClicked.connect(self._on_issue_clicked)
        self.issues_list.setToolTip("Use “Verificar colisões” para procurar colisões no percurso.")
        self.scan_btn = QtWidgets.QPushButton("Verificar colisões")
        self.scan_btn.setToolTip("Procura colisões de ferramenta/suporte com a peça e o bruto em todo o percurso.")
        self.scan_btn.clicked.connect(self._on_scan_clicked)
        layout.addWidget(self.scan_btn)
        layout.addWidget(self.issues_list)
        self.exit_btn = QtWidgets.QPushButton("Sair")
        self.exit_btn.setToolTip("Fecha a simulação/verificação e volta à vista normal (Esc).")
        self.exit_btn.clicked.connect(self._on_exit_clicked)
        layout.addWidget(self.exit_btn)
        # aliases usados em testes
        self.stock_mode_group = (self.stock_solid_radio, self.stock_transparent_radio, self.stock_hidden_radio)

    def _on_exit_clicked(self, *_args: Any) -> None:
        try:
            self.session.close()
        except Exception:
            pass

    def _on_scan_clicked(self, *_args: Any) -> None:
        fn = getattr(self.session, "scan_path_collisions", None)
        if fn is None:
            return
        self.scan_btn.setEnabled(False)
        try:
            issues = fn(with_progress=True)
            if not issues and self.issues_list.toolTip() != "Verificação cancelada pelo usuário.":
                self.issues_list.addItem("Nenhuma colisão no percurso.")
        finally:
            self.scan_btn.setEnabled(True)

    def _on_option_changed(self, *_args: Any) -> None:
        self.session._apply_panel_options()

    def _on_scope_changed(self, *_args: Any) -> None:
        self.session.set_scope(str(self.scope_combo.currentData() or "selected"))

    def _on_resolution_changed(self, value: float) -> None:
        self.session.set_material_resolution(float(value))

    @staticmethod
    def _swatch(rgb: Any) -> Any:
        pix = QtGui.QPixmap(14, 14)
        pix.fill(QtGui.QColor.fromRgbF(float(rgb[0]), float(rgb[1]), float(rgb[2])))
        return QtGui.QIcon(pix)

    def _select_stock_color(self, hex_color: str) -> None:
        combo = self.stock_color_combo
        combo.blockSignals(True)
        idx = combo.findData(hex_color)
        if idx < 0:
            rgb = simmat.hex_to_color(hex_color)
            if rgb is not None:
                combo.insertItem(combo.count() - 1, self._swatch(rgb), f"Personalizada {hex_color}", hex_color)
                idx = combo.findData(hex_color)
        combo.setCurrentIndex(max(0, idx))
        combo.blockSignals(False)

    def _on_stock_color_changed(self, *_args: Any) -> None:
        data = str(self.stock_color_combo.currentData() or "")
        if data == "custom":
            cur = simmat.STOCK_COLOR
            col = QtWidgets.QColorDialog.getColor(
                QtGui.QColor.fromRgbF(float(cur[0]), float(cur[1]), float(cur[2])), self, "Cor do bruto")
            if not col.isValid():
                self._select_stock_color(simmat.color_to_hex(cur))
                return
            data = col.name()
            self._select_stock_color(data)
        rgb = simmat.hex_to_color(data)
        if rgb is not None:
            self.session.set_stock_color(rgb)

    def _on_quality_changed(self, *_args: Any) -> None:
        level = str(self.quality_combo.currentData() or "medium")
        self.resolution_spin.setVisible(level == "custom")
        if level != "custom":
            self.session.set_material_resolution(self.session.resolution_for_level(level))

    def _on_issue_clicked(self, item: Any) -> None:
        try:
            row = self.issues_list.row(item)
            self.session.goto_issue(row)
        except Exception:
            pass


class SimPlaybackBar(QtWidgets.QWidget):
    def __init__(self, session: Any, parent: Any):
        super().__init__(parent)
        self.session = session
        self.setObjectName("FcamSimPlayback")
        self.setAttribute(QtCore.Qt.WA_StyledBackground, True)
        self.setStyleSheet(_BAR_STYLE)
        self.setFixedHeight(38)
        self._icons = {name: QtGui.QIcon(icon_path(name)) for name in (
            "sim_start", "sim_prev", "sim_play", "sim_pause", "sim_next", "sim_end")}
        self._play_icon_name = "sim_play"
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(10, 4, 10, 4)
        layout.setSpacing(5)
        self.start_btn = QtWidgets.QPushButton()
        self.prev_btn = QtWidgets.QPushButton()
        self.play_btn = QtWidgets.QPushButton()
        self.play_btn.setObjectName("SimPlay")
        self.next_btn = QtWidgets.QPushButton()
        self.end_btn = QtWidgets.QPushButton()
        for btn, icon_name, tip, width in (
            (self.start_btn, "sim_start", "Início", 34),
            (self.prev_btn, "sim_prev", "Voltar um", 34),
            (self.play_btn, "sim_play", "Play/Pausa", 42),
            (self.next_btn, "sim_next", "Avançar um", 34),
            (self.end_btn, "sim_end", "Fim", 34),
        ):
            btn.setIcon(self._icons[icon_name])
            btn.setIconSize(QtCore.QSize(16, 16))
            btn.setToolTip(tip)
            btn.setFixedSize(width, 30)
            btn.setCursor(QtCore.Qt.PointingHandCursor)
            layout.addWidget(btn)
        self.start_btn.clicked.connect(session.goto_start)
        self.prev_btn.clicked.connect(lambda: session.step(-1))
        self.play_btn.clicked.connect(session.toggle_play)
        self.next_btn.clicked.connect(lambda: session.step(1))
        self.end_btn.clicked.connect(session.goto_end)
        self.slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.slider.setMinimum(0)
        self.slider.setMaximum(max(0, len(session.points) - 1))
        self.slider.valueChanged.connect(self._on_slider)
        layout.addWidget(self.slider, 1)
        self.progress_label = QtWidgets.QLabel("0%")
        layout.addWidget(self.progress_label)
        layout.addWidget(QtWidgets.QLabel("velocidade"))
        self.speed_combo = QtWidgets.QComboBox()
        for label, val in SPEED_LEVELS:
            self.speed_combo.addItem(label, val)
        self.speed_combo.setToolTip("Velocidade da reprodução.")
        self.set_speed_value(float(getattr(session, "speed", 4.0) or 4.0))
        self.speed_combo.currentIndexChanged.connect(self._on_speed)
        layout.addWidget(self.speed_combo)
        self._syncing = False

    def _on_slider(self, value: int) -> None:
        if self._syncing:
            return
        self.session.set_point(int(value))

    def _on_speed(self, *_args: Any) -> None:
        self.session.set_speed(float(self.speed_combo.currentData() or 4.0))

    def speed_value(self) -> float:
        return float(self.speed_combo.currentData() or 4.0)

    def set_speed_value(self, value: float) -> None:
        """Seleciona o nível mais próximo (sem disparar o sinal)."""
        idx = min(range(len(SPEED_LEVELS)), key=lambda i: abs(SPEED_LEVELS[i][1] - float(value)))
        self.speed_combo.blockSignals(True)
        self.speed_combo.setCurrentIndex(idx)
        self.speed_combo.blockSignals(False)

    def sync(self, index: int, total: int) -> None:
        self._syncing = True
        self.slider.blockSignals(True)
        self.slider.setMaximum(max(0, total - 1))
        self.slider.setValue(max(0, min(total - 1, index)))
        self.slider.blockSignals(False)
        self._syncing = False
        pct = 0 if total <= 1 else int(round(100.0 * index / (total - 1)))
        self.progress_label.setText(f"{pct}%")
        icon_name = "sim_pause" if self.session.playing else "sim_play"
        if icon_name != self._play_icon_name:
            self.play_btn.setIcon(self._icons[icon_name])
            self._play_icon_name = icon_name


def _op_context(operation: Any) -> dict[str, Any]:
    setup = getattr(operation, "Setup", None)
    model = getattr(setup, "Model", None) if setup is not None else None
    tool = simverify._tool_data(operation)
    return {
        "operation": operation,
        "setup": setup,
        "tool": tool,
        "part_shape": getattr(model, "Shape", None) if model is not None else None,
        "stock_shape": simscene.stock_shape_for_setup(setup) if setup is not None else None,
        "family": "turning" if str(getattr(operation, "Kind", "") or "").startswith("lathe_") else "milling",
    }


class Simulation3DSession(simverify.VerifyPositionSession):
    """V2: simulação 3D com painel (mostrar, bruto, trajetória, controles, alcance)."""

    def __init__(self, operation: Any, parent: Any | None = None, *, view: Any | None = None,
                 ask_holder: bool = False, holder: dict[str, Any] | None = None,
                 install_ui: bool = True, install_events: bool = True, scope: str = "selected"):
        self.playing = False
        self.speed = simverify._pref_speed()
        self.scope = str(scope or "selected")
        self.panel: Any | None = None
        self.playback_bar: Any | None = None
        self._timer: Any | None = None
        self._scope_ops: list[Any] = [operation]
        self._scope_paths: list[dict[str, Any]] = []
        self._scope_contexts: list[dict[str, Any]] = []
        self._combined = False
        # Opções do painel (V2).
        self._show_tool = True
        self._show_shank = True
        self._show_holder = True
        self._show_part = True
        self._show_stock = True
        self._stock_mode = "transparent"
        self._path_mode = "all"
        self._show_rapids = True
        self._v3_cut_tracker = None
        self._v4_issues: list[dict[str, Any]] = []
        self.material: Any = None
        self.material_resolution = 1.0
        self._measure_distances = False
        self._check_cut_collision = False
        self._last_material_mesh_key: Any = None
        self._material_warns: list[str] = []
        self._compare_enabled = False
        self._compare_tolerance = 0.05
        self._compare_cache_key: Any = None
        self._compare_target: Any = None
        self._compare_stats: dict[str, Any] = {}
        try:
            from .. import preferences
            _rgb = simmat.hex_to_color(preferences.get_string("SimStockColor", ""))
            if _rgb is not None:
                simmat.set_stock_color(_rgb)
        except Exception:
            pass
        super().__init__(operation, parent=parent, view=view, ask_holder=ask_holder, holder=holder,
                         install_ui=False, install_events=install_events)
        self._build_simulation_ui(parent)
        self._medium_resolution = self._auto_resolution()
        if abs(self.material_resolution - 1.0) < 1e-9:
            self.material_resolution = self._medium_resolution
        self._init_material()
        if install_ui:
            self._layout_overlays()
        if self.points:
            self.set_point(0)
        if hasattr(self, "panel") and self.panel is not None:
            self.panel.issues_list.clear()
        self._v4_issues = []
        self.issues: list[dict[str, Any]] = self._v4_issues
        # A verificação de colisões não roda mais ao abrir: é um comando do
        # painel ("Verificar colisões"), executado só quando o usuário pede.

    # ----------------------------------------------------------- painel V2
    def _parent(self) -> Any:
        if self.parent_widget is None:
            try:
                self.parent_widget = Gui.getMainWindow()
            except Exception:
                self.parent_widget = None
        return self.parent_widget

    def _build_simulation_ui(self, parent: Any | None) -> None:
        parent = parent or self._parent()
        if parent is None:
            return
        self.parent_widget = parent
        # Reaproveita a barra de informação do V1.
        if self.info_bar is None:
            from . import info as siminfo

            self.info_bar = siminfo.SimInfoBar(parent)
            self.info_bar.show()
        self.panel = SimControlPanel(self, parent)
        self.panel.show()
        self.playback_bar = SimPlaybackBar(self, parent)
        self.playback_bar.show()
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._on_tick)
        try:
            parent.installEventFilter(self)
        except Exception:
            pass
        self._hidden_doc_objects: list[Any] = []
        self._hide_document_models()
        self._apply_panel_options()
        self._update_playback()

    def _hide_document_models(self) -> None:
        """Esconde a peça (e o corpo do bruto sólido) originais do documento durante a
        simulação: a cena desenha a própria peça/bruto, e o objeto original visível
        ignoraria a opção "Peça" do painel. Restaurado em close()."""
        setups = [ctx.get("setup") for ctx in (getattr(self, "_scope_contexts", None) or [])]
        setups.append(getattr(self, "setup", None))
        objs: list[Any] = []
        for setup in setups:
            if setup is None:
                continue
            cands = [getattr(setup, "Model", None)]
            if str(getattr(setup, "StockMode", "")) == "Solid":
                cands.append(getattr(setup, "StockObject", None))
            for obj in cands:
                if obj is not None and obj not in objs:
                    objs.append(obj)
        # Trajetórias das operações no documento: a simulação desenha a sua própria
        # (opções "Trajetória"); as do documento ficariam sempre visíveis por cima.
        try:
            from .. import document as _camdoc
            op = getattr(self, "operation", None)
            job = next((o for o in getattr(op, "InList", []) if hasattr(o, "ActiveSetup")), None)
            for o in (_camdoc.job_operations(job) if job is not None else [op]):
                if o is not None and o not in objs:
                    objs.append(o)
        except Exception:
            pass
        for obj in objs:
            try:
                vo = obj.ViewObject
                if vo is not None and bool(vo.Visibility):
                    vo.Visibility = False
                    self._hidden_doc_objects.append(obj)
            except Exception:
                pass

    def _restore_document_models(self) -> None:
        for obj in getattr(self, "_hidden_doc_objects", []) or []:
            try:
                obj.ViewObject.Visibility = True
            except Exception:
                pass
        self._hidden_doc_objects = []

    def _viewport_rect(self) -> tuple[int, int, int, int] | None:
        """Retângulo do viewport 3D em coordenadas do parent (main window)."""
        parent = self._parent()
        if parent is None:
            return None
        widget = getattr(self, "_widget", None)
        if widget is not None:
            try:
                if widget.isVisible() or widget.width() > 100:
                    tl = widget.mapTo(parent, QtCore.QPoint(0, 0))
                    w, h = int(widget.width()), int(widget.height())
                    if w > 200 and h > 150:
                        return int(tl.x()), int(tl.y()), w, h
            except Exception:
                pass
        try:
            # Sem o widget da vista: reserva uma margem para as barras laterais
            # e para o painel nativo de Tarefas do FreeCAD.
            pw, ph = int(parent.width()), int(parent.height())
            return (0, 40, max(320, pw - 60), max(240, ph - 190))
        except Exception:
            return None

    def _auto_resolution(self) -> float:
        """Resolução inicial pelo tamanho do bruto.

        ~300 células no lado maior (mín. 0,25 mm) e no máximo ~120 mil células:
        com a atualização só da faixa alterada a grade fina não pesa no play, e
        paredes de cavidade/furos deixam de ficar serrilhadas.
        """
        base = 1.0
        try:
            if self.family == "turning" or self.stock_shape is None:
                return base
            box = self.stock_shape.BoundBox
            lx, ly = float(box.XLength), float(box.YLength)
            major = max(lx, ly)
            res = max(major / 300.0, math.sqrt(max(1e-9, lx * ly) / 120000.0), 0.25)
            return min(20.0, math.ceil(res * 20.0) / 20.0)
        except Exception:
            return base

    def _layout_overlays(self) -> None:
        parent = self._parent()
        if parent is None:
            return
        try:
            pw, ph = int(parent.width()), int(parent.height())
        except Exception:
            return
        vp = self._viewport_rect()
        if vp is None:
            vx, vy, vw, vh = 0, 40, pw, max(240, ph - 190)
        else:
            vx, vy, vw, vh = vp
        # As dicas amarelas pertencem ao Verificar posição; a simulação não as usa.
        for attr in ("info_bubble", "hint_label"):
            w = getattr(self, attr, None)
            if w is not None:
                try:
                    w.hide()
                except Exception:
                    pass
        bar_h = int(self.playback_bar.height()) if self.playback_bar is not None else 38
        bar_h = max(38, bar_h)
        info_h = 30
        bar_y = vy + vh - info_h - bar_h - 8
        if self.info_bar is not None:
            self.info_bar.setGeometry(vx, vy + max(0, vh - info_h), vw, info_h)
            self.info_bar.raise_()
        if self.playback_bar is not None:
            w = min(760, max(360, vw - 40))
            if vw < 400:
                w = max(240, vw - 12)
            x = vx + max(4, (vw - w) // 2)
            self.playback_bar.setGeometry(x, bar_y, w, bar_h)
            self.playback_bar.raise_()
        if self.panel is not None:
            panel_w = 286
            try:
                self.panel.layout().activate()
            except Exception:
                pass
            content_h = int(self.panel.sizeHint().height())
            try:
                hfw = int(self.panel.heightForWidth(panel_w))
                if hfw > 0:
                    content_h = max(content_h, hfw)
            except Exception:
                pass
            avail_h = max(220, (bar_y - 10) - (vy + 8))
            ph_panel = max(220, min(content_h + 2, avail_h))
            px = max(vx + 8, vx + vw - panel_w - 10)
            py = vy + 8
            self.panel.setGeometry(px, py, panel_w, ph_panel)
            self.panel.raise_()

    def _apply_panel_options(self) -> None:
        if self.panel is not None:
            self._show_tool = bool(self.panel.show_tool_check.isChecked())
            self._show_shank = bool(self.panel.show_shank_check.isChecked())
            self._show_holder = bool(self.panel.show_holder_check.isChecked())
            self._show_part = bool(self.panel.show_part_check.isChecked())
            self._show_stock = bool(self.panel.show_stock_check.isChecked())
            if self.panel.stock_solid_radio.isChecked():
                self._stock_mode = "solid"
            elif self.panel.stock_hidden_radio.isChecked():
                self._stock_mode = "hidden"
            else:
                self._stock_mode = "transparent"
            if self.panel.path_hidden_radio.isChecked():
                self._path_mode = "hidden"
            elif self.panel.path_current_radio.isChecked():
                self._path_mode = "current"
            else:
                self._path_mode = "all"
            self._show_rapids = bool(self.panel.show_rapids_check.isChecked())
            try:
                self._compare_enabled = bool(self.panel.compare_check.isChecked())
                self._compare_tolerance = float(self.panel.compare_tol_spin.value())
            except Exception:
                pass
        self._refresh_scene_visibility()
        self._refresh_path_scene()
        if self.scene is not None and self.scene.available():
            if self._show_part and self.part_shape is not None:
                self.scene.set_visible("part", True)
            else:
                self.scene.set_visible("part", False)
            if self.material is not None:
                # O bruto restante é desenhado pela malha de remoção de material.
                self.scene.set_visible("stock", False)
                self._refresh_material_scene()
            elif self._show_stock and self._stock_mode != "hidden" and self.stock_shape is not None:
                trans = 0.0 if self._stock_mode == "solid" else 0.6
                self.scene.set_shape("stock", self.stock_shape, simmat.STOCK_COLOR,
                                     transparency=trans, tolerance=0.8, visible=True)
                self.scene.set_visible("stock", True)
            else:
                self.scene.set_visible("stock", False)
            self._refresh_stock_edges()

    def _stock_edge_segments(self) -> list[Any]:
        """Arestas do bruto (contorno original) como segmentos; cache por bruto."""
        shape = self.stock_shape
        if shape is None:
            return []
        cache = getattr(self, "_stock_edges_cache", None)
        if cache is not None and cache[0] is shape:
            return cache[1]
        segs: list[Any] = []
        try:
            for edge in shape.Edges:
                n = 2 if "Line" in str(type(getattr(edge, "Curve", None)).__name__) else 24
                pts = edge.discretize(n)
                for a, b in zip(pts, pts[1:]):
                    segs.append(((float(a.x), float(a.y), float(a.z)), (float(b.x), float(b.y), float(b.z))))
        except Exception:
            segs = []
        self._stock_edges_cache = (shape, segs)
        return segs

    def _refresh_stock_edges(self) -> None:
        if self.scene is None or not self.scene.available():
            return
        show = bool(self._show_stock and self._stock_mode != "hidden" and self.stock_shape is not None)
        segs = self._stock_edge_segments() if show else []
        self.scene.set_polyline("stock_edges", segs, (0.18, 0.20, 0.22), width=1.5, visible=bool(segs))

    def _refresh_scene_visibility(self) -> None:
        if self.scene is None or not self.scene.available():
            return
        if self._is_wire():
            self.scene.set_visible("tool_cut", False)
            self.scene.set_visible("tool_shank", False)
            self.scene.set_visible("tool_holder", False)
            self.scene.set_visible("part", bool(self._show_part))
            self.scene.set_visible("wire_guide_upper", True)
            self.scene.set_visible("wire_guide_lower", True)
            self.scene.set_visible("wire_line", True)
            if not self._show_stock or self._stock_mode == "hidden" or self.material is None:
                self.scene.set_visible("stock", bool(self._show_stock and self._stock_mode != "hidden"
                                                     and self.stock_shape is not None and self.material is None))
            return
        self.scene.set_visible("tool_cut", bool(self._show_tool))
        self.scene.set_visible("tool_shank", bool(self._show_shank))
        self.scene.set_visible("tool_holder", bool(self._show_holder))
        self._apply_doc_tool_visibility()
        self.scene.set_visible("part", bool(self._show_part))
        if not self._show_stock or self._stock_mode == "hidden":
            self.scene.set_visible("stock", False)

    # --------------------------------------------------------- V3 material
    def _is_wire(self) -> bool:
        return str(getattr(self, "kind", "") or "").startswith("wire_")

    def _init_material(self) -> None:
        self.material = None
        self._compare_cache_key = None
        self._compare_target = None
        self._compare_stats = {}
        if self.panel is not None:
            try:
                self.panel.compare_info_label.setVisible(False)
            except Exception:
                pass
        if self._is_wire():
            if self.panel is not None:
                try:
                    self.panel.material_warning_label.setText(
                        "Simulação de fio: o fio é desenhado entre os guias superior e inferior."
                    )
                except Exception:
                    pass
            return
        if self.stock_shape is None and self.family != "turning":
            return
        res = float(self.material_resolution)
        try:
            if self.family == "turning":
                setup = getattr(self.operation, "Setup", None)
                if setup is None:
                    return
                from ..lathe import geo as lgeo

                ctx = lgeo.setup_context(setup, None)
                self.material = simmat.LatheRemoval(
                    ctx["cx"], ctx["cy"], ctx["face_z"], ctx["stock_radius"],
                    ctx["stock_top"], ctx["stock_bottom"], resolution=res,
                    operation_kind=str(getattr(self.operation, "Kind", "") or ""),
                )
            else:
                self.material = simmat.HeightmapRemoval(self.stock_shape, resolution=res)
        except Exception:
            self.material = None
        if self.panel is not None:
            warns = []
            if self.material is not None and self.material.warnings:
                for w in self.material.warnings:
                    wl = str(w or "").lower()
                    if "rebaixo" in wl or "undercut" in wl or "mapa de alturas 3 eixos" in wl:
                        continue  # limitação técnica fica na documentação, não polui o painel
                    warns.append(w)
            self._material_warns = list(warns)
            self._update_material_warning()
            self.panel.resolution_spin.blockSignals(True)
            self.panel.resolution_spin.setValue(float(self.material_resolution))
            self.panel.resolution_spin.blockSignals(False)
            try:
                self._layout_overlays()
            except Exception:
                pass

    def _update_material_warning(self) -> None:
        if self.panel is None:
            return
        # Aviso curto e somente do que afeta esta simulação (o teste da
        # OpenCamLib é do gerador 3D, não do visualizador de material).
        warn = " ".join(w for w in self._material_warns if w)
        self.panel.material_warning_label.setText(warn)
        self.panel.material_warning_label.setVisible(bool(warn))
        try:
            self._layout_overlays()
        except Exception:
            pass

    def _material_context(self, point_index: int) -> dict[str, Any]:
        if self._combined and self._scope_contexts:
            oi = int(self.points[point_index].get("source_op", 0)) if self.points else 0
            return self._scope_contexts[max(0, min(len(self._scope_contexts) - 1, oi))]
        mode = ""
        try:
            mode = str(self.operation.Proxy.get_parameters(self.operation).get("passes", {}).get("thread_mode", "") or "")
        except Exception:
            mode = ""
        return {
            "operation": self.operation, "setup": self.setup, "tool": self.tool,
            "part_shape": self.part_shape, "stock_shape": self.stock_shape, "family": self.family,
            "mode": mode,
        }

    def _apply_material_range(self, start: int, end: int, mat: Any) -> None:
        if not self.points:
            return
        start = max(0, int(start)); end = min(len(self.points) - 1, int(end))
        for i in range(start, end + 1):
            p = dict(self.points[i])
            if i > 0 and self.points[i - 1].get("source_op") == p.get("source_op"):
                prev = self.points[i - 1]
                p["prev"] = {"x": prev.get("x", 0.0), "y": prev.get("y", 0.0), "z": prev.get("z", 0.0)}
                p["prev_global"] = tuple(prev.get("global", (0.0, 0.0, 0.0)))
            ctx = self._material_context(i)
            op_idx = int(p.get("source_op", 0) or 0)
            mat.apply_point(p, ctx, op_index=op_idx)

    def _update_material(self, index: int) -> None:
        mat = getattr(self, "material", None)
        if mat is None:
            return
        mat.step_to(int(index), self._apply_material_range)

    def _compute_compare(self) -> dict[str, Any] | None:
        mat = self.material
        part = self.part_shape
        if mat is None or part is None:
            return None
        from . import compare as simcompare
        key = (id(mat), id(part), getattr(mat, "resolution", 0.0), self.family)
        if key != self._compare_cache_key:
            self._compare_cache_key = key
            try:
                if isinstance(mat, simmat.HeightmapRemoval):
                    self._compare_target = simcompare.heightmap_target(mat, part)
                elif isinstance(mat, simmat.LatheRemoval):
                    self._compare_target = simcompare.lathe_target(mat, part)
                else:
                    self._compare_target = None
            except Exception:
                self._compare_target = None
        if self._compare_target is None:
            return None
        try:
            if isinstance(mat, simmat.HeightmapRemoval):
                comp = simcompare.classify_heightmap(mat, self._compare_target, self._compare_tolerance)
            elif isinstance(mat, simmat.LatheRemoval):
                comp = simcompare.classify_lathe(mat, self._compare_target, self._compare_tolerance)
            else:
                comp = None
        except Exception:
            comp = None
        if comp is not None:
            self._compare_stats = dict(comp.get("stats", {}))
            # Valores em mm pelo motor de simulação (mesmo alvo em cache).
            try:
                from . import engine as simengine
                dev = simengine.deviation(mat, part, self._compare_tolerance, target=self._compare_target)
                self._compare_stats["max_stock"] = float(dev.get("max_stock", 0.0))
                self._compare_stats["max_gouge"] = float(dev.get("max_gouge", 0.0))
                self._compare_stats["gouge_points"] = list(dev.get("gouge_points") or [])[:5]
            except Exception:
                pass
        return comp

    def _update_compare_label(self) -> None:
        if self.panel is None:
            return
        lbl = self.panel.compare_info_label
        if not self._compare_enabled:
            lbl.setVisible(False)
            return
        stats = self._compare_stats or {}
        if not stats or not stats.get("total"):
            lbl.setText("Comparação indisponível (sem peça/modelo).")
        else:
            text = (f"Verde {stats['ok_pct']:.0f}% · azul {stats['stock_pct']:.0f}% · "
                    f"vermelho {stats['gouge_pct']:.0f}% (tol. {self._compare_tolerance:g} mm)")
            if "max_gouge" in stats:
                text += (f"\nInvasão máx. {stats['max_gouge']:.3f} mm · "
                         f"sobra máx. {stats.get('max_stock', 0.0):.3f} mm")
            gp = stats.get("gouge_points") or []
            if gp and float(stats.get("max_gouge", 0.0)) > self._compare_tolerance:
                g = gp[0]
                where = (f"X {g['x']:.2f} Y {g['y']:.2f}" if "x" in g else f"Z {g.get('z', 0.0):.2f}")
                text += f"\nPior invasão em {where}"
            lbl.setText(text)
        lbl.setToolTip(
            "Verde: dentro da tolerância. Azul: sobremetal restante. Vermelho: invasão da peça. "
            "Ajuste a tolerância ao lado."
        )
        lbl.setVisible(True)

    def set_compare(self, enabled: bool, tolerance: float | None = None) -> None:
        self._compare_enabled = bool(enabled)
        if tolerance is not None:
            self._compare_tolerance = max(0.001, min(10.0, float(tolerance)))
        if self.panel is not None:
            try:
                self.panel.compare_check.blockSignals(True)
                self.panel.compare_check.setChecked(self._compare_enabled)
                self.panel.compare_check.blockSignals(False)
                self.panel.compare_tol_spin.blockSignals(True)
                self.panel.compare_tol_spin.setValue(self._compare_tolerance)
                self.panel.compare_tol_spin.blockSignals(False)
            except Exception:
                pass
        self._last_material_mesh_key = None
        self._refresh_material_scene()

    def _refresh_material_scene(self) -> None:
        mat = getattr(self, "material", None)
        if mat is None:
            self._update_compare_label()
            return
        comp = self._compute_compare() if self._compare_enabled else None
        self._update_compare_label()
        if self.scene is None or not self.scene.available():
            return
        visible = bool(self._show_stock and self._stock_mode != "hidden")
        if not visible:
            self.scene.set_visible("stock_material", False)
            self._last_material_mesh_key = None
            return
        key = (id(mat), getattr(mat, "state_version", 0), getattr(mat, "resolution", 0.0),
               self._stock_mode, self._compare_enabled,
               round(self._compare_tolerance, 6) if self._compare_enabled else 0.0)
        if key == self._last_material_mesh_key:
            self.scene.set_visible("stock_material", True)
            return
        last = self._last_material_mesh_key
        take = getattr(mat, "take_dirty_rows", None)
        dirty = take() if take is not None else "all"
        # Só a faixa de linhas que a ferramenta mexeu (malha inteira era
        # remontada e reenviada a cada quadro).
        if (comp is None and dirty != "all" and last is not None and last[0] == key[0]
                and last[2:] == key[2:] and hasattr(self.scene, "update_colored_mesh_range")):
            ok = True
            if dirty is not None:
                vstart, verts, fstart, colors = mat.mesh_rows(dirty[0], dirty[1])
                ok = self.scene.update_colored_mesh_range("stock_material", vstart, verts, fstart, colors)
            if ok:
                self.scene.set_visible("stock_material", True)
                self._last_material_mesh_key = key
                return
        try:
            if comp is not None:
                if isinstance(mat, simmat.HeightmapRemoval):
                    verts, tris, colors = mat.mesh(cell_colors=comp.get("cell_colors"))
                else:
                    verts, tris, colors = mat.mesh(slice_colors=comp.get("slice_colors"))
            else:
                verts, tris, colors = mat.mesh()
        except Exception:
            verts, tris, colors = mat.mesh()
        trans = 0.0 if self._stock_mode == "solid" else 0.45
        self.scene.set_colored_mesh("stock_material", verts, tris, colors,
                                    transparency=trans, visible=True)
        self._last_material_mesh_key = key

    def set_stock_color(self, rgb: Any) -> None:
        simmat.set_stock_color(rgb)
        try:
            from .. import preferences
            preferences.set_string("SimStockColor", simmat.color_to_hex(rgb))
        except Exception:
            pass
        self._rebuild_material()

    def _rebuild_material(self) -> None:
        idx = int(self.current_index)
        self._init_material()
        if self.material is not None and self.points:
            self.material.applied_index = -1
            self.material.snapshots.clear()
            self._last_material_mesh_key = None
            self._compare_cache_key = None
            self._compare_target = None
            self._update_material(idx)
            self._refresh_material_scene()
        self._apply_panel_options()

    QUALITY_FACTORS = {"fine": 0.5, "medium": 1.0, "coarse": 2.5}

    def resolution_for_level(self, level: str) -> float:
        """Resolução (mm) do nível Fina/Média/Grossa, relativa à automática do bruto."""
        base = float(getattr(self, "_medium_resolution", 0.0) or self._auto_resolution())
        res = base * self.QUALITY_FACTORS.get(str(level), 1.0)
        return max(0.1, min(20.0, round(res * 20.0) / 20.0))

    def set_material_resolution(self, resolution: float) -> None:
        resolution = max(0.1, min(20.0, float(resolution)))
        if abs(resolution - self.material_resolution) < 1e-9:
            return
        self.material_resolution = resolution
        idx = int(self.current_index)
        self._init_material()
        if self.material is not None and self.points:
            self.material.applied_index = -1
            self.material.snapshots.clear()
            self._last_material_mesh_key = None
            self._compare_cache_key = None
            self._compare_target = None
            self._update_material(idx)
            self._refresh_material_scene()

    def _refresh_path_scene(self) -> None:
        if self.scene is None or not self.scene.available():
            return
        if self._path_mode == "hidden":
            for nm in ("path_cut", "path_rapid", "path_other"):
                self.scene.set_visible(nm, False)
            return
        limit = None
        if self._path_mode == "current":
            limit = int(getattr(self, "current_index", 0))
        cut, rapid, other = [], [], []
        for seg in self.segments:
            if limit is not None and int(seg.get("index", 0)) >= limit:
                continue
            mtype = str(seg.get("type", "cut"))
            if mtype == "cut":
                cut.append((seg["a"], seg["b"]))
            elif mtype in ("rapid", "retract"):
                rapid.append((seg["a"], seg["b"]))
            else:
                other.append((seg["a"], seg["b"]))
        self.scene.set_polyline("path_cut", cut, (0.12, 0.56, 1.0), width=2.6,
                                visible=(self._path_mode != "hidden"))
        self.scene.set_polyline("path_rapid", rapid if self._show_rapids else [],
                                (0.95, 0.62, 0.10), width=1.2,
                                visible=(self._path_mode != "hidden" and self._show_rapids))
        self.scene.set_polyline("path_other", other if self._show_rapids else [],
                                (0.95, 0.45, 0.10), width=2.2,
                                visible=(self._path_mode != "hidden" and self._show_rapids))

    # --------------------------------------------------------- navegação
    def _update_playback(self) -> None:
        if self.playback_bar is not None:
            self.playback_bar.sync(self.current_index, max(1, len(self.points)))

    def _wire_move(self, move_index: int) -> dict[str, Any]:
        moves = self.path.get("moves", []) if isinstance(self.path, dict) else []
        if not moves:
            return {}
        return moves[max(0, min(len(moves) - 1, int(move_index)))]

    def _refresh_wire_scene(self) -> None:
        if self.scene is None or not self.scene.available():
            return
        mv = self._wire_move(self.current_move_index)
        ox, oy, oz = self.origin
        gu = mv.get("guide_upper")
        gl = mv.get("guide_lower")
        if not (isinstance(gu, (list, tuple)) and len(gu) == 2 and isinstance(gl, (list, tuple)) and len(gl) == 2):
            gu = gl = [float(self.current_wcs[0]), float(self.current_wcs[1])]
        data = self.path.get("data", {}) if isinstance(self.path, dict) else {}
        wm = data.get("wire", {}) if isinstance(data, dict) else {}
        su = wm.get("setup", {}) if isinstance(wm, dict) else {}
        z_up = float(su.get("guide_upper", self.current_world[2] + 25.0))
        z_lo = float(su.get("guide_lower", self.current_world[2] - 25.0))
        up_world = (float(gu[0]) + ox, float(gu[1]) + oy, z_up + oz)
        lo_world = (float(gl[0]) + ox, float(gl[1]) + oy, z_lo + oz)
        try:
            import Part
            up_shape = Part.makeCylinder(3.2, 7.0, App.Vector(up_world[0], up_world[1], up_world[2] - 3.5), App.Vector(0, 0, 1))
            lo_shape = Part.makeCylinder(3.2, 7.0, App.Vector(lo_world[0], lo_world[1], lo_world[2] - 3.5), App.Vector(0, 0, 1))
            self.scene.set_shape("wire_guide_upper", up_shape, (0.36, 0.42, 0.48), transparency=0.05, tolerance=0.4)
            self.scene.set_shape("wire_guide_lower", lo_shape, (0.36, 0.42, 0.48), transparency=0.05, tolerance=0.4)
        except Exception:
            pass
        self.scene.set_polyline("wire_line", [(lo_world, up_world)], (0.86, 0.16, 0.12), width=2.4, visible=True)

    def _update_position(self, world: tuple[float, float, float], wcs: tuple[float, float, float],
                         point_index: int, move_index: int) -> None:
        if self._is_wire():
            self.current_world = world
            self.current_wcs = wcs
            self.current_index = int(point_index)
            self.current_move_index = int(move_index)
            self.last_collision = {"collision": False, "colliding": [], "distances": {}}
            self._refresh_wire_scene()
            info = simpath.move_info(self.operation, self.current_move_index,
                                     self.current_index, max(1, len(self.points)))
            if self.info_bar is not None:
                self.info_bar.set_info(info, wcs, self.last_collision)
            if self.hint_label is not None:
                self.hint_label.setText("Simulação de fio: percurso entre os guias superior e inferior.")
            self._refresh_scene_visibility()
            if self._path_mode == "current":
                self._refresh_path_scene()
            self._update_playback()
            return
        super()._update_position(world, wcs, point_index, move_index)
        self._refresh_scene_visibility()
        if self._path_mode == "current":
            self._refresh_path_scene()
        self._update_playback()

    def set_speed(self, value: float) -> None:
        self.speed = max(0.25, min(50.0, float(value)))
        if self.playback_bar is not None:
            self.playback_bar.set_speed_value(self.speed)
        self._update_playback()

    def goto_start(self) -> None:
        self.pause()
        self.set_point(0)

    def goto_end(self) -> None:
        self.pause()
        self.set_point(max(0, len(self.points) - 1))

    def toggle_play(self) -> None:
        if self.playing:
            self.pause()
        else:
            self.play()

    def play(self) -> None:
        if not self.points:
            return
        if self.current_index >= len(self.points) - 1:
            self.set_point(0)
        self.playing = True
        if self._timer is not None:
            self._timer.start()
        self._update_playback()

    def pause(self) -> None:
        was_playing = self.playing
        self.playing = False
        if self._timer is not None:
            self._timer.stop()
        if was_playing and self.points and not self.closed:
            self.set_point(self.current_index)  # checagem completa no ponto parado
        else:
            self._update_playback()

    def _on_tick(self) -> None:
        if not self.playing:
            return
        advance = max(1, int(round(self.speed)))
        nxt = self.current_index + advance
        if nxt >= len(self.points) - 1:
            self.set_point(len(self.points) - 1)
            self.pause()
        else:
            self.set_point(nxt)

    def set_scope(self, scope: str) -> None:
        scope = "setup" if str(scope) == "setup" else "selected"
        if self.scope == scope:
            return
        self.pause()
        self.scope = scope
        self._rebuild_scope()

    def _rebuild_scope(self) -> None:
        if self.scope != "setup":
            return
        op = self.operation
        job = next((o for o in getattr(op, "InList", []) if hasattr(o, "ActiveSetup")), None)
        setup = getattr(op, "Setup", None)
        ops = []
        if job is not None:
            for o in camdoc.job_operations(job):
                if getattr(o, "Setup", None) == setup and str(getattr(o, "Status", "")) == "Gerada":
                    ops.append(o)
        if op not in ops:
            ops.insert(0, op)
        if len(ops) <= 1:
            return
        self._scope_ops = ops
        self._scope_paths = []
        self._scope_contexts = []
        combined_points: list[dict[str, Any]] = []
        combined_segments: list[dict[str, Any]] = []
        for oi, op_i in enumerate(ops):
            p = simpath.build_path(op_i)
            ctx = _op_context(op_i)
            self._scope_paths.append(p)
            self._scope_contexts.append(ctx)
            offset = len(combined_points)
            for pi, pt in enumerate(p.get("points", [])):
                q = dict(pt)
                q["source_op"] = oi
                q["source_index"] = pi
                q["index"] = offset + pi
                combined_points.append(q)
            for seg in p.get("segments", []):
                qs = dict(seg)
                qs["index"] = len(combined_segments)
                qs["source_op"] = oi
                p0 = dict(qs["p0"])
                p1 = dict(qs["p1"])
                p0["source_op"] = oi
                p1["source_op"] = oi
                p0["source_index"] = p0.get("index", 0)
                p1["source_index"] = p1.get("index", 0)
                p0["index"] = offset + p0.get("source_index", 0)
                p1["index"] = offset + p1.get("source_index", 0)
                qs["p0"], qs["p1"] = p0, p1
                combined_segments.append(qs)
        if combined_points:
            self._combined = True
            self.path = {"points": combined_points, "segments": combined_segments,
                         "origin": self.origin, "data": self.path.get("data", {})}
            self.points = combined_points
            self.segments = combined_segments
            if self.playback_bar is not None:
                self.playback_bar.slider.setMaximum(max(0, len(self.points) - 1))
            self.set_point(0)

    def _select_source_context(self, point_index: int) -> None:
        if not self._combined or not self.points:
            return
        idx = max(0, min(len(self.points) - 1, int(point_index)))
        oi = int(self.points[idx].get("source_op", 0))
        if 0 <= oi < len(self._scope_contexts):
            ctx = self._scope_contexts[oi]
            self._current_source_op = oi
            self.operation = ctx["operation"]
            self.setup = ctx["setup"]
            self.tool = ctx["tool"]
            self.part_shape = ctx["part_shape"]
            self.stock_shape = ctx["stock_shape"]
            self.family = ctx["family"]
            self.holder = simcol.ensure_holder(self.tool, None, ask=False)

    def set_point(self, index: int) -> None:
        if not self.points:
            return
        idx = max(0, min(len(self.points) - 1, int(index)))
        if self._combined:
            self._select_source_context(idx)
            p = self.points[idx]
            src_move = int(p.get("move", 0))
            self._update_position(tuple(p["global"]), (float(p["x"]), float(p["y"]), float(p["z"])),
                                  idx, src_move)
            # info bar com ponto combinado
            if self.info_bar is not None:
                info = simpath.move_info(self.operation, src_move, idx, max(1, len(self.points)))
                self.info_bar.set_info(info, (float(p["x"]), float(p["y"]), float(p["z"])), self.last_collision)
            self._update_material(idx)
            self._refresh_material_scene()
            self._update_playback()
        else:
            super().set_point(idx)
            self._update_material(idx)
            self._refresh_material_scene()

    def pick_at_screen(self, sx: float, sy: float) -> bool:
        if self._combined:
            target = (float(sx), float(sy))
            hit = simpath.nearest_path_point(self.path, self.project, target, max_px=8.0)
            if hit is None:
                self._pick_part(target)
                return False
            seg = hit["segment"]
            world = tuple(float(v) for v in hit["point"])
            wcs = tuple(float(v) for v in hit["wcs"])
            pt_index = int(seg["p1"].get("index", 0)) if float(hit["t"]) >= 0.5 else int(seg["p0"].get("index", 0))
            self._select_source_context(pt_index)
            self._update_position(world, wcs, pt_index, int(seg.get("move", 0)))
            self._update_playback()
            return True
        return super().pick_at_screen(sx, sy)

    # --------------------------------------------------------- V4 colisões
    def scan_path_collisions(self, *, with_progress: bool = False) -> list[dict[str, Any]]:
        from . import pathcheck

        cancelled = [False]
        dlg = None
        progress_cb = None
        if with_progress and self.panel is not None:
            parent = self._parent()
            dlg = QtWidgets.QProgressDialog("Verificando colisões no percurso…", "Cancelar",
                                            0, 100, parent)
            dlg.setWindowTitle("FCam — Verificando percurso")
            dlg.setWindowModality(QtCore.Qt.NonModal)
            dlg.setMinimumDuration(120)
            dlg.setAutoClose(False)
            dlg.setAutoReset(False)
            dlg.setValue(0)
            try:
                dlg.canceled.connect(lambda: cancelled.__setitem__(0, True))
            except Exception:
                pass

            def progress_cb(frac: float) -> None:  # type: ignore[misc]
                if cancelled[0]:
                    raise pathcheck.PathScanCancelled()
                try:
                    dlg.setValue(int(max(0.0, min(1.0, float(frac))) * 100))
                except Exception:
                    pass
                try:
                    if dlg.isVisible():
                        QtWidgets.QApplication.processEvents()
                except Exception:
                    pass
                if cancelled[0]:
                    raise pathcheck.PathScanCancelled()
        try:
            issues = pathcheck.scan_session_path(self, progress=progress_cb, min_feature_thickness=0.3)
        except pathcheck.PathScanCancelled:
            cancelled[0] = True
            issues = []
        except Exception:
            issues = []
        finally:
            if dlg is not None:
                try:
                    dlg.close()
                    dlg.deleteLater()
                except Exception:
                    pass
        # deduplica ocorrências consecutivas do mesmo tipo
        clean: list[dict[str, Any]] = []
        last_kind = None
        for item in issues:
            kind = str(item.get("kind", ""))
            if kind == last_kind and clean and abs(int(item.get("point_index", 0)) - int(clean[-1].get("point_index", -999))) <= 3:
                continue
            clean.append(item)
            last_kind = kind
        self._v4_issues = clean
        self.issues = self._v4_issues
        if self.panel is not None:
            self.panel.issues_list.clear()
            for item in clean:
                self.panel.issues_list.addItem(f"P{int(item.get('point_index', 0)) + 1} · {item.get('label', 'Colisão')}")
            if cancelled[0]:
                self.panel.issues_list.setToolTip("Verificação cancelada pelo usuário.")
            else:
                self.panel.issues_list.setToolTip(
                    "Clique numa ocorrência para levar a ferramenta ao ponto." if clean else "Nenhuma colisão no percurso."
                )
        return clean

    def goto_issue(self, row: int) -> bool:
        if row < 0 or row >= len(self._v4_issues):
            return False
        item = self._v4_issues[row]
        self.set_point(int(item.get("point_index", 0)))
        return True

    def _on_issue_clicked(self, row: int) -> None:
        self.goto_issue(int(row))

    def _build_scene(self) -> None:
        # O V2 pode ser instanciado antes do painel; a cena base é a mesma do V1.
        super()._build_scene()
        if self._is_wire() and self.scene is not None and self.scene.available():
            self._refresh_wire_scene()

    def close(self) -> None:
        self.pause()
        for w in (self.panel, self.playback_bar):
            if w is not None:
                try:
                    w.hide()
                    w.setParent(None)
                    w.deleteLater()
                except Exception:
                    pass
        self.panel = None
        self.playback_bar = None
        self._restore_document_models()
        super().close()


def simulate_3d(operation: Any, **kwargs: Any) -> Simulation3DSession:
    global _ACTIVE_SIM
    if _ACTIVE_SIM is not None and not getattr(_ACTIVE_SIM, "closed", True):
        try:
            _ACTIVE_SIM.close()
        except Exception:
            pass
    # Fecha também uma sessão de Verificar posição aberta (suas dicas amarelas
    # ficariam sobre o painel de simulação).
    try:
        from . import verify as _v
        vs = getattr(_v, "_ACTIVE_SESSION", None)
        if vs is not None and not getattr(vs, "closed", True):
            vs.close()
    except Exception:
        pass
    session = Simulation3DSession(operation, **kwargs)
    _ACTIVE_SIM = session
    return session


_ACTIVE_SIM: Any = None


def active_simulation() -> Any:
    return _ACTIVE_SIM
