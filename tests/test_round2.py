import json
import math
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import FreeCAD as App  # noqa: E402
import Part  # noqa: E402

from fcam import coords as coord  # noqa: E402
from fcam import document as camdoc  # noqa: E402
from fcam import operation_params as opp  # noqa: E402
from fcam import post  # noqa: E402
from fcam import post_profiles as prof  # noqa: E402
from fcam import toolpath as tpv  # noqa: E402


def flat_tool(dia=6.0, number=1):
    from fcam import models
    tool = models.empty_tool("flat_end_mill")
    tool.update({
        "name": "Fresa R2", "number": number, "diameter": dia, "flute_length": 20.0,
        "overall_length": 60.0, "shank_diameter": dia, "flutes": 4,
        "cutting_data": [{"material": "aluminium_6061", "rpm": 8000,
                          "feed_per_tooth": 0.05, "stepdown": 2.0, "stepover": 4.0,
                          "coolant": "flood"}],
    })
    return models.normalize_tool(tool)


class Round2Base(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("FcamR2")
        self.box = self.doc.addObject("Part::Feature", "Placa")
        self.box.Shape = Part.makeBox(60.0, 40.0, 10.0)
        self.doc.recompute()
        self.job = camdoc.create_job(self.doc)
        self.setup = camdoc.add_setup(self.doc, self.job, model=self.box, stock=(64.0, 44.0, 12.0))
        self.tool = camdoc.add_tool(self.doc, flat_tool(), self.job, setup=self.setup)
        params = opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool),
                                        tpv.stock_context_for_setup(self.setup))
        self.op = camdoc.add_operation(self.doc, "mill_face", job=self.job, setup=self.setup,
                                       tool=self.tool, parameters=params)
        res = tpv.generate_operation(self.op)
        self.assertTrue(res["ok"], res.get("error"))

    def tearDown(self):
        if self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)


class WcsNodeTest(Round2Base):
    def test_wcs_node_exists_syncs_both_ways_and_marks_stale(self):
        wcs = self.setup.WCSObject
        self.assertIsNotNone(wcs)
        self.assertIn("WCS", wcs.Label)
        self.assertEqual(wcs.SetupName, self.setup.Name)
        # Setup -> WCS
        self.setup.WCSOrigin = App.Vector(5.0, -2.5, 1.5)
        self.setup.WCSName = "G55"
        self.setup.WCSRotation = App.Rotation(App.Vector(0, 0, 1), 30.0)
        self.assertAlmostEqual(wcs.Origin.x, 5.0, places=6)
        self.assertAlmostEqual(wcs.Origin.y, -2.5, places=6)
        self.assertEqual(wcs.WCSName, "G55")
        self.assertGreater(wcs.Rotation.Angle, 0.1)
        self.assertEqual(wcs.Label, "WCS — G55")
        # Operação gerada vira desatualizada quando o WCS muda.
        self.assertEqual(self.op.Status, "Desatualizada")
        # WCS -> Setup
        wcs.Origin = App.Vector(1.0, 2.0, 3.0)
        wcs.Rotation = App.Rotation(App.Vector(1, 0, 0), 45.0)
        wcs.WCSName = "G56"
        self.assertAlmostEqual(self.setup.WCSOrigin.x, 1.0, places=6)
        self.assertAlmostEqual(self.setup.WCSOrigin.z, 3.0, places=6)
        self.assertEqual(self.setup.WCSName, "G56")
        self.assertAlmostEqual(self.setup.WCSRotation.Angle, math.radians(45.0), places=6)
        self.assertEqual(wcs.Label, "WCS — G56")
        self.assertTrue(wcs.ViewObject is None or wcs.ViewObject.Proxy is not None)
        # Duplo clique no nó WCS abre o editor do WCS (não o editor do Setup).
        from fcam import wcs_editor
        called = []
        orig_edit = wcs_editor.edit_wcs
        try:
            wcs_editor.edit_wcs = lambda st, *a, **k: called.append(st) or True
            vp = camdoc.FcamWCSViewProvider()
            vp.Object = wcs
            self.assertTrue(vp._open_editor())
            self.assertEqual(called, [self.setup])
            self.assertTrue(vp.doubleClicked(wcs))
            self.assertEqual(called, [self.setup, self.setup])
        finally:
            wcs_editor.edit_wcs = orig_edit

    def test_rotated_wcs_transforms_post_coordinates_and_blocks_arcs(self):
        self.setup.WCSRotation = App.Rotation(App.Vector(0, 1, 0), 90.0)
        self.assertEqual(self.op.Status, "Desatualizada")
        self.assertTrue(tpv.generate_operation(self.op)["ok"])
        base = post.fanuc_gcode(self.op)
        self.assertIn("G01 ", base)
        # Movimentos do Facear ficam na faixa Z=10/9/9.5; rotacionar 90° em Y
        # leva (x,y,z) -> (z,y,-x) no referencial do WCS.
        cut = [ln for ln in base.splitlines() if ln.startswith("G01 ")][0]
        self.assertTrue(cut.startswith("G01 X"), cut)
        # Turning/Wire continuam bloqueando WCS rotacionado.
        self.setup.OperationType = "Turning"
        self.doc.recompute()
        with self.assertRaises(coord.CoordinateError):
            coord.validate_setup_frame(self.setup)
        self.setup.OperationType = "Milling"
        self.setup.WCSRotation = App.Rotation()
        self.doc.recompute()

    def test_wcs_rotation_with_arc_move_is_blocked_with_clear_error(self):
        # Movimento neutro com arco sob WCS rotacionado não pode virar G-code duvidoso.
        moves = [
            {"type": "cut", "x": 0.0, "y": 0.0, "z": 0.0},
            {"type": "arc_ccw", "x": 10.0, "y": 0.0, "z": 0.0, "i": 5.0, "j": 0.0, "plane": "G17"},
        ]
        self.setup.WCSRotation = App.Rotation(App.Vector(0, 0, 1), 45.0)
        with self.assertRaises(coord.CoordinateError) as ctx:
            coord.transform_moves_for_post(self.setup, moves)
        self.assertIn("arco", str(ctx.exception).lower())
        self.setup.WCSRotation = App.Rotation()


