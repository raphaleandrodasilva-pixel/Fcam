"""Montagem do painel e abas Ferramenta, Geometria e Alturas."""

from __future__ import annotations

from .common import (  # noqa: F401
    COOLANTS,
    EXTRA_GEOMETRY_GROUPS,
    HeightsDiagram,
    MACHINING_EXTRA_KEYS,
    QtCore,
    QtGui,
    QtWidgets,
    ToolPreview,
    icon_path,
    op,
    operations,
)


class BasicTabsMixin:
    """Montagem do painel e abas Ferramenta, Geometria e Alturas."""

    # ================================================================== UI
    def _form(self, margins: tuple[int, int, int, int] = (12, 12, 12, 12)) -> QtWidgets.QFormLayout:
        form = QtWidgets.QFormLayout()
        form.setContentsMargins(*margins)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)
        form.setLabelAlignment(QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter)
        form.setFieldGrowthPolicy(QtWidgets.QFormLayout.AllNonFixedFieldsGrow)
        return form

    def _spin(self, minimum: float, maximum: float, decimals: int = 2, step: float = 1.0,
              suffix: str = "") -> QtWidgets.QDoubleSpinBox:
        spin = QtWidgets.QDoubleSpinBox()
        spin.setRange(float(minimum), float(maximum))
        spin.setDecimals(decimals)
        spin.setSingleStep(float(step))
        spin.setKeyboardTracking(False)
        if suffix:
            spin.setSuffix(suffix)
        spin.valueChanged.connect(self._on_changed)
        return spin

    def _int_spin(self, minimum: int, maximum: int, step: int = 1, suffix: str = "") -> QtWidgets.QSpinBox:
        spin = QtWidgets.QSpinBox()
        spin.setRange(int(minimum), int(maximum))
        spin.setSingleStep(int(step))
        spin.setKeyboardTracking(False)
        if suffix:
            spin.setSuffix(suffix)
        spin.valueChanged.connect(self._on_changed)
        return spin

    def _combo(self, labels: dict[str, str]) -> QtWidgets.QComboBox:
        combo = QtWidgets.QComboBox()
        for key, label in labels.items():
            combo.addItem(label, key)
        combo.currentIndexChanged.connect(self._on_changed)
        return combo

    def _build_ui(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(12)

        # Cabeçalho
        header = QtWidgets.QHBoxLayout()
        titles = QtWidgets.QVBoxLayout()
        titles.setSpacing(1)
        self.title_label = QtWidgets.QLabel("Nova operação" if self._op is None else "Editar operação")
        self.title_label.setObjectName("Title")
        self.subtitle_label = QtWidgets.QLabel(
            "Ferramenta, geometria, alturas, passes e ligações (entrada, saída e rampa) no mesmo painel."
        )
        self.subtitle_label.setObjectName("Subtitle")
        titles.addWidget(self.title_label)
        titles.addWidget(self.subtitle_label)
        header.addLayout(titles)
        header.addStretch(1)
        root.addLayout(header)

        # Identificação: nome, tipo, setup e ferramenta
        ident = QtWidgets.QGridLayout()
        ident.setHorizontalSpacing(8)
        ident.setVerticalSpacing(6)
        ident.addWidget(QtWidgets.QLabel("Nome"), 0, 0)
        self.name_edit = QtWidgets.QLineEdit()
        self.name_edit.textChanged.connect(self._on_name_changed)
        ident.addWidget(self.name_edit, 0, 1, 1, 5)
        # Estratégia vem do botão/menu escolhido e o setup é o ativo do trabalho:
        # os seletores de Tipo/Setup ficam apenas como estado interno, sem aparecer.
        self.kind_label = QtWidgets.QLabel("Tipo")
        self.kind_combo = QtWidgets.QComboBox()
        for key in self._kind_options:
            self.kind_combo.addItem(operations.op_type_label(key), key)
        self.kind_combo.currentIndexChanged.connect(self._on_kind_changed)
        self.setup_label = QtWidgets.QLabel("Setup")
        self.setup_combo = QtWidgets.QComboBox()
        self.setup_combo.currentIndexChanged.connect(self._on_setup_changed)
        for _w in (self.kind_label, self.kind_combo, self.setup_label, self.setup_combo):
            _w.setParent(self)
            _w.hide()
        ident.setColumnStretch(1, 2)

        ident.addWidget(QtWidgets.QLabel("Ferramenta"), 1, 0)
        self.tool_combo = QtWidgets.QComboBox()
        self.tool_combo.currentIndexChanged.connect(self._on_tool_changed)
        ident.addWidget(self.tool_combo, 1, 1, 1, 4)
        self.tool_manager_btn = QtWidgets.QPushButton("Inserir ferramenta…")
        self.tool_manager_btn.setIcon(QtGui.QIcon(icon_path("fcam_tool_manager")))
        self.tool_manager_btn.setToolTip("Abrir o gerenciador de ferramentas e inserir a ferramenta escolhida no documento")
        self.tool_manager_btn.clicked.connect(self._open_tool_manager)
        ident.addWidget(self.tool_manager_btn, 1, 5)
        root.addLayout(ident)

        # Corpo: abas + prévia/resumo
        body = QtWidgets.QHBoxLayout()
        body.setSpacing(12)
        root.addLayout(body, 1)

        self.tabs = QtWidgets.QTabWidget()
        self.tabs.setDocumentMode(True)
        self._build_tool_tab()
        self._build_geometry_tab()
        self._build_heights_tab()
        self._build_passes_tab()
        self._build_linking_tab()
        self._wrap_tabs_in_scroll()
        body.addWidget(self.tabs, 1)

        right = QtWidgets.QWidget()
        right.setFixedWidth(330)
        right_layout = QtWidgets.QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(8)
        self.preview = ToolPreview()
        # Ilustração animada do parâmetro em foco (estilo NX); na aba Ferramenta
        # volta a mostrar o desenho da ferramenta.
        from ..param_illustration import ParamIllustration
        self.illustration = ParamIllustration()
        self.side_stack = QtWidgets.QStackedWidget()
        self.side_stack.addWidget(self.preview)
        self.side_stack.addWidget(self.illustration)
        right_layout.addWidget(self.side_stack)
        self.summary_label = QtWidgets.QLabel("")
        self.summary_label.setWordWrap(True)
        self.summary_label.setTextFormat(QtCore.Qt.RichText)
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
        self._focus_attr_cache: dict[int, str] = {}
        self.tabs.currentChanged.connect(self._on_tab_changed_illustration)
        try:
            QtWidgets.QApplication.instance().focusChanged.connect(self._on_focus_illustration)
            self._focus_hooked = True
        except Exception:
            self._focus_hooked = False

        # Rodapé
        footer = QtWidgets.QHBoxLayout()
        self.status_label = QtWidgets.QLabel("")
        self.status_label.setObjectName("StatusInfo")
        self.status_label.setWordWrap(True)
        footer.addWidget(self.status_label, 1)
        self.simulate_btn = QtWidgets.QPushButton("Simular")
        self.simulate_btn.setIcon(QtGui.QIcon(icon_path("simulate")))
        self.simulate_btn.setToolTip("Simular a trajetória com a ferramenta antes de gerar o G-code")
        self.simulate_btn.clicked.connect(self._on_simulate)
        footer.addWidget(self.simulate_btn)
        self.post_btn = QtWidgets.QPushButton("Gerar G-code")
        self.post_btn.setIcon(QtGui.QIcon(icon_path("tools_export")))
        self.post_btn.setToolTip("Gerar o G-code só desta operação, com o pós-processador do setup "
                                 "(somente operação Gerada). Para o programa inteiro use o Trabalho CAM.")
        self.post_btn.clicked.connect(self._on_post_gcode)
        footer.addWidget(self.post_btn)
        self.save_btn = QtWidgets.QPushButton("Calcular trajetória")
        self.save_btn.setToolTip("Salva a operação (criando-a, se for nova) e calcula a trajetória da ferramenta.")
        self.save_btn.setObjectName("Primary")
        self.save_btn.setIcon(QtGui.QIcon(icon_path("status_ok")))
        self.save_btn.clicked.connect(self._on_accept)
        footer.addWidget(self.save_btn)
        cancel_btn = QtWidgets.QPushButton("Cancelar")
        cancel_btn.clicked.connect(self.reject)
        footer.addWidget(cancel_btn)
        root.addLayout(footer)

    def _wrap_tabs_in_scroll(self) -> None:
        """Coloca as abas sem rolagem dentro de um QScrollArea.

        Sem isso, quando o painel é mais baixo que o formulário, o Qt comprime
        as linhas e os campos/checkboxes ficam sobrepostos (aba Passes).
        """
        current = self.tabs.currentIndex()
        for i in range(self.tabs.count()):
            page = self.tabs.widget(i)
            if isinstance(page, QtWidgets.QScrollArea) or page.findChild(QtWidgets.QScrollArea) is not None:
                continue
            text = self.tabs.tabText(i)
            icon = self.tabs.tabIcon(i)
            self.tabs.removeTab(i)
            scroll = QtWidgets.QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
            scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
            scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
            scroll.setWidget(page)
            self.tabs.insertTab(i, scroll, icon, text)
        self.tabs.setCurrentIndex(max(0, current))

    # ---------------------------------------------------------------- abas
    def _build_tool_tab(self) -> None:
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        form = self._form()
        self.tool_card = QtWidgets.QLabel("")
        self.tool_card.setObjectName("Muted")
        self.tool_card.setWordWrap(True)
        form.addRow("Ferramenta", self.tool_card)

        self.material_combo = QtWidgets.QComboBox()
        self.material_combo.setToolTip("Presets de corte da ferramenta por material.")
        self.material_combo.currentIndexChanged.connect(self._on_material_preset_changed)
        form.addRow("Material / preset", self.material_combo)
        preset_row = QtWidgets.QHBoxLayout()
        preset_row.setSpacing(8)
        self.preset_edit = QtWidgets.QLineEdit()
        self.preset_edit.setPlaceholderText("Ex.: Alumínio — desbaste")
        self.preset_edit.textChanged.connect(self._on_changed)
        preset_row.addWidget(self.preset_edit, 1)
        self.apply_tool_btn = QtWidgets.QPushButton("Aplicar dados da ferramenta")
        self.apply_tool_btn.setIcon(QtGui.QIcon(icon_path("fcam_tool")))
        self.apply_tool_btn.setToolTip("Preencher rotação, avanço e refrigeração com os dados de corte da ferramenta")
        self.apply_tool_btn.clicked.connect(self._on_apply_tool_data)
        preset_row.addWidget(self.apply_tool_btn)
        form.addRow("Preset de corte", preset_row)

        def section(title: str) -> None:
            lbl = QtWidgets.QLabel(title)
            lbl.setStyleSheet("font-weight:700; color:#26384B; padding-top:6px;")
            form.addRow(lbl)

        # ---- Rotação (como no Fusion: RPM e Vc visíveis e ligados) ----
        section("Rotação")
        self.speed_mode_combo = QtWidgets.QComboBox()
        self.speed_mode_combo.addItem("RPM (G97)", "rpm")
        self.speed_mode_combo.addItem("Velocidade de corte (m/min)", "surface_speed")
        self.speed_mode_combo.setToolTip("Usar RPM fixo ou velocidade de corte em m/min (calcula o RPM pelo diâmetro).")
        self.speed_mode_combo.currentIndexChanged.connect(self._on_speed_mode_changed)
        form.addRow("Modo de velocidade", self.speed_mode_combo)
        self.rpm_spin = self._int_spin(0, 100000, 100, " rpm")
        self.rpm_spin.setToolTip("Rotação do eixo (n). Alterar recalcula a velocidade de corte.")
        self.rpm_spin.valueChanged.connect(self._on_rpm_changed)
        form.addRow("Rotação do eixo", self.rpm_spin)
        self.surface_speed_spin = self._spin(0.0, 10000.0, 1, 5.0, " m/min")
        self.surface_speed_spin.setToolTip("Velocidade de corte Vc em m/min; RPM = 1000·Vc/(π·Ø). Alterar recalcula a rotação.")
        self.surface_speed_spin.valueChanged.connect(self._on_surface_speed_changed)
        form.addRow("Velocidade de corte", self.surface_speed_spin)

        # ---- Avanço ----
        section("Avanço")
        # Avanço de corte em destaque e editável: digitar mm/min recalcula o fz
        # (o fz continua sendo o valor gravado; Vf = fz × canais × RPM).
        self.feed_rate_spin = QtWidgets.QDoubleSpinBox()
        self.feed_rate_spin.setRange(0.0, 100000.0)
        self.feed_rate_spin.setDecimals(0)
        self.feed_rate_spin.setSingleStep(50.0)
        self.feed_rate_spin.setKeyboardTracking(False)
        self.feed_rate_spin.setSuffix(" mm/min")
        self.feed_rate_spin.setStyleSheet("font-weight:700; color:#0B6FD6;")
        self.feed_rate_spin.setToolTip(
            "Avanço de corte Vf (mm/min) = avanço por dente × nº de canais × RPM.\n"
            "Pode digitar aqui: o avanço por dente é recalculado."
        )
        self.feed_rate_spin.valueChanged.connect(self._on_feed_rate_edited)
        form.addRow("Avanço de corte", self.feed_rate_spin)
        self.fz_spin = self._spin(0.0, 10.0, 4, 0.005, " mm/dente")
        self.fz_spin.setToolTip("Avanço por dente (fz). Alterar recalcula o avanço de corte.")
        form.addRow("Avanço por dente", self.fz_spin)
        self.feed_rate_label = QtWidgets.QLabel("—")
        self.feed_rate_label.setObjectName("Muted")
        form.addRow("", self.feed_rate_label)
        self.lead_in_feed_spin = self._spin(0.0, 100000.0, 1, 10.0, " mm/min")
        self.lead_in_feed_spin.setToolTip("Avanço das aproximações (lead-in); 0 = avanço de corte.")
        form.addRow("Avanço de entrada", self.lead_in_feed_spin)
        self.lead_out_feed_spin = self._spin(0.0, 100000.0, 1, 10.0, " mm/min")
        self.lead_out_feed_spin.setToolTip("Avanço dos afastamentos (lead-out); 0 = avanço de corte.")
        form.addRow("Avanço de saída", self.lead_out_feed_spin)
        self.transition_feed_spin = self._spin(0.0, 100000.0, 1, 10.0, " mm/min")
        self.transition_feed_spin.setToolTip("Avanço das transições (link); 0 = avanço de corte.")
        form.addRow("Avanço de transição", self.transition_feed_spin)
        self.ramp_feed_spin = self._spin(0.0, 100000.0, 1, 10.0, " mm/min")
        self.ramp_feed_spin.setToolTip("Avanço de rampa/hélice de entrada.")
        form.addRow("Avanço de rampa", self.ramp_feed_spin)
        self.plunge_feed_spin = self._spin(0.0, 100000.0, 1, 10.0, " mm/min")
        self.plunge_feed_spin.setToolTip("Avanço de mergulho vertical.")
        form.addRow("Avanço de mergulho", self.plunge_feed_spin)
        self.retract_feed_spin = self._spin(0.0, 100000.0, 1, 10.0, " mm/min")
        self.retract_feed_spin.setToolTip("Avanço de retração (0 = retração em rápido G00).")
        form.addRow("Avanço de retração", self.retract_feed_spin)
        self._link_feed_widgets = (self.lead_in_feed_spin, self.lead_out_feed_spin,
                                   self.transition_feed_spin, self.retract_feed_spin)
        self.coolant_combo = self._combo(COOLANTS)
        form.addRow("Refrigeração", self.coolant_combo)
        hint = QtWidgets.QLabel(
            "O preset vem da biblioteca de ferramentas e pode ser ajustado nesta operação. "
            "A profundidade e o passo lateral ficam na aba Passes."
        )
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        form.addRow(hint)
        self._tool_form = form
        layout.addLayout(form)
        layout.addStretch(1)
        self.tabs.addTab(page, "Ferramenta")

    def _build_geometry_tab(self) -> None:
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        form = self._form()
        self.side_combo = self._combo(op.SIDES)
        self.side_combo.setToolTip("Define se a ferramenta corta por fora, por dentro ou sobre o contorno selecionado.")
        form.addRow("Lado do contorno", self.side_combo)
        self.boundary_side_combo = self._combo(op.BOUNDARY_SIDES)
        self.boundary_side_combo.setToolTip(
            "Pocket/Contour Selection (Fusion): Dentro da área usa o interior do contorno/face como cavidade; "
            "Fora da área protege a face/contorno como ilha e usina ao redor dentro do bruto."
        )
        form.addRow("Lado da área usinada", self.boundary_side_combo)
        self.direction_combo = self._combo(op.DIRECTIONS)
        form.addRow("Sentido de corte", self.direction_combo)
        self.compensation_combo = self._combo(op.COMPENSATION_TYPES)
        form.addRow("Compensação", self.compensation_combo)
        self.boundary_mode_combo = self._combo(op.BOUNDARY_MODES)
        self.boundary_mode_combo.setToolTip(
            "Machining Boundary: usa o retângulo/cilindro do bruto ou uma geometria selecionada (faces, arestas, sketch)."
        )
        form.addRow("Fronteira de usinagem", self.boundary_mode_combo)
        self.tool_position_combo = self._combo(op.TOOL_POSITIONS)
        self.tool_position_combo.setToolTip("Posição da ferramenta em relação à fronteira: dentro, centro ou fora.")
        form.addRow("Posição da ferramenta", self.tool_position_combo)
        self.boundary_offset_spin = self._spin(-1000.0, 1000.0, 2, 0.5, " mm")
        self.boundary_offset_spin.setToolTip("Offset adicional da fronteira (positivo expande a região permitida).")
        form.addRow("Offset adicional", self.boundary_offset_spin)
        self.boundary_mode_combo.currentIndexChanged.connect(self._on_boundary_mode_changed)
        self.side_combo.setToolTip("Define se a ferramenta corta por fora, por dentro ou sobre o contorno selecionado.")
        self.direction_combo.setToolTip("Concordante (M3): externo horário, interno anti-horário; discordante inverte.")
        self.compensation_combo.setToolTip("Compensação radial: no CAM, no controle (G41/G42) ou desgaste.")
        self._geometry_form = form
        layout.addLayout(form)

        self.same_diameter_check = QtWidgets.QCheckBox("Selecionar todos os furos do mesmo diâmetro")
        self.same_diameter_check.setToolTip(
            "Select Same Diameter (Fusion): na furação, ao clicar em uma face cilíndrica, inclui todos os furos "
            "do modelo com o mesmo diâmetro."
        )
        self.same_diameter_check.toggled.connect(self._on_same_diameter_toggled)
        layout.addWidget(self.same_diameter_check)

        # O sentido/lado do contorno fica dentro da lista de contornos; não há
        # mais uma linha separada de "Seta do contorno".
        self.arrow_row_widget = None
        self.direction_arrow_btn = None

        self.diameter_filter_widget = QtWidgets.QWidget()
        filter_layout = QtWidgets.QHBoxLayout(self.diameter_filter_widget)
        filter_layout.setContentsMargins(12, 2, 12, 2)
        filter_layout.setSpacing(6)
        filter_layout.addWidget(QtWidgets.QLabel("Filtrar furos na faixa:"))
        filter_layout.addWidget(QtWidgets.QLabel("Ø mín"))
        self.diameter_min_spin = self._spin(0.0, 1000.0, 2, 0.1)
        self.diameter_min_spin.setValue(0.0)
        self.diameter_min_spin.setToolTip("Diâmetro mínimo dos furos a furar nesta operação (mm)")
        self.diameter_min_spin.valueChanged.connect(self._on_diameter_filter_changed)
        filter_layout.addWidget(self.diameter_min_spin)
        filter_layout.addWidget(QtWidgets.QLabel("mm   Ø máx"))
        self.diameter_max_spin = self._spin(0.0, 1000.0, 2, 0.1)
        self.diameter_max_spin.setValue(1000.0)
        self.diameter_max_spin.setToolTip("Diâmetro máximo dos furos a furar nesta operação (mm)")
        self.diameter_max_spin.valueChanged.connect(self._on_diameter_filter_changed)
        filter_layout.addWidget(self.diameter_max_spin)
        filter_layout.addWidget(QtWidgets.QLabel("mm"))
        filter_layout.addStretch(1)
        self.diameter_filter_widget.setToolTip(
            "Ao selecionar uma face, todos os furos (laços internos circulares) daquela face são detectados; "
            "este filtro mantém apenas os furos cujo diâmetro está na faixa."
        )
        layout.addWidget(self.diameter_filter_widget)

        self.pocket_boundary_widget = QtWidgets.QWidget()
        pb_layout = QtWidgets.QHBoxLayout(self.pocket_boundary_widget)
        pb_layout.setContentsMargins(12, 2, 12, 2)
        pb_layout.setSpacing(8)
        self.pocket_boundary_label = QtWidgets.QLabel("Fronteira do bruto: automática")
        self.pocket_boundary_label.setObjectName("Muted")
        self.pocket_boundary_label.setWordWrap(True)
        pb_layout.addWidget(self.pocket_boundary_label, 1)
        self.select_pocket_boundary_btn = QtWidgets.QPushButton("Selecionar bruto…")
        self.select_pocket_boundary_btn.setToolTip("Seleciona um contorno fechado no modelo que limita a área usinável (Cavidade e Adaptive).")
        self.select_pocket_boundary_btn.clicked.connect(self._on_select_pocket_boundary)
        pb_layout.addWidget(self.select_pocket_boundary_btn)
        self.clear_pocket_boundary_btn = QtWidgets.QPushButton("Limpar")
        self.clear_pocket_boundary_btn.setToolTip("Voltar a usar a fronteira automática do bruto.")
        self.clear_pocket_boundary_btn.clicked.connect(self._on_clear_pocket_boundary)
        pb_layout.addWidget(self.clear_pocket_boundary_btn)
        layout.addWidget(self.pocket_boundary_widget)

        # Cartão 1 — Geometrias para usinar (principal + Cut Area / Paredes / Trim).
        self.extra_geometry_widget = QtWidgets.QFrame()
        self.extra_geometry_widget.setObjectName("MachiningGeometryCard")
        self.extra_geometry_widget.setStyleSheet(
            "QFrame#MachiningGeometryCard { background-color:#FFFFFF; border:1px solid #D3DCE6; border-radius:8px; }"
        )
        extra_layout = QtWidgets.QVBoxLayout(self.extra_geometry_widget)
        extra_layout.setContentsMargins(10, 8, 10, 8)
        extra_layout.setSpacing(5)
        title_row = QtWidgets.QHBoxLayout()
        title_row.setSpacing(6)
        extra_title = QtWidgets.QLabel("GEOMETRIAS PARA USINAR")
        extra_title.setObjectName("Section")
        title_row.addWidget(extra_title)
        title_row.addStretch(1)
        self.geometry_help_btn = QtWidgets.QToolButton()
        self.geometry_help_btn.setText("?")
        self.geometry_help_btn.setFixedSize(22, 22)
        self.geometry_help_btn.setToolTip("Abrir ajuda desta operação")
        self.geometry_help_btn.setStyleSheet(
            "QToolButton { border:1px solid #C5D0DD; border-radius:11px; background:#FFFFFF; color:#0B6FD6;"
            " font-weight:700; padding:0; } QToolButton:hover { background:#F2F7FD; }"
        )
        self.geometry_help_btn.clicked.connect(self._on_geometry_help)
        title_row.addWidget(self.geometry_help_btn)
        extra_layout.addLayout(title_row)
        extra_row = QtWidgets.QHBoxLayout()
        extra_row.setSpacing(6)
        self.extra_group_combo = QtWidgets.QComboBox()
        self.extra_group_combo.addItem("Geometria principal (contorno / face)", "primary")
        for key in MACHINING_EXTRA_KEYS:
            self.extra_group_combo.addItem(EXTRA_GEOMETRY_GROUPS[key], key)
        self.extra_group_combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.extra_group_combo.setMinimumContentsLength(18)
        self.extra_group_combo.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        self.extra_group_combo.setToolTip(
            "Tipo de geometria para usinar: Geometria principal, Cut Area/Pocket Selection, "
            "Wall Geometry ou Trim Boundary/Stock Contour."
        )
        self.extra_group_combo.currentIndexChanged.connect(self._on_extra_group_changed)
        extra_row.addWidget(self.extra_group_combo, 1)
        self.extra_select_btn = QtWidgets.QPushButton("Selecionar…")
        self.extra_select_btn.setIcon(QtGui.QIcon(icon_path("mill_contour")))
        self.extra_select_btn.setToolTip("Seleciona no modelo a geometria do tipo escolhido acima (usinar).")
        self.extra_select_btn.clicked.connect(self._on_machining_select_clicked)
        extra_row.addWidget(self.extra_select_btn)
        self.extra_clear_btn = QtWidgets.QPushButton("Limpar")
        self.extra_clear_btn.setToolTip("Remover a geometria do tipo escolhido acima.")
        self.extra_clear_btn.clicked.connect(self._on_machining_clear_clicked)
        extra_row.addWidget(self.extra_clear_btn)
        extra_layout.addLayout(extra_row)
        self.extra_auto_walls_check = QtWidgets.QCheckBox("Walls automáticas (faces adjacentes à Cut Area)")
        self.extra_auto_walls_check.setChecked(True)
        self.extra_auto_walls_check.setToolTip("Detecta as faces de parede adjacentes à área de corte (Cut Area).")
        extra_layout.addWidget(self.extra_auto_walls_check)
        self.extra_geometry_list = QtWidgets.QListWidget()
        self.extra_geometry_list.setMinimumHeight(54)
        self.extra_geometry_list.setMaximumHeight(88)
        self.extra_geometry_list.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.extra_geometry_list.itemSelectionChanged.connect(self._on_geometry_item_selection_changed)
        self.extra_geometry_list.itemDoubleClicked.connect(self._on_machining_item_double_clicked)
        self.extra_geometry_list.itemClicked.connect(self._on_machining_item_clicked)
        self.extra_geometry_list.setToolTip("Clique destaca no 3D; duplo clique edita a fronteira (lado e offset adicional).")
        extra_layout.addWidget(self.extra_geometry_list)
        item_btns = QtWidgets.QHBoxLayout()
        item_btns.setSpacing(6)
        self.extra_remove_item_btn = QtWidgets.QPushButton("Remover item")
        self.extra_remove_item_btn.setToolTip("Remover o item marcado na lista de geometrias para usinar.")
        self.extra_remove_item_btn.clicked.connect(self._on_remove_machining_item)
        item_btns.addWidget(self.extra_remove_item_btn)
        self.extra_replace_item_btn = QtWidgets.QPushButton("Substituir item…")
        self.extra_replace_item_btn.setToolTip("Escolher outra geometria no modelo para substituir o item marcado.")
        self.extra_replace_item_btn.clicked.connect(self._on_replace_machining_item)
        item_btns.addWidget(self.extra_replace_item_btn)
        item_btns.addStretch(1)
        extra_layout.addLayout(item_btns)
        self.geometry_info = QtWidgets.QLabel("")
        self.geometry_info.setWordWrap(True)
        self.geometry_info.setStyleSheet("color:#33475E;")
        extra_layout.addWidget(self.geometry_info)
        layout.addWidget(self.extra_geometry_widget)
        # Compatibilidade de atributos usados por testes/outros trechos.
        self._geometry_info_frame = self.extra_geometry_widget
        self.select_contour_btn = self.extra_select_btn
        self.clear_contour_btn = self.extra_clear_btn
        self.contour_list = self.extra_geometry_list

        # Cartão 2 — Geometrias a evitar (Check / Avoid), separado da usinagem.
        self.avoid_geometry_widget = QtWidgets.QFrame()
        self.avoid_geometry_widget.setObjectName("AvoidGeometryCard")
        self.avoid_geometry_widget.setStyleSheet(
            "QFrame#AvoidGeometryCard { background-color:#FFFFFF; border:1px solid #D3DCE6; border-radius:8px; }"
        )
        avoid_layout = QtWidgets.QVBoxLayout(self.avoid_geometry_widget)
        avoid_layout.setContentsMargins(10, 8, 10, 8)
        avoid_layout.setSpacing(5)
        avoid_title = QtWidgets.QLabel("GEOMETRIAS A EVITAR (Check / Avoid)")
        avoid_title.setObjectName("Section")
        self.avoid_title_label = avoid_title
        avoid_layout.addWidget(avoid_title)
        avoid_row = QtWidgets.QHBoxLayout()
        avoid_row.setSpacing(6)
        self.avoid_select_btn = QtWidgets.QPushButton("Selecionar geometrias a evitar…")
        self.avoid_select_btn.setIcon(QtGui.QIcon(icon_path("mill_contour")))
        self.avoid_select_btn.setToolTip("Seleciona faces, corpos ou contornos que a ferramenta deve EVITAR.")
        self.avoid_select_btn.clicked.connect(self._on_avoid_select_clicked)
        avoid_row.addWidget(self.avoid_select_btn, 1)
        self.avoid_clear_btn = QtWidgets.QPushButton("Limpar")
        self.avoid_clear_btn.setToolTip("Remover todas as geometrias a evitar desta operação.")
        self.avoid_clear_btn.clicked.connect(self._on_avoid_clear_clicked)
        avoid_row.addWidget(self.avoid_clear_btn)
        avoid_layout.addLayout(avoid_row)
        self.avoid_geometry_list = QtWidgets.QListWidget()
        self.avoid_geometry_list.setMinimumHeight(54)
        self.avoid_geometry_list.setMaximumHeight(88)
        self.avoid_geometry_list.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.avoid_geometry_list.itemSelectionChanged.connect(self._on_avoid_item_selection_changed)
        self.avoid_geometry_list.itemDoubleClicked.connect(self._on_avoid_item_double_clicked)
        self.avoid_geometry_list.itemClicked.connect(self._on_avoid_item_clicked)
        self.avoid_geometry_list.setToolTip("Clique destaca no 3D; duplo clique edita a geometria (lado e offset adicional).")
        avoid_layout.addWidget(self.avoid_geometry_list)
        avoid_item_btns = QtWidgets.QHBoxLayout()
        avoid_item_btns.setSpacing(6)
        self.avoid_remove_item_btn = QtWidgets.QPushButton("Remover item")
        self.avoid_remove_item_btn.setToolTip("Remover o item marcado da lista de geometrias a evitar.")
        self.avoid_remove_item_btn.clicked.connect(self._on_remove_avoid_item)
        avoid_item_btns.addWidget(self.avoid_remove_item_btn)
        self.avoid_replace_item_btn = QtWidgets.QPushButton("Substituir item…")
        self.avoid_replace_item_btn.setToolTip("Escolher outra geometria no modelo para substituir o item marcado.")
        self.avoid_replace_item_btn.clicked.connect(self._on_replace_avoid_item)
        avoid_item_btns.addWidget(self.avoid_replace_item_btn)
        avoid_item_btns.addStretch(1)
        avoid_layout.addLayout(avoid_item_btns)
        layout.addWidget(self.avoid_geometry_widget)
        # E6: ponto de sincronismo dos 4 eixos escolhido no modelo.
        self.wire_sync_widget = QtWidgets.QWidget()
        sync_layout = QtWidgets.QHBoxLayout(self.wire_sync_widget)
        sync_layout.setContentsMargins(12, 2, 12, 2)
        sync_layout.setSpacing(6)
        self.wire_sync_label = QtWidgets.QLabel("Sincronismo 4 eixos: automático")
        self.wire_sync_label.setObjectName("Muted")
        self.wire_sync_label.setWordWrap(True)
        sync_layout.addWidget(self.wire_sync_label, 1)
        self.wire_sync_pick_btn = QtWidgets.QPushButton("Escolher ponto de sincronismo…")
        self.wire_sync_pick_btn.setToolTip(
            "Clique no ponto do modelo que deve sincronizar os perfis superior e inferior (4 eixos)."
        )
        self.wire_sync_pick_btn.clicked.connect(lambda _c=False: self._pick_wire_sync())
        sync_layout.addWidget(self.wire_sync_pick_btn)
        self.wire_sync_clear_btn = QtWidgets.QPushButton("Limpar")
        self.wire_sync_clear_btn.setToolTip("Voltar ao sincronismo automático por vértices mais próximos.")
        self.wire_sync_clear_btn.clicked.connect(lambda _c=False: self._clear_wire_sync())
        sync_layout.addWidget(self.wire_sync_clear_btn)
        layout.addWidget(self.wire_sync_widget)
        # P2: trecho do perfil do torno escolhido no modelo (início/fim + extensões).
        self.lathe_trim_widget = QtWidgets.QWidget()
        trim_layout = QtWidgets.QHBoxLayout(self.lathe_trim_widget)
        trim_layout.setContentsMargins(12, 2, 12, 2)
        trim_layout.setSpacing(6)
        self.lathe_trim_label = QtWidgets.QLabel("Trecho do perfil: perfil inteiro")
        self.lathe_trim_label.setObjectName("Muted")
        self.lathe_trim_label.setWordWrap(True)
        trim_layout.addWidget(self.lathe_trim_label, 1)
        self.lathe_trim_start_btn = QtWidgets.QPushButton("Início no modelo…")
        self.lathe_trim_start_btn.setToolTip("Clique um ponto do perfil para definir o início do trecho usinado.")
        self.lathe_trim_start_btn.clicked.connect(lambda _c=False: self._pick_profile_trim("start"))
        trim_layout.addWidget(self.lathe_trim_start_btn)
        self.lathe_trim_end_btn = QtWidgets.QPushButton("Fim no modelo…")
        self.lathe_trim_end_btn.setToolTip("Clique um ponto do perfil para definir o fim do trecho usinado.")
        self.lathe_trim_end_btn.clicked.connect(lambda _c=False: self._pick_profile_trim("end"))
        trim_layout.addWidget(self.lathe_trim_end_btn)
        self.lathe_trim_clear_btn = QtWidgets.QPushButton("Limpar trecho")
        self.lathe_trim_clear_btn.clicked.connect(self._clear_profile_trim)
        trim_layout.addWidget(self.lathe_trim_clear_btn)
        layout.addWidget(self.lathe_trim_widget)
        layout.addStretch(1)
        geom_scroll = QtWidgets.QScrollArea()
        geom_scroll.setObjectName("GeometryScroll")
        geom_scroll.setWidgetResizable(True)
        geom_scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        geom_scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        geom_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        page.setStyleSheet("background: transparent;")
        geom_scroll.setWidget(page)
        geom_outer = QtWidgets.QWidget()
        geom_outer_layout = QtWidgets.QVBoxLayout(geom_outer)
        geom_outer_layout.setContentsMargins(0, 0, 0, 0)
        geom_outer_layout.setSpacing(0)
        geom_outer_layout.addWidget(geom_scroll)
        self.tabs.addTab(geom_outer, "Geometria")

    def _build_heights_tab(self) -> None:
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        intro = QtWidgets.QLabel(
            "As alturas seguem o padrão definido no Setup. Alterar um campo nesta aba cria uma exceção "
            "somente para esta operação; “Do setup” volta a herdar o padrão do setup."
        )
        intro.setObjectName("Muted")
        intro.setWordWrap(True)
        intro.setContentsMargins(12, 10, 12, 0)
        layout.addWidget(intro)
        form = self._form((12, 8, 12, 4))
        for key in ("clearance", "retract", "feed", "top", "bottom"):
            row = QtWidgets.QHBoxLayout()
            row.setSpacing(6)
            ref_combo = QtWidgets.QComboBox()
            for ref in op.HEIGHT_REFERENCES[key]:
                ref_combo.addItem(op.REFERENCE_LABELS[ref], ref)
            ref_combo.currentIndexChanged.connect(lambda _i, k=key: self._on_height_combo_changed(k))
            offset_spin = self._spin(-100000.0, 100000.0, 2, 0.5)
            try:
                offset_spin.valueChanged.disconnect(self._on_changed)
            except Exception:
                pass
            offset_spin.valueChanged.connect(lambda _v, k=key: self._on_height_field_changed(k))
            offset_spin.setMinimumWidth(112)
            z_label = QtWidgets.QLabel("Z = — mm")
            z_label.setMinimumWidth(90)
            z_label.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
            z_label.setStyleSheet("color:#0B6FD6; font-weight:600;")
            reset_btn = QtWidgets.QToolButton()
            reset_btn.setText("Do setup")
            reset_btn.setToolTip("Voltar a seguir o padrão de alturas definido no setup")
            reset_btn.setFixedWidth(68)
            reset_btn.clicked.connect(lambda _checked=False, k=key: self._on_height_reset(k))
            row.addWidget(ref_combo, 1)
            row.addWidget(offset_spin)
            row.addWidget(z_label)
            row.addWidget(reset_btn)
            form.addRow(op.HEIGHT_LABELS[key], row)
            self._height_widgets[key] = {
                "from": ref_combo, "offset": offset_spin, "z": z_label, "reset": reset_btn,
            }
        layout.addLayout(form)
        self.heights_diagram = HeightsDiagram()
        # Gráfico retirado da aba Alturas (pouco útil); mantido oculto para o código
        # que ainda atualiza os níveis.
        self.heights_diagram.setVisible(False)
        hint = QtWidgets.QLabel(
            "Cada altura é uma referência mais um deslocamento. O plano de clearance é absoluto em Z; "
            "as demais partem do estoque ou do modelo. O padrão de cada altura é definido no Setup."
        )
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        hint.setContentsMargins(12, 0, 12, 8)
        layout.addWidget(hint)
        layout.addStretch(1)
        self.tabs.addTab(page, "Alturas")
