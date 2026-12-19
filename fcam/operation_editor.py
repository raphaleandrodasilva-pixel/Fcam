"""Painel de operação de fresamento no padrão do Fusion.

Abas na ordem do Fusion: Ferramenta, Geometria, Alturas, Passes e Ligações.
Lead-in, lead-out e rampa ficam em Ligações, dentro da operação, com prévia
e resumo atualizados a cada alteração.

A classe ``OperationDialog`` é montada a partir dos mixins em ``fcam/opeditor/``
(um arquivo por aba/assunto); a base compartilhada fica em ``opeditor/common.py``.
"""

from __future__ import annotations

from .opeditor.common import (  # noqa: F401
    Any,
    BOUNDARY_LIST_KINDS,
    CHECK_SIDE_LABELS,
    COOLANTS,
    ContourSelectionBar,
    ENTRY_DESCENTS,
    EXTRA_GEOMETRY_GROUPS,
    FAMILY_DEFAULT_KIND,
    FAMILY_KINDS,
    FAMILY_OPERATION_TYPE,
    GEOMETRY_HELP_TEXTS,
    HeightsDiagram,
    LATHE_KINDS,
    MACHINING_EXTRA_KEYS,
    MATERIALS,
    MILLING_KINDS,
    POINT_MODES,
    QtCore,
    QtGui,
    QtWidgets,
    SUPPORTED_KINDS,
    SelectionMiniBar,
    ToolManagerDialog,
    ToolPreview,
    WIRE_KINDS,
    _ContourDirectionWidget,
    _PreviewOperation,
    _PreviewProxy,
    _uimsg,
    app_style,
    apply_dark_palette,
    auto_wall_refs,
    avoid_groups_for_kind,
    camdoc,
    copy,
    detect_holes,
    detect_same_diameter_holes,
    expand_chain_refs,
    extra_groups_for_kind,
    generate_operation,
    icon_path,
    machining_groups_for_kind,
    math,
    op,
    operation_toolpath,
    operations,
    pick_face_nonmodal,
    pick_point_nonmodal,
    resolve_chains,
    shared_catalog,
    stock_context_for_setup,
    style_all_combos,
    style_combo,
    supports_extra_geometry,
    time,
    tool_category,
    tool_type_label,
    user_defaults,
    uses_boundary_list,
    viewport_preview,
)
from .opeditor.tabs_basic import BasicTabsMixin
from .opeditor.tab_passes import PassesTabMixin
from .opeditor.tab_linking import LinkingTabMixin
from .opeditor.load_collect import LoadCollectMixin
from .opeditor.tool_speeds import ToolSpeedsMixin
from .opeditor.live_preview import LivePreviewMixin
from .opeditor.geometry_lists import GeometryListsMixin
from .opeditor.actions import ActionsMixin
from .opeditor.live_selection import LiveSelectionMixin
from .opeditor.field_issues import FieldIssuesMixin
from .opeditor.extra_groups import ExtraGroupsMixin


