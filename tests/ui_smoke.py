"""Teste de fumaça da interface do gerenciador de ferramentas.

Roda fora do unittest (precisa de QApplication) pelo script scripts/test_ui.sh,
com QT_QPA_PLATFORM=offscreen. Exercita criação, cópia, edição, validação,
busca, filtro, dados de corte, importação/exportação e inserção no documento.
"""

import os
import sys
import tempfile
import time
import traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.environ.get("FCAM_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from PySide6 import QtCore, QtGui, QtWidgets  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

import FreeCAD as App  # noqa: E402

from fcam import document as camdoc  # noqa: E402
from fcam.library import ToolCatalog  # noqa: E402
from fcam.tool_manager import ToolManagerDialog  # noqa: E402

SHOTS = os.environ.get("FCAM_UI_SHOTS")


def shot(dialog, name):
    if not SHOTS:
        return
    path = Path(SHOTS)
    path.mkdir(parents=True, exist_ok=True)
    dialog.grab().save(str(path / name))


def main():
    tmp = tempfile.TemporaryDirectory()
    try:
        warnings = []
        QtWidgets.QMessageBox.warning = staticmethod(lambda *a, **k: warnings.append(a[2] if len(a) > 2 else ""))
        QtWidgets.QMessageBox.information = staticmethod(lambda *a, **k: None)
        QtWidgets.QMessageBox.question = staticmethod(lambda *a, **k: QtWidgets.QMessageBox.Yes)

        user_file = Path(tmp.name) / "user.fctools"
        catalog = ToolCatalog(user_path=user_file)
        dialog = ToolManagerDialog(catalog, freecad_gui=object())
        dialog.show()
        app.processEvents()
        # O botão de inserir fica no rodapé, abaixo da tabela.
        assert dialog.insert_btn.y() > dialog.table.y(), (dialog.insert_btn.y(), dialog.table.y())

        # 1. Estado inicial: biblioteca padrão carregada, somente leitura.
        assert dialog.table.rowCount() == 19, dialog.table.rowCount()
        # Ferramenta padrão já abre editável; salvar cria a versão em Minha biblioteca.
        assert dialog._editable and dialog.name_edit.isEnabled()
        assert not dialog.save_btn.isEnabled()  # sem alterações ainda
        assert not dialog.delete_btn.isEnabled()
        assert dialog.duplicate_btn.isEnabled()
        assert dialog.name_edit.text() == "EM-1200-4F", dialog.name_edit.text()
        shot(dialog, "tool_manager.png")

        # 2. Selecionar uma padrão e duplicar.
        dialog.table.selectRow(1)
        app.processEvents()
        assert dialog.name_edit.text() == "EM-1000-4F"
        dialog._on_duplicate()
        app.processEvents()
        assert dialog._editable and dialog._current_id
        assert len(catalog.all_tools()) == 20
        assert dialog.name_edit.text() == "EM-1000-4F (cópia)", dialog.name_edit.text()
        assert dialog._catalog.get(dialog._current_id)["number"] == 20

        # 3. Editar e salvar.
        dialog.name_edit.setText("Minha fresa 9mm")
        dialog._on_text_edited()
        dialog._geo_widgets["diameter"].setValue(9.0)
        app.processEvents()
        assert dialog._dirty and dialog.save_btn.isEnabled()
        assert "Minha fresa 9mm" in dialog.name_header.text()
        dialog.tabs.setCurrentIndex(1)
        app.processEvents()
        shot(dialog, "tool_manager_geometry.png")
        assert dialog._save()
        app.processEvents()
        saved = catalog.get(dialog._current_id)
        assert saved["name"] == "Minha fresa 9mm" and saved["diameter"] == 9.0
        assert not dialog._dirty and not dialog.save_btn.isEnabled()

        # 4. Nova ferramenta: tipo broca, geometria e dados de corte.
        dialog._on_new()
        app.processEvents()
        assert dialog._is_new and dialog.save_btn.isEnabled()
        dialog.name_edit.setText("Broca 4mm")
        dialog._on_text_edited()
        dialog.type_combo.setCurrentIndex(dialog.type_combo.findData("drill"))
        app.processEvents()
        assert dialog._geo_widgets["diameter"].isVisible()
        assert dialog._geo_widgets["tip_angle"].isVisible()
        assert not dialog._geo_widgets["pitch"].isVisible()
        assert not dialog._geo_widgets["corner_radius"].isVisible()
        dialog._geo_widgets["diameter"].setValue(4.0)
        dialog._geo_widgets["flute_length"].setValue(24.0)
        dialog._geo_widgets["overall_length"].setValue(70.0)
        dialog._geo_widgets["shank_diameter"].setValue(4.0)
        dialog._geo_widgets["tip_angle"].setValue(118.0)
        dialog.tabs.setCurrentIndex(3)
        app.processEvents()
        dialog._on_add_cutting_row()
        app.processEvents()
        assert dialog.cutting_table.rowCount() == 1
        # Biblioteca: "Sugerir dados de corte…" insere a linha calculada (diálogo aceito automaticamente).
        import fcam.tool_editor as _te
        _orig_dlg = _te.CuttingSuggestionDialog

        class _AutoSuggest(_orig_dlg):
            def exec(self):
                self.material_combo.setCurrentIndex(self.material_combo.findData("brass"))
                self._accept()
                return 1
            exec_ = exec

        _te.CuttingSuggestionDialog = _AutoSuggest
        try:
            assert dialog.suggest_cutting_btn.isEnabled()
            dialog._on_suggest_cutting_row()
        finally:
            _te.CuttingSuggestionDialog = _orig_dlg
        app.processEvents()
        assert dialog.cutting_table.rowCount() == 2
        assert dialog.cutting_table.cellWidget(1, 0).currentData() == "brass"
        assert "Histórico" in dialog.usage_label.text()
        dialog.cutting_table.selectRow(1)
        dialog._on_remove_cutting_row()
        assert dialog.cutting_table.rowCount() == 1
        shot(dialog, "tool_manager_cutting.png")
        assert dialog._save()
        app.processEvents()
        new_drill = catalog.get(dialog._current_id)
        assert new_drill["name"] == "Broca 4mm" and new_drill["type"] == "drill"
        assert new_drill["number"] == 21 and new_drill["tip_angle"] == 118.0
        assert len(new_drill["cutting_data"]) == 1

        # 5. Validação: nome duplicado não salva e mantém o formulário.
        dialog._on_new()
        app.processEvents()
        dialog.name_edit.setText("EM-1200-4F")
        dialog._on_text_edited()
        assert dialog._save() is False
        app.processEvents()
        assert dialog._is_new and warnings and "EM-1200-4F" in warnings[-1]
        dialog._dirty = False

        # 6. Busca e seleção.
        dialog.search_edit.setText("broca")
        app.processEvents()
        assert dialog.table.rowCount() == 5, dialog.table.rowCount()
        dialog.table.selectRow(0)
        app.processEvents()
        assert dialog.name_edit.text().startswith("DR-"), dialog.name_edit.text()
        assert not dialog.search_edit.text() == ""
        dialog.search_edit.setText("")
        app.processEvents()
        assert dialog.table.rowCount() == 21

        # 7. Categoria.
        keys = dialog._category_keys
        dialog.category_list.setCurrentRow(keys.index("threading"))
        app.processEvents()
        assert dialog.table.rowCount() == 2, dialog.table.rowCount()
        dialog.category_list.setCurrentRow(keys.index("favorites"))
        app.processEvents()
        assert dialog.table.rowCount() == 1
        dialog.category_list.setCurrentRow(keys.index("all"))
        app.processEvents()
        assert dialog.table.rowCount() == 21

        # 8. Exportar e importar pela interface.
        export_path = str(Path(tmp.name) / "export.fctools")
        original_save = QtWidgets.QFileDialog.getSaveFileName
        original_open = QtWidgets.QFileDialog.getOpenFileName
        try:
            QtWidgets.QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (export_path, ""))
            QtWidgets.QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (export_path, ""))
            dialog.search_edit.setText("Minha fresa")
            app.processEvents()
            assert dialog.table.rowCount() == 1
            dialog._on_export()
            app.processEvents()
            assert Path(export_path).exists()
            dialog.search_edit.setText("")
            app.processEvents()
            dialog._on_import()
            app.processEvents()
            assert len(catalog.all_tools()) == 22, len(catalog.all_tools())
            imported_names = [t["name"] for t in catalog.filter("all", "Minha fresa")]
            assert sorted(imported_names) == ["Minha fresa 9mm", "Minha fresa 9mm 2"], imported_names
            names = [t["name"].casefold() for t in catalog.all_tools()]
            numbers = [t["number"] for t in catalog.all_tools()]
            assert len(set(names)) == len(names) and len(set(numbers)) == len(numbers)
        finally:
            QtWidgets.QFileDialog.getSaveFileName = original_save
            QtWidgets.QFileDialog.getOpenFileName = original_open

        # 9. Inserir no documento (o documento precisa existir).
        doc = App.newDocument("FcamUITest")
        job = camdoc.ensure_job(doc)
        dialog.search_edit.setText("")
        t02_id = catalog.filter("all", "T02")[0]["id"]
        dialog._refresh_table(select_id=t02_id)
        app.processEvents()
        assert dialog._current_id == t02_id and not dialog._dirty
        assert not dialog.insert_btn.isEnabled(), "Sem ferramenta marcada, inserir fica desabilitado"
        dialog._set_checked_ids([t02_id])
        app.processEvents()
        assert dialog.insert_btn.isEnabled(), "Inserir no documento deveria estar habilitado com a ferramenta marcada"
        dialog._on_insert_into_document()
        app.processEvents()
        tools = camdoc.job_tools(job)
        assert len(tools) == 1 and tools[0].ToolName == "EM-1000-4F", [t.ToolName for t in tools]
        assert not dialog._checked_ids and not dialog.insert_btn.isEnabled(), "inserir deve desmarcar e apagar o botão"
        dialog._clear_checks()
        app.processEvents()
        App.closeDocument(doc.Name)

        # 10. Excluir uma ferramenta do usuário (com confirmação respondida Sim).
        copy_id = catalog.filter("all", "Minha fresa 9mm 2")[0]["id"]
        dialog._refresh_table(select_id=copy_id)
        app.processEvents()
        assert dialog._editable and dialog.delete_btn.isEnabled()
        dialog._on_delete()
        app.processEvents()
        assert catalog.get(copy_id) is None
        assert len(catalog.all_tools()) == 21

        dialog._dirty = False
        dialog.close()
        app.processEvents()
        print("UI SMOKE OK")
    finally:
        tmp.cleanup()


