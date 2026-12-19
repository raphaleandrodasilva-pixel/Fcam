"""Editor de uma ferramenta do documento (duplo clique em Ferramentas).

Segue o gerenciador de ferramentas (tema claro, prévia 2D e validação), mas
edita diretamente o objeto FcamTool da árvore do trabalho CAM.
"""

from __future__ import annotations

import copy
from typing import Any

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:  # pragma: no cover
    from PySide2 import QtCore, QtGui, QtWidgets  # type: ignore

from . import document as camdoc
from . import models
from . import user_defaults
from .icons import icon_path
from .preview import ToolPreview
from .theme import app_style, apply_app_palette, style_all_combos, style_combo
from . import ui_messages as _uimsg  # noqa: E402

CUTTING_COLUMNS = ["Material", "RPM", "Avanço/dente", "Prof.", "Passo", "Refrigeração"]
CUTTING_WIDTHS = {1: 64, 2: 92, 3: 68, 4: 68}


class ToolEditorDialog(QtWidgets.QDialog):
    """Edita nome, geometria, suporte e dados de corte de um FcamTool."""

    def __init__(self, tool_obj: Any, parent: QtWidgets.QWidget | None = None,
                 freecad_gui: Any | None = None):
        super().__init__(parent)
        self._tool_obj = tool_obj
        self._gui = freecad_gui
        self._loading = True
        self._geo_widgets: dict[str, Any] = {}
        self._geo_rows: dict[str, tuple[QtWidgets.QLabel, QtWidgets.QWidget]] = {}
        self._data: dict[str, Any] = tool_obj.Proxy.get_tool_data(tool_obj)

        self.setWindowTitle("FCam — Editar ferramenta")
        self.setWindowIcon(QtGui.QIcon(icon_path("fcam_tool")))
        self.setStyleSheet(app_style())
        apply_app_palette(self)
        self.resize(1000, 720)
        self.setMinimumSize(920, 660)

        self._build_ui()
        style_all_combos(self)
        self._load_data(self._data)
        self._loading = False
        self._on_changed()
        self._attach_user_defaults()

    def _attach_user_defaults(self) -> None:
        """Botão ⋮: salva o padrão do usuário por tipo (o mesmo do gerenciador de
        ferramentas, aplicado ao criar ferramentas novas)."""
        def scope() -> str:
            return "tool/" + str(self.type_combo.currentData() or "flat_end_mill")
        try:
            for key, widget in self._geo_widgets.items():
                user_defaults.register(self, [(key, widget)], scope)
            names = ["holder_name_edit", "holder_diameter_spin", "holder_length_spin", "gauge_length_spin"]
            names += [n for n in user_defaults.input_attribute_names(self) if n.startswith("lathe_")]
            user_defaults.register_attributes(self, names, scope)
            user_defaults.install_buttons(self, self.tabs)
        except Exception:
            pass

    # ================================================================== UI
    def _form(self) -> QtWidgets.QFormLayout:
        form = QtWidgets.QFormLayout()
        form.setContentsMargins(12, 12, 12, 12)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)
        form.setLabelAlignment(QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter)
        form.setFieldGrowthPolicy(QtWidgets.QFormLayout.AllNonFixedFieldsGrow)
        return form

    def _spin(self, minimum: float, maximum: float, decimals: int = 2, step: float = 0.1) -> QtWidgets.QDoubleSpinBox:
        spin = QtWidgets.QDoubleSpinBox()
        spin.setRange(float(minimum), float(maximum))
        spin.setDecimals(decimals)
        spin.setSingleStep(float(step))
        spin.setKeyboardTracking(False)
        spin.valueChanged.connect(self._on_changed)
        return spin

    def _build_ui(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(12)

        header = QtWidgets.QHBoxLayout()
        titles = QtWidgets.QVBoxLayout()
        titles.setSpacing(1)
        title = QtWidgets.QLabel("Editar ferramenta")
        title.setObjectName("Title")
        subtitle = QtWidgets.QLabel("Alterações valem para esta ferramenta dentro do documento; a biblioteca não é modificada.")
        subtitle.setObjectName("Subtitle")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        header.addLayout(titles)
        header.addStretch(1)
        root.addLayout(header)

        body = QtWidgets.QHBoxLayout()
        body.setSpacing(12)
        root.addLayout(body, 1)

        self.tabs = QtWidgets.QTabWidget()
        self.tabs.setDocumentMode(True)
        self._build_general_tab()
        self._build_geometry_tab()
        self._build_holder_tab()
        self._build_cutting_tab()
        self._build_lathe_tab()
        body.addWidget(self.tabs, 1)

        right = QtWidgets.QWidget()
        right.setFixedWidth(330)
        right_layout = QtWidgets.QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(8)
        self.name_header = QtWidgets.QLabel("—")
        self.name_header.setObjectName("ToolHeader")
        self.name_header.setWordWrap(True)
        right_layout.addWidget(self.name_header)
        self.type_header = QtWidgets.QLabel("")
        self.type_header.setObjectName("ToolSubheader")
        right_layout.addWidget(self.type_header)
        self.preview = ToolPreview()
        right_layout.addWidget(self.preview)
        self.summary_label = QtWidgets.QLabel("")
        self.summary_label.setWordWrap(True)
        self.summary_label.setStyleSheet(
            "background-color:#FFFFFF; border:1px solid #D3DCE6; border-radius:8px; padding:10px; color:#26384B;"
        )
        self.summary_label.setAlignment(QtCore.Qt.AlignTop | QtCore.Qt.AlignLeft)
        right_layout.addWidget(self.summary_label, 1)
        self.warning_label = QtWidgets.QLabel("")
        self.warning_label.setObjectName("StatusWarn")
        self.warning_label.setWordWrap(True)
        right_layout.addWidget(self.warning_label)
        body.addWidget(right)

        footer = QtWidgets.QHBoxLayout()
        self.status_label = QtWidgets.QLabel("")
        self.status_label.setObjectName("StatusInfo")
        self.status_label.setWordWrap(True)
        footer.addWidget(self.status_label, 1)
        self.save_btn = QtWidgets.QPushButton("Salvar alterações")
        self.save_btn.setObjectName("Primary")
        self.save_btn.setIcon(QtGui.QIcon(icon_path("status_ok")))
        self.save_btn.clicked.connect(self._on_accept)
        footer.addWidget(self.save_btn)
        cancel_btn = QtWidgets.QPushButton("Cancelar")
        cancel_btn.clicked.connect(self.reject)
        footer.addWidget(cancel_btn)
        root.addLayout(footer)

    def _build_general_tab(self) -> None:
        page = QtWidgets.QWidget()
        form = self._form()
        self.name_edit = QtWidgets.QLineEdit()
        self.name_edit.textEdited.connect(self._on_text)
        form.addRow("Nome", self.name_edit)
        self.number_spin = QtWidgets.QSpinBox()
        self.number_spin.setRange(1, models.MAX_TOOL_NUMBER)
        self.number_spin.setKeyboardTracking(False)
        self.number_spin.valueChanged.connect(self._on_changed)
        form.addRow("Número (T)", self.number_spin)
        self.type_combo = QtWidgets.QComboBox()
        for key, spec in models.TOOL_TYPES.items():
            self.type_combo.addItem(spec["label"], key)
        self.type_combo.currentIndexChanged.connect(self._on_type_changed)
        form.addRow("Tipo", self.type_combo)
        self.vendor_edit = QtWidgets.QLineEdit()
        self.vendor_edit.textEdited.connect(self._on_text)
        form.addRow("Fornecedor", self.vendor_edit)
        self.code_edit = QtWidgets.QLineEdit()
        self.code_edit.textEdited.connect(self._on_text)
        form.addRow("Código", self.code_edit)
        self.description_edit = QtWidgets.QPlainTextEdit()
        self.description_edit.setFixedHeight(48)
        self.description_edit.setTabChangesFocus(True)
        self.description_edit.textChanged.connect(self._on_text)
        form.addRow("Descrição", self.description_edit)
        self.favorite_check = QtWidgets.QCheckBox("Favorita")
        self.favorite_check.toggled.connect(self._on_changed)
        form.addRow("", self.favorite_check)
        self.notes_edit = QtWidgets.QPlainTextEdit()
        self.notes_edit.setFixedHeight(48)
        self.notes_edit.setTabChangesFocus(True)
        self.notes_edit.textChanged.connect(self._on_text)
        form.addRow("Notas", self.notes_edit)
        page.setLayout(form)
        self.tabs.addTab(page, "Geral")

    def _build_geometry_tab(self) -> None:
        page = QtWidgets.QWidget()
        form = self._form()
        definitions = [
            ("diameter", "Diâmetro (mm)", 0.01, 500.0, 2, 0.5),
            ("corner_radius", "Raio de canto (mm)", 0.0, 250.0, 2, 0.25),
            ("flute_length", "Comprimento de corte (mm)", 0.0, 1500.0, 2, 1.0),
            ("overall_length", "Comprimento total (mm)", 0.01, 1500.0, 2, 1.0),
            ("shank_diameter", "Diâmetro da haste (mm)", 0.01, 500.0, 2, 0.5),
            ("tip_angle", "Ângulo da ponta (°)", 10.0, 180.0, 1, 1.0),
            ("neck_diameter", "Diâmetro do pescoço (mm)", 0.0, 250.0, 2, 0.25),
            ("neck_length", "Comprimento do pescoço (mm)", 0.0, 1000.0, 2, 0.5),
            ("pitch", "Passo da rosca (mm)", 0.01, 20.0, 3, 0.05),
        ]
        for key, label, lo, hi, dec, step in definitions:
            widget = self._spin(lo, hi, dec, step)
            lbl = QtWidgets.QLabel(label)
            form.addRow(lbl, widget)
            self._geo_widgets[key] = widget
            self._geo_rows[key] = (lbl, widget)
        self.flutes_widget = QtWidgets.QSpinBox()
        self.flutes_widget.setRange(1, 12)
        self.flutes_widget.setKeyboardTracking(False)
        self.flutes_widget.valueChanged.connect(self._on_changed)
        lbl = QtWidgets.QLabel("Número de canais")
        form.addRow(lbl, self.flutes_widget)
        self._geo_widgets["flutes"] = self.flutes_widget
        self._geo_rows["flutes"] = (lbl, self.flutes_widget)
        self.geometry_hint = QtWidgets.QLabel("")
        self.geometry_hint.setObjectName("Muted")
        self.geometry_hint.setWordWrap(True)
        form.addRow(self.geometry_hint)
        page.setLayout(form)
        self.tabs.addTab(page, "Geometria")

    def _build_holder_tab(self) -> None:
        page = QtWidgets.QWidget()
        form = self._form()
        self.holder_name_edit = QtWidgets.QLineEdit()
        self.holder_name_edit.textEdited.connect(self._on_text)
        form.addRow("Suporte", self.holder_name_edit)
        self.holder_diameter_spin = self._spin(0.0, 2000.0, 2, 1.0)
        form.addRow("Diâmetro (mm)", self.holder_diameter_spin)
        self.holder_length_spin = self._spin(0.0, 2000.0, 2, 1.0)
        form.addRow("Comprimento (mm)", self.holder_length_spin)
        self.gauge_length_spin = self._spin(0.0, 2000.0, 2, 1.0)
        form.addRow("Projeção da ferramenta (mm)", self.gauge_length_spin)
        hint = QtWidgets.QLabel("A projeção é a distância da face do suporte até a ponta da ferramenta; usada na prévia e na futura checagem de colisão.")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        form.addRow(hint)
        page.setLayout(form)
        self.tabs.addTab(page, "Suporte")

    def _build_cutting_tab(self) -> None:
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        self.cutting_table = QtWidgets.QTableWidget(0, len(CUTTING_COLUMNS))
        self.cutting_table.setHorizontalHeaderLabels(CUTTING_COLUMNS)
        self.cutting_table.verticalHeader().setVisible(False)
        self.cutting_table.verticalHeader().setDefaultSectionSize(30)
        self.cutting_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.cutting_table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.cutting_table.setAlternatingRowColors(True)
        self.cutting_table.setShowGrid(False)
        self.cutting_table.setMinimumHeight(170)
        header = self.cutting_table.horizontalHeader()
        header.setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        for col, width in CUTTING_WIDTHS.items():
            header.setSectionResizeMode(col, QtWidgets.QHeaderView.Interactive)
            self.cutting_table.setColumnWidth(col, width)
        header.setSectionResizeMode(len(CUTTING_COLUMNS) - 1, QtWidgets.QHeaderView.Stretch)
        self.cutting_table.itemChanged.connect(self._on_text)
        layout.addWidget(self.cutting_table, 1)
        buttons = QtWidgets.QHBoxLayout()
        add_btn = QtWidgets.QPushButton("+ Material")
        add_btn.setIcon(QtGui.QIcon(icon_path("tools_new")))
        add_btn.clicked.connect(self._on_add_row)
        buttons.addWidget(add_btn)
        self.remove_btn = QtWidgets.QPushButton("Remover")
        self.remove_btn.clicked.connect(self._on_remove_row)
        buttons.addWidget(self.remove_btn)
        self.suggest_btn = QtWidgets.QPushButton("Sugerir dados de corte…")
        self.suggest_btn.setToolTip("Calcula RPM, avanço por dente, profundidade e passo a partir do material "
                                    "(Vc e fz de catálogo; ponto de partida, confira com o fabricante).")
        self.suggest_btn.clicked.connect(self._on_suggest_row)
        buttons.addWidget(self.suggest_btn)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        hint = QtWidgets.QLabel("Avanço por rotação = RPM × canais × avanço por dente.")
        hint.setObjectName("Muted")
        layout.addWidget(hint)
        self.usage_label = QtWidgets.QLabel("")
        self.usage_label.setObjectName("Muted")
        layout.addWidget(self.usage_label)
        self._update_usage_label()
        self.tabs.addTab(page, "Dados de corte")

    def _build_lathe_tab(self) -> None:
        page = QtWidgets.QWidget()
        form = self._form()
        self.lathe_insert_combo = QtWidgets.QComboBox()
        for key, label in (("diamond_80", "Losango 80°"), ("diamond_55", "Losango 55°"),
                           ("triangle", "Triangular"), ("round", "Redondo"),
                           ("groove", "Canal/corte"), ("thread", "Rosca")):
            self.lathe_insert_combo.addItem(label, key)
        self.lathe_insert_combo.currentIndexChanged.connect(self._on_changed)
        form.addRow("Forma do inserto", self.lathe_insert_combo)
        self.lathe_lead_spin = self._spin(0.0, 180.0, 1, 1.0)
        form.addRow("Ângulo de posição (°)", self.lathe_lead_spin)
        self.lathe_hand_combo = QtWidgets.QComboBox()
        for key, label in (("right", "Direita"), ("left", "Esquerda"), ("neutral", "Neutra")):
            self.lathe_hand_combo.addItem(label, key)
        self.lathe_hand_combo.currentIndexChanged.connect(self._on_changed)
        form.addRow("Mão", self.lathe_hand_combo)
        self.lathe_orientation_spin = QtWidgets.QSpinBox()
        self.lathe_orientation_spin.setRange(1, 9)
        self.lathe_orientation_spin.setKeyboardTracking(False)
        self.lathe_orientation_spin.valueChanged.connect(self._on_changed)
        form.addRow("Orientação da ponta (1-9)", self.lathe_orientation_spin)
        self.lathe_width_spin = self._spin(0.0, 1000.0, 2, 0.5)
        form.addRow("Largura (canal/corte) (mm)", self.lathe_width_spin)
        self.lathe_min_bore_spin = self._spin(0.0, 1000.0, 2, 0.5)
        form.addRow("Diâmetro mínimo da barra (mm)", self.lathe_min_bore_spin)
        self.lathe_offset_spin = QtWidgets.QSpinBox()
        self.lathe_offset_spin.setRange(0, models.MAX_TOOL_NUMBER)
        self.lathe_offset_spin.setKeyboardTracking(False)
        self.lathe_offset_spin.valueChanged.connect(self._on_changed)
        form.addRow("Corretor (0 = mesmo T)", self.lathe_offset_spin)
        cut_title = QtWidgets.QLabel("Dados de corte do torno (primeiro material)")
        cut_title.setObjectName("Section")
        form.addRow(cut_title)
        self.lathe_speed_mode_combo = QtWidgets.QComboBox()
        for key, label in (("css", "Velocidade constante (G96)"), ("rpm", "RPM fixo (G97)")):
            self.lathe_speed_mode_combo.addItem(label, key)
        self.lathe_speed_mode_combo.currentIndexChanged.connect(self._on_changed)
        form.addRow("Modo de velocidade", self.lathe_speed_mode_combo)
        self.lathe_surface_spin = self._spin(0.0, 1000.0, 1, 5.0)
        form.addRow("Velocidade de corte (m/min)", self.lathe_surface_spin)
        self.lathe_feed_rev_spin = self._spin(0.0, 100.0, 3, 0.01)
        form.addRow("Avanço (mm/rot)", self.lathe_feed_rev_spin)
        self.lathe_max_rpm_spin = QtWidgets.QSpinBox()
        self.lathe_max_rpm_spin.setRange(0, 100000)
        self.lathe_max_rpm_spin.setKeyboardTracking(False)
        self.lathe_max_rpm_spin.valueChanged.connect(self._on_changed)
        form.addRow("RPM máximo (G50)", self.lathe_max_rpm_spin)
        self.lathe_rpm_spin = QtWidgets.QSpinBox()
        self.lathe_rpm_spin.setRange(0, 100000)
        self.lathe_rpm_spin.setKeyboardTracking(False)
        self.lathe_rpm_spin.valueChanged.connect(self._on_changed)
        form.addRow("RPM fixo (rosca/G97)", self.lathe_rpm_spin)
        self.lathe_doc_spin = self._spin(0.0, 100.0, 2, 0.25)
        form.addRow("Profundidade de corte (mm)", self.lathe_doc_spin)
        page.setLayout(form)
        self._lathe_tab_index = self.tabs.count()
        self.tabs.addTab(page, "Torno")

    @staticmethod
    def _set_combo_data(combo: QtWidgets.QComboBox, value: str) -> None:
        idx = combo.findData(value)
        combo.blockSignals(True)
        combo.setCurrentIndex(max(0, idx))
        combo.blockSignals(False)

    # ============================================================ carga
    def _load_data(self, data: dict[str, Any]) -> None:
        self.name_edit.setText(str(data.get("name", "")))
        self.number_spin.setValue(max(1, min(models.MAX_TOOL_NUMBER, int(data.get("number", 1)))))
        idx = self.type_combo.findData(data.get("type", "flat_end_mill"))
        self.type_combo.setCurrentIndex(max(0, idx))
        self.vendor_edit.setText(str(data.get("vendor", "")))
        self.code_edit.setText(str(data.get("product_code", "")))
        self.description_edit.setPlainText(str(data.get("description", "")))
        self.notes_edit.setPlainText(str(data.get("notes", "")))
        self.favorite_check.setChecked(bool(data.get("favorite", False)))
        for key in ("diameter", "corner_radius", "flute_length", "overall_length", "shank_diameter",
                    "tip_angle", "neck_diameter", "neck_length", "pitch"):
            self._geo_widgets[key].setValue(float(data.get(key, 0.0)))
        self.flutes_widget.setValue(max(1, min(12, int(data.get("flutes", 1)))))
        holder = data.get("holder") or {}
        self.holder_name_edit.setText(str(holder.get("name", "")))
        self.holder_diameter_spin.setValue(float(holder.get("diameter", 0.0)))
        self.holder_length_spin.setValue(float(holder.get("length", 0.0)))
        self.gauge_length_spin.setValue(float(holder.get("gauge_length", 0.0)))
        self.cutting_table.blockSignals(True)
        self.cutting_table.setRowCount(0)
        for row in data.get("cutting_data", []):
            self._append_row(row)
        self.cutting_table.blockSignals(False)
        self._set_combo_data(self.lathe_insert_combo, str(data.get("insert_shape", "diamond_80")))
        self.lathe_lead_spin.setValue(float(data.get("lead_angle", 90.0) or 90.0))
        self._set_combo_data(self.lathe_hand_combo, str(data.get("hand", "right")))
        self.lathe_orientation_spin.setValue(max(1, min(9, int(data.get("tip_orientation", 3) or 3))))
        self.lathe_width_spin.setValue(float(data.get("width", 0.0) or 0.0))
        self.lathe_min_bore_spin.setValue(float(data.get("min_bore_diameter", 0.0) or 0.0))
        self.lathe_offset_spin.setValue(int(data.get("offset_number", 0) or 0))
        row0 = (data.get("cutting_data") or [{}])[0]
        self._set_combo_data(self.lathe_speed_mode_combo, str(row0.get("speed_mode", "css") or "css"))
        self.lathe_surface_spin.setValue(float(row0.get("surface_speed", 180.0) or 180.0))
        self.lathe_feed_rev_spin.setValue(float(row0.get("feed_per_rev", 0.15) or 0.15))
        self.lathe_max_rpm_spin.setValue(int(row0.get("max_rpm", 2500) or 2500))
        self.lathe_rpm_spin.setValue(int(row0.get("rpm", 1200) or 1200))
        self.lathe_doc_spin.setValue(float(row0.get("depth_of_cut", 2.0) or 2.0))
        self._update_visibility()

    def _append_row(self, row_data: dict[str, Any] | None = None) -> None:
        row = self.cutting_table.rowCount()
        self.cutting_table.insertRow(row)
        data = row_data or copy.deepcopy(models.DEFAULT_CUTTING_ROW)
        material = QtWidgets.QComboBox()
        for key, label in models.MATERIALS.items():
            material.addItem(label, key)
        material.setCurrentIndex(max(0, material.findData(data.get("material", "aluminium_6061"))))
        material.currentIndexChanged.connect(self._on_changed)
        style_combo(material)
        self.cutting_table.setCellWidget(row, 0, material)
        rpm = QtWidgets.QTableWidgetItem(str(int(data.get("rpm", 0))))
        rpm.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
        self.cutting_table.setItem(row, 1, rpm)
        for col, key, decimals in ((2, "feed_per_tooth", 3), (3, "stepdown", 2), (4, "stepover", 2)):
            item = QtWidgets.QTableWidgetItem(f"{float(data.get(key, 0.0)):.{decimals}f}")
            item.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
            self.cutting_table.setItem(row, col, item)
        coolant = QtWidgets.QComboBox()
        for key, label in models.COOLANTS.items():
            coolant.addItem(label, key)
        coolant.setCurrentIndex(max(0, coolant.findData(data.get("coolant", "flood"))))
        coolant.currentIndexChanged.connect(self._on_changed)
        style_combo(coolant)
        self.cutting_table.setCellWidget(row, 5, coolant)

    # ============================================================ eventos
    def _on_text(self, *_args: Any) -> None:
        self._on_changed()

    def _on_type_changed(self, *_args: Any) -> None:
        if self._loading:
            return
        self._update_visibility()
        self._on_changed()

    def _update_visibility(self) -> None:
        if not hasattr(self, "type_combo"):
            return
        spec = models.TOOL_TYPES.get(str(self.type_combo.currentData()), models.TOOL_TYPES["flat_end_mill"])
        fields = set(spec.get("fields", []))
        for key, (label, widget) in self._geo_rows.items():
            visible = key in fields or key == "flutes"
            label.setVisible(visible)
            widget.setVisible(visible)
        is_turning = spec.get("category") == "turning"
        if hasattr(self, "tabs") and hasattr(self, "_lathe_tab_index"):
            self.tabs.setTabVisible(self._lathe_tab_index, is_turning)
        try:
            lbl, _w = self._geo_rows.get("corner_radius", (None, None))
            if lbl is not None:
                lbl.setText("Raio de ponta (mm)" if is_turning else "Raio de canto (mm)")
        except Exception:
            pass
        self._geo_widgets["corner_radius"].setEnabled(not spec.get("ball", False))
        if spec.get("ball"):
            diameter = float(self._geo_widgets["diameter"].value())
            self._geo_widgets["corner_radius"].blockSignals(True)
            self._geo_widgets["corner_radius"].setValue(diameter / 2.0)
            self._geo_widgets["corner_radius"].blockSignals(False)
        hints = {
            "flat_end_mill": "Fresa cilíndrica com fundo plano; o pescoço é opcional.",
            "ball_end_mill": "Fresa esférica: raio de canto = metade do diâmetro.",
            "bull_nose_end_mill": "Fresa de canto arredondado: raio até metade do diâmetro.",
            "chamfer_mill": "Fresa de chanfro: o ângulo é o ângulo incluído da ponta.",
            "drill": "Broca: ponta padrão de 118°.",
            "tap": "Macho: informe o passo da rosca.",
            "thread_mill": "Fresa para rosca: informe o passo e o diâmetro.",
            "lathe_external": "Ferramenta de torno externo: raio de ponta, ângulo, posição e orientação da ponta.",
            "lathe_internal": "Barra interna: informe o diâmetro mínimo do furo e o comprimento de corte.",
            "lathe_groove_tool": "Canal/corte: informe a largura do inserto.",
            "lathe_thread_tool": "Rosca do torno: passo e ângulo de ponta.",
            "lathe_center_drill": "Broca de centro para furo axial no torno.",
        }
        self.geometry_hint.setText(hints.get(str(self.type_combo.currentData()), ""))

    def _tool_for_suggestion(self) -> dict[str, Any]:
        try:
            return dict(self._collect())
        except Exception:
            try:
                return dict(self._tool_obj.Proxy.get_tool_data(self._tool_obj))
            except Exception:
                return {}

    def _update_usage_label(self) -> None:
        try:
            from .cutting_data import usage_summary
            s = usage_summary(self._tool_for_suggestion())
        except Exception:
            s = {"uses": 0}
        if not s.get("uses"):
            self.usage_label.setText("Histórico: ferramenta ainda não usada em programas gravados.")
            return
        last = s.get("last") or {}
        self.usage_label.setText(
            f"Histórico: {s['uses']} uso(s), {s['cut_minutes']:g} min de corte, {s['cut_length_m']:g} m"
            + (f" — último em {str(last.get('when', ''))[:10]}" if last else ""))

    def _on_suggest_row(self) -> None:
        dlg = CuttingSuggestionDialog(self._tool_for_suggestion(), self)
        ok = dlg.exec_() if hasattr(dlg, "exec_") else dlg.exec()
        if not ok or dlg.row is None:
            return
        self.cutting_table.blockSignals(True)
        self._append_row(dlg.row)
        self.cutting_table.blockSignals(False)
        self._on_changed()

    def _on_add_row(self) -> None:
        self.cutting_table.blockSignals(True)
        self._append_row(None)
        self.cutting_table.blockSignals(False)
        self._on_changed()

    def _on_remove_row(self) -> None:
        row = self.cutting_table.currentRow()
        if row < 0:
            row = self.cutting_table.rowCount() - 1
        if row >= 0:
            self.cutting_table.blockSignals(True)
            self.cutting_table.removeRow(row)
            self.cutting_table.blockSignals(False)
            self._on_changed()

    def _collect(self) -> dict[str, Any]:
        data = copy.deepcopy(self._data)
        data.update({
            "name": self.name_edit.text().strip(),
            "number": int(self.number_spin.value()),
            "type": str(self.type_combo.currentData()),
            "vendor": self.vendor_edit.text().strip(),
            "product_code": self.code_edit.text().strip(),
            "description": self.description_edit.toPlainText().strip(),
            "notes": self.notes_edit.toPlainText().strip(),
            "favorite": bool(self.favorite_check.isChecked()),
            "holder": {
                "name": self.holder_name_edit.text().strip(),
                "diameter": float(self.holder_diameter_spin.value()),
                "length": float(self.holder_length_spin.value()),
                "gauge_length": float(self.gauge_length_spin.value()),
            },
            "cutting_data": [],
        })
        for key in ("diameter", "corner_radius", "flute_length", "overall_length", "shank_diameter",
                    "tip_angle", "neck_diameter", "neck_length", "pitch"):
            data[key] = float(self._geo_widgets[key].value())
        data["flutes"] = int(self.flutes_widget.value())
        data["insert_shape"] = str(self.lathe_insert_combo.currentData())
        data["lead_angle"] = float(self.lathe_lead_spin.value())
        data["hand"] = str(self.lathe_hand_combo.currentData())
        data["tip_orientation"] = int(self.lathe_orientation_spin.value())
        data["width"] = float(self.lathe_width_spin.value())
        data["min_bore_diameter"] = float(self.lathe_min_bore_spin.value())
        data["offset_number"] = int(self.lathe_offset_spin.value())
        rows = []
        for row in range(self.cutting_table.rowCount()):
            material = self.cutting_table.cellWidget(row, 0)
            coolant = self.cutting_table.cellWidget(row, 5)
            if material is None:
                continue

            def number(col: int, default: float = 0.0) -> float:
                item = self.cutting_table.item(row, col)
                if item is None:
                    return default
                try:
                    return float(item.text().strip().replace(",", "."))
                except ValueError:
                    return default

            rows.append({
                "material": str(material.currentData()),
                "rpm": int(round(number(1))),
                "feed_per_tooth": number(2),
                "stepdown": number(3),
                "stepover": number(4),
                "coolant": str(coolant.currentData()) if coolant is not None else "off",
            })
        # Preserva/extensão dos dados de corte do torno na primeira linha.
        if rows:
            rows[0].update({
                "surface_speed": float(self.lathe_surface_spin.value()),
                "feed_per_rev": float(self.lathe_feed_rev_spin.value()),
                "max_rpm": int(self.lathe_max_rpm_spin.value()),
                "depth_of_cut": float(self.lathe_doc_spin.value()),
                "speed_mode": str(self.lathe_speed_mode_combo.currentData()),
                "rpm": int(self.lathe_rpm_spin.value()),
            })
        data["cutting_data"] = rows
        return models.normalize_tool(data)

    def _sibling_tools(self) -> list[Any]:
        doc = self._tool_obj.Document
        job = next((o for o in getattr(self._tool_obj, "InList", []) if hasattr(o, "ActiveSetup")), None)
        if job is not None:
            return [t for t in camdoc.job_tools(job) if t is not self._tool_obj]
        return [o for o in doc.Objects if hasattr(o, "Definition") and o is not self._tool_obj]

    def _errors(self, data: dict[str, Any]) -> tuple[list[str], list[str]]:
        errors = models.validate_tool(data)
        for other in self._sibling_tools():
            if int(getattr(other, "Number", 0)) == int(data.get("number", -1)):
                errors.append(f'O número T{int(data["number"]):02d} já é usado por "{other.Label}".')
                break
        return errors, models.tool_warnings(data)

    def _on_changed(self, *_args: Any) -> None:
        if self._loading:
            return
        data = self._collect()
        errors, warnings = self._errors(data)
        self.preview.set_tool(data)
        self.name_header.setText(data.get("name") or "(sem nome)")
        self.type_header.setText(f"{models.tool_type_label(data)}  ·  T{int(data.get('number', 1)):02d}")
        rows = data.get("cutting_data", [])
        material_names = ", ".join(models.MATERIALS.get(str(r.get("material")), str(r.get("material"))) for r in rows) or "nenhum"
        flutes = int(data.get("flutes", 0))
        rpm = int((rows[0] if rows else {}).get("rpm", 0))
        fz = float((rows[0] if rows else {}).get("feed_per_tooth", 0.0))
        feed = rpm * flutes * fz * (1.0 + 0.0)
        lines = [
            f"<b>{data.get('name') or '(sem nome)'}</b>",
            f"{models.tool_type_label(data)} · Ø {float(data.get('diameter', 0.0)):.2f} mm",
            f"{flutes} canais · corte {float(data.get('flute_length', 0.0)):.1f} mm · total {float(data.get('overall_length', 0.0)):.1f} mm",
            f"Suporte: {data['holder'].get('name') or '—'} · projeção {float(data['holder'].get('gauge_length', 0.0)):.1f} mm",
            f"<b>Materiais:</b> {material_names}",
            f"<b>Avanço (1º material):</b> {feed:.0f} mm/min" if feed > 0 else "<b>Avanço:</b> —",
        ]
        self.summary_label.setText("<br>".join(lines))
        if errors:
            self.warning_label.setObjectName("StatusError")
            self.warning_label.setText("Erro: " + errors[0] + (f" (+{len(errors) - 1})" if len(errors) > 1 else ""))
            self.warning_label.setToolTip("\n".join(errors))
        elif warnings:
            self.warning_label.setObjectName("StatusWarn")
            self.warning_label.setText("Aviso: " + warnings[0])
            self.warning_label.setToolTip("\n".join(warnings))
        else:
            self.warning_label.setText("")
        self.warning_label.style().unpolish(self.warning_label)
        self.warning_label.style().polish(self.warning_label)
        self.warning_label.setVisible(bool(errors or warnings))
        self.status_label.setObjectName("StatusInfo" if not errors else "StatusError")
        self.status_label.setText("Pronto para salvar." if not errors else "Corrija os campos indicados antes de salvar.")
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)

    # ============================================================ salvar
    def _on_accept(self) -> None:
        data = self._collect()
        errors, _ = self._errors(data)
        name = str(data.get("name", "")).strip()
        if not name:
            errors.insert(0, "O nome da ferramenta é obrigatório.")
        if errors:
            _uimsg.warning(
                self, "Não foi possível salvar a ferramenta",
                "Corrija os pontos abaixo:\n\n" + "\n".join(f"• {msg}" for msg in errors),
            )
            return
        try:
            old_label = self._tool_obj.Label
            self._tool_obj.Proxy.apply_tool_data(self._tool_obj, data)
            if name != old_label:
                self._tool_obj.Label = camdoc._unique_plain_label(self._tool_obj.Document, name)
            self._tool_obj.SourceLibrary = "Documento"
            doc = self._tool_obj.Document
            job = next((o for o in getattr(self._tool_obj, "InList", []) if hasattr(o, "ActiveSetup")), None)
            if job is not None:
                for operation in camdoc.job_operations(job):
                    if getattr(operation, "Tool", None) is self._tool_obj and operation.Status == "Gerada":
                        operation.Status = "Desatualizada"
                        operation.StatusMessage = "Ferramenta alterada; gere a trajetória novamente."
            doc.recompute()
            if self._gui is not None and getattr(self._tool_obj, "ViewObject", None) is not None:
                self._tool_obj.ViewObject.update()
        except Exception as exc:
            _uimsg.warning(self, "Não foi possível salvar a ferramenta", str(exc))
            return
        self.accept()