class OperationDialog(BasicTabsMixin, PassesTabMixin, LinkingTabMixin, LoadCollectMixin, ToolSpeedsMixin, LivePreviewMixin, GeometryListsMixin, ActionsMixin, LiveSelectionMixin, ExtraGroupsMixin, FieldIssuesMixin, QtWidgets.QDialog):
    """Cria ou edita uma operação de fresamento com prévia e validação ao vivo."""

    def __init__(self, doc: Any, job: Any, operation: Any | None = None, *,
                 parent: QtWidgets.QWidget | None = None, freecad_gui: Any | None = None,
                 initial_kind: str | None = None, family: str | None = None):
        super().__init__(parent)
        self._doc = doc
        self._job = job
        self._op = operation
        self._gui = freecad_gui
        self._initial_kind = initial_kind
        if operation is not None:
            chosen_family = operations.op_family(str(getattr(operation, "Kind", "") or ""))
        elif family in FAMILY_KINDS:
            chosen_family = family
        elif initial_kind and initial_kind in operations.OP_TYPES:
            chosen_family = operations.op_family(initial_kind)
        else:
            chosen_family = "milling"
        self._family = chosen_family
        self._kind_options = list(FAMILY_KINDS.get(chosen_family, MILLING_KINDS))
        self._loading = True
        self._auto_tolerance: float | None = None
        self._extra_replace_index: int | None = None
        self._extra_replace_group: str | None = None
        self._progress_dialog: Any | None = None
        self._progress_t0 = 0.0
        self._generation_cancelled = False
        self._tool_objects: dict[str, Any] = {}
        self._setup_objects: dict[str, Any] = {}
        self._height_widgets: dict[str, dict[str, Any]] = {}
        self._auto_name = ""
        self._geometry: dict[str, Any] = {}
        self._selection_bar: Any | None = None
        self._select_target = "contour"
        self._live_selecting = False
        self._live_refs: list[list[str]] = []
        self._live_multi_contour = False
        self._live_contour_groups: list[dict[str, Any]] = []
        self._live_highlight_refs: list[list[str]] = []
        self._live_orig_modal = False
        self._live_orig_modality = QtCore.Qt.NonModal
        self._live_orig_geometry: Any | None = None
        self._live_backup_geometry: dict[str, Any] = {}
        self._live_target = "contour"
        self._live_group = "primary"
        self._live_chain_mode: str | None = None
        self._selection_mini: SelectionMiniBar | None = None
        self._live_timer = QtCore.QTimer(self)
        self._live_timer.setInterval(150)
        self._live_timer.timeout.connect(self._poll_live_selection)
        self._view_action_timer = QtCore.QTimer(self)
        self._view_action_timer.setInterval(130)
        self._view_action_timer.timeout.connect(self._poll_viewport_direction_action)
        self._view_action_timer.start()
        self._point_widgets: dict[str, dict[str, Any]] = {}
        self._point_refs: dict[str, dict[str, Any]] = {}
        self._height_face_data: dict[str, dict[str, Any]] = {}
        self._height_overrides: dict[str, bool] = {key: False for key in ("clearance", "retract", "feed", "top", "bottom")}
        self._syncing_heights = False
        self.created_operation: Any | None = None

        # E3: prévia ao vivo para operação nova (debounce; operação temporária
        # não entra no documento e é limpa ao cancelar/fechar).
        self._live_preview_timer = QtCore.QTimer(self)
        self._live_preview_timer.setSingleShot(True)
        self._live_preview_timer.setInterval(280)
        self._live_preview_timer.timeout.connect(self._update_live_preview)
        self._live_preview_token = 0
        self._live_preview_op: Any | None = None
        self._live_preview_result: dict[str, Any] | None = None
        self._live_preview_error = ""
        self.finished.connect(self._on_dialog_finished)

        self.setWindowTitle("Fcam — Operação")
        self.setWindowIcon(QtGui.QIcon(icon_path("mill_contour")))
        self.setStyleSheet(app_style())
        apply_dark_palette(self)
        self.resize(1040, 760)
        self.setMinimumSize(960, 690)

        self._build_ui()
        self._ensure_tooltips()
        style_all_combos(self)
        self._attach_user_defaults()
        self._load_initial()
        if self._op is None:
            # Operação nova: aplica os padrões do usuário (botão ⋮) do tipo atual.
            self._apply_user_defaults()
        self._refresh_header_title()
        self._loading = False
        self._on_changed()

    def _refresh_header_title(self) -> None:
        """Mostra o tipo real da operação no cabeçalho e na barra de título."""
        try:
            kind = str(self.kind_combo.currentData() or self._initial_kind or operations.DEFAULT_OPERATION_KIND)
        except Exception:
            kind = str(self._initial_kind or operations.DEFAULT_OPERATION_KIND)
        type_label = operations.op_type_label(kind)
        state = "Nova operação" if self._op is None else "Editando operação"
        try:
            self.title_label.setText(type_label)
            self.subtitle_label.setText(
                f"{state} · Ferramenta, geometria, alturas, passes e ligações no mesmo painel."
            )
        except Exception:
            pass
        try:
            self.setWindowTitle(f"Fcam — {type_label}")
        except Exception:
            pass
        try:
            spec = operations.OP_TYPES.get(kind, {}) or {}
            self.setWindowIcon(QtGui.QIcon(icon_path(str(spec.get("icon", "fcam_operation")))))
        except Exception:
            pass

    # ====================================================== seleção fluida
    def exec_(self) -> int:
        """Executa o painel como janela modeless (viewport sempre acessível, estilo Fusion).

        Diferente de QDialog.exec_() modal, o painel não bloqueia o viewport nem
        a árvore; a seleção e os pickers funcionam sem fechar/reabrir o painel.
        """
        if getattr(self, "_exec_running", False):
            return int(super().exec_())
        self._exec_running = True
        loop = QtCore.QEventLoop()
        try:
            self.finished.connect(loop.quit)
        except Exception:
            pass
        try:
            self.setModal(False)
            self.setWindowModality(QtCore.Qt.NonModal)
            self.show()
            self.raise_()
            self.activateWindow()
            loop.exec_()
            return int(self.result())
        finally:
            self._exec_running = False
            try:
                self.finished.disconnect(loop.quit)
            except Exception:
                pass

    def _run_dialog_unblocked(self, fn: Any) -> Any:
        """Executa um seletor não modal sem fechar o painel (temporariamente não modal)."""
        old_modality = self.windowModality()
        try:
            self.setWindowModality(QtCore.Qt.NonModal)
        except Exception:
            pass
        try:
            return fn()
        finally:
            try:
                self.setWindowModality(old_modality)
            except Exception:
                pass
            try:
                self.raise_()
                self.activateWindow()
            except Exception:
                pass

    def _selection_bar_texts(self) -> tuple[str, str]:
        kind = self._kind()
        target = str(getattr(self, "_select_target", "contour") or "contour")
        if target in EXTRA_GEOMETRY_GROUPS:
            hints = {
                "cut_area": "Selecione faces, contornos ou sketch que definem a área de corte (Cut Area) a facear/usinar.",
                "wall_geometry": "Selecione as paredes/limites; com Walls automáticas o sistema detecta as faces adjacentes à Cut Area.",
                "check": "Selecione faces, corpos ou contornos a EVITAR (fixação, garras, ilhas de segurança).",
                "trim_boundary": "Selecione o contorno fechado que RESTRINGE (limita) a região usinável.",
            }
            if target == "check":
                if kind.startswith("mill_") and kind != "mill_drill":
                    return (
                        "Selecionar geometrias a evitar",
                        "Passo a passo: clique em “+ Adicionar geometria” e depois no 3D numa face, contorno de "
                        "sketch ou linhas do Draft a proteger. A ferramenta não entra nessa região. Repita para a próxima.",
                    )
                return ("Selecionar geometrias a evitar (Check)", hints["check"])
            hint = hints.get(target, "Selecione a geometria.")
            if kind.startswith("mill_") and kind not in ("mill_contour_2d", "mill_drill") and not uses_boundary_list(kind):
                hint += " Use + Adicionar para incluir outras geometrias sem Ctrl."
            return (f"Selecionar {EXTRA_GEOMETRY_GROUPS[target].split(' (')[0]}", hint)
        if getattr(self, "_select_target", "contour") == "stock_boundary":
            return (
                "Selecionar contorno do bruto",
                "Clique nas arestas, sketch ou face fechada que delimitam o bruto usinável da cavidade e conclua.",
            )
        if kind == "mill_face":
            return (
                "Selecionar fronteira",
                "Clique em faces, arestas de contornos fechados ou em um sketch fechado que limitem a área a facear. "
                "Use + Adicionar para incluir outras seleções sem Ctrl.",
            )
        if kind == "mill_drill":
            return (
                "Selecionar furos",
                "Clique em faces cilíndricas de furos, faces planas com furos internos ou arestas circulares (Edge). "
                "Use Ctrl para vários; gire e dê zoom à vontade. Depois clique em “Concluir seleção”.",
            )
        if kind == "mill_pocket_2d":
            return (
                "Selecionar cavidade",
                "Pocket/Contour Selection (Fusion): clique na face do fundo da cavidade (os furos/contornos internos "
                "viram ilhas), em um sketch fechado ou nas arestas de um contorno fechado. "
                "Use + Adicionar para incluir outras cavidades sem Ctrl.",
            )
        if kind in ("mill_bore", "mill_circle", "mill_thread"):
            if kind == "mill_bore":
                return (
                    "Selecionar furo (Bore)",
                    "Bore (Fusion): selecione a face cilíndrica interna do furo; o diâmetro e as profundidades "
                    "são derivados automaticamente da geometria. Use + Adicionar para incluir outros furos sem Ctrl.",
                )
            if kind == "mill_circle":
                return (
                    "Selecionar circular",
                    "Circular (Fusion): selecione a face cilíndrica ou aresta circular do furo/pino; "
                    "diâmetro e profundidade vêm da geometria. Use + Adicionar para incluir outras geometrias sem Ctrl.",
                )
            return (
                "Selecionar rosca",
                "Thread (Fusion): selecione a face cilíndrica/aresta circular do furo ou eixo; "
                "diâmetro, passo e profundidade são derivados da geometria/ Passes. "
                "Use + Adicionar para incluir outras geometrias sem Ctrl.",
            )
        if kind in ("mill_trace", "mill_engrave"):
            if kind == "mill_trace":
                return (
                    "Selecionar curva (Trace)",
                    "Trace (Fusion): selecione arestas, cadeias abertas ou sketch da curva a seguir; "
                    "o Offset Z fica na aba Passes. Use + Adicionar para incluir outras curvas sem Ctrl.",
                )
            return (
                "Selecionar curva (Engrave)",
                "Engrave (Fusion): selecione arestas, cadeias ou sketch do desenho a gravar; "
                "profundidade, passes e largura ficam na aba Passes. "
                "Use + Adicionar para incluir outros desenhos sem Ctrl.",
            )
        if kind in ("mill_chamfer_2d", "mill_slot"):
            return (
                "Selecionar contorno",
                "Selecione a face, o sketch fechado ou as arestas do contorno; a seta abaixo indica/inverte "
                "o lado do corte (fora/dentro/sobre). Use + Adicionar para incluir outros contornos sem Ctrl.",
            )
        if str(kind).startswith("mill_3d_"):
            return (
                "Selecionar geometria 3D",
                "Selecione faces, arestas ou sketch para a Machining Boundary / Stock Contour; "
                "use os cartões “Geometrias para usinar” e “Geometrias a evitar (Check/Avoid)” para conter o percurso. "
                "Clique em “+ Adicionar” e depois no 3D; repita para cada item.",
            )
        if kind.startswith("mill_") and kind not in ("mill_contour_2d", "mill_drill") and not uses_boundary_list(kind):
            return (
                "Selecionar geometrias",
                "Clique em “+ Adicionar” e depois na geometria no 3D; repita para cada item.",
            )
        if kind.startswith("wire_"):
            return (
                "Selecionar contorno do fio",
                "Selecione arestas/faces/sketch do contorno guia do fio; o lado e o sentido definem o percurso.",
            )
        if uses_boundary_list(kind):
            return (
                "Selecionar contornos",
                "Passo a passo: clique em “+ Adicionar contorno”, clique no 3D numa face, contorno de sketch "
                "ou linhas do Draft e defina Dentro ou Fora individualmente para esse contorno. "
                "Depois adicione o próximo.",
            )
        return (
            "Selecionar contorno",
            "Escolha o tipo (contorno fechado, cadeia aberta/chain, face ou sketch), selecione no modelo e "
            "defina o lado do corte (fora/dentro/sobre o contorno). Use Ctrl para várias arestas.",
        )

    def _pick_face_keep_open(self, key: str) -> None:
        res = self._run_dialog_unblocked(lambda: pick_face_nonmodal(
            self._doc, self._gui, parent=None, title="Face para a altura",
            hint="Clique na face do modelo que define a altura (o Z da face é usado como referência) e conclua.",
        ))
        self._apply_height_face_pick(key, res)

    def _apply_height_face_pick(self, key: str, res: dict[str, Any] | None) -> None:
        """Aplica (ou cancela) a face escolhida para uma altura da operação."""
        if res is None:
            self._on_height_reset(key)
            return
        self._height_face_data[key] = {
            "ref": list(res["ref"]), "face_z": float(res["z"]), "label": res.get("label", ""),
        }
        self._height_overrides[key] = True
        widgets = self._height_widgets.get(key)
        if widgets is not None:
            self._syncing_heights = True
            self._set_combo(widgets["from"], "face")
            self._set_height_face_text(widgets["from"], res.get("label", ""))
            self._syncing_heights = False
        self._apply_height_reset_state(key)
        self._on_changed()

    def _selection_options_snapshot(self) -> dict[str, Any]:
        kind = self._kind()
        opts: dict[str, Any] = {"kind": kind}
        extra = supports_extra_geometry(kind)
        if extra:
            target = str(getattr(self, "_select_target", "contour") or "contour")
            if target not in EXTRA_GEOMETRY_GROUPS:
                target = "primary"
            opts["group"] = target
            opts["group_refs"] = self._geometry_group_refs_map()
            opts["auto_walls"] = bool(self.extra_auto_walls_check.isChecked())
        show_side = kind in ("mill_contour_2d", "mill_chamfer_2d", "mill_slot") or kind.startswith("wire_")
        if show_side:
            opts["side"] = str(self.side_combo.currentData() or "outside")
            opts["direction"] = str(self.direction_combo.currentData() or "climb")
        elif kind in ("mill_pocket_2d", "mill_circle", "mill_adaptive"):
            opts["direction"] = str(self.direction_combo.currentData() or "climb")
        if kind in ("mill_pocket_2d", "mill_adaptive"):
            opts["boundary_side"] = str(self.boundary_side_combo.currentData() or "inside")
        if isinstance(self._geometry, dict):
            contour_cfg = self._geometry.get("contour")
            if isinstance(contour_cfg, dict) and str(contour_cfg.get("chain_mode", "") or "") == "open":
                opts["selection_mode"] = "open"
        if kind in ("mill_face", "mill_3d_parallel", "mill_3d_roughing", "mill_3d_scallop", "mill_3d_rest"):
            opts["boundary_mode"] = str(self.boundary_mode_combo.currentData() or "stock")
            opts["tool_position"] = str(self.tool_position_combo.currentData() or "inside")
        return opts

    def _apply_selection_options(self, result: dict[str, Any]) -> None:
        if not isinstance(result, dict):
            return
        for key, attr in (("side", "side_combo"), ("direction", "direction_combo"),
                          ("boundary_side", "boundary_side_combo"),
                          ("boundary_mode", "boundary_mode_combo"),
                          ("tool_position", "tool_position_combo")):
            combo = getattr(self, attr, None)
            val = result.get(key)
            if combo is not None and val not in (None, ""):
                self._set_combo(combo, str(val))
        if "auto_walls" in result and hasattr(self, "extra_auto_walls_check"):
            self.extra_auto_walls_check.setChecked(bool(result.get("auto_walls")))
        if "boundary_mode" in result:
            try:
                self._on_boundary_mode_changed()
            except Exception:
                pass
        self._update_arrow_button()
        self._on_changed()

    def _apply_selected_contour_refs(self, refs: list[Any], *, live: bool = False,
                                     group: str = "primary", chain_mode: str | None = None) -> None:
        """Recebe a seleção do viewport e distribui conforme a estratégia."""
        kind = self._kind()
        if getattr(self, "_select_target", "contour") in EXTRA_GEOMETRY_GROUPS and group == "primary":
            group = str(self._select_target)
        if group in EXTRA_GEOMETRY_GROUPS:
            clean = [[str(r[0]), str(r[1])] for r in (refs or [])
                     if isinstance(r, (list, tuple)) and len(r) == 2]
            replace_idx = getattr(self, "_extra_replace_index", None)
            replace_group = getattr(self, "_extra_replace_group", None)
            if replace_idx is not None and replace_group == group:
                existing = self._extra_group_refs(group)
                if clean:
                    if 0 <= int(replace_idx) < len(existing):
                        existing[int(replace_idx)] = clean[0]
                    else:
                        existing.append(clean[0])
                else:
                    if 0 <= int(replace_idx) < len(existing):
                        existing.pop(int(replace_idx))
                clean = existing
            self._extra_replace_index = None
            self._extra_replace_group = None
            auto = bool(getattr(self, "extra_auto_walls_check", None) is not None and
                        self.extra_auto_walls_check.isChecked())
            if group == "wall_geometry" and auto:
                seed: list[Any] = []
                if clean:
                    seed = clean
                elif isinstance(self._geometry, dict):
                    cut = self._extra_group_refs("cut_area")
                    seed = cut or self._selection_refs()
                if seed:
                    try:
                        detected = auto_wall_refs(self._doc, seed)
                    except Exception:
                        detected = []
                    if detected:
                        clean = detected
            if isinstance(self._geometry, dict):
                self._geometry[group] = {"refs": clean, "auto": bool(auto and group == "wall_geometry")}
            self._select_target = "contour"
            self._refresh_extra_geometry_list()
            self._refresh_geometry_list()
            self._update_geometry_info()
            self._on_changed()
            label = EXTRA_GEOMETRY_GROUPS.get(group, group)
            if clean:
                extra_txt = " (detectadas automaticamente)" if group == "wall_geometry" and auto else ""
                self._set_status(f"{label}: {len(clean)} elemento(s) definido(s){extra_txt}.", "info")
            else:
                self._set_status(f"{label}: nenhum elemento selecionado; grupo vazio/automático.", "warn")
            return
        if getattr(self, "_select_target", "contour") == "stock_boundary":
            self._select_target = "contour"
            clean = [[str(r[0]), str(r[1])] for r in refs if isinstance(r, (list, tuple)) and len(r) == 2]
            if isinstance(self._geometry, dict):
                self._geometry["stock_boundary"] = {"refs": clean}
            self.tabs.setCurrentIndex(1)
            self._refresh_geometry_list()
            self._update_geometry_info()
            self._on_changed()
            self._set_status(
                f"Fronteira do bruto definida com {len(clean)} elemento(s)." if clean
                else "Seleção vazia: fronteira do bruto continua automática.", "info",
            )
            return
        rep_idx = getattr(self, "_extra_replace_index", None)
        rep_group = getattr(self, "_extra_replace_group", None)
        if rep_idx is not None and rep_group == "primary":
            existing = self._selection_refs()
            clean = [[str(r[0]), str(r[1])] for r in (refs or [])
                     if isinstance(r, (list, tuple)) and len(r) == 2]
            if clean:
                if 0 <= int(rep_idx) < len(existing):
                    existing[int(rep_idx)] = clean[0]
                else:
                    existing.append(clean[0])
            else:
                if 0 <= int(rep_idx) < len(existing):
                    existing.pop(int(rep_idx))
            self._extra_replace_index = None
            self._extra_replace_group = None
            refs = existing
        if not refs:
            self._set_status("Nenhuma face, sketch ou aresta foi selecionada. Repita a seleção no modelo.", "warn")
            self._on_changed()
            return
        if kind == "mill_drill":
            holes: list[dict[str, Any]] = []
            try:
                holes = detect_holes(self._doc, refs)
            except Exception as exc:
                self._set_status(f"Não foi possível detectar furos: {exc}", "warn")
            same = bool(self.same_diameter_check.isChecked())
            if same and holes:
                try:
                    diameter = float(holes[0].get("diameter", 0.0))
                    all_same = detect_same_diameter_holes(self._doc, diameter)
                    if all_same:
                        holes = all_same
                except Exception:
                    pass
            self._geometry = {
                "holes_source": {"refs": [list(r) for r in refs]},
                "holes": holes,
                "diameter_min": float(self.diameter_min_spin.value()),
                "diameter_max": float(self.diameter_max_spin.value()),
                "same_diameter": same,
            }
            self.tabs.setCurrentIndex(1)
            self._refresh_geometry_list()
            self._on_changed()
            if holes:
                extra = " (mesmo diâmetro)" if same else ""
                self._set_status(
                    f"{len(holes)} furo(s) detectado(s) em {len(refs)} referência(s){extra}. "
                    "Ajuste o filtro de diâmetro se precisar e salve para gerar a furação.",
                    "info",
                )
            else:
                self._set_status(
                    "Nenhum furo detectado. Selecione uma face cilíndrica, uma face com furos internos ou arestas circulares.",
                    "warn",
                )
            return
        open_chain = str(chain_mode or "") == "open"
        if open_chain:
            expanded = [list(r) for r in refs if isinstance(r, (list, tuple)) and len(r) == 2]
        else:
            try:
                expanded = expand_chain_refs(self._doc, refs)
            except Exception:
                expanded = [list(r) for r in refs if isinstance(r, (list, tuple)) and len(r) == 2]
        self._set_contour_refs(expanded, chain_mode=("open" if open_chain else None))
        if kind == "mill_face" and str(self.boundary_mode_combo.currentData()) != "selection":
            # Ao escolher a geometria no seletor, Facear passa a usar a fronteira selecionada.
            self._set_combo(self.boundary_mode_combo, "selection")
            self._on_changed()
        self.tabs.setCurrentIndex(1)
        if live:
            self._set_status(
                f"Seleção ao vivo: {len(expanded)} elemento(s) para {operations.op_type_label(kind)}. "
                "Clique em “Concluir seleção” para terminar.",
                "info",
            )
        else:
            self._set_status(
                f"{len(expanded)} elemento(s) selecionado(s) para {operations.op_type_label(kind)}. "
                "Clique em Criar/Salvar para gerar a trajetória.",
                "info",
            )

    # ================================================ progresso de geração
    def _begin_busy(self, message: str = "Calculando trajetória…") -> None:
        """Mostra barra de progresso se a geração demorar; mantém a janela respondendo."""
        try:
            self._end_busy()
        except Exception:
            pass
        dlg = QtWidgets.QProgressDialog(message, "Cancelar", 0, 100, self)
        dlg.setWindowTitle("FCam — Gerando trajetória")
        _uimsg.style_light(dlg)
        dlg.setWindowModality(QtCore.Qt.ApplicationModal)
        dlg.setMinimumDuration(0)
        dlg.setAutoClose(False)
        dlg.setAutoReset(False)
        dlg.setValue(0)
        dlg.hide()
        self._generation_cancelled = False
        try:
            dlg.canceled.connect(self._on_generation_cancel)
        except Exception:
            pass
        self._progress_dialog = dlg
        self._progress_t0 = time.monotonic()
        try:
            QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        except Exception:
            pass

        def maybe_show() -> None:
            cur = self._progress_dialog
            if cur is None:
                return
            if not cur.isVisible():
                if time.monotonic() - self._progress_t0 >= 0.10:
                    try:
                        cur.show()
                        cur.raise_()
                    except Exception:
                        pass
                else:
                    QtCore.QTimer.singleShot(80, maybe_show)

        QtCore.QTimer.singleShot(80, maybe_show)

    def _on_generation_cancel(self) -> None:
        self._generation_cancelled = True

    def _on_generation_progress(self, percent: int, message: str = "") -> None:
        from .toolpath import GenerationCancelled
        if self._generation_cancelled:
            raise GenerationCancelled("Geração cancelada pelo usuário.")
        dlg = self._progress_dialog
        if dlg is None:
            return
        try:
            dlg.setValue(max(0, min(100, int(percent))))
            if message:
                dlg.setLabelText(message)
            if not dlg.isVisible() and time.monotonic() - self._progress_t0 >= 0.08:
                dlg.show()
                dlg.raise_()
        except Exception:
            pass
        now = time.monotonic()
        if now - getattr(self, "_progress_pump_t", 0.0) < 0.05:
            return
        self._progress_pump_t = now
        try:
            if dlg.isVisible():
                # Com o diálogo visível (modal), processa cliques para o botão
                # Cancelar funcionar; o diálogo bloqueia o painel por baixo.
                QtWidgets.QApplication.processEvents()
            else:
                QtWidgets.QApplication.processEvents(QtCore.QEventLoop.ExcludeUserInputEvents)
        except Exception:
            pass
        if self._generation_cancelled:
            raise GenerationCancelled("Geração cancelada pelo usuário.")

    def _end_busy(self) -> None:
        dlg = self._progress_dialog
        self._progress_dialog = None
        if dlg is not None:
            try:
                dlg.close()
                dlg.deleteLater()
            except Exception:
                pass
            try:
                QtWidgets.QApplication.restoreOverrideCursor()
            except Exception:
                pass

    # ============================================================ salvar
    def _on_accept(self) -> None:
        if getattr(self, "_live_selecting", False):
            self._finish_live_selection(apply=True)
        params = self._collect_params()
        tool_data = self._get_tool_data()
        ctx = self._stock_context()
        errors = op.validate_parameters(params, tool_data, ctx, setup=self._get_setup())
        name = self.name_edit.text().strip()
        if not name:
            errors.insert(0, "Informe um nome para a operação.")
        kind = str(self.kind_combo.currentData())
        if kind in ("mill_contour_2d", "mill_chamfer_2d", "mill_slot") and not self._contour_refs():
            errors.insert(0, "Selecione o contorno no modelo (aba Geometria) antes de salvar.")
        if kind == "mill_face" and str(self.boundary_mode_combo.currentData()) == "selection" and not self._contour_refs():
            errors.insert(0, "Com Fronteira = Seleção, selecione faces, arestas ou sketch da fronteira (aba Geometria).")
        if kind == "mill_pocket_2d" and not (self._contour_refs() or self._extra_group_refs("cut_area")):
            errors.insert(0, "Selecione a face do fundo ou o contorno da cavidade (ou Cut Area) antes de salvar.")
        selected_setup = self._get_setup()
        if selected_setup is not None and not camdoc.setup_compatible(selected_setup, self._family):
            label = {"milling": "fresamento", "turning": "torneamento", "wire": "fio"}.get(self._family, self._family)
            errors.insert(0, f"O setup selecionado não é compatível com {label}. Escolha ou crie um setup compatível.")
        if kind in ("mill_bore", "mill_circle", "mill_thread", "mill_trace", "mill_engrave") and not self._contour_refs():
            errors.insert(0, "Selecione a geometria da operação (aba Geometria) antes de salvar.")
        if uses_boundary_list(kind) and not (self._contour_refs() or self._extra_group_refs("cut_area")):
            errors.insert(0, "Selecione a geometria da operação (contorno ou Cut Area) antes de salvar.")
        if kind == "mill_drill":
            self._geometry["same_diameter"] = bool(self.same_diameter_check.isChecked())
            if not self._selection_refs():
                errors.insert(0, "Selecione faces com furos ou arestas circulares (aba Geometria) antes de salvar.")
            elif not self._filtered_holes()[0]:
                all_holes = self._filtered_holes()[3]
                if all_holes:
                    errors.insert(0, "Nenhum furo na faixa de diâmetro selecionada. Ajuste o filtro de diâmetro.")
                else:
                    errors.insert(0, "Nenhum furo foi detectado na seleção. Escolha uma face com furos internos ou arestas circulares.")
            else:
                self._geometry["diameter_min"] = float(self.diameter_min_spin.value())
                self._geometry["diameter_max"] = float(self.diameter_max_spin.value())
        param_errors = errors
        try:
            param_warns = op.parameter_warnings(params, tool_data, ctx, kind=kind, setup=self._get_setup())
        except Exception:
            param_warns = []
        self._show_field_issues(param_errors, param_warns)
        if errors:
            self._set_status("Corrija os erros antes de salvar (campos destacados em vermelho).", "error")
            _uimsg.warning(
                self, "Não foi possível salvar a operação",
                "Corrija os pontos abaixo:\n\n" + "\n".join(f"• {msg}" for msg in errors),
            )
            return
        tool_obj = self._get_tool()
        setup_obj = self._get_setup()
        self._stop_live_preview()
        self._clear_live_preview_objects()
        gen_result: dict[str, Any] | None = None
        try:
            if setup_obj is None:
                setup_obj = camdoc.add_setup(
                    self._doc, self._job,
                    operation_type=FAMILY_OPERATION_TYPE.get(self._family, "Milling"),
                    apply_user_defaults=True,
                )
                self._job.ActiveSetup = setup_obj
            if self._op is None:
                operation = camdoc.add_operation(
                    self._doc, kind, job=self._job, setup=setup_obj, tool=tool_obj,
                    label=name, parameters=params,
                )
                self.created_operation = operation
            else:
                operation = self._op
                old_setup = getattr(operation, "Setup", None)
                operation.Setup = setup_obj
                if old_setup is not setup_obj:
                    camdoc.refresh_setup_tree(old_setup, setup_obj)
                operation.Tool = tool_obj
                operation.Proxy.set_parameters(operation, params)
                if name != operation.Label:
                    operation.Label = camdoc._unique_plain_label(self._doc, name)
            operation.Proxy.set_geometry(operation, self._geometry)
            if tool_obj is not None:
                try:
                    self._job.LastTool = str(getattr(tool_obj, "Name", "") or "")
                except Exception:
                    pass
            if kind in SUPPORTED_KINDS:
                from . import toolpath as _tpmod
                self._begin_busy("Calculando trajetória…")
                try:
                    _tpmod.set_progress_callback(self._on_generation_progress)
                    _tpmod.report_progress(5, "Calculando trajetória…")
                    gen_result = generate_operation(operation)
                finally:
                    try:
                        _tpmod.set_progress_callback(None)
                    except Exception:
                        pass
                    self._end_busy()
                if gen_result.get("ok"):
                    viewport_preview.show_toolpath(
                        operation, gen_result.get("moves", []), origin=gen_result.get("origin"),
                        boundaries=gen_result.get("boundaries"),
                        boundary_z=gen_result.get("boundary_z"),
                    )
                else:
                    viewport_preview.clear_toolpath(operation)
            else:
                operation.ToolpathJson = "[]"
                operation.Status = "Rascunho"
                operation.StatusMessage = "Geração desta família de operação ainda não implementada."
            self._doc.recompute()
        except Exception as exc:
            _uimsg.warning(self, "Não foi possível salvar a operação", str(exc))
            return
        if gen_result is not None and isinstance(gen_result, dict) and gen_result.get("cancelled"):
            self._set_status("Geração cancelada; operação salva sem trajetória (rascunho).", "info")
        elif gen_result is not None and not gen_result.get("ok"):
            _uimsg.warning(
                self, "Operação salva, mas a trajetória não foi gerada",
                str(gen_result.get("error", "Falha ao gerar a trajetória."))
                + "\n\nA operação ficou com estado Erro na árvore; edite-a para corrigir.",
            )
        self.accept()

    def reject(self) -> None:
        if getattr(self, "_live_selecting", False):
            self._finish_live_selection(apply=False)
        super().reject()

    # ------------------------------------------------------------ ilustração
    def done(self, result: int) -> None:
        self._unhook_illustration()
        super().done(result)

    def _unhook_illustration(self) -> None:
        if getattr(self, "_focus_hooked", False):
            self._focus_hooked = False
            try:
                QtWidgets.QApplication.instance().focusChanged.disconnect(self._on_focus_illustration)
            except Exception:
                pass

    def _widget_attr(self, widget: Any) -> str:
        """Nome do atributo do editor que contém o widget (sobe pelos pais: spin → line edit)."""
        if not self._focus_attr_cache:
            for name, val in vars(self).items():
                if isinstance(val, QtWidgets.QWidget):
                    self._focus_attr_cache[id(val)] = name
            for key, widgets in (getattr(self, "_height_widgets", {}) or {}).items():
                for part, w in widgets.items():
                    if isinstance(w, QtWidgets.QWidget):
                        self._focus_attr_cache[id(w)] = f"height_{key}_{part}"
        w = widget
        for _ in range(4):
            if w is None:
                break
            name = self._focus_attr_cache.get(id(w))
            if name:
                return name
            w = w.parentWidget()
        return ""

    def _on_focus_illustration(self, _old: Any, new: Any) -> None:
        try:
            if new is None or not self.isAncestorOf(new):
                return
            attr = self._widget_attr(new)
            if not attr:
                return
            if self.tabs.currentIndex() == 0 or attr.startswith(("tool_", "apply_tool")):
                self.side_stack.setCurrentWidget(self.preview)
                return
            from .param_illustration import topic_for_attr
            self.illustration.set_context(self._kind(), topic=topic_for_attr(attr, self._kind()))
            self.side_stack.setCurrentWidget(self.illustration)
        except RuntimeError:  # diálogo já destruído
            self._unhook_illustration()
        except Exception:
            pass

    def _on_tab_changed_illustration(self, index: int) -> None:
        try:
            from .theme import install_tooltip_filter
            install_tooltip_filter(self)   # campos criados depois também com dica clara
        except Exception:
            pass
        try:
            from .param_illustration import default_topic
            if index == 0:
                self.side_stack.setCurrentWidget(self.preview)
                return
            title = self.tabs.tabText(index)
            kind = self._kind()
            topic = {"Alturas": "heights", "Ligações": "ramp"}.get(title) or default_topic(kind)
            self.illustration.set_context(kind, topic=topic)
            self.side_stack.setCurrentWidget(self.illustration)
        except Exception:
            pass

    def keyPressEvent(self, event: Any) -> None:  # noqa: N802
        try:
            if event.key() == QtCore.Qt.Key_Escape and getattr(self, "_live_selecting", False):
                self._finish_live_selection(apply=True)
                return
        except Exception:
            pass
        super().keyPressEvent(event)