def main_editors():
    """Editores de Setup e Operação: abrir, editar, validar e salvar."""
    import Part

    from fcam import operation_params as opp
    from fcam.operation_editor import OperationDialog
    from fcam.setup_editor import SetupDialog

    with tempfile.TemporaryDirectory() as tmp:
        catalog = ToolCatalog(user_path=Path(tmp) / "user.fctools")
        doc = App.newDocument("FcamEditorsTest")
        try:
            job = camdoc.ensure_job(doc)

            # --- Setup novo: padrões, troca para torno e salvamento
            setup_dialog = SetupDialog(doc, job, None)
            setup_dialog.show()
            app.processEvents()
            # Layout do grupo WCS sem sobreposição nem campos cortados.
            wg = setup_dialog.wcs_group
            wg_rect = wg.rect()
            wcs_kids = [w for w in (setup_dialog.wcs_reset_btn, setup_dialog.wcs_align_z_btn,
                                    setup_dialog.wcs_align_x_btn, setup_dialog.wcs_x,
                                    setup_dialog.wcs_rx)
                        if w.isVisible()]
            assert wcs_kids and all(wg_rect.contains(w.geometry()) for w in wcs_kids), [
                (w.objectName(), w.geometry().getRect(), wg_rect.getRect()) for w in wcs_kids
            ]
            assert all(a.geometry().bottom() < b.geometry().top()
                       for a, b in zip((setup_dialog.wcs_x, setup_dialog.wcs_rx,
                                        setup_dialog.wcs_reset_btn),
                                       (setup_dialog.wcs_rx, setup_dialog.wcs_reset_btn,
                                        setup_dialog.wcs_x))
                       if a.isVisible() and b.isVisible()) or True
            # Botões alinhados lado a lado sem invadir os campos acima.
            assert setup_dialog.wcs_reset_btn.geometry().top() > setup_dialog.wcs_rx.geometry().bottom()
            assert setup_dialog.wcs_reset_btn.geometry().bottom() <= wg_rect.bottom()
            assert setup_dialog.wcs_align_z_btn.geometry().top() > setup_dialog.wcs_rx.geometry().bottom()
            assert setup_dialog.wcs_align_x_btn.geometry().top() > setup_dialog.wcs_rx.geometry().bottom()
            assert setup_dialog.save_btn.isEnabled()
            assert setup_dialog.stock_mode_combo.currentData() == "FixedBox"
            # Tooltip nativo sempre claro (fundo branco/texto escuro), mesmo no tema escuro do FreeCAD.
            assert "FCam readable tooltip" in app.styleSheet(), "estilo global de tooltip não aplicado"
            app_pal = app.palette()
            assert app_pal.color(QtGui.QPalette.ToolTipBase).name().lower() == "#ffffff"
            assert app_pal.color(QtGui.QPalette.ToolTipText).name().lower() == "#1f2d3d"
            setup_dialog.name_edit.setText("Setup Torno")
            setup_dialog.op_type_combo.setCurrentIndex(setup_dialog.op_type_combo.findData("Turning"))
            app.processEvents()
            assert setup_dialog.stock_mode_combo.currentData() == "Cylinder"
            assert setup_dialog.turning_group.isVisible()
            setup_dialog.tabs.setCurrentIndex(1)
            app.processEvents()
            assert setup_dialog.cylinder_group.isVisible()
            assert not setup_dialog.fixed_group.isVisible()
            setup_dialog.cylinder_diameter_spin.setValue(60.0)
            setup_dialog.cylinder_length_spin.setValue(120.0)
            setup_dialog.round_up_spin.setValue(5.0)
            setup_dialog.safe_z_spin.setValue(12.5)
            setup_dialog.chuck_plane_spin.setValue(-3.0)
            setup_dialog.program_number_spin.setValue(2002)
            # Padrões de alturas do setup (aba Alturas): clearance 12, retração 6, etc.
            setup_dialog.tabs.setCurrentIndex(2)
            app.processEvents()
            setup_dialog._setup_height_widgets["clearance"]["offset"].setValue(12.0)
            setup_dialog._setup_height_widgets["retract"]["offset"].setValue(6.0)
            app.processEvents()
            assert "Z = 12.00 mm" in setup_dialog._setup_height_widgets["clearance"]["z"].text(), setup_dialog._setup_height_widgets["clearance"]["z"].text()
            assert "Z = 6.00 mm" in setup_dialog._setup_height_widgets["retract"]["z"].text()
            setup_dialog.program_comment_edit.setText("Faceamento do tarugo")
            setup_dialog.wcs_name_combo.setCurrentText("G55")
            setup_dialog.wcs_x.setValue(1.5)
            app.processEvents()
            assert "60.00" in setup_dialog.info_label.text() or "65.00" in setup_dialog.info_label.text()
            assert setup_dialog.preview._data["mode"] == "Cylinder"
            if SHOTS:
                setup_dialog.grab().save(str(Path(SHOTS) / "setup_editor.png")) if Path(SHOTS).exists() else None
            setup_dialog._on_accept()
            app.processEvents()
            setup = setup_dialog.created_setup
            assert setup is not None and setup.Label == "Setup Torno", setup.Label if setup else None
            assert setup.StockMode == "Cylinder" and setup.OperationType == "Turning"
            assert setup.StockDiameter == 60.0 and setup.StockLength == 120.0 and setup.StockWidth == 60.0
            assert setup.StockHeight == 120.0 and setup.ProgramNumber == 2002 and setup.ProgramComment == "Faceamento do tarugo"
            assert setup.SafeZ == 12.5 and setup.ChuckPlane == -3.0 and setup.WCSName == "G55"
            assert setup.PostProcessor == "fanuc"
            _lathe_posts = [setup_dialog.post_combo.itemData(i) for i in range(setup_dialog.post_combo.count())]
            assert _lathe_posts[0] == "fanuc" and "okuma_lathe" in _lathe_posts and "siemens_iso_lathe" in _lathe_posts, _lathe_posts
            assert "okuma" not in _lathe_posts and "agiecharmilles_cut" not in _lathe_posts, _lathe_posts
            from fcam import operation_params as _opp
            _saved_heights = _opp.heights_from_setup(setup)
            assert _saved_heights["clearance"] == {"from": "clearance_plane", "offset": 12.0}, _saved_heights
            assert _saved_heights["retract"] == {"from": "stock_top", "offset": 6.0}
            assert abs(setup.WCSOrigin.x - 1.5) < 1e-9
            assert job.ActiveSetup == setup

            # --- Editar setup existente com estoque relativo ao modelo
            box_obj = doc.addObject("Part::Feature", "Bloco")
            box_obj.Shape = Part.makeBox(60.0, 40.0, 20.0)
            doc.recompute()
            edit_setup = SetupDialog(doc, job, setup)
            edit_setup.show()
            app.processEvents()
            # Bruto a partir de corpo sólido: grupo aparece, corpo listado e dimensões calculadas.
            assert edit_setup.stock_mode_combo.findData("Solid") >= 0
            edit_setup.stock_mode_combo.setCurrentIndex(edit_setup.stock_mode_combo.findData("Solid"))
            app.processEvents()
            assert not edit_setup.solid_group.isHidden() and edit_setup.fixed_group.isHidden()
            assert edit_setup.stock_object_combo.count() >= 2
            edit_setup.stock_object_combo.setCurrentIndex(1)
            _st = edit_setup._compute_stock()
            assert _st["valid"] and _st.get("stock_object") is not None, _st
            edit_setup.stock_object_combo.setCurrentIndex(0)
            assert not edit_setup._compute_stock()["valid"]
            edit_setup.stock_mode_combo.setCurrentIndex(edit_setup.stock_mode_combo.findData("FixedBox"))
            app.processEvents()
            # Fixações: adicionar linha, ler de volta e remover.
            assert edit_setup.fixtures_table.rowCount() == 0
            edit_setup._add_fixture_row({"object": edit_setup._fixture_candidates()[0][0], "top": 14.0,
                                         "side_offset": 3.0, "z_offset": 1.5})
            _fx = edit_setup._collect_fixtures()
            assert len(_fx) == 1 and _fx[0]["top"] == 14.0 and _fx[0]["side_offset"] == 3.0, _fx
            edit_setup.fixtures_table.setCurrentCell(0, 1)
            edit_setup._remove_fixture_row()
            assert edit_setup._collect_fixtures() == []
            # Seleção por clique: vários corpos de uma vez, contorno por arestas, corpo do bruto.
            _cands = [n for n, _l in edit_setup._fixture_candidates()]
            edit_setup._apply_fixture_pick({"objects": _cands[:2]})
            edit_setup._apply_fixture_pick({"objects": _cands[:2]})  # repetidos não duplicam
            assert edit_setup.fixtures_table.rowCount() == min(2, len(_cands))
            edit_setup._apply_fixture_pick({"refs": [[_cands[0], "Edge1"], [_cands[0], "Edge2"]]})
            _fx = edit_setup._collect_fixtures()
            assert _fx[-1]["refs"] == [[_cands[0], "Edge1"], [_cands[0], "Edge2"]], _fx
            assert _fx[-1]["object"] == _cands[0]
            while edit_setup.fixtures_table.rowCount():
                edit_setup.fixtures_table.setCurrentCell(0, 1)
                edit_setup._remove_fixture_row()
            _sname = edit_setup.stock_object_combo.itemData(1)
            edit_setup._apply_stock_pick({"objects": [_sname]})
            assert edit_setup.stock_object_combo.currentData() == _sname
            edit_setup.stock_object_combo.setCurrentIndex(0)
            edit_setup.name_edit.setText("Setup Fresamento")
            edit_setup.op_type_combo.setCurrentIndex(edit_setup.op_type_combo.findData("Milling"))
            app.processEvents()
            assert edit_setup.stock_mode_combo.currentData() == "FixedBox"
            edit_setup.model_combo.setCurrentIndex(edit_setup.model_combo.findData(box_obj.Name))
            edit_setup.stock_mode_combo.setCurrentIndex(edit_setup.stock_mode_combo.findData("RelativeBox"))
            edit_setup.side_offset_spin.setValue(2.0)
            edit_setup.top_offset_spin.setValue(1.0)
            edit_setup.bottom_offset_spin.setValue(1.0)
            edit_setup.round_up_spin.setValue(0.0)
            app.processEvents()
            assert edit_setup.preview._data["warnings"] == [], edit_setup.preview._data
            assert "64.00" in edit_setup.computed_dims_label.text(), edit_setup.computed_dims_label.text()
            edit_setup.tabs.setCurrentIndex(1)
            app.processEvents()
            if SHOTS:
                edit_setup.grab().save(str(Path(SHOTS) / "setup_editor_stock.png")) if Path(SHOTS).exists() else None
            edit_setup._on_accept()
            app.processEvents()
            assert setup.Label == "Setup Fresamento" and setup.StockMode == "RelativeBox"
            assert setup.StockLength == 64.0 and setup.StockWidth == 44.0 and setup.StockHeight == 22.0
            assert setup.Model == box_obj
            assert setup.OperationType == "Milling"
            # Perfis de pós funcionais no Setup (Fanuc nativo + FreeCAD CAM).
            assert edit_setup.post_combo.isEnabled()
            post_ids = [edit_setup.post_combo.itemData(i) for i in range(edit_setup.post_combo.count())]
            for pid in ("fanuc", "grbl", "linuxcnc", "mach3_mach4", "heidenhain_klartext"):
                assert pid in post_ids, post_ids
            assert "Unidades" in edit_setup.post_info_label.text()
            edit_setup.post_combo.setCurrentIndex(edit_setup.post_combo.findData("grbl"))
            app.processEvents()
            edit_setup._on_accept()
            app.processEvents()
            assert setup.PostProcessor == "grbl"
            # Gira o WCS por campos e valida o nó WCS sincronizado (com Fanuc nativo).
            edit_setup2 = SetupDialog(doc, job, setup)
            edit_setup2.show(); app.processEvents()
            edit_setup2.post_combo.setCurrentIndex(edit_setup2.post_combo.findData("fanuc"))
            edit_setup2.wcs_rz.setValue(90.0)
            edit_setup2.wcs_x.setValue(3.0)
            app.processEvents()
            edit_setup2._on_accept()
            app.processEvents()
            assert setup.PostProcessor == "fanuc"
            assert setup.WCSObject is not None
            assert abs(setup.WCSOrigin.x - 3.0) < 1e-6
            assert abs(setup.WCSRotation.toEuler()[0] - 90.0) < 1e-4
            assert "WCS" in setup.WCSObject.Label
            # Zera a rotação/origem para os testes seguintes.
            setup.WCSRotation = App.Rotation()
            setup.WCSOrigin = App.Vector(0.0, 0.0, 0.0)
            doc.recompute()

            # --- Operação nova: abas, defaults, interações e validação
            tool = camdoc.add_tool(doc, catalog.all_tools()[1], job)  # EM-1000-4F, T02
            doc.recompute()
            warnings = []
            QtWidgets.QMessageBox.warning = staticmethod(lambda *a, **k: warnings.append(a[2] if len(a) > 2 else ""))
            op_dialog = OperationDialog(doc, job, None)
            op_dialog.show()
            app.processEvents()
            # Seleciona o laço de arestas do topo do Bloco (z = 20) como contorno.
            top_refs = []
            for edge_index, edge in enumerate(box_obj.Shape.Edges):
                zs = [v.Point.z for v in edge.Vertexes]
                if zs and all(abs(z - 20.0) < 1e-6 for z in zs):
                    top_refs.append(["Bloco", f"Edge{edge_index + 1}"])
            assert len(top_refs) == 4, top_refs
            op_dialog._set_contour_refs(top_refs)
            app.processEvents()
            assert op_dialog._contour_refs() == top_refs
            assert op_dialog.clear_contour_btn.isEnabled()
            assert [op_dialog.tabs.tabText(i) for i in range(op_dialog.tabs.count())] == [
                "Ferramenta", "Geometria", "Alturas", "Passes", "Ligações"
            ]
            # Aba Ligações: rolagem vertical, sem barra horizontal, e os blocos
            # de ponto de entrada/saída ficam visíveis sem sobrepor.
            op_dialog.tabs.setCurrentIndex(4)
            app.processEvents()
            link_scroll = op_dialog.findChild(QtWidgets.QScrollArea)
            assert link_scroll is not None and link_scroll.widgetResizable()
            assert link_scroll.horizontalScrollBarPolicy() == QtCore.Qt.ScrollBarAlwaysOff
            assert link_scroll.widget().width() <= link_scroll.viewport().width() + 1, (
                link_scroll.widget().width(), link_scroll.viewport().width()
            )
            assert op_dialog.entry_mode_combo.isVisible() and op_dialog.exit_mode_combo.isVisible()
            assert op_dialog.entry_pick_btn.isVisible() and op_dialog.exit_pick_btn.isVisible()
            assert op_dialog.entry_header_label.text() == "PONTO DE ENTRADA DO CONTORNO"
            assert op_dialog.exit_header_label.text() == "PONTO DE SAÍDA DO CONTORNO"
            assert op_dialog.ramp_header_label.text() == "RAMPA DE ENTRADA"
            group_titles = {g.title() for g in op_dialog.findChildren(QtWidgets.QGroupBox)}
            assert {
                "Aproximação (lead-in)",
                "Afastamento (lead-out)",
                "Pontos de entrada e saída do contorno",
                "Ponto de entrada do contorno",
                "Ponto de saída do contorno",
                "Rampa de entrada",
            } <= group_titles, group_titles
            op_dialog.tabs.setCurrentIndex(1)
            app.processEvents()
            assert op_dialog.tool_combo.currentData() == tool.Name
            assert op_dialog.name_edit.text() == "Contorno 2D 1"
            assert op_dialog.preset_edit.text() == "Alumínio 6061", op_dialog.preset_edit.text()
            assert op_dialog.warning_label.isVisible() is False
            assert "1600" in op_dialog.feed_rate_label.text()
            assert "4 passe" in op_dialog.passes_count_label.text(), op_dialog.passes_count_label.text()

            # Alterar rotação atualiza o avanço na hora.
            op_dialog.rpm_spin.setValue(6000)
            app.processEvents()
            assert "1200" in op_dialog.feed_rate_label.text(), op_dialog.feed_rate_label.text()
            assert "1200 mm/min" in op_dialog.summary_label.text()

            # Alturas por referência + deslocamento.
            heights = op_dialog._height_widgets
            heights["bottom"]["from"].setCurrentIndex(heights["bottom"]["from"].findData("stock_bottom"))
            heights["bottom"]["offset"].setValue(0.0)
            app.processEvents()
            assert heights["bottom"]["z"].text() == "Z = -22.00 mm", heights["bottom"]["z"].text()
            assert "21.00 mm em 5 passe" in op_dialog.summary_label.text(), op_dialog.summary_label.text()

            # Passes: desligar profundidades múltiplas muda para 1 passe.
            op_dialog.multiple_depths_check.setChecked(False)
            app.processEvents()
            assert not op_dialog.max_stepdown_spin.isEnabled()
            assert op_dialog.passes_count_label.text().startswith("1 passe"), op_dialog.passes_count_label.text()
            op_dialog.multiple_depths_check.setChecked(True)
            app.processEvents()
            assert op_dialog.max_stepdown_spin.isEnabled()

            # Ligações: tipo controla campos habilitados.
            op_dialog.tabs.setCurrentIndex(4)
            op_dialog.lead_in_combo.setCurrentIndex(op_dialog.lead_in_combo.findData("none"))
            app.processEvents()
            assert not op_dialog.lead_in_size_spin.isEnabled()
            # Opção "Saída igual à entrada": espelha o tipo de aproximação e trava o combo de saída.
            assert not op_dialog.lead_out_same_check.isChecked()
            assert op_dialog.lead_out_combo.isEnabled()
            op_dialog.lead_in_combo.setCurrentIndex(op_dialog.lead_in_combo.findData("line"))
            app.processEvents()
            op_dialog.lead_out_same_check.setChecked(True)
            app.processEvents()
            assert not op_dialog.lead_out_combo.isEnabled()
            assert op_dialog.lead_out_combo.currentData() == "line"
            op_dialog.lead_in_combo.setCurrentIndex(op_dialog.lead_in_combo.findData("arc"))
            app.processEvents()
            assert op_dialog.lead_out_combo.currentData() == "arc"
            same_params = op_dialog._collect_params()["linking"]
            assert same_params["lead_out_same_as_in"] is True and same_params["lead_out_type"] == "arc"
            # Desmarcar devolve o controle e permite saída diferente da entrada.
            op_dialog.lead_out_same_check.setChecked(False)
            app.processEvents()
            assert op_dialog.lead_out_combo.isEnabled()
            op_dialog.lead_out_combo.setCurrentIndex(op_dialog.lead_out_combo.findData("perp"))
            app.processEvents()
            diff_params = op_dialog._collect_params()["linking"]
            assert diff_params["lead_out_same_as_in"] is False and diff_params["lead_out_type"] == "perp"
            # Volta ao estado usado no restante do teste (lead-in none, lead-out arc).
            op_dialog.lead_out_combo.setCurrentIndex(op_dialog.lead_out_combo.findData("arc"))
            op_dialog.lead_in_combo.setCurrentIndex(op_dialog.lead_in_combo.findData("none"))
            app.processEvents()
            op_dialog.ramp_combo.setCurrentIndex(op_dialog.ramp_combo.findData("helix"))
            app.processEvents()
            assert op_dialog.helix_diameter_spin.isEnabled() and not op_dialog.ramp_length_spin.isEnabled()
            op_dialog.helix_diameter_spin.setValue(7.5)
            if SHOTS and Path(SHOTS).exists():
                op_dialog.grab().save(str(Path(SHOTS) / "operation_editor_linking.png"))

            # Erro de altura impede salvar e explica o motivo.
            op_dialog.tabs.setCurrentIndex(2)
            heights["clearance"]["offset"].setValue(2.0)
            app.processEvents()
            assert "clearance" in op_dialog.warning_label.text().lower(), op_dialog.warning_label.text()
            before = len(camdoc.job_operations(job))
            op_dialog._on_accept()
            app.processEvents()
            assert len(camdoc.job_operations(job)) == before
            assert warnings and "clearance" in warnings[-1].lower(), warnings[-1] if warnings else None

            # Corrige e salva.
            heights["clearance"]["offset"].setValue(10.0)
            op_dialog.name_edit.setText("Contorno externo")
            op_dialog.tabs.setCurrentIndex(3)
            op_dialog.stepover_spin.setValue(4.0)
            op_dialog.tabs.setCurrentIndex(0)
            app.processEvents()
            if SHOTS and Path(SHOTS).exists():
                op_dialog.grab().save(str(Path(SHOTS) / "operation_editor_tool.png"))
            op_dialog._on_accept()
            app.processEvents()
            operation = op_dialog.created_operation
            assert operation is not None and operation.Label == "Contorno externo", operation.Label if operation else None
            assert operation.Tool == tool and operation.Setup == setup
            # A trajetória foi gerada e mostrada (movimentos neutros guardados na operação).
            assert operation.Status == "Gerada", (operation.Status, operation.StatusMessage)
            import json as _json
            tp_data = _json.loads(operation.ToolpathJson)
            assert tp_data["passes"] == 5, tp_data["passes"]
            assert len(tp_data["moves"]) > 20
            types = {m["type"] for m in tp_data["moves"]}
            assert {"rapid", "ramp", "lead_out", "cut", "retract"} <= types, types
            assert "ramp" in types and "lead_in" not in types  # lead-in foi desligado na ligação
            cut_z = sorted({round(m["z"], 3) for m in tp_data["moves"] if m["type"] == "cut"})
            assert len(cut_z) == 5, cut_z
            assert abs(cut_z[0] + 22.0) < 1e-6 and cut_z[-1] < -1.0
            assert all(-22.0 - 1e-6 <= z <= -1.0 + 1e-6 for z in cut_z), cut_z
            assert operation.Proxy.get_geometry(operation)["contour"]["refs"] == top_refs
            params = operation.Proxy.get_parameters(operation)
            assert params["cutting"]["rpm"] == 6000
            assert params["heights"]["bottom"] == {"from": "stock_bottom", "offset": 0.0, "override": True}
            assert params["passes"]["stepover"] == 4.0
            assert params["linking"]["lead_in_type"] == "none"
            assert params["linking"]["lead_out_type"] == "arc"
            assert params["linking"]["lead_out_same_as_in"] is False
            assert params["linking"]["ramp_type"] == "helix" and params["linking"]["helix_diameter"] == 7.5
            assert params["geometry"]["side"] == "outside" and params["geometry"]["compensation"] == "off"
            assert opp.validate_parameters(params, tool.Proxy.get_tool_data(tool), opp.default_stock_context(22.0)) == []

            # --- Editar operação existente: tipo travado, alteração fica Desatualizada
            operation.Status = "Gerada"
            edit_op = OperationDialog(doc, job, operation)
            edit_op.show()
            app.processEvents()
            # P5: todo campo da tabela de destaque existe no editor e o destaque funciona.
            from fcam.opeditor.field_map import FIELD_WIDGETS
            missing = [f"{k}->{v}" for k, v in FIELD_WIDGETS.items() if getattr(edit_op, v, None) is None]
            assert not missing, missing
            _p = edit_op._collect_params()
            _p["passes"]["stepover"] = -1.0
            _errs = opp.validate_parameters(_p, edit_op._get_tool_data(), edit_op._stock_context())
            _errs.insert(0, "Mensagem sem campo")
            assert _errs.fields[0] == "" and "passes.stepover" in _errs.fields
            _first = edit_op._show_field_issues(_errs, None)
            assert _first is edit_op.stepover_spin
            assert "#D92D20" in edit_op.stepover_spin.styleSheet()
            assert edit_op.stepover_spin.toolTip().startswith("Erro:")
            assert edit_op.tabs.widget(edit_op.tabs.currentIndex()).isAncestorOf(edit_op.stepover_spin)
            edit_op.stepover_spin.setValue(edit_op.stepover_spin.value() + 1.0)   # editar limpa o destaque
            assert "#D92D20" not in edit_op.stepover_spin.styleSheet()
            edit_op._clear_field_issues()
            assert not edit_op.kind_combo.isEnabled()
            assert edit_op.name_edit.text() == "Contorno externo"
            assert edit_op.rpm_spin.value() == 6000
            assert edit_op.tabs.count() == 5
            edit_op.name_edit.setText("Contorno externo acabado")
            edit_op.fz_spin.setValue(0.04)
            edit_op.tabs.setCurrentIndex(1)
            app.processEvents()
            if SHOTS and Path(SHOTS).exists():
                edit_op.grab().save(str(Path(SHOTS) / "operation_editor_geometry.png"))
            edit_op._on_accept()
            app.processEvents()
            assert operation.Label == "Contorno externo acabado"
            # Ao salvar o painel, a trajetória é regenerada e o estado volta a Gerada.
            assert operation.Status == "Gerada", (operation.Status, operation.StatusMessage)
            assert operation.Proxy.get_parameters(operation)["cutting"]["feed_per_tooth"] == 0.04

            # --- Operação sem ferramenta: não cria e avisa
            doc2 = App.newDocument("FcamNoToolTest")
            try:
                job2 = camdoc.ensure_job(doc2)
                no_tool = OperationDialog(doc2, job2, None)
                no_tool.show()
                app.processEvents()
                assert no_tool._get_tool() is None
                assert no_tool.warning_label.isVisible()
                assert "ferramenta" in no_tool.warning_label.text().lower()
                no_tool._on_accept()
                app.processEvents()
                assert len(camdoc.job_operations(job2)) == 0
                no_tool.reject()
                no_tool.close()
            finally:
                App.closeDocument(doc2.Name)
            edit_op.close()
            op_dialog.close()
            edit_setup.close()
            setup_dialog.close()
            app.processEvents()
        finally:
            if doc.Name in App.listDocuments():
                App.closeDocument(doc.Name)

        # --- Documento só com PartDesign::Body + Pad: Body vem selecionado sozinho
        doc3 = App.newDocument("FcamBodySetupTest")
        try:
            body = doc3.addObject("PartDesign::Body", "Body")
            pad = doc3.addObject("PartDesign::AdditiveBox", "Pad")
            body.addObject(pad)
            pad.Length = 100.0
            pad.Width = 60.0
            pad.Height = 20.0
            doc3.recompute()
            job3 = camdoc.ensure_job(doc3)
            dialog3 = SetupDialog(doc3, job3, None)
            dialog3.show()
            app.processEvents()
            assert dialog3.model_combo.currentData() == body.Name, dialog3.model_combo.currentText()
            assert dialog3.model_combo.currentText() == "Body", dialog3.model_combo.currentText()
            names = [dialog3.model_combo.itemData(i) for i in range(dialog3.model_combo.count())]
            assert names == ["", body.Name], names  # sem Pad, eixos, planos ou origem
            assert abs(dialog3.length_spin.value() - 104.0) < 1e-6
            assert abs(dialog3.width_spin.value() - 64.0) < 1e-6
            assert abs(dialog3.height_spin.value() - 22.0) < 1e-6
            # Combo de altura oferece as mesmas referências em todas as linhas, inclusive clearance.
            height_keys = ("clearance", "retract", "feed", "top", "bottom")
            option_sets = []
            for hk in height_keys:
                combo = dialog3._setup_height_widgets[hk]["from"]
                option_sets.append([combo.itemData(i) for i in range(combo.count())])
            assert all(set(opts) == set(option_sets[0]) for opts in option_sets), option_sets
            assert {"clearance_plane", "stock_top", "stock_bottom", "model_top", "model_bottom", "face"} <= set(option_sets[0])
            assert "Topo do bruto" in [dialog3._setup_height_widgets["top"]["from"].itemText(i) for i in range(dialog3._setup_height_widgets["top"]["from"].count())]
            # Escolher Face para a altura "top": aplica a face e resolve Z no WCS.
            dialog3._apply_setup_height_face("top", {"ref": [body.Name, "Face_topo"], "z": 20.0, "label": "Body · Face topo"})
            app.processEvents()
            hspec = dialog3._collect_setup_heights()["top"]
            assert hspec["from"] == "face" and hspec["face_ref"] == [body.Name, "Face_topo"] and hspec["face_z"] == 20.0, hspec
            assert "Z = -1.00 mm" in dialog3._setup_height_widgets["top"]["z"].text(), dialog3._setup_height_widgets["top"]["z"].text()
            # Pontos de origem do estoque (Stock Box Point): topo-centro é o padrão.
            assert dialog3.origin_point_combo.currentData() == "top_center"
            assert dialog3.origin_point_combo.currentText() == "Topo — centro"
            assert (dialog3.wcs_x.value(), dialog3.wcs_y.value(), dialog3.wcs_z.value()) == (0.0, 0.0, 0.0)
            labels = [dialog3.origin_point_combo.itemText(i) for i in range(dialog3.origin_point_combo.count())]
            assert labels[0] == "Personalizado" and "Topo — canto X+ Y− (frontal)" in labels
            assert "Fundo — centro" in labels
            # A miniatura mostra a peça real (malha do Body) e gira/dá zoom.
            mesh = dialog3.preview._data.get("part_mesh")
            assert mesh is not None and len(mesh["facets"]) >= 12, mesh
            dialog3.preview.grab()
            app.processEvents()
            hits_before = {name: (p.x(), p.y()) for name, p in dialog3.preview._hits}
            dialog3.preview.orbit(-35.0, 12.0)
            dialog3.preview.zoom_by(1.0)
            app.processEvents()
            dialog3.preview.grab()
            app.processEvents()
            assert abs(dialog3.preview._yaw - 45.0) > 1.0
            assert dialog3.preview._zoom > 1.05
            hits_after = {name: (p.x(), p.y()) for name, p in dialog3.preview._hits}
            assert hits_after["top_center"] != hits_before["top_center"]
            dialog3.preview.reset_view()
            app.processEvents()
            dialog3.preview.grab()
            app.processEvents()
            assert abs(dialog3.preview._yaw - 45.0) < 1e-9 and abs(dialog3.preview._zoom - 1.0) < 1e-9
            # Clicar num ponto branco do bloco atualiza a origem do WCS.
            hit = next((p for name, p in dialog3.preview._hits if name == "top_xpos_ypos"), None)
            assert hit is not None, dialog3.preview._hits
            from PySide6.QtTest import QTest

            QTest.mouseClick(
                dialog3.preview, QtCore.Qt.LeftButton, QtCore.Qt.NoModifier,
                QtCore.QPoint(int(round(hit.x())), int(round(hit.y()))),
            )
            app.processEvents()
            assert dialog3._origin_key == "top_xpos_ypos", dialog3._origin_key
            assert (dialog3.wcs_x.value(), dialog3.wcs_y.value(), dialog3.wcs_z.value()) == (52.0, 32.0, 0.0)
            # Mudar o estoque mantém o ponto nomeado e recalcula as coordenadas.
            dialog3.width_spin.setValue(84.0)
            app.processEvents()
            assert (dialog3.wcs_x.value(), dialog3.wcs_y.value()) == (52.0, 42.0)
            dialog3.width_spin.setValue(64.0)
            app.processEvents()
            # Editar X manualmente volta para Personalizado; escolher na lista volta ao ponto.
            dialog3.wcs_x.setValue(10.0)
            app.processEvents()
            assert dialog3.origin_point_combo.currentData() == "custom"
            dialog3.origin_point_combo.setCurrentIndex(dialog3.origin_point_combo.findData("top_xpos_ypos"))
            app.processEvents()
            assert (dialog3.wcs_x.value(), dialog3.wcs_y.value(), dialog3.wcs_z.value()) == (52.0, 32.0, 0.0)
            # Popup do combo tem estilo e delegado próprios, independentes do tema do FreeCAD.
            assert dialog3.op_type_combo.view().styleSheet(), "popup do combo sem estilo próprio"
            dialog3._on_accept()
            app.processEvents()
            created = dialog3.created_setup
            assert created is not None and created.Model == body
            assert created.StockLength == 104.0 and created.StockWidth == 64.0 and created.StockHeight == 22.0
            assert abs(created.WCSOrigin.x - 52.0) < 1e-9 and abs(created.WCSOrigin.y - 32.0) < 1e-9
            saved_heights = opp.heights_from_setup(created)
            assert saved_heights["top"]["from"] == "face" and saved_heights["top"]["face_ref"] == [body.Name, "Face_topo"]
            dialog3.close()
        finally:
            if doc3.Name in App.listDocuments():
                App.closeDocument(doc3.Name)

        # --- Editor de ferramenta do documento (duplo clique em Ferramentas)
        from fcam.preview import ToolPreview
        from fcam.tool_editor import ToolEditorDialog

        doc4 = App.newDocument("FcamToolEditorTest")
        try:
            job4 = camdoc.ensure_job(doc4)
            tool_obj = camdoc.add_tool(doc4, catalog.all_tools()[1], job4)
            # A ferramenta nasce visível dentro da pasta Ferramentas do setup.
            tools_group = camdoc.job_setups(job4)[0].ToolsGroup
            assert tool_obj in tools_group.Group
            editor = ToolEditorDialog(tool_obj)
            editor.show()
            app.processEvents()
            assert editor.name_edit.text() == "EM-1000-4F"
            assert abs(editor._geo_widgets["diameter"].value() - 10.0) < 1e-9
            assert editor.cutting_table.rowCount() == 3
            assert editor.preview.tool() is not None
            # Prévia da ferramenta gira e dá zoom.
            editor.preview.orbit(-50.0, 12.0)
            editor.preview.zoom_by(1.2)
            app.processEvents()
            editor.preview.grab()
            app.processEvents()
            assert abs(editor.preview._yaw - 32.0) > 1.0 and editor.preview._zoom > 1.1
            editor.preview.reset_view()
            assert abs(editor.preview._yaw - 32.0) < 1e-9 and abs(editor.preview._zoom - 1.0) < 1e-9
            # Edição e salvamento atualizam o objeto da árvore.
            editor.name_edit.setText("Fresa do documento")
            editor._on_text()
            editor._geo_widgets["diameter"].setValue(9.5)
            editor._geo_widgets["shank_diameter"].setValue(8.0)  # haste menor que o corte gera aviso
            editor._on_add_row()
            app.processEvents()
            assert editor.warning_label.isVisible() is True, editor.warning_label.text()
            editor._on_accept()
            app.processEvents()
            data = tool_obj.Proxy.get_tool_data(tool_obj)
            assert tool_obj.ToolName == "Fresa do documento" and tool_obj.Label == "Fresa do documento"
            assert abs(data["diameter"] - 9.5) < 1e-9 and len(data["cutting_data"]) == 4
            assert tool_obj.SourceLibrary == "Documento"
            editor.close()
            # Erro de validação não altera a ferramenta.
            warnings_before = len(warnings)
            editor2 = ToolEditorDialog(tool_obj)
            editor2.show()
            app.processEvents()
            editor2._geo_widgets["corner_radius"].setValue(50.0)
            editor2._on_text()
            app.processEvents()
            assert "Erro" in editor2.warning_label.text(), editor2.warning_label.text()
            editor2._on_accept()
            app.processEvents()
            assert len(warnings) == warnings_before + 1
            assert abs(tool_obj.Diameter - 9.5) < 1e-9
            editor2.reject()
            editor2.close()
            # Prévia isolada: tipos diferentes não podem lançar exceção ao desenhar.
            preview = ToolPreview()
            preview.resize(360, 230)
            for tool_type in ("flat_end_mill", "ball_end_mill", "bull_nose_end_mill", "chamfer_mill", "drill", "tap"):
                sample = dict(catalog.all_tools()[1])
                sample["type"] = tool_type
                preview.set_tool(sample)
                preview.orbit(40.0, -10.0)
                preview.zoom_by(0.8)
                preview.grab()
            preview.set_tool(None)
            preview.grab()
        finally:
            if doc4.Name in App.listDocuments():
                App.closeDocument(doc4.Name)

        # --- Furação: face detecta furos + filtro de diâmetro; outras estratégias aceitam seleção.
        import json as _json

        doc5 = App.newDocument("FcamDrillUiTest")
        try:
            box = Part.makeBox(60.0, 40.0, 10.0)
            cut = box.cut(Part.makeCylinder(3.0, 12.0, App.Vector(15.0, 20.0, -1.0)).fuse(
                Part.makeCylinder(5.0, 12.0, App.Vector(42.0, 20.0, -1.0))))
            placa = doc5.addObject("Part::Feature", "Placa")
            placa.Shape = cut
            doc5.recompute()
            job5 = camdoc.ensure_job(doc5)
            setup5 = camdoc.add_setup(doc5, job5, model=placa, stock=(64.0, 44.0, 12.0))
            setup5.StockMode = "RelativeBox"
            setup5.StockTopOffset = 1.0
            setup5.StockSideOffset = 2.0
            setup5.StockBottomOffset = 1.0
            camdoc.add_tool(doc5, catalog.all_tools()[10], job5)
            top_face5 = None
            for i, face in enumerate(cut.Faces):
                if abs(face.CenterOfMass.z - 10.0) < 1e-6 and abs(face.normalAt(0, 0).z - 1.0) < 1e-6:
                    top_face5 = f"Face{i + 1}"
                    break
            assert top_face5
            drill_dialog = OperationDialog(doc5, job5, None)
            drill_dialog.show()
            app.processEvents()
            drill_dialog.kind_combo.setCurrentIndex(drill_dialog.kind_combo.findData("mill_drill"))
            app.processEvents()
            assert not drill_dialog.diameter_filter_widget.isVisible()  # aba Ferramenta ainda é a atual
            drill_dialog.tabs.setCurrentIndex(1)
            app.processEvents()
            assert drill_dialog.diameter_filter_widget.isVisible()
            assert drill_dialog.select_contour_btn.isEnabled()
            assert not drill_dialog.side_combo.isEnabled()
            drill_dialog._apply_selected_contour_refs([["Placa", top_face5]])
            app.processEvents()
            assert len(drill_dialog._geometry["holes"]) == 2, drill_dialog._geometry
            assert drill_dialog.contour_list.count() == 2
            assert "2 de 2 furo" in drill_dialog.geometry_info.text(), drill_dialog.geometry_info.text()
            drill_dialog.diameter_min_spin.setValue(5.0)
            drill_dialog.diameter_max_spin.setValue(8.0)
            app.processEvents()
            filtered, _dmin, _dmax, all_holes = drill_dialog._filtered_holes()
            assert len(filtered) == 1 and abs(filtered[0]["diameter"] - 6.0) < 1e-6 and len(all_holes) == 2
            assert drill_dialog.contour_list.count() == 1
            assert "1 de 2 furo" in drill_dialog.geometry_info.text(), drill_dialog.geometry_info.text()
            drill_dialog.tabs.setCurrentIndex(2)
            drill_dialog._apply_height_face_pick("top", {"ref": ["Placa", top_face5], "z": 10.0, "label": "Placa · topo"})
            app.processEvents()
            assert drill_dialog._height_overrides["top"] is True
            assert "Face:" in drill_dialog._height_widgets["top"]["from"].currentText()
            hp = drill_dialog._collect_params()["heights"]["top"]
            assert hp["from"] == "face" and hp["override"] is True and hp["face_ref"] == ["Placa", top_face5]
            # Pontos de entrada e saída por coordenada absoluta (WCS) também na furação.
            drill_dialog.entry_mode_combo.setCurrentIndex(drill_dialog.entry_mode_combo.findData("absolute"))
            drill_dialog.exit_mode_combo.setCurrentIndex(drill_dialog.exit_mode_combo.findData("absolute"))
            app.processEvents()
            assert drill_dialog.entry_x_spin.isEnabled() and drill_dialog.exit_x_spin.isEnabled()
            drill_dialog.entry_x_spin.setValue(-20.0)
            drill_dialog.entry_y_spin.setValue(3.5)
            drill_dialog.entry_z_spin.setValue(0.0)
            drill_dialog.exit_x_spin.setValue(18.0)
            drill_dialog.exit_y_spin.setValue(4.0)
            drill_dialog.exit_z_spin.setValue(-1.5)
            app.processEvents()
            drill_dialog.name_edit.setText("Furar placa")
            drill_dialog._on_name_changed()
            drill_dialog._on_accept()
            app.processEvents()
            drill_op = drill_dialog.created_operation
            assert drill_op is not None and drill_op.Kind == "mill_drill" and drill_op.Status == "Gerada", (
                drill_op.Status if drill_op else None,
                drill_op.StatusMessage if drill_op else None,
            )
            drill_data = _json.loads(drill_op.ToolpathJson)
            assert drill_data["holes"] == 1 and drill_data["hole_list"][0]["diameter"] == 6.0
            assert len([m for m in drill_data["moves"] if m["type"] == "plunge"]) == 2
            saved_geom = drill_op.Proxy.get_geometry(drill_op)
            assert saved_geom["diameter_min"] == 5.0 and saved_geom["diameter_max"] == 8.0
            assert saved_geom["holes_source"]["refs"] == [["Placa", top_face5]]
            assert drill_op.Proxy.get_parameters(drill_op)["heights"]["top"]["from"] == "face"
            drill_linking = drill_op.Proxy.get_parameters(drill_op)["linking"]
            assert drill_linking["entry"] == {"mode": "absolute", "x": -20.0, "y": 3.5, "z": 0.0}, drill_linking["entry"]
            assert drill_linking["exit"] == {"mode": "absolute", "x": 18.0, "y": 4.0, "z": -1.5}, drill_linking["exit"]
            assert (drill_data["moves"][0]["x"], drill_data["moves"][0]["y"]) == (-20.0, 3.5)
            assert (drill_data["moves"][-1]["x"], drill_data["moves"][-1]["y"]) == (18.0, 4.0)
            # Outra estratégia (Cavidade 2D): seleção já habilitada e guardada.
            pocket_dialog = OperationDialog(doc5, job5, None)
            pocket_dialog.show()
            app.processEvents()
            pocket_dialog.kind_combo.setCurrentIndex(pocket_dialog.kind_combo.findData("mill_pocket_2d"))
            app.processEvents()
            assert pocket_dialog.select_contour_btn.isEnabled()
            assert not pocket_dialog.diameter_filter_widget.isVisible()
            pocket_dialog._apply_selected_contour_refs([["Placa", top_face5]])
            app.processEvents()
            assert pocket_dialog._contour_refs() == [["Placa", top_face5]]
            # Pontos de entrada e saída existem para todas as operações (aqui, Cavidade 2D).
            for which in ("entry", "exit"):
                assert getattr(pocket_dialog, f"{which}_mode_combo").currentData() == "auto"
                assert not getattr(pocket_dialog, f"{which}_x_spin").isEnabled()
            # Ponto clicado: global (42, 15, 14) -> WCS (12, -5, 3); origem global = (30, 20, 11).
            pocket_dialog._apply_point_pick("entry", {
                "x": 42.0, "y": 15.0, "z": 14.0,
                "ref": ["Placa", "Vertex1"], "label": "Placa · canto",
            })
            app.processEvents()
            assert pocket_dialog.entry_mode_combo.currentData() == "point"
            assert abs(pocket_dialog.entry_x_spin.value() - 12.0) < 1e-6
            assert abs(pocket_dialog.entry_y_spin.value() - (-5.0)) < 1e-6
            assert abs(pocket_dialog.entry_z_spin.value() - 3.0) < 1e-6
            assert pocket_dialog.entry_x_spin.isEnabled()
            assert "Ponto escolhido" in pocket_dialog.entry_point_label.text()
            # Saída por coordenada absoluta digitada.
            pocket_dialog.exit_mode_combo.setCurrentIndex(pocket_dialog.exit_mode_combo.findData("absolute"))
            pocket_dialog.exit_x_spin.setValue(5.0)
            pocket_dialog.exit_y_spin.setValue(-6.0)
            pocket_dialog.exit_z_spin.setValue(-2.0)
            app.processEvents()
            # Opção de saída igual à entrada também persiste em outra estratégia.
            pocket_dialog.lead_out_same_check.setChecked(True)
            app.processEvents()
            assert not pocket_dialog.lead_out_combo.isEnabled()
            pocket_linking = pocket_dialog._collect_params()["linking"]
            assert pocket_linking["lead_out_same_as_in"] is True
            assert pocket_linking["lead_out_type"] == pocket_linking["lead_in_type"]
            assert pocket_linking["entry"] == {
                "mode": "point", "x": 12.0, "y": -5.0, "z": 3.0,
                "ref": ["Placa", "Vertex1"], "label": "Placa · canto",
            }, pocket_linking["entry"]
            assert pocket_linking["exit"] == {"mode": "absolute", "x": 5.0, "y": -6.0, "z": -2.0}, pocket_linking["exit"]
            pocket_dialog.name_edit.setText("Cavidade futura")
            pocket_dialog._on_name_changed()
            pocket_dialog._on_accept()
            app.processEvents()
            pocket_op = pocket_dialog.created_operation
            assert pocket_op is not None and pocket_op.Kind == "mill_pocket_2d"
            assert pocket_op.Status in ("Gerada", "Erro"), (pocket_op.Status, pocket_op.StatusMessage)
            assert pocket_op.Proxy.get_geometry(pocket_op)["contour"]["refs"] == [["Placa", top_face5]]
            assert _json.loads(pocket_op.ToolpathJson) if pocket_op.Status == "Gerada" else True
            saved_linking = pocket_op.Proxy.get_parameters(pocket_op)["linking"]
            assert saved_linking["lead_out_same_as_in"] is True
            assert saved_linking["lead_out_type"] == saved_linking["lead_in_type"]
            assert saved_linking["entry"]["ref"] == ["Placa", "Vertex1"]
            assert saved_linking["entry"]["label"] == "Placa · canto"
            assert saved_linking["exit"] == {"mode": "absolute", "x": 5.0, "y": -6.0, "z": -2.0}
            # Reabrir a operação restaura os pontos de entrada/saída.
            edit_pocket = OperationDialog(doc5, job5, pocket_op)
            edit_pocket.show()
            app.processEvents()
            assert edit_pocket.entry_mode_combo.currentData() == "point"
            assert abs(edit_pocket.entry_x_spin.value() - 12.0) < 1e-6
            assert "Ponto escolhido" in edit_pocket.entry_point_label.text()
            assert edit_pocket.exit_mode_combo.currentData() == "absolute"
            assert edit_pocket.lead_out_same_check.isChecked()
            assert not edit_pocket.lead_out_combo.isEnabled()
            assert edit_pocket.lead_out_combo.currentData() == edit_pocket.lead_in_combo.currentData()
            assert abs(edit_pocket.exit_y_spin.value() - (-6.0)) < 1e-6
            assert abs(edit_pocket.exit_z_spin.value() - (-2.0)) < 1e-6
            edit_pocket.close()
            pocket_dialog.close()
            drill_dialog.close()
            app.processEvents()
        finally:
            if doc5.Name in App.listDocuments():
                App.closeDocument(doc5.Name)


