"""P4: dados de corte (Vc, fz, rpm, avanço, ap/ae), presets de torno e histórico."""
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from fcam import cutting_data as cd  # noqa: E402
from fcam import models  # noqa: E402


def mill(d=10.0, z=4, flute=25.0, rows=None):
    t = models.empty_tool("flat_end_mill")
    t.update({"name": f"Fresa Ø{d:g}", "diameter": d, "flutes": z, "flute_length": flute,
              "cutting_data": rows or []})
    return models.normalize_tool(t)


class CuttingDataTest(unittest.TestCase):
    def test_formulas(self):
        self.assertAlmostEqual(cd.rpm_from_vc(100.0, 10.0), 1000 * 100 / (math.pi * 10), places=6)
        self.assertAlmostEqual(cd.vc_from_rpm(cd.rpm_from_vc(250.0, 6.0), 6.0), 250.0, places=6)
        self.assertEqual(cd.chip_thinning_factor(5.0, 10.0), 1.0)          # ae = D/2
        self.assertAlmostEqual(cd.chip_thinning_factor(1.0, 10.0), 10 / (2 * math.sqrt(9.0)), places=6)
        self.assertEqual(cd.chip_thinning_factor(0.01, 10.0), 2.0)         # limite

    def test_catalog_recommendation_steel(self):
        r = cd.recommend(mill(), "mild_steel", "rough")
        self.assertEqual(r["source"], "catálogo")
        # Vc 180 m/min em Ø10 => 5730 rpm; fz = 0,005·10 = 0,05; F = 5730·0,05·4 ≈ 1146.
        self.assertEqual(r["rpm"], round(1000 * 180 / (math.pi * 10)))
        self.assertAlmostEqual(r["fz"], 0.05, places=4)
        self.assertAlmostEqual(r["feed"], round(r["rpm"] * 0.05 * 4), delta=1)
        self.assertAlmostEqual(r["ap"], 0.5 * 10 * 0.8, places=2)
        self.assertAlmostEqual(r["ae"], 5.0, places=2)
        # HSS: Vc 30% da do metal duro.
        hss = cd.recommend(mill(), "mild_steel", "rough", tool_material="hss")
        self.assertAlmostEqual(hss["rpm"] / r["rpm"], 0.3, delta=0.01)

    def test_adaptive_chip_thinning_and_limits(self):
        r = cd.recommend(mill(flute=12.0), "aluminium_6061", "adaptive", max_rpm=12000)
        self.assertEqual(r["rpm"], 12000)                     # Vc 440 => 14000 rpm, limitado
        self.assertTrue(any("limitada" in n for n in r["notes"]))
        self.assertEqual(r["ap"], 12.0)                       # 2·D limitado ao corte
        self.assertGreater(r["fz"], 0.08)                     # fz 0,08 × afinamento
        self.assertLess(r["vc"], 440.0)

    def test_tool_row_wins(self):
        t = mill(rows=[{"material": "mild_steel", "rpm": 3000, "feed_per_tooth": 0.03}])
        r = cd.recommend(t, "mild_steel", "rough")
        self.assertEqual(r["source"], "ferramenta")
        self.assertEqual(r["rpm"], 3000)
        self.assertAlmostEqual(r["feed"], 3000 * 0.03 * 4, delta=1)
        row = cd.cutting_row(mill(), "brass", "finish")
        self.assertEqual(row["material"], "brass")
        self.assertGreater(row["rpm"], 0)
        with self.assertRaises(ValueError):
            cd.recommend(mill(), "unobtainium")

    def test_turning_and_presets(self):
        r = cd.recommend_turning("mild_steel", "rough", diameter=50.0, max_rpm=2500)
        self.assertEqual(r["vc"], 220.0)
        self.assertEqual(r["feed_per_rev"], 0.25)
        self.assertEqual(r["rpm_at_diameter"], round(1000 * 220 / (math.pi * 50)))
        t = cd.lathe_tool_from_preset("cnmg_ext_rough", number=3)
        self.assertEqual(t["type"], "lathe_external")
        self.assertEqual(t["corner_radius"], 0.8)
        self.assertEqual(t["tip_orientation"], 3)
        self.assertEqual(t["number"], 3)
        self.assertEqual(t["cutting_data"][0]["speed_mode"], "css")
        g = cd.lathe_tool_from_preset("groove_3mm")
        self.assertEqual(g["width"], 3.0)
        self.assertEqual(models.validate_tool(g), [])
        for pid in cd.LATHE_PRESETS:
            self.assertEqual(models.validate_tool(cd.lathe_tool_from_preset(pid)), [], pid)

    def test_usage_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "usage.json"
            t = mill()
            t["id"] = "t-1"
            self.assertEqual(cd.usage_summary(t, path=path)["uses"], 0)
            cd.record_usage(t, operation_kind="mill_pocket_2d", material="mild_steel", rpm=5000,
                            feed=900, cut_seconds=120, cut_length=1500, path=path)
            cd.record_usage(t, operation_kind="mill_contour_2d", material="mild_steel", cut_seconds=60,
                            cut_length=500, path=path)
            s = cd.usage_summary(t, path=path)
            self.assertEqual(s["uses"], 2)
            self.assertEqual(s["cut_minutes"], 3.0)
            self.assertEqual(s["cut_length_m"], 2.0)
            self.assertEqual(s["materials"], {"mild_steel": 2})
            self.assertEqual(s["last"]["operation"], "mill_contour_2d")


if __name__ == "__main__":
    unittest.main()
