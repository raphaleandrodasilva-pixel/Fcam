"""Dialetos ISO (Mitsubishi/Mazak/Siemens ISO/Okuma), opções do usuário e Klartext."""

import os
import tempfile
import unittest

from fcam import post, post_heidenhain, post_profiles as pp


def _n(v, d=3):
    return post._num(float(v), d)


HOLES = {"cycle": "tap", "hole_list": [
    {"x": -40.0, "y": -20.0, "top_z": -1.0, "bottom_z": -21.0, "r_z": 5.0},
    {"x": 40.0, "y": 20.0, "top_z": -1.0, "bottom_z": -21.0, "r_z": 5.0},
]}
PARAMS = {"passes": {"drill_return_plane": "G99", "peck_depth": 3.0}}
TAP = {"pitch": 1.25}


def _cycle(profile_id, data=HOLES, tool=TAP):
    return post._drill_cycle_lines(dict(data), PARAMS, tool, rpm=800, feed_rate=100, plunge_feed=100,
                                   clearance=10.0, retract=5.0, heights={}, n=_n,
                                   profile=pp.get_profile(profile_id))


class DialectCycleTest(unittest.TestCase):
    def test_tap_per_dialect(self):
        fanuc = _cycle("fanuc")
        self.assertIn("M29 S800", fanuc)
        self.assertIn("G99 G84 X-40 Y-20 Z-21 R5 F1000", fanuc)
        mitsu = _cycle("mitsubishi")
        self.assertFalse(any(l.startswith("M29") for l in mitsu))
        self.assertIn("G99 G84 X-40 Y-20 Z-21 R5 ,R1 F1.25", mitsu)
        mazak = _cycle("mazak_eia")
        self.assertIn("G99 G84 X-40 Y-20 Z-21 R5 H100 F1.25", mazak)
        self.assertIn("M29 S800", _cycle("siemens_iso"))
        with self.assertRaises(post.PostError):
            _cycle("okuma")

    def test_left_tap_and_fine_bore(self):
        left = _cycle("fanuc", dict(HOLES, cycle="tap_left"))
        self.assertTrue(any(" G74 " in l for l in left))
        fine = post._drill_cycle_lines(dict(HOLES, cycle="fine_bore"),
                                       {"passes": {"bore_shift": 0.3}}, {}, rpm=800, feed_rate=100,
                                       plunge_feed=100, clearance=10.0, retract=5.0, heights={}, n=_n,
                                       profile=pp.get_profile("fanuc"))
        self.assertTrue(any(" G76 " in l and "Q0.3" in l for l in fine))
        self.assertEqual(post._spindle_code("mill_drill", {"cycle": "tap_left"}, pp.get_profile("fanuc")), "M04")
        self.assertEqual(post._spindle_code("mill_drill", {"cycle": "tap_left"},
                                            pp.get_profile("heidenhain_klartext")), "M03")

    def test_heidenhain_cycles(self):
        lines = _cycle("heidenhain_klartext")
        self.assertIn("@HH CYCL DEF 207 RIGID TAPPING ~", lines)
        self.assertTrue(any("Q201=-20" in l for l in lines))
        self.assertTrue(any("Q203=-1" in l for l in lines))
        self.assertTrue(any("Q239=+1.25" in l for l in lines))
        self.assertEqual(sum(1 for l in lines if l.endswith("M99")), 2)