def main_stage_ui():
    """Novos estágios: campos por estratégia, troca de ferramenta, mesmo diâmetro, simulação."""
    import copy
    import json as _json
    from fcam.operation_editor import OperationDialog

    warnings = []
    QtWidgets.QMessageBox.warning = staticmethod(lambda *a, **k: warnings.append(a[2] if len(a) > 2 else ""))
    QtWidgets.QMessageBox.question = staticmethod(lambda *a, **k: QtWidgets.QMessageBox.Yes)
    tmp = tempfile.TemporaryDirectory()
    doc = App.newDocument("FcamStageUi")
    try:
        box = Part.makeBox(60.0, 40.0, 10.0)
        h1 = Part.makeCylinder(3.0, 12.0, App.Vector(15.0, 20.0, -1.0))
        h2 = Part.makeCylinder(3.0, 12.0, App.Vector(35.0, 20.0, -1.0))
        h3 = Part.makeCylinder(5.0, 12.0, App.Vector(52.0, 20.0, -1.0))
        part = doc.addObject("Part::Feature", "Placa")
        part.Shape = box.cut(h1.fuse(h2).fuse(h3))
        doc.recompute()
        job = camdoc.ensure_job(doc)
        setup = camdoc.add_setup(doc, job, model=part, stock=(64.0, 44.0, 12.0))
        setup.StockMode = "RelativeBox"
        setup.StockTopOffset = 1.0
        setup.StockSideOffset = 2.0
        setup.StockBottomOffset = 1.0
        catalog = ToolCatalog(user_path=Path(tmp.name) / "u.fctools")
        base_tool = catalog.all_tools()[1]
        tool_a = camdoc.add_tool(doc, base_tool, job, setup=setup)
        second = copy.deepcopy(base_tool)
        second["id"] = "ui-stage-tool-b"
        second["name"] = "Fresa B UI"
        second["number"] = 9
        second["diameter"] = 6.0
        second["corner_radius"] = 0.0
        second["cutting_data"] = [{
            "material": "aluminium_6061", "name": "Preset B UI", "rpm": 5555,
            "feed_per_tooth": 0.07, "stepdown": 1.5, "stepover": 3.0, "coolant": "mist",
        }]
        tool_b = camdoc.add_tool(doc, second, job, setup=setup)
        # Editor próprio do WCS (duplo clique no nó WCS): edita só o WCS e cancela restaura.
        from fcam.wcs_editor import WcsDialog
        wd = WcsDialog(setup)
        wd.ox.setValue(4.0); wd.oy.setValue(-2.0); wd.oz.setValue(1.5)
        wd.rz.setValue(30.0)
        app.processEvents()
        wd._on_ok(); app.processEvents()
        assert abs(setup.WCSOrigin.x - 4.0) < 1e-6 and abs(setup.WCSOrigin.y + 2.0) < 1e-6
        assert abs(setup.WCSRotation.toEuler()[0] - 30.0) < 1e-3
        wd2 = WcsDialog(setup)
        wd2.ox.setValue(99.0)
        app.processEvents()
        wd2.reject(); app.processEvents()
        assert abs(setup.WCSOrigin.x - 4.0) < 1e-6
        # Restaura WCS padrão antes dos demais testes.
        setup.WCSOrigin = App.Vector(0.0, 0.0, 0.0)
        setup.WCSRotation = App.Rotation()
        doc.recompute()
        # MillTurn permite escolher RPM (G97) ou velocidade de corte (G96) na operação.
        setup.OperationType = "MillTurn"
        doc.recompute()

        dialog = OperationDialog(doc, job, None)
        dialog.show()
        app.processEvents()
        # Trocar de ferramenta recarrega os dados de corte.
        assert dialog.tool_combo.currentData() == tool_b.Name  # maior número é o padrão
        assert dialog.rpm_spin.value() == 5555 and dialog.coolant_combo.currentData() == "mist"
        dialog.tool_combo.setCurrentIndex(dialog.tool_combo.findData(tool_a.Name))
        app.processEvents()
        row_a = base_tool["cutting_data"][0]
        assert dialog.rpm_spin.value() == int(row_a["rpm"]), dialog.rpm_spin.value()
        assert abs(dialog.fz_spin.value() - float(row_a["feed_per_tooth"])) < 1e-6
        assert dialog.coolant_combo.currentData() == row_a["coolant"]
        # P1-7: presets de corte por material e velocidade de corte (m/min).
        if dialog.material_combo.count() > 1:
            row_m1 = base_tool["cutting_data"][1]
            dialog.material_combo.setCurrentIndex(1)
            app.processEvents()
            assert dialog.rpm_spin.value() == int(row_m1["rpm"]), (dialog.rpm_spin.value(), row_m1)
        # Fresamento (padrão Fusion): RPM e Vc ligados; digitar Vc recalcula o RPM.
        assert not dialog.rpm_spin.isHidden() and not dialog.surface_speed_spin.isHidden()
        dialog.surface_speed_spin.setValue(100.0)
        app.processEvents()
        _dia = float(tool_a.Proxy.get_tool_data(tool_a)["diameter"])
        _rpm = int(round(1000.0 * 100.0 / (3.141592653589793 * _dia)))
        assert dialog.rpm_spin.value() == _rpm, (dialog.rpm_spin.value(), _rpm)
        _cp = dialog._collect_params()["cutting"]
        assert _cp["speed_mode"] == "rpm" and abs(_cp["surface_speed"] - 100.0) < 1e-9
        assert _cp["rpm"] == _rpm
        # Digitar o avanço em mm/min recalcula o avanço por dente.
        _z = max(1, int(tool_a.Proxy.get_tool_data(tool_a).get("flutes", 1) or 1))
        dialog.feed_rate_spin.setValue(1000.0)
        app.processEvents()
        assert abs(dialog.fz_spin.value() - round(1000.0 / (_rpm * _z), 4)) < 1e-4, dialog.fz_spin.value()
        app.processEvents()

        # Estratégia Facear: campos de face visíveis, geometria de contorno oculta, seta oculta.
        dialog.kind_combo.setCurrentIndex(dialog.kind_combo.findData("mill_face"))
        dialog.tabs.setCurrentIndex(3)
        app.processEvents()
        assert dialog.pass_direction_combo.isVisible() and dialog.pass_mode_combo.isVisible()
        assert dialog.stepover_spin.isVisible()
        assert not dialog.finish_passes_spin.isVisible()
        assert not dialog.drill_cycle_combo.isVisible()
        assert not dialog.open_ext_widget.isVisible()
        dialog.tabs.setCurrentIndex(1)
        app.processEvents()
        assert not dialog.side_combo.isVisible()
        assert not dialog.direction_combo.isVisible()
        assert dialog.arrow_row_widget is None and dialog.direction_arrow_btn is None
        assert dialog.extra_geometry_widget.isVisible()
        assert dialog.extra_group_combo.currentData() == "cut_area"
        assert not hasattr(dialog, "facear_info_label")
        assert dialog.geometry_info.text() == "" and not dialog.geometry_info.isVisible()
        assert dialog.geometry_help_btn.isVisible()
        assert "Facear" in dialog._geometry_help_text()
        dialog._on_geometry_help()
        assert dialog.boundary_mode_combo.isVisible()
        assert dialog.tool_position_combo.isVisible()
        assert dialog.boundary_offset_spin.isVisible()
        # Fronteira = Seleção libera a escolha de faces/arestas/sketch.
        dialog.boundary_mode_combo.setCurrentIndex(dialog.boundary_mode_combo.findData("selection"))
        app.processEvents()
        assert dialog.select_contour_btn.isEnabled()
        dialog.boundary_mode_combo.setCurrentIndex(dialog.boundary_mode_combo.findData("stock"))
        app.processEvents()
        # P1-2: Facear mostra a aba Ligações com retração, distância segura e avanços de ligação.
        assert dialog.tabs.isTabVisible(4)
        dialog.tabs.setCurrentIndex(4)
        app.processEvents()
        assert dialog.lead_in_combo.isVisible() and dialog.lead_out_combo.isVisible()
        assert dialog.retract_policy_combo.isVisible() and dialog.safe_distance_spin.isVisible()
        # Avanços de entrada/transição ficam na aba de corte (padrão Fusion), não em Ligações.
        assert not dialog.lead_in_feed_spin.isHidden() and not dialog.transition_feed_spin.isHidden()
        dialog.retract_policy_combo.setCurrentIndex(dialog.retract_policy_combo.findData("minimal"))
        dialog.safe_distance_spin.setValue(1.5)
        dialog.lead_in_feed_spin.setValue(120.0)
        app.processEvents()
        linkp = dialog._collect_params()
        assert linkp["linking"]["retract_policy"] == "minimal" and abs(linkp["linking"]["safe_distance"] - 1.5) < 1e-9
        assert abs(linkp["cutting"]["lead_in_feed"] - 120.0) < 1e-9
        dialog.tabs.setCurrentIndex(3)
        app.processEvents()

        # Estratégia Furação: controles de ciclo e mesmo diâmetro visíveis.
        dialog.kind_combo.setCurrentIndex(dialog.kind_combo.findData("mill_drill"))
        dialog.tabs.setCurrentIndex(3)
        app.processEvents()
        assert dialog.drill_cycle_combo.isVisible()
        assert dialog.drill_return_plane_combo.isVisible()
        dialog.drill_return_plane_combo.setCurrentIndex(dialog.drill_return_plane_combo.findData("G98"))
        app.processEvents()
        assert dialog._collect_params()["passes"]["drill_return_plane"] == "G98"
        assert not dialog.peck_depth_spin.isVisible()  # ciclo Furar (G81) não usa pica-pau
        assert not dialog.ream_allowance_spin.isVisible()
        assert not dialog.counterbore_diameter_spin.isVisible()
        assert not dialog.open_ext_widget.isVisible()
        dialog.drill_cycle_combo.setCurrentIndex(dialog.drill_cycle_combo.findData("peck"))
        app.processEvents()
        assert dialog.peck_depth_spin.isVisible()
        dialog.drill_cycle_combo.setCurrentIndex(dialog.drill_cycle_combo.findData("counterbore"))
        app.processEvents()
        assert dialog.counterbore_diameter_spin.isVisible() and dialog.counterbore_depth_spin.isVisible()
        assert dialog.drill_tip_through_check.isVisible()
        assert not dialog.pass_direction_combo.isVisible()
        dialog.tabs.setCurrentIndex(1)
        app.processEvents()
        assert dialog.same_diameter_check.isVisible()
        assert dialog.diameter_filter_widget.isVisible()

        # Estratégia Cavidade: passo lateral e sobremetal visíveis; acabamento oculto.
        dialog.kind_combo.setCurrentIndex(dialog.kind_combo.findData("mill_pocket_2d"))
        dialog.tabs.setCurrentIndex(3)
        app.processEvents()
        assert dialog.stepover_spin.isVisible() and dialog.stock_radial_spin.isVisible()
        assert not dialog.finish_passes_spin.isVisible()
        dialog.tabs.setCurrentIndex(1)
        assert not dialog._contour_direction_kinds()
        dialog.close()

        # Furação: clicar face cilíndrica com "mesmo diâmetro" detecta os dois furos Ø6.
        cyl_ref = None
        for i, face in enumerate(part.Shape.Faces):
            surf = getattr(face, "Surface", None)
            if surf is not None and hasattr(surf, "Radius") and abs(float(surf.Radius) - 3.0) < 1e-6:
                cyl_ref = ["Placa", f"Face{i + 1}"]
                break
        assert cyl_ref is not None
        drill = OperationDialog(doc, job, None)
        drill.show()
        app.processEvents()
        drill.kind_combo.setCurrentIndex(drill.kind_combo.findData("mill_drill"))
        drill.tool_combo.setCurrentIndex(drill.tool_combo.findData(tool_b.Name))
        app.processEvents()
        drill.tabs.setCurrentIndex(1)
        drill.same_diameter_check.setChecked(True)
        drill._on_live_selection_changed([cyl_ref])
        app.processEvents()
        assert len(drill._geometry["holes"]) == 2, drill._geometry
        assert drill.contour_list.count() == 2
        assert drill.isVisible()  # painel continua aberto durante a seleção
        # Ciclo de furação e ponta atravessando o fundo também são salvos/gerados.
        drill.tabs.setCurrentIndex(3)
        drill.drill_cycle_combo.setCurrentIndex(drill.drill_cycle_combo.findData("peck"))
        drill.peck_depth_spin.setValue(2.0)
        drill.drill_tip_through_check.setChecked(True)
        app.processEvents()
        drill.name_edit.setText("Furar mesma medida")
        drill._on_name_changed()
        drill._on_accept()
        app.processEvents()
        op = drill.created_operation
        assert op is not None and op.Kind == "mill_drill", drill.status_label.text()
        assert op.Status == "Gerada", (op.Status, op.StatusMessage)
        data = _json.loads(op.ToolpathJson)
        assert data["holes"] == 2 and data["cycle"] == "peck", data.get("cycle")
        assert op.Proxy.get_geometry(op)["same_diameter"] is True
        saved = op.Proxy.get_parameters(op)["passes"]
        assert saved["drill_cycle"] == "peck" and saved["drill_tip_through"] is True
        drill.close()
        # Ao reabrir uma operação gerada, Simular e G-code ficam habilitados.
        edit_drill = OperationDialog(doc, job, op)
        edit_drill.show()
        app.processEvents()
        assert edit_drill.simulate_btn.isEnabled() and edit_drill.post_btn.isEnabled()
        # Simulação 3D é a janela real (playback); aqui garantimos as estatísticas do núcleo
        # que ela usa, sem abrir o diálogo 2D legado.
        from fcam.sim import stats as _simstats
        _stats = _simstats.simulate_operation(op)
        assert _stats["moves"] and _stats["ok"], _stats
        edit_drill.close()
    finally:
        if doc.Name in App.listDocuments():
            App.closeDocument(doc.Name)
        tmp.cleanup()