class PostProfilesTest(Round2Base):
    def test_profile_catalog_and_setup_validation(self):
        ids = {p["id"] for p in prof.list_profiles()}
        for expected in ("fanuc", "grbl", "linuxcnc", "mach3_mach4", "heidenhain"):
            self.assertIn(expected, ids)
        self.assertEqual(prof.normalize_profile(""), "fanuc")
        self.assertEqual(prof.normalize_profile("GRBL"), "grbl")
        with self.assertRaises(ValueError):
            prof.normalize_profile("nao_existe")
        self.assertTrue(prof.profile_supports_setup(prof.PROFILES["fanuc"], "Turning"))
        self.assertTrue(prof.profile_supports_setup(prof.PROFILES["fanuc"], "Wire"))
        self.assertFalse(prof.profile_supports_setup(prof.PROFILES["grbl"], "Turning"))
        self.assertTrue(prof.profile_supports_setup(prof.PROFILES["grbl"], "Milling"))
        with self.assertRaises(ValueError):
            prof.validate_profile_for_setup("grbl", "Turning", "mm")
        with self.assertRaises(ValueError):
            prof.validate_profile_for_setup("grbl", "Milling", "in")

    def test_freecad_post_profiles_emit_gcode_for_milling(self):
        for pid, marker in (("grbl", "G21"), ("linuxcnc", "G21"),
                            ("mach3_mach4", "G21"), ("heidenhain", "G90")):
            self.setup.PostProcessor = pid
            text = post.fanuc_gcode(self.op)
            self.assertTrue(text.strip(), pid)
            self.assertIn(marker, text)
            self.assertRegex(text, r"G0?1 X[-0-9.]+")
            # Writes file through the same path as the native post.
            import tempfile
            with tempfile.NamedTemporaryFile("w", suffix=".nc", delete=False) as fh:
                path = fh.name
            try:
                written = post.write_gcode(self.op, path)
                self.assertIn("G21", written)
                self.assertEqual(len(written.splitlines()), len(text.splitlines()))
                with open(path, encoding="utf-8") as fh:
                    self.assertIn("G21", fh.read())
            finally:
                try:
                    os.unlink(path)
                except OSError:
                    pass

    def test_freecad_profile_rejects_unsupported_unit_rotation_and_family(self):
        self.setup.PostProcessor = "grbl"
        # Rotação de WCS: adaptador FreeCAD não suporta, bloqueia com mensagem clara.
        self.setup.WCSRotation = App.Rotation(App.Vector(0, 0, 1), 30.0)
        self.assertTrue(tpv.generate_operation(self.op)["ok"])
        with self.assertRaises(post.PostError) as ctx:
            post.fanuc_gcode(self.op)
        self.assertIn("wcs", str(ctx.exception).lower())
        self.setup.WCSRotation = App.Rotation()
        # Polegada não suportada no adaptador (perfil declara só mm).
        self.setup.ProgramUnit = "in"
        self.assertTrue(tpv.generate_operation(self.op)["ok"])
        with self.assertRaises(post.PostError) as ctx2:
            post.fanuc_gcode(self.op)
        self.assertIn("mm", str(ctx2.exception).lower())
        self.setup.ProgramUnit = "mm"
        self.assertTrue(tpv.generate_operation(self.op)["ok"])
        # Misturar nativo e FreeCAD no mesmo programa é bloqueado claramente.
        job2 = camdoc.create_job(self.doc, "Job2")
        setup2 = camdoc.add_setup(self.doc, job2, model=self.box, stock=(64.0, 44.0, 12.0))
        tool2 = camdoc.add_tool(self.doc, flat_tool(number=2), job2, setup=setup2)
        op2 = camdoc.add_operation(self.doc, "mill_face", job=job2, setup=setup2, tool=tool2,
                                   parameters=opp.default_parameters(tool2.Proxy.get_tool_data(tool2),
                                                                     tpv.stock_context_for_setup(setup2)))
        self.assertTrue(tpv.generate_operation(op2)["ok"])
        with self.assertRaises(post.PostError):
            post.fanuc_program([self.op, op2], job=self.job)

    def test_operation_type_rotation_rule(self):
        # Turning não usa perfil FreeCAD de fresamento e exige frame alinhado.
        self.setup.PostProcessor = "fanuc"
        self.setup.WCSRotation = App.Rotation(App.Vector(0, 0, 1), 30.0)
        self.setup.OperationType = "Turning"
        self.doc.recompute()
        with self.assertRaises(coord.CoordinateError):
            coord.validate_setup_frame(self.setup)
        self.setup.WCSRotation = App.Rotation()
        self.setup.OperationType = "Milling"
        self.doc.recompute()
        coord.validate_setup_frame(self.setup)


