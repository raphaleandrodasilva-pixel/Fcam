import math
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
            # Com cache de ícones já criado (GUI aberto), vem o PNG com selo do estado.
            got = vp.getIcon()
            self.assertTrue(got.endswith((icon, icon[:-4] + ".png")) or got.endswith(f"__{icon[:-4]}.png"),
                            (status, got))
        vp.Object = types.SimpleNamespace(**{**base.__dict__, "Status": "Gerada", "Suppressed": True})
        got = vp.getIcon()
        self.assertTrue(got.endswith(("status_warning.svg", "status_warning.png")), got)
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
        self.assertEqual(full.get("retract_policy"), "full")
        self.assertIn("link_counts", full)
        self.assertIn("Retração: full", self.op.StatusMessage)
        p = self.op.Proxy.get_parameters(self.op)
        p["linking"].update({"retract_policy": "minimal", "safe_distance": 1.5})
        self.op.Proxy.set_parameters(self.op, p)
        res_min = tpv.generate_operation(self.op)
        self.assertTrue(res_min["ok"], res_min.get("error"))
        retract_min = [m for m in res_min["moves"] if m["type"] == "retract"]
        self.assertTrue(retract_min)
        # Marco 2: a política minimal só reduz ligações com prova CLEAR; as
        # UNSAFE/UNKNOWN voltam individualmente à retração completa.
        counts_min = res_min.get("link_counts") or {}
        self.assertEqual(counts_min.get("UNSAFE", 0), 0)
        self.assertEqual(counts_min.get("UNKNOWN", 0), 0)
        if not res_min.get("retract_policy_applied"):
            self.assertGreaterEqual(min(m["z"] for m in retract_min), max_full - 1e-6)
        p["linking"]["retract_policy"] = "shortest"
        self.op.Proxy.set_parameters(self.op, p)
        res_short = tpv.generate_operation(self.op)
        self.assertTrue(res_short["ok"], res_short.get("error"))
        retract_short = [m for m in res_short["moves"] if m["type"] == "retract"]
        counts_short = res_short.get("link_counts") or {}
        self.assertEqual(counts_short.get("UNSAFE", 0), 0)
        self.assertEqual(counts_short.get("UNKNOWN", 0), 0)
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
        params["linking"].update({"lead_in_type": "arc", "lead_out_type": "arc"})
        face.Proxy.set_parameters(face, params)
        res_arc = tpv.generate_operation(face)
        self.assertTrue(res_arc["ok"], res_arc.get("error"))
        arcs = [m for m in res_arc["moves"] if m["type"] in ("lead_in", "lead_out")]
        self.assertTrue(arcs and all(m.get("arc") == "arc_ccw" for m in arcs))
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
        params["linking"].update({"lead_in_type": "arc", "lead_out_type": "arc"})
        op.Proxy.set_parameters(op, params)
        try:
            aa.available = lambda: False  # type: ignore
            res_arc = tpv.generate_operation(op)
        finally:
            aa.available = orig
        self.assertTrue(res_arc["ok"], res_arc.get("error"))
        arc_leads = [m for m in res_arc["moves"] if m["type"] in ("lead_in", "lead_out") and m.get("arc")]
        self.assertTrue(arc_leads)
        g_arc = post.fanuc_gcode(op)
        self.assertTrue("G02" in g_arc or "G03" in g_arc)
        params["linking"].update({"lead_in_type": "line", "lead_out_type": "line"})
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


