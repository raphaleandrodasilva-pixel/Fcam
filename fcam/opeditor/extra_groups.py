"""Grupos de geometria extra (usinar/evitar/paredes/limite)."""

from __future__ import annotations

from .common import (  # noqa: F401
    Any,
    EXTRA_GEOMETRY_GROUPS,
    QtCore,
    extra_groups_for_kind,
    machining_groups_for_kind,
    uses_boundary_list,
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

    def _remove_geometry_item_in(self, list_widget: Any) -> None:
        info = self._selected_item_in(list_widget)
        if info is None:
            return
        group, idx, _ref = info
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