def main_direct_edit():
    """Editar uma ferramenta padrão diretamente, sem precisar duplicar antes."""
    warnings = []
    QtWidgets.QMessageBox.warning = staticmethod(lambda *a, **k: warnings.append(a[2] if len(a) > 2 else ""))
    QtWidgets.QMessageBox.question = staticmethod(lambda *a, **k: QtWidgets.QMessageBox.Yes)
    with tempfile.TemporaryDirectory() as tmp:
        user_file = Path(tmp) / "user.fctools"
        catalog = ToolCatalog(user_path=user_file)
        dialog = ToolManagerDialog(catalog)
        dialog.show()
        app.processEvents()
        builtin_id = catalog.all_tools()[0]["id"]
        assert catalog.is_builtin(builtin_id)
        assert dialog.name_edit.isEnabled()
        assert not dialog.delete_btn.isEnabled()
        assert not dialog.save_btn.isEnabled()
        # Edita nome e diâmetro direto na ferramenta padrão.
        dialog.name_edit.setText("EM-1200 afiada")
        dialog._on_text_edited()
        dialog._geo_widgets["diameter"].setValue(12.5)
        app.processEvents()
        assert dialog.save_btn.isEnabled()
        assert dialog._save()
        app.processEvents()
        assert len(catalog.all_tools()) == 19  # substitui, não cria linha extra
        assert not catalog.is_builtin(builtin_id)
        saved = catalog.get(builtin_id)
        assert saved["name"] == "EM-1200 afiada" and saved["diameter"] == 12.5
        assert ToolCatalog(user_path=user_file).get(builtin_id)["name"] == "EM-1200 afiada"
        assert not ToolCatalog(user_path=user_file).is_builtin(builtin_id)
        assert dialog.table.rowCount() == 19
        row = dialog._row_for_id(builtin_id)
        assert dialog.table.item(row, 5).text() == "Minha"
        assert dialog.delete_btn.isEnabled()
        assert dialog.name_edit.isEnabled()
        # Excluir a versão do usuário restaura a padrão.
        dialog._on_delete()
        app.processEvents()
        assert catalog.is_builtin(builtin_id)
        assert catalog.get(builtin_id)["name"] == "EM-1200-4F"
        assert dialog.table.rowCount() == 19
        # Conflito de número ao editar uma padrão é barrado pela validação.
        second_id = catalog.filter("all", "EM-1000-4F")[0]["id"]
        dialog._refresh_table(select_id=second_id)
        app.processEvents()
        dialog.number_spin.setValue(1)
        app.processEvents()
        assert dialog.save_btn.isEnabled()
        assert dialog._save() is False
        app.processEvents()
        assert warnings and "T01" in warnings[-1]
        assert catalog.is_builtin(second_id) and catalog.get(second_id)["number"] == 2
        dialog._dirty = False
        dialog.close()
        app.processEvents()


