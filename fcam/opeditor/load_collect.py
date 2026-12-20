"""Carga inicial dos campos, alturas e coleta dos parâmetros."""

from __future__ import annotations

from .common import (  # noqa: F401
    Any,
    FAMILY_DEFAULT_KIND,
    QtCore,
    QtWidgets,
    camdoc,
    op,
    operation_toolpath,
    operations,
    stock_context_for_setup,
    tool_category,
    uses_boundary_list,
    SIDE_BOUNDARY_3D_KINDS,
    viewport_preview,
)


class LoadCollectMixin:
    """Carga inicial dos campos, alturas e coleta dos parâmetros."""

    # ============================================================ carga
    def _tool_compatible(self, tool: Any) -> bool:
        try:
            data = tool.Proxy.get_tool_data(tool)
        except Exception:
            return False
        category = tool_category(data)
        if self._family == "turning":
            return category == "turning"
        if self._family == "wire":
            return category == "wire"
        return category in ("milling", "drilling", "threading")

    def _populate_setups(self, selected: Any | None) -> None:
        self.setup_combo.blockSignals(True)
        self.setup_combo.clear()
        self._setup_objects = {}
        setups = camdoc.compatible_setups(self._job, self._family)
        label = {"milling": "fresamento", "turning": "torneamento", "wire": "fio"}.get(self._family, self._family)
        if not setups:
            self.setup_combo.addItem(f"— Criar Setup de {label} ao salvar —", "")
        for setup in setups:
            self._setup_objects[setup.Name] = setup
            self.setup_combo.addItem(setup.Label, setup.Name)
        chosen = None
        if selected is not None and selected.Name in self._setup_objects:
            chosen = selected.Name
        elif self._job.ActiveSetup is not None and self._job.ActiveSetup.Name in self._setup_objects:
            chosen = self._job.ActiveSetup.Name
        elif setups:
            chosen = setups[0].Name
        if chosen is not None:
            idx = self.setup_combo.findData(chosen)
            if idx >= 0:
                self.setup_combo.setCurrentIndex(idx)
        self.setup_combo.blockSignals(False)

    def _populate_tools(self, selected_name: str | None = None) -> None:
        self.tool_combo.blockSignals(True)
        self.tool_combo.clear()
        self._tool_objects = {}
        tools = sorted(camdoc.job_tools(self._job), key=lambda o: int(getattr(o, "Number", 0)))
        tools = [t for t in tools if self._tool_compatible(t)]
        if not tools:
            self.tool_combo.addItem("— Nenhuma ferramenta compatível —", "")
        for tool in tools:
            self._tool_objects[tool.Name] = tool
            self.tool_combo.addItem(f"T{int(tool.Number):02d}  ·  {tool.ToolName}", tool.Name)
        if selected_name:
            idx = self.tool_combo.findData(selected_name)
            if idx >= 0:
                self.tool_combo.setCurrentIndex(idx)
        elif tools and self.tool_combo.currentIndex() < 0:
            self.tool_combo.setCurrentIndex(len(tools) - 1)
        self.tool_combo.blockSignals(False)

    def _load_initial(self) -> None:
        job = self._job
        op_obj = self._op
        try:
            from .. import drill_templates as dtpl
            existing = {self.drill_template_combo.itemData(i) for i in range(self.drill_template_combo.count())}
            if "builtin_sequence" not in existing:
                self.drill_template_combo.addItem("Centro + furo + rosca (sequência)", "builtin_sequence")
            for tname in sorted(dtpl.list_drill_templates().keys()):
                data = f"saved:{tname}"
                if data not in existing:
                    self.drill_template_combo.addItem(f"Salvo: {tname}", data)
        except Exception:
            pass
        if op_obj is None:
            self._geometry = {"contour": {"refs": []}}
            kind = FAMILY_DEFAULT_KIND.get(self._family, operations.DEFAULT_OPERATION_KIND)
            if self._initial_kind in self._kind_options:
                kind = str(self._initial_kind)
            setups = camdoc.compatible_setups(job, self._family)
            tools = sorted(camdoc.job_tools(job), key=lambda o: int(getattr(o, "Number", 0)))
            tools = [t for t in tools if self._tool_compatible(t)]
            selected_setup = job.ActiveSetup if job.ActiveSetup in setups else (setups[0] if setups else None)
            selected_tool = tools[-1] if tools else None
            last_tool = str(getattr(job, "LastTool", "") or "")
            if last_tool:
                for candidate in tools:
                    if candidate.Name == last_tool:
                        selected_tool = candidate
                        break
            self._populate_setups(selected_setup)
            self._populate_tools(selected_tool.Name if selected_tool is not None else None)
            self.kind_combo.blockSignals(True)
            self.kind_combo.setCurrentIndex(max(0, self.kind_combo.findData(kind)))
            self.kind_combo.blockSignals(False)
            self._auto_name = camdoc._unique_numbered_label(self._doc, operations.op_type_label(kind))
            self.name_edit.blockSignals(True)
            self.name_edit.setText(self._auto_name)
            self.name_edit.blockSignals(False)
            tool_data = self._get_tool_data()
            params = op.default_parameters(tool_data, self._stock_context())
            try:
                params["passes"]["tolerance"] = op.tolerance_for_kind(kind, self._get_setup())
            except Exception:
                pass
        else:
            loaded_geometry = op_obj.Proxy.get_geometry(op_obj)
            self._geometry = loaded_geometry if isinstance(loaded_geometry, dict) else {}
            legacy_adaptive = self._geometry.get("adaptive_contours")
            if isinstance(legacy_adaptive, list):
                merged_refs: list[list[str]] = []
                for legacy_item in legacy_adaptive:
                    if not isinstance(legacy_item, dict):
                        continue
                    for legacy_ref in legacy_item.get("refs") or []:
                        if (isinstance(legacy_ref, (list, tuple)) and len(legacy_ref) == 2):
                            pair = [str(legacy_ref[0]), str(legacy_ref[1])]
                            if pair not in merged_refs:
                                merged_refs.append(pair)
                if merged_refs:
                    self._geometry["contour"] = {"refs": merged_refs}
            contour = self._geometry.get("contour")
            if not isinstance(contour, dict) or not isinstance(contour.get("refs"), list):
                self._geometry["contour"] = {"refs": []}
            kind = op_obj.Kind if op_obj.Kind in self._kind_options else self._kind_options[0]
            self._populate_setups(getattr(op_obj, "Setup", None))
            tool = getattr(op_obj, "Tool", None)
            self._populate_tools(tool.Name if tool is not None else None)
            self.kind_combo.blockSignals(True)
            self.kind_combo.setCurrentIndex(max(0, self.kind_combo.findData(kind)))
            self.kind_combo.blockSignals(False)
            self.kind_combo.setEnabled(False)
            self.name_edit.blockSignals(True)
            self.name_edit.setText(op_obj.Label)
            self.name_edit.blockSignals(False)
            params = op.merge_parameters(op_obj.Proxy.get_parameters(op_obj))

        # Preencher campos
        self.preset_edit.setText(params["cutting"]["preset"])
        self._populate_material_presets(
            self._get_tool_data() or {},
            preset=str(params["cutting"].get("preset", "") or ""),
            material=str(params["cutting"].get("material", "") or ""),
        )
        self._set_combo(self.speed_mode_combo, params["cutting"].get("speed_mode", "rpm"))
        self.surface_speed_spin.setValue(float(params["cutting"].get("surface_speed", 0.0) or 0.0))
        self.rpm_spin.setValue(int(params["cutting"]["rpm"]))
        self._apply_speed_mode_state()
        self.fz_spin.setValue(float(params["cutting"]["feed_per_tooth"]))
        self.plunge_feed_spin.setValue(float(params["cutting"]["plunge_feed"]))
        self.ramp_feed_spin.setValue(float(params["cutting"]["ramp_feed"]))
        self._set_combo(self.coolant_combo, params["cutting"]["coolant"])
        self._set_combo(self.side_combo, params["geometry"]["side"])
        self._set_combo(self.boundary_side_combo, params["geometry"].get("boundary_side", "inside"))
        self._set_combo(self.direction_combo, params["geometry"]["direction"])
        self._set_combo(self.compensation_combo, params["geometry"]["compensation"])
        self._set_combo(self.boundary_mode_combo, params["geometry"].get("boundary_mode", "stock"))
        self._set_combo(self.tool_position_combo, params["geometry"].get("tool_position", "inside"))
        self.boundary_offset_spin.setValue(float(params["geometry"].get("boundary_offset", 0.0) or 0.0))
        for key in self._height_widgets:
            spec = params["heights"].get(key, {})
            self._height_overrides[key] = bool(spec.get("override", True)) if isinstance(spec, dict) else True
        self._apply_height_widgets(params)
        self.multiple_depths_check.setChecked(bool(params["passes"]["multiple_depths"]))
        self.max_stepdown_spin.setValue(float(params["passes"]["max_stepdown"]))
        self.stepover_spin.setValue(float(params["passes"]["stepover"]))
        self.stepover_min_spin.setValue(float(params["passes"].get("stepover_min", 0.0)))
        self.stepover_max_spin.setValue(float(params["passes"].get("stepover_max", 0.0)))
        self._set_combo(self.pocket_pattern_combo, params["passes"].get("pocket_pattern", "offset"))
        self._set_combo(self.rough_pattern_combo, params["passes"].get("rough_pattern", "adaptive"))
        self._set_combo(self.pocket_start_combo, params["passes"].get("pocket_start", "outside_in"))
        self.pocket_angle_spin.setValue(float(params["passes"].get("pocket_angle", 0.0) or 0.0))
        self.stock_radial_spin.setValue(float(params["passes"]["stock_to_leave_radial"]))
        self.stock_axial_spin.setValue(float(params["passes"]["stock_to_leave_axial"]))
        self.finish_passes_spin.setValue(int(params["passes"]["finish_passes"]))
        self.finish_stepover_spin.setValue(float(params["passes"]["finish_stepover"]))
        self.radial_rough_passes_spin.setValue(int(params["passes"].get("radial_rough_passes", 1)))
        self.radial_rough_stepover_spin.setValue(float(params["passes"].get("radial_rough_stepover", 0.0)))
        self.bottom_finish_passes_spin.setValue(int(params["passes"].get("bottom_finish_passes", 0)))
        self.spring_pass_check.setChecked(bool(params["passes"].get("spring_pass", False)))
        self._set_combo(self.depth_order_combo, params["passes"].get("depth_order", "by_region"))
        self.tolerance_spin.setValue(float(params["passes"].get("tolerance", 0.01)))
        if op_obj is None:
            self._auto_tolerance = float(params["passes"].get("tolerance", 0.01))
        else:
            self._auto_tolerance = None
        self.smoothing_spin.setValue(int(params["passes"].get("smoothing", 0)))
        self.tabs_check.setChecked(bool(params["passes"].get("tabs", False)))
        self._set_combo(self.tab_mode_combo, params["passes"].get("tab_mode", "count"))
        self.tab_count_spin.setValue(int(params["passes"].get("tab_count", 4)))
        self.tab_positions_edit.setText(str(params["passes"].get("tab_positions", "")))
        self.tab_width_spin.setValue(float(params["passes"].get("tab_width", 4.0)))
        self.tab_height_spin.setValue(float(params["passes"].get("tab_height", 2.0)))
        self.tab_angle_spin.setValue(float(params["passes"].get("tab_angle", 0.0)))
        self._set_combo(self.tab_shape_combo, params["passes"].get("tab_shape", "rect"))
        self.taper_angle_spin.setValue(float(params["passes"].get("taper_angle", 0.0)))
        self.chamfer_width_spin.setValue(float(params["passes"].get("chamfer_width", 0.5)))
        self.chamfer_tip_offset_spin.setValue(float(params["passes"].get("chamfer_tip_offset", 0.5)))
        self.open_ext_start_spin.setValue(float(params["passes"].get("open_extension_start", 0.0)))
        self.open_ext_end_spin.setValue(float(params["passes"].get("open_extension_end", 0.0)))
        self.rest_machining_check.setChecked(bool(params["passes"].get("rest_machining", False)))
        self.finish_depth_spin.setValue(float(params["passes"].get("finish_depth", 0.0)))
        self.finish_depth_passes_spin.setValue(int(params["passes"].get("finish_depth_passes", 0)))
        self.pocket_corner_radius_spin.setValue(float(params["passes"].get("pocket_corner_radius", 0.0)))
        self.adaptive_min_radius_spin.setValue(float(params["passes"].get("adaptive_min_radius", 0.0)))
        self.flat_area_detection_check.setChecked(bool(params["passes"].get("flat_area_detection", False)))
        self.rest_tool_diameter_spin.setValue(float(params["passes"].get("rest_tool_diameter", 0.0)))
        self.pre_drill_entry_check.setChecked(bool(params["passes"].get("pre_drill_entry", False)))
        self.pre_drill_depth_spin.setValue(float(params["passes"].get("pre_drill_depth", 0.0)))
        wp = params["passes"]
        self.wire_diameter_spin.setValue(float(wp.get("wire_diameter", 0.25)))
        self.wire_gap_spin.setValue(float(wp.get("wire_gap", 0.03)))
        self.wire_stock_spin.setValue(float(wp.get("wire_stock", 0.1)))
        self._set_combo(self.wire_compensation_combo, wp.get("wire_compensation", "control"))
        self.wire_offset_number_spin.setValue(int(wp.get("wire_offset_number", 1)))
        self.wire_condition_edit.setText(str(wp.get("wire_condition", "C1")))
        self.wire_feed_spin.setValue(float(wp.get("wire_feed", 6.0)))
        self.wire_skim_passes_spin.setValue(int(wp.get("wire_skim_passes", 2)))
        self.wire_skim_offset_spin.setValue(float(wp.get("wire_skim_offset", 0.02)))
        self.wire_alternate_check.setChecked(bool(wp.get("wire_alternate_skim", True)))
        self.wire_taper_angle_spin.setValue(float(wp.get("wire_taper_angle", 0.0)))
        self._set_combo(self.wire_taper_mode_combo, wp.get("wire_taper_mode", "inward"))
        self._set_combo(self.wire_taper_ref_combo, wp.get("wire_taper_reference", "upper"))
        self._set_combo(self.wire_corner_treatment_combo, wp.get("wire_corner_treatment", "sharp"))
        self.wire_max_angle_spin.setValue(float(wp.get("wire_max_angle", 30.0)))
        self._set_combo(self.wire_entry_type_combo, wp.get("wire_entry_type", "line"))
        self.wire_entry_radius_spin.setValue(float(wp.get("wire_entry_radius", 2.0)))
        self.wire_bridge_check.setChecked(bool(wp.get("wire_bridge", False)))
        self.wire_bridge_length_spin.setValue(float(wp.get("wire_bridge_length", 3.0)))
        self._set_combo(self.wire_bridge_stop_combo, wp.get("wire_bridge_stop", "M00"))
        self.wire_nocore_stepover_spin.setValue(float(wp.get("wire_nocore_stepover", 2.0)))
        self.wire_nocore_max_passes_spin.setValue(int(wp.get("wire_nocore_max_passes", 60)))
        self.wire_pass_table.setRowCount(0)
        for row in (wp.get("wire_passes") or []):
            if isinstance(row, dict):
                r = self.wire_pass_table.rowCount()
                self.wire_pass_table.insertRow(r)
                self.wire_pass_table.setItem(r, 0, QtWidgets.QTableWidgetItem(str(row.get("offset", 0.0))))
                self.wire_pass_table.setItem(r, 1, QtWidgets.QTableWidgetItem(str(row.get("d_number", 1))))
                self.wire_pass_table.setItem(r, 2, QtWidgets.QTableWidgetItem(str(row.get("condition", "C1"))))
                self.wire_pass_table.setItem(r, 3, QtWidgets.QTableWidgetItem(str(row.get("feed", 6.0))))
                self.wire_pass_table.setItem(r, 4, QtWidgets.QTableWidgetItem("1" if row.get("skim") else "0"))
        self.bore_diameter_spin.setValue(float(params["passes"].get("bore_diameter", 0.0)))
        self.bore_pitch_spin.setValue(float(params["passes"].get("bore_pitch", 1.0)))
        self._set_combo(self.bore_pitch_mode_combo, str(params["passes"].get("bore_pitch_mode", "pitch")))
        self.bore_ramp_angle_spin.setValue(float(params["passes"].get("bore_ramp_angle", 3.0) or 3.0))
        self._set_combo(self.bore_direction_combo, str(params["passes"].get("bore_direction", "climb")))
        self.bore_bottom_pass_check.setChecked(bool(params["passes"].get("bore_bottom_pass", True)))
        self.bore_depth_spin.setValue(float(params["passes"].get("bore_depth", 0.0)))
        self._set_combo(self.circle_mode_combo, params["passes"].get("circle_mode", "hole"))
        self._set_combo(self.circle_descent_combo, params["passes"].get("circle_descent", "levels"))
        self.circle_diameter_spin.setValue(float(params["passes"].get("circle_diameter", 0.0)))
        self.circle_offset_spin.setValue(float(params["passes"].get("circle_offset", 0.0)))
        self._set_combo(self.thread_mode_combo, params["passes"].get("thread_mode", "internal"))
        self.thread_diameter_spin.setValue(float(params["passes"].get("thread_diameter", 0.0)))
        self.thread_pitch_spin.setValue(float(params["passes"].get("thread_pitch", 1.5)))
        self.thread_starts_spin.setValue(int(params["passes"].get("thread_starts", 1)))
        self.trace_offset_spin.setValue(float(params["passes"].get("trace_offset", 0.0)))
        self.engrave_depth_spin.setValue(float(params["passes"].get("engrave_depth", 0.2)))
        self.engrave_passes_spin.setValue(int(params["passes"].get("engrave_passes", 1)))
        self.engrave_width_spin.setValue(float(params["passes"].get("engrave_width", 0.0)))
        self.adaptive_load_spin.setValue(float(params["passes"].get("adaptive_load", 40.0)))
        self.stock_3d_spin.setValue(float(params["passes"].get("stock_3d", 0.0)))
        self.waterline_min_slope_spin.setValue(float(params["passes"].get("waterline_min_slope", 0.0)))
        self.waterline_max_slope_spin.setValue(float(params["passes"].get("waterline_max_slope", 90.0)))
        self.rough_stepover_spin.setValue(float(params["passes"].get("rough_stepover", 50.0)))
        self.scallop_height_spin.setValue(float(params["passes"].get("scallop_height", 0.05)))
        self.steep_angle_spin.setValue(float(params["passes"].get("steep_angle", 45.0)))
        self.pencil_min_angle_spin.setValue(float(params["passes"].get("pencil_min_angle", 30.0)))
        self.pencil_depth_spin.setValue(float(params["passes"].get("pencil_depth", 0.0)))
        self.rest_previous_diameter_spin.setValue(float(params["passes"].get("rest_previous_diameter", 0.0)))
        self.rest_threshold_spin.setValue(float(params["passes"].get("rest_threshold", 0.05)))
        self.lathe_profile_start_ext_spin.setValue(float(params["passes"].get("lathe_profile_start_ext", 0.0)))
        self.lathe_profile_end_ext_spin.setValue(float(params["passes"].get("lathe_profile_end_ext", 0.0)))
        self.lathe_hole_depth_spin.setValue(float(params["passes"].get("lathe_hole_depth", 0.0)))
        self.lathe_groove_z_spin.setValue(float(params["passes"].get("lathe_groove_z", -10.0)))
        self.lathe_groove_width_spin.setValue(float(params["passes"].get("lathe_groove_width", 0.0)))
        self.lathe_groove_depth_spin.setValue(float(params["passes"].get("lathe_groove_depth", 1.0)))
        self.lathe_groove_overlap_spin.setValue(float(params["passes"].get("lathe_groove_overlap", 0.25)) * 100.0)
        self.lathe_groove_peck_spin.setValue(float(params["passes"].get("lathe_groove_peck_depth", 0.0)))
        self.lathe_groove_finish_check.setChecked(bool(params["passes"].get("lathe_groove_finish", True)))
        self.lathe_partoff_z_spin.setValue(float(params["passes"].get("lathe_partoff_z", -10.0)))
        self.lathe_partoff_feed_red_spin.setValue(float(params["passes"].get("lathe_partoff_feed_reduction", 0.5)) * 100.0)
        self.lathe_thread_length_spin.setValue(float(params["passes"].get("lathe_thread_length", 20.0)))
        self.lathe_thread_clearance_spin.setValue(float(params["passes"].get("lathe_thread_clearance", 2.0)))
        self.lathe_thread_finish_spin.setValue(int(params["passes"].get("lathe_thread_finish_passes", 1)))
        self.lathe_thread_chamfer_spin.setValue(int(params["passes"].get("lathe_thread_chamfer", 0)))
        self.lathe_thread_spring_spin.setValue(int(params["passes"].get("lathe_thread_spring_passes", 0)))
        if hasattr(self, "drill_return_plane_combo"):
            self._set_combo(self.drill_return_plane_combo, params["passes"].get("drill_return_plane", "G99"))
        self._set_combo(self.pass_direction_combo, params["passes"].get("pass_direction", "x"))
        self._set_combo(self.face_pattern_combo, params["passes"].get("face_pattern", "lines"))
        self._set_combo(self.face_start_combo, params["passes"].get("face_start", "outside_in"))
        self._set_combo(self.pass_mode_combo, params["passes"].get("pass_mode", "zigzag"))
        self.pass_angle_spin.setValue(float(params["passes"].get("pass_angle", 0.0)))
        self.stock_extension_spin.setValue(float(params["passes"].get("stock_extension", 2.0)))
        self.blank_distance_spin.setValue(float(params["passes"].get("blank_distance", 0.0)))
        self.floor_stock_spin.setValue(float(params["passes"].get("floor_stock", 0.0)))
        self.wall_stock_spin.setValue(float(params["passes"].get("wall_stock", 0.0)))
        self.drill_template_combo.blockSignals(True)
        self._set_combo(self.drill_template_combo, params["passes"].get("drill_template", "custom"))
        self.drill_template_combo.blockSignals(False)
        self._set_combo(self.drill_cycle_combo, params["passes"].get("drill_cycle", "drill"))
        self._set_combo(self.drill_order_combo, params["passes"].get("drill_order", "selection"))
        self.dwell_spin.setValue(float(params["passes"].get("dwell_time", 0.0)))
        self.ream_allowance_spin.setValue(float(params["passes"].get("ream_allowance", 0.0)))
        self.counterbore_diameter_spin.setValue(float(params["passes"].get("counterbore_diameter", 0.0)))
        self.counterbore_depth_spin.setValue(float(params["passes"].get("counterbore_depth", 0.0)))
        self.spot_depth_spin.setValue(float(params["passes"].get("spot_depth", 0.0) or 0.0))
        self.bore_shift_spin.setValue(float(params["passes"].get("bore_shift", 0.2) or 0.0))
        self._set_combo(self.bore_shift_dir_combo, str(params["passes"].get("bore_shift_dir", "-X")))
        self.peck_depth_spin.setValue(float(params["passes"].get("peck_depth", 2.0)))
        self.chip_break_retract_spin.setValue(float(params["passes"].get("chip_break_retract", 1.0)))
        self.drill_tip_through_check.setChecked(bool(params["passes"].get("drill_tip_through", False)))
        self.drill_breakthrough_spin.setValue(float(params["passes"].get("drill_breakthrough", 0.0)))
        self.same_diameter_check.blockSignals(True)
        self.same_diameter_check.setChecked(bool(self._geometry.get("same_diameter", False)))
        self.same_diameter_check.blockSignals(False)
        linking = params["linking"]
        self._set_combo(self.lead_in_combo, linking["lead_in_type"])
        self.lead_in_size_spin.setValue(float(linking["lead_in_size"]))
        self.lead_in_sweep_spin.setValue(float(linking.get("lead_in_sweep_angle", 90.0)))
        self.lead_vertical_check.setChecked(bool(linking.get("lead_vertical", True)))
        self._set_combo(self.lead_out_combo, linking["lead_out_type"])
        self.lead_out_same_check.blockSignals(True)
        self.lead_out_same_check.setChecked(bool(linking.get("lead_out_same_as_in", False)))
        self.lead_out_same_check.blockSignals(False)
        self.lead_out_size_spin.setValue(float(linking["lead_out_size"]))
        self.lead_out_sweep_spin.setValue(float(linking.get("lead_out_sweep_angle", 90.0)))
        self.overlap_spin.setValue(float(linking["overlap"]))
        self._set_combo(self.ramp_combo, linking["ramp_type"])
        self.ramp_angle_spin.setValue(float(linking["ramp_angle"]))
        self.ramp_length_spin.setValue(float(linking["ramp_length"]))
        self.helix_diameter_spin.setValue(float(linking["helix_diameter"]))
        self.every_pass_check.setChecked(bool(linking["every_pass"]))
        self.keep_down_check.setChecked(bool(linking.get("keep_down", False)))
        self.collision_tool_model_check.setChecked(bool(linking.get("collision_tool_model", True)))
        self.keep_down_distance_spin.setValue(float(linking.get("keep_down_distance", 50.0)))
        self.keep_down_lift_spin.setValue(float(linking.get("keep_down_lift", 0.5)))
        if hasattr(self, "retract_policy_combo"):
            self._set_combo(self.retract_policy_combo, linking.get("retract_policy", "full"))
            self.safe_distance_spin.setValue(float(linking.get("safe_distance", 2.0)))
        self.lead_in_feed_spin.setValue(float(params["cutting"].get("lead_in_feed", 0.0)))
        self.lead_out_feed_spin.setValue(float(params["cutting"].get("lead_out_feed", 0.0)))
        self.transition_feed_spin.setValue(float(params["cutting"].get("transition_feed", 0.0)))
        self.retract_feed_spin.setValue(float(params["cutting"].get("retract_feed", 0.0)))
        self._sync_lead_out_same()
        self._apply_linking_points(linking)
        if hasattr(self, "diameter_min_spin"):
            try:
                dmin = float(self._geometry.get("diameter_min", 0.0) or 0.0)
                dmax = float(self._geometry.get("diameter_max", 1000.0) or 1000.0)
                self.diameter_min_spin.blockSignals(True)
                self.diameter_max_spin.blockSignals(True)
                self.diameter_min_spin.setValue(max(0.0, min(1000.0, dmin)))
                self.diameter_max_spin.setValue(max(0.0, min(1000.0, dmax)))
                self.diameter_min_spin.blockSignals(False)
                self.diameter_max_spin.blockSignals(False)
            except Exception:
                pass
        self._refresh_geometry_list()
        self._refresh_wire_sync_label()
        if self._op is not None and self._gui is not None:
            try:
                if operation_toolpath(self._op).get("moves"):
                    viewport_preview.show_operation_toolpath(self._op)
            except Exception:
                pass

    @staticmethod
    def _set_combo(combo: QtWidgets.QComboBox, value: Any) -> None:
        idx = combo.findData(value)
        if idx >= 0:
            index = idx
        else:
            index = 0
        combo.blockSignals(True)
        combo.setCurrentIndex(index)
        combo.blockSignals(False)

    # ============================================================ consultas
    def _get_tool(self) -> Any | None:
        return self._tool_objects.get(str(self.tool_combo.currentData() or ""))

    def _get_tool_data(self) -> dict[str, Any] | None:
        tool = self._get_tool()
        if tool is None:
            return None
        try:
            return tool.Proxy.get_tool_data(tool)
        except Exception:
            return None

    def _get_setup(self) -> Any | None:
        return self._setup_objects.get(str(self.setup_combo.currentData() or ""))

    def _stock_context(self) -> dict[str, float]:
        setup = self._get_setup()
        if setup is None:
            return op.default_stock_context(20.0)
        return stock_context_for_setup(setup)

    # ------------------------------------------------- alturas: setup/override
    def _setup_height_defaults(self) -> dict[str, dict[str, Any]]:
        return op.heights_from_setup(self._get_setup())

    def _apply_height_widgets(self, params: dict[str, Any] | None = None) -> None:
        """Mostra nas linhas o valor próprio (override) ou o padrão do setup."""
        defaults = self._setup_height_defaults()
        self._syncing_heights = True
        try:
            for key, widgets in self._height_widgets.items():
                override = bool(self._height_overrides.get(key, False))
                spec = None
                if override:
                    raw = params.get("heights", {}).get(key) if isinstance(params, dict) else None
                    if isinstance(raw, dict):
                        spec = {"from": raw.get("from"), "offset": raw.get("offset", 0.0),
                                "face_ref": raw.get("face_ref"), "face_z": raw.get("face_z", 0.0)}
                    else:
                        spec = {"from": str(widgets["from"].currentData()),
                                "offset": float(widgets["offset"].value())}
                        if spec["from"] == "face" and key in self._height_face_data:
                            spec.update(self._height_face_data[key])
                if spec is None:
                    spec = defaults[key]
                ref_value = str(spec.get("from") or "model_top")
                self._set_combo(widgets["from"], ref_value)
                widgets["offset"].blockSignals(True)
                widgets["offset"].setValue(float(spec.get("offset", 0.0) or 0.0))
                widgets["offset"].blockSignals(False)
                if ref_value == "face" and isinstance(spec.get("face_ref"), (list, tuple)) and len(spec["face_ref"]) == 2:
                    ref = [str(spec["face_ref"][0]), str(spec["face_ref"][1])]
                    obj = self._doc.getObject(ref[0]) if hasattr(self._doc, "getObject") else None
                    label = f"{getattr(obj, 'Label', ref[0])} · {ref[1]}"
                    self._height_face_data[key] = {"ref": ref, "face_z": float(spec.get("face_z", 0.0) or 0.0), "label": label}
                    self._set_height_face_text(widgets["from"], label)
                elif ref_value != "face":
                    self._height_face_data.pop(key, None)
                    self._set_height_face_text(widgets["from"], None)
                widgets["reset"].setEnabled(override)
                widgets["reset"].setToolTip(
                    "Esta altura é uma exceção da operação. Clique para voltar ao padrão do setup."
                    if override else "Seguindo o padrão definido no Setup."
                )
        finally:
            self._syncing_heights = False
        self._update_heights_source_labels()

    def _update_heights_source_labels(self) -> None:
        for key, widgets in self._height_widgets.items():
            override = bool(self._height_overrides.get(key, False))
            label = widgets["z"].text()
            widgets["z"].setToolTip(
                f"{op.HEIGHT_LABELS[key]}: valor próprio desta operação (não segue o setup)."
                if override else f"{op.HEIGHT_LABELS[key]}: usando o padrão do Setup."
            )

    @staticmethod
    def _set_height_face_text(combo: Any, label: str | None) -> None:
        idx = combo.findData("face")
        if idx >= 0:
            combo.setItemText(idx, f"Face: {label}" if label else "Face selecionada…")
            combo.setItemData(idx, "Clique no modelo para escolher/trocar a face" if label else "Clique no modelo para escolher uma face", QtCore.Qt.ToolTipRole)

    def _on_height_combo_changed(self, key: str) -> None:
        if self._loading or self._syncing_heights:
            return
        widgets = self._height_widgets.get(key)
        if widgets is None:
            return
        if str(widgets["from"].currentData()) != "face":
            self._height_face_data.pop(key, None)
            self._set_height_face_text(widgets["from"], None)
            self._on_height_field_changed(key)
            return
        if self._gui is not None and hasattr(self._gui, "getMainWindow"):
            self._pick_face_keep_open(key)
            return
        self._set_status("Escolha uma face no viewport (disponível na interface gráfica do FreeCAD).", "warn")
        self._on_height_reset(key)

    def _on_height_field_changed(self, key: str) -> None:
        if self._loading or self._syncing_heights:
            return
        if not self._height_overrides.get(key, False):
            self._height_overrides[key] = True
            self._apply_height_reset_state(key)
        self._on_changed()

    def _apply_height_reset_state(self, key: str) -> None:
        widgets = self._height_widgets.get(key)
        if widgets is None:
            return
        override = bool(self._height_overrides.get(key, False))
        widgets["reset"].setEnabled(override)
        widgets["reset"].setToolTip(
            "Esta altura é uma exceção da operação. Clique para voltar ao padrão do setup."
            if override else "Seguindo o padrão definido no Setup."
        )

    def _on_height_reset(self, key: str) -> None:
        if self._loading or self._syncing_heights:
            return
        self._height_overrides[key] = False
        self._height_face_data.pop(key, None)
        spec = self._setup_height_defaults()[key]
        widgets = self._height_widgets[key]
        self._syncing_heights = True
        try:
            self._set_combo(widgets["from"], spec["from"])
            widgets["offset"].blockSignals(True)
            widgets["offset"].setValue(float(spec.get("offset", 0.0)))
            widgets["offset"].blockSignals(False)
            if spec.get("from") == "face" and isinstance(spec.get("face_ref"), (list, tuple)) and len(spec["face_ref"]) == 2:
                ref = [str(spec["face_ref"][0]), str(spec["face_ref"][1])]
                obj = self._doc.getObject(ref[0]) if hasattr(self._doc, "getObject") else None
                label = f"{getattr(obj, 'Label', ref[0])} · {ref[1]}"
                self._height_face_data[key] = {"ref": ref, "face_z": float(spec.get("face_z", 0.0) or 0.0), "label": label}
                self._set_height_face_text(widgets["from"], label)
            else:
                self._set_height_face_text(widgets["from"], None)
        finally:
            self._syncing_heights = False
        self._apply_height_reset_state(key)
        self._on_changed()

    def _on_wire_add_pass(self) -> None:
        r = self.wire_pass_table.rowCount()
        self.wire_pass_table.insertRow(r)
        self.wire_pass_table.setItem(r, 0, QtWidgets.QTableWidgetItem("0.0"))
        self.wire_pass_table.setItem(r, 1, QtWidgets.QTableWidgetItem(str(int(self.wire_offset_number_spin.value()) + r)))
        self.wire_pass_table.setItem(r, 2, QtWidgets.QTableWidgetItem(self.wire_condition_edit.text() or "C1"))
        self.wire_pass_table.setItem(r, 3, QtWidgets.QTableWidgetItem(str(self.wire_feed_spin.value())))
        self.wire_pass_table.setItem(r, 4, QtWidgets.QTableWidgetItem("0"))
        self._on_changed()

    def _wire_pass_table_rows(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for r in range(self.wire_pass_table.rowCount()):
            def cell(c: int) -> str:
                it = self.wire_pass_table.item(r, c)
                return it.text().strip() if it is not None else ""
            try:
                rows.append({
                    "offset": float(cell(0) or 0.0),
                    "d_number": int(float(cell(1) or 0)),
                    "condition": cell(2) or "C1",
                    "feed": max(0.01, float(cell(3) or 6.0)),
                    "skim": cell(4).lower() in ("1", "true", "sim", "yes"),
                })
            except (TypeError, ValueError):
                continue
        return rows

    def _collect_params(self) -> dict[str, Any]:
        heights = {}
        for key, widgets in self._height_widgets.items():
            entry = {
                "from": str(widgets["from"].currentData()),
                "offset": float(widgets["offset"].value()),
                "override": bool(self._height_overrides.get(key, False)),
            }
            if entry["from"] == "face":
                face = self._height_face_data.get(key)
                if face is not None:
                    entry["face_ref"] = list(face["ref"])
                    entry["face_z"] = float(face["face_z"])
            heights[key] = entry
        direction_value = str(self.direction_combo.currentData())
        if uses_boundary_list(self._kind()):
            # Desbaste (Adaptive 2D e Cavidade 2D) usa sempre concordante
            # (climb); não é permitido alternar concordante/discordante.
            direction_value = "climb"
        params = {
            "geometry": {
                "side": str(self.side_combo.currentData()),
                "boundary_side": str(self.boundary_side_combo.currentData() or "inside"),
                "direction": direction_value,
                "compensation": str(self.compensation_combo.currentData()),
                "boundary_mode": (("selection" if self._contour_refs() else "stock")
                                  if self._kind() in SIDE_BOUNDARY_3D_KINDS
                                  else str(self.boundary_mode_combo.currentData())),
                "tool_position": ("inside" if self._kind() in SIDE_BOUNDARY_3D_KINDS
                                  else str(self.tool_position_combo.currentData())),
                "boundary_offset": (0.0 if self._kind() in SIDE_BOUNDARY_3D_KINDS
                                    else float(self.boundary_offset_spin.value())),
            },
            "cutting": {
                "preset": self.preset_edit.text().strip() or "Padrão",
                "rpm": int(self.rpm_spin.value()),
                "speed_mode": str(self.speed_mode_combo.currentData() or "rpm"),
                "surface_speed": float(self.surface_speed_spin.value()),
                "material": str((self._selected_tool_cutting_row(self._get_tool_data() or {}) or {}).get("material", "")),
                "feed_per_tooth": float(self.fz_spin.value()),
                "plunge_feed": float(self.plunge_feed_spin.value()),
                "ramp_feed": float(self.ramp_feed_spin.value()),
                "lead_in_feed": float(self.lead_in_feed_spin.value()),
                "lead_out_feed": float(self.lead_out_feed_spin.value()),
                "retract_feed": float(self.retract_feed_spin.value()),
                "transition_feed": float(self.transition_feed_spin.value()),
                "coolant": str(self.coolant_combo.currentData()),
            },
            "heights": heights,
            "passes": {
                "multiple_depths": bool(self.multiple_depths_check.isChecked()),
                "max_stepdown": float(self.max_stepdown_spin.value()),
                "stepover": float(self.stepover_spin.value()),
                "stepover_min": float(self.stepover_min_spin.value()),
                "stepover_max": float(self.stepover_max_spin.value()),
                "pocket_pattern": str(self.pocket_pattern_combo.currentData()),
                "rough_pattern": str(self.rough_pattern_combo.currentData() or "adaptive"),
                "pocket_start": str(self.pocket_start_combo.currentData()),
                "pocket_angle": float(self.pocket_angle_spin.value()),
                "stock_to_leave_radial": float(self.stock_radial_spin.value()),
                "stock_to_leave_axial": float(self.stock_axial_spin.value()),
                "finish_passes": int(self.finish_passes_spin.value()),
                "finish_stepover": float(self.finish_stepover_spin.value()),
                "bottom_finish_passes": int(self.bottom_finish_passes_spin.value()),
                "spring_pass": bool(self.spring_pass_check.isChecked()),
                "radial_rough_passes": int(self.radial_rough_passes_spin.value()),
                "radial_rough_stepover": float(self.radial_rough_stepover_spin.value()),
                "depth_order": str(self.depth_order_combo.currentData()),
                "tolerance": float(self.tolerance_spin.value()),
                "smoothing": int(self.smoothing_spin.value()),
                "tabs": bool(self.tabs_check.isChecked()),
                "tab_mode": str(self.tab_mode_combo.currentData()),
                "tab_count": int(self.tab_count_spin.value()),
                "tab_positions": self.tab_positions_edit.text(),
                "tab_width": float(self.tab_width_spin.value()),
                "tab_height": float(self.tab_height_spin.value()),
                "tab_angle": float(self.tab_angle_spin.value()),
                "tab_shape": str(self.tab_shape_combo.currentData()),
                "taper_angle": float(self.taper_angle_spin.value()),
                "chamfer_width": float(self.chamfer_width_spin.value()),
                "chamfer_tip_offset": float(self.chamfer_tip_offset_spin.value()),
                "open_extension_start": float(self.open_ext_start_spin.value()),
                "open_extension_end": float(self.open_ext_end_spin.value()),
                "rest_machining": bool(self.rest_machining_check.isChecked()),
                "rest_tool_diameter": float(self.rest_tool_diameter_spin.value()),
                "finish_depth": float(self.finish_depth_spin.value()),
                "finish_depth_passes": int(self.finish_depth_passes_spin.value()),
                "pocket_corner_radius": float(self.pocket_corner_radius_spin.value()),
                "adaptive_min_radius": float(self.adaptive_min_radius_spin.value()),
                "flat_area_detection": bool(self.flat_area_detection_check.isChecked()),
                "pre_drill_entry": bool(self.pre_drill_entry_check.isChecked()),
                "pre_drill_depth": float(self.pre_drill_depth_spin.value()),
                "bore_diameter": float(self.bore_diameter_spin.value()),
                "bore_pitch": float(self.bore_pitch_spin.value()),
                "bore_pitch_mode": str(self.bore_pitch_mode_combo.currentData() or "pitch"),
                "bore_ramp_angle": float(self.bore_ramp_angle_spin.value()),
                "bore_direction": str(self.bore_direction_combo.currentData() or "climb"),
                "bore_bottom_pass": bool(self.bore_bottom_pass_check.isChecked()),
                "bore_depth": float(self.bore_depth_spin.value()),
                "circle_mode": str(self.circle_mode_combo.currentData()),
                "circle_descent": str(self.circle_descent_combo.currentData() or "levels"),
                "circle_diameter": float(self.circle_diameter_spin.value()),
                "circle_offset": float(self.circle_offset_spin.value()),
                "thread_mode": str(self.thread_mode_combo.currentData()),
                "thread_diameter": float(self.thread_diameter_spin.value()),
                "thread_pitch": float(self.thread_pitch_spin.value()),
                "thread_starts": int(self.thread_starts_spin.value()),
                "trace_offset": float(self.trace_offset_spin.value()),
                "engrave_depth": float(self.engrave_depth_spin.value()),
                "engrave_passes": int(self.engrave_passes_spin.value()),
                "engrave_width": float(self.engrave_width_spin.value()),
                "adaptive_load": float(self.adaptive_load_spin.value()),
                "stock_3d": float(self.stock_3d_spin.value()),
                "waterline_min_slope": float(self.waterline_min_slope_spin.value()),
                "waterline_max_slope": float(self.waterline_max_slope_spin.value()),
                "rough_stepover": float(self.rough_stepover_spin.value()),
                "scallop_height": float(self.scallop_height_spin.value()),
                "steep_angle": float(self.steep_angle_spin.value()),
                "pencil_min_angle": float(self.pencil_min_angle_spin.value()),
                "pencil_depth": float(self.pencil_depth_spin.value()),
                "rest_previous_diameter": float(self.rest_previous_diameter_spin.value()),
                "rest_threshold": float(self.rest_threshold_spin.value()),
                "lathe_profile_start_ext": float(self.lathe_profile_start_ext_spin.value()),
                "lathe_profile_end_ext": float(self.lathe_profile_end_ext_spin.value()),
                "lathe_hole_depth": float(self.lathe_hole_depth_spin.value()),
                "lathe_groove_z": float(self.lathe_groove_z_spin.value()),
                "lathe_groove_width": float(self.lathe_groove_width_spin.value()),
                "lathe_groove_depth": float(self.lathe_groove_depth_spin.value()),
                "lathe_groove_overlap": float(self.lathe_groove_overlap_spin.value()) / 100.0,
                "lathe_groove_peck_depth": float(self.lathe_groove_peck_spin.value()),
                "lathe_groove_finish": bool(self.lathe_groove_finish_check.isChecked()),
                "lathe_partoff_z": float(self.lathe_partoff_z_spin.value()),
                "lathe_partoff_feed_reduction": float(self.lathe_partoff_feed_red_spin.value()) / 100.0,
                "lathe_thread_length": float(self.lathe_thread_length_spin.value()),
                "lathe_thread_clearance": float(self.lathe_thread_clearance_spin.value()),
                "lathe_thread_finish_passes": int(self.lathe_thread_finish_spin.value()),
                "lathe_thread_chamfer": int(self.lathe_thread_chamfer_spin.value()),
                "lathe_thread_spring_passes": int(self.lathe_thread_spring_spin.value()),
                "pass_direction": str(self.pass_direction_combo.currentData()),
                "face_pattern": str(self.face_pattern_combo.currentData()),
                "face_start": str(self.face_start_combo.currentData()),
                "pass_mode": str(self.pass_mode_combo.currentData()),
                "pass_angle": float(self.pass_angle_spin.value()),
                "stock_extension": float(self.stock_extension_spin.value()),
                "blank_distance": float(self.blank_distance_spin.value()),
                "floor_stock": float(self.floor_stock_spin.value()),
                "wall_stock": float(self.wall_stock_spin.value()),
                "drill_template": str(self.drill_template_combo.currentData()),
                "drill_cycle": str(self.drill_cycle_combo.currentData()),
                "drill_order": str(self.drill_order_combo.currentData()),
                "drill_return_plane": str(self.drill_return_plane_combo.currentData()),
                "dwell_time": float(self.dwell_spin.value()),
                "ream_allowance": float(self.ream_allowance_spin.value()),
                "counterbore_diameter": float(self.counterbore_diameter_spin.value()),
                "counterbore_depth": float(self.counterbore_depth_spin.value()),
                "spot_depth": float(self.spot_depth_spin.value()),
                "bore_shift": float(self.bore_shift_spin.value()),
                "bore_shift_dir": str(self.bore_shift_dir_combo.currentData() or "-X"),
                "peck_depth": float(self.peck_depth_spin.value()),
                "chip_break_retract": float(self.chip_break_retract_spin.value()),
                "drill_tip_through": bool(self.drill_tip_through_check.isChecked()),
                "drill_breakthrough": float(self.drill_breakthrough_spin.value()),
                "wire_diameter": float(self.wire_diameter_spin.value()),
                "wire_gap": float(self.wire_gap_spin.value()),
                "wire_stock": float(self.wire_stock_spin.value()),
                "wire_compensation": str(self.wire_compensation_combo.currentData()),
                "wire_offset_number": int(self.wire_offset_number_spin.value()),
                "wire_condition": self.wire_condition_edit.text().strip() or "C1",
                "wire_feed": float(self.wire_feed_spin.value()),
                "wire_skim_passes": int(self.wire_skim_passes_spin.value()),
                "wire_skim_offset": float(self.wire_skim_offset_spin.value()),
                "wire_alternate_skim": bool(self.wire_alternate_check.isChecked()),
                "wire_passes": self._wire_pass_table_rows(),
                "wire_taper_angle": float(self.wire_taper_angle_spin.value()),
                "wire_taper_mode": str(self.wire_taper_mode_combo.currentData()),
                "wire_taper_reference": str(self.wire_taper_ref_combo.currentData()),
                "wire_corner_treatment": str(self.wire_corner_treatment_combo.currentData()),
                "wire_max_angle": float(self.wire_max_angle_spin.value()),
                "wire_entry_type": str(self.wire_entry_type_combo.currentData()),
                "wire_entry_radius": float(self.wire_entry_radius_spin.value()),
                "wire_bridge": bool(self.wire_bridge_check.isChecked()),
                "wire_bridge_length": float(self.wire_bridge_length_spin.value()),
                "wire_bridge_stop": str(self.wire_bridge_stop_combo.currentData()),
                "wire_nocore_stepover": float(self.wire_nocore_stepover_spin.value()),
                "wire_nocore_max_passes": int(self.wire_nocore_max_passes_spin.value()),
            },
            "linking": {
                "lead_in_type": str(self.lead_in_combo.currentData()),
                "lead_in_size": float(self.lead_in_size_spin.value()),
                "lead_out_type": (
                    str(self.lead_in_combo.currentData())
                    if self.lead_out_same_check.isChecked()
                    else str(self.lead_out_combo.currentData())
                ),
                "lead_out_size": float(self.lead_out_size_spin.value()),
                "overlap": float(self.overlap_spin.value()),
                "ramp_type": str(self.ramp_combo.currentData()),
                "ramp_angle": float(self.ramp_angle_spin.value()),
                "ramp_length": float(self.ramp_length_spin.value()),
                "helix_diameter": float(self.helix_diameter_spin.value()),
                "every_pass": bool(self.every_pass_check.isChecked()),
                "lead_out_same_as_in": bool(self.lead_out_same_check.isChecked()),
                "lead_in_sweep_angle": float(self.lead_in_sweep_spin.value()),
                "lead_out_sweep_angle": float(self.lead_out_sweep_spin.value()),
                "lead_vertical": bool(self.lead_vertical_check.isChecked()),
                "keep_down": bool(self.keep_down_check.isChecked()),
                "collision_tool_model": bool(self.collision_tool_model_check.isChecked()),
                "keep_down_distance": float(self.keep_down_distance_spin.value()),
                "keep_down_lift": float(self.keep_down_lift_spin.value()),
                "retract_policy": str(self.retract_policy_combo.currentData()),
                "safe_distance": float(self.safe_distance_spin.value()),
                "entry": self._collect_point_params("entry"),
                "exit": self._collect_point_params("exit"),
            },
        }
        return op.merge_parameters(params)