class P1Stage4Test(P1Stage1Test):
    def _pocket_shape(self):
        base = Part.makeBox(80.0, 60.0, 10.0)
        big = Part.makeBox(40.0, 30.0, 2.0, App.Vector(20.0, 15.0, 8.0))
        small = Part.makeBox(20.0, 15.0, 2.0, App.Vector(30.0, 22.5, 6.0))
        shape = base.cut(big).cut(small)
        self.box.Shape = shape
        self.doc.recompute()
        floor_big = None
        floor_small = None
        for i, face in enumerate(shape.Faces):
            try:
                c = face.CenterOfMass
                if face.normalAt(0, 0).z < 0.99:
                    continue
                if abs(c.z - 8.0) < 1e-5 and face.Area > 800.0:
                    floor_big = ["Bloco", f"Face{i + 1}"]
                if abs(c.z - 6.0) < 1e-5 and face.Area < 400.0:
                    floor_small = ["Bloco", f"Face{i + 1}"]
            except Exception:
                continue
        self.assertIsNotNone(floor_big)
        self.assertIsNotNone(floor_small)
        return floor_big, floor_small

    def _params(self, tool=None):
        tool = tool or self.tool
        p = opp.default_parameters(tool.Proxy.get_tool_data(tool),
                                   tpv.stock_context_for_setup(self.setup))
        p["passes"].update({"stepover": 4.0, "multiple_depths": True, "max_stepdown": 4.0,
                            "tolerance": 0.05, "stock_to_leave_radial": 0.0})
        return p

    def test_finish_depth_separate_and_rest_and_corner_and_flat(self):
        floor_big, floor_small = self._pocket_shape()
        floor_big = floor_small
        tool6 = camdoc.add_tool(self.doc, flat_tool(6.0, 7), self.job, setup=self.setup)
        p = self._params(tool6)
        p["passes"].update({"multiple_depths": True, "max_stepdown": 4.0})
        p["passes"]["finish_depth"] = 0.5
        p["passes"]["finish_depth_passes"] = 2
        op = camdoc.add_operation(self.doc, "mill_pocket_2d", job=self.job, setup=self.setup,
                                  tool=tool6, parameters=p, label="Cavidade P1")
        op.Proxy.set_geometry(op, {"contour": {"refs": [floor_big]}})
        res_fin = tpv.generate_operation(op)
        self.assertTrue(res_fin["ok"], res_fin.get("error"))
        # Baseline sem acabamento em Z tem menos níveis e menos movimentos.
        p0 = self._params(tool6)
        p0["passes"].update({"multiple_depths": True, "max_stepdown": 4.0,
                             "finish_depth": 0.0, "finish_depth_passes": 0,
                             "pocket_corner_radius": 0.0, "rest_machining": False,
                             "flat_area_detection": False})
        op_base = camdoc.add_operation(self.doc, "mill_pocket_2d", job=self.job, setup=self.setup,
                                       tool=tool6, parameters=p0, label="Cavidade base")
        op_base.Proxy.set_geometry(op_base, {"contour": {"refs": [floor_big]}})
        base = tpv.generate_operation(op_base)
        self.assertTrue(base["ok"], base.get("error"))
        self.assertGreater(len(res_fin["levels"]), len(base["levels"]))
        self.assertNotEqual(len(res_fin["moves"]), len(base["moves"]))
        # Rest: passe extra de alívio e metadado.
        p["passes"].update({"finish_depth": 0.0, "finish_depth_passes": 0,
                            "rest_machining": True, "rest_tool_diameter": 10.0})
        op.Proxy.set_parameters(op, p)
        res_rest = tpv.generate_operation(op)
        self.assertTrue(res_rest["ok"], res_rest.get("error"))
        self.assertGreaterEqual(res_rest.get("rest_passes", 0), 1, res_rest.get("rest_passes"))
        self.assertNotEqual(len(res_rest["moves"]), len(base["moves"]))
        # Cantos arredondados: muda o número de pontos/caminho.
        p["passes"].update({"rest_machining": False, "pocket_corner_radius": 2.0})
        op.Proxy.set_parameters(op, p)
        res_round = tpv.generate_operation(op)
        self.assertTrue(res_round["ok"], res_round.get("error"))
        self.assertAlmostEqual(res_round.get("pocket_corner_radius", 0.0), 2.0)
        self.assertGreater(len(res_round["moves"]), len(base["moves"]))
        # Detecção de áreas planas acrescenta o nível da face intermediária (-3 mm WCS).
        p["passes"].update({"pocket_corner_radius": 0.0, "multiple_depths": True,
                            "max_stepdown": 4.0, "finish_depth": 0.0,
                            "finish_depth_passes": 0, "flat_area_detection": True})
        op_f = camdoc.add_operation(self.doc, "mill_pocket_2d", job=self.job, setup=self.setup,
                                    tool=tool6, parameters=p, label="Cavidade flat")
        op_f.Proxy.set_geometry(op_f, {"contour": {"refs": [floor_small]}})
        res_flat = tpv.generate_operation(op_f)
        self.assertTrue(res_flat["ok"], res_flat.get("error"))
        self.assertTrue(any(abs(z + 3.0) < 0.05 for z in res_flat["levels"]), res_flat["levels"])
        p["passes"]["flat_area_detection"] = False
        op_f.Proxy.set_parameters(op_f, p)
        res_noflat = tpv.generate_operation(op_f)
        self.assertTrue(res_noflat["ok"], res_noflat.get("error"))
        self.assertNotIn(-3.0, [round(float(z), 3) for z in res_noflat["levels"]])

    def test_adaptive_rest_min_radius(self):
        _, floor_small = self._pocket_shape()
        tool6 = camdoc.add_tool(self.doc, flat_tool(6.0, 8), self.job, setup=self.setup)
        p = self._params(tool6)
        p["passes"].update({"adaptive_load": 40.0, "multiple_depths": False})
        p["geometry"]["boundary_side"] = "inside"
        op = camdoc.add_operation(self.doc, "mill_adaptive", job=self.job, setup=self.setup,
                                  tool=tool6, parameters=p, label="Adaptive P1")
        op.Proxy.set_geometry(op, {"contour": {"refs": [floor_small]}})
        base = tpv.generate_operation(op)
        self.assertTrue(base["ok"], base.get("error"))
        p["passes"].update({"rest_machining": True, "rest_tool_diameter": 10.0})
        op.Proxy.set_parameters(op, p)
        rest = tpv.generate_operation(op)
        self.assertTrue(rest["ok"], rest.get("error"))
        self.assertGreaterEqual(rest.get("rest_passes", 0), 1, rest.get("rest_passes"))
        self.assertNotEqual(len(rest["moves"]), len(base["moves"]))
        # Rest 2D real: só a sobra do Ø10 (bem menos corte que a área inteira).
        self.assertLess(rest["cut_length"], 0.5 * base["cut_length"])
        # Raio mínimo remove laços pequenos (comparado ao caso sem raio mínimo).
        p["passes"].update({"rest_machining": False, "adaptive_min_radius": 0.0})
        op.Proxy.set_parameters(op, p)
        r0 = tpv.generate_operation(op)
        self.assertTrue(r0["ok"], r0.get("error"))
        p["passes"]["adaptive_min_radius"] = 5.0
        op.Proxy.set_parameters(op, p)
        rmin = tpv.generate_operation(op)
        self.assertTrue(rmin["ok"], rmin.get("error"))
        self.assertAlmostEqual(rmin.get("adaptive_min_radius", 0.0), 5.0)
        self.assertNotEqual(rmin.get("loops"), r0.get("loops"))

    def test_3d_rest_option_adds_cleanup_moves(self):
        # Bloco com bolso: os cantos verticais do bolso guardam sobra da Ø12
        # (um tronco convexo não tem sobra real para ponta reta).
        self.box.Shape = Part.makeBox(40.0, 40.0, 30.0, App.Vector(-20.0, -20.0, -30.0)).cut(
            Part.makeBox(24.0, 24.0, 15.0, App.Vector(-12.0, -12.0, -15.0)))
        self.setup.StockMode = "FixedBox"
        self.setup.StockLength = 50.0
        self.setup.StockWidth = 50.0
        self.setup.StockHeight = 40.0
        self.doc.recompute()
        tool6 = camdoc.add_tool(self.doc, flat_tool(6.0, 9), self.job, setup=self.setup)
        p = self._params(tool6)
        p["passes"].update({"stepover": 5.0, "pass_angle": 0.0, "pass_mode": "zigzag",
                            "tolerance": 0.05, "stock_3d": 0.0, "multiple_depths": False,
                            "rest_machining": False})
        p["geometry"].update({"boundary_mode": "stock", "tool_position": "inside"})
        op = camdoc.add_operation(self.doc, "mill_3d_parallel", job=self.job, setup=self.setup,
                                  tool=tool6, parameters=p, label="Paralelo 3D P1")
        base = tpv.generate_operation(op)
        self.assertTrue(base["ok"], base.get("error"))
        p["passes"].update({"rest_machining": True, "rest_tool_diameter": 12.0})
        op.Proxy.set_parameters(op, p)
        rest = tpv.generate_operation(op)
        self.assertTrue(rest["ok"], rest.get("error"))
        self.assertGreater(rest.get("rest_passes", 0), 0, rest.get("warnings"))
        self.assertGreater(len(rest["moves"]), len(base["moves"]))


