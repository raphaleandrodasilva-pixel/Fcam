import copy
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from fcam import models  # noqa: E402


class ModelsTest(unittest.TestCase):
    def test_normalize_ball_sets_radius(self):
        tool = models.normalize_tool({"name": "Bola", "type": "ball_end_mill", "diameter": 8.0, "corner_radius": 0.2})
        self.assertEqual(tool["corner_radius"], 4.0)
        self.assertEqual(models.validate_tool(tool), [])

    def test_normalize_non_mill_drops_corner_radius(self):
        tool = models.normalize_tool({"name": "Broca", "type": "drill", "diameter": 5.0, "corner_radius": 2.0})
        self.assertEqual(tool["corner_radius"], 0.0)

    def test_validation_required_fields(self):
        tool = models.empty_tool()
        tool["name"] = "  "
        tool["number"] = 0
        tool["diameter"] = 0.0
        errors = models.validate_tool(tool)
        self.assertTrue(any("nome" in e.lower() for e in errors))
        self.assertTrue(any("número" in e.lower() for e in errors))
        self.assertTrue(any("diâmetro" in e.lower() for e in errors))

    def test_validation_geometry_limits(self):
        tool = models.empty_tool()
        tool["name"] = "X"
        tool["diameter"] = 10.0
        tool["corner_radius"] = 6.0
        self.assertTrue(any("raio de canto" in e.lower() for e in models.validate_tool(tool)))

        tool = models.empty_tool()
        tool["name"] = "X"
        tool["flute_length"] = 80.0
        tool["overall_length"] = 50.0
        self.assertTrue(any("comprimento de corte" in e.lower() for e in models.validate_tool(tool)))

    def test_validation_tap_pitch_and_neck(self):
        tap = models.empty_tool("tap")
        tap["name"] = "Macho"
        tap["pitch"] = 0.0
        self.assertTrue(any("passo" in e.lower() for e in models.validate_tool(tap)))

        mill = models.empty_tool("flat_end_mill")
        mill["name"] = "Fresa"
        mill["neck_diameter"] = 12.0
        mill["neck_length"] = 10.0
        self.assertTrue(any("pescoço" in e.lower() for e in models.validate_tool(mill)))

        mill["neck_diameter"] = 5.0
        mill["neck_length"] = 0.0
        self.assertTrue(any("pescoço" in e.lower() for e in models.validate_tool(mill)))

    def test_unique_checks_name_and_number(self):
        a = {"name": "Fresa A", "number": 2, "id": "a"}
        b = {"name": "fresa a", "number": 2, "id": "b"}
        errors = models.check_unique(b, [a])
        self.assertTrue(any("chamada" in e.lower() for e in errors))
        self.assertTrue(any("T02" in e for e in errors))
        # ignore_id igual ao id da própria ferramenta não deve acusar nada contra si.
        self.assertEqual(models.check_unique({"name": "Fresa A", "number": 2, "id": "a"}, [a]), [])
        # ignore_id de outra ferramenta continua comparando com a que está na lista.
        self.assertEqual(len(models.check_unique(b, [a], ignore_id="outra")), 2)

    def test_tool_warnings(self):
        tool = models.empty_tool()
        tool["name"] = "Fresa"
        self.assertTrue(any("dados de corte" in w.lower() for w in models.tool_warnings(tool)))


if __name__ == "__main__":
    unittest.main()
