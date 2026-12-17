import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from fcam import models  # noqa: E402
from fcam.library import LibraryError, ToolCatalog  # noqa: E402


class CatalogTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.user_path = Path(self.tmp.name) / "user.fctools"
        self.catalog = ToolCatalog(user_path=self.user_path)

    def tearDown(self):
        self.tmp.cleanup()

    def _new_tool(self, name="Minha fresa", number=None, **kw):
        tool = self.catalog.blank_tool("flat_end_mill")
        tool["name"] = name
        tool["number"] = number if number is not None else self.catalog.next_tool_number()
        tool.update(kw)
        return tool

    def test_starter_catalog_loads(self):
        tools = self.catalog.all_tools()
        self.assertEqual(len(tools), 15)
        self.assertEqual(len(self.catalog._user), 0)
        self.assertTrue(self.catalog.is_builtin(tools[0]["id"]))
        self.assertEqual(tools[0]["name"], "EM-1200-4F")
        numbers = [t["number"] for t in tools]
        self.assertEqual(numbers, sorted(numbers))
        self.assertEqual(len(set(numbers)), len(numbers))

    def test_filter_and_search(self):
        self.assertEqual(len(self.catalog.filter("all", "")), 15)
        self.assertEqual(len(self.catalog.filter("favorites", "")), 1)
        self.assertEqual(self.catalog.filter("favorites", "")[0]["name"], "EM-1000-4F")
        self.assertEqual(len(self.catalog.filter("drilling", "")), 4)
        self.assertEqual(len(self.catalog.filter("threading", "")), 2)
        self.assertEqual(len(self.catalog.filter("milling", "")), 9)
        self.assertEqual([t["name"] for t in self.catalog.filter("all", "broca 3.3")], ["DR-0330"])
        self.assertEqual(self.catalog.filter("all", "T02")[0]["name"], "EM-1000-4F")
        self.assertEqual(len(self.catalog.filter("all", "topo reta")), 5)
        self.assertEqual(len(self.catalog.filter("all", "canto arredondado")), 1)
        self.assertEqual(self.catalog.filter("all", "zzzz"), [])
        counts = self.catalog.category_counts()
        self.assertEqual(counts["all"], 15)
        self.assertEqual(counts["favorites"], 1)
        self.assertEqual(counts["drilling"], 4)

    def test_editing_builtin_creates_user_override(self):
        builtin = self.catalog.all_tools()[0]  # EM-1200-4F, T01
        builtin_id = builtin["id"]
        # Excluir a padrão em si continua proibido.
        with self.assertRaises(PermissionError):
            self.catalog.delete(self.catalog.all_tools()[1]["id"])
        self.assertEqual(len(self.catalog.all_tools()), 15)

        edited = dict(builtin)
        edited["name"] = "EM-1200-4F afiada"
        edited["diameter"] = 12.5
        saved = self.catalog.update(builtin_id, edited)
        self.assertEqual(saved["id"], builtin_id)
        self.assertEqual(saved["diameter"], 12.5)
        self.assertEqual(len(self.catalog.all_tools()), 15)  # substitui, não duplica
        names = [t["name"] for t in self.catalog.all_tools()]
        self.assertIn("EM-1200-4F afiada", names)
        self.assertNotIn("EM-1200-4F", names)
        self.assertFalse(self.catalog.is_builtin(builtin_id))
        self.assertEqual(self.catalog.source_label(builtin_id), "Minha")
        self.assertEqual(self.catalog.get(builtin_id)["diameter"], 12.5)
        self.assertEqual(self.catalog.category_counts()["all"], 15)
        # O arquivo padrão original não muda.
        original = next(t for t in self.catalog._builtin if t["id"] == builtin_id)
        self.assertEqual(original["diameter"], 12.0)
        self.assertEqual(original["name"], "EM-1200-4F")

        # A versão do usuário persiste entre sessões e continua substituindo a padrão.
        reloaded = ToolCatalog(user_path=self.user_path)
        self.assertEqual(len(reloaded.all_tools()), 15)
        self.assertFalse(reloaded.is_builtin(builtin_id))
        self.assertEqual(reloaded.get(builtin_id)["diameter"], 12.5)
        self.assertEqual(reloaded.get(builtin_id)["name"], "EM-1200-4F afiada")
        self.assertEqual(reloaded.filter("all", "T01")[0]["name"], "EM-1200-4F afiada")
        self.assertFalse(reloaded.filter("all", "EM-1200-4F")[0]["name"] == "EM-1200-4F")

        # Excluir a versão do usuário restaura a ferramenta padrão original.
        reloaded.delete(builtin_id)
        self.assertEqual(len(reloaded.all_tools()), 15)
        self.assertTrue(reloaded.is_builtin(builtin_id))
        self.assertEqual(reloaded.get(builtin_id)["diameter"], 12.0)
        self.assertEqual(reloaded.get(builtin_id)["name"], "EM-1200-4F")

        # Editar uma padrão não pode colidir com nome/número de outra ferramenta.
        other = next(t for t in self.catalog.all_tools() if t["id"] != builtin_id and t["name"] == "EM-1000-4F")
        bad = dict(other)
        bad["number"] = 1  # número da EM-1200-4F
        with self.assertRaises(models.ToolValidationError):
            self.catalog.update(other["id"], bad)
        self.assertTrue(self.catalog.is_builtin(other["id"]))

    def test_add_update_delete_persist(self):
        tool = self._new_tool("Minha fresa Ø8", diameter=8.0, shank_diameter=8.0, flute_length=20.0, overall_length=60.0)
        saved = self.catalog.add(tool)
        self.assertTrue(saved["id"])
        self.assertFalse(self.catalog.is_builtin(saved["id"]))
        self.assertTrue(self.user_path.exists())
        self.assertEqual(len(self.catalog.all_tools()), 16)

        reloaded = ToolCatalog(user_path=self.user_path)
        self.assertEqual(len(reloaded.all_tools()), 16)
        self.assertEqual(reloaded.get(saved["id"])["name"], "Minha fresa Ø8")

        updated = dict(saved)
        updated["name"] = "Minha fresa Ø8 editada"
        updated["diameter"] = 7.5
        saved2 = reloaded.update(saved["id"], updated)
        self.assertEqual(saved2["name"], "Minha fresa Ø8 editada")
        self.assertEqual(ToolCatalog(user_path=self.user_path).get(saved["id"])["diameter"], 7.5)

        reloaded.delete(saved["id"])
        self.assertEqual(len(ToolCatalog(user_path=self.user_path).all_tools()), 15)

    def test_validation_errors_leave_catalog_unchanged(self):
        tool = self._new_tool("Inválida", corner_radius=99.0)
        with self.assertRaises(models.ToolValidationError):
            self.catalog.add(tool)
        self.assertEqual(len(self.catalog.all_tools()), 15)
        self.assertFalse(self.user_path.exists())

        # Nome duplicado de ferramenta padrão.
        duplicate = self._new_tool("EM-1000-4F", number=40)
        with self.assertRaises(models.ToolValidationError) as ctx:
            self.catalog.add(duplicate)
        self.assertTrue(any("chamada" in e.lower() for e in ctx.exception.errors))

        # Número duplicado de ferramenta padrão.
        duplicate_n = self._new_tool("Outra", number=2)
        with self.assertRaises(models.ToolValidationError) as ctx:
            self.catalog.add(duplicate_n)
        self.assertTrue(any("T02" in e for e in ctx.exception.errors))

    def test_duplicate_gets_unique_name_and_number(self):
        source = self.catalog.all_tools()[1]  # EM-1000-4F, T02
        copy_tool = self.catalog.duplicate(source["id"])
        self.assertNotEqual(copy_tool["id"], source["id"])
        self.assertEqual(copy_tool["name"], "EM-1000-4F (cópia)")
        self.assertEqual(copy_tool["number"], 16)
        second = self.catalog.duplicate(source["id"])
        self.assertEqual(second["name"], "EM-1000-4F (cópia) 2")
        self.assertEqual(second["number"], 17)
        self.assertFalse(second["favorite"])

    def test_export_import_with_conflicts(self):
        export_path = Path(self.tmp.name) / "export.fctools"
        count = self.catalog.export_tools(export_path)
        self.assertEqual(count, 15)
        self.assertTrue(export_path.exists())

        # Importa tudo de novo no mesmo catálogo: nomes e números precisam ser ajustados.
        imported = self.catalog.import_tools(export_path)
        self.assertEqual(len(imported), 15)
        all_tools = self.catalog.all_tools()
        self.assertEqual(len(all_tools), 30)
        names = [t["name"].casefold() for t in all_tools]
        numbers = [t["number"] for t in all_tools]
        self.assertEqual(len(set(names)), len(names))
        self.assertEqual(len(set(numbers)), len(numbers))
        self.assertTrue(all(1 <= n <= models.MAX_TOOL_NUMBER for n in numbers))
        self.assertTrue(all(not self.catalog.is_builtin(t["id"]) for t in imported))
        first_imported = imported[0]
        self.assertEqual(first_imported["name"], "EM-1200-4F 2")
        self.assertEqual(first_imported["number"], 16)
        # Persistiu
        self.assertEqual(len(ToolCatalog(user_path=self.user_path).all_tools()), 30)

    def test_import_same_names_within_file(self):
        payload = {
            "format": models.LIBRARY_FORMAT,
            "version": models.LIBRARY_VERSION,
            "tools": [
                {**self._new_tool("X", number=50, id=""), "id": "a"},
                {**self._new_tool("X", number=51, id=""), "id": "b"},
            ],
        }
        path = Path(self.tmp.name) / "dupnames.json"
        import json

        path.write_text(json.dumps(payload), encoding="utf-8")
        imported = self.catalog.import_tools(path)
        self.assertEqual([t["name"] for t in imported], ["X", "X 2"])

    def test_import_invalid_file_keeps_library(self):
        bad = Path(self.tmp.name) / "bad.fctools"
        bad.write_text("{ not json", encoding="utf-8")
        with self.assertRaises(LibraryError):
            self.catalog.import_tools(bad)
        self.assertEqual(len(self.catalog.all_tools()), 15)
        self.assertEqual(len(self.catalog._user), 0)

        bad2 = Path(self.tmp.name) / "bad2.fctools"
        payload = {
            "format": models.LIBRARY_FORMAT,
            "version": models.LIBRARY_VERSION,
            "tools": [
                {**self._new_tool("Boa", number=60, id=""), "id": "a"},
                {**self._new_tool("Ruim", number=61, corner_radius=500.0, id=""), "id": "b"},
            ],
        }
        import json

        bad2.write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaises(models.ToolValidationError):
            self.catalog.import_tools(bad2)
        self.assertEqual(len(self.catalog.all_tools()), 15)

    def test_corrupt_user_file_is_quarantined(self):
        self.user_path.parent.mkdir(parents=True, exist_ok=True)
        self.user_path.write_text("{ corrompido", encoding="utf-8")
        catalog = ToolCatalog(user_path=self.user_path)
        self.assertIsNotNone(catalog.load_error)
        self.assertEqual(len(catalog.all_tools()), 15)
        backups = list(self.user_path.parent.glob("user.fctools.corrompido-*.bak"))
        self.assertEqual(len(backups), 1)
        # A biblioteca continua utilizável depois do incidente.
        saved = catalog.add(self._new_tool("Depois do erro"))
        self.assertEqual(catalog.get(saved["id"])["name"], "Depois do erro")

    def test_blank_tool_gets_free_number(self):
        blank = self.catalog.blank_tool("bull_nose_end_mill")
        self.assertEqual(blank["number"], 16)
        self.assertEqual(blank["id"], "")
        self.assertEqual(blank["type"], "bull_nose_end_mill")
        self.assertTrue(blank["name"].startswith("Nova ferramenta"))


if __name__ == "__main__":
    unittest.main()