class FinishIsoTest(unittest.TestCase):
    BASE = ["%", "O0001 (TESTE)", "G21 G17 G40 G49 G80 G90 G94", "G00 Z10", "T03 M06", "G43 H03",
            "S1000 M03", "G55", "G01 X1 Y2 Z-1 F100", "G00 Z10", "G91 G28 Z0", "G90", "M30", "%"]

    def test_dialects(self):
        mazak = post._finish_iso(list(self.BASE), pp.get_profile("mazak_eia"))
        self.assertIn("T03 T00 M06", mazak)
        okuma = post._finish_iso(list(self.BASE), pp.get_profile("okuma"))
        self.assertIn("G56 H03", okuma)
        self.assertIn("G15 H2", okuma)
        self.assertNotIn("G91 G28 Z0", okuma)
        self.assertIn("G21 G17 G40 G80 G90 G94", okuma)
        siemens = post._finish_iso(list(self.BASE), pp.get_profile("siemens_iso"))
        self.assertEqual(siemens[0], "G291")
        self.assertNotIn("%", siemens)

    def test_user_profile_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = os.environ.get("FCAM_USER_DIR")
            os.environ["FCAM_USER_DIR"] = tmp
            try:
                from fcam import post_manager as pm
                item = pm.new_user_profile("fanuc", label="Minha máquina")
                item["options"].update({"header_lines": ["G05.1 Q1"], "footer_lines": ["M01"],
                                        "home_return": False, "line_numbers": True, "line_step": 5})
                pm.update_user_profile(item)
                prof = pp.get_profile(item["id"])
                self.assertTrue(prof["user"])
                self.assertIn(item["id"], dict(pp.choices_for_operation_type("Milling")))
                out = post._finish_iso(list(self.BASE), prof)
                self.assertEqual(out[0], "%")
                self.assertTrue(out[1].startswith("O0001"))
                self.assertEqual(out[2], "N5 G21 G17 G40 G49 G80 G90 G94")
                self.assertEqual(out[3], "N10 G05.1 Q1")
                self.assertFalse(any("G28" in l for l in out))
                self.assertIn("M01", " ".join(out))
                tree = pm.profile_tree()
                self.assertIn(item["id"], [p["id"] for p in tree["milling"]["Fanuc"]])
                pm.delete_user_profile(item["id"])
                with self.assertRaises(KeyError):
                    pp.get_profile(item["id"])
            finally:
                if old is None:
                    os.environ.pop("FCAM_USER_DIR", None)
                else:
                    os.environ["FCAM_USER_DIR"] = old


class SampleProgramTest(unittest.TestCase):
    def test_samples(self):
        from fcam import post_manager as pm
        self.assertIn("G83", pm.sample_program(pp.get_profile("fanuc")))
        self.assertIn("T01 T00 M06", pm.sample_program(pp.get_profile("mazak_eia")))
        hh = pm.sample_program(pp.get_profile("heidenhain_klartext"))
        self.assertIn("BEGIN PGM EXEMPLO MM", hh)
        self.assertIn("CYCL DEF 200 DRILLING", hh)
        g = pm.sample_program(pp.get_profile("grbl"))
        self.assertNotIn("G83", g)
        self.assertIn("M00", g)


class KlartextTranslatorTest(unittest.TestCase):
    def test_basic_blocks(self):
        tr = post_heidenhain._Translator()
        lines = ["(1. Contorno)", "G00 Z10", "T05 M06", "G43 H05", "S3000 M03", "M08", "G54",
                 "G00 X0 Y0 Z10", "G01 X0 Y0 Z-2 F200", "G41 D05", "G01 X10 Y0 Z-2 F500",
                 "G02 X20 Y0 Z-2 I5 J0 F500", "G03 X30 Y0 Z-3 I5 J0 F500", "G04 P500",
                 "G18 G02 X40 Y0 Z-3 I5 K0 F500", "G17", "G40", "G00 Z10", "M09", "M05"]
        tr.feed(lines, post_heidenhain._rpm_hints(lines))
        b = tr.blocks
        self.assertIn("TOOL CALL 5 Z S3000", b)
        self.assertIn("L X+0 Y+0 R0 FMAX M3 M8", b)
        self.assertIn("L X+10 RL F500", b)
        self.assertIn("CC X+15 Y+0", b)
        self.assertIn("C X+20 Y+0 DR- F500", b)
        self.assertIn("CP IPA+180 IZ-1 DR+ F500", b)
        self.assertIn("CYCL DEF 9.1 DWELL 0.5", b)
        self.assertTrue(any(x.startswith("L Z+10 R0 FMAX") and x.endswith("M9 M5") for x in b))
        with self.assertRaises(post.PostError):
            post_heidenhain._Translator().feed(["G65 P9000"], {})


if __name__ == "__main__":
    unittest.main()