def edit_tool(tool_obj: Any) -> bool:
    """Abre o editor para uma ferramenta do documento (duplo clique na árvore)."""
    import FreeCADGui as Gui  # type: ignore

    dialog = ToolEditorDialog(tool_obj, parent=None, freecad_gui=Gui)
    dialog.exec_()
    return True


class CuttingSuggestionDialog(QtWidgets.QDialog):
    """Escolhe material/tipo de passe e mostra a recomendação antes de inserir a linha."""

    def __init__(self, tool: dict[str, Any], parent: Any = None):
        super().__init__(parent)
        from . import cutting_data as cd
        self._cd = cd
        self._tool = tool
        self.row: dict[str, Any] | None = None
        self.setWindowTitle("Sugerir dados de corte")
        form = QtWidgets.QFormLayout(self)
        self.material_combo = QtWidgets.QComboBox()
        for key, mat in cd.WORK_MATERIALS.items():
            self.material_combo.addItem(f"{mat['label']} ({mat['iso']})", key)
        self.pass_combo = QtWidgets.QComboBox()
        for key, pt in cd.PASS_TYPES.items():
            self.pass_combo.addItem(pt["label"], key)
        self.tool_mat_combo = QtWidgets.QComboBox()
        for key, (label, _f) in cd.TOOL_MATERIALS.items():
            self.tool_mat_combo.addItem(label, key)
        self.max_rpm_spin = QtWidgets.QSpinBox()
        self.max_rpm_spin.setRange(0, 100000)
        self.max_rpm_spin.setSuffix(" rpm")
        self.max_rpm_spin.setSpecialValueText("sem limite")
        form.addRow("Material da peça", self.material_combo)
        form.addRow("Tipo de passe", self.pass_combo)
        form.addRow("Material da ferramenta", self.tool_mat_combo)
        form.addRow("Rotação máx. da máquina", self.max_rpm_spin)
        self.result_label = QtWidgets.QLabel("")
        self.result_label.setWordWrap(True)
        self.result_label.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        form.addRow(self.result_label)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.button(QtWidgets.QDialogButtonBox.Ok).setText("Inserir linha")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        for w in (self.material_combo, self.pass_combo, self.tool_mat_combo):
            w.currentIndexChanged.connect(self._update)
        self.max_rpm_spin.valueChanged.connect(self._update)
        self._update()

    def _args(self) -> dict[str, Any]:
        return {"tool_material": self.tool_mat_combo.currentData(), "max_rpm": float(self.max_rpm_spin.value())}

    def _update(self, *_a: Any) -> None:
        try:
            r = self._cd.recommend(self._tool, self.material_combo.currentData(), self.pass_combo.currentData(),
                                   **self._args())
        except Exception as exc:
            self.result_label.setText(f"Não foi possível calcular: {exc}")
            return
        text = (f"Vc {r['vc']:g} m/min · {r['rpm']} rpm · fz {r['fz']:g} mm · avanço {r['feed']:g} mm/min\n"
                f"ap {r['ap']:g} mm · ae {r['ae']:g} mm · origem: {r['source']}")
        if r["notes"]:
            text += "\n" + "\n".join(r["notes"])
        self.result_label.setText(text)

    def _accept(self) -> None:
        try:
            self.row = self._cd.cutting_row(self._tool, self.material_combo.currentData(),
                                            self.pass_combo.currentData(), **self._args())
        except Exception as exc:
            self.result_label.setText(f"Não foi possível calcular: {exc}")
            return
        self.accept()
