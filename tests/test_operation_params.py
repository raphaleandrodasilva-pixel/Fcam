import os
import sys
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from fcam import operation_params as op  # noqa: E402
from fcam import models  # noqa: E402


def sample_tool():
    tool = models.empty_tool("flat_end_mill")
    tool.update({
        "name": "Fresa Ø10", "number": 2, "diameter": 10.0, "flute_length": 25.0,
        "overall_length": 75.0, "shank_diameter": 10.0, "flutes": 4,
        "cutting_data": [{"material": "aluminium_6061", "rpm": 8000, "feed_per_tooth": 0.05,
                          "stepdown": 2.5, "stepover": 5.0, "coolant": "flood"}],
    })
    return models.normalize_tool(tool)


class OperationParamsTest(unittest.TestCase):
    def test_defaults_and_groups(self):
        params = op.default_parameters()
        self.assertEqual(set(params), {"geometry", "cutting", "heights", "passes", "linking"})
        self.assertEqual(op.validate_parameters(params, require_tool=False), [])
        self.assertEqual(params["linking"]["lead_in_type"], "arc")
        self.assertEqual(params["linking"]["ramp_type"], "linear")
        self.assertFalse(params["linking"]["lead_out_same_as_in"])

        tool = sample_tool()
        params = op.default_parameters(tool)
        self.assertEqual(params["cutting"]["preset"], "Alumínio 6061")
        self.assertEqual(params["cutting"]["rpm"], 8000)
        self.assertEqual(params["cutting"]["feed_per_tooth"], 0.05)
        self.assertEqual(params["passes"]["max_stepdown"], 2.5)
        self.assertEqual(params["passes"]["stepover"], 5.0)
        self.assertEqual(params["linking"]["helix_diameter"], 8.0)
        self.assertGreater(params["cutting"]["plunge_feed"], 0.0)
        self.assertGreater(params["cutting"]["ramp_feed"], 0.0)

    def test_merge_legacy_format(self):
        legacy = {
            "cutting": {"rpm": 5000, "feed_per_tooth": 0.03, "stepdown": 1.5, "stepover": 4.0,
                        "stock_to_leave": 0.2, "coolant": "mist"},
            "heights": {"clearance": 12.0, "rapid": 5.0, "feed": 1.0, "top": 0.0, "bottom": -10.0},
            "passes": {"finish_passes": 2},
            "linking": {"lead_in_type": "line", "ramp_type": "zigzag"},
        }
        params = op.merge_parameters(legacy)
        self.assertEqual(params["cutting"]["rpm"], 5000)
        self.assertEqual(params["passes"]["max_stepdown"], 1.5)
        self.assertEqual(params["passes"]["stepover"], 4.0)
        self.assertEqual(params["passes"]["stock_to_leave_radial"], 0.2)
        self.assertEqual(params["passes"]["stock_to_leave_axial"], 0.2)
        self.assertEqual(params["passes"]["finish_passes"], 2)
        self.assertEqual(params["heights"]["clearance"], {"from": "clearance_plane", "offset": 12.0, "override": True})
        self.assertEqual(params["heights"]["bottom"], {"from": "model_bottom", "offset": -10.0, "override": True})
        self.assertEqual(params["linking"]["lead_in_type"], "line")
        self.assertEqual(params["linking"]["ramp_type"], "zigzag")
        self.assertEqual(op.validate_parameters(params, require_tool=False), [])

    def test_heights_inherited_from_setup_and_override(self):
        setup = types.SimpleNamespace(DefaultHeightsJson=op.heights_to_setup_json({
            "clearance": {"from": "clearance_plane", "offset": 15.0},
            "retract": {"from": "stock_top", "offset": 7.0},
            "feed": {"from": "stock_top", "offset": 2.0},
            "top": {"from": "model_top", "offset": 1.0},
            "bottom": {"from": "model_bottom", "offset": -1.0},
        }))
        params = op.default_parameters()
        self.assertTrue(all(not params["heights"][k]["override"] for k in op.DEFAULT_PARAMETERS["heights"]))
        ctx = op.default_stock_context(20.0)
        self.assertEqual(op.heights_from_setup(setup)["clearance"], {"from": "clearance_plane", "offset": 15.0})
        levels = op.resolved_heights(params, ctx, setup)
        self.assertEqual(levels, {"clearance": 15.0, "retract": 7.0, "feed": 2.0, "top": 1.0, "bottom": -21.0})
        self.assertEqual(op.validate_parameters(params, None, ctx, require_tool=False, setup=setup), [])
        # Override do fundo só nesta operação; as demais alturas continuam herdando.
        params["heights"]["bottom"] = {"from": "model_bottom", "offset": -2.0, "override": True}
        levels = op.resolved_heights(params, ctx, setup)
        self.assertEqual(levels["bottom"], -22.0)
        self.assertEqual(levels["clearance"], 15.0)
        self.assertEqual(levels["top"], 1.0)
        # Voltar a herdar.
        params["heights"]["bottom"]["override"] = False
        self.assertEqual(op.resolved_heights(params, ctx, setup)["bottom"], -21.0)
        # Sem setup usa os padrões do sistema; setup sem altura inválida também.
        self.assertEqual(op.resolved_heights(params, ctx, None)["bottom"], -20.0)
        bad_setup = types.SimpleNamespace(DefaultHeightsJson="{isto não é json")
        self.assertEqual(op.heights_from_setup(bad_setup)["bottom"], {"from": "model_bottom", "offset": 0.0})
        explore = op.computed_summary(params, sample_tool(), ctx, setup=setup)
        self.assertEqual(explore["heights"]["clearance"], 15.0)
        self.assertEqual(op.validate_parameters(params, None, ctx, require_tool=False, setup=setup), [])

    def test_resolved_heights_by_reference(self):
        ctx = op.default_stock_context(20.0)
        self.assertEqual(ctx, {"stock_top": 0.0, "stock_bottom": -20.0, "model_top": 0.0, "model_bottom": -20.0})
        params = op.default_parameters()
        levels = op.resolved_heights(params, ctx)
        self.assertEqual(levels, {"clearance": 10.0, "retract": 5.0, "feed": 1.0, "top": 0.0, "bottom": -20.0})
        params["heights"]["bottom"] = {"from": "model_bottom", "offset": 1.5}
        params["heights"]["retract"] = {"from": "stock_top", "offset": 6.0}
        levels = op.resolved_heights(params, ctx)
        self.assertEqual(levels["bottom"], -18.5)
        self.assertEqual(levels["retract"], 6.0)

    def test_validation_height_order_and_fields(self):
        params = op.default_parameters()
        tool = sample_tool()
        self.assertEqual(op.validate_parameters(params, tool, op.default_stock_context(20.0)), [])

        params["heights"]["clearance"] = {"from": "clearance_plane", "offset": 3.0}
        errors = op.validate_parameters(params, tool)
        self.assertTrue(any("clearance" in e for e in errors), errors)

        params = op.default_parameters()
        params["heights"]["feed"] = {"from": "stock_top", "offset": 6.0}
        errors = op.validate_parameters(params, tool)
        self.assertTrue(any("retração" in e for e in errors), errors)

        params = op.default_parameters()
        params["heights"]["bottom"] = {"from": "model_top", "offset": 0.0}
        errors = op.validate_parameters(params, tool)
        self.assertTrue(any("topo" in e and "fundo" in e for e in errors), errors)

        params = op.default_parameters()
        params["passes"]["max_stepdown"] = 0.0
        self.assertTrue(any("profundidade" in e.lower() for e in op.validate_parameters(params, tool)))
        params["passes"]["multiple_depths"] = False
        self.assertFalse(any("profundidade" in e.lower() for e in op.validate_parameters(params, tool)))

        params = op.default_parameters()
        params["linking"]["ramp_type"] = "helix"
        params["linking"]["helix_diameter"] = 0.0
        self.assertTrue(any("hélice" in e.lower() for e in op.validate_parameters(params, tool)))
        params["linking"]["ramp_type"] = "linear"
        params["linking"]["ramp_angle"] = 60.0
        self.assertTrue(any("ângulo" in e.lower() for e in op.validate_parameters(params, tool)))
        self.assertTrue(any("ferramenta" in e.lower() for e in op.validate_parameters(op.default_parameters())))

        params = op.default_parameters()
        params["heights"]["retract"] = {"from": "referencia_inexistente", "offset": 0.0}
        self.assertTrue(any("referência inválida" in e.lower() for e in op.validate_parameters(params, tool)))


    def test_all_heights_offer_same_references_and_face_reference(self):
        sets = [set(op.HEIGHT_REFERENCES[k]) for k in op.DEFAULT_PARAMETERS["heights"]]
        self.assertTrue(all(s == sets[0] for s in sets), op.HEIGHT_REFERENCES)
        self.assertIn("clearance_plane", sets[0])
        self.assertIn("stock_top", op.HEIGHT_REFERENCES["clearance"])
        self.assertIn("model_top", op.HEIGHT_REFERENCES["clearance"])
        self.assertIn("face", op.HEIGHT_REFERENCES["clearance"])
        self.assertEqual(op.REFERENCE_LABELS["stock_top"], "Topo do bruto")
        self.assertEqual(op.REFERENCE_LABELS["stock_bottom"], "Fundo do bruto")
        # Altura por face: face_z é global; resolvida no WCS subtraindo a origem Z.
        ctx = op.default_stock_context(20.0)
        ctx["origin_z"] = 11.0
        params = op.default_parameters()
        params["heights"]["top"] = {
            "from": "face", "offset": -0.5, "override": True,
            "face_ref": ["Placa", "Face7"], "face_z": 8.0,
        }
        levels = op.resolved_heights(params, ctx)
        self.assertEqual(levels["top"], -3.5)  # (8 - 11) + (-0.5)
        self.assertEqual(op.validate_parameters(params, None, ctx, require_tool=False), [])
        # Face escolhida sem referência => erro pedindo para escolher a face.
        broken = {"from": "face", "offset": -0.5, "override": True, "face_z": 8.0}
        params["heights"]["top"] = broken
        errors = op.validate_parameters(params, None, ctx, require_tool=False)
        self.assertTrue(any("face" in e.lower() for e in errors), errors)
        params["heights"]["top"] = {
            "from": "face", "offset": -0.5, "override": True,
            "face_ref": ["Placa", "Face7"], "face_z": 8.0,
        }
        params["heights"]["bottom"] = {"from": "face", "offset": 0.0, "override": True, "face_z": 2.0}
        errors = op.validate_parameters(params, None, ctx, require_tool=False)
        self.assertTrue(any("face" in e.lower() for e in errors), errors)
        params["heights"]["bottom"]["face_ref"] = ["Placa", "Face2"]
        errors = op.validate_parameters(params, None, ctx, require_tool=False)
        self.assertEqual(errors, [])
        self.assertEqual(op.resolved_heights(params, ctx)["bottom"], -9.0)
        # Topo abaixo do fundo => erro de ordem.
        params["heights"]["top"]["face_z"] = 1.0
        errors = op.validate_parameters(params, None, ctx, require_tool=False)
        self.assertTrue(any("topo" in e.lower() and "fundo" in e.lower() for e in errors), errors)
        # Setup com altura por face é herdado e serializado.
        raw = op.heights_to_setup_json({"top": params["heights"]["top"], "bottom": params["heights"]["bottom"]})
        setup = types.SimpleNamespace(DefaultHeightsJson=raw)
        inherited = op.heights_from_setup(setup)
        self.assertEqual(inherited["top"]["from"], "face")
        self.assertEqual(inherited["top"]["face_ref"], ["Placa", "Face7"])
        self.assertEqual(inherited["top"]["face_z"], 1.0)
        self.assertNotIn("override", inherited["top"])

    def test_entry_and_exit_points_modes_and_validation(self):
        params = op.default_parameters()
        self.assertEqual(params["linking"]["entry"], {"mode": "auto", "x": 0.0, "y": 0.0, "z": 0.0})
        self.assertEqual(params["linking"]["exit"], {"mode": "auto", "x": 0.0, "y": 0.0, "z": 0.0})
        self.assertEqual(op.validate_parameters(params, require_tool=False), [])

        raw = {
            "linking": {
                "entry": {"mode": "point", "x": 12.5, "y": -4.25, "z": 3.0,
                          "ref": ["Placa", "Vertex2"], "label": "Placa · canto"},
                "exit": {"mode": "absolute", "x": -10.0, "y": 8.0, "z": 1.5},
            }
        }
        merged = op.merge_parameters(raw)
        self.assertEqual(merged["linking"]["entry"]["mode"], "point")
        self.assertEqual(merged["linking"]["entry"]["ref"], ["Placa", "Vertex2"])
        self.assertEqual(merged["linking"]["entry"]["label"], "Placa · canto")
        self.assertEqual(merged["linking"]["entry"]["x"], 12.5)
        self.assertEqual(merged["linking"]["exit"], {"mode": "absolute", "x": -10.0, "y": 8.0, "z": 1.5})
        self.assertEqual(op.validate_parameters(merged, require_tool=False), [])

        # Ponto clicado exige uma referência de ponto escolhida no modelo.
        merged["linking"]["entry"].pop("ref")
        errors = op.validate_parameters(merged, require_tool=False)
        self.assertTrue(any("ponto de entrada" in e.lower() and "ponto" in e.lower() for e in errors), errors)

        # Modo inválido e coordenada não finita são recusados.
        merged["linking"]["exit"] = {"mode": "invalido", "x": 0.0, "y": 0.0, "z": 0.0}
        errors = op.validate_parameters(merged, require_tool=False)
        self.assertTrue(any("modo do ponto de saída" in e.lower() for e in errors), errors)
        merged["linking"]["exit"] = {"mode": "absolute", "x": float("nan"), "y": 0.0, "z": 0.0}
        errors = op.validate_parameters(merged, require_tool=False)
        self.assertTrue(any("coordenada x" in e.lower() for e in errors), errors)

    def test_lead_out_same_as_in_mirrors_lead_in_type(self):
        params = op.merge_parameters({"linking": {
            "lead_in_type": "line", "lead_out_type": "arc", "lead_out_same_as_in": True,
        }})
        self.assertTrue(params["linking"]["lead_out_same_as_in"])
        self.assertEqual(params["linking"]["lead_out_type"], "line")
        self.assertEqual(op.validate_parameters(params, require_tool=False), [])
        # Desmarcada, cada lado mantém o próprio tipo.
        params = op.merge_parameters({"linking": {
            "lead_in_type": "line", "lead_out_type": "arc", "lead_out_same_as_in": False,
        }})
        self.assertFalse(params["linking"]["lead_out_same_as_in"])
        self.assertEqual(params["linking"]["lead_out_type"], "arc")
        # Legado sem a chave continua com tipos independentes.
        legacy = op.merge_parameters({"linking": {"lead_in_type": "perp", "lead_out_type": "arc"}})
        self.assertFalse(legacy["linking"]["lead_out_same_as_in"])
        self.assertEqual(legacy["linking"]["lead_out_type"], "arc")

    def test_computed_summary(self):
        tool = sample_tool()
        params = op.default_parameters(tool, op.default_stock_context(20.0))
        summary = op.computed_summary(params, tool, op.default_stock_context(20.0))
        self.assertEqual(summary["feed_rate"], 1600.0)  # 8000 * 4 * 0.05
        self.assertEqual(summary["total_depth"], 20.0)
        self.assertEqual(summary["passes"], 8)  # 20 / 2.5
        self.assertEqual(summary["warnings"], [])

        params["passes"]["multiple_depths"] = False
        self.assertEqual(op.computed_summary(params, tool)["passes"], 1)

        params = op.default_parameters(tool, op.default_stock_context(30.0))
        params["passes"]["max_stepdown"] = 30.0
        params["passes"]["stepover"] = 20.0
        summary = op.computed_summary(params, tool, op.default_stock_context(30.0))
        self.assertEqual(summary["passes"], 1)
        warnings = " ".join(summary["warnings"])
        self.assertIn("comprimento de corte", warnings)
        self.assertIn("passo lateral", warnings)

        summary_no_tool = op.computed_summary(op.default_parameters(), None)
        self.assertEqual(summary_no_tool["feed_rate"], 0.0)


