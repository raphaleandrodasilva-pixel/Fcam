import math
import os
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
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
from fcam.mill3d import base as m3base  # noqa: E402
from fcam.sim import material as simmat  # noqa: E402


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def lathe_tool_data(kind="lathe_thread_tool", number=8, nose=0.1, pitch=1.5):
    tool = models.empty_tool(kind)
    tool.update({
        "name": "Rosca E9", "number": number, "corner_radius": nose, "pitch": pitch,
        "flute_length": 60.0, "overall_length": 120.0, "shank_diameter": 20.0, "flutes": 1,
        "cutting_data": [{
            "material": "mild_steel", "rpm": 1200, "feed_per_tooth": 0.05,
            "stepdown": 2.0, "stepover": 0.0, "coolant": "flood",
            "surface_speed": 180.0, "feed_per_rev": 0.2, "max_rpm": 2500,
            "depth_of_cut": 2.0, "speed_mode": "css",
        }],
    })
    return models.normalize_tool(tool)


class E9AddonPackageTest(unittest.TestCase):
    def test_e9_package_license_and_readme(self):
        root_dir = Path(ROOT)
        pkg = root_dir / "package.xml"
        self.assertTrue(pkg.is_file())
        tree = ET.parse(pkg)
        root = tree.getroot()
        self.assertEqual(_local(root.tag), "package")
        self.assertEqual(root.attrib.get("format"), "1")
        self.assertIn("Package_Metadata", root.tag)
        fields = {}
        workbench = {}
        content = [c for c in root if _local(c.tag) == "content"]
        self.assertTrue(content)
        for child in root:
            fields[_local(child.tag)] = (child.text or "").strip()
        for item in content[0]:
            if _local(item.tag) == "workbench":
                workbench = {_local(c.tag): (c.text or "").strip() for c in item}
        import fcam
        self.assertEqual(fields.get("name"), "FCam")
        self.assertEqual(fields.get("version"), fcam.__version__)
        self.assertEqual(fields.get("license"), "LGPL-2.1-or-later")
        self.assertEqual(workbench.get("name"), "FCam")
        self.assertEqual(workbench.get("subdirectory"), "./")
        icon = workbench.get("icon") or fields.get("icon")
        self.assertTrue((root_dir / str(icon)).is_file(), icon)
        lic_elem = next(c for c in root if _local(c.tag) == "license")
        lic_file = lic_elem.attrib.get("file", "")
        self.assertEqual(lic_file, "LICENSE")
        lic_text = (root_dir / lic_file).read_text(encoding="utf-8")
        self.assertIn("GNU LESSER GENERAL PUBLIC LICENSE", lic_text)
        self.assertIn("Version 2.1", lic_text)
        # README com capturas reais existentes e limitações declaradas.
        readme = (root_dir / "README.md").read_text(encoding="utf-8")
        for cap in ("adaptive_ferramenta.png", "operacoes_2d.png", "adaptive_topo.png",
                    "preferencias_fcam.png", "proposta_painel_simulacao.png"):
            self.assertIn(cap, readme)
            self.assertTrue((root_dir / "docs" / "capturas" / cap).is_file(), cap)
        for needle in ("rebaixos", "OpenCamLib"):
            self.assertIn(needle, readme, needle)