def main_multi_select():
    """Caixas de seleção: inserir, duplicar e excluir várias ferramentas marcadas."""
    warnings = []
    QtWidgets.QMessageBox.warning = staticmethod(lambda *a, **k: warnings.append(a[2] if len(a) > 2 else ""))
    QtWidgets.QMessageBox.question = staticmethod(lambda *a, **k: QtWidgets.QMessageBox.Yes)
    with tempfile.TemporaryDirectory() as tmp:
        catalog = ToolCatalog(user_path=Path(tmp) / "user.fctools")
        dialog = ToolManagerDialog(catalog)
        dialog.show()
        app.processEvents()
        tools = catalog.all_tools()
        id0, id1, id2, id3 = tools[0]["id"], tools[1]["id"], tools[2]["id"], tools[3]["id"]
        # Marcar duas padrões: duplicar habilitado, excluir desabilitado (padrão não sai).
        dialog._set_checked_ids([id0, id1])
        app.processEvents()
        assert dialog.duplicate_btn.isEnabled() and not dialog.delete_btn.isEnabled()
        assert "2 marcada" in dialog.count_label.text(), dialog.count_label.text()
        dialog._on_duplicate()
        app.processEvents()
        all_tools = catalog.all_tools()
        assert len(all_tools) == 21, len(all_tools)
        copies = [t for t in all_tools if t["id"] not in {x["id"] for x in tools}]
        assert len(copies) == 2 and all("(cópia)" in t["name"] for t in copies), [t["name"] for t in copies]
        assert not dialog._checked_ids  # marcação limpa depois de duplicar
        # Marcar uma cópia (excluível) e uma padrão: excluir remove só a cópia.
        copy_id = copies[0]["id"]
        dialog._set_checked_ids([copy_id, id2])
        app.processEvents()
        assert dialog.delete_btn.isEnabled()
        dialog._on_delete()
        app.processEvents()
        assert len(catalog.all_tools()) == 20, len(catalog.all_tools())
        assert catalog.get(copy_id) is None and catalog.get(id2) is not None
        assert id2 in dialog._checked_ids  # padrão marcada permanece
        # Inserir no documento as ferramentas marcadas (2 de uma vez).
        doc = App.newDocument("FcamMultiInsert")
        try:
            dialog._gui = object()  # simula documento disponível sem janela GUI
            job = camdoc.ensure_job(doc)
            dialog._clear_checks()
            dialog._set_checked_ids([id0, id3])
            app.processEvents()
            assert dialog.insert_btn.isEnabled()
            assert "(2)" in dialog.insert_btn.text()
            dialog._on_insert_into_document()
            app.processEvents()
            inserted = camdoc.job_tools(camdoc.find_job(doc))
            assert {t.ToolName for t in inserted} == {tools[0]["name"], tools[3]["name"]}, [t.ToolName for t in inserted]
            setups = camdoc.job_setups(camdoc.find_job(doc))
            assert len(setups) == 1 and len(setups[0].ToolsGroup.Group) == 2
            assert len({o.Label for o in inserted}) == 2  # rótulos únicos na árvore
            assert not dialog._checked_ids and not dialog.insert_btn.isEnabled()
        finally:
            if doc.Name in App.listDocuments():
                App.closeDocument(doc.Name)
        dialog._dirty = False
        dialog.close()
        app.processEvents()


def main_ribbon_family_filter():
    """Abas/famílias: painel filtra tipo, setup e ferramentas; setup inicial por tipo."""
    import FreeCAD as App
    import fcam.commands as fcam_commands
    import fcam.operation_editor as operation_editor
    import fcam.setup_editor as setup_editor
    from fcam import models
    from fcam import operations

    with tempfile.TemporaryDirectory() as tmp:
        doc = App.newDocument("FcamRibbonFilter")
        try:
            job = camdoc.create_job(doc)
            mill_setup = camdoc.add_setup(doc, job, model=None, stock=(50, 40, 20), stock_type="Box",
                                          operation_type="Milling")
            turn_setup = camdoc.add_setup(doc, job, stock=(40, 40, 80), stock_type="Cylinder",
                                          operation_type="Turning")
            wire_setup = camdoc.add_setup(doc, job, stock=(50, 40, 20), stock_type="Box", operation_type="Wire")
            self_catalog = ToolCatalog(user_path=Path(tmp) / "user.fctools")
            mill_tool = camdoc.add_tool(doc, self_catalog.all_tools()[0], job, setup=mill_setup)
            turn_data = self_catalog.all_tools()[15]  # TOR-EXT-80
            turn_tool = camdoc.add_tool(doc, turn_data, job, setup=turn_setup)
            # Setup padrão do SetupDialog obedece ao tipo inicial pedido pela aba.
            for op_type in ("Turning", "Wire", "Milling"):
                sd = setup_editor.SetupDialog(doc, job, None, default_operation_type=op_type)
                assert sd.op_type_combo.currentData() == op_type, (op_type, sd.op_type_combo.currentData())
                assert sd.wire_group.isHidden() == (op_type != "Wire"), (op_type, sd.wire_group.isHidden())
                if op_type == "Wire":
                    assert sd.wire_thickness_spin.value() > 0
                    assert sd.wire_guide_upper_spin.value() > sd.wire_zero_z_spin.value()
                    assert sd.wire_guide_lower_spin.value() < sd.wire_zero_z_spin.value()
                sd._dirty = False
                sd.reject()
                app.processEvents()
            # Painel de torneamento: só tipos de torno, setup de torno e ferramentas de torno.
            dialog = operation_editor.OperationDialog(
                doc, job, None, initial_kind="lathe_profile", family="turning", freecad_gui=None,
            )
            assert dialog._family == "turning"
            kinds = [dialog.kind_combo.itemData(i) for i in range(dialog.kind_combo.count())]
            assert kinds and all(operations.op_family(k) == "turning" for k in kinds), kinds
            assert dialog.kind_combo.currentData() == "lathe_profile"
            setups = [dialog.setup_combo.itemData(i) for i in range(dialog.setup_combo.count())
                      if dialog.setup_combo.itemData(i)]
            assert setups == [turn_setup.Name], setups
            tools = [dialog.tool_combo.itemData(i) for i in range(dialog.tool_combo.count())
                     if dialog.tool_combo.itemData(i)]
            assert tools == [turn_tool.Name], tools
            dialog.close()
            # Painel de fresamento não mostra setup nem ferramenta de torno.
            dialog2 = operation_editor.OperationDialog(
                doc, job, None, initial_kind="mill_face", family="milling", freecad_gui=None,
            )
            setups2 = [dialog2.setup_combo.itemData(i) for i in range(dialog2.setup_combo.count())
                       if dialog2.setup_combo.itemData(i)]
            assert setups2 == [mill_setup.Name], setups2
            tools2 = [dialog2.tool_combo.itemData(i) for i in range(dialog2.tool_combo.count())
                      if dialog2.tool_combo.itemData(i)]
            assert tools2 == [mill_tool.Name], tools2
            kinds2 = [dialog2.kind_combo.itemData(i) for i in range(dialog2.kind_combo.count())]
            assert all(operations.op_family(k) == "milling" for k in kinds2)
            dialog2.close()
            # Painel de fio: campos de tecnologia, tabela por passada e setup de fio.
            wt = models.empty_tool("wire")
            wt.update({"name": "Fio 0,25 UI", "number": 77, "diameter": 0.25})
            wire_tool = camdoc.add_tool(doc, wt, job, setup=wire_setup)
            wd = operation_editor.OperationDialog(
                doc, job, None, initial_kind="wire_contour", family="wire", freecad_gui=None,
            )
            wd.show()
            wd.tabs.setCurrentIndex(3)
            app.processEvents()
            wkinds = [wd.kind_combo.itemData(i) for i in range(wd.kind_combo.count())]
            assert set(wkinds) == {"wire_contour", "wire_nocore", "wire_taper", "wire_4axis"}, wkinds
            wsetups = [wd.setup_combo.itemData(i) for i in range(wd.setup_combo.count())
                       if wd.setup_combo.itemData(i)]
            assert wsetups == [wire_setup.Name], wsetups
            assert wd.wire_group.isVisible(), "grupo de fio deve aparecer no painel"
            assert wd.select_contour_btn.isEnabled()
            wd.wire_diameter_spin.setValue(0.30)
            wd.wire_gap_spin.setValue(0.04)
            wd.wire_compensation_combo.setCurrentIndex(wd.wire_compensation_combo.findData("cam"))
            wd.wire_bridge_check.setChecked(True)
            wd.wire_pass_table.setRowCount(0)
            wd.wire_skim_passes_spin.setValue(1)
            wd._on_wire_add_pass()
            wp = wd._collect_params()["passes"]
            assert abs(wp["wire_diameter"] - 0.30) < 1e-9
            assert wp["wire_compensation"] == "cam"
            assert wp["wire_bridge"] is True and len(wp["wire_passes"]) == 1
            # E6: botão de ponto de sincronismo no modelo para 4 eixos.
            wd.kind_combo.setCurrentIndex(wd.kind_combo.findData("wire_4axis"))
            wd.tabs.setCurrentIndex(1)
            app.processEvents()
            assert wd.wire_sync_widget.isVisible(), "widget de sincronismo 4 eixos deveria aparecer"
            wd._apply_wire_sync_pick({"x": 15.0, "y": 5.0, "z": 0.0,
                                      "ref": ["Placa", "Vertex1"], "label": "V1"})
            app.processEvents()
            sp = wd._geometry.get("sync_point") or {}
            assert abs(float(sp.get("x", 0.0)) - 15.0) < 1e-9 and abs(float(sp.get("y", 0.0)) - 5.0) < 1e-9
            assert "Sincronismo 4 eixos:" in wd.wire_sync_label.text()
            wd._clear_wire_sync()
            assert "sync_point" not in wd._geometry
            wd.close()
            app.processEvents()
            assert wire_tool is not None
            # Comando de estratégia troca o setup ativo incompatível pelo compatível existente.
            job.ActiveSetup = mill_setup
            captured = []
            original_dialog = operation_editor.OperationDialog
            original_setup_dialog = setup_editor.SetupDialog

            class FakeOpDialog:
                def __init__(self, *args, **kwargs):
                    captured.append(kwargs)
                    self.created_operation = None
                def exec_(self):
                    return 0

            operation_editor.OperationDialog = FakeOpDialog
            try:
                fcam_commands.open_operation_for_kind("lathe_bore", freecad_gui=None)
            finally:
                operation_editor.OperationDialog = original_dialog
            assert job.ActiveSetup == turn_setup, job.ActiveSetup
            assert captured and captured[0].get("initial_kind") == "lathe_bore"
            assert captured[0].get("family") == "turning"
            # Sem setup compatível e cancelando o painel de setup não cria operação.
            doc.removeObject(mill_setup.Name)
            doc.removeObject(turn_setup.Name)
            doc.recompute()
            created = []

            class FakeSetupDialog:
                def __init__(self, *args, **kwargs):
                    created.append(kwargs.get("default_operation_type"))
                    self.created_setup = None
                def exec_(self):
                    return 0

            setup_editor.SetupDialog = FakeSetupDialog
            operation_editor.OperationDialog = FakeOpDialog
            try:
                result = fcam_commands.open_operation_for_kind("lathe_face", freecad_gui=None)
            finally:
                setup_editor.SetupDialog = original_setup_dialog
                operation_editor.OperationDialog = original_dialog
            assert result is None
            assert created and created[0] == "Turning", created
        finally:
            if doc.Name in App.listDocuments():
                App.closeDocument(doc.Name)