class FactoryOverrideTest(unittest.TestCase):
    """Edição direta de itens de fábrica (pós e ferramentas) e restauração."""

    def setUp(self):
        import tempfile
        self._old = os.environ.get("FCAM_USER_DIR")
        self._tmp = tempfile.mkdtemp(prefix="fcam_factory_")
        os.environ["FCAM_USER_DIR"] = self._tmp

    def tearDown(self):
        import shutil
        if self._old is None:
            os.environ.pop("FCAM_USER_DIR", None)
        else:
            os.environ["FCAM_USER_DIR"] = self._old
        shutil.rmtree(self._tmp, ignore_errors=True)
        from fcam import library
        library.reset_shared_catalog()

    def test_post_override_and_restore(self):
        from fcam import post_manager as pm
        pm.update_user_profile({"id": "fanuc", "base": "fanuc", "override": True,
                                "label": "Fanuc da célula 2",
                                "options": {"line_numbers": True, "home_return": False}})
        prof = pp.get_profile("fanuc")
        self.assertTrue(prof["overridden"])
        self.assertFalse(prof["user"])
        self.assertEqual(prof["label"], "Fanuc da célula 2")
        self.assertTrue(pp.is_overridden("fanuc"))
        sample = pm.sample_program(prof)
        self.assertIn("N10 ", sample)
        self.assertNotIn("G28", sample)
        self.assertTrue(pp.restore_builtin("fanuc"))
        self.assertFalse(pp.get_profile("fanuc").get("overridden"))
        self.assertNotIn("N10 ", pm.sample_program(pp.get_profile("fanuc")))

    def test_restore_libraries_keeps_user_items(self):
        from fcam import factory, library
        from fcam import post_manager as pm
        pm.update_user_profile({"id": "grbl", "base": "grbl", "override": True, "label": "X"})
        own = pm.new_user_profile("fanuc", label="Minha")
        library.reset_shared_catalog()
        cat = library.shared_catalog()
        tool = cat.all_tools()[0]
        tool["name"] = tool["name"] + " editada"
        cat.update(tool["id"], tool)
        self.assertTrue(cat.is_overridden(tool["id"]))
        res = factory.restore_libraries(tools=True, posts=True)
        self.assertEqual(res["posts"], 1)
        self.assertEqual(res["tools"], 1)
        self.assertTrue(res["backup"] and os.path.exists(res["backup"]))
        self.assertFalse(pp.get_profile("grbl").get("overridden"))
        self.assertEqual(pp.get_profile(own["id"])["label"], "Minha")
        cat2 = library.shared_catalog()
        self.assertFalse(cat2.is_overridden(tool["id"]))

    def test_factory_zip_has_starter_library(self):
        from fcam import factory
        self.assertTrue(factory.FACTORY_ZIP.exists())
        self.assertIn('"tools"', factory.factory_starter_text() or "")


class FagorAndDwellTest(unittest.TestCase):
    def test_fagor_sample(self):
        from fcam import post_manager as pm
        txt = pm.sample_program(pp.get_profile("fagor_8065"))
        self.assertIn("%FCAM1234", txt)
        self.assertIn("G71 G17", txt)
        self.assertNotIn("G43", txt)
        self.assertNotIn("G28", txt)
        self.assertNotIn("G83", txt)          # pica-pau expandido
        self.assertNotRegex(txt, r"(?m)^%$")

    def test_fagor_g81_and_dwell(self):
        n = lambda v, d=3: post._num(float(v), d)  # noqa: E731
        holes = {"cycle": "drill", "hole_list": [{"x": 1, "y": 2, "top_z": 0, "bottom_z": -10, "r_z": 3},
                                                   {"x": 5, "y": 2, "top_z": 0, "bottom_z": -10, "r_z": 3}]}
        lines = post._drill_cycle_lines(holes, {"passes": {}}, {}, rpm=1000, feed_rate=100, plunge_feed=80,
                                        clearance=20, retract=3, heights={}, n=n,
                                        profile=pp.get_profile("fagor_8065"))
        self.assertIn("G99 G81 X1 Y2 Z3 I-10 F80", lines)
        self.assertIn("X5 Y2 Z3 I-10", lines)
        out = post._finish_iso(["G04 P500"], pp.get_profile("fagor_8065"))
        self.assertEqual(out, ["G04 K0.5"])

    def test_dwell_seconds_for_grbl_and_linuxcnc(self):
        for pid in ("grbl", "linuxcnc"):
            self.assertEqual(post._finish_iso(["G04 P1500"], pp.get_profile(pid)), ["G04 P1.5"], pid)
        self.assertEqual(post._finish_iso(["G04 P1500"], pp.get_profile("fanuc")), ["G04 P1500"])


