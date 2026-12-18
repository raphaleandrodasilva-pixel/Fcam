import math
import os
import sys
import tempfile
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
from fcam import toolpath as tpv  # noqa: E402


class AdaptiveGeometryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.doc = App.newDocument("FcamAdaptiveGeo")

    def tearDown(self):
        if self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)
        self.tmp.cleanup()

    def _make_setup(self, shape, *, stock, side=4.0, top=1.0, bottom=1.0):
        model = self.doc.addObject("Part::Feature", "Peca")
        model.Shape = shape
        self.doc.recompute()
        job = camdoc.create_job(self.doc)
        setup = camdoc.add_setup(self.doc, job, model=model, stock=stock)
        setup.StockMode = "RelativeBox"
        setup.StockSideOffset = float(side)
        setup.StockTopOffset = float(top)
        setup.StockBottomOffset = float(bottom)
        td = models.empty_tool("flat_end_mill")
        td.update({
            "name": "EM D6 Adaptive Geo", "number": 1, "diameter": 6.0, "flute_length": 30.0,
            "overall_length": 80.0, "shank_diameter": 6.0, "flutes": 2,
            "cutting_data": [{"material": "aluminium_6061", "rpm": 8000,
                              "feed_per_tooth": 0.05, "stepdown": 2.0, "stepover": 3.0,
                              "coolant": "flood"}],
        })
        tool = camdoc.add_tool(self.doc, td, job, setup=setup)
        self.doc.recompute()
        return job, setup, tool

    def _adaptive(self, job, setup, tool, geometry, *, extra_passes=None, extra_heights=None):
        params = opp.default_parameters(tool.Proxy.get_tool_data(tool), tpv.stock_context_for_setup(setup))
        params["passes"].update({
            "adaptive_load": 40.0, "multiple_depths": False,
            "stock_to_leave_radial": 0.0, "stock_to_leave_axial": 0.0, "tolerance": 0.05,
        })
        if extra_passes:
            params["passes"].update(extra_passes)
        if extra_heights:
            params["heights"].update(extra_heights)
        op = camdoc.add_operation(self.doc, "mill_adaptive", job=job, setup=setup,
                                  tool=tool, parameters=params)
        op.Proxy.set_geometry(op, geometry)
        return op

    def test_adaptive_face_with_hole_is_protected_island(self):
        # Cavidade 40x30 no topo; furo passante Ø8 no centro do fundo.
        base = Part.makeBox(100.0, 70.0, 10.0)
        pocket = Part.makeBox(40.0, 30.0, 5.0, App.Vector(30.0, 20.0, 5.0))
        hole = Part.makeCylinder(4.0, 12.0, App.Vector(50.0, 35.0, -1.0))
        shape = base.cut(pocket).cut(hole)
        # Floor em Z=5 com laço externo e furo circular interno.
        floor_ref = None
        for i, face in enumerate(shape.Faces):
            c = face.CenterOfMass
            if abs(c.z - 5.0) < 1e-5 and face.normalAt(0, 0).z > 0.99 and face.Area < 1600.0:
                floor_ref = ["Peca", f"Face{i + 1}"]
                break
        self.assertIsNotNone(floor_ref)
        job, setup, tool = self._make_setup(shape, stock=(110.0, 80.0, 12.0), side=5.0)
        op = self._adaptive(job, setup, tool, {
            "contour": {"refs": [floor_ref]}, "boundary_side": "inside", "direction": "climb",
        })
        from fcam import area_adaptive as aa
        orig = aa.available
        try:
            aa.available = lambda: False  # type: ignore
            res = tpv.generate_operation(op)
        finally:
            aa.available = orig
        self.assertTrue(res["ok"], res.get("error"))
        self.assertEqual(res.get("adaptive_backend"), "offset_fallback")
        self.assertEqual(res.get("cavities"), 1, res)
        self.assertEqual(res.get("islands"), 1, res)
        cuts = [m for m in res["moves"] if m["type"] == "cut"]
        self.assertTrue(cuts)
        # WCS no centro do modelo (50,35); a ferramenta (R3) não invade o furo (R4).
        for m in cuts:
            d = math.hypot(float(m["x"]), float(m["y"]))
            self.assertGreaterEqual(d, 6.85, m)

    def test_adaptive_outside_profile_clears_around_part(self):
        model_shape = Part.makeBox(40.0, 30.0, 10.0)
        top_ref = None
        for i, face in enumerate(model_shape.Faces):
            c = face.CenterOfMass
            if abs(c.z - 10.0) < 1e-5 and face.normalAt(0, 0).z > 0.99:
                top_ref = ["Peca", f"Face{i + 1}"]
                break
        self.assertIsNotNone(top_ref)
        job, setup, tool = self._make_setup(model_shape, stock=(56.0, 46.0, 12.0), side=8.0)
        op = self._adaptive(
            job, setup, tool,
            {"contour": {"refs": [top_ref]}, "boundary_side": "outside", "direction": "climb"},
            extra_heights={"top": {"from": "stock_top", "offset": 0.0, "override": True}},
        )
        from fcam import area_adaptive as aa
        orig = aa.available
        try:
            aa.available = lambda: False  # type: ignore
            res = tpv.generate_operation(op)
        finally:
            aa.available = orig
        self.assertTrue(res["ok"], res.get("error"))
        self.assertEqual(res.get("cavities"), 1, res)
        self.assertEqual(res.get("islands"), 1, res)
        cuts = [m for m in res["moves"] if m["type"] == "cut"]
        self.assertTrue(cuts)
        # Modelo em WCS = x ±20, y ±15. O percurso externo fica fora da peça+R3.
        for m in cuts:
            x, y = abs(float(m["x"])), abs(float(m["y"]))
            self.assertTrue(x >= 22.0 or y >= 17.0, m)

    def test_adaptive_contour_groups_can_use_mixed_sides(self):
        model_shape = Part.makeBox(40.0, 30.0, 10.0)
        top_ref = None
        for i, face in enumerate(model_shape.Faces):
            c = face.CenterOfMass
            if abs(c.z - 10.0) < 1e-5 and face.normalAt(0, 0).z > 0.99:
                top_ref = ["Peca", f"Face{i + 1}"]
                break
        self.assertIsNotNone(top_ref)
        job, setup, tool = self._make_setup(model_shape, stock=(56.0, 46.0, 12.0), side=8.0)
        op = self._adaptive(job, setup, tool, {
            "contour": {"refs": [top_ref]},
            "adaptive_contours": [
                {"refs": [top_ref], "side": "inside"},
                {"refs": [top_ref], "side": "outside"},
            ],
        })
        params = op.Proxy.get_parameters(op)
        ctx = tpv.stock_context_for_setup(setup)
        heights = opp.resolved_heights(params, ctx, setup)
        regions, _warnings = tpv._pocket_geometry(op, self.doc, params, ctx, heights)
        self.assertEqual(len(regions), 2)
        self.assertFalse(regions[0]["islands"])
        self.assertEqual(len(regions[1]["islands"]), 1)

    def test_adaptive_direction_forced_to_climb(self):
        base = Part.makeBox(80.0, 50.0, 10.0)
        pocket = Part.makeBox(30.0, 20.0, 5.0, App.Vector(25.0, 15.0, 5.0))
        shape = base.cut(pocket)
        floor_ref = None
        for i, face in enumerate(shape.Faces):
            c = face.CenterOfMass
            if abs(c.z - 5.0) < 1e-5 and face.normalAt(0, 0).z > 0.99 and face.Area < 700.0:
                floor_ref = ["Peca", f"Face{i + 1}"]
                break
        self.assertIsNotNone(floor_ref)
        job, setup, tool = self._make_setup(shape, stock=(90.0, 60.0, 12.0), side=5.0)
        from fcam import area_adaptive as aa
        orig = aa.available
        try:
            aa.available = lambda: False  # type: ignore
            res_climb = tpv.generate_operation(self._adaptive(job, setup, tool, {
                "contour": {"refs": [floor_ref]}, "boundary_side": "inside", "direction": "climb",
            }))
            res_conv = tpv.generate_operation(self._adaptive(job, setup, tool, {
                "contour": {"refs": [floor_ref]}, "boundary_side": "inside", "direction": "conventional",
            }))
        finally:
            aa.available = orig
        self.assertTrue(res_climb["ok"] and res_conv["ok"], (res_climb.get("error"), res_conv.get("error")))
        key = lambda r: [(m["type"], round(float(m["x"]), 4), round(float(m["y"]), 4), round(float(m["z"]), 4))
                         for m in r["moves"]]
        self.assertEqual(key(res_climb), key(res_conv))


if __name__ == "__main__":
    unittest.main()