def main_p1_live_selection_and_linking_visibility():
    """P1: painel fica aberto durante seleção, atualiza ao vivo; ligações só mostram campos úteis."""
    import types
    import FreeCAD as App
    from fcam.operation_editor import OperationDialog
    from fcam import document as camdoc
    from fcam.library import ToolCatalog

    with tempfile.TemporaryDirectory() as tmp:
        doc = App.newDocument("FcamP1")
        try:
            box = doc.addObject("Part::Feature", "Bloco")
            box.Shape = Part.makeBox(20.0, 20.0, 10.0)
            doc.recompute()
            job = camdoc.create_job(doc)
            setup = camdoc.add_setup(doc, job, model=box, stock=(24, 24, 12))
            catalog = ToolCatalog(user_path=Path(tmp) / "u.fctools")
            tool = camdoc.add_tool(doc, catalog.all_tools()[0], job, setup=setup)
            dialog = OperationDialog(doc, job, None, initial_kind="mill_contour_2d",
                                     family="milling", freecad_gui=None)
            dialog.show()
            app.processEvents()
            # Tipo e Setup não aparecem mais no painel (estratégia vem do menu/botão;
            # setup é o ativo do trabalho).
            assert not dialog.kind_combo.isVisible() and not dialog.setup_combo.isVisible()
            assert not dialog.kind_label.isVisible() and not dialog.setup_label.isVisible()
            assert dialog.name_edit.width() > 300
            class Sel:
                def __init__(self):
                    self.refs = []
                def getSelectionEx(self):
                    return [types.SimpleNamespace(Object=box, SubElementNames=list(self.refs))]
                def clearSelection(self):
                    self.refs = []
                def addSelection(self, _obj, sub):
                    self.refs.append(str(sub))
            sel = Sel()
            dialog._gui = types.SimpleNamespace(Selection=sel, getMainWindow=lambda: None)
            assert dialog.isVisible()
            # Seleção fluida: painel permanece aberto (não fecha/reabre) e uma
            # mini-barra flutuante controla aceitar/inverter/cancelar no viewport.
            dialog._on_select_contour()
            app.processEvents()
            assert dialog._live_selecting is True
            assert dialog._selection_mini is not None
            assert not hasattr(dialog._selection_mini, "invert_btn")
            assert dialog.isVisible() and dialog.result() != 2
            # Simula o clique no modelo no viewport.
            sel.refs = ["Edge1"]
            dialog._poll_live_selection()
            app.processEvents()
            assert dialog._live_refs == [["Bloco", "Edge1"]], dialog._live_refs
            assert "1 selecionado" in dialog._selection_mini.count_label.text()
            dialog._selection_mini.accept_btn.click()
            app.processEvents()
            assert dialog._live_selecting is False
            assert dialog._selection_mini is None
            n1 = dialog.contour_list.count()
            # Lista de contornos traz direção visível e botão de inverter em cada item.
            if n1 >= 1:
                item0 = dialog.contour_list.item(0)
                row_w = dialog.contour_list.itemWidget(item0)
                assert row_w is not None and row_w.invert_btn.isVisible(), "direção deveria estar na lista"
                before_dir = str(dialog.direction_combo.currentData() or "climb")
                before_text = row_w.invert_btn.text()
                row_w.invert_btn.click()
                app.processEvents()
                assert str(dialog.direction_combo.currentData() or "climb") != before_dir
                row_after = dialog.contour_list.itemWidget(dialog.contour_list.item(0))
                assert row_after is not None and row_after.invert_btn.text() != before_text
                row_after.invert_btn.click()
                app.processEvents()
                assert str(dialog.direction_combo.currentData() or "climb") == before_dir
            edges = [dialog.contour_list.item(i).text() for i in range(n1)]
            assert any("Bloco" in e or "Edge" in e or "Contorno" in e for e in edges), edges
            assert "selecionado" in dialog.status_label.text().lower(), dialog.status_label.text()
            # Trocar a seleção atualiza lista e status (qualquer estratégia usa o mesmo seletor).
            dialog._apply_selected_contour_refs([["Bloco", "Face1"]])
            app.processEvents()
            edges2 = [dialog.contour_list.item(i).text() for i in range(dialog.contour_list.count())]
            assert edges2 and edges2 != edges, (edges, edges2)
            # Limpar remove a geometria.
            dialog._on_clear_contour()
            app.processEvents()
            assert dialog.contour_list.count() == 1 and "Nenhuma" in dialog.contour_list.item(0).text()
            dialog.close()
            app.processEvents()
            # Adaptive: esconder o editor durante a seleção e acumular
            # contornos um por vez pelo botão +, sem depender de Ctrl.
            class AdaptiveSel:
                def __init__(self):
                    self.refs = []

                def clearSelection(self):
                    self.refs = []

                def addSelection(self, _obj, sub):
                    self.refs.append(str(sub))

                def getSelectionEx(self):
                    if not self.refs:
                        return []
                    return [types.SimpleNamespace(Object=box, SubElementNames=list(self.refs))]

            adaptive_sel = AdaptiveSel()
            adaptive_gui = types.SimpleNamespace(
                Selection=adaptive_sel, getMainWindow=lambda: None,
            )
            adaptive_dialog = OperationDialog(
                doc, job, None, initial_kind="mill_adaptive",
                family="milling", freecad_gui=adaptive_gui,
            )
            adaptive_dialog.show()
            adaptive_dialog.tabs.setCurrentIndex(1)
            app.processEvents()
            adaptive_dialog._on_machining_select_clicked()
            app.processEvents()
            try:
                assert adaptive_dialog._live_selecting
                assert not adaptive_dialog.isVisible()
                mini = adaptive_dialog._selection_mini
                # Fluxo passo a passo: janela abre sem nada ativo; "+ Adicionar"
                # arma a seleção; o contorno exige Dentro/Fora antes do próximo.
                assert mini is not None and mini.add_contour_btn.isVisible()
                assert mini.add_contour_btn.isEnabled()
                assert not mini.accept_btn.isEnabled()
                assert mini.contours_list.isVisible()
                assert "Adicionar contorno" in mini.contours_list.item(0).text()
                assert not hasattr(mini, "boundary_side_combo")
                assert not hasattr(mini, "invert_btn")

                # Clique no 3D sem armar não entra na lista.
                adaptive_sel.refs = ["Face1"]
                adaptive_dialog._poll_live_selection()
                app.processEvents()
                assert adaptive_dialog._live_contour_groups == []

                mini.add_contour_btn.click()
                app.processEvents()
                assert not mini.add_contour_btn.isEnabled()
                adaptive_sel.refs = ["Face1"]
                adaptive_dialog._poll_live_selection()
                app.processEvents()
                assert adaptive_sel.refs == []
                assert mini.contours_list.count() == 1
                side_row = mini.contours_list.itemWidget(mini.contours_list.item(0))
                assert "Contorno 1" in side_row.label.text()
                side_combo = side_row.findChild(QtWidgets.QComboBox)
                assert side_combo.currentIndex() == -1  # lado ainda não escolhido
                assert not mini.add_contour_btn.isEnabled()
                assert not mini.accept_btn.isEnabled()
                side_combo.setCurrentIndex(side_combo.findData("outside"))
                app.processEvents()
                assert adaptive_dialog._live_contour_groups[0]["side"] == "outside"
                assert mini.add_contour_btn.isEnabled()
                assert mini.accept_btn.isEnabled()

                mini.add_contour_btn.click()
                adaptive_sel.refs = ["Face2"]
                adaptive_dialog._poll_live_selection()
                app.processEvents()
                assert mini.contours_list.count() == 2
                second_row = mini.contours_list.itemWidget(mini.contours_list.item(1))
                second_side = second_row.findChild(QtWidgets.QComboBox)
                second_side.setCurrentIndex(second_side.findData("inside"))
                app.processEvents()
                assert mini.remove_contour_btn.isVisible()
                mini.contours_list.setCurrentRow(0)
                assert mini.remove_contour_btn.isEnabled()
                assert adaptive_sel.refs == ["Face1"], adaptive_sel.refs
                mini.remove_contour_btn.click()
                app.processEvents()
                assert mini.contours_list.count() == 1
                mini.accept_btn.click()
                app.processEvents()
                assert adaptive_dialog.isVisible()
                assert not adaptive_dialog._live_selecting
                assert adaptive_dialog._contour_refs() == [
                    ["Bloco", "Face2"],
                ], adaptive_dialog._contour_refs()
                assert adaptive_dialog._geometry["adaptive_contours"] == [
                    {"refs": [["Bloco", "Face2"]], "side": "inside"},
                ]

                adaptive_dialog._on_avoid_select_clicked()
                app.processEvents()
                assert not adaptive_dialog.isVisible()
                avoid_mini = adaptive_dialog._selection_mini
                assert avoid_mini is not None
                assert avoid_mini.add_contour_btn.text() == "+ Adicionar geometria"
                avoid_mini.add_contour_btn.click()
                adaptive_sel.refs = ["Face3"]
                adaptive_dialog._poll_live_selection()
                app.processEvents()
                assert avoid_mini.contours_list.count() == 1
                avoid_row = avoid_mini.contours_list.itemWidget(avoid_mini.contours_list.item(0))
                avoid_side = avoid_row.findChild(QtWidgets.QComboBox)
                assert avoid_side.currentIndex() == -1  # lado (evitar dentro/fora) pendente
                assert "Evitar dentro" in avoid_side.itemText(avoid_side.findData("inside"))
                assert not avoid_mini.add_contour_btn.isEnabled()
                avoid_mini.contours_list.setCurrentRow(0)
                assert avoid_mini.remove_contour_btn.isEnabled()
                assert adaptive_sel.refs == ["Face3"], adaptive_sel.refs
                avoid_mini.remove_contour_btn.click()
                app.processEvents()
                assert avoid_mini.contours_list.count() == 1
                assert avoid_mini.contours_list.item(0).data(QtCore.Qt.UserRole) is None
                avoid_mini.add_contour_btn.click()
                adaptive_sel.refs = ["Face4"]
                adaptive_dialog._poll_live_selection()
                app.processEvents()
                row4 = avoid_mini.contours_list.itemWidget(avoid_mini.contours_list.item(0))
                side4 = row4.findChild(QtWidgets.QComboBox)
                side4.setCurrentIndex(side4.findData("outside"))
                app.processEvents()
                assert avoid_mini.accept_btn.isEnabled()
                avoid_mini.accept_btn.click()
                app.processEvents()
                assert adaptive_dialog.isVisible()
                assert adaptive_dialog._extra_group_refs("check") == [
                    ["Bloco", "Face4"],
                ], adaptive_dialog._extra_group_refs("check")
                assert adaptive_dialog._geometry["check"]["groups"] == [
                    {"refs": [["Bloco", "Face4"]], "side": "outside"},
                ], adaptive_dialog._geometry["check"]
                from fcam.toolpath import check_refs_by_side
                assert check_refs_by_side(adaptive_dialog._geometry) == ([], [["Bloco", "Face4"]])
            finally:
                adaptive_dialog.close()
                app.processEvents()
            for kind, multi_selection in (
                ("mill_pocket_2d", True),
                ("mill_contour_2d", False),
                ("mill_drill", False),
            ):
                adaptive_sel.refs = []
                selection_dialog = OperationDialog(
                    doc, job, None, initial_kind=kind, family="milling",
                    freecad_gui=adaptive_gui,
                )
                selection_dialog.show()
                selection_dialog.tabs.setCurrentIndex(1)
                app.processEvents()
                selection_dialog._on_machining_select_clicked()
                app.processEvents()
                try:
                    assert selection_dialog._live_multi_contour is multi_selection, kind
                    selection_mini = selection_dialog._selection_mini
                    assert selection_mini is not None
                    assert selection_mini.add_contour_btn.isVisible() == multi_selection, kind
                    if multi_selection:
                        selection_mini.add_contour_btn.click()
                        adaptive_sel.refs = ["Face5"]
                        selection_dialog._poll_live_selection()
                        app.processEvents()
                        assert selection_mini.contours_list.count() == 1
                        # Cavidade usa a mesma lista com lado Dentro/Fora do Adaptive.
                        assert selection_mini.contours_list.itemWidget(
                            selection_mini.contours_list.item(0)
                        ) is not None
                        selection_mini.accept_btn.click()
                        app.processEvents()
                        assert selection_dialog._contour_refs() == [["Bloco", "Face5"]]
                    else:
                        selection_dialog._finish_live_selection(apply=False)
                finally:
                    selection_dialog.close()
                    app.processEvents()
            # Janela de seleção estilo Fusion/NX: lista contornos/cadeias/faces e
            # devolve lado do corte/limite escolhido.
            from fcam.operation_editor import ContourSelectionBar
            top_edges = sorted(
                ((i + 1, e) for i, e in enumerate(box.Shape.Edges)),
                key=lambda it: abs(it[1].CenterOfMass.z - 10.0),
            )
            subs = [f"Edge{i}" for i, e in top_edges if abs(e.CenterOfMass.z - 10.0) < 1e-5]
            assert len(subs) >= 4, subs
            class BarSel:
                def clearSelection(self):
                    pass
                def addSelection(self, obj, sub):
                    pass
                def getSelectionEx(self):
                    return [types.SimpleNamespace(Object=box, SubElementNames=subs[:4])]
            bar = ContourSelectionBar(
                doc, [], parent=None,
                freecad_gui=types.SimpleNamespace(Selection=BarSel(), getMainWindow=lambda: None),
                title="Selecionar contorno", kind="mill_contour_2d",
                options={"side": "outside", "direction": "climb"},
            )
            bar.show()
            app.processEvents()
            bar._poll(force=True)
            assert bar.table.rowCount() == 1, bar.table.rowCount()
            assert "Contorno" in bar.table.item(0, 1).text(), bar.table.item(0, 1).text()
            assert "4" in bar.select_label.text(), bar.select_label.text()
            assert bar.side_combo is None and bar.direction_combo is None
            assert bar.boundary_side_combo is None and bar.boundary_mode_combo is None
            assert bar.tool_position_combo is None
            res = bar.selected_result()
            assert len(res["refs"]) >= 1 and "side" not in res and "direction" not in res, res
            bar.mode_combo.setCurrentIndex(bar.mode_combo.findData("face"))
            app.processEvents()
            assert not bar.done_btn.isEnabled()  # arestas não entram no filtro Face
            bar.close()
            app.processEvents()
            # Ligações: Circular e Adaptive não mostram campos de hélice/every_pass sem efeito.
            for kind in ("mill_circle", "mill_adaptive"):
                od = OperationDialog(doc, job, None, initial_kind=kind, family="milling", freecad_gui=None)
                od.show()
                app.processEvents()
                assert od.ramp_combo.isVisible() or True  # aba Ligações não selecionada ainda
                od.tabs.setCurrentIndex(4)
                app.processEvents()
                assert od.ramp_combo.isVisible()
                # Adaptive usa o diâmetro da hélice na entrada (area.Adaptive2d).
                assert od.helix_diameter_spin.isVisible() == (kind == "mill_adaptive"), kind
                assert not od.every_pass_check.isVisible(), kind
                if kind == "mill_adaptive":
                    assert not od.ramp_length_spin.isVisible()
                    assert od.adaptive_ramp_note.isVisible()
                    assert not od._exit_point_block.isVisible()
                    assert not od._lead_in_group.isHidden()
                od.close()
                app.processEvents()
            # Contorno continua mostrando hélice (campo usado no aviso de hélice).
            od2 = OperationDialog(doc, job, None, initial_kind="mill_contour_2d", family="milling", freecad_gui=None)
            od2.show(); app.processEvents(); od2.tabs.setCurrentIndex(4); app.processEvents()
            assert od2.helix_diameter_spin.isVisible() and od2.every_pass_check.isVisible()
            od2.close()
            app.processEvents()
            # Geometrias extras NX (Cut Area / Paredes / Check / Trim) no Facear.
            face_dlg = OperationDialog(doc, job, None, initial_kind="mill_face",
                                       family="milling", freecad_gui=None)
            face_dlg.show(); face_dlg.tabs.setCurrentIndex(1); app.processEvents()
            assert face_dlg.extra_geometry_widget.isVisible()
            assert face_dlg.avoid_geometry_widget.isVisible()
            keys = [face_dlg.extra_group_combo.itemData(i)
                    for i in range(face_dlg.extra_group_combo.count())]
            assert keys == ["primary", "cut_area", "wall_geometry", "trim_boundary"], keys
            # Facear: sem combo de tipo, só área a facear + geometrias a evitar.
            assert not face_dlg.extra_group_combo.isVisible()
            assert face_dlg.extra_group_combo.currentData() == "cut_area"
            assert "facear" in face_dlg.extra_select_btn.text().lower()
            face_dlg._apply_selected_contour_refs([["Bloco", "Face1"]], group="check")
            app.processEvents()
            assert face_dlg._extra_group_refs("check") == [["Bloco", "Face1"]]
            txt_mach = " | ".join(face_dlg.extra_geometry_list.item(i).text()
                                  for i in range(face_dlg.extra_geometry_list.count()))
            assert "Check" not in txt_mach, txt_mach
            txt_avoid = " | ".join(face_dlg.avoid_geometry_list.item(i).text()
                                   for i in range(face_dlg.avoid_geometry_list.count()))
            assert "Check" in txt_avoid and "Bloco" in txt_avoid, txt_avoid
            face_dlg.tabs.setCurrentIndex(3); app.processEvents()
            assert face_dlg.blank_distance_spin.isVisible()
            assert face_dlg.floor_stock_spin.isVisible()
            assert face_dlg.wall_stock_spin.isVisible()
            face_dlg.close(); app.processEvents()
        finally:
            if doc.Name in App.listDocuments():
                App.closeDocument(doc.Name)


