import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import FreeCAD as App  # noqa: E402

from fcam import document as camdoc  # noqa: E402
from fcam import models  # noqa: E402
from fcam.library import ToolCatalog  # noqa: E402


class DocumentTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.doc = App.newDocument("FcamTest")
        self.catalog = ToolCatalog(user_path=Path(self.tmp.name) / "user.fctools")

    def tearDown(self):
        if self.doc is not None and self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)
        self.tmp.cleanup()

    def _catalog_tool(self, index=1):
        return self.catalog.all_tools()[index]

    def test_create_full_tree(self):
        job = camdoc.create_job(self.doc)
        self.assertEqual(job.Label, "Trabalho CAM")
        self.assertFalse(hasattr(job, "Post"))
        setup = camdoc.add_setup(self.doc, job, stock=(80, 60, 15), wcs_name="G55", wcs_origin=(1, 2, 3))
        self.assertEqual(setup.Label, "Setup 1")
        self.assertEqual(job.ActiveSetup, setup)
        self.assertAlmostEqual(float(setup.StockLength), 80.0)
        self.assertAlmostEqual(float(setup.StockHeight), 15.0)
        self.assertEqual(setup.WCSName, "G55")
        self.assertAlmostEqual(setup.WCSOrigin.z, 3.0)

        tool_data = self._catalog_tool(1)  # EM-1000-4F, T02
        tool = camdoc.add_tool(self.doc, tool_data, job)
        self.assertEqual(tool.Label, tool_data["name"])
        self.assertEqual(tool.Number, 2)
        self.assertEqual(tool.ToolName, "EM-1000-4F")
        self.assertAlmostEqual(tool.Diameter, 10.0)
        embedded = tool.Proxy.get_tool_data(tool)
        self.assertEqual(embedded["cutting_data"], tool_data["cutting_data"])
        self.assertEqual(embedded["holder"], tool_data["holder"])

        op = camdoc.add_operation(self.doc, "mill_contour_2d", job=job, tool=tool)
        self.assertEqual(op.Label, "Contorno 2D 1")
        self.assertEqual(op.Kind, "mill_contour_2d")
        self.assertEqual(op.Tool, tool)
        self.assertEqual(op.Setup, setup)
        self.assertEqual(op.Status, "Rascunho")

        summary = camdoc.job_summary(job)
        self.assertEqual(summary["setups"], ["Setup 1"])
        self.assertEqual(summary["tools"], ["T02 EM-1000-4F"])
        self.assertEqual(summary["operations"][0]["tool"], "EM-1000-4F")
        self.assertEqual(summary["operations"][0]["setup"], "Setup 1")
        self.assertEqual(len(camdoc.job_setups(job)), 1)
        self.assertEqual(len(camdoc.job_tools(job)), 1)
        self.assertEqual(len(camdoc.job_operations(job)), 1)

    def test_numbered_labels_are_unique(self):
        job = camdoc.create_job(self.doc)
        s1 = camdoc.add_setup(self.doc, job)
        s2 = camdoc.add_setup(self.doc, job)
        self.assertEqual([s1.Label, s2.Label], ["Setup 1", "Setup 2"])
        tool_data = self._catalog_tool(1)
        t1 = camdoc.add_tool(self.doc, tool_data, job)
        t2 = camdoc.add_tool(self.doc, tool_data, job)
        self.assertEqual([t1.Label, t2.Label], ["EM-1000-4F", "EM-1000-4F (2)"])
        o1 = camdoc.add_operation(self.doc, "mill_contour_2d", job=job, tool=t1)
        o2 = camdoc.add_operation(self.doc, "mill_drill", job=job, tool=t2)
        self.assertEqual([o1.Label, o2.Label], ["Contorno 2D 1", "Furação 1"])

    def test_ensure_job_and_default_setup(self):
        job = camdoc.ensure_job(self.doc)
        self.assertEqual(camdoc.ensure_job(self.doc), job)
        op = camdoc.add_operation(self.doc, "mill_contour_2d", job=job)
        self.assertIsNone(op.Tool)
        self.assertIsNotNone(op.Setup)
        self.assertEqual(op.Setup.Label, "Setup 1")
        self.assertEqual(job.ActiveSetup, op.Setup)

    def test_invalid_inputs_rejected_before_creating_objects(self):
        job = camdoc.create_job(self.doc)
        before = len(self.doc.Objects)
        bad_tool = self._catalog_tool(0)
        bad_tool["corner_radius"] = 999.0
        with self.assertRaises(models.ToolValidationError):
            camdoc.add_tool(self.doc, bad_tool, job)
        with self.assertRaises(ValueError):
            camdoc.add_operation(self.doc, "nao_existe", job=job)
        self.assertEqual(len(self.doc.Objects), before)

    def test_operation_parameters_and_stale_status(self):
        job = camdoc.create_job(self.doc)
        op = camdoc.add_operation(self.doc, "mill_pocket_2d", job=job)
        op.Proxy.set_parameters(op, {"stepdown": 2.0, "stepover": 5.0})
        self.assertEqual(op.Proxy.get_parameters(op), {"stepdown": 2.0, "stepover": 5.0})
        op.Status = "Gerada"
        op.Proxy.set_geometry(op, {"profile": ["Edge1"]})
        self.assertEqual(op.Status, "Desatualizada")
        self.assertEqual(op.Proxy.get_geometry(op), {"profile": ["Edge1"]})
        op.Status = "Gerada"
        op.Proxy.set_parameters(op, {"stepdown": 1.0})
        self.assertEqual(op.Status, "Desatualizada")

    def test_e4_move_operation_to_setup_recalculates_and_warns(self):
        job = camdoc.create_job(self.doc)
        box = self.doc.addObject("Part::Feature", "PlacaE4")
        import Part

        box.Shape = Part.makeBox(40.0, 30.0, 10.0)
        self.doc.recompute()
        s1 = camdoc.add_setup(self.doc, job, model=box, stock=(44.0, 34.0, 12.0),
                              wcs_origin=(0.0, 0.0, 0.0))
        s1.StockMode = "RelativeBox"
        s1.StockTopOffset = 1.0
        s1.StockSideOffset = 2.0
        s1.StockBottomOffset = 1.0
        s2 = camdoc.add_setup(self.doc, job, model=box, stock=(44.0, 34.0, 12.0),
                              wcs_origin=(5.0, 0.0, 0.0))
        s2.StockMode = "RelativeBox"
        s2.StockTopOffset = 1.0
        s2.StockSideOffset = 2.0
        s2.StockBottomOffset = 1.0
        s_turn = camdoc.add_setup(self.doc, job, operation_type="Turning")
        td = models.empty_tool("flat_end_mill")
        td.update({"name": "EM D6 E4", "number": 1, "diameter": 6.0, "flute_length": 30.0,
                   "overall_length": 80.0, "shank_diameter": 6.0})
        tool = camdoc.add_tool(self.doc, td, job, setup=s1)
        op = camdoc.add_operation(self.doc, "mill_face", job=job, setup=s1, tool=tool)
        op.Proxy.set_geometry(op, {"boundary_mode": "stock", "tool_position": "inside",
                                   "direction": "climb"})
        res0 = camdoc.regenerate_operation(op)
        self.assertTrue(res0["ok"], res0.get("error"))
        origin0 = float(res0.get("origin", [0, 0, 0])[0])
        # Setup incompatível (torno) é recusado e a operação continua no original.
        bad = camdoc.move_operation_to_setup(op, s_turn)
        self.assertFalse(bad["ok"])
        self.assertIn("compatível", bad["error"].lower())
        self.assertIs(op.Setup, s1)
        self.assertEqual(op.Status, "Gerada")
        # Move para o Setup 2: recalcula no WCS novo (origem X = 5).
        moved = camdoc.move_operation_to_setup(op, s2)
        self.assertTrue(moved["ok"], moved.get("error"))
        self.assertIs(op.Setup, s2)
        data = op.Proxy.get_parameters(op)
        from fcam.toolpath import operation_toolpath

        tp = operation_toolpath(op)
        self.assertAlmostEqual(float(tp.get("origin", [0, 0, 0])[0]) - origin0, 5.0, places=3)
        self.assertEqual(op.Status, "Gerada")
        # Setup compatível sem modelo: move, mas avisa que não foi possível recalcular.
        s3 = camdoc.add_setup(self.doc, job, stock=(44.0, 34.0, 12.0))
        s3.StockMode = "FixedBox"
        fail = camdoc.move_operation_to_setup(op, s3)
        self.assertFalse(fail["ok"])
        self.assertTrue(fail["error"])
        self.assertIs(op.Setup, s3)
        self.assertEqual(op.Status, "Erro")

    def test_save_and_reopen_keeps_proxies_and_data(self):
        job = camdoc.create_job(self.doc)
        camdoc.add_setup(self.doc, job, stock=(80, 60, 15))
        tool_data = self._catalog_tool(1)
        tool = camdoc.add_tool(self.doc, tool_data, job)
        camdoc.add_operation(self.doc, "mill_contour_2d", job=job, tool=tool, parameters={"stepdown": 1.5})
        self.doc.recompute()
        path = str(Path(self.tmp.name) / "cam.FCStd")
        self.doc.saveAs(path)
        App.closeDocument(self.doc.Name)
        self.doc = App.openDocument(path)

        job2 = camdoc.find_job(self.doc)
        self.assertIsNotNone(job2)
        self.assertEqual(job2.Label, "Trabalho CAM")
        self.assertFalse(hasattr(job2, "Post"))
        setups = camdoc.job_setups(job2)
        tools = camdoc.job_tools(job2)
        ops = camdoc.job_operations(job2)
        self.assertEqual(len(setups), 1)
        self.assertEqual(len(tools), 1)
        self.assertEqual(len(ops), 1)
        self.assertEqual(setups[0].StockLength, 80.0)
        self.assertEqual(tools[0].ToolName, "EM-1000-4F")
        self.assertEqual(tools[0].Proxy.get_tool_data(tools[0])["holder"]["name"], "BT30 ER32")
        self.assertEqual(ops[0].Proxy.get_parameters(ops[0]), {"stepdown": 1.5})
        self.assertEqual(ops[0].Tool, tools[0])
        self.assertEqual(ops[0].Setup, setups[0])
        self.assertEqual(job2.ActiveSetup, setups[0])

        # Os proxies restaurados continuam funcionais.
        setup2 = camdoc.add_setup(self.doc, job2)
        op2 = camdoc.add_operation(self.doc, "mill_drill", job=job2, tool=tools[0])
        self.assertIsNotNone(setup2)
        self.assertIsNotNone(op2)
        self.assertGreaterEqual(len(camdoc.job_setups(job2)), 2)

    def test_tools_live_in_setup_tools_folder(self):
        job = camdoc.create_job(self.doc)
        s1 = camdoc.add_setup(self.doc, job)
        s2 = camdoc.add_setup(self.doc, job)
        t1 = camdoc.add_tool(self.doc, self._catalog_tool(1), job, setup=s1)
        t2 = camdoc.add_tool(self.doc, self._catalog_tool(2), job, setup=s2)
        g1 = s1.ToolsGroup
        g2 = s2.ToolsGroup
        self.assertIsNotNone(g1)
        self.assertIsNotNone(g2)
        self.assertEqual(g1.Label, "Ferramentas")
        self.assertEqual(g2.Label, "Ferramentas (2)")
        self.assertIsNot(g1, g2)
        self.assertIn(t1, g1.Group)
        self.assertIn(t2, g2.Group)
        # As ferramentas não ficam soltas na raiz do trabalho; as pastas ficam
        # estruturalmente no grupo do trabalho e são exibidas sob cada setup.
        self.assertNotIn(t1, job.Group)
        self.assertNotIn(t2, job.Group)
        self.assertIn(g1, job.Group)
        self.assertIn(g2, job.Group)
        self.assertEqual(set(camdoc.job_tools(job)), {t1, t2})
        self.assertEqual(len(camdoc.job_operations(job)), 0)

        # Sem setup explícito, usa o setup ativo (s2).
        t3 = camdoc.add_tool(self.doc, self._catalog_tool(3), job)
        self.assertIn(t3, g2.Group)

        # Persistência: pasta e vínculos continuam depois de salvar e reabrir.
        path = str(Path(self.tmp.name) / "tools_folder.FCStd")
        self.doc.recompute()
        self.doc.saveAs(path)
        App.closeDocument(self.doc.Name)
        self.doc = App.openDocument(path)
        job2 = camdoc.find_job(self.doc)
        setups2 = camdoc.job_setups(job2)
        self.assertEqual(len(setups2), 2)
        for setup in setups2:
            self.assertIsNotNone(setup.ToolsGroup)
            self.assertTrue(setup.ToolsGroup.Label.startswith("Ferramentas"))
            self.assertEqual(setup.ToolsGroup in job2.Group, True)
        self.assertEqual({t.ToolName for t in camdoc.job_tools(job2)}, {"EM-1000-4F", "EM-0800-3F-ALU", "EM-0600-4F"})
        # Garante que a pasta foi restaurada com o proxy correto.
        for setup in setups2:
            self.assertIsInstance(setup.ToolsGroup.Proxy, camdoc.FcamToolsGroup)

    def test_add_tool_without_setup_creates_default_setup_folder(self):
        job = camdoc.create_job(self.doc)
        tool = camdoc.add_tool(self.doc, self._catalog_tool(1), job)
        setups = camdoc.job_setups(job)
        self.assertEqual(len(setups), 1)
        self.assertIsNotNone(setups[0].ToolsGroup)
        self.assertIn(tool, setups[0].ToolsGroup.Group)
        self.assertEqual(camdoc.job_tools(job), [tool])

    def test_multiple_jobs_use_last_as_active(self):
        j1 = camdoc.create_job(self.doc)
        j2 = camdoc.create_job(self.doc)
        self.assertNotEqual(j1.Label, j2.Label)
        self.assertEqual(camdoc.find_job(self.doc), j2)
        camdoc.add_setup(self.doc, j1)
        self.assertIsNone(j2.ActiveSetup)

    def test_view_provider_icons_safe_before_attach_or_restore(self):
        # Durante a restauração do .FCStd o FreeCAD pode consultar getIcon()
        # antes de __init__/attach; nunca pode levantar AttributeError.
        for cls, expected in (
            (camdoc.FcamJobViewProvider, "fcam_job.svg"),
            (camdoc.FcamSetupViewProvider, "fcam_setup.svg"),
            (camdoc.FcamToolViewProvider, "fcam_tool.svg"),
            (camdoc.FcamToolsGroupViewProvider, "fcam_tools_folder.svg"),
            (camdoc.FcamOperationViewProvider, "fcam_operation.svg"),
        ):
            inst = cls.__new__(cls)
            got = os.path.basename(inst.getIcon())
            self.assertEqual(os.path.splitext(got)[0], expected[:-4], (cls.__name__, inst.getIcon()))
        op = camdoc.FcamOperationViewProvider.__new__(camdoc.FcamOperationViewProvider)
        op.Object = None
        self.assertEqual(os.path.splitext(os.path.basename(op.getIcon()))[0], "fcam_operation")


if __name__ == "__main__":
    unittest.main()
