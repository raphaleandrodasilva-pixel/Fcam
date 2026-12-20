"""Grupos de geometria extra (usinar/evitar/paredes/limite)."""

from __future__ import annotations

import copy

from .common import (  # noqa: F401
    Any,
    CHECK_SIDE_LABELS,
    EXTRA_GEOMETRY_GROUPS,
    QtCore,
    QtWidgets,
    op,
    style_combo,
    extra_groups_for_kind,
    machining_groups_for_kind,
    uses_boundary_list,
    uses_side_contours,
)


class ExtraGroupsMixin:
    """Grupos de geometria extra (usinar/evitar/paredes/limite)."""

    def _populate_extra_groups(self) -> None:
        if not hasattr(self, "extra_group_combo"):
            return
        kind = self._kind()
        groups = machining_groups_for_kind(kind)
        cur = str(self.extra_group_combo.currentData() or "")
        self.extra_group_combo.blockSignals(True)
        self.extra_group_combo.clear()
        self.extra_group_combo.addItem("Geometria principal (contorno / face)", "primary")
        for key in groups:
            self.extra_group_combo.addItem(EXTRA_GEOMETRY_GROUPS[key], key)
        desired = cur
        if desired and self.extra_group_combo.findData(desired) < 0:
            desired = ""
        if not desired:
            desired = "primary"
        if kind == "mill_face" and cur in ("", "primary") and self.extra_group_combo.findData("cut_area") >= 0:
            desired = "cut_area"
        idx = self.extra_group_combo.findData(desired)
        self.extra_group_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.extra_group_combo.blockSignals(False)
        if kind == "mill_face" and self.extra_group_combo.findData("cut_area") >= 0:
            # Facear: só "onde usinar" (área de corte) e "onde evitar", como a Cavidade.
            self.extra_group_combo.blockSignals(True)
            self.extra_group_combo.setCurrentIndex(self.extra_group_combo.findData("cut_area"))
            self.extra_group_combo.blockSignals(False)
            self.extra_group_combo.setVisible(False)
            if hasattr(self, "extra_select_btn"):
                self.extra_select_btn.setText("Selecionar área a facear…")
                self.extra_select_btn.setToolTip(
                    "Opcional: faces ou sketch que limitam onde facear. Sem seleção, faceia todo o bruto.")
            if hasattr(self, "extra_clear_btn"):
                self.extra_clear_btn.setToolTip("Remover a área selecionada (volta a facear todo o bruto).")
        elif uses_boundary_list(kind):
            idx = self.extra_group_combo.findData("primary")
            if idx >= 0:
                self.extra_group_combo.blockSignals(True)
                self.extra_group_combo.setCurrentIndex(idx)
                self.extra_group_combo.blockSignals(False)
            self.extra_group_combo.setVisible(False)
            if hasattr(self, "extra_select_btn"):
                self.extra_select_btn.setText("Selecionar geometria…")
                self.extra_select_btn.setToolTip(
                    "Seleciona no modelo a face do fundo/cavidade, contorno fechado ou sketch."
                )
            if hasattr(self, "extra_clear_btn"):
                self.extra_clear_btn.setToolTip("Remover a geometria selecionada.")
        else:
            self.extra_group_combo.setVisible(bool(groups))
            if hasattr(self, "extra_select_btn"):
                self.extra_select_btn.setText("Selecionar…")
                self.extra_select_btn.setToolTip("Seleciona no modelo a geometria do tipo escolhido acima (usinar).")
            if hasattr(self, "extra_clear_btn"):
                self.extra_clear_btn.setToolTip("Remover a geometria do tipo escolhido acima.")
        key = "primary" if uses_boundary_list(kind) else str(self.extra_group_combo.currentData() or "primary")
        simple = uses_boundary_list(kind) or kind == "mill_face"
        if hasattr(self, "extra_auto_walls_check"):
            self.extra_auto_walls_check.setVisible(key == "wall_geometry" and not uses_boundary_list(kind))
        if hasattr(self, "avoid_geometry_widget"):
            self.avoid_geometry_widget.setVisible("check" in extra_groups_for_kind(kind))
        if hasattr(self, "avoid_title_label"):
            self.avoid_title_label.setText(
                "GEOMETRIAS A EVITAR" if simple else "GEOMETRIAS A EVITAR (Check / Avoid)"
            )
        self._fill_machining_geometry_list()
        self._fill_avoid_geometry_list()

    def _on_extra_group_changed(self, *_args: Any) -> None:
        key = str(self.extra_group_combo.currentData() or "primary")
        if hasattr(self, "extra_auto_walls_check"):
            self.extra_auto_walls_check.setVisible(key == "wall_geometry")
        self._fill_machining_geometry_list()
        self._fill_avoid_geometry_list()

    def _extra_group_refs(self, group: str) -> list[list[str]]:
        if not isinstance(self._geometry, dict):
            return []
        block = self._geometry.get(group)
        refs = block.get("refs") if isinstance(block, dict) else block
        out: list[list[str]] = []
        for ref in refs or []:
            if isinstance(ref, (list, tuple)) and len(ref) == 2:
                out.append([str(ref[0]), str(ref[1])])
        return out

    def _selected_item_in(self, list_widget: Any) -> tuple[str, int, list[str]] | None:
        if list_widget is None:
            return None
        item = list_widget.currentItem()
        if item is None:
            return None
        data = item.data(QtCore.Qt.UserRole)
        if not (isinstance(data, (list, tuple)) and len(data) == 3):
            return None
        try:
            return str(data[0]), int(data[1]), [str(data[2][0]), str(data[2][1])]
        except Exception:
            return None

    def _selected_extra_item(self) -> tuple[str, int, list[str]] | None:
        return self._selected_item_in(getattr(self, "extra_geometry_list", None))

    def _on_geometry_item_selection_changed(self) -> None:
        has_item = self._selected_item_in(getattr(self, "extra_geometry_list", None)) is not None
        for attr in ("extra_remove_item_btn", "extra_replace_item_btn"):
            btn = getattr(self, attr, None)
            if btn is not None:
                btn.setEnabled(bool(has_item))

    def _on_extra_item_selection_changed(self) -> None:
        self._on_geometry_item_selection_changed()

    def _on_avoid_item_selection_changed(self) -> None:
        has_item = self._selected_item_in(getattr(self, "avoid_geometry_list", None)) is not None
        for attr in ("avoid_remove_item_btn", "avoid_replace_item_btn"):
            btn = getattr(self, attr, None)
            if btn is not None:
                btn.setEnabled(bool(has_item))

    def _write_extra_group_refs(self, key: str, refs: list[list[str]]) -> None:
        if not isinstance(self._geometry, dict):
            self._geometry = {}
        old = self._geometry.get(key)
        auto = bool(old.get("auto")) if isinstance(old, dict) else False
        if refs or (key == "wall_geometry" and auto):
            self._geometry[key] = {"refs": [list(r) for r in refs], "auto": bool(auto and key == "wall_geometry")}
        else:
            self._geometry.pop(key, None)

    # ---- Furação: itens individuais da lista ---------------------------------
    def _build_drill_geometry(self, refs: list[list[str]]) -> dict[str, Any]:
        """Detecta os furos das refs respeitando os excluídos pelo usuário."""
        from ..toolpath import detect_holes, detect_same_diameter_holes, filter_excluded_holes
        old = self._geometry if isinstance(self._geometry, dict) else {}
        excluded = [list(k) for k in old.get("holes_excluded") or []]
        holes: list[dict[str, Any]] = []
        try:
            holes = detect_holes(self._doc, refs)
        except Exception as exc:
            self._set_status(f"Não foi possível detectar furos: {exc}", "warn")
        same = bool(getattr(self, "same_diameter_check", None) is not None
                    and self.same_diameter_check.isChecked())
        if same and holes:
            try:
                all_same = detect_same_diameter_holes(self._doc, float(holes[0].get("diameter", 0.0)))
                if all_same:
                    holes = all_same
            except Exception:
                pass
        holes = filter_excluded_holes(holes, excluded)
        geo: dict[str, Any] = {
            "holes_source": {"refs": [list(r) for r in refs]},
            "holes": holes,
            "diameter_min": float(self.diameter_min_spin.value()),
            "diameter_max": float(self.diameter_max_spin.value()),
            "same_diameter": same,
        }
        if excluded:
            geo["holes_excluded"] = excluded
        return geo

    def _drill_hole_at(self, idx: int) -> dict[str, Any] | None:
        holes = self._geometry.get("holes") if isinstance(self._geometry, dict) else None
        if isinstance(holes, list) and 0 <= idx < len(holes) and isinstance(holes[idx], dict):
            return holes[idx]
        return None

    def _drill_exclude_hole(self, idx: int) -> dict[str, Any] | None:
        """Tira o furo ``idx`` da lista e lembra dele para novas detecções."""
        from ..toolpath import hole_key
        hole = self._drill_hole_at(idx)
        if hole is None:
            return None
        self._geometry["holes"].pop(idx)
        try:
            key = list(hole_key(hole))
            excl = self._geometry.setdefault("holes_excluded", [])
            if key not in excl:
                excl.append(key)
        except (TypeError, ValueError):
            pass
        if not self._geometry["holes"]:
            # Sem furos restantes: limpa a seleção (senão a geração redetectaria tudo).
            self._geometry["holes_source"] = {"refs": []}
            self._geometry.pop("holes_excluded", None)
        return hole

    def _drill_hole_text(self, hole: dict[str, Any]) -> str:
        ctx = self._stock_context()
        ox, oy = float(ctx.get("origin_x", 0.0)), float(ctx.get("origin_y", 0.0))
        try:
            return (f"Ø {float(hole.get('diameter', 0.0)):.2f} mm  ·  "
                    f"X {float(hole.get('x', 0.0)) - ox:.2f}  Y {float(hole.get('y', 0.0)) - oy:.2f}")
        except (TypeError, ValueError):
            return str(hole)

    def _remove_drill_hole(self, idx: int) -> None:
        hole = self._drill_exclude_hole(idx)
        if hole is None:
            return
        self._refresh_geometry_list()
        self._update_geometry_info()
        self._on_changed()
        n = len(self._geometry.get("holes") or [])
        self._set_status(f"Furo {self._drill_hole_text(hole)} removido; {n} restante(s).", "info")

    def _replace_drill_hole(self, idx: int) -> None:
        backup = copy.deepcopy(self._geometry)
        hole = self._drill_exclude_hole(idx)
        if hole is None:
            return
        self._drill_replace_backup = backup
        self._refresh_geometry_list()
        self._update_geometry_info()
        self._select_target = "contour"
        self._extra_replace_index = None
        self._extra_replace_group = None
        self._on_select_contour()

    def _edit_drill_hole(self, idx: int) -> None:
        hole = self._drill_hole_at(idx)
        if hole is None:
            return
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle(f"Furo {idx + 1}")
        form = QtWidgets.QFormLayout(dlg)
        form.addRow("Furo:", QtWidgets.QLabel(self._drill_hole_text(hole)))
        if hole.get("label"):
            form.addRow("Origem:", QtWidgets.QLabel(str(hole.get("label"))))
        try:
            form.addRow("Z topo / fundo:", QtWidgets.QLabel(
                f"{float(hole.get('top_z', 0.0)):.2f} / {float(hole.get('bottom_z', 0.0)):.2f} mm (modelo)"))
        except (TypeError, ValueError):
            pass
        btns = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
        action = {"v": None}
        swap_btn = btns.addButton("Trocar geometria…", QtWidgets.QDialogButtonBox.ActionRole)
        del_btn = btns.addButton("Remover furo", QtWidgets.QDialogButtonBox.DestructiveRole)
        swap_btn.clicked.connect(lambda: (action.__setitem__("v", "swap"), dlg.accept()))
        del_btn.clicked.connect(lambda: (action.__setitem__("v", "del"), dlg.accept()))
        btns.rejected.connect(dlg.reject)
        form.addRow(btns)
        dlg.exec_()
        if action["v"] == "del":
            self._remove_drill_hole(idx)
        elif action["v"] == "swap":
            QtCore.QTimer.singleShot(0, lambda: self._replace_drill_hole(idx))

    def _remove_geometry_item_in(self, list_widget: Any) -> None:
        info = self._selected_item_in(list_widget)
        if info is None:
            return
        group, idx, _ref = info
        if group == "drill":
            self._remove_drill_hole(idx)
            return
        if group == "primary":
            refs = self._contour_refs()
            if 0 <= idx < len(refs):
                refs.pop(idx)
            contour_cfg = self._geometry.get("contour") if isinstance(self._geometry, dict) else None
            chain_mode = str(contour_cfg.get("chain_mode", "") or "") if isinstance(contour_cfg, dict) else ""
            self._set_contour_refs(refs, chain_mode=("open" if chain_mode == "open" else None))
            remaining = len(refs)
            label = "Geometria principal"
        else:
            refs = self._extra_group_refs(group)
            if 0 <= idx < len(refs):
                refs.pop(idx)
            self._write_extra_group_refs(group, refs)
            remaining = len(refs)
            label = EXTRA_GEOMETRY_GROUPS.get(group, group)
        self._extra_replace_index = None
        self._extra_replace_group = None
        self._refresh_geometry_list()
        self._on_changed()
        self._set_status(f"{label}: item removido; {remaining} restante(s).", "info")

    def _replace_geometry_item_in(self, list_widget: Any) -> None:
        info = self._selected_item_in(list_widget)
        if info is None:
            return
        group, idx, _ref = info
        if group == "drill":
            self._replace_drill_hole(idx)
            return
        if group == "primary":
            self._select_target = "contour"
        else:
            self._select_target = group
        self._extra_replace_index = idx
        self._extra_replace_group = group
        try:
            combo_group = "primary" if group == "primary" else group
            j = self.extra_group_combo.findData(combo_group)
            if j >= 0:
                self.extra_group_combo.blockSignals(True)
                self.extra_group_combo.setCurrentIndex(j)
                self.extra_group_combo.blockSignals(False)
        except Exception:
            pass
        self._on_select_contour()

    def _boundary_group_of_item(self, group: str, ref: list[str]) -> tuple[list[dict[str, Any]], int] | None:
        """Lista de grupos (com lado/offset) e índice do grupo que contém ``ref``."""
        key = [str(ref[0]), str(ref[1])]
        if group == "primary" and uses_side_contours(self._kind()):
            self._normalize_adaptive_contours()
            groups = self._geometry.get("adaptive_contours") if isinstance(self._geometry, dict) else None
        elif group == "check":
            block = self._geometry.get("check") if isinstance(self._geometry, dict) else None
            if not isinstance(block, dict):
                return None
            block["groups"] = self._check_side_groups()
            groups = block["groups"]
        else:
            return None
        for gi, item in enumerate(groups if isinstance(groups, list) else []):
            if isinstance(item, dict) and key in [[str(r[0]), str(r[1])] for r in item.get("refs") or []]:
                return groups, gi
        return None

    def _edit_geometry_item_in(self, list_widget: Any, item: Any = None) -> None:
        """Duplo clique na lista: edita lado (dentro/fora) e offset adicional da fronteira."""
        if list_widget is not None and item is not None:
            list_widget.setCurrentItem(item)
        info = self._selected_item_in(list_widget)
        if info is None:
            return
        group, _idx, ref = info
        if group == "drill":
            self._edit_drill_hole(_idx)
            return
        found = self._boundary_group_of_item(group, ref)
        if found is None:
            # Item sem lado/offset (ex.: paredes, cut area): duplo clique = substituir.
            self._replace_geometry_item_in(list_widget)
            return
        groups, gi = found
        entry = groups[gi]
        labels = CHECK_SIDE_LABELS if group == "check" else op.BOUNDARY_SIDES
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle(f"{'Geometria a evitar' if group == 'check' else 'Fronteira'} {gi + 1}")
        form = QtWidgets.QFormLayout(dlg)
        info_lbl = QtWidgets.QLabel(self._adaptive_group_label(entry.get("refs") or []))
        info_lbl.setWordWrap(True)
        form.addRow("Geometria:", info_lbl)
        side_combo = QtWidgets.QComboBox()
        for key, label in labels.items():
            side_combo.addItem(label, key)
        side_combo.setCurrentIndex(max(0, side_combo.findData(str(entry.get("side") or "inside"))))
        style_combo(side_combo)
        form.addRow("Lado:", side_combo)
        off_spin = QtWidgets.QDoubleSpinBox()
        off_spin.setRange(-100.0, 100.0)
        off_spin.setDecimals(2)
        off_spin.setSingleStep(0.1)
        off_spin.setSuffix(" mm")
        try:
            off_spin.setValue(float(entry.get("offset", 0.0) or 0.0))
        except (TypeError, ValueError):
            off_spin.setValue(0.0)
        off_spin.setToolTip("Offset adicional desta fronteira (mm): positivo afasta a ferramenta "
                            "da linha para o lado escolhido; negativo aproxima/ultrapassa.")
        form.addRow("Offset adicional:", off_spin)
        btns = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        swap_btn = btns.addButton("Trocar geometria…", QtWidgets.QDialogButtonBox.ActionRole)
        swap = {"on": False}
        swap_btn.clicked.connect(lambda: (swap.__setitem__("on", True), dlg.accept()))
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        form.addRow(btns)
        if dlg.exec_() != QtWidgets.QDialog.Accepted:
            return
        entry["side"] = str(side_combo.currentData() or "inside")
        entry["offset"] = float(off_spin.value())
        self._refresh_geometry_list()
        self._on_changed()
        if swap["on"]:
            # Abre a seleção no 3D já armada para trocar esta fronteira (depois
            # que o diálogo fechar).
            self._select_target = "check" if group == "check" else "contour"
            self._extra_replace_index = None
            self._extra_replace_group = None
            try:
                j = self.extra_group_combo.findData("check" if group == "check" else "primary")
                if j >= 0:
                    self.extra_group_combo.blockSignals(True)
                    self.extra_group_combo.setCurrentIndex(j)
                    self.extra_group_combo.blockSignals(False)
            except Exception:
                pass
            self._live_replace_group_index = gi
            QtCore.QTimer.singleShot(0, self._on_select_contour)

    def _highlight_geometry_item_in(self, list_widget: Any, item: Any = None) -> None:
        """Clique num item da lista: destaca no 3D a geometria dele (o grupo
        inteiro, quando a fronteira tem várias faces/arestas)."""
        if self._gui is None or getattr(self, "_live_selecting", False):
            return
        if list_widget is not None and item is not None:
            list_widget.setCurrentItem(item)
        info = self._selected_item_in(list_widget)
        if info is None:
            return
        group, _idx, ref = info
        refs: list[list[str]] = [ref]
        tool_side: str | None = None
        try:
            found = self._boundary_group_of_item(group, ref)
        except Exception:
            found = None
        if found is not None:
            groups, gi = found
            refs = [[str(r[0]), str(r[1])] for r in groups[gi].get("refs") or []] or [ref]
            side = str(groups[gi].get("side") or "inside")
            # Seta = lado da ferramenta. Evitar dentro → ferramenta fica fora.
            if group == "check":
                tool_side = "outside" if side == "inside" else "inside"
            else:
                tool_side = side
        # Contorno rosa da fronteira no 3D (como o contorno da trajetória).
        try:
            from .. import viewport as _vp
            if not _vp.show_boundary_highlight(self._doc, refs, tool_side):
                self._set_status("Não foi possível desenhar o contorno desta geometria.", "warn")
        except Exception as exc:
            self._set_status(f"Não foi possível destacar a geometria: {exc}", "warn")

    def _on_machining_item_clicked(self, item: Any) -> None:
        self._highlight_geometry_item_in(getattr(self, "extra_geometry_list", None), item)

    def _on_avoid_item_clicked(self, item: Any) -> None:
        self._highlight_geometry_item_in(getattr(self, "avoid_geometry_list", None), item)

    def _on_machining_item_double_clicked(self, item: Any) -> None:
        self._edit_geometry_item_in(getattr(self, "extra_geometry_list", None), item)

    def _on_avoid_item_double_clicked(self, item: Any) -> None:
        self._edit_geometry_item_in(getattr(self, "avoid_geometry_list", None), item)

    def _on_remove_machining_item(self) -> None:
        self._remove_geometry_item_in(getattr(self, "extra_geometry_list", None))

    def _on_replace_machining_item(self) -> None:
        self._replace_geometry_item_in(getattr(self, "extra_geometry_list", None))

    def _on_remove_avoid_item(self) -> None:
        self._remove_geometry_item_in(getattr(self, "avoid_geometry_list", None))

    def _on_replace_avoid_item(self) -> None:
        self._replace_geometry_item_in(getattr(self, "avoid_geometry_list", None))

    def _on_remove_extra_item(self) -> None:
        self._on_remove_machining_item()

    def _on_replace_extra_item(self) -> None:
        self._on_replace_machining_item()

    def _current_machining_group(self) -> str:
        if uses_boundary_list(self._kind()):
            return "primary"
        if not hasattr(self, "extra_group_combo"):
            return "primary"
        return str(self.extra_group_combo.currentData() or "primary")

    def _on_machining_select_clicked(self) -> None:
        group = self._current_machining_group()
        self._select_target = "contour" if group == "primary" else group
        self._extra_replace_index = None
        self._extra_replace_group = None
        self._on_select_contour()

    def _on_avoid_select_clicked(self) -> None:
        self._select_target = "check"
        self._extra_replace_index = None
        self._extra_replace_group = None
        self._on_select_contour()

    def _clear_machining_group(self) -> None:
        group = self._current_machining_group()
        if group == "primary":
            self._on_clear_contour()
            return
        self._extra_replace_index = None
        self._extra_replace_group = None
        if isinstance(self._geometry, dict):
            self._geometry.pop(group, None)
        self._refresh_geometry_list()
        self._on_changed()
        self._set_status(f"{EXTRA_GEOMETRY_GROUPS.get(group, group)}: grupo limpo.", "info")

    def _on_machining_clear_clicked(self) -> None:
        self._clear_machining_group()

    def _on_avoid_clear_clicked(self) -> None:
        self._extra_replace_index = None
        self._extra_replace_group = None
        if isinstance(self._geometry, dict):
            self._geometry.pop("check", None)
        self._refresh_geometry_list()
        self._on_changed()
        self._set_status("Geometrias a evitar: grupo limpo.", "info")

    def _on_select_extra_group(self) -> None:
        self._on_machining_select_clicked()

    def _on_extra_clear(self) -> None:
        self._clear_machining_group()

    def _geometry_group_refs_map(self) -> dict[str, list[list[str]]]:
        out = {"primary": self._selection_refs()}
        for key in EXTRA_GEOMETRY_GROUPS:
            out[key] = self._extra_group_refs(key)
        if isinstance(self._geometry, dict) and self._geometry.get("stock_boundary"):
            out["stock_boundary"] = self._stock_boundary_refs()
        return out

    def _on_select_contour(self) -> None:
        if self._gui is None or not hasattr(self._gui, "getMainWindow"):
            self._set_status("A seleção no viewport só está disponível na interface gráfica do FreeCAD.", "warn")
            return
        self._start_live_selection()
