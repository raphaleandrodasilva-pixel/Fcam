"""Referências de geometria, listas, direção de contorno e visibilidade por tipo."""

from __future__ import annotations

from .common import (  # noqa: F401
    Any,
    CHECK_SIDE_LABELS,
    EXTRA_GEOMETRY_GROUPS,
    GEOMETRY_HELP_TEXTS,
    MACHINING_EXTRA_KEYS,
    MILLING_KINDS,
    QtCore,
    QtGui,
    QtWidgets,
    _ContourDirectionWidget,
    _uimsg,
    detect_same_diameter_holes,
    extra_groups_for_kind,
    op,
    operations,
    uses_boundary_list,
    uses_side_contours,
)


class GeometryListsMixin:
    """Referências de geometria, listas, direção de contorno e visibilidade por tipo."""

    # ------------------------------------------------- seleção de geometria
    def _kind(self) -> str:
        return str(self.kind_combo.currentData() or "")

    def _contour_refs(self) -> list[list[str]]:
        contour = self._geometry.get("contour") if isinstance(self._geometry, dict) else None
        refs = contour.get("refs") if isinstance(contour, dict) else []
        out: list[list[str]] = []
        for ref in refs or []:
            if isinstance(ref, (list, tuple)) and len(ref) == 2:
                out.append([str(ref[0]), str(ref[1])])
        return out

    def _stock_boundary_refs(self) -> list[list[str]]:
        sb = self._geometry.get("stock_boundary") if isinstance(self._geometry, dict) else None
        refs = sb.get("refs") if isinstance(sb, dict) else []
        out: list[list[str]] = []
        for ref in refs or []:
            if isinstance(ref, (list, tuple)) and len(ref) == 2:
                out.append([str(ref[0]), str(ref[1])])
        return out

    def _on_select_contour_button(self) -> None:
        self._select_target = "contour"
        self._extra_replace_index = None
        self._extra_replace_group = None
        self._on_select_contour()

    def _on_select_pocket_boundary(self) -> None:
        self._select_target = "stock_boundary"
        self._on_select_contour()

    def _on_clear_pocket_boundary(self) -> None:
        if isinstance(self._geometry, dict):
            self._geometry.pop("stock_boundary", None)
        self._refresh_geometry_list()
        self._update_geometry_info()
        self._on_changed()

    def _selection_refs(self) -> list[list[str]]:
        if self._kind() == "mill_drill":
            source = self._geometry.get("holes_source") if isinstance(self._geometry, dict) else None
            refs = source.get("refs") if isinstance(source, dict) else []
            out: list[list[str]] = []
            for ref in refs or []:
                if isinstance(ref, (list, tuple)) and len(ref) == 2:
                    out.append([str(ref[0]), str(ref[1])])
            return out
        return self._contour_refs()

    def _filtered_holes(self) -> tuple[list[dict[str, Any]], float, float, list[dict[str, Any]]]:
        holes = self._geometry.get("holes") if isinstance(self._geometry, dict) else []
        if not isinstance(holes, list):
            holes = []
        valid = [h for h in holes if isinstance(h, dict)]
        try:
            d_min = float(self.diameter_min_spin.value())
            d_max = float(self.diameter_max_spin.value())
        except Exception:
            d_min, d_max = 0.0, 1000.0
        if d_max < d_min:
            d_min, d_max = d_max, d_min
        selected = []
        for hole in valid:
            try:
                diameter = float(hole.get("diameter", 0.0))
            except (TypeError, ValueError):
                continue
            if d_min - 1e-6 <= diameter <= d_max + 1e-6:
                selected.append(hole)
        return selected, d_min, d_max, valid

    def _ref_display_text(self, ref: list[str]) -> tuple[str, bool]:
        obj_name, sub = str(ref[0]), str(ref[1])
        obj = self._doc.getObject(obj_name) if hasattr(self._doc, "getObject") else None
        if obj is None:
            return f"{obj_name}  ·  {sub}  (referência perdida)", False
        nm = str(getattr(obj, "Label", obj_name))
        return (nm if sub == "Sketch" else f"{nm}  ·  {sub}"), True

    def _contour_direction_kinds(self) -> bool:
        kind = self._kind()
        return kind == "mill_contour_2d" or kind.startswith("wire_")

    def _contour_direction_labels(self) -> tuple[bool, str, str]:
        kind = self._kind()
        if kind in ("mill_pocket_2d", "mill_adaptive"):
            side_label = op.BOUNDARY_SIDES.get(str(self.boundary_side_combo.currentData() or "inside"), "?")
        else:
            side_label = op.SIDES.get(str(self.side_combo.currentData() or "outside"), "?")
        direction_label = (
            "Concordante (fixo)" if uses_boundary_list(kind)
            else op.DIRECTIONS.get(str(self.direction_combo.currentData() or "climb"), "?")
        )
        return self._contour_rotation_clockwise(), side_label, direction_label

    def _attach_contour_direction_widget(self, list_w: Any, item: Any, text: str,
                                         foreground: Any = None) -> None:
        if not self._contour_direction_kinds():
            return
        widget = _ContourDirectionWidget(text, item, list_w, self._invert_contour_direction,
                                         foreground=foreground)
        cw, side_label, direction_label = self._contour_direction_labels()
        widget.set_direction(cw, side_label, direction_label)
        item.setSizeHint(QtCore.QSize(0, 31))
        list_w.setItemWidget(item, widget)

    def _refresh_contour_direction_widgets(self) -> None:
        if not hasattr(self, "extra_geometry_list") or not self._contour_direction_kinds():
            return
        cw, side_label, direction_label = self._contour_direction_labels()
        for i in range(self.extra_geometry_list.count()):
            item = self.extra_geometry_list.item(i)
            widget = self.extra_geometry_list.itemWidget(item)
            if isinstance(widget, _ContourDirectionWidget):
                widget.set_direction(cw, side_label, direction_label)

    def _invert_contour_direction(self) -> None:
        if self._loading:
            return
        current = str(self.direction_combo.currentData() or "climb")
        if uses_boundary_list(self._kind()):
            current_side = str(self.boundary_side_combo.currentData() or "inside")
            new_side = "outside" if current_side == "inside" else "inside"
            self.boundary_side_combo.blockSignals(True)
            self.boundary_side_combo.setCurrentIndex(max(0, self.boundary_side_combo.findData(new_side)))
            self.boundary_side_combo.blockSignals(False)
        else:
            new_value = "conventional" if current == "climb" else "climb"
            self._set_combo(self.direction_combo, new_value)
        self._refresh_contour_direction_widgets()
        self._update_arrow_button()
        self._refresh_selection_mini_bar()
        self._on_changed()

    def _refresh_geometry_list(self) -> None:
        # A lista mudou: o contorno rosa do item clicado deixa de valer.
        if not getattr(self, "_live_selecting", False):
            try:
                from .. import viewport as _vp
                _vp.clear_boundary_highlight(self._doc)
            except Exception:
                pass
        self._fill_machining_geometry_list()
        self._fill_avoid_geometry_list()
        self._update_geometry_info()

    def _refresh_extra_geometry_list(self) -> None:
        # Mantido como alias: atualiza as duas listas sem reentrar em _update_geometry_info.
        self._fill_machining_geometry_list()
        self._fill_avoid_geometry_list()

    def _fill_machining_geometry_list(self) -> None:
        if not hasattr(self, "extra_geometry_list"):
            return
        list_w = self.extra_geometry_list
        list_w.blockSignals(True)
        list_w.clear()
        kind = self._kind()
        if kind == "mill_drill":
            refs = self._selection_refs()
            selected, d_min, d_max, all_holes = self._filtered_holes()
            if not refs:
                item = QtWidgets.QListWidgetItem("Nenhuma face ou aresta selecionada para furação")
                item.setForeground(QtGui.QColor("#77889B"))
                list_w.addItem(item)
            elif not all_holes:
                item = QtWidgets.QListWidgetItem("Nenhum furo detectado na seleção (use face com furos internos ou aresta circular)")
                item.setForeground(QtGui.QColor("#A15C00"))
                list_w.addItem(item)
            elif not selected:
                item = QtWidgets.QListWidgetItem(
                    f"Nenhum furo na faixa Ø {d_min:.2f}–Ø {d_max:.2f} mm ({len(all_holes)} detectado(s))"
                )
                item.setForeground(QtGui.QColor("#A15C00"))
                list_w.addItem(item)
            else:
                all_list = self._geometry.get("holes") if isinstance(self._geometry, dict) else []
                for hole in selected:
                    text = self._drill_hole_text(hole)
                    if hole.get("label"):
                        text += f"   ({hole.get('label')})"
                    item = QtWidgets.QListWidgetItem(text)
                    idx = next((i for i, h in enumerate(all_list or []) if h is hole), -1)
                    ref = hole.get("ref")
                    if idx >= 0 and isinstance(ref, (list, tuple)) and len(ref) == 2:
                        item.setData(QtCore.Qt.UserRole, ("drill", idx, [str(ref[0]), str(ref[1])]))
                        item.setToolTip("Clique: destaca no modelo · Duplo clique: remover/trocar este furo")
                    list_w.addItem(item)
            list_w.blockSignals(False)
            group = str(self.extra_group_combo.currentData() or "primary") if hasattr(self, "extra_group_combo") else "primary"
            has = bool(refs) or bool(self._geometry.get("holes"))
            if hasattr(self, "extra_clear_btn"):
                self.extra_clear_btn.setEnabled(bool(has))
            if hasattr(self, "extra_auto_walls_check"):
                self.extra_auto_walls_check.setVisible(False)
            self._on_geometry_item_selection_changed()
            return

        count = 0
        # Geometria principal
        for idx, ref in enumerate(self._contour_refs()):
            target, ok = self._ref_display_text(ref)
            prefix_txt = "Pocket / Contour" if uses_boundary_list(kind) else (
                "Fronteira" if uses_side_contours(kind) else "Principal")
            if uses_side_contours(kind):
                found = self._adaptive_side_of_ref(ref)
                if found is not None:
                    gi, side = found
                    prefix_txt = f"{'Pocket / Contour' if uses_boundary_list(kind) else 'Fronteira'} {gi + 1}"
                    target = f"{target}  —  {op.BOUNDARY_SIDES.get(side, side)}"
                    off = self._boundary_offset_of_ref("adaptive_contours", ref)
                    if abs(off) > 1e-9:
                        target = f"{target}  ·  offset {off:+.2f} mm"
            item = QtWidgets.QListWidgetItem(f"{prefix_txt}: {target}")
            if not ok:
                item.setForeground(QtGui.QColor("#C0273A"))
            item.setData(QtCore.Qt.UserRole, ("primary", idx, [ref[0], ref[1]]))
            list_w.addItem(item)
            prefix = "Pocket / Contour" if uses_boundary_list(kind) else "Principal"
            self._attach_contour_direction_widget(list_w, item, f"{prefix}: {target}",
                                                  QtGui.QColor("#C0273A") if not ok else None)
            count += 1
        # Geometrias extras de usinagem (Cut Area / Paredes / Trim); Check fica no outro cartão.
        # Adaptive 2D tem apenas a seleção principal (sem combo de tipo).
        extra_keys = [] if uses_boundary_list(kind) else list(MACHINING_EXTRA_KEYS)
        for key in extra_keys:
            refs = self._extra_group_refs(key)
            block = self._geometry.get(key) if isinstance(self._geometry, dict) else None
            auto = bool(block.get("auto")) if isinstance(block, dict) else False
            short = EXTRA_GEOMETRY_GROUPS[key].split(" (")[0]
            for idx, ref in enumerate(refs):
                target, ok = self._ref_display_text(ref)
                item = QtWidgets.QListWidgetItem(f"{short}: {target}")
                if not ok:
                    item.setForeground(QtGui.QColor("#C0273A"))
                item.setData(QtCore.Qt.UserRole, (key, idx, [ref[0], ref[1]]))
                list_w.addItem(item)
                self._attach_contour_direction_widget(list_w, item, f"{short}: {target}",
                                                      QtGui.QColor("#C0273A") if not ok else None)
                count += 1
            if auto and not refs:
                item = QtWidgets.QListWidgetItem(f"{short}: automáticas (use Cut Area)")
                item.setForeground(QtGui.QColor("#77889B"))
                list_w.addItem(item)
        if count == 0:
            item = QtWidgets.QListWidgetItem("Nenhuma geometria selecionada")
            item.setForeground(QtGui.QColor("#77889B"))
            list_w.addItem(item)
        list_w.blockSignals(False)
        group = str(self.extra_group_combo.currentData() or "primary") if hasattr(self, "extra_group_combo") else "primary"
        if group == "primary":
            has = bool(self._selection_refs())
        else:
            block = self._geometry.get(group) if isinstance(self._geometry, dict) else None
            auto = bool(block.get("auto")) if isinstance(block, dict) else False
            has = bool(self._extra_group_refs(group)) or (group == "wall_geometry" and auto)
        if hasattr(self, "extra_clear_btn"):
            self.extra_clear_btn.setEnabled(bool(has))
        if hasattr(self, "extra_auto_walls_check"):
            self.extra_auto_walls_check.setVisible(group == "wall_geometry")
        self._on_geometry_item_selection_changed()

    def _boundary_offset_of_ref(self, where: str, ref: list[str]) -> float:
        """Offset adicional do grupo (adaptive_contours ou check.groups) que contém ``ref``."""
        geo = self._geometry if isinstance(self._geometry, dict) else {}
        if where == "check":
            block = geo.get("check")
            groups = block.get("groups") if isinstance(block, dict) else None
        else:
            groups = geo.get(where)
        key = [str(ref[0]), str(ref[1])]
        for item in groups if isinstance(groups, list) else []:
            if isinstance(item, dict) and key in [[str(r[0]), str(r[1])] for r in item.get("refs") or []]:
                try:
                    return float(item.get("offset", 0.0) or 0.0)
                except (TypeError, ValueError):
                    return 0.0
        return 0.0

    def _fill_avoid_geometry_list(self) -> None:
        if not hasattr(self, "avoid_geometry_list"):
            return
        list_w = self.avoid_geometry_list
        list_w.blockSignals(True)
        list_w.clear()
        refs = self._extra_group_refs("check")
        for idx, ref in enumerate(refs):
            target, ok = self._ref_display_text(ref)
            side = CHECK_SIDE_LABELS.get(self._check_side_of_ref(ref), "")
            off = self._boundary_offset_of_ref("check", ref)
            if abs(off) > 1e-9:
                side = f"{side}  ·  offset {off:+.2f} mm"
            item = QtWidgets.QListWidgetItem(f"Check: {target}  —  {side}")
            if not ok:
                item.setForeground(QtGui.QColor("#C0273A"))
            item.setData(QtCore.Qt.UserRole, ("check", idx, [ref[0], ref[1]]))
            list_w.addItem(item)
        if not refs:
            item = QtWidgets.QListWidgetItem("Nenhuma geometria a evitar definida")
            item.setForeground(QtGui.QColor("#77889B"))
            list_w.addItem(item)
        list_w.blockSignals(False)
        if hasattr(self, "avoid_clear_btn"):
            self.avoid_clear_btn.setEnabled(bool(refs))
        self._on_avoid_item_selection_changed()

    def _geometry_help_text(self) -> str:
        kind = self._kind()
        text = GEOMETRY_HELP_TEXTS.get(kind)
        if text:
            return text
        if str(kind).startswith("mill_3d_"):
            return GEOMETRY_HELP_TEXTS.get("mill_3d_parallel", "")
        if str(kind).startswith("wire_"):
            return GEOMETRY_HELP_TEXTS.get("wire_contour", "")
        return "Selecione a geometria da operação no modelo."

    def _on_geometry_help(self) -> None:
        try:
            _uimsg.information(
                self, f"Ajuda — {operations.op_type_label(self._kind())}", self._geometry_help_text()
            )
        except Exception:
            pass

    def _geometry_info_text(self) -> str:
        """Só mensagens reais de validação/status; textos tutoriais ficam na ajuda oculta."""
        kind = self._kind()
        if kind == "mill_drill":
            refs = self._selection_refs()
            if not refs:
                return ""
            selected, d_min, d_max, all_holes = self._filtered_holes()
            if not all_holes:
                return "A seleção não tem furos circulares detectáveis."
            if not selected:
                return (
                    f"{len(all_holes)} furo(s) detectado(s), mas nenhum na faixa Ø {d_min:.2f}–Ø {d_max:.2f} mm. "
                    "Ajuste o filtro de diâmetro."
                )
            return f"{len(selected)} de {len(all_holes)} furo(s) na faixa Ø {d_min:.2f}–Ø {d_max:.2f} mm."
        refs = self._selection_refs()
        if not refs:
            return ""
        return f"{len(refs)} elemento(s) selecionado(s)."

    @staticmethod
    def _set_row_visible(form: Any, field: Any, visible: bool) -> None:
        if form is None or field is None:
            return
        try:
            label = form.labelForField(field)
            if label is not None:
                label.setVisible(bool(visible))
        except Exception:
            pass
        try:
            field.setVisible(bool(visible))
        except Exception:
            pass

    def _update_kind_visibility(self) -> None:
        kind = self._kind()
        is_drill = kind == "mill_drill"
        is_face = kind == "mill_face"
        is_pocket = kind == "mill_pocket_2d"
        is_contour_like = kind in ("mill_contour_2d", "mill_chamfer_2d", "mill_slot")
        is_bore = kind == "mill_bore"
        is_circle = kind == "mill_circle"
        is_thread = kind == "mill_thread"
        is_trace = kind == "mill_trace"
        is_engrave = kind == "mill_engrave"
        is_adaptive = kind == "mill_adaptive"
        is_3d_parallel = kind == "mill_3d_parallel"
        is_3d_waterline = kind == "mill_3d_waterline"
        is_3d_roughing = kind == "mill_3d_roughing"
        is_3d_horizontal = kind == "mill_3d_horizontal"
        is_3d_scallop = kind == "mill_3d_scallop"
        is_3d_pencil = kind == "mill_3d_pencil"
        is_3d_rest = kind == "mill_3d_rest"
        is_3d = str(kind).startswith("mill_3d_")
        is_3d_spiral = kind == "mill_3d_spiral"
        is_3d_radial = kind == "mill_3d_radial"
        is_3d_ramp = kind == "mill_3d_ramp"
        is_3d_project = kind == "mill_3d_project"
        is_3d_pocket = kind == "mill_3d_pocket"
        is_3d_steep = kind == "mill_3d_steep_shallow"
        is_3d_new_step = is_3d_spiral or is_3d_radial or is_3d_ramp or is_3d_project or is_3d_steep
        is_lathe = kind.startswith("lathe_")
        is_wire = kind.startswith("wire_")
        is_lathe_face = kind == "lathe_face"
        is_lathe_profile = kind == "lathe_profile"
        is_lathe_bore = kind == "lathe_bore"
        is_lathe_drill = kind == "lathe_drill"
        is_lathe_groove = kind == "lathe_groove"
        is_lathe_partoff = kind == "lathe_partoff"
        is_lathe_thread = kind == "lathe_thread"
        gform = getattr(self, "_geometry_form", None)
        for attr, visible in (("side_combo", is_contour_like or is_wire),
                              # Cavidade/Adaptive: lado por contorno (na seleção) e sentido
                              # sempre concordante (desbaste), sem combos globais.
                              ("boundary_side_combo", False),
                              ("direction_combo", is_contour_like or is_circle or is_wire
                               or is_3d_parallel or is_3d_waterline or is_3d_horizontal or is_3d_scallop or is_3d_rest),
                              ("compensation_combo", is_contour_like),
                              # 3D: fronteira pelos contornos Dentro/Fora da lista (como no 2D).
                              ("boundary_mode_combo", is_face),
                              ("tool_position_combo", is_face),
                              ("boundary_offset_spin", is_face)):
            field = getattr(self, attr, None)
            self._set_row_visible(gform, field, visible)
            if field is not None:
                field.setEnabled(visible)
        pform = getattr(self, "_passes_form", None)
        _face_spiral = is_face and hasattr(self, "face_pattern_combo") and \
            str(self.face_pattern_combo.currentData() or "lines") == "spiral"
        self._set_row_visible(pform, getattr(self, "face_pattern_combo", None), is_face)
        self._set_row_visible(pform, getattr(self, "face_start_combo", None), _face_spiral)
        self._set_row_visible(pform, getattr(self, "pass_direction_combo", None), is_face and not _face_spiral)
        self._set_row_visible(pform, getattr(self, "pass_mode_combo", None), (is_face and not _face_spiral) or is_3d_parallel or is_3d_scallop or is_3d_horizontal or is_3d_rest)
        self._set_row_visible(pform, getattr(self, "stepover_spin", None), is_face or is_pocket or is_3d_parallel or is_3d_horizontal or is_3d_rest or is_3d_new_step)
        self._set_row_visible(pform, getattr(self, "stepover_min_spin", None), is_pocket)
        self._set_row_visible(pform, getattr(self, "stepover_max_spin", None), is_pocket)
        self._set_row_visible(pform, getattr(self, "pocket_pattern_combo", None), is_pocket)
        _pat = str(self.pocket_pattern_combo.currentData() or "offset") if hasattr(self, "pocket_pattern_combo") else "offset"
        _raster = _pat in ("zigzag", "parallel")
        _rough3d = is_3d_roughing or is_3d_pocket
        _rpat = str(self.rough_pattern_combo.currentData() or "adaptive") if hasattr(self, "rough_pattern_combo") else "adaptive"
        self._set_row_visible(pform, getattr(self, "rough_pattern_combo", None), _rough3d)
        self._set_row_visible(pform, getattr(self, "pocket_start_combo", None),
                              (is_pocket and not _raster) or (_rough3d and _rpat in ("offset", "spiral")))
        self._set_row_visible(pform, getattr(self, "pocket_angle_spin", None),
                              (is_pocket and _raster) or (_rough3d and _rpat in ("zigzag", "parallel")))
        self._set_row_visible(pform, getattr(self, "pass_angle_spin", None), (is_face and not _face_spiral) or is_3d_parallel or is_3d_scallop or is_3d_horizontal or is_3d_rest)
        self._set_row_visible(pform, getattr(self, "stock_extension_spin", None), is_face)
        for attr in ("blank_distance_spin", "floor_stock_spin"):
            self._set_row_visible(pform, getattr(self, attr, None), is_face)
        self._set_row_visible(pform, getattr(self, "wall_stock_spin", None), is_face or is_3d)
        for attr in ("stock_3d_spin", "tolerance_spin"):
            self._set_row_visible(pform, getattr(self, attr, None), is_3d)
        self._set_row_visible(pform, getattr(self, "rough_stepover_spin", None), is_3d_roughing or is_3d_pocket)
        for attr in ("waterline_min_slope_spin", "waterline_max_slope_spin"):
            self._set_row_visible(pform, getattr(self, attr, None), is_3d_waterline)
        self._set_row_visible(pform, getattr(self, "scallop_height_spin", None), is_3d_scallop)
        self._set_row_visible(pform, getattr(self, "steep_angle_spin", None), is_3d_steep)
        for attr in ("pencil_min_angle_spin", "pencil_depth_spin"):
            self._set_row_visible(pform, getattr(self, attr, None), is_3d_pencil)
        for attr in ("rest_previous_diameter_spin", "rest_threshold_spin"):
            self._set_row_visible(pform, getattr(self, attr, None), is_3d_rest)
        for attr in ("lathe_profile_start_ext_spin", "lathe_profile_end_ext_spin"):
            self._set_row_visible(pform, getattr(self, attr, None), is_lathe_profile or is_lathe_bore)
        self._set_row_visible(pform, getattr(self, "lathe_hole_depth_spin", None), is_lathe_drill)
        for attr in ("lathe_groove_z_spin", "lathe_groove_width_spin", "lathe_groove_depth_spin",
                     "lathe_groove_overlap_spin", "lathe_groove_peck_spin", "lathe_groove_finish_check"):
            self._set_row_visible(pform, getattr(self, attr, None), is_lathe_groove)
        for attr in ("lathe_partoff_z_spin", "lathe_partoff_feed_red_spin"):
            self._set_row_visible(pform, getattr(self, attr, None), is_lathe_partoff)
        for attr in ("lathe_thread_length_spin", "lathe_thread_clearance_spin",
                     "lathe_thread_finish_spin", "lathe_thread_chamfer_spin", "lathe_thread_spring_spin"):
            self._set_row_visible(pform, getattr(self, attr, None), is_lathe_thread)
        if hasattr(self, "lathe_trim_widget"):
            self.lathe_trim_widget.setVisible(is_lathe_profile or is_lathe_bore)
            self._refresh_lathe_trim_label()
        if hasattr(self, "pocket_boundary_widget"):
            # Retirado da interface: a lista de contornos Dentro/Fora já define a área.
            # Operações antigas com "stock_boundary" continuam sendo lidas pelo gerador.
            self.pocket_boundary_widget.setVisible(False)
            refs = self._stock_boundary_refs()
            if refs:
                self.pocket_boundary_label.setText(f"Fronteira do bruto: {len(refs)} elemento(s) selecionado(s)")
            else:
                self.pocket_boundary_label.setText("Fronteira do bruto: automática (bruto do setup)")
            self.clear_pocket_boundary_btn.setEnabled(bool(refs))
        self._set_row_visible(pform, getattr(self, "stock_radial_spin", None), is_contour_like or is_pocket or is_adaptive or is_lathe_profile or is_lathe_bore)
        self._set_row_visible(pform, getattr(self, "finish_passes_spin", None), is_contour_like or is_lathe_profile or is_lathe_bore)
        self._set_row_visible(pform, getattr(self, "finish_stepover_spin", None), is_contour_like)
        self._set_row_visible(pform, getattr(self, "radial_rough_passes_spin", None), is_contour_like)
        self._set_row_visible(pform, getattr(self, "radial_rough_stepover_spin", None), is_contour_like)
        self._set_row_visible(pform, getattr(self, "bottom_finish_passes_spin", None), is_contour_like or is_pocket)
        self._set_row_visible(pform, getattr(self, "spring_pass_check", None), is_contour_like or is_pocket)
        self._set_row_visible(pform, getattr(self, "depth_order_combo", None), is_pocket)
        # E7: tolerância e suavização uniformes também em torno/fio/furação.
        self._set_row_visible(pform, getattr(self, "tolerance_spin", None), True)
        self._set_row_visible(pform, getattr(self, "smoothing_spin", None), True)
        for attr in ("pre_drill_entry_check", "pre_drill_depth_spin"):
            self._set_row_visible(pform, getattr(self, attr, None),
                                  is_contour_like or is_pocket or is_adaptive)
        for attr in ("chamfer_width_spin", "chamfer_tip_offset_spin"):
            self._set_row_visible(pform, getattr(self, attr, None), kind == "mill_chamfer_2d")
        for attr in ("taper_angle_spin", "tabs_check", "tab_mode_combo", "tab_count_spin",
                     "tab_positions_edit", "tab_width_spin", "tab_height_spin", "tab_angle_spin",
                     "tab_shape_combo"):
            self._set_row_visible(pform, getattr(self, attr, None), is_contour_like)
        for attr in ("rest_machining_check", "rest_tool_diameter_spin"):
            self._set_row_visible(pform, getattr(self, attr, None),
                                  is_contour_like or is_pocket or is_adaptive or is_3d)
        for attr in ("finish_depth_spin", "finish_depth_passes_spin"):
            self._set_row_visible(pform, getattr(self, attr, None),
                                  is_face or is_pocket or is_contour_like or is_adaptive or is_3d)
        self._set_row_visible(pform, getattr(self, "pocket_corner_radius_spin", None), is_pocket)
        self._set_row_visible(pform, getattr(self, "adaptive_min_radius_spin", None), is_adaptive)
        self._set_row_visible(pform, getattr(self, "flat_area_detection_check", None),
                              is_pocket or is_adaptive)
        self._set_row_visible(pform, getattr(self, "open_ext_widget", None), is_contour_like)
        self._set_row_visible(pform, getattr(self, "drill_cycle_combo", None), is_drill)
        self._set_row_visible(pform, getattr(self, "drill_return_plane_combo", None), is_drill)
        self._set_row_visible(pform, getattr(self, "peck_depth_spin", None), is_drill)
        self._set_row_visible(pform, getattr(self, "chip_break_retract_spin", None), is_drill)
        self._set_row_visible(pform, getattr(self, "drill_tip_through_check", None), is_drill)
        self._set_row_visible(pform, getattr(self, "drill_breakthrough_spin", None), is_drill)
        for attr in ("drill_template_combo", "drill_template_save_btn", "drill_template_apply_btn",
                     "drill_template_edit_btn", "drill_order_combo"):
            self._set_row_visible(pform, getattr(self, attr, None), is_drill)
        self._set_row_visible(pform, getattr(self, "dwell_spin", None), is_drill or is_lathe_drill or is_lathe_groove)
        for attr in ("ream_allowance_spin", "counterbore_diameter_spin", "counterbore_depth_spin",
                     "spot_depth_spin", "bore_shift_spin", "bore_shift_dir_combo"):
            self._set_row_visible(pform, getattr(self, attr, None), is_drill)
        if hasattr(self, "peck_depth_spin") and is_drill:
            self._refresh_drill_cycle_widgets()
            self.drill_cycle_combo.setEnabled(True)
        circle_helix = is_circle and hasattr(self, "circle_descent_combo") and (
            str(self.circle_descent_combo.currentData() or "levels") == "helix")
        for attr in ("bore_diameter_spin", "bore_direction_combo", "bore_depth_spin"):
            self._set_row_visible(pform, getattr(self, attr, None), is_bore)
        # Passo/ângulo/volta no fundo servem ao Bore antigo e ao Circular helicoidal.
        for attr in ("bore_pitch_mode_combo", "bore_pitch_spin", "bore_ramp_angle_spin",
                     "bore_bottom_pass_check"):
            self._set_row_visible(pform, getattr(self, attr, None), is_bore or circle_helix)
        if is_bore or circle_helix:
            self._refresh_bore_widgets()
        for attr in ("circle_mode_combo", "circle_descent_combo", "circle_diameter_spin", "circle_offset_spin"):
            self._set_row_visible(pform, getattr(self, attr, None), is_circle)
        for attr in ("thread_mode_combo", "thread_diameter_spin", "thread_pitch_spin", "thread_starts_spin"):
            self._set_row_visible(pform, getattr(self, attr, None), is_thread or is_lathe_thread)
        self._set_row_visible(pform, getattr(self, "trace_offset_spin", None), is_trace)
        for attr in ("engrave_depth_spin", "engrave_passes_spin", "engrave_width_spin"):
            self._set_row_visible(pform, getattr(self, attr, None), is_engrave)
        self._set_row_visible(pform, getattr(self, "adaptive_load_spin", None), is_adaptive)
        # Só mostra na aba Ligações os campos que afetam a trajetória da estratégia.
        # Cavidade 2D não usa lead-in/lead-out (entra por rampa/ponto de entrada).
        lead_visible = (is_contour_like or is_circle or is_adaptive or is_3d or is_face)
        for group in (getattr(self, "_lead_in_group", None), getattr(self, "_lead_out_group", None)):
            if group is not None:
                group.setVisible(lead_visible)
        retract_group = getattr(self, "_retract_group", None)
        if retract_group is not None:
            retract_group.setVisible(not (is_lathe or is_wire))
        for w in getattr(self, "_link_feed_widgets", ()):
            self._set_tool_row_visible(w, not (is_lathe or is_wire))
        if hasattr(self, "_points_group"):
            self._points_group.setVisible(is_contour_like or is_drill or is_pocket or is_adaptive
                                          or is_3d_roughing or is_3d_pocket)
            area_kind = is_pocket or is_adaptive or is_3d_roughing or is_3d_pocket
            if is_drill:
                what = "da furação"
            elif area_kind:
                what = "da cavidade"
            else:
                what = "do contorno"
            # Cavidade/Adaptive só usam o ponto de entrada (a saída é o fim do desbaste).
            self._points_group.setTitle(
                f"Ponto de entrada {what}" if area_kind else f"Pontos de entrada e saída {what}"
            )
            for blk, word in ((getattr(self, "_entry_point_block", None), "entrada"),
                              (getattr(self, "_exit_point_block", None), "saída")):
                if blk is None:
                    continue
                blk.setTitle(f"Ponto de {word} {what}")
                hdr = getattr(blk, "_fcam_header", None)
                if hdr is not None:
                    hdr.setText(f"PONTO DE {word.upper()} {what.upper()}")
            if (is_3d_roughing or is_3d_pocket) and getattr(self, "_entry_point_block", None) is not None:
                self._points_group.setTitle("Pré-furo (ponto de entrada)")
                self._entry_point_block.setTitle("Pré-furo existente")
                hdr = getattr(self._entry_point_block, "_fcam_header", None)
                if hdr is not None:
                    hdr.setText("PRÉ-FURO EXISTENTE")
                self._entry_point_block._fcam_desc.setText(
                    "Indique onde já existe um furo (clique no 3D ou digite X/Y no WCS): em cada "
                    "nível a ferramenta desce reto nele, sem hélice. No modo automático entra em hélice. "
                    "O furo precisa chegar ao fundo do desbaste."
                )
            elif area_kind and getattr(self, "_entry_point_block", None) is not None:
                self._entry_point_block._fcam_desc.setText(
                    "Onde a ferramenta desce para começar o desbaste. Pode ficar fora do bloco "
                    "(clique no 3D ou digite X/Y no WCS): a descida usa o modo abaixo e só é "
                    "aplicada quando o caminho até o corte não atravessa a peça."
                )
            elif getattr(self, "_entry_point_block", None) is not None:
                self._entry_point_block._fcam_desc.setText(
                    "Onde a ferramenta começa o contorno (modo automático, X/Y/Z no WCS ou ponto clicado no modelo)."
                )
            if getattr(self, "_exit_point_block", None) is not None:
                self._exit_point_block.setVisible(not area_kind)
            self._refresh_adaptive_notes()
        if hasattr(self, "_ramp_group"):
            self._ramp_group.setVisible(is_contour_like or is_pocket or is_circle or is_adaptive
                                        or _face_spiral)
        ramp_form = getattr(self, "_ramp_form", None)
        if ramp_form is not None:
            self._set_row_visible(ramp_form, getattr(self, "helix_diameter_spin", None),
                                  is_contour_like or is_adaptive)
            self._set_row_visible(ramp_form, getattr(self, "every_pass_check", None),
                                  is_contour_like or is_pocket)
            # Adaptive: entrada sempre helicoidal (ângulo + diâmetro); sem comprimento.
            self._set_row_visible(ramp_form, getattr(self, "ramp_length_spin", None), not is_adaptive)
        if hasattr(self, "adaptive_ramp_note"):
            self.adaptive_ramp_note.setVisible(is_adaptive)
        if hasattr(self, "_keep_down_group"):
            self._keep_down_group.setVisible(
                is_contour_like or is_pocket
                or (is_3d and not is_3d_roughing and not is_3d_pencil)
            )
        try:
            self.tabs.setTabVisible(4, True)
        except Exception:
            pass
        # Drilling/Bore/Thread/Trace/Engrave não usam profundidades múltiplas nem sobremetal.
        circle_levels = is_circle and not circle_helix  # hélice não usa passo vertical
        depth_kinds = (is_face or is_pocket or is_contour_like or circle_levels or is_adaptive
                       or is_3d_waterline or is_3d_roughing or is_lathe_face or is_lathe_profile or is_lathe_bore)
        self._set_row_visible(pform, getattr(self, "multiple_depths_check", None),
                              is_face or is_pocket or is_contour_like or circle_levels or is_adaptive
                              or is_3d_waterline or is_3d_roughing or is_lathe_face)
        self._set_row_visible(pform, getattr(self, "max_stepdown_spin", None),
                              depth_kinds)
        self._set_row_visible(pform, getattr(self, "stock_axial_spin", None),
                              is_face or is_pocket or is_contour_like or is_circle or is_adaptive
                              or is_lathe_face or is_lathe_profile or is_lathe_bore)
        if hasattr(self, "wire_group"):
            self.wire_group.setVisible(is_wire)
        if hasattr(self, "wire_sync_widget"):
            show_sync = is_wire and kind == "wire_4axis"
            self.wire_sync_widget.setVisible(show_sync)
            if show_sync:
                self._refresh_wire_sync_label()
        if hasattr(self, "extra_geometry_widget"):
            self.extra_geometry_widget.setVisible(True)
            self._populate_extra_groups()
        if hasattr(self, "avoid_geometry_widget"):
            self.avoid_geometry_widget.setVisible("check" in extra_groups_for_kind(kind))
        self._update_arrow_button()

    def _update_geometry_info(self, *_args: Any) -> None:
        kind = self._kind()
        is_drill = kind == "mill_drill"
        has_geometry = bool(self._selection_refs()) or (is_drill and bool(self._geometry.get("holes")))
        if hasattr(self, "geometry_info"):
            info_text = self._geometry_info_text()
            self.geometry_info.setText(info_text)
            self.geometry_info.setVisible(bool(info_text))

        if hasattr(self, "select_contour_btn"):
            self.select_contour_btn.setEnabled(bool(kind in MILLING_KINDS or kind.startswith("wire_")))
            if is_drill:
                self.select_contour_btn.setText("Selecionar furos…")
            else:
                self.select_contour_btn.setText("Selecionar…")
            self.contour_list.setEnabled(True)
        if hasattr(self, "diameter_filter_widget"):
            self.diameter_filter_widget.setVisible(is_drill)
        if hasattr(self, "same_diameter_check"):
            self.same_diameter_check.setVisible(is_drill)
        self._update_kind_visibility()

    def _on_same_diameter_toggled(self, checked: bool) -> None:
        if self._loading or self._kind() != "mill_drill":
            return
        if not isinstance(self._geometry, dict):
            self._geometry = {}
        self._geometry["same_diameter"] = bool(checked)
        holes = self._geometry.get("holes") or []
        if checked and holes:
            try:
                diameter = float(holes[0].get("diameter", 0.0))
            except Exception:
                diameter = 0.0
            all_same = detect_same_diameter_holes(self._doc, diameter) if diameter > 0.0 else []
            if all_same:
                from ..toolpath import filter_excluded_holes
                self._geometry["holes"] = filter_excluded_holes(
                    all_same, self._geometry.get("holes_excluded"))
        self._refresh_geometry_list()
        self._on_changed()
