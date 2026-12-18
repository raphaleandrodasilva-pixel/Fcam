import json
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
from fcam import links  # noqa: E402
from fcam import models  # noqa: E402
from fcam import operation_params as opp  # noqa: E402
from fcam import post  # noqa: E402
from fcam import toolpath as tpv  # noqa: E402


def _tool_data(dia=6.0, flute=30.0, shank=None, number=1):
    t = models.empty_tool("flat_end_mill")
    t.update({
        "name": "Fresa M2", "number": number, "diameter": dia, "flute_length": flute,
        "overall_length": max(80.0, flute + 20.0),
        "shank_diameter": float(shank if shank is not None else dia),
        "flutes": 2,
        "cutting_data": [{"material": "aluminium_6061", "rpm": 6000,
                          "feed_per_tooth": 0.05, "stepdown": 2.0, "stepover": 4.0,
                          "coolant": "flood"}],
    })
    return models.normalize_tool(t)


class M2BaseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.doc = App.newDocument("FcamM2Links")
        self.box = self.doc.addObject("Part::Feature", "Bloco")
        self.box.Shape = Part.makeBox(60.0, 40.0, 5.0)
        self.doc.recompute()
        self.job = camdoc.create_job(self.doc)
        self.setup = camdoc.add_setup(self.doc, self.job, model=self.box,
                                      stock=(64.0, 44.0, 10.0))
        self.setup.StockMode = "RelativeBox"
        self.setup.StockSideOffset = 2.0
        self.setup.StockTopOffset = 6.0
        self.setup.StockBottomOffset = 1.0
        self.doc.recompute()
        self.tool = camdoc.add_tool(self.doc, _tool_data(), self.job, setup=self.setup)
        params = opp.default_parameters(self.tool.Proxy.get_tool_data(self.tool),
                                        tpv.stock_context_for_setup(self.setup))
        self.op = camdoc.add_operation(self.doc, "mill_contour_2d", job=self.job,
                                       setup=self.setup, tool=self.tool, parameters=params,
                                       label="Ligações M2")
        self.origin = list(tpv.stock_context_for_setup(self.setup).values())
        ctx = tpv.stock_context_for_setup(self.setup)
        self.origin = [ctx["origin_x"], ctx["origin_y"], ctx["origin_z"]]

    def tearDown(self):
        if self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)
        self.tmp.cleanup()

    def _verify(self, moves, *, tool=None, fixture=None):
        if tool is not None:
            self.op.Tool = tool
        if fixture is not None:
            self.setup.Fixture = fixture
        return links.verify_links(self.op, {"moves": moves, "origin": self.origin})

    def _clear_corridor_moves(self):
        # Corta uma faixa y=0, z=-4 (abaixo do topo do modelo WCS=-3, mas acima
        # do fundo) e depois liga duas regiões dentro da faixa já usinada.
        return [
            {"type": "rapid", "x": -25.0, "y": 0.0, "z": 5.0},
            {"type": "plunge", "x": -25.0, "y": 0.0, "z": -4.0},
            {"type": "cut", "x": 25.0, "y": 0.0, "z": -4.0},
            {"type": "rapid", "x": -20.0, "y": 0.0, "z": -2.0},
            {"type": "rapid", "x": 20.0, "y": 0.0, "z": -2.0},
        ]