class ParameterIssuesTest(unittest.TestCase):
    """Erros com o campo de origem e avisos de coerência (W_PARAM)."""

    def setUp(self):
        self.tool = models.normalize_tool(sample_tool())
        self.params = op.default_parameters(self.tool)

    def test_errors_carry_field(self):
        self.params["passes"]["stepover"] = -1.0
        self.params["linking"]["ramp_type"] = "linear"
        self.params["linking"]["ramp_angle"] = 80.0
        errors = op.validate_parameters(self.params, self.tool)
        self.assertIsInstance(errors, list)
        fields = errors.by_field()
        self.assertIn("passes.stepover", fields)
        self.assertIn("linking.ramp_angle", fields)
        self.assertEqual(len(errors.fields), len(errors))
        self.assertTrue(all(isinstance(e, str) for e in errors))
        self.assertEqual(op.validate_parameters(op.default_parameters(self.tool), self.tool), [])

    def test_height_error_field(self):
        self.params["heights"]["top"] = {"from": "stock_top", "offset": -20.0, "override": True}
        self.params["heights"]["bottom"] = {"from": "stock_top", "offset": -10.0, "override": True}
        errors = op.validate_parameters(self.params, self.tool)
        self.assertIn("heights.bottom", errors.by_field())

    def test_coherence_warnings(self):
        p = self.params
        self.assertEqual(list(op.parameter_warnings(p, self.tool, kind="mill_pocket_2d")), [])
        p["passes"]["stepover"] = 12.0                     # > Ø10
        p["passes"]["multiple_depths"] = True
        p["passes"]["max_stepdown"] = 30.0                 # > corte 25
        p["heights"]["top"] = {"from": "stock_top", "offset": 0.0, "override": True}
        p["heights"]["bottom"] = {"from": "stock_top", "offset": -40.0, "override": True}
        p["passes"]["stock_to_leave_axial"] = 50.0
        p["linking"]["ramp_type"] = "helix"
        p["linking"]["helix_diameter"] = 0.5
        p["cutting"]["rpm"] = 0
        w = op.parameter_warnings(p, self.tool, {"stock_top": 0.0, "stock_bottom": -50.0},
                                  kind="mill_pocket_2d")
        fields = w.by_field()
        for f in ("passes.stepover", "passes.max_stepdown", "heights.bottom",
                  "passes.stock_to_leave_axial", "linking.helix_diameter", "cutting.rpm"):
            self.assertIn(f, fields, list(w))
        self.assertIn("40 mm", fields["heights.bottom"][0])
        # Passo lateral não se aplica a contorno; torno/fio não recebem avisos de fresa.
        self.assertNotIn("passes.stepover", op.parameter_warnings(p, self.tool, kind="mill_contour_2d").by_field())
        self.assertEqual(list(op.parameter_warnings(p, self.tool, kind="wire_contour")), [])


if __name__ == "__main__":
    unittest.main()