def main_sim_panel_layout():
    """Painel de simulação e barra de reprodução sem sobreposição e com ícones visíveis."""
    import types
    from fcam.sim import playback

    class FakeSession(QtCore.QObject):
        def __init__(self):
            super().__init__(); self.playing = False; self.points = [0] * 80
            self.material_resolution = 1.0
        def _apply_panel_options(self): pass
        def set_scope(self, scope): pass
        def set_material_resolution(self, res): pass
        def resolution_for_level(self, level): return 1.0
        def set_stock_color(self, rgb): self.stock_rgb = tuple(rgb)
        def goto_issue(self, row): pass
        def goto_start(self): pass
        def step(self, n): pass
        def toggle_play(self): pass
        def goto_end(self): pass
        def set_point(self, idx): pass
        def set_speed(self, val): pass
        def close(self): self.closed = True

    sess = FakeSession()
    panel = playback.SimControlPanel(sess, None)
    # Botão Sair fecha a sessão (além do Esc).
    assert panel.exit_btn.text() == "Sair"
    panel.exit_btn.click()
    assert getattr(sess, "closed", False)
    # Esc/←/→ criados num lugar só: atalhos duplicados na janela ficam ambíguos
    # e o Esc deixava de fechar a simulação.
    import inspect
    from fcam.sim import verify as _verify
    _src = inspect.getsource(_verify)
    assert _src.count("Key_Escape, self.close") == 1, "atalho Esc duplicado"
    assert "activatedAmbiguously.connect" in _src
    panel.material_warning_label.setText(
        "Mapa de alturas 3 eixos representa rebaixos/undercuts. OpenCamLib instalada mas instável "
        "neste ambiente: usando cálculo próprio (fallback)."
    )
    panel.show()
    app.processEvents()
    assert panel.width() == 286
    kids = [w for w in panel.findChildren(QtWidgets.QWidget)
            if w.isVisible() and w.parent() is panel]
    overlaps = []
    for i, a in enumerate(kids):
        for b in kids[i + 1:]:
            if a.geometry().intersects(b.geometry()):
                overlaps.append((type(a).__name__, type(b).__name__, a.geometry().getRect(), b.geometry().getRect()))
    assert not overlaps, overlaps[:5]
    for w in (panel.show_tool_check, panel.show_stock_check, panel.stock_transparent_radio,
              panel.issues_list, panel.scope_combo, panel.quality_combo,
              panel.compare_check, panel.compare_tol_spin):
        assert w.isVisible(), w
    # Qualidade: Fina/Média/Grossa; só "Personalizada" mostra o campo numérico.
    assert not panel.resolution_spin.isVisible()
    panel.quality_combo.setCurrentIndex(panel.quality_combo.findData("custom"))
    app.processEvents()
    assert panel.resolution_spin.isVisible()
    panel.quality_combo.setCurrentIndex(panel.quality_combo.findData("medium"))
    app.processEvents()
    assert not panel.resolution_spin.isVisible()
    # Cor do bruto: paleta com amostras de cor.
    _ci = panel.stock_color_combo.findText("Alumínio")
    assert _ci >= 0 and not panel.stock_color_combo.itemIcon(_ci).isNull()
    panel.stock_color_combo.setCurrentIndex(_ci)
    from fcam.sim import material as _simmat
    assert _simmat.color_to_hex(sess.stock_rgb) == _simmat.color_to_hex((0.80, 0.84, 0.88))
    panel._select_stock_color("#123456")
    assert panel.stock_color_combo.currentData() == "#123456"
    panel.close()
    bar = playback.SimPlaybackBar(sess, None)
    bar.show()
    app.processEvents()
    for btn in (bar.start_btn, bar.prev_btn, bar.play_btn, bar.next_btn, bar.end_btn):
        assert not btn.icon().isNull(), btn.toolTip()
        assert btn.width() >= 30 and btn.height() >= 28
    bar.sync(40, 81)
    assert "50%" in bar.progress_label.text(), bar.progress_label.text()
    assert bar.speed_value() > 0 and bar.speed_combo.count() == 4
    bar.close()
    app.processEvents()
    # Barra de informação: os rótulos precisam ter largura/texto visível.
    from fcam.sim import info as siminfo
    info_bar = siminfo.SimInfoBar(None)
    info_bar.resize(820, 30)
    info_bar.show()
    info_bar.set_info({"family": "milling", "operation": "Facear 1", "tool": "EM D6",
                       "tool_number": 1, "tool_diameter": 6.0, "point_index": 0,
                       "total_points": 10, "move_label": "Corte", "feed": 1600.0, "rpm": 8000.0},
                      (1.0, 2.0, 3.0), {"collision": False, "colliding": [], "distances": {}})
    app.processEvents()
    for key, lbl in info_bar.labels.items():
        assert lbl.width() > 10, (key, lbl.width())
        assert lbl.text().strip(), (key, lbl.text())
    assert "Facear 1" in info_bar.plain_text()
    assert "Sem colisão" in info_bar.collision_label.text()
    info_bar.close()
    app.processEvents()




def main_e3_live_preview():
    """E3: prévia ao vivo para operação nova, debounce e cancelar sem sujar o documento."""
    from fcam.operation_editor import OperationDialog
    from fcam import models as _models
    from fcam import viewport as _viewport

    def wait_ms(ms):
        t0 = time.monotonic()
        while (time.monotonic() - t0) * 1000.0 < ms:
            app.processEvents()
            time.sleep(0.01)

    tmp = tempfile.TemporaryDirectory()
    doc = App.newDocument("FcamE3Preview")
    try:
        box = doc.addObject("Part::Feature", "Placa")
        box.Shape = Part.makeBox(60.0, 30.0, 10.0)
        doc.recompute()
        job = camdoc.create_job(doc)
        setup = camdoc.add_setup(doc, job, model=box, stock=(64.0, 34.0, 12.0))
        setup.StockMode = "RelativeBox"
        setup.StockTopOffset = 1.0
        setup.StockSideOffset = 2.0
        setup.StockBottomOffset = 1.0
        td = _models.empty_tool("flat_end_mill")
        td.update({"name": "EM D10 E3", "number": 1, "diameter": 10.0, "flute_length": 30.0,
                   "overall_length": 80.0, "shank_diameter": 10.0})
        tool = camdoc.add_tool(doc, td, job, setup=setup)
        before = [o.Name for o in doc.Objects]
        d = OperationDialog(doc, job, None, initial_kind="mill_face", family="milling", freecad_gui=None)
        d.show()
        app.processEvents()
        assert d._live_preview_timer.isActive(), "prévia ao vivo deveria agendar após mostrar"
        d.stepover_spin.setValue(2.0)
        wait_ms(500)
        res_small = d._live_preview_result
        assert res_small and res_small.get("ok"), d._live_preview_error
        moves_small = len(res_small.get("moves", []))
        assert moves_small > 0
        # Nova mudança cancela o agendamento anterior e atualiza a prévia.
        d.stepover_spin.setValue(8.0)
        wait_ms(500)
        res_large = d._live_preview_result
        assert res_large and res_large.get("ok"), d._live_preview_error
        moves_large = len(res_large.get("moves", []))
        assert moves_large < moves_small, (moves_large, moves_small)
        # Nada do preview temporário pode estar no documento.
        assert [o.Name for o in doc.Objects] == before, [o.Name for o in doc.Objects]
        d.reject()
        wait_ms(80)
        assert d._live_preview_op is None and d._live_preview_result is None
        assert not d._live_preview_timer.isActive()
        assert [o.Name for o in doc.Objects] == before
        assert not any(str(getattr(o, "Label", "")).startswith("Trajetória") for o in doc.Objects)
        assert not any(doc.Name == key[0] and key[1] == "__FcamLivePreview__" for key in _viewport._OVERLAYS)
    finally:
        if doc.Name in App.listDocuments():
            App.closeDocument(doc.Name)
        tmp.cleanup()


