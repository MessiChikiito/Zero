import os
import unittest

from core.fast_actions import match_fast_action
from tools.apps import resolve_folder


class FolderTests(unittest.TestCase):
    def test_known_aliases_resolve_to_real_folders(self):
        for alias in ("descargas", "documentos", "escritorio"):
            resolved = resolve_folder(alias)
            if resolved is None:
                self.skipTest(f"este equipo no tiene la carpeta '{alias}'")
            self.assertTrue(os.path.isdir(resolved), alias)

    def test_loose_folder_guessing_is_disabled_for_app_names(self):
        self.assertIsNone(resolve_folder("minecraft"))

    def test_explicit_folder_prefix_allows_guessing(self):
        resolved = resolve_folder("la carpeta de documentos")
        if resolved is None:
            self.skipTest("sin carpeta de documentos accesible")
        self.assertTrue(resolved.lower().endswith("documents"))

    def test_folder_orders_use_the_explorer(self):
        action = match_fast_action("abre descargas")
        if action is None:
            self.skipTest("sin carpeta de descargas accesible")
        self.assertEqual(action["tool"], "open_folder")
        self.assertIn("downloads", action["arguments"]["path"].lower())


if __name__ == "__main__":
    unittest.main()