class M2LinkStatesTest(M2BaseTest):
    def test_clear_corridor_links_are_clear(self):
        rep = self._verify(self._clear_corridor_moves())
        states = [e["state"] for e in rep["links"]]
        self.assertTrue(states)
        self.assertEqual(states.count(links.UNSAFE), 0, rep["links"])
        self.assertEqual(states.count(links.UNKNOWN), 0, rep["links"])
        # Ligações após o corte da faixa são CLEAR.
        self.assertEqual(rep["states"][3], links.CLEAR, rep["links"])
        self.assertEqual(rep["states"][4], links.CLEAR, rep["links"])

    def test_wall_between_regions_is_unsafe(self):
        moves = [
            {"type": "rapid", "x": -25.0, "y": 0.0, "z": 5.0},
            {"type": "plunge", "x": -25.0, "y": 0.0, "z": -4.0},
            {"type": "cut", "x": -20.0, "y": 0.0, "z": -4.0},
            {"type": "cut", "x": -20.0, "y": 10.0, "z": -4.0},
            # Rápido baixo atravessando o bruto não cortado entre as regiões.
            {"type": "rapid", "x": 20.0, "y": 0.0, "z": -2.0},
        ]
        rep = self._verify(moves)
        self.assertEqual(rep["states"][4], links.UNSAFE, rep["links"])
        self.assertIn("stock", rep["links"][-1]["reason"])

    def test_elevated_island_in_cavity_is_unsafe(self):
        # Duas cavidades laterais (x<=-10 e x>=10) deixam uma ilha central x∈[-5,5]
        # na altura do topo; a ligação baixa atravessa a ilha.
        moves = [
            {"type": "rapid", "x": -25.0, "y": 0.0, "z": 5.0},
            {"type": "plunge", "x": -25.0, "y": 0.0, "z": -4.0},
            {"type": "cut", "x": -10.0, "y": 0.0, "z": -4.0},
            {"type": "retract", "x": -10.0, "y": 0.0, "z": 5.0},
            {"type": "rapid", "x": 10.0, "y": 0.0, "z": 5.0},
            {"type": "plunge", "x": 10.0, "y": 0.0, "z": -4.0},
            {"type": "cut", "x": 25.0, "y": 0.0, "z": -4.0},
            {"type": "rapid", "x": 20.0, "y": 0.0, "z": -2.0},
            {"type": "rapid", "x": -20.0, "y": 0.0, "z": -2.0},
        ]
        rep = self._verify(moves)
        self.assertEqual(rep["states"][8], links.UNSAFE, rep["links"])
        self.assertIn("stock", rep["links"][-1]["reason"])

    def test_fixture_declared_but_unmodeled_is_unknown_never_clear(self):
        rep = self._verify(self._clear_corridor_moves(), fixture="Morsa de precisão")
        self.assertTrue(rep["links"])
        self.assertTrue(all(e["state"] == links.UNKNOWN for e in rep["links"]), rep["links"])
        self.assertTrue(any("fixação" in w.lower() or "fixacao" in w.lower()
                            for w in rep["warnings"]), rep["warnings"])
        self.assertTrue(any("castanha" in w.lower() for w in rep["warnings"]), rep["warnings"])

    def test_long_and_short_tool_shank_collision(self):
        long_tool = camdoc.add_tool(self.doc, _tool_data(flute=30.0, shank=12.0, number=2),
                                    self.job, setup=self.setup)
        short_tool = camdoc.add_tool(self.doc, _tool_data(flute=1.0, shank=12.0, number=3),
                                     self.job, setup=self.setup)
        rep_long = self._verify(self._clear_corridor_moves(), tool=long_tool)
        rep_short = self._verify(self._clear_corridor_moves(), tool=short_tool)
        self.assertEqual(rep_long["states"][4], links.CLEAR, rep_long["links"])
        self.assertEqual(rep_short["states"][4], links.UNSAFE, rep_short["links"])
        self.assertIn("shank", rep_short["links"][-1]["reason"])

    def test_missing_geometry_is_unknown(self):
        # Setup sem modelo: não há peça/bruto para provar ausência de colisão.
        setup2 = camdoc.add_setup(self.doc, self.job, stock=(64.0, 44.0, 10.0))
        tool2 = camdoc.add_tool(self.doc, _tool_data(number=4), self.job, setup=setup2)
        params = opp.default_parameters(tool2.Proxy.get_tool_data(tool2),
                                        tpv.stock_context_for_setup(setup2))
        op2 = camdoc.add_operation(self.doc, "mill_contour_2d", job=self.job,
                                   setup=setup2, tool=tool2, parameters=params)
        rep = links.verify_links(op2, {"moves": self._clear_corridor_moves(),
                                       "origin": [0.0, 0.0, 0.0]})
        self.assertTrue(rep["links"])
        self.assertTrue(all(e["state"] == links.UNKNOWN for e in rep["links"]), rep["links"])
        # UNKNOWN nunca é promovido a CLEAR e o modo estrito bloqueia no pós.
        with self.assertRaises(links.LinkSafetyError):
            links.validate_for_post(op2, {"moves": self._clear_corridor_moves(),
                                          "origin": [0.0, 0.0, 0.0]}, strict_unknown=True)

    def test_retraction_policy_does_not_reduce_without_clear_proof(self):
        moves = self._clear_corridor_moves()
        params = opp.merge_parameters(self.op.Proxy.get_parameters(self.op))
        params["linking"].update({"retract_policy": "minimal", "safe_distance": 1.5})
        # Insere um retract no nível configurado e um corte seguinte; com a faixa
        # limpa, a política pode reduzir somente porque as ligações ficam CLEAR.
        m2 = list(moves)
        m2.insert(3, {"type": "retract", "x": 20.0, "y": 0.0, "z": 5.0})
        m2.insert(4, {"type": "rapid", "x": 25.0, "y": 0.0, "z": 5.0})
        m2.append({"type": "cut", "x": -20.0, "y": 0.0, "z": -4.0})
        res = tpv._apply_link_policy(self.op, {"moves": m2, "origin": self.origin}, params)
        self.assertEqual(res["retract_policy"], "minimal")
        self.assertIn("link_counts", res)
        self.assertTrue(any(m.get("link_state") == links.CLEAR for m in res["moves"]))
        self.assertTrue(res.get("retract_policy_applied"), res.get("retract_policy_reason"))
        retracts_ok = [m for m in res["moves"] if m["type"] == "retract"]
        self.assertTrue(retracts_ok)
        self.assertLess(min(float(m["z"]) for m in retracts_ok), 5.0 - 0.1)
        # Sem geometria (UNKNOWN) a política não reduz a altura de retração.
        setup2 = camdoc.add_setup(self.doc, self.job, stock=(64.0, 44.0, 10.0))
        tool2 = camdoc.add_tool(self.doc, _tool_data(number=5), self.job, setup=setup2)
        params2 = opp.default_parameters(tool2.Proxy.get_tool_data(tool2),
                                         tpv.stock_context_for_setup(setup2))
        params2["linking"].update({"retract_policy": "minimal", "safe_distance": 1.5})
        op2 = camdoc.add_operation(self.doc, "mill_contour_2d", job=self.job,
                                   setup=setup2, tool=tool2, parameters=params2)
        res2 = tpv._apply_link_policy(op2, {"moves": m2, "origin": [0.0, 0.0, 0.0]}, params2)
        self.assertFalse(res2.get("retract_policy_applied"))
        self.assertIn("UNKNOWN", res2.get("retract_policy_reason", ""))
        retracts = [m for m in res2["moves"] if m["type"] == "retract"]
        self.assertTrue(retracts and all(abs(float(m["z"]) - 5.0) < 1e-6 for m in retracts))

    def test_post_blocks_unsafe_and_strict_unknown(self):
        # Gera operação real com fixture declarada antes de gerar => links UNKNOWN.
        self.setup.Fixture = "Morsa"
        refs = []
        for i, edge in enumerate(self.box.Shape.Edges):
            zs = [v.Point.z for v in edge.Vertexes]
            if zs and all(abs(z - 5.0) < 1e-6 for z in zs):
                refs.append(["Bloco", f"Edge{i + 1}"])
        self.op.Proxy.set_geometry(self.op, {"contour": {"refs": refs}})
        res = tpv.generate_operation(self.op)
        self.assertTrue(res["ok"], res.get("error"))
        counts = res.get("link_counts") or {}
        self.assertGreater(counts.get(links.UNKNOWN, 0), 0, counts)
        # Padrão: UNKNOWN é avisado e a retração conservadora é mantida.
        text = post.fanuc_gcode(self.op)
        self.assertIn("G01", text)
        with self.assertRaises(post.PostError) as ctx:
            post.fanuc_gcode(self.op, strict_links=True)
        self.assertIn("unknown", str(ctx.exception).lower())
        # UNSAFE sempre bloqueia o pós.
        self.setup.Fixture = ""
        data = tpv.operation_toolpath(self.op)
        data["moves"][-1] = {"type": "rapid", "x": 0.0, "y": 0.0, "z": -4.0}
        self.op.ToolpathJson = json.dumps(data)
        with self.assertRaises(post.PostError) as ctx2:
            post.fanuc_gcode(self.op)
        self.assertIn("unsafe", str(ctx2.exception).lower())
