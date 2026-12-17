import os
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import FreeCAD as App  # noqa: E402
import Part  # noqa: E402

from fcam import document as camdoc  # noqa: E402
from fcam import models  # noqa: E402
from fcam import operation_params as opp  # noqa: E402
from fcam import post  # noqa: E402
from fcam import toolpath as tpv  # noqa: E402
from fcam.post_dialog import apply_post_options, post_options_from_setup  # noqa: E402


def flat_tool(dia=10.0, number=1):
    tool = models.empty_tool("flat_end_mill")
    tool.update({
        "name": "EM Teste", "number": number, "diameter": dia, "flute_length": 30.0,
        "overall_length": 80.0, "shank_diameter": dia, "flutes": 2,
        "cutting_data": [{"material": "aluminium_6061", "rpm": 6000,
                          "feed_per_tooth": 0.05, "stepdown": 2.0, "stepover": 4.0,
                          "coolant": "flood"}],
    })
    return models.normalize_tool(tool)


class P1Stage1Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.doc = App.newDocument("FcamP1S1")
        self.box = self.doc.addObject("Part::Feature", "Bloco")
        self.box.Shape = Part.makeBox(60.0, 40.0, 10.0)
        self.doc.recompute()
        self.job = camdoc.create_job(self.doc)
        self.setup = camdoc.add_setup(self.doc, self.job, model=self.box, stock=(64.0, 44.0, 12.0))
        self.setup.StockMode = "RelativeBox"
        self.setup.StockSideOffset = 2.0
        self.setup.StockTopOffset = 1.0
        self.setup.StockBottomOffset = 1.0
        self.tool = camdoc.add_tool(self.doc, flat_tool(), self.job, setup=self.setup)
        refs = []
        for i, edge in enumerate(self.box.Shape.Edges):
            zs = [v.Point.z for v in edge.Vertexes]
            if zs and all(abs(z - 10.0) < 1e-6 for z in zs):
                refs.append(["Bloco", f"Edge{i + 1}"])
        params = opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool),
                                        tpv.stock_context_for_setup(self.setup))
        self.op = camdoc.add_operation(self.doc, "mill_contour_2d", job=self.job, setup=self.setup,
                                       tool=self.tool, parameters=params, label="Contorno P1")
        self.op.Proxy.set_geometry(self.op, {"contour": {"refs": refs}})
        res = tpv.generate_operation(self.op)
        self.assertTrue(res["ok"], res.get("error"))

    def tearDown(self):
        if self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)
        self.tmp.cleanup()

    def test_post_dialog_options_change_gcode(self):
        base = post.fanuc_gcode(self.op)
        self.assertIn("G21", base)
        self.assertIn("G54", base)
        opt = {"program_number": 4321, "comment": "Face superior P1",
               "wcs": "G57", "unit": "mm", "safe_z": 33.5}
        text = post.fanuc_gcode(self.op, **opt)
        self.assertIn("O4321 (Face superior P1)", text)
        self.assertIn("G57", text)
        self.assertNotIn("G54", text)
        self.assertIn("G21 G17", text)
        self.assertIn("G00 Z33.5", text)
        # Unidade polegadas: G20 e coordenadas/ferramenta convertidas.
        inch = post.fanuc_gcode(self.op, program_number=42, comment="Polegadas",
                                wcs="G56", unit="in", safe_z=25.4)
        self.assertIn("G20 G17", inch)
        self.assertIn("G56", inch)
        self.assertIn("G00 Z1", inch)
        self.assertIn("D0.394 in", inch)
        cut = next(m for m in tpv.operation_toolpath(self.op)["moves"] if m["type"] == "cut")
        self.assertIn(f"X{post._num(float(cut['x']) / 25.4)}", inch)
        # Opções persistem no Setup e alimentam o pós sem argumentos.
        dial = post_options_from_setup(self.setup, label=self.op.Label)
        self.assertEqual(dial["program_number"], 1001)
        apply_post_options(self.setup, opt)
        self.assertEqual(self.setup.ProgramNumber, 4321)
        self.assertEqual(self.setup.ProgramComment, "Face superior P1")
        self.assertEqual(self.setup.WCSName, "G57")
        self.assertEqual(self.setup.ProgramUnit, "mm")
        self.assertAlmostEqual(self.setup.SafeZ, 33.5, places=4)
        persisted = post.fanuc_gcode(self.op)
        self.assertIn("O4321 (Face superior P1)", persisted)
        self.assertIn("G57", persisted)
        self.assertIn("G00 Z33.5", persisted)

    def test_suppress_operation_state_icon_and_program(self):
        # Estado e ícone na árvore.
        vp = camdoc.FcamOperationViewProvider(None)
        base = types.SimpleNamespace(Label="Op", Kind="mill_face", StatusMessage="", Suppressed=False)
        for status, icon in (("Gerada", "status_ok.svg"), ("Desatualizada", "status_stale.svg"),
                             ("Erro", "status_error.svg")):
            vp.Object = types.SimpleNamespace(**{**base.__dict__, "Status": status})
            self.assertTrue(vp.getIcon().endswith(icon), (status, vp.getIcon()))
        vp.Object = types.SimpleNamespace(**{**base.__dict__, "Status": "Gerada", "Suppressed": True})
        self.assertTrue(vp.getIcon().endswith("status_warning.svg"))
        self.assertIn("SUPRIMIDA", vp.getToolTip())
        # Suprimir exclui do G-code da operação e do programa, sem apagar.
        self.assertTrue(camdoc.set_operation_suppressed(self.op, True))
        self.assertTrue(camdoc.operation_is_suppressed(self.op))
        self.assertIs(self.doc.getObject(self.op.Name), self.op)
        with self.assertRaises(post.PostError) as ctx:
            post.fanuc_gcode(self.op)
        self.assertIn("suprimida", str(ctx.exception).lower())
        params = opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool),
                                        tpv.stock_context_for_setup(self.setup))
        face = camdoc.add_operation(self.doc, "mill_face", job=self.job, setup=self.setup,
                                    tool=self.tool, parameters=params, label="Face ativa")
        self.assertTrue(tpv.generate_operation(face)["ok"])
        prog = post.fanuc_program([self.op, face], job=self.job)
        self.assertNotIn("Contorno P1", prog)
        self.assertIn("Face ativa", prog)
        self.assertTrue(camdoc.set_operation_suppressed(self.op, False))
        prog2 = post.fanuc_program([self.op, face], job=self.job)
        self.assertIn("Contorno P1", prog2)
        self.assertIn("Face ativa", prog2)
        # Reativar e regenerar devolve o estado Gerada.
        self.assertEqual(self.op.Status, "Gerada")
        changed = self.op.Proxy.get_parameters(self.op)
        changed["cutting"]["rpm"] = 6500
        self.op.Proxy.set_parameters(self.op, changed)
        self.assertEqual(self.op.Status, "Desatualizada")
        self.assertTrue(camdoc.regenerate_operation(self.op)["ok"])
        self.assertEqual(self.op.Status, "Gerada")