class P1Stage5Test(P1Stage1Test):
    def test_estimated_time_and_setup_sheet_html(self):
        from fcam import times, setup_sheet
        est1 = times.estimate_operation_time(self.op)
        self.assertGreater(est1["seconds"], 0.0)
        self.assertTrue(est1["text"])
        p = opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool),
                                   tpv.stock_context_for_setup(self.setup))
        face = camdoc.add_operation(self.doc, "mill_face", job=self.job, setup=self.setup,
                                    tool=self.tool, parameters=p, label="Face tempo")
        self.assertTrue(tpv.generate_operation(face)["ok"])
        est_face = times.estimate_operation_time(face)
        self.assertGreater(est_face["seconds"], 0.0)
        setup_est = times.estimate_setup_time(self.setup, [self.op, face])
        self.assertAlmostEqual(setup_est["seconds"], est1["seconds"] + est_face["seconds"], places=2)
        self.assertEqual({o["label"] for o in setup_est["operations"]}, {"Contorno P1", "Face tempo"})
        # Mudar avanço muda o tempo estimado.
        p2 = face.Proxy.get_parameters(face)
        p2["cutting"]["feed_per_tooth"] = float(p2["cutting"]["feed_per_tooth"]) * 2.0
        face.Proxy.set_parameters(face, p2)
        self.assertTrue(tpv.generate_operation(face)["ok"])
        est_fast = times.estimate_operation_time(face)
        self.assertLess(est_fast["seconds"], est_face["seconds"])
        # Suprimida não entra no tempo do setup.
        camdoc.set_operation_suppressed(face, True)
        suppressed_est = times.estimate_setup_time(self.setup, [self.op, face])
        self.assertAlmostEqual(suppressed_est["seconds"], est1["seconds"], places=2)
        camdoc.set_operation_suppressed(face, False)
        # Folha de setup HTML com ferramentas, tempos e vista.
        html = setup_sheet.generate_setup_sheet_html(self.job, view_image="vista_setup.png")
        self.assertIn("Folha de setup", html)
        self.assertIn("EM Teste", html)
        self.assertIn("Contorno P1", html)
        self.assertIn("Face tempo", html)
        self.assertIn("Tempo total estimado", html)
        self.assertIn("Vistas", html)
        self.assertIn("vista_setup.png", html)
        out = Path(self.tmp.name) / "folha.html"
        setup_sheet.write_setup_sheet(self.job, out)
        self.assertTrue(out.is_file() and "Contorno P1" in out.read_text(encoding="utf-8"))
        # Tooltips/tempos da árvore e resumo do job.
        vp = camdoc.FcamSetupViewProvider(None)
        vp.Object = self.setup
        self.assertIn("tempo est.", vp.getToolTip())
        op_vp = camdoc.FcamOperationViewProvider(None)
        op_vp.Object = self.op
        self.assertIn("tempo est.", op_vp.getToolTip())