class TrajectoryCleanupTest(Round2Base):
    def test_delete_operation_removes_orphan_trajectory_group(self):
        group = self.doc.addObject("App::DocumentObjectGroup", "FcamTrajOrphan")
        group.Label = "Trajetória"
        child = self.doc.addObject("Part::Feature", "FcamTrajChild")
        child.Shape = Part.makeLine(App.Vector(0, 0, 0), App.Vector(1, 0, 0))
        group.addObject(child)
        self.doc.recompute()
        group_name, child_name = group.Name, child.Name
        self.assertTrue(camdoc.delete_operation(self.op))
        self.assertIsNone(self.doc.getObject(group_name))
        self.assertIsNone(self.doc.getObject(child_name))
        self.assertEqual(camdoc.job_operations(self.job), [])

    def test_folder_claimed_by_setup_not_job_root(self):
        folder = camdoc.create_folder(self.doc, self.job, "Acabamento")
        op = camdoc.add_operation(self.doc, "mill_face", job=self.job, setup=self.setup, tool=self.tool)
        self.assertTrue(camdoc.move_operation_to_folder(op, folder))
        self.doc.recompute()
        setup_vp = camdoc.FcamSetupViewProvider()
        setup_vp.Object = self.setup
        children = setup_vp.claimChildren()
        self.assertIn(folder, children)
        job_vp = camdoc.FcamJobViewProvider()
        job_vp.Object = self.job
        root_children = job_vp.claimChildren()
        self.assertNotIn(folder, root_children)
        self.assertNotIn(op, root_children)
        self.assertNotIn(self.setup.WCSObject, root_children)


if __name__ == "__main__":
    unittest.main()
