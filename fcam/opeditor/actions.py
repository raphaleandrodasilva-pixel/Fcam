"""Simular, gerar G-code, recortes de torno e sincronismo de fio."""

from __future__ import annotations

from .common import (  # noqa: F401
    Any,
    QtCore,
    QtWidgets,
    _uimsg,
    camdoc,
    detect_holes,
    detect_same_diameter_holes,
    expand_chain_refs,
    math,
    operation_toolpath,
    pick_point_nonmodal,
    uses_boundary_list,
    viewport_preview,
)


class ActionsMixin:
    """Simular, gerar G-code, recortes de torno e sincronismo de fio."""

    def _on_live_selection_changed(self, refs: list[Any]) -> None:
        if self._loading:
            return
        if not refs:
            return
        try:
            expanded = expand_chain_refs(self._doc, refs)
        except Exception:
            expanded = [list(r) for r in refs if isinstance(r, (list, tuple)) and len(r) == 2]
        if self._kind() == "mill_drill":
            holes = detect_holes(self._doc, expanded)
            if self.same_diameter_check.isChecked() and holes:
                try:
                    diameter = float(holes[0].get("diameter", 0.0))
                    same = detect_same_diameter_holes(self._doc, diameter)
                    if same:
                        holes = same
                except Exception:
                    pass
            self._geometry = {
                "holes_source": {"refs": expanded},
                "holes": holes,
                "diameter_min": float(self.diameter_min_spin.value()),
                "diameter_max": float(self.diameter_max_spin.value()),
                "same_diameter": bool(self.same_diameter_check.isChecked()),
            }
        else:
            if not isinstance(self._geometry, dict):
                self._geometry = {}
            self._geometry["contour"] = {"refs": expanded}
        self._refresh_geometry_list()
        self._on_changed()

    def _contour_rotation_clockwise(self) -> bool:
        kind = self._kind()
        if kind in ("mill_pocket_2d", "mill_adaptive"):
            side = str(self.boundary_side_combo.currentData() or "inside")
            climb = True if uses_boundary_list(kind) else str(self.direction_combo.currentData()) != "conventional"
        else:
            side = str(self.side_combo.currentData() or "outside")
            climb = str(self.direction_combo.currentData()) != "conventional"
        if uses_boundary_list(kind):
            # Desbaste fixo concordante; dentro = a cavidade gira anti-horária.
            return side == "inside"
        if side in ("outside", "center"):
            return climb
        if side == "inside":
            return not climb
        return False

    def _update_arrow_button(self) -> None:
        """Atualiza o sentido exibido nos itens da lista de contornos."""
        self._refresh_contour_direction_widgets()

    def _on_toggle_direction_arrow(self) -> None:
        self._invert_contour_direction()

    def _on_simulate(self) -> None:
        op_obj = self._op
        if op_obj is None or not operation_toolpath(op_obj).get("moves"):
            self._set_status("Salve/regere a operação para poder simular a trajetória.", "warn")
            return
        gui = self._gui
        main_window = None
        try:
            main_window = gui.getMainWindow() if gui is not None and hasattr(gui, "getMainWindow") else None
        except Exception:
            main_window = None
        if main_window is None:
            try:
                main_window = QtWidgets.QApplication.activeWindow()
            except Exception:
                main_window = None
        # Salva/regenera o que estiver mudado e fecha o painel para liberar o
        # viewport para a simulação 3D (antes abria o diálogo 2D antigo).
        self._on_accept()
        if self.result() != QtWidgets.QDialog.Accepted:
            return

        def _launch() -> None:
            try:
                from ..sim.playback import simulate_3d

                simulate_3d(op_obj, parent=main_window, install_events=True, ask_holder=True)
            except Exception as exc:
                try:
                    import FreeCADGui as _Gui
                    from ..commands import _status
                    _status(f"Não foi possível abrir a simulação 3D: {exc}", 8000)
                except Exception:
                    pass

        QtCore.QTimer.singleShot(0, _launch)

    def _on_post_gcode(self) -> None:
        if self._op is None:
            self._set_status("Salve a operação antes de gerar o G-code.", "warn")
            return
        try:
            from ..post import PostError, fanuc_gcode, write_gcode
            from ..post_dialog import PostDialog
        except Exception as exc:
            self._set_status(f"Pós-processador indisponível: {exc}", "warn")
            return
        try:
            dlg = PostDialog(self, operation=self._op)
            if dlg.exec_() != QtWidgets.QDialog.Accepted:
                return
            post_opts = dlg.values()
            fanuc_gcode(self._op, **post_opts)
        except PostError as exc:
            self._set_status(str(exc), "warn")
            return
        if self._kind().startswith("wire_"):
            try:
                from ..wire.post import incomplete_gcode_reason
                reason = incomplete_gcode_reason(self._op)
            except Exception:
                reason = ""
            if reason:
                ans = _uimsg.question(
                    self, "G-code de fio incompleto",
                    reason + "\n\nGerar o G-code mesmo assim?",
                    QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
                    QtWidgets.QMessageBox.No,
                )
                if ans != QtWidgets.QMessageBox.Yes:
                    self._set_status("Geração de G-code cancelada: trajetória incompleta.", "info")
                    return
        try:
            from .. import post_profiles as _pp
            _prof = _pp.profile_for_setup(getattr(self._op, "Setup", None))
            ext, plabel = _pp.file_extension(_prof), str(_prof.get("label", ""))
        except Exception:
            ext, plabel = ".nc", ""
        default_name = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(self._op.Label)) + ext
        path, _filt = QtWidgets.QFileDialog.getSaveFileName(
            self, f"Salvar G-code — {plabel}" if plabel else "Salvar G-code", default_name,
            "G-code (*.nc *.tap *.gcode *.ngc *.h *.mpf);;Todos os arquivos (*)"
        )
        if not path:
            return
        try:
            write_gcode(self._op, path, **post_opts)
            try:
                from ..cutting_data import record_program_usage
                record_program_usage([self._op], path)
            except Exception:
                pass
            self._set_status(f"G-code ({plabel or 'pós do setup'}) salvo em {path}.", "info")
        except Exception as exc:
            self._set_status(f"Não foi possível salvar o G-code: {exc}", "warn")

    def _on_diameter_filter_changed(self, *_args: Any) -> None:
        if self._loading or self._kind() != "mill_drill":
            return
        if not isinstance(self._geometry, dict):
            self._geometry = {}
        self._geometry["diameter_min"] = float(self.diameter_min_spin.value())
        self._geometry["diameter_max"] = float(self.diameter_max_spin.value())
        self._refresh_geometry_list()
        self._on_changed()

    def _refresh_lathe_trim_label(self) -> None:
        if not hasattr(self, "lathe_trim_label"):
            return
        trim = self._geometry.get("lathe_profile_trim") if isinstance(self._geometry, dict) else None
        if not isinstance(trim, dict) or not trim:
            self.lathe_trim_label.setText("Trecho do perfil: perfil inteiro")
            return
        parts = []
        for which, label in (("start", "início"), ("end", "fim")):
            ent = trim.get(which)
            if isinstance(ent, dict):
                parts.append(f"{label} r={float(ent.get('r', 0.0)):.2f} z={float(ent.get('z', 0.0)):.2f}")
        self.lathe_trim_label.setText("Trecho do perfil: " + (" · ".join(parts) if parts else "perfil inteiro"))

    def _pick_profile_trim(self, which: str) -> None:
        setup = self._get_setup()
        if setup is None or not camdoc.setup_compatible(setup, "turning"):
            self._set_status("Escolha um setup de torneamento para escolher o trecho do perfil.", "warn")
            return
        if self._gui is None or not hasattr(self._gui, "getMainWindow"):
            self._set_status("A escolha no modelo só está disponível na interface gráfica do FreeCAD.", "warn")
            return
        res = self._run_dialog_unblocked(lambda: pick_point_nonmodal(
            self._doc, self._gui, parent=None,
            title="Início do trecho do perfil" if which == "start" else "Fim do trecho do perfil",
            hint="Clique no perfil do modelo no ponto de início/fim do trecho e conclua.",
        ))
        self._apply_profile_trim_pick(which, res)

    def _apply_profile_trim_pick(self, which: str, res: dict[str, Any] | None) -> None:
        setup = self._get_setup()
        if setup is None or not camdoc.setup_compatible(setup, "turning"):
            self._set_status("Escolha um setup de torneamento para escolher o trecho do perfil.", "warn")
            return
        from ..lathe import geo as lgeo
        try:
            ctx = lgeo.setup_context(setup, self._doc)
        except Exception as exc:
            self._set_status(f"Não foi possível ler o setup de torno: {exc}", "warn")
            return
        if not res:
            return
        try:
            gx, gy, gz = float(res.get("x", 0.0)), float(res.get("y", 0.0)), float(res.get("z", 0.0))
            r = math.hypot(gx - float(ctx["cx"]), gy - float(ctx["cy"]))
            z = gz - float(ctx["face_z"])
        except Exception:
            self._set_status("Ponto escolhido inválido para o perfil do torno.", "warn")
            return
        if not isinstance(self._geometry, dict):
            self._geometry = {}
        trim = dict(self._geometry.get("lathe_profile_trim") or {})
        trim[which] = {"r": round(r, 4), "z": round(z, 4), "label": str(res.get("label", ""))}
        self._geometry["lathe_profile_trim"] = trim
        self._refresh_lathe_trim_label()
        self._update_geometry_info()
        self._on_changed()
        self._set_status(
            f"{'Início' if which == 'start' else 'Fim'} do trecho definido em r={r:.2f} mm, z={z:.2f} mm (torno).",
            "info",
        )

    def _refresh_wire_sync_label(self) -> None:
        if not hasattr(self, "wire_sync_label"):
            return
        sp = self._geometry.get("sync_point") if isinstance(self._geometry, dict) else None
        if isinstance(sp, dict):
            try:
                x, y = float(sp.get("x", 0.0)), float(sp.get("y", 0.0))
                label = str(sp.get("label", "") or "")
                self.wire_sync_label.setText(
                    f"Sincronismo 4 eixos: X {x:.3f} · Y {y:.3f} mm (WCS)"
                    + (f" — {label}" if label else "")
                )
                self.wire_sync_clear_btn.setEnabled(True)
                return
            except Exception:
                pass
        elif isinstance(sp, (list, tuple)) and len(sp) >= 2:
            try:
                self.wire_sync_label.setText(
                    f"Sincronismo 4 eixos: X {float(sp[0]):.3f} · Y {float(sp[1]):.3f} mm (WCS)"
                )
                self.wire_sync_clear_btn.setEnabled(True)
                return
            except Exception:
                pass
        self.wire_sync_label.setText("Sincronismo 4 eixos: automático")
        self.wire_sync_clear_btn.setEnabled(False)

    def _pick_wire_sync(self) -> None:
        if self._gui is None or not hasattr(self._gui, "getMainWindow"):
            self._set_status("O clique no modelo só está disponível na interface gráfica do FreeCAD.", "warn")
            return
        res = self._run_dialog_unblocked(lambda: pick_point_nonmodal(
            self._doc, self._gui, parent=None,
            title="Ponto de sincronismo (4 eixos)",
            hint="Clique no ponto dos perfis que deve sincronizar o perfil superior e o inferior e conclua.",
        ))
        self._apply_wire_sync_pick(res)

    def _apply_wire_sync_pick(self, res: dict[str, Any] | None) -> None:
        if res is None:
            self._refresh_wire_sync_label()
            return
        ctx = self._stock_context()
        try:
            wx = float(res.get("x", 0.0)) - float(ctx.get("origin_x", 0.0))
            wy = float(res.get("y", 0.0)) - float(ctx.get("origin_y", 0.0))
            wz = float(res.get("z", 0.0)) - float(ctx.get("origin_z", 0.0))
        except (TypeError, ValueError):
            wx = wy = wz = 0.0
        if not isinstance(self._geometry, dict):
            self._geometry = {}
        self._geometry["sync_point"] = {
            "x": round(wx, 4), "y": round(wy, 4), "z": round(wz, 4),
            "label": str(res.get("label") or ""),
            "ref": list(res.get("ref") or []),
        }
        self._refresh_wire_sync_label()
        self._update_geometry_info()
        self._set_status(
            f"Ponto de sincronismo 4 eixos em X {wx:.3f} · Y {wy:.3f} mm (WCS).", "info"
        )
        self._on_changed()

    def _clear_wire_sync(self) -> None:
        if isinstance(self._geometry, dict):
            self._geometry.pop("sync_point", None)
        self._refresh_wire_sync_label()
        self._update_geometry_info()
        self._on_changed()

    def _clear_profile_trim(self) -> None:
        if isinstance(self._geometry, dict):
            self._geometry.pop("lathe_profile_trim", None)
        self._refresh_lathe_trim_label()
        self._update_geometry_info()
        self._on_changed()

    def _set_contour_refs(self, refs: list[Any], *, chain_mode: str | None = None) -> None:
        clean = []
        for ref in refs or []:
            if isinstance(ref, (list, tuple)) and len(ref) == 2:
                pair = [str(ref[0]), str(ref[1])]
                if pair not in clean:
                    clean.append(pair)
        if not isinstance(self._geometry, dict):
            self._geometry = {}
        contour_data: dict[str, Any] = {"refs": clean}
        if chain_mode == "open":
            contour_data["chain_mode"] = "open"
        self._geometry["contour"] = contour_data
        self._normalize_adaptive_contours()
        self._refresh_geometry_list()
        self._on_changed()

    def _on_clear_contour(self) -> None:
        if not self._selection_refs() and not self._geometry.get("holes"):
            return
        if self._kind() == "mill_drill":
            self._geometry = {}
            self._refresh_geometry_list()
            self._on_changed()
        else:
            self._set_contour_refs([])
        if self._op is not None:
            try:
                viewport_preview.clear_toolpath(self._op)
            except Exception:
                pass
        self._set_status("Geometria removida da operação.", "info")
