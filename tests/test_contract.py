"""Contrato das estratégias: registro, entrada padronizada e normalização."""

import os
import sys
import unittest

ROOT = os.environ.get("FCAM_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from fcam import operations  # noqa: E402
from fcam.toolpath import contract as C  # noqa: E402
from fcam.toolpath.errors import ToolpathError  # noqa: E402


class ContractTest(unittest.TestCase):
    def test_every_milling_kind_has_a_strategy(self):
        kinds = [k for k, v in operations.OP_TYPES.items() if v.get("family") == "milling"]
        self.assertTrue(kinds)
        for k in kinds:
            fn = C.strategy_for(k)
            self.assertTrue(callable(fn), k)
        # Torno e fio: despachantes da família.
        self.assertEqual(C.strategy_for("lathe_face").__name__, "generate_lathe")
        self.assertEqual(C.strategy_for("wire_contour").__name__, "generate_wire_toolpath")

    def test_unknown_kind_is_clear_error(self):
        with self.assertRaises(ToolpathError):
            C.strategy_for("mill_nao_existe")

    def test_normalize_fills_standard_fields(self):
        res = C.normalize_result("mill_x", {"moves": [{"type": "cut", "x": 1, "y": "2", "z": 0}],
                                            "passes": "3", "warnings": None, "levels": [0, "-1", None]})
        self.assertEqual(res["kind"], "mill_x")
        self.assertEqual(res["passes"], 3)
        self.assertEqual(res["cut_length"], 0.0)
        self.assertEqual(res["warnings"], [])
        self.assertEqual(res["levels"], [0.0, -1.0])
        self.assertEqual(res["moves"][0]["y"], 2.0)
        self.assertEqual(res["contract"], 1)

    def test_structure_errors(self):
        for bad in (None, [], {"moves": None}, {"moves": [{"x": 1}]},
                    {"moves": [{"type": "cut", "x": "abc"}]}):
            with self.assertRaises(ToolpathError) as cm:
                C.normalize_result("mill_x", bad)
            self.assertIn("E_CONTRACT", str(cm.exception))

    def test_unknown_move_type_is_warning(self):
        res = C.normalize_result("mill_x", {"moves": [{"type": "teleporte", "x": 0, "y": 0, "z": 0}]})
        self.assertTrue(any("W_CONTRACT_TYPE" in w and "teleporte" in w for w in res["warnings"]))


if __name__ == "__main__":
    unittest.main()
