"""Seleção ao vivo no viewport (contornos, lados, mini-barra)."""

from __future__ import annotations

from .common import (  # noqa: F401
    Any,
    CHECK_SIDE_LABELS,
    EXTRA_GEOMETRY_GROUPS,
    QtCore,
    SelectionMiniBar,
    auto_wall_refs,
    camdoc,
    copy,
    detect_holes,
    detect_same_diameter_holes,
    expand_chain_refs,
    resolve_chains,
    uses_boundary_list,
    uses_side_contours,
)


def _side_group(g: dict[str, Any], keep_none: bool = False) -> dict[str, Any]:
    """Cópia de um grupo de fronteira: refs, lado (dentro/fora) e offset adicional."""
    side = g.get("side")
    if side not in ("inside", "outside"):
        side = None if keep_none and side is None else "inside"
    try:
        offset = float(g.get("offset", 0.0) or 0.0)
    except (TypeError, ValueError):
        offset = 0.0
    return {"refs": [list(r) for r in g.get("refs") or []], "side": side, "offset": offset}


class LiveSelectionMixin:
    """Seleção ao vivo no viewport (contornos, lados, mini-barra)."""

    def _gui_selected_refs(self) -> list[list[str]]:
        refs: list[list[str]] = []
        if self._gui is None:
            return refs
        try:
            selection = self._gui.Selection.getSelectionEx()
        except Exception:
            return refs
        for sel in selection:
            obj = sel.Object
            if camdoc._is_tool(obj) or camdoc._is_setup(obj) or camdoc._is_operation(obj) or camdoc._is_job(obj):
                continue
            if getattr(obj, "Shape", None) is None:
                continue
            type_id = str(getattr(obj, "TypeId", ""))
            subs = [str(s) for s in (getattr(sel, "SubElementNames", []) or [])]
            if type_id.startswith("Sketcher::"):
                ref = [obj.Name, "Sketch"]
                if ref not in refs:
                    refs.append(ref)
                continue
            for sub in subs:
                if sub.startswith("Edge") or sub.startswith("Face"):
                    ref = [obj.Name, sub]
                    if ref not in refs:
                        refs.append(ref)
        return refs

    def _preload_gui_selection(self, refs: list[Any]) -> None:
        if self._gui is None:
            return
        try:
            self._gui.Selection.clearSelection()
        except Exception:
            pass
        for ref in refs or []:
            try:
                if isinstance(ref, (list, tuple)) and len(ref) == 2:
                    obj = self._doc.getObject(str(ref[0]))
                    if obj is not None:
                        self._gui.Selection.addSelection(obj, str(ref[1]))
            except Exception:
                pass

    def _dock_dialog_for_selection(self) -> None:
        try:
            mw = self._gui.getMainWindow() if self._gui is not None else None
            if mw is None:
                return
            mw_rect = mw.geometry()
            width = min(620, max(430, int(mw_rect.width() * 0.42)))
            height = max(420, min(int(self.height()), int(mw_rect.height()) - 90))
            self.resize(width, height)
            self.move(mw_rect.x() + mw_rect.width() - width - 12, mw_rect.y() + 56)
        except Exception:
            pass

    def _refresh_selection_mini_bar(self) -> None:
        mini = getattr(self, "_selection_mini", None)
        if mini is None:
            return
        try:
            if self._live_multi_contour:
                with_sides = self._live_group_has_sides()
                mini.set_items(
                    [self._adaptive_group_label(item["refs"]) for item in self._live_contour_groups],
                    "",
                    pending_label="Seleção atual",
                    sides=[item.get("side") for item in self._live_contour_groups]
                    if with_sides else None,
                    on_side_changed=self._on_live_contour_side_changed if with_sides else None,
                    offsets=[float(item.get("offset", 0.0) or 0.0) for item in self._live_contour_groups]
                    if with_sides else None,
                    on_offset_changed=self._on_live_contour_offset_changed if with_sides else None,
                    empty_hint=("Seleção ativa: clique no 3D na face, sketch ou linhas do contorno."
                                if getattr(self, "_live_armed", False) else None),
                    side_labels=CHECK_SIDE_LABELS if self._live_group == "check" else None,
                )
                self._update_live_buttons()
            else:
                mini.set_state(len(self._live_refs))
        except Exception:
            pass

    # ---------------------------------------------------- lado por contorno
    def _live_group_has_sides(self) -> bool:
        group = str(getattr(self, "_live_group", ""))
        if group == "check":
            return True  # evitar dentro / evitar fora
        return uses_side_contours(self._kind()) and group == "primary"

    def _check_side_groups(self) -> list[dict[str, Any]]:
        """Geometrias a evitar com o lado (evitar dentro/fora), coerentes com as refs."""
        refs = [[str(r[0]), str(r[1])] for r in self._extra_group_refs("check")
                if isinstance(r, (list, tuple)) and len(r) == 2]
        block = self._geometry.get("check") if isinstance(self._geometry, dict) else None
        saved = block.get("groups") if isinstance(block, dict) else None
        present = {tuple(r) for r in refs}
        groups: list[dict[str, Any]] = []
        used: set[tuple[str, str]] = set()
        for item in saved if isinstance(saved, list) else []:
            if not isinstance(item, dict):
                continue
            grefs = [[str(r[0]), str(r[1])] for r in item.get("refs") or []
                     if isinstance(r, (list, tuple)) and len(r) == 2
                     and tuple(map(str, r)) in present and tuple(map(str, r)) not in used]
            if grefs:
                groups.append(_side_group({**item, "refs": grefs}))
                used.update(tuple(r) for r in grefs)
        remaining = [r for r in refs if tuple(r) not in used]
        for group in self._adaptive_contour_groups(remaining):
            groups.append({"refs": group, "side": "inside"})
        return groups

    def _check_side_of_ref(self, ref: list[str]) -> str:
        block = self._geometry.get("check") if isinstance(self._geometry, dict) else None
        for item in (block.get("groups") if isinstance(block, dict) else None) or []:
            if isinstance(item, dict) and [str(ref[0]), str(ref[1])] in [
                [str(r[0]), str(r[1])] for r in item.get("refs") or []
            ]:
                return str(item.get("side") or "inside")
        return "inside"

    def _default_boundary_side(self) -> str:
        try:
            side = str(self.boundary_side_combo.currentData() or "inside")
        except Exception:
            side = "inside"
        return side if side in ("inside", "outside") else "inside"

    def _adaptive_side_groups(self) -> list[dict[str, Any]]:
        """Contornos do Adaptive com o lado de cada um, coerentes com a geometria.

        Mantém o lado dos contornos que continuam selecionados, descarta os que
        saíram e dá o lado padrão ("Lado da área usinada") aos novos.
        """
        geo = self._geometry if isinstance(self._geometry, dict) else {}
        refs = [[str(r[0]), str(r[1])] for r in self._contour_refs()
                if isinstance(r, (list, tuple)) and len(r) == 2]
        present = {tuple(r) for r in refs}
        groups: list[dict[str, Any]] = []
        used: set[tuple[str, str]] = set()
        saved = geo.get("adaptive_contours")
        for item in saved if isinstance(saved, list) else []:
            if not isinstance(item, dict):
                continue
            grefs = [[str(r[0]), str(r[1])] for r in item.get("refs") or []
                     if isinstance(r, (list, tuple)) and len(r) == 2
                     and tuple(map(str, r)) in present and tuple(map(str, r)) not in used]
            if not grefs:
                continue
            groups.append(_side_group({**item, "refs": grefs}))
            used.update(tuple(r) for r in grefs)
        remaining = [r for r in refs if tuple(r) not in used]
        default = self._default_boundary_side()
        for group in self._adaptive_contour_groups(remaining):
            groups.append({"refs": group, "side": default})
        return groups

    def _normalize_adaptive_contours(self) -> None:
        """Grava ``adaptive_contours`` (refs + lado) a partir da geometria atual."""
        if not isinstance(self._geometry, dict):
            return
        if not uses_side_contours(self._kind()):
            self._geometry.pop("adaptive_contours", None)
            return
        groups = self._adaptive_side_groups()
        if groups:
            self._geometry["adaptive_contours"] = groups
        else:
            self._geometry.pop("adaptive_contours", None)

    def _adaptive_side_of_ref(self, ref: list[str]) -> tuple[int, str] | None:
        saved = self._geometry.get("adaptive_contours") if isinstance(self._geometry, dict) else None
        for gi, item in enumerate(saved if isinstance(saved, list) else []):
            if isinstance(item, dict) and [str(ref[0]), str(ref[1])] in [
                [str(r[0]), str(r[1])] for r in item.get("refs") or []
            ]:
                return gi, str(item.get("side") or "inside")
        return None

    def _on_live_contour_side_changed(self, index: int, side: str) -> None:
        if not 0 <= int(index) < len(self._live_contour_groups):
            return
        self._live_contour_groups[int(index)]["side"] = side if side in ("inside", "outside") else "inside"
        self._apply_live_preview_refs(self._adaptive_live_refs(include_current=False))
        if [list(r) for r in self._live_contour_groups[int(index)]["refs"]] == self._live_highlight_refs:
            self._highlight_live_contour(int(index))
        self._update_live_buttons()

    def _on_live_contour_offset_changed(self, index: int, value: float) -> None:
        if not 0 <= int(index) < len(self._live_contour_groups):
            return
        self._live_contour_groups[int(index)]["offset"] = float(value)

    def _expand_adaptive_selection(self, refs: list[Any]) -> list[list[str]]:
        clean = [[str(r[0]), str(r[1])] for r in refs or []
                 if isinstance(r, (list, tuple)) and len(r) == 2]
        if not clean:
            return []
        try:
            return expand_chain_refs(self._doc, clean)
        except Exception:
            return clean

    def _adaptive_contour_groups(self, refs: list[Any]) -> list[list[list[str]]]:
        clean: list[list[str]] = []
        for ref in refs or []:
            if isinstance(ref, (list, tuple)) and len(ref) == 2:
                pair = [str(ref[0]), str(ref[1])]
                if pair not in clean:
                    clean.append(pair)
        if not clean:
            return []

        groups: list[list[list[str]]] = []
        edges: list[list[str]] = []
        for ref in clean:
            if ref[1].startswith("Edge"):
                edges.append(ref)
            else:
                groups.append([ref])
        if edges:
            try:
                chains = resolve_chains(self._doc, edges, origin_z=0.0, expand=False)
            except Exception:
                chains = []
            if chains:
                for chain in chains:
                    chain_refs = [
                        [str(ref[0]), str(ref[1])]
                        for ref in chain.get("refs", [])
                        if isinstance(ref, (list, tuple)) and len(ref) == 2
                    ]
                    if chain_refs:
                        groups.append(chain_refs)
            else:
                groups.extend([[ref] for ref in edges])
        return groups

    def _adaptive_group_label(self, group: list[list[str]]) -> str:
        if not group:
            return "Geometria"
        label, _ok = self._ref_display_text(group[0])
        edge_count = sum(1 for ref in group if str(ref[1]).startswith("Edge"))
        if edge_count > 1:
            return f"{label} (+{edge_count - 1} arestas)"
        return label

    def _adaptive_live_refs(self, *, include_current: bool = True) -> list[list[str]]:
        refs: list[list[str]] = []
        for item in self._live_contour_groups:
            for ref in item["refs"]:
                if ref not in refs:
                    refs.append(list(ref))
        if include_current:
            current = self._expand_adaptive_selection(self._live_refs)
            for ref in current:
                if ref not in refs:
                    refs.append(list(ref))
        return refs

    def _apply_live_preview_refs(self, refs: list[Any]) -> None:
        """Atualiza a geometria enquanto o usuário seleciona no viewport."""
        if not isinstance(self._geometry, dict):
            self._geometry = {}
        group = str(getattr(self, "_live_group", "primary") or "primary")
        clean = [[str(r[0]), str(r[1])] for r in (refs or [])
                 if isinstance(r, (list, tuple)) and len(r) == 2]
        if group == "stock_boundary":
            self._geometry["stock_boundary"] = {"refs": clean}
            self._refresh_geometry_list()
            self._update_geometry_info()
            self._on_changed()
            self._set_status(
                f"Fronteira do bruto: {len(clean)} elemento(s) selecionado(s).", "info"
            )
            return
        if group in EXTRA_GEOMETRY_GROUPS:
            auto = bool(getattr(self, "extra_auto_walls_check", None) is not None and
                        self.extra_auto_walls_check.isChecked())
            effective = list(clean)
            if group == "wall_geometry" and auto:
                seed = list(clean) or self._extra_group_refs("cut_area") or self._selection_refs()
                if seed:
                    try:
                        detected = auto_wall_refs(self._doc, seed)
                    except Exception:
                        detected = []
                    if detected:
                        effective = [[str(r[0]), str(r[1])] for r in detected]
            self._geometry[group] = {"refs": effective, "auto": bool(auto and group == "wall_geometry")}
            if group == "check" and getattr(self, "_live_selecting", False) and self._live_multi_contour:
                self._geometry[group]["groups"] = [
                    _side_group(g)
                    for g in self._live_contour_groups
                ]
            self._refresh_geometry_list()
            self._update_geometry_info()
            self._on_changed()
            label = EXTRA_GEOMETRY_GROUPS.get(group, group)
            self._set_status(f"{label}: {len(effective)} elemento(s) selecionado(s).", "info")
            return
        kind = self._kind()
        if kind == "mill_drill":
            self._geometry = self._build_drill_geometry(clean)
            holes = self._geometry.get("holes") or []
            self._refresh_geometry_list()
            self._update_geometry_info()
            self._on_changed()
            self._set_status(f"{len(holes)} furo(s) detectado(s).", "info")
            return
        if self._live_chain_mode == "open":
            expanded = clean
        else:
            try:
                expanded = [[str(r[0]), str(r[1])] for r in expand_chain_refs(self._doc, clean)]
            except Exception:
                expanded = clean
        contour_data: dict[str, Any] = {"refs": expanded}
        if self._live_chain_mode == "open":
            contour_data["chain_mode"] = "open"
        self._geometry["contour"] = contour_data
        if uses_boundary_list(kind) and self._live_group == "primary":
            if getattr(self, "_live_selecting", False) and self._live_multi_contour:
                self._geometry["adaptive_contours"] = [
                    _side_group(g)
                    for g in self._live_contour_groups
                ]
            self._normalize_adaptive_contours()
        if kind == "mill_face" and str(self.boundary_mode_combo.currentData()) != "selection":
            self._set_combo(self.boundary_mode_combo, "selection")
        self._refresh_geometry_list()
        self._update_geometry_info()
        self._on_changed()
        self._set_status(
            f"Seleção ao vivo: {len(expanded)} elemento(s). Conclua ou cancele na mini-barra.",
            "info",
        )

    def _poll_viewport_direction_action(self) -> None:
        """Clique na seta de sentido desenhada no viewport inverte o corte."""
        try:
            if not self.isVisible() or self._gui is None:
                return
            selection = self._gui.Selection.getSelection()
        except Exception:
            return
        for obj in selection or []:
            try:
                if bool(getattr(obj, "FcamInvertDirection", False)):
                    try:
                        self._gui.Selection.clearSelection()
                    except Exception:
                        pass
                    self._invert_contour_direction()
                    return
            except Exception:
                continue

    def _poll_live_selection(self) -> None:
        if not getattr(self, "_live_selecting", False):
            return
        refs = self._gui_selected_refs()
        if self._live_multi_contour and self._live_highlight_refs:
            highlighted = {tuple(ref) for ref in self._live_highlight_refs}
            refs = [ref for ref in refs if tuple(ref) not in highlighted]
        if self._live_multi_contour and not getattr(self, "_live_armed", False):
            # Seleção ainda não armada: cliques no 3D não entram na lista.
            self._live_refs = []
            return
        if refs != self._live_refs:
            self._live_refs = [list(r) for r in refs]
            if self._live_multi_contour and refs:
                # Armado pelo "+ Adicionar": o clique vira o próximo item da lista.
                self._add_live_contour()
                return
            preview_refs = self._adaptive_live_refs() if self._live_multi_contour else refs
            self._apply_live_preview_refs(preview_refs)
            self._refresh_selection_mini_bar()

    def _highlight_live_contour(self, index: int) -> None:
        if not self._live_selecting or not self._live_multi_contour:
            return
        if not 0 <= int(index) < len(self._live_contour_groups):
            return
        refs = [list(ref) for ref in self._live_contour_groups[int(index)]["refs"]]
        self._live_highlight_refs = refs
        self._live_refs = []
        try:
            self._gui.Selection.clearSelection()
            for obj_name, sub in refs:
                obj = self._doc.getObject(str(obj_name))
                if obj is not None:
                    self._gui.Selection.addSelection(obj, str(sub))
        except Exception as exc:
            self._live_highlight_refs = []
            self._set_status(f"Não foi possível destacar a geometria selecionada: {exc}", "warn")
            return
        self._apply_live_preview_refs(self._adaptive_live_refs(include_current=False))
        try:
            from .. import viewport as _vp
            side = self._live_contour_groups[int(index)].get("side")
            tool_side = None
            if side in ("inside", "outside"):
                tool_side = (("outside" if side == "inside" else "inside")
                             if self._live_group == "check" else side)
            _vp.show_boundary_highlight(self._doc, refs, tool_side)
        except Exception:
            pass

    def _live_missing_side(self) -> int | None:
        """Índice do contorno que ainda não tem Dentro/Fora escolhido."""
        if not self._live_group_has_sides():
            return None
        for i, item in enumerate(self._live_contour_groups):
            if item.get("side") not in ("inside", "outside"):
                return i
        return None

    def _arm_live_contour(self) -> None:
        """Botão "+ Adicionar": o próximo clique no 3D entra na lista."""
        if not self._live_selecting or not self._live_multi_contour:
            return
        missing = self._live_missing_side()
        if missing is not None:
            self._set_status(f"Escolha Dentro ou Fora do contorno {missing + 1} antes de adicionar outro.", "warn")
            return
        self._live_highlight_refs = []
        try:
            self._gui.Selection.clearSelection()
        except Exception:
            pass
        self._live_refs = []
        self._live_armed = True
        noun = "a geometria" if self._live_group == "check" else "o contorno"
        self._set_status(f"Clique no 3D para escolher {noun} (face, contorno de sketch ou linhas do Draft).", "info")
        self._refresh_selection_mini_bar()

    def _update_live_buttons(self) -> None:
        mini = getattr(self, "_selection_mini", None)
        if mini is None or not self._live_multi_contour:
            return
        item_label = "geometria" if self._live_group == "check" else "contorno"
        missing = self._live_missing_side()
        count = len(self._live_contour_groups)
        if getattr(self, "_live_armed", False):
            mini.set_add_state(False, f"Clique no 3D para escolher o {item_label}…" if item_label == "contorno"
                               else "Clique no 3D para escolher a geometria…")
        elif missing is not None:
            mini.set_add_state(False, f"+ Adicionar {item_label}",
                               f"Escolha Dentro ou Fora do contorno {missing + 1} primeiro.")
        else:
            mini.set_add_state(True, f"+ Adicionar {item_label}",
                               f"Ativa a seleção: o próximo clique no 3D entra na lista.")
        mini.set_state(count, count_text=f"{count} {item_label}(s)",
                       can_accept=bool(count) and missing is None and not getattr(self, "_live_armed", False))

    def _add_live_contour(self) -> None:
        if not self._live_selecting or not self._live_multi_contour:
            return
        pending = self._adaptive_contour_groups(self._expand_adaptive_selection(self._live_refs))
        if not pending:
            self._set_status("Selecione uma face, sketch ou contorno antes de adicionar.", "warn")
            return
        known = {
            tuple(ref)
            for item in self._live_contour_groups
            for ref in item["refs"]
        }
        added = 0
        for group in pending:
            if any(tuple(ref) in known for ref in group):
                continue
            entry: dict[str, Any] = {"refs": group}
            slot = getattr(self, "_live_replace_slot", None)
            if self._live_group_has_sides():
                # Pré-definido: usinar = ferramenta dentro; evitar = ferramenta fora
                # (evitar dentro). O usuário troca no combo da linha se quiser.
                entry["side"] = "inside"
                entry["offset"] = 0.0
                if slot is not None:
                    entry["side"] = slot[1].get("side") or "inside"
                    entry["offset"] = float(slot[1].get("offset", 0.0) or 0.0)
            if slot is not None:
                self._live_contour_groups.insert(min(slot[0], len(self._live_contour_groups)), entry)
                self._live_replace_slot = None
            else:
                self._live_contour_groups.append(entry)
            known.update(tuple(ref) for ref in group)
            added += 1
        self._live_highlight_refs = []
        try:
            self._gui.Selection.clearSelection()
        except Exception:
            pass
        self._live_refs = []
        if added:
            self._live_armed = False
        self._apply_live_preview_refs(self._adaptive_live_refs(include_current=False))
        self._refresh_selection_mini_bar()
        if added and self._live_group_has_sides():
            self._set_status(f"Contorno {len(self._live_contour_groups)} adicionado (lado pré-definido; troque na linha se precisar).", "info")
        elif added:
            noun = "geometria(s)" if self._live_group == "check" else "contorno(s)"
            self._set_status(f"{added} {noun} adicionado(s). Use + Adicionar para outro ou conclua.", "info")
        else:
            noun = "geometria" if self._live_group == "check" else "contorno"
            self._set_status(f"Essa {noun} já está na lista.", "warn")

    def _remove_live_contour(self) -> None:
        mini = self._selection_mini
        if not self._live_selecting or not self._live_multi_contour or mini is None:
            return
        item = mini.contours_list.currentItem()
        index = item.data(QtCore.Qt.UserRole) if item is not None else None
        if not isinstance(index, int) or not 0 <= index < len(self._live_contour_groups):
            return
        self._live_contour_groups.pop(index)
        self._live_highlight_refs = []
        try:
            self._gui.Selection.clearSelection()
        except Exception:
            pass
        mini.contours_list.clearSelection()
        self._apply_live_preview_refs(self._adaptive_live_refs())
        self._refresh_selection_mini_bar()
        noun = "geometria" if self._live_group == "check" else "contorno"
        self._set_status(f"{noun.title()} removido da lista.", "info")

    def _start_live_selection(self) -> None:
        if self._gui is None or not hasattr(self._gui, "getMainWindow"):
            self._set_status("A seleção no viewport só está disponível na interface gráfica do FreeCAD.", "warn")
            return
        if getattr(self, "_live_selecting", False):
            self._finish_live_selection(apply=True)
            return
        self._live_backup_geometry = copy.deepcopy(self._geometry if isinstance(self._geometry, dict) else {})
        self._live_target = str(getattr(self, "_select_target", "contour") or "contour")
        if self._live_target in EXTRA_GEOMETRY_GROUPS:
            self._live_group = self._live_target
        elif self._live_target == "stock_boundary":
            self._live_group = "stock_boundary"
        else:
            self._live_group = "primary"
        opts = self._selection_options_snapshot()
        self._live_chain_mode = str(opts.get("selection_mode") or "") or None
        if self._live_group == "stock_boundary":
            existing = self._stock_boundary_refs()
        elif self._live_group in EXTRA_GEOMETRY_GROUPS:
            existing = self._extra_group_refs(self._live_group)
        else:
            existing = self._selection_refs() if self._kind() != "mill_drill" else self._selection_refs()
        self._live_multi_contour = (
            self._kind().startswith("mill_")
            and self._kind() not in ("mill_contour_2d", "mill_drill")
            and self._live_group in ("primary", "check")
        )
        self._live_highlight_refs = []
        if self._live_multi_contour:
            if self._live_group_has_sides():
                source = self._check_side_groups() if self._live_group == "check" else self._adaptive_side_groups()
                self._live_contour_groups = [
                    _side_group(g, keep_none=True)
                    for g in source
                ]
            else:
                self._live_contour_groups = [
                    {"refs": group}
                    for group in self._adaptive_contour_groups(existing)
                ]
            self._live_refs = []
            try:
                self._gui.Selection.clearSelection()
            except Exception:
                pass
        else:
            self._live_contour_groups = []
            self._preload_gui_selection(existing)
            self._live_refs = [list(r) for r in existing]
        self._live_backup_geometry = copy.deepcopy(self._live_backup_geometry)
        # Fluxo passo a passo: com lista, nada fica ativo até "+ Adicionar".
        self._live_armed = not self._live_multi_contour
        # "Trocar geometria…" (duplo clique na lista): tira a fronteira da lista;
        # a próxima adicionada entra no mesmo lugar com o mesmo lado/offset.
        rep = getattr(self, "_live_replace_group_index", None)
        self._live_replace_group_index = None
        self._live_replace_slot = None
        if rep is not None and self._live_multi_contour and 0 <= int(rep) < len(self._live_contour_groups):
            old = self._live_contour_groups.pop(int(rep))
            self._live_replace_slot = (int(rep), old)
            # Combinado: a seleção só fica ativa ao apertar "+ Adicionar".
        self._live_selecting = True
        self._live_orig_modality = self.windowModality()
        try:
            self._live_orig_geometry = self.geometry()
        except Exception:
            self._live_orig_geometry = None
        try:
            self.setWindowModality(QtCore.Qt.NonModal)
        except Exception:
            pass
        if not self._live_multi_contour:
            self._dock_dialog_for_selection()
        title, hint = self._selection_bar_texts()
        try:
            if self._selection_mini is not None:
                self._selection_mini.deleteLater()
        except Exception:
            pass
        self._selection_mini = SelectionMiniBar(
            self._gui.getMainWindow() if hasattr(self._gui, "getMainWindow") else None,
            title, hint,
            on_accept=lambda: self._finish_live_selection(apply=True),
            on_cancel=lambda: self._finish_live_selection(apply=False),
            on_add_item=self._arm_live_contour if self._live_multi_contour else None,
            on_remove_item=self._remove_live_contour if self._live_multi_contour else None,
            on_item_selected=self._highlight_live_contour if self._live_multi_contour else None,
            item_label="geometria" if self._live_group == "check" else "contorno",
            auto_add=False,
        )
        self._refresh_selection_mini_bar()
        try:
            mw = self._gui.getMainWindow()
            if mw is not None:
                mr = mw.geometry()
                self._selection_mini.move(mr.x() + 18, mr.y() + 60)
        except Exception:
            pass
        self._selection_mini.show()
        self._selection_mini.raise_()
        if self._live_multi_contour:
            self.hide()
        self._live_timer.start()
        self._poll_live_selection()
        self._refresh_selection_mini_bar()
        if getattr(self, "_live_replace_slot", None) is not None:
            noun = "a geometria" if self._live_group == "check" else "o contorno"
            self._set_status(f"Trocar item {self._live_replace_slot[0] + 1}: aperte “+ Adicionar” e clique no 3D em {noun} novo.", "info")

    def _finish_live_selection(self, apply: bool = True) -> None:
        if not self._live_selecting:
            return
        self._live_timer.stop()
        self._live_selecting = False
        try:
            from .. import viewport as _vp
            _vp.clear_boundary_highlight(self._doc)
        except Exception:
            pass
        multi_contour = self._live_multi_contour
        self._live_contour_groups_done = None
        slot = getattr(self, "_live_replace_slot", None)
        self._live_replace_slot = None
        if multi_contour and slot is not None:
            # Concluiu sem escolher a nova geometria: a antiga volta ao lugar.
            self._live_contour_groups.insert(min(slot[0], len(self._live_contour_groups)), slot[1])
        if multi_contour:
            refs = self._adaptive_live_refs()
            if self._live_group_has_sides():
                done = [
                    _side_group(g)
                    for g in self._live_contour_groups
                ]
                # Seleção pendente (não guardada com +) entra com o lado padrão.
                pending = self._adaptive_contour_groups(self._expand_adaptive_selection(self._live_refs))
                known = {tuple(r) for g in done for r in g["refs"]}
                for grp in pending:
                    if not any(tuple(r) in known for r in grp):
                        done.append({"refs": grp, "side": self._default_boundary_side()})
                self._live_contour_groups_done = done
        else:
            refs = [list(r) for r in self._live_refs]
        group = str(getattr(self, "_live_group", "primary") or "primary")
        chain = getattr(self, "_live_chain_mode", None)
        mini = getattr(self, "_selection_mini", None)
        if self._live_highlight_refs:
            try:
                self._gui.Selection.clearSelection()
            except Exception:
                pass
        self._live_highlight_refs = []
        self._selection_mini = None
        if mini is not None:
            try:
                mini.hide()
                mini.deleteLater()
            except Exception:
                pass
        try:
            self.setWindowModality(getattr(self, "_live_orig_modality", QtCore.Qt.NonModal))
        except Exception:
            pass
        if getattr(self, "_live_orig_geometry", None) is not None:
            try:
                self.setGeometry(self._live_orig_geometry)
            except Exception:
                pass
        drill_backup = getattr(self, "_drill_replace_backup", None)
        self._drill_replace_backup = None
        if drill_backup is not None and apply and self._kind() == "mill_drill":
            # Trocar furo: se nenhum furo novo entrou, o antigo volta.
            from ..toolpath import hole_key
            try:
                before = {hole_key(h) for h in drill_backup.get("holes") or []}
                fresh = self._build_drill_geometry([list(r) for r in refs]) if refs else {"holes": []}
                if not any(hole_key(h) not in before for h in fresh.get("holes") or []):
                    self._geometry = drill_backup
                    self._refresh_geometry_list()
                    self._update_geometry_info()
                    self._on_changed()
                    self._set_status("Nenhum furo novo escolhido; furo anterior mantido.", "info")
                    refs = []
                    apply = None
            except Exception:
                pass
        if apply and refs:
            if group in EXTRA_GEOMETRY_GROUPS:
                self._select_target = group
            elif group == "stock_boundary":
                self._select_target = "stock_boundary"
            else:
                self._select_target = "contour"
            self._apply_selected_contour_refs(
                refs, live=False,
                group=(group if group in EXTRA_GEOMETRY_GROUPS or group == "stock_boundary" else "primary"),
                chain_mode=chain,
            )
            if group == "check" and isinstance(self._geometry, dict) and isinstance(self._geometry.get("check"), dict):
                live_groups = getattr(self, "_live_contour_groups_done", None)
                if live_groups is not None:
                    self._geometry["check"]["groups"] = live_groups
                self._refresh_geometry_list()
            if group == "primary" and uses_boundary_list(self._kind()) and isinstance(self._geometry, dict):
                live_groups = getattr(self, "_live_contour_groups_done", None)
                if live_groups is not None:
                    self._geometry["adaptive_contours"] = live_groups
                self._normalize_adaptive_contours()
                self._refresh_geometry_list()
        elif apply is None:
            pass
        elif not apply:
            self._geometry = copy.deepcopy(self._live_backup_geometry or self._geometry)
            self._refresh_geometry_list()
            self._update_geometry_info()
            self._on_changed()
            self._set_status("Seleção cancelada; geometria anterior mantida.", "info")
        else:
            self._set_status("Nenhum elemento selecionado; geometria anterior mantida.", "warn")
            self._on_changed()
        try:
            self._select_target = "contour"
        except Exception:
            pass
        self._live_multi_contour = False
        self._live_contour_groups = []
        if multi_contour:
            self.show()
            self.raise_()
            self.activateWindow()
            if apply:
                self._on_changed()
        try:
            self.select_contour_btn.setText(
                "Selecionar faces / furos…" if self._kind() == "mill_drill" else "Selecionar…"
            )
        except Exception:
            pass
        self.raise_()
        self.activateWindow()