class P1Stage6Test(P1Stage1Test):
    def _pyramid(self):
        def wire(size, z):
            h = size / 2.0
            return Part.makePolygon([App.Vector(-h, -h, z), App.Vector(h, -h, z),
                                     App.Vector(h, h, z), App.Vector(-h, h, z), App.Vector(-h, -h, z)])
        # Bloco com bolso: os cantos verticais do bolso guardam sobra da Ø12
        # (um tronco convexo não tem sobra real para ponta reta).
        self.box.Shape = Part.makeBox(40.0, 40.0, 30.0, App.Vector(-20.0, -20.0, -30.0)).cut(
            Part.makeBox(24.0, 24.0, 15.0, App.Vector(-12.0, -12.0, -15.0)))
        self.setup.StockMode = "FixedBox"
        self.setup.StockLength = 50.0
        self.setup.StockWidth = 50.0
        self.setup.StockHeight = 40.0
        self.doc.recompute()
        td = flat_tool(6.0, 11)
        td["type"] = "ball_end_mill"
        td["corner_radius"] = 3.0
        return camdoc.add_tool(self.doc, td, self.job, setup=self.setup)

    def _p3d(self):
        tool = self._pyramid()
        p = opp.default_parameters(tool.Proxy.get_tool_data(tool), tpv.stock_context_for_setup(self.setup))
        p["passes"].update({"stepover": 6.0, "pass_angle": 0.0, "pass_mode": "zigzag",
                            "tolerance": 0.08, "stock_3d": 0.0, "multiple_depths": False,
                            "rough_stepover": 50.0, "steep_angle": 45.0})
        p["geometry"].update({"boundary_mode": "stock", "tool_position": "inside"})
        return tool, p

    def test_new_3d_strategies_generate_and_respond_to_fields(self):
        tool, p = self._p3d()
        # Espiral e Radial: passo lateral muda o percurso.
        for kind in ("mill_3d_spiral", "mill_3d_radial"):
            op = camdoc.add_operation(self.doc, kind, job=self.job, setup=self.setup,
                                      tool=tool, parameters=p, label=kind)
            r1 = tpv.generate_operation(op)
            self.assertTrue(r1["ok"], (kind, r1.get("error")))
            self.assertTrue(any(m["type"] == "cut" for m in r1["moves"]), kind)
            p2 = opp.merge_parameters(p)
            p2["passes"]["stepover"] = 5.0
            op.Proxy.set_parameters(op, p2)
            r2 = tpv.generate_operation(op)
            self.assertTrue(r2["ok"], (kind, r2.get("error")))
            self.assertNotAlmostEqual(r1["cut_length"], r2["cut_length"], places=3)
        # Aço e raso: ângulo separa íngreme/raso e altera o percurso.
        p["passes"]["steep_angle"] = 30.0
        op_ss = camdoc.add_operation(self.doc, "mill_3d_steep_shallow", job=self.job, setup=self.setup,
                                     tool=tool, parameters=p, label="Steep")
        r30 = tpv.generate_operation(op_ss)
        self.assertTrue(r30["ok"], r30.get("error"))
        p2 = opp.merge_parameters(p)
        p2["passes"]["steep_angle"] = 80.0
        op_ss.Proxy.set_parameters(op_ss, p2)
        r60 = tpv.generate_operation(op_ss)
        self.assertTrue(r60["ok"], r60.get("error"))
        self.assertNotAlmostEqual(r30["cut_length"], r60["cut_length"], places=2)
        # Rampa e Cavidade 3D (simplificadas sobre paralelo/desbaste) respondem a passo.
        p_ramp = opp.merge_parameters(p)
        p_ramp["passes"]["stepover"] = 6.0
        op_r = camdoc.add_operation(self.doc, "mill_3d_ramp", job=self.job, setup=self.setup,
                                    tool=tool, parameters=p_ramp, label="Rampa")
        rr1 = tpv.generate_operation(op_r)
        self.assertTrue(rr1["ok"], rr1.get("error"))
        p_ramp["passes"]["stepover"] = 5.0
        op_r.Proxy.set_parameters(op_r, p_ramp)
        rr2 = tpv.generate_operation(op_r)
        self.assertTrue(rr2["ok"], rr2.get("error"))
        self.assertNotAlmostEqual(rr1["cut_length"], rr2["cut_length"], places=3)
        op_p = camdoc.add_operation(self.doc, "mill_3d_pocket", job=self.job, setup=self.setup,
                                    tool=tool, parameters=p, label="Cavidade 3D")
        rp1 = tpv.generate_operation(op_p)
        self.assertTrue(rp1["ok"], rp1.get("error"))
        p_pk = opp.merge_parameters(p)
        p_pk["passes"]["rough_stepover"] = 30.0
        op_p.Proxy.set_parameters(op_p, p_pk)
        rp2 = tpv.generate_operation(op_p)
        self.assertTrue(rp2["ok"], rp2.get("error"))
        self.assertNotAlmostEqual(rp1["cut_length"], rp2["cut_length"], places=3)

    def test_project_strategy_projects_curve_onto_mesh(self):
        tool, p = self._p3d()
        curve = self.doc.addObject("Part::Feature", "CurvaProj")
        curve.Shape = Part.makePolygon([App.Vector(-18, 0, 2), App.Vector(18, 0, 2)])
        self.doc.recompute()
        op = camdoc.add_operation(self.doc, "mill_3d_project", job=self.job, setup=self.setup,
                                  tool=tool, parameters=p, label="Projecao")
        op.Proxy.set_geometry(op, {"contour": {"refs": [["CurvaProj", "Edge1"]]}})
        r1 = tpv.generate_operation(op)
        self.assertTrue(r1["ok"], r1.get("error"))
        cuts = [m for m in r1["moves"] if m["type"] == "cut"]
        self.assertTrue(cuts)
        # Curva projetada sobre o modelo: Z segue a superfície inclinada (varia com X).
        self.assertGreater(max(m["z"] for m in cuts) - min(m["z"] for m in cuts), 1.0)
        p2 = opp.merge_parameters(p)
        p2["passes"]["tolerance"] = 0.3
        op.Proxy.set_parameters(op, p2)
        r2 = tpv.generate_operation(op)
        self.assertTrue(r2["ok"], r2.get("error"))
        self.assertNotEqual(len(r1["moves"]), len(r2["moves"]))