def _operation_dialog_with_loading(doc: Any, job: Any, operation: Any | None = None, *,
                                   parent: Any | None = None, freecad_gui: Any | None = None,
                                   initial_kind: str | None = None,
                                   family: str | None = None) -> OperationDialog:
    """Cria a janela da operação exibindo o cursor de espera (sem diálogo extra)."""
    app = QtWidgets.QApplication.instance()
    main_window = None
    old_cursor = None
    cursor_set = False
    if app is not None:
        busy = QtGui.QCursor(QtCore.Qt.WaitCursor)
        QtWidgets.QApplication.setOverrideCursor(busy)
        cursor_set = True
        try:
            if freecad_gui is not None and hasattr(freecad_gui, "getMainWindow"):
                main_window = freecad_gui.getMainWindow()
        except Exception:
            main_window = None
        if main_window is not None:
            try:
                old_cursor = main_window.cursor()
                main_window.setCursor(busy)
            except Exception:
                old_cursor = None
        # Deixa o event loop pintar o cursor (e o SO atualizar o ponteiro)
        # antes do trabalho pesado de construção da janela.
        try:
            loop = QtCore.QEventLoop()
            QtCore.QTimer.singleShot(80, loop.quit)
            loop.exec_()
        except Exception:
            pass
    try:
        return OperationDialog(
            doc, job, operation, parent=parent, freecad_gui=freecad_gui,
            initial_kind=initial_kind, family=family,
        )
    finally:
        if main_window is not None:
            try:
                if old_cursor is not None:
                    main_window.setCursor(old_cursor)
                else:
                    main_window.unsetCursor()
            except Exception:
                pass
        if cursor_set:
            try:
                current = QtWidgets.QApplication.overrideCursor()
                # Remove somente o nosso cursor de espera (não mexe em cursores
                # que o FreeCAD possa ter empilhado nesse meio-tempo).
                if current is not None and current.shape() == QtCore.Qt.WaitCursor:
                    QtWidgets.QApplication.restoreOverrideCursor()
            except Exception:
                pass


def new_operation_dialog(doc: Any, job: Any, *, parent: Any | None = None,
                         freecad_gui: Any | None = None,
                         initial_kind: str | None = None,
                         family: str | None = None) -> OperationDialog:
    return _operation_dialog_with_loading(
        doc, job, parent=parent, freecad_gui=freecad_gui,
        initial_kind=initial_kind, family=family,
    )


def edit_operation(operation: Any) -> bool:
    """Abre o painel para uma operação existente (usado no duplo clique)."""
    import FreeCADGui as Gui  # type: ignore

    doc = operation.Document
    job = next((o for o in getattr(operation, "InList", []) if hasattr(o, "ActiveSetup")), None) or camdoc.ensure_job(doc)
    dialog = _operation_dialog_with_loading(doc, job, operation, parent=None, freecad_gui=Gui)
    dialog.exec_()
    return True
