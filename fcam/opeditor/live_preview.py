"""Tooltips, prévia ao vivo e reação às alterações dos campos."""

from __future__ import annotations

from .common import (  # noqa: F401
    Any,
    QtCore,
    QtWidgets,
    SUPPORTED_KINDS,
    _PreviewOperation,
    copy,
    generate_operation,
    op,
    operation_toolpath,
    operations,
    time,
    tool_type_label,
    viewport_preview,
)


# Operações 3D: sem prévia automática (cálculo pesado travava o editor).
NO_AUTO_PREVIEW_KINDS = frozenset(k for k in SUPPORTED_KINDS if str(k).startswith("mill_3d_"))
NO_AUTO_PREVIEW_NOTE = ("Operação 3D: sem prévia automática enquanto edita (cálculo pesado). "
                        "A trajetória é calculada ao clicar OK, com barra de progresso e Cancelar.")


class LivePreviewMixin:
    """Tooltips, prévia ao vivo e reação às alterações dos campos."""

    def _ensure_tooltips(self) -> None:
        tips = {
            "name_edit": "Nome exibido na árvore CAM e no programa G-code.",
            "kind_combo": "Estratégia de usinagem: Facear, Contorno 2D, Cavidade 2D, Furação, Canal ou Chanfro 2D.",
            "setup_combo": "Setup que define estoque, modelo, WCS e alturas padrão.",
            "tool_combo": "Ferramenta do documento; trocar recarrega os dados de corte dela.",
            "preset_edit": "Nome do preset de corte aplicado à operação.",
            "rpm_spin": "Rotação do fuso (rpm).",
            "fz_spin": "Avanço por dente (mm/dente).",
            "plunge_feed_spin": "Avanço de mergulho vertical (mm/min).",
            "ramp_feed_spin": "Avanço de rampa/entrada inclinada (mm/min).",
            "coolant_combo": "Modo de refrigeração (M08/M07/M09 no pós).",
            "multiple_depths_check": "Divide a profundidade total em vários passes axiais.",
            "max_stepdown_spin": "Profundidade máxima removida por passe axial (mm).",
            "pass_direction_combo": "Direção das linhas de passe do Facear: X ou Y.",
            "pass_mode_combo": "Vai-e-volta alterna o sentido das linhas; mão única mantém o mesmo sentido.",
            "drill_cycle_combo": "Ciclo de furação: Furar (G81), Quebra-cavaco (G73), Pica-pau (G83) ou Roscar (G84).",
            "peck_depth_spin": "Incremento de profundidade por pique nos ciclos de quebra-cavaco/pica-pau.",
            "chip_break_retract_spin": "Pequena retração para quebrar cavaco entre piques (G73).",
            "drill_tip_through_check": "Acrescenta a ponta cônica da broca além da profundidade da geometria.",
            "finish_passes_spin": "Número de passadas de acabamento do contorno.",
            "finish_stepover_spin": "Incremento radial entre passadas de acabamento (mm).",
            "lead_in_combo": "Tipo de aproximação antes de entrar no contorno.",
            "lead_in_size_spin": "Raio/comprimento da aproximação (mm).",
            "lead_out_combo": "Tipo de afastamento ao sair do contorno.",
            "lead_out_size_spin": "Raio/comprimento do afastamento (mm).",
            "overlap_spin": "Sobreposição do corte além do ponto inicial (mm).",
            "ramp_combo": "Tipo de rampa de entrada: linear, zigue-zague, helicoidal ou nenhuma.",
            "ramp_angle_spin": "Ângulo de descida da rampa (graus).",
            "ramp_length_spin": "Comprimento/curso da rampa (mm).",
            "helix_diameter_spin": "Diâmetro da hélice de entrada (mm).",
            "every_pass_check": "Aplica a rampa em todos os passes; desligado só rampa no primeiro.",
            "same_diameter_check": "Inclui todos os furos do modelo com o mesmo diâmetro do furo clicado.",
        }
        for attr, tip in tips.items():
            widget = getattr(self, attr, None)
            if widget is None:
                continue
            try:
                if not widget.toolTip():
                    widget.setToolTip(tip)
            except Exception:
                pass

    # ================================================ E3 prévia ao vivo
    def showEvent(self, event: Any) -> None:  # noqa: N802
        super().showEvent(event)
        if self._op is None:
            self._schedule_live_preview()

    def _schedule_live_preview(self) -> None:
        if self._loading or self._op is not None:
            return
        self._live_preview_token += 1
        self._live_preview_timer.start()

    def _stop_live_preview(self) -> None:
        try:
            self._live_preview_timer.stop()
        except Exception:
            pass
        self._live_preview_token += 1

    def _clear_live_preview_objects(self) -> None:
        op = self._live_preview_op
        self._live_preview_op = None
        self._live_preview_result = None
        if op is not None:
            try:
                viewport_preview.clear_toolpath(op)
            except Exception:
                pass
            try:
                op.PreviewGroup = None
            except Exception:
                pass

    def _on_dialog_finished(self, _result: int = 0) -> None:
        # Cancelar/fechar ou aceitar: a prévia temporária nunca fica no documento.
        self._stop_live_preview()
        self._clear_live_preview_objects()

    def _preview_pump(self, token: int) -> Any:
        """Callback de progresso da prévia: mantém a janela respondendo e aborta
        a prévia se a seleção/parâmetros mudaram no meio do cálculo."""
        state = {"t": 0.0}

        def pump(_percent: int = 0, _message: str = "") -> None:
            from ..toolpath import GenerationCancelled
            now = time.monotonic()
            if now - state["t"] >= 0.08:
                state["t"] = now
                try:
                    QtWidgets.QApplication.processEvents(QtCore.QEventLoop.ExcludeUserInputEvents)
                except Exception:
                    pass
            if token != self._live_preview_token or not self.isVisible():
                raise GenerationCancelled("Prévia substituída por outra mais nova.")
        return pump

    def _update_live_preview(self) -> None:
        if self._loading or self._op is not None or not self.isVisible():
            return
        if getattr(self, "_live_preview_busy", False):
            # Já há uma prévia calculando: tenta de novo quando ela terminar.
            self._live_preview_timer.start()
            return
        token = self._live_preview_token
        kind = self._kind()
        tool_obj = self._get_tool()
        setup_obj = self._get_setup()
        if tool_obj is None or setup_obj is None or kind not in SUPPORTED_KINDS:
            self._clear_live_preview_objects()
            return
        if kind in NO_AUTO_PREVIEW_KINDS:
            # Cálculo 3D leva de segundos a minutos: refazer a cada alteração
            # deixava o editor travado. A trajetória é gerada no OK (com progresso
            # e Cancelar).
            self._clear_live_preview_objects()
            self._live_preview_error = NO_AUTO_PREVIEW_NOTE
            return
        try:
            params = self._collect_params()
            tool_data = self._get_tool_data() or {}
            ctx = self._stock_context()
            errors = op.validate_parameters(params, tool_data, ctx, setup=setup_obj)
        except Exception as exc:
            self._clear_live_preview_objects()
            self._live_preview_error = str(exc)
            return
        if errors:
            self._clear_live_preview_objects()
            self._live_preview_error = errors[0]
            return
        temp = _PreviewOperation(self._doc, kind, setup_obj, tool_obj, params,
                                 copy.deepcopy(self._geometry) if isinstance(self._geometry, dict) else {},
                                 self.name_edit.text().strip() or "Prévia", self._family)
        from .. import toolpath as _tpmod
        self._live_preview_busy = True
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.BusyCursor)
        try:
            _tpmod.set_progress_callback(self._preview_pump(token))
            result = generate_operation(temp)
        except Exception as exc:
            result = {"ok": False, "error": str(exc)}
        finally:
            try:
                _tpmod.set_progress_callback(None)
            except Exception:
                pass
            QtWidgets.QApplication.restoreOverrideCursor()
            self._live_preview_busy = False
        if token != self._live_preview_token or self._op is not None or not self.isVisible():
            return
        if not result.get("ok") or not result.get("moves"):
            self._clear_live_preview_objects()
            self._live_preview_error = str(result.get("error", ""))
            return
        self._live_preview_error = ""
        self._live_preview_result = dict(result)
        old = self._live_preview_op
        if old is not None:
            try:
                viewport_preview.clear_toolpath(old)
            except Exception:
                pass
        self._live_preview_op = temp
        try:
            viewport_preview.show_toolpath(
                temp, result.get("moves", []), origin=result.get("origin"),
                boundaries=result.get("boundaries"), boundary_z=result.get("boundary_z"),
            )
        except Exception:
            pass

    def _on_feed_rate_edited(self, value: float) -> None:
        """Usuário digitou o avanço em mm/min: recalcula o avanço por dente."""
        if self._loading:
            return
        tool_data = self._get_tool_data()
        rpm_eff = op.effective_rpm(self._collect_params(), tool_data)
        try:
            flutes = max(1, int((tool_data or {}).get("flutes", 1) or 1))
        except Exception:
            flutes = 1
        if rpm_eff <= 0:
            return
        self.fz_spin.setValue(max(0.0, float(value)) / float(rpm_eff * flutes))

    def _on_changed(self, *_args: Any) -> None:
        if self._loading:
            return
        self._sync_lead_out_same()
        self._update_enabled_states()
        params = self._collect_params()
        tool_data = self._get_tool_data()
        ctx = self._stock_context()
        setup_obj = self._get_setup()
        summary = op.computed_summary(params, tool_data, ctx, setup=setup_obj,
                                      kind=str(self.kind_combo.currentData() or ""))
        errors = op.validate_parameters(params, tool_data, ctx, setup=setup_obj)
        for key, widgets in self._height_widgets.items():
            widgets["z"].setToolTip(
                f"{op.HEIGHT_LABELS[key]}: valor próprio desta operação (não segue o setup)."
                if self._height_overrides.get(key, False)
                else f"{op.HEIGHT_LABELS[key]}: usando o padrão do Setup."
            )
        warnings = list(summary["warnings"])
        kind_now = self._kind()
        if kind_now in NO_AUTO_PREVIEW_KINDS and self._op is None:
            warnings.append(NO_AUTO_PREVIEW_NOTE)
        if kind_now.startswith("mill_3d_"):
            try:
                from ..mill3d import base as m3base
                if m3base.ocl_available():
                    warnings.append(m3base.opencamlib_unvalidated_warning())
            except Exception:
                pass

        # Alturas resolvidas e diagrama
        for key, z in summary["heights"].items():
            widgets = self._height_widgets[key]
            widgets["z"].setText(f"Z = {z:.2f} mm")
            spec = params["heights"][key]
            widgets["z"].setToolTip(
                f"{op.REFERENCE_LABELS.get(spec['from'], spec['from'])} {'+' if spec['offset'] >= 0 else '−'} "
                f"{abs(spec['offset']):.2f} mm = Z {z:.2f} mm"
            )
        self.heights_diagram.set_levels(summary["heights"], ctx)
        try:
            self.illustration.set_context(kind_now, params=params, tool=tool_data or {})
        except Exception:
            pass

        # Ferramenta / prévia
        tool = self._get_tool()
        if tool_data:
            self.preview.set_tool(tool_data)
            self.tool_card.setText(
                f"T{int(tool_data.get('number', 0)):02d} · {tool_data.get('name', '')} — "
                f"{tool_type_label(tool_data)} Ø{float(tool_data.get('diameter', 0.0)):.2f} mm, "
                f"{int(tool_data.get('flutes', 0))} canais, corte {float(tool_data.get('flute_length', 0.0)):.1f} mm"
            )
            self.apply_tool_btn.setEnabled(True)
        else:
            self.preview.set_tool(None)
            self.tool_card.setText("Nenhuma ferramenta selecionada. Use “Inserir ferramenta…” para abrir o gerenciador.")
            self.apply_tool_btn.setEnabled(False)

        rpm_eff = op.effective_rpm(params, tool_data)
        try:
            flutes = max(1, int((tool_data or {}).get("flutes", 1) or 1))
        except Exception:
            flutes = 1
        fz_val = float(params.get("cutting", {}).get("feed_per_tooth", 0.0) or 0.0)
        self.feed_rate_spin.blockSignals(True)
        self.feed_rate_spin.setValue(round(float(summary["feed_rate"])))
        self.feed_rate_spin.blockSignals(False)
        self.feed_rate_spin.setEnabled(rpm_eff > 0)
        self.feed_rate_label.setText(
            f"Vf = {fz_val:.4g} mm/dente × {flutes} canais × {rpm_eff} rpm = {summary['feed_rate']:.0f} mm/min"
            if summary["feed_rate"] > 0 else "— (informe rotação, canais e avanço por dente)"
        )
        self.passes_count_label.setText(
            f"{summary['passes']} passe(s) · profundidade total {summary['total_depth']:.2f} mm"
            if summary["passes"] > 0 else f"0 passes · profundidade total {summary['total_depth']:.2f} mm"
        )

        # Resumo lateral
        linking = params["linking"]
        passes_cfg = params["passes"]
        lines = [
            f"<b>{self.name_edit.text().strip() or operations.op_type_label(str(self.kind_combo.currentData()))}</b>",
            f"<span style='color:#64748B'>{operations.op_type_label(str(self.kind_combo.currentData()))}</span>",
            "",
            f"<b>Avanço:</b> {summary['feed_rate']:.0f} mm/min",
            f"<b>Profundidade:</b> {summary['total_depth']:.2f} mm em {summary['passes']} passe(s)",
            f"<b>Topo / fundo:</b> {summary['heights']['top']:.2f} / {summary['heights']['bottom']:.2f} mm",
            f"<b>Passo lateral:</b> {float(passes_cfg['stepover']):.2f} mm · sobremetal {float(passes_cfg['stock_to_leave_radial']):.2f} radial",
            f"<b>Entrada:</b> {op.LEAD_TYPES.get(linking['lead_in_type'], '?')}"
            + (f" {float(linking['lead_in_size']):.2f} mm" if linking["lead_in_type"] != "none" else ""),
            f"<b>Saída:</b> {op.LEAD_TYPES.get(linking['lead_out_type'], '?')}"
            + (f" {float(linking['lead_out_size']):.2f} mm" if linking["lead_out_type"] != "none" else ""),
            f"<b>Rampa:</b> {op.RAMP_TYPES.get(linking['ramp_type'], '?')}"
            + (
                f" {float(linking['ramp_angle']):.2f}° · {float(linking['ramp_length']):.2f} mm"
                if linking["ramp_type"] in ("linear", "zigzag")
                else (f" Ø{float(linking['helix_diameter']):.2f} mm" if linking["ramp_type"] == "helix" else "")
            ),
        ]
        try:
            from ..times import estimate_operation_time, estimate_moves_time, format_duration
            if self._op is not None:
                _est = estimate_operation_time(self._op)
            else:
                _est = estimate_moves_time(
                    (self._live_preview_result or {}).get("moves", []), params, tool_data or {}
                )
            if float(_est.get("seconds", 0.0) or 0.0) > 0.0:
                lines.append(f"<b>Tempo estimado:</b> {format_duration(_est['seconds'])}")
        except Exception:
            pass
        for which, label in (("entry", "Ponto de entrada do contorno"), ("exit", "Ponto de saída do contorno")):
            point = linking.get(which) if isinstance(linking.get(which), dict) else {}
            mode = str(point.get("mode") or "auto")
            if mode == "auto":
                text = "Automático"
            else:
                kind_label = "absoluto" if mode == "absolute" else "clicado"
                text = (
                    f"{kind_label}: X {float(point.get('x', 0.0)):.2f} · "
                    f"Y {float(point.get('y', 0.0)):.2f} · Z {float(point.get('z', 0.0)):.2f} mm"
                )
            lines.append(f"<b>{label}:</b> {text}")
        self.summary_label.setText("<br>".join(lines))

        self._update_geometry_info()
        if hasattr(self, "simulate_btn"):
            has_tp = bool(self._op is not None and operation_toolpath(self._op).get("moves"))
            self.simulate_btn.setEnabled(has_tp)
            self.post_btn.setEnabled(has_tp)
        if errors:
            self.warning_label.setObjectName("StatusError")
            self.warning_label.setText("Erro: " + errors[0] + (f" (+{len(errors) - 1})" if len(errors) > 1 else ""))
            self.warning_label.setToolTip("\n".join(errors))
        elif warnings:
            self.warning_label.setObjectName("StatusWarn")
            self.warning_label.setText("Aviso: " + warnings[0])
            self.warning_label.setToolTip("\n".join(warnings))
        else:
            self.warning_label.setObjectName("StatusWarn")
            self.warning_label.setText("")
            self.warning_label.setToolTip("")
        self.warning_label.setVisible(bool(errors or warnings))
        self.warning_label.style().unpolish(self.warning_label)
        self.warning_label.style().polish(self.warning_label)
        if errors:
            if self.status_label.text() != "Corrija os campos indicados antes de salvar.":
                self._set_status("Corrija os campos indicados antes de salvar.", "error")
        elif self.status_label.objectName() == "StatusError" or not self.status_label.text():
            self._set_status("Pronto para salvar.", "info")
        if self._op is None and self.isVisible():
            self._schedule_live_preview()
