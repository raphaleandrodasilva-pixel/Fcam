"""Aba Ligações e blocos de ponto (entrada/saída/pré-furo)."""

from __future__ import annotations

from .common import (  # noqa: F401
    Any,
    ENTRY_DESCENTS,
    POINT_MODES,
    QtCore,
    QtGui,
    QtWidgets,
    icon_path,
    op,
    pick_point_nonmodal,
)


class LinkingTabMixin:
    """Aba Ligações e blocos de ponto (entrada/saída/pré-furo)."""

    def _build_point_block(self, which: str, title: str) -> QtWidgets.QWidget:
        is_entry = which == "entry"
        qualifier = "entrada" if is_entry else "saída"
        box = QtWidgets.QGroupBox(title)
        outer = QtWidgets.QVBoxLayout(box)
        outer.setContentsMargins(6, 8, 6, 6)
        outer.setSpacing(6)

        # Cabeçalho interno (além do título da caixa): permanece visível mesmo
        # ao rolar a aba e diferencia claramente entrada de saída.
        header = QtWidgets.QLabel(
            "PONTO DE ENTRADA DO CONTORNO" if is_entry else "PONTO DE SAÍDA DO CONTORNO"
        )
        header.setStyleSheet("font-weight: 700; color: #0B6FD6; font-size: 12px;")
        outer.addWidget(header)
        desc = QtWidgets.QLabel(
            "Onde a ferramenta começa o contorno (modo automático, X/Y/Z no WCS ou ponto clicado no modelo)."
            if is_entry else
            "Onde a ferramenta termina o contorno (modo automático, X/Y/Z no WCS ou ponto clicado no modelo)."
        )
        desc.setObjectName("Muted")
        desc.setWordWrap(True)
        outer.addWidget(desc)
        box._fcam_header = header
        box._fcam_desc = desc
        if is_entry:
            self.entry_predrill_note = QtWidgets.QLabel(
                "Pré-furação ligada: a entrada é feita no furo da pré-furação; este ponto é ignorado."
            )
            self.entry_predrill_note.setObjectName("StatusWarn")
            self.entry_predrill_note.setWordWrap(True)
            self.entry_predrill_note.setVisible(False)
            outer.addWidget(self.entry_predrill_note)

        form = self._form((4, 4, 4, 4))
        form.setVerticalSpacing(5)
        mode_combo = self._combo(POINT_MODES)
        mode_combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        mode_combo.setMinimumContentsLength(10)
        mode_combo.currentIndexChanged.connect(lambda _i, w=which: self._on_point_mode_changed(w))
        form.addRow(f"Modo do ponto de {qualifier}", mode_combo)

        # Uma coordenada por linha: cabe sempre na largura do painel sem
        # espremer os campos (a aba rola verticalmente quando necessário).
        spins: dict[str, QtWidgets.QDoubleSpinBox] = {}
        for axis in ("x", "y", "z"):
            spin = self._spin(-100000.0, 100000.0, 3, 1.0)
            spin.setToolTip(
                f"Coordenada {axis.upper()} do ponto de {qualifier} no WCS (mm)"
            )
            spins[axis] = spin
            spin.valueChanged.connect(lambda *_a: None if self._loading else self._refresh_point_markers())
            form.addRow(f"{axis.upper()} do ponto de {qualifier} (WCS)", spin)

        pick_row = QtWidgets.QHBoxLayout()
        pick_row.setSpacing(8)
        pick_btn = QtWidgets.QPushButton("Marcar no modelo…")
        pick_btn.setIcon(QtGui.QIcon(icon_path("pick_point")))
        pick_btn.setToolTip(
            f"Clique no modelo ou em qualquer lugar do 3D (fora do bloco vale o plano do topo do bruto) "
            f"para preencher X, Y e Z do ponto de {qualifier} (WCS)."
        )
        pick_btn.clicked.connect(lambda _checked=False, w=which: self._on_pick_point(w))
        pick_row.addWidget(pick_btn)
        point_label = QtWidgets.QLabel("Automático (gerado pela estratégia)")
        point_label.setObjectName("Muted")
        point_label.setWordWrap(True)
        point_label.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)
        pick_row.addWidget(point_label, 1)
        form.addRow(f"Ponto de {qualifier} no modelo", pick_row)
        descent_combo = None
        if is_entry:
            descent_combo = self._combo(ENTRY_DESCENTS)
            descent_combo.setToolTip(
                "Como a ferramenta desce no ponto de entrada (Cavidade, Adaptive, Contorno, Chanfro e Canal): "
                "mergulho reto ou rampa em zigue-zague (ângulo e comprimento da Rampa de entrada). Depois avança "
                "em linha reta até o início do corte. Ponto fora do bloco = entrada sem material. "
                "Com pré-furação ligada, a entrada é pelo pré-furo."
            )
            form.addRow("Descida no ponto de entrada", descent_combo)
        outer.addLayout(form)

        # Aliases diretos para testes e código existente.
        setattr(self, f"{which}_mode_combo", mode_combo)
        setattr(self, f"{which}_x_spin", spins["x"])
        setattr(self, f"{which}_y_spin", spins["y"])
        setattr(self, f"{which}_z_spin", spins["z"])
        setattr(self, f"{which}_pick_btn", pick_btn)
        setattr(self, f"{which}_point_label", point_label)
        setattr(self, f"{which}_header_label", header)
        if descent_combo is not None:
            setattr(self, f"{which}_descent_combo", descent_combo)
        self._point_widgets[which] = {
            "mode": mode_combo, "x": spins["x"], "y": spins["y"], "z": spins["z"],
            "pick": pick_btn, "label": point_label, "title": title, "descent": descent_combo,
        }
        self._refresh_point_widget(which)
        return box

    def _refresh_point_markers(self) -> None:
        """Marca no 3D os pontos de entrada/saída (pré-furo) que não estão em automático."""
        try:
            from .. import viewport as _vp
        except Exception:
            return
        doc = getattr(self, "_doc", None)
        if doc is None or getattr(self, "_gui", None) is None or not hasattr(self, "_point_widgets"):
            return
        try:
            ctx = self._stock_context()
            ox, oy, oz = (float(ctx.get("origin_x", 0.0)), float(ctx.get("origin_y", 0.0)),
                          float(ctx.get("origin_z", 0.0)))
            try:
                radius = float(self._get_tool_data().get("diameter", 6.0) or 6.0) / 2.0
            except Exception:
                radius = 3.0
            pts = []
            exit_block = getattr(self, "_exit_point_block", None)
            for which in ("entry", "exit"):
                w = self._point_widgets.get(which)
                if w is None or str(w["mode"].currentData() or "auto") == "auto":
                    continue
                if which == "exit" and exit_block is not None and not exit_block.isVisible():
                    continue
                pts.append(((float(w["x"].value()) + ox, float(w["y"].value()) + oy,
                             float(w["z"].value()) + oz), radius, which))
            _vp.show_point_markers(doc, pts)
        except Exception:
            pass

    def _preview_picked_point(self, which: str, res: dict[str, Any]) -> None:
        """Durante "Marcar no modelo…": a marca segue cada clique, antes de concluir."""
        try:
            from .. import viewport as _vp
            try:
                radius = float(self._get_tool_data().get("diameter", 6.0) or 6.0) / 2.0
            except Exception:
                radius = 3.0
            _vp.show_point_markers(self._doc, [((float(res["x"]), float(res["y"]), float(res["z"])),
                                                radius, which)])
        except Exception:
            pass

    def _refresh_point_widget(self, which: str) -> None:
        widgets = self._point_widgets.get(which)
        if widgets is None:
            return
        mode = str(widgets["mode"].currentData() or "auto")
        enabled = mode in ("absolute", "point")
        for axis in ("x", "y", "z"):
            widgets[axis].setEnabled(enabled)
        if widgets.get("descent") is not None:
            widgets["descent"].setEnabled(enabled)
        info = self._point_refs.get(which)
        if mode == "auto":
            widgets["label"].setText("Automático (gerado pela estratégia)")
        elif mode == "absolute":
            widgets["label"].setText("Digite X, Y e Z no WCS.")
        elif isinstance(info, dict) and info.get("ref"):
            label = info.get("label") or f"{info['ref'][0]} · {info['ref'][1]}"
            widgets["label"].setText(f"Ponto escolhido: {label}")
        else:
            widgets["label"].setText("Clique em “Marcar no modelo…”.")
        widgets["pick"].setEnabled(mode != "auto" or not info)
        self._refresh_point_markers()

    def _on_point_mode_changed(self, which: str) -> None:
        if self._loading:
            return
        widgets = self._point_widgets.get(which)
        if widgets is None:
            return
        if str(widgets["mode"].currentData()) == "auto":
            self._point_refs.pop(which, None)
        self._refresh_point_widget(which)
        self._on_changed()

    def _set_point_widgets(self, which: str, point: dict[str, Any] | None) -> None:
        widgets = self._point_widgets.get(which)
        if widgets is None:
            return
        point = point if isinstance(point, dict) else {}
        mode = str(point.get("mode") or "auto")
        if mode not in POINT_MODES:
            mode = "auto"
        self._loading = True
        try:
            self._set_combo(widgets["mode"], mode)
            if widgets.get("descent") is not None:
                self._set_combo(widgets["descent"], str(point.get("descent") or "plunge"))
            for axis in ("x", "y", "z"):
                widgets[axis].blockSignals(True)
                try:
                    widgets[axis].setValue(float(point.get(axis, 0.0) or 0.0))
                except (TypeError, ValueError):
                    widgets[axis].setValue(0.0)
                widgets[axis].blockSignals(False)
        finally:
            self._loading = False
        ref = point.get("ref")
        if mode == "point" and isinstance(ref, (list, tuple)) and len(ref) == 2:
            self._point_refs[which] = {
                "ref": [str(ref[0]), str(ref[1])],
                "label": str(point.get("label") or f"{ref[0]} · {ref[1]}"),
            }
        else:
            self._point_refs.pop(which, None)
        self._refresh_point_widget(which)

    def _apply_linking_points(self, linking: dict[str, Any]) -> None:
        for which in ("entry", "exit"):
            self._set_point_widgets(which, linking.get(which))

    def _on_pick_point(self, which: str) -> None:
        if self._gui is None or not hasattr(self._gui, "getMainWindow"):
            self._set_status("A escolha de ponto no viewport só está disponível na interface gráfica do FreeCAD.", "warn")
            return
        res = self._run_dialog_unblocked(lambda: pick_point_nonmodal(
            self._doc, self._gui, parent=None,
            title="Ponto de entrada" if which == "entry" else "Ponto de saída",
            hint="Clique no modelo ou em qualquer lugar do 3D (fora do modelo o ponto fica no plano do topo do "
                 "bruto); o ponto é convertido para o WCS. Depois conclua.",
            plane_z=self._entry_plane_z(),
            on_point_changed=lambda r, w=which: self._preview_picked_point(w, r),
        ))
        self._apply_point_pick(which, res)

    def _entry_plane_z(self) -> float:
        """Z do mundo do plano usado no clique fora do modelo (topo do bruto)."""
        try:
            ctx = self._stock_context()
            return float(ctx.get("stock_top", 0.0)) + float(ctx.get("origin_z", 0.0))
        except Exception:
            return 0.0

    def _apply_point_pick(self, which: str, res: dict[str, Any] | None) -> None:
        if res is None:
            self._refresh_point_widget(which)
            self._on_changed()
            return
        ctx = self._stock_context()
        try:
            wx = float(res.get("x", 0.0)) - float(ctx.get("origin_x", 0.0))
            wy = float(res.get("y", 0.0)) - float(ctx.get("origin_y", 0.0))
            wz = float(res.get("z", 0.0)) - float(ctx.get("origin_z", 0.0))
        except (TypeError, ValueError):
            wx = wy = wz = 0.0
        widgets = self._point_widgets.get(which)
        if widgets is None:
            return
        free_space = not (isinstance(res.get("ref"), (list, tuple)) and len(res.get("ref") or []) == 2)
        if free_space:
            # Clique fora do modelo: vira coordenada absoluta (não há referência).
            self._point_refs.pop(which, None)
        else:
            self._point_refs[which] = {
                "ref": list(res.get("ref") or [""]),
                "label": str(res.get("label") or ""),
            }
        self._loading = True
        try:
            self._set_combo(widgets["mode"], "absolute" if free_space else "point")
            for axis, value in (("x", wx), ("y", wy), ("z", wz)):
                widgets[axis].blockSignals(True)
                widgets[axis].setValue(round(float(value), 4))
                widgets[axis].blockSignals(False)
        finally:
            self._loading = False
        self._refresh_point_widget(which)
        self._set_status(
            f"{'Entrada' if which == 'entry' else 'Saída'} definida em X {wx:.3f} · Y {wy:.3f} · Z {wz:.3f} mm (WCS).",
            "info",
        )
        self._on_changed()

    def _collect_point_params(self, which: str) -> dict[str, Any]:
        widgets = self._point_widgets.get(which)
        if widgets is None:
            return {"mode": "auto", "x": 0.0, "y": 0.0, "z": 0.0}
        mode = str(widgets["mode"].currentData() or "auto")
        point: dict[str, Any] = {
            "mode": mode,
            "x": round(float(widgets["x"].value()), 4),
            "y": round(float(widgets["y"].value()), 4),
            "z": round(float(widgets["z"].value()), 4),
        }
        if widgets.get("descent") is not None and str(widgets["descent"].currentData()) == "ramp":
            point["descent"] = "ramp"  # ausente = mergulho reto (padrão)
        if mode == "point":
            info = self._point_refs.get(which)
            if isinstance(info, dict) and isinstance(info.get("ref"), (list, tuple)) and len(info["ref"]) == 2:
                point["ref"] = [str(info["ref"][0]), str(info["ref"][1])]
                if info.get("label"):
                    point["label"] = str(info["label"])
        return point

    def _build_linking_tab(self) -> None:
        # A aba fica em uma área de rolagem vertical (sem rolagem horizontal):
        # em coluna única os campos cabem na largura do painel e nunca ficam
        # espremidos/sobrepostos; se faltar altura, rola-se a aba.
        outer = QtWidgets.QWidget()
        outer_layout = QtWidgets.QVBoxLayout(outer)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        page = QtWidgets.QWidget()
        page.setStyleSheet("background: transparent;")
        layout = QtWidgets.QVBoxLayout(page)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        lead_group = QtWidgets.QGroupBox("Aproximação (lead-in)")
        lead_form = self._form((8, 8, 8, 6))
        lead_form.setVerticalSpacing(5)
        self.lead_in_combo = self._combo(op.LEAD_TYPES)
        lead_form.addRow("Tipo de aproximação", self.lead_in_combo)
        self.lead_in_size_spin = self._spin(0.0, 1000.0, 2, 0.25, " mm")
        lead_form.addRow("Raio / comprimento da aproximação", self.lead_in_size_spin)
        self.lead_in_sweep_spin = self._spin(1.0, 270.0, 1, 5.0, "°")
        self.lead_in_sweep_spin.setToolTip("Ângulo de varredura do arco de aproximação (lead-in).")
        lead_form.addRow("Ângulo de varredura (entrada)", self.lead_in_sweep_spin)
        self.lead_vertical_check = QtWidgets.QCheckBox("Lead vertical no ponto de entrada")
        self.lead_vertical_check.setToolTip("Mergulha verticalmente no início da aproximação; desligado faz o lead na altura segura.")
        self.lead_vertical_check.toggled.connect(self._on_changed)
        lead_form.addRow("", self.lead_vertical_check)
        lead_group.setLayout(lead_form)
        self._lead_in_group = lead_group
        layout.addWidget(lead_group)

        lead_out_group = QtWidgets.QGroupBox("Afastamento (lead-out)")
        lead_out_form = self._form((8, 8, 8, 6))
        lead_out_form.setVerticalSpacing(5)
        self.lead_out_combo = self._combo(op.LEAD_TYPES)
        lead_out_form.addRow("Tipo de afastamento", self.lead_out_combo)
        self.lead_out_size_spin = self._spin(0.0, 1000.0, 2, 0.25, " mm")
        lead_out_form.addRow("Raio / comprimento do afastamento", self.lead_out_size_spin)
        self.lead_out_sweep_spin = self._spin(1.0, 270.0, 1, 5.0, "°")
        self.lead_out_sweep_spin.setToolTip("Ângulo de varredura do arco de afastamento (lead-out, G02/G03).")
        lead_out_form.addRow("Ângulo de varredura (saída)", self.lead_out_sweep_spin)
        self.overlap_spin = self._spin(0.0, 1000.0, 2, 0.1, " mm")
        lead_out_form.addRow("Sobreposição", self.overlap_spin)
        self.lead_out_same_check = QtWidgets.QCheckBox("Saída igual à entrada (mesmo tipo de aproximação)")
        self.lead_out_same_check.setToolTip(
            "Quando marcada, usa na saída o mesmo tipo de aproximação escolhido na entrada. "
            "Desmarque para escolher um tipo de afastamento diferente."
        )
        self.lead_out_same_check.toggled.connect(self._on_lead_out_same_toggled)
        lead_out_form.addRow("", self.lead_out_same_check)
        self.lead_in_combo.currentIndexChanged.connect(self._on_lead_in_type_for_same)
        lead_out_group.setLayout(lead_out_form)
        self._lead_out_group = lead_out_group
        layout.addWidget(lead_out_group)

        points_group = QtWidgets.QGroupBox("Pontos de entrada e saída do contorno")
        self._points_group = points_group
        points_layout = QtWidgets.QVBoxLayout(points_group)
        points_layout.setContentsMargins(8, 8, 8, 8)
        points_layout.setSpacing(8)
        self._entry_point_block = self._build_point_block("entry", "Ponto de entrada do contorno")
        self._exit_point_block = self._build_point_block("exit", "Ponto de saída do contorno")
        points_layout.addWidget(self._entry_point_block)
        points_layout.addWidget(self._exit_point_block)
        layout.addWidget(points_group)

        ramp_group = QtWidgets.QGroupBox("Rampa de entrada")
        self._ramp_group = ramp_group
        ramp_outer = QtWidgets.QVBoxLayout(ramp_group)
        ramp_outer.setContentsMargins(8, 8, 8, 6)
        ramp_outer.setSpacing(6)
        self.ramp_header_label = QtWidgets.QLabel("RAMPA DE ENTRADA")
        self.ramp_header_label.setStyleSheet("font-weight: 700; color: #0B6FD6; font-size: 12px;")
        ramp_outer.addWidget(self.ramp_header_label)
        ramp_desc = QtWidgets.QLabel(
            "Como a ferramenta entra no material antes do corte (mergulho, rampa linear, zigue-zague ou helicoidal)."
        )
        ramp_desc.setObjectName("Muted")
        ramp_desc.setWordWrap(True)
        ramp_outer.addWidget(ramp_desc)
        ramp_form = self._form((4, 4, 4, 4))
        ramp_form.setVerticalSpacing(5)
        self._ramp_form = ramp_form
        self.ramp_combo = self._combo(op.RAMP_TYPES)
        ramp_form.addRow("Tipo de rampa", self.ramp_combo)
        self.adaptive_ramp_note = QtWidgets.QLabel(
            "Adaptive: a entrada é sempre helicoidal (diâmetro da hélice e ângulo da rampa). "
            "“Nenhuma” = mergulho reto."
        )
        self.adaptive_ramp_note.setObjectName("Muted")
        self.adaptive_ramp_note.setWordWrap(True)
        self.adaptive_ramp_note.setVisible(False)
        ramp_outer.addWidget(self.adaptive_ramp_note)
        self.ramp_angle_spin = self._spin(0.0, 45.0, 2, 0.5, "°")
        ramp_form.addRow("Ângulo da rampa", self.ramp_angle_spin)
        self.ramp_length_spin = self._spin(0.0, 1000.0, 2, 0.5, " mm")
        ramp_form.addRow("Comprimento da rampa", self.ramp_length_spin)
        self.helix_diameter_spin = self._spin(0.0, 1000.0, 2, 0.5, " mm")
        ramp_form.addRow("Diâmetro da hélice", self.helix_diameter_spin)
        self.every_pass_check = QtWidgets.QCheckBox("Aplicar a rampa em todos os passes")
        self.every_pass_check.toggled.connect(self._on_changed)
        ramp_form.addRow("", self.every_pass_check)
        ramp_outer.addLayout(ramp_form)
        layout.addWidget(ramp_group)

        retract_group = QtWidgets.QGroupBox("Retração e distância de segurança")
        retract_form = self._form((8, 8, 8, 6))
        retract_form.setVerticalSpacing(5)
        self.retract_policy_combo = self._combo(op.RETRACT_POLICIES)
        self.retract_policy_combo.setToolTip(
            "Política de retração entre passes/laços: completa sobe até a altura de retração; "
            "mínima sobe até a distância de segurança acima do corte; mais curta usa ligação direta."
        )
        retract_form.addRow("Política de retração", self.retract_policy_combo)
        self.safe_distance_spin = self._spin(0.0, 1000.0, 2, 0.5, " mm")
        self.safe_distance_spin.setToolTip("Distância de segurança acima do corte para retração mínima/mais curta.")
        retract_form.addRow("Distância de segurança", self.safe_distance_spin)
        retract_group.setLayout(retract_form)
        self._retract_group = retract_group
        layout.addWidget(retract_group)


        keep_group = QtWidgets.QGroupBox("Permanecer abaixo (keep tool down)")
        keep_form = self._form((8, 8, 8, 6))
        keep_form.setVerticalSpacing(5)
        self.keep_down_check = QtWidgets.QCheckBox("Permanecer abaixo entre laços")
        self.keep_down_check.setToolTip("Liga laços próximos sem subir até a retração, respeitando a distância máxima.")
        self.keep_down_check.toggled.connect(self._on_changed)
        keep_form.addRow("", self.keep_down_check)
        self.keep_down_distance_spin = self._spin(0.0, 10000.0, 2, 1.0, " mm")
        keep_form.addRow("Distância máxima", self.keep_down_distance_spin)
        self.keep_down_lift_spin = self._spin(0.0, 100.0, 2, 0.1, " mm")
        keep_form.addRow("Altura de levantamento", self.keep_down_lift_spin)
        keep_group.setLayout(keep_form)
        self._keep_down_group = keep_group
        layout.addWidget(keep_group)
        coll_group = QtWidgets.QGroupBox("Verificação de colisão")
        coll_form = QtWidgets.QFormLayout()
        self.collision_tool_model_check = QtWidgets.QCheckBox("Usar a ferramenta modelada (pescoço, haste e suporte)")
        self.collision_tool_model_check.setToolTip(
            "Marcado: ligações e movimentos de corte são verificados contra a peça com a ferramenta "
            "completa (corte, pescoço, haste e suporte).\n"
            "Desmarcado: a verificação usa só um cilindro com o diâmetro da ferramenta."
        )
        self.collision_tool_model_check.toggled.connect(self._on_changed)
        coll_form.addRow("", self.collision_tool_model_check)
        coll_group.setLayout(coll_form)
        layout.addWidget(coll_group)
        layout.addStretch(1)

        scroll.setWidget(page)
        outer_layout.addWidget(scroll)
        self.tabs.addTab(outer, "Ligações")
