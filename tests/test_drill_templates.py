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
from fcam import drill_templates as dtpl  # noqa: E402
from fcam import models  # noqa: E402
from fcam import toolpath as tpv  # noqa: E402
from fcam.library import ToolCatalog  # noqa: E402


class DrillTemplateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.doc = App.newDocument("FcamDrillTplTest")
        box = Part.makeBox(60.0, 40.0, 10.0)
        h1 = Part.makeCylinder(3.0, 12.0, App.Vector(15.0, 20.0, -1.0))
        h2 = Part.makeCylinder(3.0, 12.0, App.Vector(40.0, 20.0, -1.0))
        plate = box.cut(h1.fuse(h2))
        self.plate = self.doc.addObject("Part::Feature", "Placa")
        self.plate.Shape = plate
        self.doc.recompute()
        self.job = camdoc.create_job(self.doc)
        self.setup = camdoc.add_setup(self.doc, self.job, model=self.plate, stock=(64.0, 44.0, 12.0))
        self.top_face = None
        for i, face in enumerate(plate.Faces):
            if abs(face.CenterOfMass.z - 10.0) < 1e-6 and abs(face.normalAt(0, 0).z - 1.0) < 1e-6:
                self.top_face = f"Face{i + 1}"
                break
        self.catalog = ToolCatalog(user_path=Path(self.tmp.name) / "u.fctools")
        base = self.catalog.all_tools()[10]  # DR-0600 T11
        self.drill_tool = camdoc.add_tool(self.doc, base, self.job, setup=self.setup)

    def tearDown(self):
        if self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)
        self.tmp.cleanup()

    def test_p3_builtin_sequence_real_operations_save_reuse_persist(self):
        refs = [["Placa", self.top_face]]
        geom = {"holes_source": {"refs": refs}, "same_diameter": True,
                "diameter_min": 0.0, "diameter_max": 1000.0}
        tpl = dtpl.builtin_spot_drill_thread_template(drill_tool=self.drill_tool.Proxy.get_tool_data(self.drill_tool))
        ops = dtpl.apply_drill_template(self.doc, self.job, self.setup, tpl, geom)
        self.assertEqual(len(ops), 3)
        self.assertEqual([o.Label for o in ops], ["Centro", "Furo", "Roscar"])
        self.assertTrue(all(o.Status == "Gerada" for o in ops), [o.StatusMessage for o in ops])
        self.assertTrue(all(o.Kind == "mill_drill" for o in ops))
        energy = [o.Proxy.get_parameters(o)["passes"]["drill_cycle"] for o in ops]
        self.assertEqual(energy, ["drill", "peck", "tap"])
        # Centro usa profundidade rasa (1 mm) e temporização; furo/rosca usam o furo inteiro.
        spot_geo = ops[0].Proxy.get_geometry(ops[0])
        self.assertAlmostEqual(spot_geo["holes"][0]["top_z"] - spot_geo["holes"][0]["bottom_z"], 1.0, places=3)
        self.assertGreater(ops[0].Proxy.get_parameters(ops[0])["passes"]["dwell_time"], 0.0)
        for o in ops:
            data = tpv.operation_toolpath(o)
            self.assertEqual(data["holes"], 2)
            self.assertTrue(data["moves"])
        # A sequência está na árvore do trabalho como operações reais.
        self.assertEqual(camdoc.job_operations(self.job)[-3:], ops)
        # Salvar modelo personalizado em arquivo JSON reutilizável e listar.
        tpath = Path(self.tmp.name) / "modelos.json"
        single = dtpl.template_from_operation(ops[1], name="Meu furo")
        dtpl.save_drill_template("Meu furo", single, path=tpath)
        loaded = dtpl.list_drill_templates(path=tpath)
        self.assertIn("Meu furo", loaded)
        self.assertEqual(loaded["Meu furo"]["operations"][0]["tool"]["diameter"], 6.0)
        # Reutilizar o modelo salvo cria nova operação real no documento.
        ops_before = len(camdoc.job_operations(self.job))
        reused = dtpl.apply_drill_template(self.doc, self.job, self.setup, "Meu furo", geom, path=tpath)
        self.assertEqual(len(reused), 1)
        self.assertEqual(reused[0].Status, "Gerada")
        self.assertEqual(len(camdoc.job_operations(self.job)), ops_before + 1)
        # Persistência no .FCStd.
        fcstd = Path(self.tmp.name) / "drill.FCStd"
        self.doc.saveAs(str(fcstd))
        App.closeDocument(self.doc.Name)
        self.doc = App.openDocument(str(fcstd))
        job2 = camdoc.find_job(self.doc)
        self.assertEqual(len(camdoc.job_operations(job2)), 4)
        self.assertTrue(all(o.Status == "Gerada" for o in camdoc.job_operations(job2)))

    def test_p3_invalid_sequence_rolls_back_and_no_silent_partial(self):
        refs = [["Placa", self.top_face]]
        geom = {"holes_source": {"refs": refs}, "diameter_min": 0.0, "diameter_max": 1000.0}
        before = len(camdoc.job_operations(self.job))
        bad_tpl = dtpl.builtin_spot_drill_thread_template(drill_tool=self.drill_tool.Proxy.get_tool_data(self.drill_tool))
        bad_tpl["operations"][1]["passes"] = {"drill_cycle": "nao_existe_xyz"}
        with self.assertRaises(Exception):
            dtpl.apply_drill_template(self.doc, self.job, self.setup, bad_tpl, geom)
        self.assertEqual(len(camdoc.job_operations(self.job)), before)
        # Sem geometria/seleção falha claro e não cria operação.
        with self.assertRaises(dtpl.DrillTemplateError):
            dtpl.apply_drill_template(self.doc, self.job, self.setup, bad_tpl, {})
        self.assertEqual(len(camdoc.job_operations(self.job)), before)
        # Modelo inexistente no arquivo.
        with self.assertRaises(dtpl.DrillTemplateError):
            dtpl.apply_drill_template(self.doc, self.job, self.setup, "nao existe", geom,
                                      path=Path(self.tmp.name) / "vazio.json")


if __name__ == "__main__":
    unittest.main()