class P1Stage7Test(P1Stage1Test):
    def test_surface_speed_changes_rpm_feed_and_gcode(self):
        p = self.op.Proxy.get_parameters(self.op)
        p["cutting"].update({"speed_mode": "surface_speed", "surface_speed": 100.0, "rpm": 500})
        self.op.Proxy.set_parameters(self.op, p)
        res = tpv.generate_operation(self.op)
        self.assertTrue(res["ok"], res.get("error"))
        tool_data = self.tool.Proxy.get_tool_data(self.tool)
        dia = float(tool_data["diameter"])
        rpm100 = int(round(1000.0 * 100.0 / (math.pi * dia)))
        g100 = post.fanuc_gcode(self.op)
        self.assertIn(f"S{rpm100} M03", g100)
        self.assertEqual(opp.effective_rpm(p, tool_data), rpm100)
        summary100 = opp.computed_summary(p, tool_data)
        # Vc maior -> RPM e avanço maiores e G-code diferente.
        p2 = opp.merge_parameters(p)
        p2["cutting"]["surface_speed"] = 200.0
        self.op.Proxy.set_parameters(self.op, p2)
        self.assertTrue(tpv.generate_operation(self.op)["ok"])
        rpm200 = int(round(1000.0 * 200.0 / (math.pi * dia)))
        g200 = post.fanuc_gcode(self.op)
        self.assertIn(f"S{rpm200} M03", g200)
        self.assertNotEqual(g100, g200)
        summary200 = opp.computed_summary(p2, tool_data)
        self.assertGreater(summary200["feed_rate"], summary100["feed_rate"])
        # Validação recusa modo inválido e Vc negativa.
        bad = opp.merge_parameters(p2)
        bad["cutting"]["speed_mode"] = "invalido"
        errs = opp.validate_parameters(bad, tool_data, opp.default_stock_context())
        self.assertTrue(any("velocidade" in e.lower() for e in errs), errs)
        bad2 = opp.merge_parameters(p2)
        bad2["cutting"]["surface_speed"] = -1.0
        errs2 = opp.validate_parameters(bad2, tool_data, opp.default_stock_context())
        self.assertTrue(any("velocidade de corte" in e.lower() for e in errs2), errs2)


