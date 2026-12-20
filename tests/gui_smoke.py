"""Teste de fumaça da workbench no FreeCAD com interface gráfica.

Roda com QT_QPA_PLATFORM=offscreen via scripts/test_gui.sh. Verifica se o
addon é carregado pelo FreeCAD, se a workbench aparece, se os comandos são
registrados e se a árvore CAM e o gerenciador de ferramentas funcionam.
"""

import os
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = os.environ.get("FCAM_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

STATUS = 0
try:
    import FreeCAD
    import FreeCADGui as Gui
    from PySide6 import QtWidgets

    def process_events(rounds=8):
        for _ in range(rounds):
            QtWidgets.QApplication.processEvents()

    workbenches = Gui.listWorkbenches()
    assert "FcamWorkbench" in workbenches, "Workbench FcamWorkbench não registrada"
    Gui.activateWorkbench("FcamWorkbench")
    commands = sorted(c for c in Gui.listCommands() if c.startswith("Fcam_"))
    for name in ("Fcam_NewJob", "Fcam_NewSetup", "Fcam_NewOperation", "Fcam_ToolManager",
                 "Fcam_Simulate", "Fcam_PostFanuc", "Fcam_VerifyPosition",
                 "Fcam_NewSetupTurning", "Fcam_NewSetupWire", "Fcam_ToolManagerTurning",
                 "Fcam_Op_mill_face", "Fcam_Op_lathe_profile", "Fcam_Op_wire_contour"):
        assert name in commands, f"Comando ausente: {name}"

    window = Gui.getMainWindow()
    window.resize(1280, 800)
    process_events()

    # Barra em abas (Fresamento, Torneamento, Fio) com grupos e menus de estratégia.
    from fcam import ribbon as ribbon_mod

    toolbar = ribbon_mod.ribbon_toolbar()
    assert toolbar is not None, "Faixa Fcam não montada ao ativar a bancada"
    tasks_dock = window.findChild(QtWidgets.QDockWidget, "Tasks")
    if tasks_dock is not None:
        assert not tasks_dock.isVisible(), "painel Tasks nativo deve ficar oculto na bancada FCam"
    tabs = toolbar.findChild(QtWidgets.QTabWidget, "FcamRibbonTabs")
    assert tabs is not None and tabs.count() == 3, tabs.count() if tabs else None
    assert tabs.findChild(QtWidgets.QScrollArea, "RibbonScroll_Fresamento") is not None
    assert [tabs.tabText(i) for i in range(3)] == ["Fresamento", "Torneamento", "Fio (erosão)"]
    assert tabs.findChild(QtWidgets.QToolButton, "RibbonBtn_Fcam_Op_mill_face") is not None
    assert tabs.findChild(QtWidgets.QToolButton, "RibbonBtn_Fcam_Op_lathe_profile") is not None
    wire_btn = tabs.findChild(QtWidgets.QToolButton, "RibbonBtn_Fcam_Op_wire_contour")
    assert wire_btn is not None
    # No torno, as 6 estratégias do grupo Torneamento ficam visíveis como botões.
    turn_btns = [tabs.findChild(QtWidgets.QToolButton, f"RibbonBtn_Fcam_Op_{k}") for k in (
        "lathe_face", "lathe_profile", "lathe_bore", "lathe_groove", "lathe_partoff", "lathe_thread")]
    assert all(b is not None and b.isVisibleTo(tabs.widget(1)) for b in turn_btns), turn_btns
    assert tabs.findChild(QtWidgets.QToolButton, "RibbonMenu_Torneamento") is None
    # E8: ícones próprios presentes e faixa rolável em janela estreita/DPI alto
    # (1366x768 a 125% => ~1093x614 lógicos).
    for k in ("mill_adaptive", "mill_pocket_2d", "mill_face", "mill_contour_2d",
              "lathe_profile", "wire_contour"):
        b = tabs.findChild(QtWidgets.QToolButton, f"RibbonBtn_Fcam_Op_{k}")
        assert b is not None and not b.icon().isNull(), k
        assert b.iconSize().width() >= 40
    old_size = window.size()
    window.resize(1093, 614)
    process_events()
    for ti in range(3):
        tab_page = tabs.widget(ti)
        sc = tab_page.findChild(QtWidgets.QScrollArea) if tab_page is not None else None
        assert sc is not None, f"aba {ti} sem QScrollArea"
        content = sc.widget()
        assert content is not None
        if content.sizeHint().width() > sc.viewport().width():
            assert sc.horizontalScrollBar().maximum() > 0, f"aba {ti} deveria rolar horizontalmente"
    face_btn = tabs.findChild(QtWidgets.QToolButton, "RibbonBtn_Fcam_Op_mill_face")
    assert face_btn is not None and face_btn.width() >= 70 and face_btn.height() == 80
    assert toolbar.width() <= window.width() + 2, (toolbar.width(), window.width())
    window.resize(old_size)
    process_events()
    # Estratégias de fio ainda sem geração ficam desativadas com dica.
    if not ribbon_mod._command_available("Fcam_Op_wire_contour"):
        assert not wire_btn.isEnabled() and wire_btn.toolTip() == "em desenvolvimento"
    # Cada botão de estratégia chama o comando da estratégia certa.
    import fcam.commands as fcam_commands
    calls = []
    original_open = fcam_commands.open_operation_for_kind
    try:
        fcam_commands.open_operation_for_kind = lambda kind, **kw: calls.append(kind) or None
        for kind in ("mill_face", "lathe_profile", "lathe_bore"):
            Gui.runCommand(f"Fcam_Op_{kind}")
        assert calls == ["mill_face", "lathe_profile", "lathe_bore"], calls
    finally:
        fcam_commands.open_operation_for_kind = original_open
    # Menu FCam > Fresamento > 2D/3D/Furação; > Torneamento; > Fio.
    menu_found = None
    for act in window.menuBar().actions():
        if act.text().replace("&", "").strip() == "FCam" and act.menu() is not None:
            menu_found = act.menu()
            break
    assert menu_found is not None, [a.text() for a in window.menuBar().actions()]
    menu_labels = [a.text().replace("&", "").strip() for a in menu_found.actions() if a.menu() is not None]
    assert menu_labels[:3] == ["Fresamento", "Torneamento", "Fio"], menu_labels
    fres = next(a.menu() for a in menu_found.actions() if a.text().replace("&", "").strip() == "Fresamento")
    assert [a.text().replace("&", "").strip() for a in fres.actions() if a.menu() is not None] == ["2D", "3D", "Furação"]
    shots = os.environ.get("FCAM_RIBBON_SHOTS")
    if shots:
        os.makedirs(shots, exist_ok=True)
        for ti, name in enumerate(("fresamento", "torneamento", "fio")):
            assert ribbon_mod.ribbon_snapshot(os.path.join(shots, f"ribbon_{name}.png"), ti)

    Gui.runCommand("Fcam_NewJob")
    process_events()

    doc = FreeCAD.ActiveDocument
    assert doc is not None
    from fcam import document as camdoc

    job = camdoc.find_job(doc)
    assert job is not None and job.Label == "Trabalho CAM", job.Label if job else None
    # "Novo setup" e "Nova operação" abrem painéis modais; aqui a árvore é
    # criada pela mesma API de documento para testar a workbench sem bloquear.
    camdoc.add_setup(doc, job)
    from fcam.library import ToolCatalog
    from fcam.paths import STARTER_LIBRARY

    starter_tools = ToolCatalog(user_path=os.path.join(tempfile.gettempdir(), "fcam_gui_user.fctools")).all_tools()
    tool = camdoc.add_tool(doc, starter_tools[1], job)
    camdoc.add_operation(doc, "mill_contour_2d", job=job, tool=tool)
    process_events()
    setups = camdoc.job_setups(job)
    tools = camdoc.job_tools(job)
    ops = camdoc.job_operations(job)
    assert len(setups) == 1 and setups[0].Label == "Setup 1"
    assert len(tools) == 1 and len(ops) == 1 and ops[0].Kind == "mill_contour_2d"

    # Pasta Ferramentas dentro do Setup e visibilidade em cascata.
    tools_group = setups[0].ToolsGroup
    assert tools_group is not None and tools_group.Label == "Ferramentas"
    assert tools_group in job.Group and tool in tools_group.Group
    job_provider = job.ViewObject.Proxy
    children = job_provider.claimChildren()
    # Operações e pastas pertencem visualmente ao Setup; não aparecem soltas na raiz.
    assert setups[0] in children and ops[0] not in children and tools_group not in children
    setup_children = setups[0].ViewObject.Proxy.claimChildren()
    wcs_node = setups[0].WCSObject
    assert wcs_node is not None
    assert setup_children == [wcs_node, tools_group, ops[0]], setup_children
    assert tools_group.ViewObject.Proxy.claimChildren() == [tool]
    assert tools_group.ViewObject.Proxy.getIcon().endswith("fcam_tools_folder.svg")
    job.ViewObject.Visibility = False
    process_events()
    assert not job.ViewObject.Visibility
    assert not setups[0].ViewObject.Visibility and not tools_group.ViewObject.Visibility
    assert not tool.ViewObject.Visibility and not ops[0].ViewObject.Visibility
    job.ViewObject.Visibility = True
    process_events()
    assert setups[0].ViewObject.Visibility and tools_group.ViewObject.Visibility
    assert tool.ViewObject.Visibility and ops[0].ViewObject.Visibility

    # ViewProviders e ícones personalizados na árvore.
    for obj, expected_suffix in ((job, "fcam_job.svg"), (setups[0], "fcam_setup.svg"), (ops[0], "mill_contour.svg")):
        provider = obj.ViewObject.Proxy
        icon = provider.getIcon()
        assert icon.endswith(expected_suffix), f"{obj.Name}: {icon}"
        assert not obj.ViewObject.Icon.isNull(), f"ícone não carregou em {obj.Name}"

    # Duplo clique (setEdit) precisa abrir o editor do setup e o painel da operação.
    import fcam.operation_editor as operation_editor
    import fcam.setup_editor as setup_editor

    opened = []
    original_edit_setup = setup_editor.edit_setup
    original_edit_operation = operation_editor.edit_operation
    try:
        setup_editor.edit_setup = lambda obj: opened.append(("setup", obj.Label)) or True
        operation_editor.edit_operation = lambda obj: opened.append(("operation", obj.Label)) or True
        # FreeCAD 26.x usa doubleClicked(); versões anteriores usam setEdit().
        assert setups[0].ViewObject.Proxy.doubleClicked(setups[0].ViewObject) is True
        assert setups[0].ViewObject.Proxy.setEdit(setups[0].ViewObject, 0) is True
        assert ops[0].ViewObject.Proxy.doubleClicked(ops[0].ViewObject) is True
        assert ops[0].ViewObject.Proxy.setEdit(ops[0].ViewObject, 0) is True
        assert opened == [("setup", "Setup 1"), ("setup", "Setup 1"), ("operation", "Contorno 2D 1"), ("operation", "Contorno 2D 1")], opened
    finally:
        setup_editor.edit_setup = original_edit_setup
        operation_editor.edit_operation = original_edit_operation

    import fcam.tool_editor as tool_editor

    opened_tools = []
    original_edit_tool = tool_editor.edit_tool
    try:
        tool_editor.edit_tool = lambda obj: opened_tools.append(obj.Label) or True
        assert tool.ViewObject.Proxy.doubleClicked(tool.ViewObject) is True
        assert tool.ViewObject.Proxy.setEdit(tool.ViewObject, 0) is True
        assert opened_tools == [tool.Label, tool.Label], opened_tools
    finally:
        tool_editor.edit_tool = original_edit_tool

    # Menu de contexto da operação: editar, duplicar, regenerar e excluir.
    menu = QtWidgets.QMenu()
    assert ops[0].ViewObject.Proxy.setupContextMenu(ops[0].ViewObject, menu) is True
    assert "Rascunho" in ops[0].ViewObject.Proxy.getToolTip()
    menu_texts = [action.text() for action in menu.actions()]
    for expected in ("Editar operação", "Duplicar operação", "Regenerar trajetória", "Excluir operação"):
        assert expected in menu_texts, menu_texts
    # Menu de contexto do Trabalho CAM: pós-processar programa inteiro ou operações selecionadas.
    job_menu = QtWidgets.QMenu()
    assert job.ViewObject.Proxy.setupContextMenu(job.ViewObject, job_menu) is True
    job_menu_texts = [action.text() for action in job_menu.actions()]
    for expected in ("Pós-processar programa inteiro…", "Pós-processar operações selecionadas…"):
        assert expected in job_menu_texts, job_menu_texts

    # Popup de combo no tema real do FreeCAD: fundo escuro e itens legíveis.
    from fcam.setup_editor import SetupDialog
    from fcam.tool_manager import FcamComboDelegate

    b1 = doc.addObject("PartDesign::Body", "Body")
    p1 = doc.addObject("PartDesign::AdditiveBox", "Pad")
    b1.addObject(p1)
    p1.Length, p1.Width, p1.Height = 60.0, 40.0, 10.0
    b2 = doc.addObject("PartDesign::Body", "corpo2")
    p2 = doc.addObject("PartDesign::AdditiveBox", "Pad001")
    b2.addObject(p2)
    p2.Length, p2.Width, p2.Height = 30.0, 20.0, 10.0
    doc.recompute()
    setup_dialog = SetupDialog(doc, job, None, parent=window, freecad_gui=Gui)
    setup_dialog.show()
    process_events()
    combo_items = [setup_dialog.model_combo.itemText(i) for i in range(setup_dialog.model_combo.count())]
    assert combo_items == ["Nenhum", "Body", "corpo2"], combo_items
    assert isinstance(setup_dialog.model_combo.view().itemDelegate(), FcamComboDelegate)
    setup_dialog.model_combo.showPopup()
    process_events()
    popup = setup_dialog.model_combo.view().window()
    image = popup.grab().toImage()
    sample = image.pixelColor(image.width() - 12, image.height() - 8)
    assert sample.red() > 200 and sample.green() > 200 and sample.blue() > 200, (
        f"fundo do popup deveria ser claro, veio {sample.name()}"
    )
    # O texto dos itens não pode ter a mesma cor do fundo: há pixels escuros no popup.
    dark_pixels = 0
    for px in range(0, image.width()):
        for py in range(0, image.height()):
            color = image.pixelColor(px, py)
            if color.red() < 140 and color.green() < 150 and color.blue() < 180:
                dark_pixels += 1
    assert dark_pixels > 40, f"texto do popup sem contraste (pixels escuros={dark_pixels})"
    setup_dialog.model_combo.hidePopup()
    process_events()
    setup_dialog._dirty = False
    setup_dialog.reject()
    process_events()

    # Gerenciador de ferramentas aberto como janela não modal, no contexto da GUI.
    from fcam.library import ToolCatalog
    from fcam.tool_manager import ToolManagerDialog

    with tempfile.TemporaryDirectory() as tmp:
        catalog = ToolCatalog(user_path=Path(tmp) / "user.fctools")
        dialog = ToolManagerDialog(catalog, parent=window, freecad_gui=Gui)
        dialog.show()
        process_events()
        assert dialog.table.rowCount() == 19, dialog.table.rowCount()
        assert not dialog.insert_btn.isEnabled()
        dialog._set_checked_ids([dialog._current_id])
        process_events()
        assert dialog.insert_btn.isEnabled(), "Inserir no documento deveria estar habilitado com ferramenta marcada"
        shot = os.environ.get("FCAM_GUI_SHOT")
        if shot:
            dialog.grab().save(shot)
            process_events()
        dialog._dirty = False
        dialog.close()
        process_events()

    # Prévia nativa da trajetória (objetos Part::Feature temporários no viewport).
    from fcam import viewport as viewport_preview

    sample_moves = [
        {"type": "rapid", "x": 0.0, "y": 0.0, "z": 10.0},
        {"type": "cut", "x": 10.0, "y": 0.0, "z": 0.0},
        {"type": "cut", "x": 10.0, "y": 10.0, "z": 0.0},
        {"type": "retract", "x": 10.0, "y": 10.0, "z": 5.0},
    ]
    assert viewport_preview.show_toolpath(ops[0], sample_moves) is True
    assert viewport_preview.has_overlay(ops[0])
    entry = viewport_preview._OVERLAYS[(doc.Name, ops[0].Name)]
    preview_group = entry["group"]
    assert "Trajetória" in preview_group.Label and len(entry["objects"]) >= 2
    assert all(not o.Shape.isNull() and len(o.Shape.Edges) >= 1 for o in entry["objects"])
    # A pasta Trajetória pertence à operação (aninhada via claimChildren), não à
    # raiz do trabalho: não entra no Group do trabalho para não duplicar na árvore.
    assert ops[0].PreviewGroup == preview_group
    assert preview_group not in job.Group
    assert doc.getObject(preview_group.Name) is preview_group
    assert ops[0].ViewObject.Proxy.claimChildren() == [preview_group]
    assert preview_group not in job.ViewObject.Proxy.claimChildren()
    # O olho da operação controla a Trajetória sem precisar expandir a operação.
    assert bool(ops[0].ViewObject.Visibility) is True
    ops[0].ViewObject.Visibility = False
    assert bool(preview_group.ViewObject.Visibility) is False
    assert all(not bool(o.ViewObject.Visibility) for o in entry["objects"])
    ops[0].ViewObject.Visibility = True
    assert bool(preview_group.ViewObject.Visibility) is True
    assert all(bool(o.ViewObject.Visibility) for o in entry["objects"])
    # Em offscreen sem contexto GL, processar eventos com geometria visível no
    # viewport trava a renderização 3D; os eventos são processados após limpar.
    # Mostrar de novo (como ao reabrir/editar/salvar) substitui a prévia: nunca acumula pastas.
    first_group_name = preview_group.Name
    first_group = preview_group
    assert viewport_preview.show_toolpath(ops[0], sample_moves) is True
    preview_groups = [
        o for o in doc.Objects
        if str(getattr(o, "TypeId", "")) == "App::DocumentObjectGroup" and str(o.Label).startswith("Trajetória")
    ]
    assert len(preview_groups) == 1, [g.Label for g in preview_groups]
    # O grupo antigo foi removido (se o nome interno foi reutilizado, é outro objeto).
    stale_name = None
    try:
        stale_name = first_group.Name
    except Exception:
        stale_name = None
    if stale_name is not None:
        assert doc.getObject(first_group_name) is not first_group
    preview_parts = [
        o for o in doc.Objects
        if str(getattr(o, "TypeId", "")) == "Part::Feature" and str(o.Name).startswith("FcamPreviewPart")
    ]
    assert len(preview_parts) >= 1 and len(set(p.Name for p in preview_parts)) == len(preview_parts)
    assert ops[0].PreviewGroup == preview_groups[0]
    assert job.ViewObject.Proxy.claimChildren().count(preview_groups[0]) == 0
    preview_group = preview_groups[0]
    # Simula duplicatas órfãs antigas: a próxima geração deve limpar as sobras.
    orphan = doc.addObject("App::DocumentObjectGroup", "FcamOrphan")
    orphan.Label = "Trajetória (antiga)"
    job.addObject(orphan)
    orphan_name = orphan.Name
    old_preview_group = preview_group
    assert viewport_preview.show_toolpath(ops[0], sample_moves) is True
    assert doc.getObject(orphan_name) is None
    old_preview_deleted = False
    try:
        old_preview_group.Name
    except Exception:
        old_preview_deleted = True
    assert old_preview_deleted
    preview_groups = [
        o for o in doc.Objects
        if str(getattr(o, "TypeId", "")) == "App::DocumentObjectGroup" and str(o.Label).startswith("Trajetória")
    ]
    assert len(preview_groups) == 1, [g.Label for g in preview_groups]
    cleared_name = preview_groups[0].Name
    viewport_preview.clear_toolpath(ops[0])
    assert not viewport_preview.has_overlay(ops[0])
    assert ops[0].PreviewGroup is None
    assert ops[0].ViewObject.Proxy.claimChildren() == []
    assert doc.getObject(cleared_name) is None
    # A origem do WCS desloca a prévia para ficar junto do modelo no espaço global.
    offset_moves = [
        {"type": "cut", "x": 0.0, "y": 0.0, "z": 0.0},
        {"type": "cut", "x": 10.0, "y": 5.0, "z": -2.0},
    ]
    assert viewport_preview.show_toolpath(ops[0], offset_moves, origin=[100.0, 200.0, 300.0]) is True
    entry = viewport_preview._OVERLAYS[(doc.Name, ops[0].Name)]
    box = entry["objects"][0].Shape.BoundBox
    assert abs(box.XMin - 100.0) < 1e-6 and abs(box.XMax - 110.0) < 1e-6, (box.XMin, box.XMax)
    assert abs(box.YMin - 200.0) < 1e-6 and abs(box.YMax - 205.0) < 1e-6
    assert abs(box.ZMin - 298.0) < 1e-6 and abs(box.ZMax - 300.0) < 1e-6
    # Fronteira de usinagem desenhada com objeto e cor próprios no viewport.
    assert viewport_preview.show_toolpath(
        ops[0], offset_moves, origin=[100.0, 200.0, 300.0],
        boundaries=[[[0.0, 0.0], [10.0, 0.0], [10.0, 5.0], [0.0, 5.0]]], boundary_z=0.0,
    ) is True
    entry = viewport_preview._OVERLAYS[(doc.Name, ops[0].Name)]
    boundary_objs = [o for o in entry["objects"] if str(o.Label).startswith("Fronteira")]
    assert len(boundary_objs) == 1, [o.Label for o in entry["objects"]]
    bobj = boundary_objs[0]
    bbox = bobj.Shape.BoundBox
    assert abs(bbox.XMin - 100.0) < 1e-6 and abs(bbox.XMax - 110.0) < 1e-6
    assert abs(bbox.YMin - 200.0) < 1e-6 and abs(bbox.YMax - 205.0) < 1e-6
    assert abs(bbox.ZMin - 300.0) < 1e-6 and abs(bbox.ZMax - 300.0) < 1e-6
    bcolor = tuple(round(float(v), 3) for v in bobj.ViewObject.LineColor)[:3]
    assert bcolor == (0.85, 0.12, 0.62), bcolor
    viewport_preview.clear_toolpath(ops[0])

    # V1 — Verificar posição: barra de informação, navegação e limpeza sem tocar no documento.
    import json as _json
    from fcam.sim import verify as sim_verify

    ops[0].ToolpathJson = _json.dumps({
        "moves": [
            {"type": "rapid", "x": 0.0, "y": 0.0, "z": 10.0},
            {"type": "cut", "x": 10.0, "y": 0.0, "z": 0.0},
            {"type": "retract", "x": 10.0, "y": 0.0, "z": 10.0},
        ],
        "origin": [0.0, 0.0, 0.0],
    })
    ops[0].Status = "Gerada"
    objects_before = [o.Name for o in doc.Objects]
    verify_session = sim_verify.verify_position(ops[0], parent=window, ask_holder=False, install_events=True)
    assert verify_session.info_bar is not None
    # Em ambiente sem viewport 3D (offscreen sem GL pode não criar ActiveView),
    # o widget/clique não existem; com a vista gráfica presente, a projeção e o
    # clique têm de funcionar (evita esconder regressão real do código).
    has_graphics_view = False
    try:
        active_view = Gui.ActiveDocument.ActiveView if Gui.ActiveDocument is not None else None
        has_graphics_view = active_view is not None and active_view.graphicsView() is not None
    except Exception:
        has_graphics_view = False
    if has_graphics_view:
        assert verify_session._widget is not None and verify_session._event_installed, (
            "vista 3D disponível mas o widget/eventos do verificador não foram ligados"
        )
        mid = verify_session.project((5.0, 0.0, 5.0))
        assert mid is not None, "projeção do percurso deveria funcionar no viewport"
        assert 0 <= mid[0] <= verify_session._widget.width()
        assert 0 <= mid[1] <= verify_session._widget.height()
        assert verify_session.pick_at_screen(mid[0], mid[1])
        assert abs(verify_session.current_world[0] - 5.0) < 0.5 and abs(verify_session.current_world[2] - 5.0) < 0.5
    else:
        assert verify_session._widget is None and not verify_session._event_installed
    verify_session.set_point(2)
    txt = verify_session.info_text()
    for expected in (ops[0].Label, "Ponto 3/", "Corte", "X", "Y", "Z", "F", "S", "Sem colisão"):
        assert expected in txt, (expected, txt)
    verify_session.step(-1)
    assert "Ponto 2/" in verify_session.info_text(), verify_session.info_text()
    verify_session.close()
    assert [o.Name for o in doc.Objects] == objects_before, "Verificar posição não pode criar objetos no documento"
    assert verify_session.closed is True

    # V2/V3 — simulação 3D com painel + remoção de material (mapa de alturas).
    import Part as _Part
    sim_box = doc.addObject("Part::Feature", "SimBox")
    sim_box.Shape = _Part.makeBox(20.0, 20.0, 10.0)
    doc.recompute()
    ops[0].Setup.Model = sim_box
    from fcam.sim.playback import Simulation3DSession
    sim = Simulation3DSession(ops[0], parent=window, ask_holder=False, install_events=False, scope="selected")
    assert sim.material is not None and sim.material.kind == "heightmap"
    # Limitação técnica de rebaixos/undercuts fica documentada, não aparece no painel.
    assert "rebaixos" not in sim.panel.material_warning_label.text().lower()
    assert "undercut" not in sim.panel.material_warning_label.text().lower()
    assert sim.material.snapshots
    assert sim.panel is not None and sim.playback_bar is not None
    assert sim.panel.show_tool_check.isChecked() and sim.panel.stock_transparent_radio.isChecked()
    assert sim.playback_bar.slider.maximum() == len(sim.points) - 1
    # Mostrar/ocultar ferramenta/haste/suporte/peça/bruto e trajetória refletem na cena.
    sim.panel.show_shank_check.setChecked(False)
    sim.panel.show_holder_check.setChecked(False)
    sim.panel.show_tool_check.setChecked(False)
    sim.panel.show_part_check.setChecked(False)
    sim.panel.show_stock_check.setChecked(False)
    process_events()
    if sim.scene is not None and sim.scene.entry is not None:
        for key in ("tool_shank", "tool_holder", "tool_cut", "part", "stock"):
            if key in sim.scene.switches:
                assert sim.scene.switches[key].whichChild.getValue() == -1, (key, sim._stock_mode, sim._show_stock, sim.scene.switches[key].whichChild.getValue(), sim.material is None)
    sim.panel.show_tool_check.setChecked(True)
    sim.panel.show_stock_check.setChecked(True)
    sim.panel.stock_solid_radio.setChecked(True)
    sim.panel.stock_hidden_radio.setChecked(True)
    sim.panel.path_hidden_radio.setChecked(True)
    process_events()
    if sim.scene is not None and sim.scene.entry is not None:
        for key in ("stock_material", "path_cut"):
            if key in sim.scene.switches:
                assert sim.scene.switches[key].whichChild.getValue() == -1, (key, sim._stock_mode, sim._show_stock, sim.scene.switches[key].whichChild.getValue(), sim.material is None)
    sim.panel.path_all_radio.setChecked(True)
    sim.panel.path_current_radio.setChecked(True)
    sim.panel.show_rapids_check.setChecked(False)
    process_events()
    sim.panel.path_all_radio.setChecked(True)
    sim.panel.show_rapids_check.setChecked(True)
    sim.panel.show_stock_check.setChecked(True)
    sim.panel.stock_transparent_radio.setChecked(True)
    # V3: resolução ajustável e estados intermediários ao voltar/avançar.
    old_nx = sim.material.nx
    sim.panel.resolution_spin.setValue(2.0)
    process_events()
    assert sim.material.resolution == 2.0 and sim.material.nx < old_nx
    # E5: comparação com a peça (verde/azul/vermelho) e tolerância ajustável.
    sim.set_compare(True, 0.05)
    process_events()
    assert sim.panel.compare_check.isChecked()
    assert sim._compare_stats.get("total", 0) > 0
    assert sim.panel.compare_info_label.isVisible()
    info_txt = sim.panel.compare_info_label.text()
    assert "Verde" in info_txt and "azul" in info_txt and "vermelho" in info_txt, info_txt
    sim.panel.compare_tol_spin.setValue(0.5)
    process_events()
    assert abs(sim._compare_tolerance - 0.5) < 1e-9
    sim.panel.compare_check.setChecked(False)
    process_events()
    assert not sim._compare_enabled and not sim.panel.compare_info_label.isVisible()
    # Controles: início, anterior, próximo, fim, play/pausa, slider e velocidade.
    sim.goto_end()
    assert sim.current_index == len(sim.points) - 1
    sim.goto_start()
    assert sim.current_index == 0
    if sim.material is not None:
        sim.goto_end()
        sim.goto_start()
        assert sim.material.rewinds > 0
        assert sim.material.snapshots
    sim.playback_bar.next_btn.click()
    assert sim.current_index >= 1
    sim.playback_bar.prev_btn.click()
    sim.playback_bar.slider.setValue(min(len(sim.points) - 1, 2))
    assert sim.current_index >= 1
    sim.set_speed(8.0)
    assert sim.playback_bar.speed_value() == 12.0  # nível mais próximo de 8x
    sim.play()
    assert sim.playing
    sim.pause()
    assert not sim.playing
    # Alcance: outra operação do mesmo setup entra no percurso combinado.
    op2 = camdoc.add_operation(doc, "mill_face", job=job, setup=ops[0].Setup, tool=tool)
    op2.ToolpathJson = _json.dumps({
        "moves": [{"type": "rapid", "x": 0.0, "y": 0.0, "z": 8.0},
                  {"type": "cut", "x": 5.0, "y": 5.0, "z": 0.0}],
        "origin": [0.0, 0.0, 0.0],
    })
    op2.Status = "Gerada"
    sim.panel.scope_combo.setCurrentIndex(sim.panel.scope_combo.findData("setup"))
    process_events()
    assert len(sim.points) >= len(verify_session.points)
    # V4: lista de ocorrências no painel; clicar leva ao ponto.
    assert hasattr(sim.panel, "issues_list")
    sim._v4_issues = [{"point_index": 1, "move_index": 0, "kind": "shank",
                       "label": "Haste colide com a peça", "point": (0.0, 0.0, 0.0)}]
    sim.panel.issues_list.clear()
    sim.panel.issues_list.addItem("P1 · Haste colide com a peça")
    sim._on_issue_clicked(0)
    assert sim.current_index == 1, sim.current_index
    sim.scan_path_collisions()
    sim.close()
    assert sim.panel is None and sim.playback_bar is None
    assert sim.closed

    # E3: prévia ao vivo na vista real (grupo temporário) e limpeza ao cancelar.
    import time as _time
    import Part as _PartE3
    from fcam import models as _models_e3
    from fcam.operation_editor import OperationDialog as _OpDialogE3
    doc_e3 = FreeCAD.newDocument("FcamE3Gui")
    try:
        placa_e3 = doc_e3.addObject("Part::Feature", "PlacaE3")
        placa_e3.Shape = _PartE3.makeBox(60.0, 30.0, 10.0)
        doc_e3.recompute()
        job_e3 = camdoc.create_job(doc_e3)
        setup_e3 = camdoc.add_setup(doc_e3, job_e3, model=placa_e3, stock=(64.0, 34.0, 12.0))
        setup_e3.StockMode = "RelativeBox"
        setup_e3.StockTopOffset = 1.0
        setup_e3.StockSideOffset = 2.0
        setup_e3.StockBottomOffset = 1.0
        td_e3 = _models_e3.empty_tool("flat_end_mill")
        td_e3.update({"name": "EM D10 E3", "number": 1, "diameter": 10.0, "flute_length": 30.0,
                      "overall_length": 80.0, "shank_diameter": 10.0})
        camdoc.add_tool(doc_e3, td_e3, job_e3, setup=setup_e3)
        before_e3 = [o.Name for o in doc_e3.Objects]
        dlg_e3 = _OpDialogE3(doc_e3, job_e3, None, initial_kind="mill_face", family="milling", freecad_gui=Gui)
        dlg_e3.show()
        dlg_e3.stepover_spin.setValue(4.0)
        deadline = _time.monotonic() + 1.2
        while _time.monotonic() < deadline:
            QtWidgets.QApplication.processEvents()
            _time.sleep(0.01)
        assert dlg_e3._live_preview_result and dlg_e3._live_preview_result.get("ok")
        created_e3 = [o.Name for o in doc_e3.Objects if o.Name not in before_e3]
        assert created_e3, "prévia ao vivo deveria criar o grupo Trajetória temporário"
        dlg_e3.reject()
        deadline = _time.monotonic() + 0.3
        while _time.monotonic() < deadline:
            QtWidgets.QApplication.processEvents()
            _time.sleep(0.01)
        assert [o.Name for o in doc_e3.Objects] == before_e3, [o.Name for o in doc_e3.Objects]
    finally:
        if doc_e3.Name in FreeCAD.listDocuments():
            FreeCAD.closeDocument(doc_e3.Name)
    process_events()

    # Trocar de bancada esconde a faixa; voltar para Fcam mostra de novo.
    if "PartWorkbench" in workbenches:
        Gui.activateWorkbench("PartWorkbench")
        process_events()
        assert ribbon_mod.ribbon_toolbar() is None, "Faixa Fcam deveria sumir ao sair da bancada"
        Gui.activateWorkbench("FcamWorkbench")
        process_events()
        assert ribbon_mod.ribbon_toolbar() is not None, "Faixa Fcam deveria reaparecer ao ativar"
    if os.environ.get("FCAM_GUI_SHOT"):
        window.grab().save(os.environ["FCAM_GUI_SHOT"].replace(".png", "_main.png"))
    os.write(2, b"GUI SMOKE OK\n")
except Exception:
    os.write(2, traceback.format_exc().encode("utf-8", "replace"))
    STATUS = 1
finally:
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    finally:
        os._exit(STATUS)
