import json
import os
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from fcam import icons, models, operations  # noqa: E402
from fcam.paths import ICONS_DIR, STARTER_LIBRARY  # noqa: E402

REQUIRED_ICONS = [
    "fcam_workbench", "fcam_job", "fcam_setup", "fcam_operation", "fcam_tool", "fcam_tool_manager", "fcam_tools_folder",
    "tools_new", "tools_duplicate", "tools_delete", "tools_import", "tools_export", "tools_favorite",
    "mill_face", "mill_contour", "mill_pocket", "mill_drill", "mill_slot", "mill_chamfer",
    "lathe_face", "lathe_profile", "lathe_groove", "lathe_thread", "wire_contour",
    "simulate", "verify", "status_ok", "status_stale", "status_warning", "status_error",
    "chevron_down",
]


class AssetsTest(unittest.TestCase):
    def test_required_icons_exist(self):
        for name in REQUIRED_ICONS:
            self.assertTrue(icons.icon_exists(name), f"ícone ausente: {name}")
            self.assertTrue(os.path.isfile(icons.icon_path(name)))

    def test_every_svg_is_valid_xml(self):
        svgs = sorted(ICONS_DIR.glob("*.svg"))
        self.assertGreaterEqual(len(svgs), 28)
        for path in svgs:
            with self.subTest(path.name):
                root = ET.parse(path).getroot()
                self.assertTrue(root.tag.endswith("svg"))
                self.assertTrue(root.get("viewBox"))

    def test_icons_referenced_by_code_exist(self):
        for key, spec in models.TOOL_TYPES.items():
            self.assertTrue(icons.icon_exists(spec["icon"]), f"{key}: {spec['icon']}")
        for key, spec in operations.OP_TYPES.items():
            self.assertTrue(icons.icon_exists(spec["icon"]), f"{key}: {spec['icon']}")
        for name in ("fcam_job", "fcam_setup", "mill_contour", "fcam_tool_manager", "fcam_tool",
                     "tools_new", "tools_duplicate", "tools_delete", "tools_import", "tools_export",
                     "status_ok"):
            self.assertTrue(icons.icon_exists(name))

    def test_fallback_for_unknown_icon(self):
        path = icons.icon_path("nao_existe")
        self.assertTrue(path.endswith("Fcam.png"))
        self.assertTrue(os.path.isfile(path))
        self.assertTrue(icons.icon_path("fcam_workbench").endswith(("fcam_workbench.svg", "fcam_workbench.png")))

    def test_icon_sets_cover_every_icon(self):
        names = {p.stem for p in ICONS_DIR.glob("*.svg")} | {p.stem for p in ICONS_DIR.glob("*.png")}
        for folder in ("light", "dark"):
            have = {p.stem for p in (ICONS_DIR / folder).glob("*.png")}
            self.assertEqual(names - have, set(), folder)

    def test_starter_library_is_consistent(self):
        payload = json.loads(STARTER_LIBRARY.read_text(encoding="utf-8"))
        self.assertEqual(payload["format"], models.LIBRARY_FORMAT)
        self.assertEqual(payload["version"], models.LIBRARY_VERSION)
        tools = payload["tools"]
        self.assertEqual(len(tools), 19)
        names = set()
        numbers = set()
        ids = set()
        for raw in tools:
            tool = models.normalize_tool(raw)
            self.assertEqual(models.validate_tool(tool), [], tool["name"])
            self.assertIsNotNone(models.TOOL_TYPES.get(tool["type"]))
            self.assertNotIn(tool["name"].casefold(), names)
            self.assertNotIn(tool["number"], numbers)
            self.assertNotIn(tool["id"], ids)
            names.add(tool["name"].casefold())
            numbers.add(tool["number"])
            ids.add(tool["id"])
            self.assertTrue(tool["cutting_data"], tool["name"])

    def test_operation_registry(self):
        self.assertIn("mill_contour_2d", operations.OP_TYPES)
        self.assertTrue(operations.is_valid_kind("mill_pocket_2d"))
        self.assertFalse(operations.is_valid_kind("nao_existe"))
        self.assertEqual(operations.op_type_label("mill_drill"), "Furação")
        self.assertEqual(operations.op_family("wire_contour"), "wire")

    def test_init_gui_preloads_document_module_for_document_restore(self):
        # Abrir um .FCStd direto pelo FreeCAD/duplo clique restaura objetos
        # Python antes de a workbench ativar; InitGui precisa deixar
        # fcam.document já importado para o restore não ser bloqueado.
        init_gui = (Path(ROOT) / "InitGui.py").read_text(encoding="utf-8")
        self.assertIn("import fcam.document", init_gui)


if __name__ == "__main__":
    unittest.main()