if __name__ == "__main__":
    unittest.main()


class P1Stage3Test(P1Stage1Test):
    def test_drill_return_plane_g98_g99_changes_gcode(self):
        plate_shape = Part.makeBox(60.0, 40.0, 10.0).cut(
            Part.makeCylinder(3.0, 12.0, App.Vector(15.0, 20.0, -1.0))
        )
        self.box.Shape = plate_shape
        self.doc.recompute()
        td = models.empty_tool("drill")
        td.update({"name": "Broca D6 P1", "number": 5, "diameter": 6.0, "tip_angle": 118.0,
                   "flute_length": 30.0, "overall_length": 80.0, "shank_diameter": 6.0,
                   "cutting_data": [{"material": "mild_steel", "rpm": 1800,
                                     "feed_per_tooth": 0.05, "coolant": "flood"}]})
        drill_tool = camdoc.add_tool(self.doc, td, self.job, setup=self.setup)
        params = opp.default_parameters(drill_tool.Proxy.get_tool_data(drill_tool),
                                        tpv.stock_context_for_setup(self.setup))
        params["passes"].update({"drill_cycle": "drill", "drill_return_plane": "G99"})
        op = camdoc.add_operation(self.doc, "mill_drill", job=self.job, setup=self.setup,
                                  tool=drill_tool, parameters=params, label="Furar P1")
        cyl = None
        for i, face in enumerate(plate_shape.Faces):
            surf = getattr(face, "Surface", None)
            if surf is not None and hasattr(surf, "Radius") and abs(float(surf.Radius) - 3.0) < 1e-6:
                cyl = ["Bloco", f"Face{i + 1}"]
                break
        self.assertIsNotNone(cyl)
        op.Proxy.set_geometry(op, {
            "holes_source": {"refs": [cyl]},
            "holes": tpv.detect_holes(self.doc, [cyl]),
            "diameter_min": 0.0, "diameter_max": 1000.0,
        })
        self.assertTrue(tpv.generate_operation(op)["ok"])
        g99 = post.fanuc_gcode(op)
        self.assertIn("G99", g99)
        self.assertNotIn("G98", g99)
        self.assertIn("G81", g99)
        params["passes"]["drill_return_plane"] = "G98"
        op.Proxy.set_parameters(op, params)
        # set_parameters marks Desatualizada; regenerate.
        self.assertTrue(tpv.generate_operation(op)["ok"])
        g98 = post.fanuc_gcode(op)
        self.assertIn("G98", g98)
        self.assertNotIn("G99", g98)
        self.assertNotEqual(g98, g99)