_LATHE = "\n".join(["%", "O1001 (PECA)", "G21 G18 G40 G80 G99", "G28 U0 W0", "T0302", "G54",
                    "G50 S3000", "G96 S200 M03", "G01 X20 Z-5 F0.2", "G04 P500", "M05",
                    "G28 U0 W0", "M30", "%"]) + "\n"


class LatheWireDialectTest(unittest.TestCase):
    def test_lathe_profiles_are_turning(self):
        for pid in ("siemens_iso_lathe", "mazak_eia_lathe", "okuma_lathe", "fagor_8065_lathe"):
            self.assertTrue(pp.profile_supports_setup(pp.get_profile(pid), "Turning"), pid)
            self.assertFalse(pp.profile_supports_setup(pp.get_profile(pid), "Milling"), pid)
        self.assertTrue(pp.profile_supports_setup(pp.get_profile("agiecharmilles_cut"), "Wire"))

    def test_fanuc_lathe_unchanged(self):
        self.assertEqual(post._finish_lathe(_LATHE, pp.get_profile("fanuc")), _LATHE)

    def test_okuma_lathe(self):
        out = post._finish_lathe(_LATHE, pp.get_profile("okuma_lathe")).splitlines()
        self.assertIn("G21 G18 G40 G95", out)
        self.assertIn("T020302", out)
        self.assertIn("G04 F0.5", out)
        self.assertNotIn("G54", out)
        self.assertNotIn("G28 U0 W0", out)

    def test_fagor_lathe(self):
        out = post._finish_lathe(_LATHE, pp.get_profile("fagor_8065_lathe")).splitlines()
        self.assertEqual(out[0], "%FCAM1001")
        self.assertIn("G71 G18 G40 G80 G95", out)
        self.assertIn("T3 D2", out)
        self.assertIn("G192 S3000", out)
        self.assertIn("G04 K0.5", out)
        self.assertNotIn("G28 U0 W0", out)

    def test_siemens_lathe(self):
        out = post._finish_lathe(_LATHE, pp.get_profile("siemens_iso_lathe")).splitlines()
        self.assertEqual(out[0], "G291")
        self.assertIn("G04 X0.5", out)

    def test_g76_blocked_on_okuma_and_fagor(self):
        text = _LATHE.replace("M05", "G76 P010060 Q100 R0.05\nM05")
        for pid in ("okuma_lathe", "fagor_8065_lathe"):
            with self.assertRaises(post.PostError):
                post._finish_lathe(text, pp.get_profile(pid))
        self.assertIn("G76 P010060", post._finish_lathe(text, pp.get_profile("siemens_iso_lathe")))

    def test_wire_taper_limit(self):
        prof = pp.get_profile("agiecharmilles_cut")
        ok = "%\nO0001 (F)\nG51 A12.5\nG50\nM30\n%\n"
        self.assertIn("G51 A12.5", post._finish_wire(ok, prof))
        with self.assertRaises(post.PostError):
            post._finish_wire(ok.replace("A12.5", "A35"), prof)
        self.assertIn("G51 A35", post._finish_wire(ok.replace("A12.5", "A35"), pp.get_profile("fanuc")))

    def test_sample_programs_lathe_and_wire(self):
        from fcam import post_manager as pm
        fanuc_t = pm.sample_program(pp.get_profile("fanuc"), "turning")
        self.assertIn("G76 X22.16", fanuc_t)
        self.assertIn("G28 U0 W0", fanuc_t)
        oku = pm.sample_program(pp.get_profile("okuma_lathe"))
        self.assertIn("T010101", oku)
        self.assertNotIn("Prévia indisponível", oku)
        self.assertIn("G192 S3000", pm.sample_program(pp.get_profile("fagor_8065_lathe")))
        wire = pm.sample_program(pp.get_profile("agiecharmilles_cut"))
        self.assertIn("G51 A1.5", wire)
        self.assertIn("M60", pm.sample_program(pp.get_profile("fanuc"), "wire"))
