import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from core import settings_bundle


def make_config(root: Path) -> Path:
    files = {
        "settings-v1.json": {"ui_scale": 125},
        "colors-v1.json": {"active": "Azul petróleo", "custom": {}},
        "acoustic-commands-v1.json": {"perfiles": 3},
        "voice-settings-v1.json": {"push_to_talk": "F8"},
        "discord-tas-v1.json": {"servidor": [1, 2]},
        "tas-sequences-v1.json": {"secuencias": {}},
    }
    for name, data in files.items():
        (root / name).write_text(json.dumps(data), encoding="utf-8")
    (root / "wake-profile-v1.npy").write_bytes(b"np")
    (root / "wake-profile-low-v1.npy").write_bytes(b"lo")
    return root


class BundleTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)
        self.base = self.root / "config"
        self.base.mkdir()
        self.out = self.root / "copias"
        self.out.mkdir()

    def test_export_copies_existing_files_and_a_manifest(self):
        make_config(self.base)

        manifest = settings_bundle.export_bundle(self.out / "copia.zip", base_dir=self.base)

        self.assertEqual(manifest["app"], "zero")
        self.assertIn("settings-v1.json", manifest["files"])
        self.assertIn("calibration", manifest["sections"])
        self.assertNotIn("wake-profile-high-v1.npy", manifest["files"])
        with zipfile.ZipFile(self.out / "copia.zip") as bundle:
            names = set(bundle.namelist())
        self.assertIn("zero-ajustes.json", names)
        self.assertIn("acoustic-commands-v1.json", names)

    def test_export_without_files_is_rejected(self):
        with self.assertRaisesRegex(settings_bundle.BundleError, "No hay ajustes"):
            settings_bundle.export_bundle(self.out / "vacio.zip", base_dir=self.base)

    def test_sections_limit_the_export(self):
        make_config(self.base)

        manifest = settings_bundle.export_bundle(
            self.out / "calibracion.zip", sections={"calibration"}, base_dir=self.base,
        )

        self.assertEqual(sorted(manifest["files"]), [
            "acoustic-commands-v1.json", "wake-profile-low-v1.npy", "wake-profile-v1.npy",
        ])
        self.assertEqual(manifest["sections"], ["calibration"])

    def test_roundtrip_restores_every_file_and_keeps_a_backup(self):
        make_config(self.base)
        settings_bundle.export_bundle(self.out / "copia.zip", base_dir=self.base)
        (self.base / "settings-v1.json").write_text('{"ui_scale": 100}', encoding="utf-8")
        (self.base / "wake-profile-v1.npy").unlink()

        result = settings_bundle.import_bundle(self.out / "copia.zip", base_dir=self.base)

        self.assertIn("settings-v1.json", result["imported"])
        self.assertEqual(json.loads((self.base / "settings-v1.json").read_text(encoding="utf-8")),
                         {"ui_scale": 125})
        self.assertEqual((self.base / "wake-profile-v1.npy").read_bytes(), b"np")
        self.assertIsNotNone(result["backup"])
        self.assertTrue(result["backup"].exists())

    def test_importing_only_calibration_keeps_the_rest(self):
        make_config(self.base)
        settings_bundle.export_bundle(self.out / "calibracion.zip", sections={"calibration"}, base_dir=self.base)
        (self.base / "colors-v1.json").write_text(
            json.dumps({"active": "Verde nocturno", "custom": {}}), encoding="utf-8",
        )

        settings_bundle.import_bundle(self.out / "calibracion.zip", sections={"calibration"}, base_dir=self.base)

        self.assertIn("Verde nocturno", (self.base / "colors-v1.json").read_text(encoding="utf-8"))
        self.assertEqual(json.loads((self.base / "acoustic-commands-v1.json").read_text(encoding="utf-8")),
                         {"perfiles": 3})

    def test_calibration_can_be_restored_from_a_full_backup(self):
        make_config(self.base)
        settings_bundle.export_bundle(self.out / "copia.zip", base_dir=self.base)
        (self.base / "wake-profile-v1.npy").unlink()
        (self.base / "colors-v1.json").write_text(
            json.dumps({"active": "Verde nocturno", "custom": {}}), encoding="utf-8",
        )

        result = settings_bundle.import_bundle(self.out / "copia.zip", sections={"calibration"},
                                              base_dir=self.base)

        self.assertEqual(sorted(result["imported"]), [
            "acoustic-commands-v1.json", "wake-profile-low-v1.npy", "wake-profile-v1.npy",
        ])
        self.assertEqual((self.base / "wake-profile-v1.npy").read_bytes(), b"np")
        self.assertIn("Verde nocturno", (self.base / "colors-v1.json").read_text(encoding="utf-8"))

    def test_a_backup_without_the_requested_section_is_reported(self):
        make_config(self.base)
        settings_bundle.export_bundle(self.out / "colores.zip", sections={"colors"}, base_dir=self.base)

        with self.assertRaisesRegex(settings_bundle.BundleError, "no trae"):
            settings_bundle.import_bundle(self.out / "colores.zip", sections={"calibration"},
                                          base_dir=self.base)

    def test_a_file_that_is_not_a_bundle_is_rejected(self):
        (self.out / "malo.zip").write_bytes(b"esto no es un zip")

        with self.assertRaisesRegex(settings_bundle.BundleError, "no es una copia"):
            settings_bundle.import_bundle(self.out / "malo.zip", base_dir=self.base)

    def test_a_foreign_manifest_is_rejected(self):
        bad = self.out / "otro.zip"
        with zipfile.ZipFile(bad, "w") as bundle:
            bundle.writestr("zero-ajustes.json",
                            json.dumps({"app": "otra-app", "version": 1, "files": []}))

        with self.assertRaisesRegex(settings_bundle.BundleError, "no es una copia"):
            settings_bundle.read_manifest(bad)

    def test_unknown_files_cannot_be_imported(self):
        source = self.out / "extra.zip"
        with zipfile.ZipFile(source, "w") as bundle:
            bundle.writestr("zero-ajustes.json", json.dumps({
                "app": "zero", "version": 1, "files": ["settings-v1.json"],
            }))
            bundle.writestr("settings-v1.json", '{"ui_scale": 140}')
            bundle.writestr("../evil.txt", "x")

        result = settings_bundle.import_bundle(source, base_dir=self.base)

        self.assertEqual(result["imported"], ["settings-v1.json"])
        self.assertFalse((self.root / "evil.txt").exists())

    def test_manifest_with_unknown_entries_is_rejected(self):
        bad = self.out / "extrano.zip"
        with zipfile.ZipFile(bad, "w") as bundle:
            bundle.writestr("zero-ajustes.json", json.dumps({
                "app": "zero", "version": 1, "files": ["../evil.txt"],
            }))

        with self.assertRaisesRegex(settings_bundle.BundleError, "archivos desconocidos"):
            settings_bundle.read_manifest(bad)

    def test_unknown_section_name_is_rejected(self):
        make_config(self.base)
        with self.assertRaisesRegex(settings_bundle.BundleError, "Sección desconocida"):
            settings_bundle.export_bundle(self.out / "x.zip", sections={"otra"}, base_dir=self.base)


if __name__ == "__main__":
    unittest.main()