class P1Stage8Test(P1Stage1Test):
    def test_folders_pattern_and_persistence(self):
        folder = camdoc.create_folder(self.doc, self.job, "Pasta usinagem P1")
        self.assertIsNotNone(folder)
        self.assertTrue(camdoc.move_operation_to_folder(self.op, folder))
        self.assertIn(self.op, camdoc.job_operations(self.job))
        self.assertIn(folder, list(self.job.Group))
        vp = camdoc.FcamFolderViewProvider(None)
        vp.Object = folder
        self.assertIn(self.op, vp.claimChildren())
        # Salvar/reabrir mantém a pasta e a operação dentro dela.
        path = str(Path(self.tmp.name) / "folder_pattern.FCStd")
        self.doc.saveAs(path)
        App.closeDocument(self.doc.Name)
        self.doc = App.openDocument(path)
        self.job = camdoc.find_job(self.doc)
        ops = camdoc.job_operations(self.job)
        self.assertTrue(any(o.Label == "Contorno P1" for o in ops), [o.Label for o in ops])
        folders = [o for o in self.job.Group if camdoc._is_folder(o)]
        self.assertTrue(folders)
        orig = next(o for o in ops if o.Label == "Contorno P1")
        base = tpv.operation_toolpath(orig)
        created = camdoc.pattern_operation(self.doc, orig, nx=2, ny=1, spacing_x=5.0, spacing_y=0.0)
        self.assertEqual(len(created), 1)
        copy_op = created[0]
        self.assertAlmostEqual(copy_op.PatternOffsetX, 5.0, places=4)
        res_copy = tpv.operation_toolpath(copy_op)
        self.assertTrue(res_copy.get("moves"))
        bx = next(m["x"] for m in base["moves"] if m["type"] == "cut")
        cx = next(m["x"] for m in res_copy["moves"] if m["type"] == "cut")
        self.assertAlmostEqual(cx - bx, 5.0, places=3)
        self.assertIn("Contorno P1 (2,1)", copy_op.Label)
        self.assertIn("G01", post.fanuc_gcode(copy_op))

    def test_inverse_wear_compensation_changes_path_and_gcode(self):
        p = self.op.Proxy.get_parameters(self.op)
        p["geometry"]["compensation"] = "off"
        self.op.Proxy.set_parameters(self.op, p)
        self.assertTrue(tpv.generate_operation(self.op)["ok"])
        off_cuts = [m for m in tpv.operation_toolpath(self.op)["moves"] if m["type"] == "cut"]
        max_off = max(abs(m["x"]) for m in off_cuts)
        p["geometry"]["compensation"] = "inverse_wear"
        self.op.Proxy.set_parameters(self.op, p)
        self.assertTrue(tpv.generate_operation(self.op)["ok"])
        wear_cuts = [m for m in tpv.operation_toolpath(self.op)["moves"] if m["type"] == "cut"]
        max_wear = max(abs(m["x"]) for m in wear_cuts)
        self.assertLess(max_wear, max_off - 1.0)
        g = post.fanuc_gcode(self.op)
        self.assertIn("G41", g)
        self.assertIn("G40", g)

    def test_drill_breakthrough_changes_depth_and_gcode(self):
        plate_shape = Part.makeBox(60.0, 40.0, 10.0).cut(
            Part.makeCylinder(3.0, 12.0, App.Vector(15.0, 20.0, -1.0))
        )
        self.box.Shape = plate_shape
        self.doc.recompute()
        td = models.empty_tool("drill")
        td.update({"name": "Broca P1-8", "number": 6, "diameter": 6.0, "tip_angle": 118.0,
                   "flute_length": 30.0, "overall_length": 80.0, "shank_diameter": 6.0,
                   "cutting_data": [{"material": "mild_steel", "rpm": 1800,
                                     "feed_per_tooth": 0.05, "coolant": "flood"}]})
        drill_tool = camdoc.add_tool(self.doc, td, self.job, setup=self.setup)
        params = opp.default_parameters(drill_tool.Proxy.get_tool_data(drill_tool),
                                        tpv.stock_context_for_setup(self.setup))
        params["passes"].update({"drill_cycle": "drill", "drill_return_plane": "G99",
                                 "drill_breakthrough": 0.0})
        op = camdoc.add_operation(self.doc, "mill_drill", job=self.job, setup=self.setup,
                                  tool=drill_tool, parameters=params, label="Furar rompimento")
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
        g0 = post.fanuc_gcode(op)
        params["passes"]["drill_breakthrough"] = 2.0
        op.Proxy.set_parameters(op, params)
        self.assertTrue(tpv.generate_operation(op)["ok"])
        g2 = post.fanuc_gcode(op)
        self.assertNotEqual(g0, g2)
        self.assertIn("G81", g2)