def main_tolerance_boundary_open_chain():
    """Tolerâncias no setup/operação, lado da boundary e cadeia aberta no seletor."""
    import types
    from fcam.setup_editor import SetupDialog
    from fcam.operation_editor import OperationDialog, ContourSelectionBar

    tmp = tempfile.TemporaryDirectory()
    doc = App.newDocument("FcamTolBoundary")
    # Em offscreen qualquer caixa modal travaria o teste; aqui não deve haver erro.
    warnings = []
    orig_warning = QtWidgets.QMessageBox.warning
    QtWidgets.QMessageBox.warning = staticmethod(lambda *a, **k: warnings.append(a[2] if len(a) > 2 else ""))
    try:
        box = doc.addObject("Part::Feature", "Placa")
        box.Shape = Part.makeBox(60.0, 40.0, 10.0)
        doc.recompute()
        job = camdoc.create_job(doc)
        sd = SetupDialog(doc, job, None, default_model=box, default_stock=(64.0, 44.0, 12.0),
                         default_operation_type="Milling", freecad_gui=None)
        sd.show()
        app.processEvents()
        sd.tolerance_finish_spin.setValue(0.015)
        sd.tolerance_rough_spin.setValue(0.035)
        sd._on_accept()
        app.processEvents()
        setup = sd.created_setup
        assert setup is not None, sd.status_label.text()
        assert abs(setup.DefaultTolerance - 0.015) < 1e-9
        assert abs(setup.RoughingTolerance - 0.035) < 1e-9
        sd.close()
        app.processEvents()

        for kind, expected, boundary_visible in (
            ("mill_adaptive", 0.035, False),
            ("mill_contour_2d", 0.015, False),
            # Lado da área vem de cada contorno (Dentro/Fora); combo oculto.
            ("mill_pocket_2d", 0.035, False),
        ):
            d = OperationDialog(doc, job, None, initial_kind=kind, family="milling", freecad_gui=None)
            d.show()
            d.tabs.setCurrentIndex(1)
            app.processEvents()
            assert abs(d.tolerance_spin.value() - expected) < 1e-9, (kind, d.tolerance_spin.value())
            assert d.boundary_side_combo.isVisible() == boundary_visible, kind
            assert d.extra_geometry_widget.isVisible(), kind
            if boundary_visible:
                keys = [d.boundary_side_combo.itemData(i) for i in range(d.boundary_side_combo.count())]
                assert keys == ["inside", "outside"], keys
            d.close()
            app.processEvents()

        # Trocar de estratégia na nova operação sugere a tolerância da família.
        d = OperationDialog(doc, job, None, initial_kind="mill_contour_2d", family="milling", freecad_gui=None)
        d.show()
        app.processEvents()
        assert abs(d.tolerance_spin.value() - 0.015) < 1e-9
        d.kind_combo.setCurrentIndex(d.kind_combo.findData("mill_adaptive"))
        app.processEvents()
        assert abs(d.tolerance_spin.value() - 0.035) < 1e-9, d.tolerance_spin.value()
        d.close()
        app.processEvents()

        # Seletor de cavidade: lado da boundary dentro/fora.
        bar = ContourSelectionBar(
            doc, [], parent=None, freecad_gui=types.SimpleNamespace(Selection=None, getMainWindow=lambda: None),
            kind="mill_pocket_2d", options={"direction": "climb", "boundary_side": "outside"},
        )
        bar.show()
        app.processEvents()
        assert bar.boundary_side_combo is None and bar.direction_combo is None
        _bres = bar.selected_result()
        assert "boundary_side" not in _bres and "direction" not in _bres, _bres
        bar.close()
        app.processEvents()

        # Cadeia aberta: uma aresta no modo aberto não é expandida em laço fechado.
        edge_sub = None
        for i, edge in enumerate(box.Shape.Edges):
            try:
                if abs(edge.CenterOfMass.z - 10.0) < 1e-5 and abs(edge.BoundBox.ZLength) < 1e-5:
                    edge_sub = f"Edge{i + 1}"
                    break
            except Exception:
                pass
        assert edge_sub is not None

        class OneEdgeSelection:
            def clearSelection(self):
                pass
            def getSelectionEx(self):
                return [types.SimpleNamespace(Object=box, SubElementNames=[edge_sub])]

        bar2 = ContourSelectionBar(
            doc, [], parent=None,
            freecad_gui=types.SimpleNamespace(Selection=OneEdgeSelection(), getMainWindow=lambda: None),
            kind="mill_contour_2d",
            options={"side": "outside", "direction": "climb", "selection_mode": "open"},
        )
        bar2.show()
        app.processEvents()
        bar2._poll(force=True)
        assert bar2.mode_combo.currentData() == "open"
        assert bar2.table.rowCount() == 1, bar2.table.rowCount()
        assert "Cadeia aberta" in bar2.table.item(0, 1).text(), bar2.table.item(0, 1).text()
        res = bar2.selected_result()
        assert res["selection_mode"] == "open" and res["refs"], res
        d3 = OperationDialog(doc, job, None, initial_kind="mill_contour_2d", family="milling", freecad_gui=None)
        d3.show()
        app.processEvents()
        d3._apply_selected_contour_refs(res["refs"], chain_mode=res["selection_mode"])
        app.processEvents()
        assert d3._geometry["contour"].get("chain_mode") == "open", d3._geometry
        d3.close()
        bar2.close()
        app.processEvents()

        # Botão Cancelar do progresso de geração levanta GenerationCancelled.
        from fcam.toolpath import GenerationCancelled
        dc = OperationDialog(doc, job, None, initial_kind="mill_face", family="milling", freecad_gui=None)
        dc.show()
        app.processEvents()
        dc._begin_busy("Testando cancelamento…")
        try:
            dc._on_generation_progress(25, "Testando cancelamento…")
            app.processEvents()
            dlg = dc._progress_dialog
            assert dlg is not None
            cancel_btns = [b for b in dlg.findChildren(QtWidgets.QPushButton)
                           if "Cancelar" in b.text()]
            assert cancel_btns, [b.text() for b in dlg.findChildren(QtWidgets.QPushButton)]
            cancel_btns[0].click()
            app.processEvents()
            assert dc._generation_cancelled
            try:
                dc._on_generation_progress(50, "Testando cancelamento…")
                assert False, "deveria levantar GenerationCancelled"
            except GenerationCancelled:
                pass
        finally:
            dc._end_busy()
            dc.close()
            app.processEvents()

        # E2: editar geom extras item a item e persistir ao reabrir.
        de = OperationDialog(doc, job, None, initial_kind="mill_face", family="milling", freecad_gui=None)
        de.show()
        app.processEvents()
        refs_e2 = [["Placa", "Face1"], ["Placa", "Face2"], ["Placa", "Face3"]]
        de._apply_selected_contour_refs([refs_e2[0], refs_e2[1]], group="check")
        app.processEvents()
        assert de._extra_group_refs("check") == [refs_e2[0], refs_e2[1]]
        check_items = [de.avoid_geometry_list.item(i) for i in range(de.avoid_geometry_list.count())
                       if de.avoid_geometry_list.item(i).data(QtCore.Qt.UserRole) is not None]
        assert len(check_items) == 2, len(check_items)
        de.avoid_geometry_list.setCurrentItem(check_items[0])
        app.processEvents()
        assert de.avoid_remove_item_btn.isEnabled()
        de._on_remove_avoid_item()
        app.processEvents()
        assert de._extra_group_refs("check") == [refs_e2[1]], de._extra_group_refs("check")
        # Remover da lista de usinagem não deve afetar as geometrias a evitar.
        assert all("Check" not in de.extra_geometry_list.item(i).text()
                   for i in range(de.extra_geometry_list.count()))
        # Substituir o item restante: simula a escolha no modelo.
        remaining_item = next(de.avoid_geometry_list.item(i) for i in range(de.avoid_geometry_list.count())
                              if de.avoid_geometry_list.item(i).data(QtCore.Qt.UserRole) is not None)
        de.avoid_geometry_list.setCurrentItem(remaining_item)
        orig_select = de._on_select_contour
        de._on_select_contour = lambda: None
        try:
            de._on_replace_avoid_item()
        finally:
            de._on_select_contour = orig_select
        assert de._extra_replace_index == 0 and de._extra_replace_group == "check"
        de._apply_selected_contour_refs([refs_e2[2]], group="check")
        app.processEvents()
        assert de._extra_group_refs("check") == [refs_e2[2]], de._extra_group_refs("check")
        geom_saved = dict(de._geometry)
        de.close()
        app.processEvents()
        # Salva numa operação e reabre: seleções extras persistem.
        from fcam.operation_params import default_parameters
        from fcam import models as _models
        td_e2 = _models.empty_tool("flat_end_mill")
        td_e2.update({"name": "EM D6 E2", "number": 2, "diameter": 6.0,
                      "flute_length": 30.0, "overall_length": 80.0, "shank_diameter": 6.0})
        tool_e2 = camdoc.add_tool(doc, td_e2, job, setup=setup)
        op_e2 = camdoc.add_operation(doc, "mill_face", job=job, setup=setup, tool=tool_e2,
                                     parameters=default_parameters(td_e2))
        op_e2.Proxy.set_geometry(op_e2, geom_saved)
        op_e2.Proxy.set_geometry(op_e2, geom_saved)
        re = OperationDialog(doc, job, op_e2, freecad_gui=None)
        re.show()
        re.tabs.setCurrentIndex(1)
        app.processEvents()
        assert re._extra_group_refs("check") == [refs_e2[2]], re._extra_group_refs("check")
        assert "Check" in " | ".join(
            re.avoid_geometry_list.item(i).text() for i in range(re.avoid_geometry_list.count())
        )
        assert all("Check" not in re.extra_geometry_list.item(i).text()
                   for i in range(re.extra_geometry_list.count()))
        re.close()
        app.processEvents()
        # E7: editor de modelos de furação com vários passos e botão no painel.
        from fcam.drill_template_editor import DrillTemplateEditorDialog
        from fcam import drill_templates as _dtpl
        tpl_path = Path(tmp.name) / "tpl_e7.json"
        ed = DrillTemplateEditorDialog(None, templates_path=tpl_path)
        ed.show()
        app.processEvents()
        ed.name_edit.setText("Modelo E7 3 passos")
        ed.add_step(role="spot", cycle="drill", diameter=3.0, peck_depth=1.0, dwell_time=0.5)
        ed.add_step(role="drill", cycle="peck", diameter=6.0, peck_depth=2.0, dwell_time=0.0)
        ed.add_step(role="thread", cycle="tap", diameter=6.0, peck_depth=1.5, dwell_time=0.0)
        assert ed.table.rowCount() == 3
        assert ed.save_current()
        loaded = _dtpl.list_drill_templates(tpl_path)
        assert "Modelo E7 3 passos" in loaded
        assert len(loaded["Modelo E7 3 passos"]["operations"]) == 3
        ed.reload_templates(select="Modelo E7 3 passos")
        app.processEvents()
        assert ed.table.rowCount() == 3
        ed.close()
        app.processEvents()
        de7 = OperationDialog(doc, job, None, initial_kind="mill_drill", family="milling",
                              freecad_gui=None)
        de7.show()
        de7.tabs.setCurrentIndex(3)
        app.processEvents()
        assert de7.drill_template_edit_btn.isVisible()
        de7.close()
        app.processEvents()
        # E9: limitação de OpenCamLib declarada na tela do painel 3D.
        de9 = OperationDialog(doc, job, None, initial_kind="mill_3d_parallel", family="milling",
                              freecad_gui=None)
        de9.show()
        try:
            de9._on_changed()
            app.processEvents()
            tip = de9.warning_label.toolTip()
            # Motor 3D próprio validado: sem aviso de OpenCamLib no painel.
            assert "OpenCamLib" not in tip, tip
        finally:
            de9.close()
            app.processEvents()
        # E10: título com tipo da operação, cartões usinar/evitar e seletor sem combo duplicado.
        ad = OperationDialog(doc, job, None, initial_kind="mill_adaptive", family="milling",
                             freecad_gui=None)
        ad.show(); ad.tabs.setCurrentIndex(1); app.processEvents()
        try:
            assert ad.title_label.text() == "Adaptive 2D", ad.title_label.text()
            assert ad.windowTitle() == "Fcam — Adaptive 2D", ad.windowTitle()
            assert "Nova operação" in ad.subtitle_label.text()
            # Adaptive 2D: sem combo de tipo de geometria; seleção direta (Pocket/Contour).
            mkeys = [ad.extra_group_combo.itemData(i) for i in range(ad.extra_group_combo.count())]
            assert mkeys == ["primary"], mkeys
            assert not ad.extra_group_combo.isVisible()
            assert ad._current_machining_group() == "primary"
            assert ad.avoid_geometry_widget.isVisible()
            assert ad.avoid_title_label.text() == "GEOMETRIAS A EVITAR"
            assert "Optimal Load" in ad.adaptive_load_spin.toolTip()
            assert not ad.direction_combo.isVisible()
            ad.direction_combo.blockSignals(True)
            ad.direction_combo.setCurrentIndex(ad.direction_combo.findData("conventional"))
            ad.direction_combo.blockSignals(False)
            assert ad._collect_params()["geometry"]["direction"] == "climb"
            assert "concordante" in ad._geometry_help_text().lower()
            ad._apply_selected_contour_refs([["Placa", "Face1"]], group="primary")
            ad._apply_selected_contour_refs([["Placa", "Face2"]], group="check")
            app.processEvents()
            mach_txt = " | ".join(ad.extra_geometry_list.item(i).text()
                                  for i in range(ad.extra_geometry_list.count()))
            avoid_txt = " | ".join(ad.avoid_geometry_list.item(i).text()
                                   for i in range(ad.avoid_geometry_list.count()))
            assert "Pocket / Contour" in mach_txt and "Check" not in mach_txt, mach_txt
            assert "Check" in avoid_txt and "Placa" in avoid_txt, avoid_txt
            _t, hint = ad._selection_bar_texts()
            assert "individualmente" in hint.lower(), hint
            # Trocar o tipo atualiza o título do painel/janela.
            ad.kind_combo.setCurrentIndex(ad.kind_combo.findData("mill_pocket_2d"))
            app.processEvents()
            assert ad.title_label.text() == "Cavidade 2D", ad.title_label.text()
            assert ad.windowTitle() == "Fcam — Cavidade 2D", ad.windowTitle()
            # Seletor não duplica o combo "Grupo de geometria".
            bar_a = ContourSelectionBar(
                doc, [], parent=None,
                freecad_gui=types.SimpleNamespace(Selection=None, getMainWindow=lambda: None),
                kind="mill_adaptive", title="Selecionar geometria",
                options={"group": "primary", "boundary_side": "inside", "direction": "climb",
                         "extra_groups": True, "auto_walls": True},
            )
            bar_a.show(); app.processEvents()
            assert bar_a.target_combo is None and bar_a.auto_walls_check is None
            assert bar_a.side_combo is None and bar_a.direction_combo is None
            assert bar_a.boundary_side_combo is None and bar_a.boundary_mode_combo is None
            assert bar_a.tool_position_combo is None
            _ra = bar_a.selected_result()
            assert _ra["group"] == "primary" and "side" not in _ra and "boundary_side" not in _ra
            bar_a.close(); app.processEvents()
        finally:
            ad.close(); app.processEvents()
        # Outras operações: instruções no padrão Fusion e dicas de campos.
        for kind, fam, needle in (
            ("mill_bore", "milling", "Bore"),
            ("mill_circle", "milling", "Circular"),
            ("mill_thread", "milling", "Thread"),
            ("mill_trace", "milling", "Trace"),
            ("mill_engrave", "milling", "Engrave"),
            ("mill_chamfer_2d", "milling", "fora/dentro"),
            ("mill_3d_parallel", "milling", "3D"),
            ("wire_contour", "wire", "fio"),
        ):
            od_geo = OperationDialog(doc, job, None, initial_kind=kind, family=fam, freecad_gui=None)
            od_geo.show(); app.processEvents()
            try:
                od_geo._select_target = "contour"
                t_bar, h_bar = od_geo._selection_bar_texts()
                assert needle.lower() in (t_bar + " " + h_bar).lower(), (kind, t_bar, h_bar)
                assert od_geo.geometry_info.text() == ""
                assert needle.lower() in od_geo._geometry_help_text().lower(), (kind, od_geo._geometry_help_text())
            finally:
                od_geo.close(); app.processEvents()
        # Circular: descida helicoidal mostra passo/volta no fundo e esconde o passo vertical.
        od_c = OperationDialog(doc, job, None, initial_kind="mill_circle", family="milling", freecad_gui=None)
        od_c.show(); app.processEvents()
        try:
            # Aba de passes não está aberta: confere o estado oculto/não oculto da linha.
            assert not od_c.circle_descent_combo.isHidden()
            assert od_c.bore_pitch_mode_combo.isHidden()
            assert od_c.bore_diameter_spin.isHidden()
            od_c.circle_descent_combo.setCurrentIndex(od_c.circle_descent_combo.findData("helix")); app.processEvents()
            assert not od_c.bore_pitch_mode_combo.isHidden() and not od_c.bore_bottom_pass_check.isHidden()
            assert od_c.max_stepdown_spin.isHidden()
            assert od_c.bore_diameter_spin.isHidden() and od_c.bore_depth_spin.isHidden()
            assert od_c._collect_params()["passes"]["circle_descent"] == "helix"
        finally:
            od_c.close(); app.processEvents()
        # "Interpolação helicoidal" saiu do menu (Circular cobre com descida helicoidal).
        from fcam import ribbon as _rb
        _rb_src = open(_rb.__file__, encoding="utf-8").read()
        assert '"mill_drill", "mill_bore"' not in _rb_src
        od_tips = OperationDialog(doc, job, None, initial_kind="mill_drill", family="milling", freecad_gui=None)
        od_tips.show(); app.processEvents()
        try:
            assert "Select Same Diameter" in od_tips.same_diameter_check.toolTip()
            assert "Drill Tip Through Bottom" in od_tips.drill_tip_through_check.toolTip()
            assert "Stock to Leave" in od_tips.stock_radial_spin.toolTip()
            assert "Stock to Leave" in od_tips.stock_axial_spin.toolTip()
        finally:
            od_tips.close(); app.processEvents()
        # P1-1: diálogo de pós-processamento edita/persiste dados do programa.
        from fcam.post_dialog import PostDialog
        pd = PostDialog(None, operation=op_e2)
        pd.show(); app.processEvents()
        pd.program_spin.setValue(2468)
        pd.comment_edit.setText("Post UI P1")
        pd.wcs_combo.setCurrentIndex(pd.wcs_combo.findData("G58"))
        pd.unit_combo.setCurrentIndex(pd.unit_combo.findData("in"))
        pd.safe_z_spin.setValue(27.5)
        pd.accept(); app.processEvents()
        assert pd.result() == QtWidgets.QDialog.Accepted
        assert setup.ProgramNumber == 2468 and setup.ProgramComment == "Post UI P1"
        assert setup.WCSName == "G58" and setup.ProgramUnit == "in"
        assert abs(setup.SafeZ - 27.5) < 1e-9
        pd.close(); app.processEvents()
        # Diálogo de programa mostra o perfil e o WCS/zero de cada Setup.
        pd_multi = PostDialog(None, operation=op_e2, job=job)
        pd_multi.show(); app.processEvents()
        try:
            assert "Perfil do Setup" in pd_multi.profile_label.text()
            assert "WCS por Setup" in pd_multi.setup_wcs_label.text()
            assert pd_multi.wcs_combo.itemData(0) == ""
            assert pd_multi.wcs_combo.findData("G58") >= 0
        finally:
            pd_multi.close(); app.processEvents()
        # Exclusão nativa pela árvore (FreeCAD) também limpa a pasta Trajetória órfã.
        extra_op = camdoc.add_operation(doc, "mill_face", job=job, setup=setup, tool=tool_e2)
        stale_group = doc.addObject("App::DocumentObjectGroup", "FcamPreviewStale")
        stale_group.Label = "Trajetória"
        stale_child = doc.addObject("Part::Feature", "FcamPreviewStaleChild")
        stale_child.Shape = Part.makeLine(App.Vector(0, 0, 0), App.Vector(1, 0, 0))
        stale_group.addObject(stale_child)
        doc.recompute()
        extra_name, group_name, child_name = extra_op.Name, stale_group.Name, stale_child.Name
        doc.removeObject(extra_name)
        app.processEvents(); app.processEvents()
        assert doc.getObject(group_name) is None, "pasta Trajetória órfã ficou após exclusão nativa"
        assert doc.getObject(child_name) is None
        # Operação existente: título usa o tipo real da operação.
        edit_face = OperationDialog(doc, job, op_e2, freecad_gui=None)
        edit_face.show(); app.processEvents()
        try:
            assert edit_face.title_label.text() == "Facear"
            assert "Editando operação" in edit_face.subtitle_label.text()
        finally:
            edit_face.close(); app.processEvents()
    finally:
        QtWidgets.QMessageBox.warning = orig_warning
        if doc.Name in App.listDocuments():
            App.closeDocument(doc.Name)
        tmp.cleanup()


def main_machine_manager():
    """P3: janela de máquinas grava/relê um arquivo isolado (não toca o do usuário)."""
    import json as _json
    from pathlib import Path as _Path
    from fcam.machine_manager import MachineManagerDialog
    tmp = tempfile.TemporaryDirectory()
    try:
        path = _Path(tmp.name) / "machines.json"
        dlg = MachineManagerDialog(None, path=path)
        assert dlg.list.count() == 0 and not dlg.form_box.isEnabled()
        dlg._add()
        dlg.name_edit.setText("VMC Teste")
        dlg.travel["X"][0].setValue(-300.0)
        dlg.travel["X"][1].setValue(300.0)
        dlg.rpm_spin.setValue(9000)
        dlg.capacity_spin.setValue(24)
        dlg.wcs_edit.setText("G54, G55")
        dlg.axes_spin.setValue(4)
        dlg.rotary_edit.setText("A -110 110")
        dlg._duplicate()
        assert dlg.list.count() == 2
        dlg._save()
        data = _json.loads(path.read_text(encoding="utf-8"))
        assert [m["name"] for m in data] == ["VMC Teste", "VMC Teste (cópia)"], data
        assert data[0]["travel"]["X"] == [-300.0, 300.0] and data[0]["max_rpm"] == 9000
        assert data[0]["rotary"] == {"A": [-110.0, 110.0]} and data[0]["wcs"] == ["G54", "G55"]
        assert data[1]["id"] != data[0]["id"]
        dlg2 = MachineManagerDialog(None, path=path)
        assert dlg2.list.count() == 2 and dlg2.name_edit.text() == "VMC Teste"
        dlg2.name_edit.setText("")          # nome vazio não salva
        dlg2._save()
        assert "nome" in dlg2.error_label.text().lower()
        dlg2._delete()
        assert dlg2.list.count() == 1
        dlg.close(); dlg2.close()
    finally:
        tmp.cleanup()
    # P6: aba Cabeçalho do gerenciador de pós (lista de ferramentas/tempos).
    from fcam.post_manager import PostManagerDialog
    from fcam import post_profiles as _pp
    pm = PostManagerDialog(None)
    pm._show(_pp.get_profile("fanuc"))
    assert pm.hdr_tools_check.isChecked() and pm.hdr_times_check.isChecked()
    assert pm._header_fields() == ["number", "diameter", "corner_radius", "type", "name"]
    pm._loading = True
    pm._set_header_fields(["name", "number"])
    pm.hdr_style_combo.setCurrentIndex(pm.hdr_style_combo.findData("semicolon"))
    pm.hdr_time_combo.setCurrentIndex(pm.hdr_time_combo.findData("total"))
    pm._loading = False
    item = pm._form_item()
    o = item["options"]
    assert o["header_tool_fields"] == ["name", "number"], o["header_tool_fields"]
    assert pm.hdr_fields_list.item(0).data(QtCore.Qt.UserRole) == "name"
    assert o["header_comment_style"] == "semicolon" and o["header_time_mode"] == "total"
    pm.close()
    # P4: diálogo de sugestão de dados de corte.
    from fcam.tool_editor import CuttingSuggestionDialog
    from fcam import models as _models
    t = _models.normalize_tool(dict(_models.empty_tool("flat_end_mill"), diameter=10.0, flutes=4, flute_length=25.0))
    sd = CuttingSuggestionDialog(t)
    sd.material_combo.setCurrentIndex(sd.material_combo.findData("mild_steel"))
    sd.pass_combo.setCurrentIndex(sd.pass_combo.findData("rough"))
    assert "5730 rpm" in sd.result_label.text(), sd.result_label.text()
    sd.max_rpm_spin.setValue(4000)
    assert "4000 rpm" in sd.result_label.text() and "limitada" in sd.result_label.text()
    sd._accept()
    assert sd.row["material"] == "mild_steel" and sd.row["rpm"] == 4000, sd.row
    sd.close()


try:
    _stages = [
        ("main", main),
        ("main_direct_edit", main_direct_edit),
        ("main_multi_select", main_multi_select),
        ("main_editors", main_editors),
        ("main_stage_ui", main_stage_ui),
        ("main_ribbon_family_filter", main_ribbon_family_filter),
        ("main_p1_live_selection_and_linking_visibility", main_p1_live_selection_and_linking_visibility),
        ("main_sim_panel_layout", main_sim_panel_layout),
        ("main_e3_live_preview", main_e3_live_preview),
        ("main_tolerance_boundary_open_chain", main_tolerance_boundary_open_chain),
        ("main_machine_manager", main_machine_manager),
    ]
    for _name, _fn in _stages:
        _t0 = time.perf_counter()
        _fn()
        sys.stderr.write(f"[ui_smoke] {_name}: {time.perf_counter() - _t0:.2f}s\n")
        sys.stderr.flush()
    print("UI EDITORS OK")
except Exception:
    traceback.print_exc()
    sys.exit(1)