class E9OnScreenLimitationsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.doc = App.newDocument("FcamE9")

    def tearDown(self):
        if self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)
        self.tmp.cleanup()

    def test_e9_warnings_texts(self):
        lm = simmat.LatheRemoval(0.0, 0.0, 0.0, 20.0, 0.0, -20.0, resolution=1.0,
                                 operation_kind="lathe_thread")
        self.assertFalse(any("perfil simplificado" in w for w in lm.warnings), lm.warnings)
        # Motor próprio é o padrão validado (nota, não aviso); a OpenCamLib é opcional.
        self.assertIn("validados", m3base.own_engine_note())
        ocl_warn = m3base.opencamlib_unvalidated_warning()
        self.assertIn("OpenCamLib", ocl_warn)
        self.assertIn("não validada", ocl_warn)

    def test_e9_thread_simulation_panel_warning(self):
        c1 = Part.makeCylinder(20.0, 30.0, App.Vector(0, 0, -30.0))
        c2 = Part.makeCylinder(10.0, 20.0, App.Vector(0, 0, -50.0))
        model = self.doc.addObject("Part::Feature", "Eixo")
        model.Shape = c1.fuse(c2)
        self.doc.recompute()
        job = camdoc.create_job(self.doc)
        setup = camdoc.add_setup(self.doc, job, model=model, stock=(50.0, 50.0, 60.0))
        setup.OperationType = "Turning"
        setup.StockDiameter = 45.0
        setup.StockLength = 55.0
        setup.StockFaceOffset = 2.0
        setup.ChuckPlane = -60.0
        setup.SafeZ = 5.0
        setup.SafeX = 26.0
        self.doc.recompute()
        tool = camdoc.add_tool(self.doc, lathe_tool_data(), job, setup=setup)
        params = opp.default_parameters(tool.Proxy.get_tool_data(tool))
        params["passes"].update({
            "thread_mode": "external", "thread_diameter": 10.0, "thread_pitch": 1.5,
            "lathe_thread_length": 20.0, "thread_starts": 1, "lathe_thread_finish_passes": 1,
            "lathe_thread_chamfer": 0, "lathe_thread_spring_passes": 0,
            "lathe_thread_clearance": 2.0,
        })
        params["linking"].update({"lead_in_type": "none", "lead_out_type": "none"})
        op = camdoc.add_operation(self.doc, "lathe_thread", job=job, setup=setup,
                                  tool=tool, parameters=params)
        res = tpv.generate_operation(op)
        self.assertTrue(res["ok"], res.get("error"))
        from fcam.sim import playback

        class _Label:
            def __init__(self):
                self._text = ""
            def setText(self, text):
                self._text = str(text)
            def text(self):
                return self._text
            def setVisible(self, _v):
                pass
            def setToolTip(self, _t):
                pass

        class _Spin:
            def blockSignals(self, _b):
                pass
            def setValue(self, _v):
                pass

        class _Panel:
            def __init__(self):
                self.material_warning_label = _Label()
                self.compare_info_label = _Label()
                self.resolution_spin = _Spin()

        sess = playback.Simulation3DSession(op, view=None, install_ui=False, install_events=False)
        try:
            sess.panel = _Panel()
            sess._layout_overlays = lambda: None
            sess._init_material()
            # Rosca agora é simulada em hélice (sem aviso de perfil simplificado).
            self.assertNotIn("perfil simplificado", sess.panel.material_warning_label.text())
            mat = sess.material
            sess._update_material(len(sess.points) - 1)
            self.assertTrue(mat.threads, "zona de rosca não registrada")
            th = mat.threads[0]
            # A peça não pode ser "comida" na zona da rosca (antes o raio ia a zero).
            zmid = (th["z0"] + th["z1"]) / 2.0
            self.assertGreater(mat.outer_at(zmid), th["r_cut"])
            verts, _tris, _cols = mat.mesh()
            radii = [math.hypot(v[0] - mat.cx, v[1] - mat.cy) for v in verts[0::2]
                     if th["z0"] + 1.0 < v[2] - mat.face_z < th["z1"] - 1.0]
            self.assertTrue(radii)
            self.assertAlmostEqual(min(radii), th["r_cut"], delta=0.05)    # fundo do filete
            crest = min(mat.outer_at(zmid), th["r_cut"] + (th["pitch"] / 2.0)
                        / math.tan(math.radians(th["angle"]) / 2.0))
            self.assertAlmostEqual(max(radii), crest, delta=0.05)  # crista do V
        finally:
            try:
                sess.close()
            except Exception:
                pass


if __name__ == "__main__":
    unittest.main()
