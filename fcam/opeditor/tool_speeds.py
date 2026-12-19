"""Modelos de furação, padrões do usuário, ferramenta, material e velocidades."""

from __future__ import annotations

from .common import (  # noqa: F401
    Any,
    BOUNDARY_LIST_KINDS,
    MATERIALS,
    QtWidgets,
    ToolManagerDialog,
    _uimsg,
    camdoc,
    copy,
    math,
    op,
    operations,
    shared_catalog,
    user_defaults,
)


class ToolSpeedsMixin:
    """Modelos de furação, padrões do usuário, ferramenta, material e velocidades."""

    # ============================================================ eventos
    def _on_name_changed(self, *_args: Any) -> None:
        if not self._loading:
            self._on_changed()

    def _on_save_drill_template(self) -> None:
        tool_data = self._get_tool_data()
        if not tool_data:
            self._set_status("Selecione uma ferramenta antes de salvar o modelo de furação.", "warn")
            return
        name, ok = _uimsg.get_text(self, "Salvar modelo de furação", "Nome do modelo:")
        if not ok or not str(name).strip():
            return
        try:
            from .. import drill_templates as dtpl
            params = self._collect_params()
            tpl = {"name": str(name).strip(), "operations": [{
                "role": "drill", "kind": "mill_drill", "tool": tool_data,
                "passes": params.get("passes", {}), "cutting": params.get("cutting", {}),
                "heights": params.get("heights", {}),
            }]}
            dtpl.save_drill_template(str(name).strip(), tpl)
            data = f"saved:{str(name).strip()}"
            if self.drill_template_combo.findData(data) < 0:
                self.drill_template_combo.addItem(f"Salvo: {str(name).strip()}", data)
            self._set_combo(self.drill_template_combo, data)
            self._set_status(f'Modelo de furação "{str(name).strip()}" salvo.', "info")
        except Exception as exc:
            self._set_status(f"Não foi possível salvar o modelo: {exc}", "error")

    def _reload_drill_templates(self) -> None:
        try:
            from .. import drill_templates as dtpl
            for i in range(self.drill_template_combo.count() - 1, -1, -1):
                data = str(self.drill_template_combo.itemData(i) or "")
                if data.startswith("saved:"):
                    self.drill_template_combo.removeItem(i)
            for tname in sorted(dtpl.list_drill_templates().keys()):
                data = f"saved:{tname}"
                if self.drill_template_combo.findData(data) < 0:
                    self.drill_template_combo.addItem(f"Salvo: {tname}", data)
        except Exception:
            pass

    def _on_edit_drill_templates(self) -> None:
        try:
            from ..drill_template_editor import DrillTemplateEditorDialog
        except Exception as exc:
            self._set_status(f"Editor de modelos indisponível: {exc}", "warn")
            return
        dlg = DrillTemplateEditorDialog(parent=self, templates_path=getattr(self, "_drill_templates_path", None))
        if dlg.exec_() == QtWidgets.QDialog.Accepted:
            self._reload_drill_templates()
            self._set_status("Modelos de furação atualizados.", "info")

    def _on_apply_drill_template(self) -> None:
        from .. import drill_templates as dtpl
        data = str(self.drill_template_combo.currentData() or "")
        tool_data = self._get_tool_data()
        setup_obj = self._get_setup()
        if setup_obj is None:
            try:
                setup_obj = camdoc.add_setup(self._doc, self._job, operation_type="Milling",
                                             apply_user_defaults=True)
                self._job.ActiveSetup = setup_obj
            except Exception as exc:
                self._set_status(f"Não foi possível criar setup para o modelo: {exc}", "error")
                return
        try:
            if data == "builtin_sequence":
                if not tool_data:
                    self._set_status("Selecione a ferramenta de furo para o modelo de sequência.", "warn")
                    return
                tpl = dtpl.builtin_spot_drill_thread_template(drill_tool=tool_data)
            elif data.startswith("saved:"):
                tname = data.split(":", 1)[1]
                templates = dtpl.list_drill_templates()
                if tname not in templates:
                    self._set_status(f'Modelo "{tname}" não encontrado.', "error")
                    return
                tpl = templates[tname]
            else:
                self._set_status("Escolha um modelo salvo ou a sequência centro + furo + rosca.", "info")
                return
            geometry = copy.deepcopy(self._geometry)
            try:
                base_params = self._collect_params()
            except Exception:
                base_params = None
            ops = dtpl.apply_drill_template(
                self._doc, self._job, setup_obj, tpl, geometry, base_params=base_params,
            )
            self.created_operations = ops
            self.created_operation = ops[-1] if ops else None
            self._set_status(f"{len(ops)} operação(ões) criada(s) pelo modelo de furação.", "info")
            self.accept()
        except Exception as exc:
            self._set_status(f"Não foi possível aplicar o modelo: {exc}", "error")
            _uimsg.warning(self, "Modelo de furação", str(exc))

    def _on_drill_template_changed(self, *_args: Any) -> None:
        if self._loading:
            return
        template = str(self.drill_template_combo.currentData() or "custom")
        if template == "builtin_sequence" or template.startswith("saved:"):
            return
        mapping = {
            "spot_drill": ("drill", max(0.5, float(self.dwell_spin.value()))),
            "drill_tap": ("tap", None),
            "drill_peck": ("peck", None),
            "drill_ream": ("ream", None),
            "drill_bore": ("bore", max(0.25, float(self.dwell_spin.value()))),
            "drill_counterbore": ("counterbore", max(0.5, float(self.dwell_spin.value()))),
        }
        if template in mapping:
            cycle, dwell = mapping[template]
            self._set_combo(self.drill_cycle_combo, cycle)
            if dwell is not None:
                self.dwell_spin.setValue(dwell)
        self._refresh_drill_cycle_widgets()
        self._on_changed()

    def _refresh_bore_widgets(self) -> None:
        pform = getattr(self, "_passes_form", None)
        if pform is None or not hasattr(self, "bore_pitch_mode_combo"):
            return
        if str(self.kind_combo.currentData() or "") not in ("mill_bore", "mill_circle"):
            return
        by_angle = str(self.bore_pitch_mode_combo.currentData() or "pitch") == "angle"
        self._set_row_visible(pform, self.bore_pitch_spin, not by_angle)
        self._set_row_visible(pform, self.bore_ramp_angle_spin, by_angle)

    def _refresh_drill_cycle_widgets(self) -> None:
        if not hasattr(self, "drill_cycle_combo"):
            return
        cycle = str(self.drill_cycle_combo.currentData() or "drill")
        template = str(self.drill_template_combo.currentData() or "custom") if hasattr(self, "drill_template_combo") else "custom"
        pform = getattr(self, "_passes_form", None)
        for attr, visible in (("peck_depth_spin", cycle in ("peck", "chip_break")),
                              ("chip_break_retract_spin", cycle == "chip_break"),
                              # Sobremetal de alargamento não muda o caminho: oculto.
                              ("ream_allowance_spin", False),
                              ("spot_depth_spin", template == "spot_drill"),
                              ("bore_shift_spin", cycle == "fine_bore"),
                              ("bore_shift_dir_combo", cycle == "fine_bore"),
                              ("counterbore_diameter_spin", cycle == "counterbore"),
                              ("counterbore_depth_spin", cycle == "counterbore")):
            w = getattr(self, attr, None)
            if w is None:
                continue
            if pform is not None:
                self._set_row_visible(pform, w, visible)
            else:
                w.setVisible(visible)
            w.setEnabled(visible)

    # Campos sem botão ⋮: identidade da operação, seleção de geometria e dados
    # que vêm da ferramenta (rotação/avanços seguem a ferramenta escolhida).
    _NO_USER_DEFAULT = (
        "kind_combo", "setup_combo", "tool_combo", "material_combo", "name_edit",
        "preset_edit", "tab_positions_edit", "drill_template_combo", "speed_mode_combo",
    )
    _NO_USER_DEFAULT_PARTS = ("feed", "rpm", "surface_speed", "fz_")

    def _user_defaults_scope(self) -> str:
        return "op/" + (self._kind() or "generic")

    def _attach_user_defaults(self) -> None:
        names = user_defaults.input_attribute_names(
            self, exclude=self._NO_USER_DEFAULT, exclude_parts=self._NO_USER_DEFAULT_PARTS,
        )
        user_defaults.register_attributes(self, names, self._user_defaults_scope)
        # Alturas: um ⋮ por linha (referência + deslocamento juntos). As alturas
        # são as mesmas para todas as operações, então o padrão é comum a elas.
        for key, widgets in self._height_widgets.items():
            user_defaults.register(
                self,
                [(f"height_{key}_from", widgets["from"]), (f"height_{key}_offset", widgets["offset"])],
                "op/heights",
                anchor=widgets["reset"],
            )
        user_defaults.install_buttons(self, self.tabs)

    def _apply_user_defaults(self) -> None:
        try:
            user_defaults.apply_all(self)
            # Tolerância salva pelo usuário não deve ser trocada pela sugestão automática.
            if user_defaults.get_default(self._user_defaults_scope(), "tolerance_spin") is not None:
                self._auto_tolerance = None
        except Exception:
            pass

    def _on_kind_changed(self, *_args: Any) -> None:
        if self._loading or self._op is not None:
            return
        self._apply_user_defaults()
        kind = str(self.kind_combo.currentData())
        if self._auto_tolerance is not None:
            try:
                if abs(float(self.tolerance_spin.value()) - float(self._auto_tolerance)) < 1e-9:
                    suggested = op.tolerance_for_kind(kind, self._get_setup())
                    self.tolerance_spin.setValue(float(suggested))
                    self._auto_tolerance = float(suggested)
            except Exception:
                pass
        if self.name_edit.text().strip() == self._auto_name:
            self._auto_name = camdoc._unique_numbered_label(self._doc, operations.op_type_label(kind))
            self.name_edit.blockSignals(True)
            self.name_edit.setText(self._auto_name)
            self.name_edit.blockSignals(False)
        self._refresh_header_title()
        self._on_changed()

    def _on_boundary_mode_changed(self, *_args: Any) -> None:
        if self._loading:
            return
        self._update_geometry_info()
        self._on_changed()

    def _on_tool_changed(self, *_args: Any) -> None:
        if self._loading:
            return
        # Trocar de ferramenta recarrega os dados de corte dela.
        data = self._get_tool_data() or {}
        self._populate_material_presets(data)
        self._apply_tool_data_fields()
        self._on_changed()

    def _populate_material_presets(self, data: dict[str, Any], *,
                                   preset: str | None = None, material: str | None = None) -> None:
        rows = data.get("cutting_data") or []
        self.material_combo.blockSignals(True)
        self.material_combo.clear()
        chosen = 0
        for idx, row in enumerate(rows):
            if not isinstance(row, dict):
                continue
            mat_key = str(row.get("material", "") or "")
            mat_label = MATERIALS.get(mat_key, mat_key or "Padrão")
            row_name = str(row.get("name", "") or "").strip()
            label = mat_label + (f" — {row_name}" if row_name and row_name != mat_label else "")
            self.material_combo.addItem(label, idx)
            if material and mat_key == material:
                chosen = self.material_combo.count() - 1
            if preset and (row_name == preset or mat_label == preset or (not row_name and mat_label == preset)):
                chosen = self.material_combo.count() - 1
        if self.material_combo.count() > 0:
            self.material_combo.setCurrentIndex(min(chosen, self.material_combo.count() - 1))
        self.material_combo.blockSignals(False)

    def _selected_tool_cutting_row(self, data: dict[str, Any], *, sync_from_combo: bool = True) -> dict[str, Any] | None:
        rows = [r for r in (data.get("cutting_data") or []) if isinstance(r, dict)]
        if not rows:
            return None
        idx = self.material_combo.currentData() if sync_from_combo else None
        try:
            idx_int = int(idx)
            if 0 <= idx_int < len(rows):
                return rows[idx_int]
        except Exception:
            pass
        return rows[0]

    def _on_material_preset_changed(self, *_args: Any) -> None:
        if self._loading:
            return
        if self._apply_tool_data_fields():
            self._on_changed()

    def _speed_rule_for_setup(self) -> str:
        setup = self._get_setup()
        op_type = str(getattr(setup, "OperationType", "") or "") if setup is not None else ""
        family = str(getattr(self, "_family", "milling") or "milling")
        if op_type == "MillTurn":
            return "choice"
        if op_type == "Milling" or (not op_type and family == "milling"):
            return "rpm"
        if op_type == "Turning" or (not op_type and family == "turning"):
            return "surface_speed"
        if op_type == "Wire" or family == "wire":
            return "none"
        return "choice"

    def _set_tool_row_visible(self, widget: Any, visible: bool) -> None:
        try:
            self._tool_form.setRowVisible(widget, bool(visible))
        except Exception:
            try:
                widget.setVisible(bool(visible))
            except Exception:
                pass

    def _apply_speed_mode_state(self) -> None:
        rule = self._speed_rule_for_setup()
        if rule in ("rpm", "surface_speed"):
            idx = self.speed_mode_combo.findData(rule)
            if idx >= 0:
                self.speed_mode_combo.blockSignals(True)
                self.speed_mode_combo.setCurrentIndex(idx)
                self.speed_mode_combo.blockSignals(False)
        if rule == "choice":
            # Fresamento (padrão Fusion): RPM e Vc visíveis e ligados; sai G97 com RPM.
            idx = self.speed_mode_combo.findData("rpm")
            if idx >= 0 and self.speed_mode_combo.currentIndex() != idx:
                # Operação antiga em modo Vc: preserva a Vc convertendo para RPM.
                if float(self.surface_speed_spin.value()) > 1e-9:
                    self._sync_rpm_from_surface_speed()
                self.speed_mode_combo.blockSignals(True)
                self.speed_mode_combo.setCurrentIndex(idx)
                self.speed_mode_combo.blockSignals(False)
        mode = str(self.speed_mode_combo.currentData() or "rpm")
        show_mode = False
        show_rpm = rule in ("rpm", "choice")
        show_surface = rule in ("surface_speed", "choice")
        self._set_tool_row_visible(self.speed_mode_combo, show_mode)
        self._set_tool_row_visible(self.rpm_spin, show_rpm)
        self._set_tool_row_visible(self.surface_speed_spin, show_surface)
        self.rpm_spin.setEnabled(show_rpm)
        self.surface_speed_spin.setEnabled(show_surface)
        if rule == "surface_speed":
            if float(self.surface_speed_spin.value()) <= 1e-9 and float(self.rpm_spin.value()) > 0:
                self._sync_surface_speed_from_rpm()
            self._sync_rpm_from_surface_speed()
        elif mode == "surface_speed":
            self._sync_rpm_from_surface_speed()
        else:
            self._sync_surface_speed_from_rpm()

    def _sync_rpm_from_surface_speed(self) -> None:
        data = self._get_tool_data() or {}
        try:
            dia = float(data.get("diameter", 0.0) or 0.0)
            vc = float(self.surface_speed_spin.value())
            rpm = int(round(1000.0 * vc / (math.pi * dia))) if dia > 1e-9 else 0
        except Exception:
            rpm = 0
        self.rpm_spin.blockSignals(True)
        self.rpm_spin.setValue(max(0, min(100000, rpm)))
        self.rpm_spin.blockSignals(False)

    def _sync_surface_speed_from_rpm(self) -> None:
        data = self._get_tool_data() or {}
        try:
            dia = float(data.get("diameter", 0.0) or 0.0)
            rpm = float(self.rpm_spin.value())
            vc = math.pi * dia * rpm / 1000.0 if dia > 1e-9 else 0.0
        except Exception:
            vc = 0.0
        self.surface_speed_spin.blockSignals(True)
        self.surface_speed_spin.setValue(round(vc, 3))
        self.surface_speed_spin.blockSignals(False)

    def _on_speed_mode_changed(self, *_args: Any) -> None:
        if self._loading:
            self._apply_speed_mode_state()
            return
        self._apply_speed_mode_state()
        self._on_changed()

    def _on_surface_speed_changed(self, *_args: Any) -> None:
        """Vc editada: recalcula a rotação (RPM = 1000·Vc/(π·Ø))."""
        if self._loading:
            return
        self._sync_rpm_from_surface_speed()
        self._on_changed()

    def _on_rpm_changed(self, *_args: Any) -> None:
        """Rotação editada: recalcula a velocidade de corte."""
        if self._loading:
            return
        self._sync_surface_speed_from_rpm()

    def _apply_tool_data_fields(self) -> bool:
        data = self._get_tool_data() or {}
        rows = data.get("cutting_data") or []
        if not rows:
            return False
        row = self._selected_tool_cutting_row(data) or rows[0]
        flutes = max(1, int(data.get("flutes", 1)))
        rpm = int(row.get("rpm", 0))
        fz = float(row.get("feed_per_tooth", 0.0))
        base_feed = max(50.0, rpm * flutes * fz) if rpm and fz else 0.0
        self.preset_edit.setText(str(row.get("name") or MATERIALS.get(str(row.get("material")), "Padrão")))
        self.rpm_spin.setValue(rpm)
        # Se o preset/material traz velocidade de corte, mantém o modo atual coerente.
        try:
            vc_row = float(row.get("surface_speed", 0.0) or 0.0)
        except Exception:
            vc_row = 0.0
        if str(self.speed_mode_combo.currentData() or "rpm") == "surface_speed" and vc_row > 0.0:
            self.surface_speed_spin.blockSignals(True)
            self.surface_speed_spin.setValue(vc_row)
            self.surface_speed_spin.blockSignals(False)
            self._sync_rpm_from_surface_speed()
        else:
            self._sync_surface_speed_from_rpm()
        self.fz_spin.setValue(fz)
        if float(row.get("plunge_feed", 0.0)) > 0.0:
            self.plunge_feed_spin.setValue(float(row["plunge_feed"]))
        else:
            self.plunge_feed_spin.setValue(round(base_feed * 0.5, 1))
        if float(row.get("ramp_feed", 0.0)) > 0.0:
            self.ramp_feed_spin.setValue(float(row["ramp_feed"]))
        else:
            self.ramp_feed_spin.setValue(round(base_feed * 0.6, 1))
        self._set_combo(self.coolant_combo, row.get("coolant", "flood"))
        if float(row.get("stepover", 0.0)) > 0.0:
            self.stepover_spin.setValue(float(row["stepover"]))
        if float(row.get("stepdown", 0.0)) > 0.0:
            self.max_stepdown_spin.setValue(float(row["stepdown"]))
        return True

    def _on_setup_changed(self, *_args: Any) -> None:
        if self._loading:
            return
        # Alturas herdadas passam a mostrar o padrão do novo setup; overrides ficam.
        self._apply_height_widgets(self._collect_params())
        self._apply_speed_mode_state()
        self._on_changed()

    def _on_apply_tool_data(self) -> None:
        tool = self._get_tool()
        if tool is None:
            self._set_status("Selecione uma ferramenta primeiro.", "error")
            return
        data = self._get_tool_data() or {}
        if not (data.get("cutting_data") or []):
            self._set_status("A ferramenta selecionada não tem dados de corte cadastrados.", "warn")
            return
        self._apply_tool_data_fields()
        self._on_changed()
        self._set_status("Dados de corte da ferramenta aplicados à operação.", "info")

    def _open_tool_manager(self) -> None:
        before = {tool.Name for tool in camdoc.job_tools(self._job)}
        dialog = ToolManagerDialog(shared_catalog(), parent=None, freecad_gui=self._gui)
        dialog.exec_()
        after_tools = sorted(camdoc.job_tools(self._job), key=lambda o: int(getattr(o, "Number", 0)))
        new_tools = [tool for tool in after_tools if tool.Name not in before]
        self._populate_tools(new_tools[0].Name if new_tools else str(self.tool_combo.currentData() or ""))
        if new_tools:
            self._on_tool_changed()
            self._set_status(f'Ferramenta "{new_tools[0].ToolName}" inserida e selecionada.', "info")
        else:
            self._on_changed()

    def _sync_lead_out_same(self) -> None:
        """Espelha o tipo de aproximação na saída quando a opção está marcada."""
        if not hasattr(self, "lead_out_same_check") or not hasattr(self, "lead_out_combo"):
            return
        same = bool(self.lead_out_same_check.isChecked())
        if same:
            value = self.lead_in_combo.currentData()
            if self.lead_out_combo.currentData() != value:
                self._set_combo(self.lead_out_combo, value)
        self.lead_out_combo.setEnabled(not same)
        self.lead_out_combo.setToolTip(
            "Definido por “Saída igual à entrada”: usa o mesmo tipo de aproximação."
            if same else "Tipo de movimento de saída (lead-out) do contorno."
        )

    def _on_lead_out_same_toggled(self, _checked: bool = False) -> None:
        if self._loading:
            return
        self._sync_lead_out_same()
        self._on_changed()

    def _on_lead_in_type_for_same(self, *_args: Any) -> None:
        if self._loading:
            return
        if self.lead_out_same_check.isChecked():
            self._sync_lead_out_same()
            self._on_changed()

    def _refresh_adaptive_notes(self) -> None:
        """Avisos do Adaptive e da pré-furação, visíveis na própria aba."""
        try:
            kind = str(self.kind_combo.currentData() or "")
        except Exception:
            return
        is_area = kind in BOUNDARY_LIST_KINDS
        pre = getattr(self, "pre_drill_entry_check", None)
        predrill = bool(pre is not None and pre.isChecked()
                        and (is_area or kind in ("mill_contour_2d", "mill_chamfer_2d", "mill_slot")))
        note = getattr(self, "entry_predrill_note", None)
        if note is not None:
            note.setVisible(predrill)
        label = getattr(self, "adaptive_note_label", None)
        if label is None:
            return
        msgs: list[str] = []
        if kind == "mill_adaptive":
            min_r = float(self.adaptive_min_radius_spin.value()) if hasattr(self, "adaptive_min_radius_spin") else 0.0
            rest = bool(getattr(self, "rest_machining_check", None) and self.rest_machining_check.isChecked())
            if min_r > 1e-9 or rest:
                why = "raio mínimo" if min_r > 1e-9 else "usinagem de sobra"
                msgs.append(
                    f"Com {why} ligado o Adaptive não usa o algoritmo de carga constante: "
                    "gera offsets concêntricos simples (mais rápido, porém com engajamento variável)."
                )
            try:
                from .. import preferences as _prefs
                fast = _prefs.get_bool("AdaptiveFast")
            except Exception:
                fast = False
            tol = float(self.tolerance_spin.value()) if hasattr(self, "tolerance_spin") else 0.0
            if fast and tol < 0.05 - 1e-9:
                msgs.append(
                    f"Tolerância {tol:.3f} mm será usada como 0,050 mm no Adaptive "
                    "(preferência “Adaptive rápido” ligada)."
                )
        label.setText("\n".join(msgs))
        label.setVisible(bool(msgs))

    def _update_enabled_states(self) -> None:
        self._refresh_adaptive_notes()
        multiple = self.multiple_depths_check.isChecked()
        self.max_stepdown_spin.setEnabled(multiple)
        lead_in = str(self.lead_in_combo.currentData())
        self.lead_in_size_spin.setEnabled(lead_in != "none")
        lead_out = str(self.lead_out_combo.currentData())
        self.lead_out_size_spin.setEnabled(lead_out != "none")
        self.overlap_spin.setEnabled(lead_out != "none" or lead_in != "none")
        ramp = str(self.ramp_combo.currentData())
        self.ramp_angle_spin.setEnabled(ramp != "none")
        self.ramp_length_spin.setEnabled(ramp in ("linear", "zigzag"))
        is_adaptive_kind = str(self.kind_combo.currentData() or "") == "mill_adaptive"
        self.helix_diameter_spin.setEnabled(ramp == "helix" or (is_adaptive_kind and ramp != "none"))
        self.ramp_angle_spin.setEnabled(ramp != "none")
        self.every_pass_check.setEnabled(ramp != "none")

    def _set_status(self, text: str, kind: str = "info") -> None:
        object_name = {"info": "StatusInfo", "warn": "StatusWarn", "error": "StatusError"}.get(kind, "StatusInfo")
        self.status_label.setObjectName(object_name)
        self.status_label.setText(text)
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)