class P1Stage2Test(P1Stage1Test):
    def _top_face_ref(self):
        for i, face in enumerate(self.box.Shape.Faces):
            try:
                if abs(face.CenterOfMass.z - 10.0) < 1e-5 and face.normalAt(0, 0).z > 0.99:
                    return ["Bloco", f"Face{i + 1}"]
            except Exception:
                continue
        raise AssertionError("top face not found")

    def test_retraction_policy_and_link_feeds_change_path_and_gcode(self):
        full = tpv.operation_toolpath(self.op)
        retract_full = [m for m in full["moves"] if m["type"] == "retract"]
        self.assertTrue(retract_full)
        max_full = max(m["z"] for m in retract_full)
        p = self.op.Proxy.get_parameters(self.op)
        p["linking"].update({"retract_policy": "minimal", "safe_distance": 1.5})
        self.op.Proxy.set_parameters(self.op, p)
        res_min = tpv.generate_operation(self.op)
        self.assertTrue(res_min["ok"], res_min.get("error"))
        retract_min = [m for m in res_min["moves"] if m["type"] == "retract"]
        self.assertTrue(retract_min)
        self.assertLess(min(m["z"] for m in retract_min), max_full - 0.1)
        self.assertTrue(any(m["z"] < max_full - 0.1 for m in retract_min))
        p["linking"]["retract_policy"] = "shortest"
        self.op.Proxy.set_parameters(self.op, p)
        res_short = tpv.generate_operation(self.op)
        self.assertTrue(res_short["ok"], res_short.get("error"))
        retract_short = [m for m in res_short["moves"] if m["type"] == "retract"]
        self.assertLess(len(retract_short), len(retract_min))
        p["cutting"].update({"lead_in_feed": 111.0, "lead_out_feed": 222.0,
                             "retract_feed": 444.0, "transition_feed": 333.0})
        p["linking"].update({"lead_in_type": "line", "lead_in_size": 2.0,
                             "lead_out_type": "line", "lead_out_size": 2.0,
                             "retract_policy": "full"})
        self.op.Proxy.set_parameters(self.op, p)
        res = tpv.generate_operation(self.op)
        self.assertTrue(res["ok"], res.get("error"))
        types = {m["type"] for m in res["moves"]}
        self.assertIn("lead_in", types)
        self.assertIn("lead_out", types)
        g = post.fanuc_gcode(self.op)
        self.assertIn("F111", g)
        self.assertIn("F222", g)
        self.assertIn("F444", g)

    def test_facear_linking_tab_lead_in_out_and_feeds(self):
        params = opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool),
                                        tpv.stock_context_for_setup(self.setup))
        params["linking"].update({"lead_in_type": "line", "lead_in_size": 3.0,
                                  "lead_out_type": "line", "lead_out_size": 4.0,
                                  "retract_policy": "full"})
        face = camdoc.add_operation(self.doc, "mill_face", job=self.job, setup=self.setup,
                                    tool=self.tool, parameters=params, label="Face P1")
        res = tpv.generate_operation(face)
        self.assertTrue(res["ok"], res.get("error"))
        leads_in = [m for m in res["moves"] if m["type"] == "lead_in"]
        leads_out = [m for m in res["moves"] if m["type"] == "lead_out"]
        self.assertTrue(leads_in and leads_out)
        params["linking"].update({"lead_in_type": "none", "lead_out_type": "none"})
        face.Proxy.set_parameters(face, params)
        res0 = tpv.generate_operation(face)
        self.assertTrue(res0["ok"], res0.get("error"))
        self.assertNotIn("lead_in", {m["type"] for m in res0["moves"]})
        self.assertNotIn("lead_out", {m["type"] for m in res0["moves"]})

    def test_adaptive_and_3d_lead_in_out(self):
        from fcam import area_adaptive as aa
        top = self._top_face_ref()
        params = opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool),
                                        tpv.stock_context_for_setup(self.setup))
        params["passes"].update({"adaptive_load": 40.0, "multiple_depths": False, "tolerance": 0.05})
        params["heights"]["top"] = {"from": "stock_top", "offset": 0.0, "override": True}
        params["linking"].update({"lead_in_type": "line", "lead_in_size": 3.0,
                                  "lead_out_type": "line", "lead_out_size": 4.0,
                                  "ramp_type": "none", "retract_policy": "full"})
        op = camdoc.add_operation(self.doc, "mill_adaptive", job=self.job, setup=self.setup,
                                  tool=self.tool, parameters=params)
        op.Proxy.set_geometry(op, {"contour": {"refs": [top]}, "boundary_side": "inside"})
        orig = aa.available
        try:
            aa.available = lambda: False  # type: ignore
            res = tpv.generate_operation(op)
        finally:
            aa.available = orig
        self.assertTrue(res["ok"], res.get("error"))
        types = {m["type"] for m in res["moves"]}
        self.assertIn("lead_in", types)
        self.assertIn("lead_out", types)
        params["cutting"]["transition_feed"] = 333.0
        params["linking"].update({"lead_in_type": "none", "lead_out_type": "none"})
        op.Proxy.set_parameters(op, params)
        try:
            aa.available = lambda: False  # type: ignore
            res2 = tpv.generate_operation(op)
        finally:
            aa.available = orig
        self.assertTrue(res2["ok"], res2.get("error"))
        if any(m["type"] == "link" for m in res2["moves"]):
            g = post.fanuc_gcode(op)
            self.assertIn("F333", g)
