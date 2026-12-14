import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import core.app_settings as app_settings
import core.settings_migration as settings_migration
import zero_chat


class AppSettingsTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.path = Path(self._temp.name) / "settings-v1.json"
        patcher = mock.patch.object(app_settings, "PATH", self.path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_log_is_enabled_by_default(self):
        self.assertTrue(app_settings.activity_log_enabled())
        self.assertIsNone(app_settings.read_settings()["log_enabled"])

    def test_toggle_persists_and_keeps_other_keys(self):
        app_settings.save_settings({"log_enabled": False})
        self.assertFalse(app_settings.activity_log_enabled())
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(data, {"log_enabled": False})
        app_settings.save_settings({"log_enabled": True, "desconocida": 1})
        self.assertTrue(app_settings.activity_log_enabled())
        self.assertNotIn("desconocida", json.loads(self.path.read_text(encoding="utf-8")))

    def test_visual_choice_persists_when_log_setting_changes(self):
        self.assertEqual(app_settings.voice_style(), "sphere")
        app_settings.save_settings({"voice_style": "comet"})
        app_settings.save_settings({"log_enabled": False})
        self.assertEqual(app_settings.voice_style(), "comet")
        self.assertFalse(app_settings.activity_log_enabled())
        with self.assertRaises(ValueError):
            app_settings.save_settings({"voice_style": "desconocido"})

    def test_broken_file_falls_back_to_defaults(self):
        self.path.write_text("{roto", encoding="utf-8")
        self.assertTrue(app_settings.activity_log_enabled())

    def test_window_opacity_uses_the_previous_chat_value_and_saves_one_percentage(self):
        self.assertEqual(app_settings.window_opacity(), 0.88)
        self.path.write_text('{"window_opacity": {"chat": 70, "panels": 62}}', encoding="utf-8")
        self.assertEqual(app_settings.window_opacity(), 0.70)
        app_settings.save_settings({"log_enabled": False})
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["window_opacity"], 70)
        app_settings.save_settings({"window_opacity": 10})
        self.assertEqual(app_settings.window_opacity(), 0.88)

    def test_only_booleans_are_accepted(self):
        self.path.write_text(json.dumps({"log_enabled": "si"}), encoding="utf-8")
        self.assertTrue(app_settings.activity_log_enabled())

    def test_ui_scale_and_font_scale_stay_within_their_ranges(self):
        self.assertEqual(app_settings.ui_scale(), 100)
        self.assertEqual(app_settings.chat_font_scale(), 100)
        app_settings.save_settings({"ui_scale": 150, "chat_font_scale": 130})
        self.assertEqual(app_settings.ui_scale(), 150)
        self.assertEqual(app_settings.chat_font_scale(), 130)
        self.path.write_text(json.dumps({"ui_scale": 400, "chat_font_scale": 5}), encoding="utf-8")
        self.assertEqual(app_settings.ui_scale(), 100)
        self.assertEqual(app_settings.chat_font_scale(), 100)

    def test_mini_player_opacity_stays_within_its_range(self):
        self.assertEqual(app_settings.mini_player_opacity(), 62)
        app_settings.save_settings({"mini_player_opacity": 60})
        self.assertEqual(app_settings.mini_player_opacity(), 60)
        app_settings.save_settings({"mini_player_opacity": 5})
        self.assertEqual(app_settings.mini_player_opacity(), 62)
        self.path.write_text(json.dumps({"mini_player_opacity": "alto"}), encoding="utf-8")
        self.assertEqual(app_settings.mini_player_opacity(), 62)

    def test_mini_player_icons_default_and_validation(self):
        self.assertEqual(app_settings.mini_player_icons(), "fluent")
        app_settings.save_settings({"mini_player_icons": "cyber"})
        self.assertEqual(app_settings.mini_player_icons(), "cyber")
        app_settings.save_settings({"mini_player_icons": "no-existe"})
        self.assertEqual(app_settings.mini_player_icons(), "cyber")
        self.assertEqual(tuple(app_settings._MINI_ICON_THEMES),
                         tuple(__import__("core.mini_player", fromlist=["x"]).ICON_THEME_KEYS))

    def test_mini_player_backdrop_options_are_validated(self):
        self.assertEqual(app_settings.mini_player_pattern(), "particulas")
        self.assertEqual(app_settings.mini_player_fps(), 0)
        self.assertEqual(app_settings.mini_player_speed(), 0.1)
        self.assertEqual(app_settings.mini_player_width(), 620)
        self.assertTrue(app_settings.mini_player_reactive())
        self.assertAlmostEqual(app_settings.mini_player_audio_gain(), 1.0)
        app_settings.save_settings({"mini_player_audio_gain": 3.0})
        self.assertAlmostEqual(app_settings.mini_player_audio_gain(), 1.0)
        app_settings.save_settings({"mini_player_audio_gain": 0.5})
        self.assertAlmostEqual(app_settings.mini_player_audio_gain(), 0.5)
        self.assertIn("cometa", app_settings._MINI_PATTERNS)
        app_settings.save_settings({"mini_player_pattern": "onda", "mini_player_fps": 60,
                                    "mini_player_speed": 0.15, "mini_player_width": 780,
                                    "mini_player_reactive": False})
        self.assertEqual(app_settings.mini_player_pattern(), "onda")
        self.assertEqual(app_settings.mini_player_fps(), 60)
        self.assertEqual(app_settings.mini_player_speed(), 0.15)
        self.assertEqual(app_settings.mini_player_width(), 780)
        self.assertFalse(app_settings.mini_player_reactive())
        app_settings.save_settings({"mini_player_width": 2000})
        self.assertEqual(app_settings.mini_player_width(), 620)
        self.path.write_text(json.dumps({"mini_player_pattern": "inventado", "mini_player_fps": 7,
                                         "mini_player_speed": 9}),
                             encoding="utf-8")
        self.assertEqual(app_settings.mini_player_pattern(), "particulas")
        self.assertEqual(app_settings.mini_player_fps(), 0)
        self.assertEqual(app_settings.mini_player_speed(), 0.2)
        app_settings.save_settings({"mini_player_speed": 0.05})
        self.assertEqual(app_settings.mini_player_speed(), 0.05)
        app_settings.save_settings({"mini_player_speed": 0})
        self.assertEqual(app_settings.mini_player_speed(), 0.01)

    def test_mini_player_text_options_are_validated(self):
        self.assertEqual(app_settings.mini_player_text_speed(), 75)
        self.assertEqual(app_settings.mini_player_text_scale(), 100)

        app_settings.save_settings({"mini_player_text_speed": 120,
                                    "mini_player_text_scale": 130})
        self.assertEqual(app_settings.mini_player_text_speed(), 120)
        self.assertEqual(app_settings.mini_player_text_scale(), 130)

        self.path.write_text(json.dumps({"mini_player_text_speed": "mucho",
                                         "mini_player_text_scale": 400}),
                             encoding="utf-8")
        self.assertEqual(app_settings.mini_player_text_speed(), 75)
        self.assertEqual(app_settings.mini_player_text_scale(), 100)

    def test_rounded_bar_setting_is_a_switch(self):
        self.assertFalse(app_settings.mini_player_rounded())

        app_settings.save_settings({"mini_player_rounded": True})
        self.assertTrue(app_settings.mini_player_rounded())
        app_settings.save_settings({"mini_player_rounded": False})
        self.assertFalse(app_settings.mini_player_rounded())

        self.path.write_text(json.dumps({"mini_player_rounded": "sí"}), encoding="utf-8")
        self.assertFalse(app_settings.mini_player_rounded())

    def test_over_fullscreen_setting_is_a_switch(self):
        # Por defecto la barra se superpone: es lo que espera quien lo activa
        # para jugar, y una copia de ajustes antigua no debe apagarlo.
        self.assertTrue(app_settings.mini_player_over_fullscreen())

        app_settings.save_settings({"mini_player_over_fullscreen": False})
        self.assertFalse(app_settings.mini_player_over_fullscreen())
        app_settings.save_settings({"mini_player_over_fullscreen": True})
        self.assertTrue(app_settings.mini_player_over_fullscreen())

        self.path.write_text(json.dumps({"mini_player_over_fullscreen": "sí"}),
                             encoding="utf-8")
        self.assertTrue(app_settings.mini_player_over_fullscreen())

    def test_bar_x_position_is_validated(self):
        self.assertEqual(app_settings.mini_player_x(), -1)

        app_settings.save_settings({"mini_player_x": 320})
        self.assertEqual(app_settings.mini_player_x(), 320)
        app_settings.save_settings({"mini_player_x": -1})
        self.assertEqual(app_settings.mini_player_x(), -1)

        self.path.write_text(json.dumps({"mini_player_x": "izquierda"}), encoding="utf-8")
        self.assertEqual(app_settings.mini_player_x(), -1)

    def test_window_geometry_keeps_only_known_windows_and_valid_rects(self):
        self.assertIsNone(app_settings.window_geometry("settings"))
        app_settings.save_window_geometry("settings", 820, 700, 40, 60)
        self.assertEqual(app_settings.window_geometry("settings"), [820, 700, 40, 60])
        app_settings.save_window_geometry("desconocida", 820, 700, 40, 60)
        self.assertIsNone(app_settings.window_geometry("desconocida"))
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data["windows"]["logs"] = ["ancho", 700, 40, 60]
        self.path.write_text(json.dumps(data), encoding="utf-8")
        self.assertIsNone(app_settings.window_geometry("logs"))
        self.assertEqual(app_settings.window_geometry("settings"), [820, 700, 40, 60])


class SettingsMigrationTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.base = Path(self._temp.name)
        self.legacy = self.base / "legacy"
        self.target = self.base / "real"
        self.legacy.mkdir()

    def _write(self, root, name, data):
        root.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(json.dumps(data), encoding="utf-8")

    def test_missing_files_are_copied_without_overwriting_the_current_colors(self):
        self._write(self.legacy, "settings-v1.json", {"voice_style": "swarm"})
        self._write(self.legacy, "discord-tas-v1.json", {"sequence": 1})
        (self.legacy / "wake-profile-v1.npy").write_bytes(b"datos")
        self._write(self.target, "colors-v1.json", {"active": "Bosque oliva", "custom": {}})

        migrated = settings_migration.migrate_store_settings(self.target, [self.legacy])

        self.assertTrue(migrated)
        self.assertEqual(
            json.loads((self.target / "settings-v1.json").read_text(encoding="utf-8")), {"voice_style": "swarm"},
        )
        self.assertEqual((self.target / "wake-profile-v1.npy").read_bytes(), b"datos")
        self.assertEqual(
            json.loads((self.target / "colors-v1.json").read_text(encoding="utf-8"))["active"], "Bosque oliva",
        )
        self.assertTrue((self.target / settings_migration.MARKER).exists())

    def test_voice_settings_keep_legacy_aliases_and_real_new_choices(self):
        self._write(self.legacy, "voice-settings-v1.json", {
            "trace": True, "aliases": {"abre discord": ["abre el discord"]},
            "acoustic_only": False, "wake_monitor": "primary", "push_to_talk": "",
        })
        self._write(self.target, "voice-settings-v1.json", {
            "trace": None, "aliases": {}, "acoustic_only": True, "wake_monitor": "any", "push_to_talk": "F8",
        })

        settings_migration.migrate_store_settings(self.target, [self.legacy])

        merged = json.loads((self.target / "voice-settings-v1.json").read_text(encoding="utf-8"))
        self.assertEqual(merged["aliases"], {"abre discord": ["abre el discord"]})
        self.assertEqual(merged["wake_monitor"], "primary")
        self.assertFalse(merged["acoustic_only"])
        self.assertTrue(merged["trace"])
        self.assertEqual(merged["push_to_talk"], "F8")

    def test_migration_runs_only_once(self):
        self._write(self.legacy, "settings-v1.json", {"voice_style": "swarm"})
        settings_migration.migrate_store_settings(self.target, [self.legacy])
        self._write(self.target, "settings-v1.json", {"voice_style": "comet"})
        self._write(self.legacy, "late-v1.json", {"late": True})

        self.assertFalse(settings_migration.migrate_store_settings(self.target, [self.legacy]))

        self.assertEqual(
            json.loads((self.target / "settings-v1.json").read_text(encoding="utf-8")), {"voice_style": "comet"},
        )
        self.assertFalse((self.target / "late-v1.json").exists())


class LogGateTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.logs = Path(self._temp.name) / "logs"
        patcher = mock.patch.object(zero_chat, "LOGS_DIR", self.logs)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _written(self):
        target = self.logs / "zero_ui.log"
        return target.read_text(encoding="utf-8") if target.exists() else ""

    def test_activity_lines_respect_the_toggle(self):
        with mock.patch("core.app_settings.activity_log_enabled", return_value=False):
            zero_chat.log("overlay mostrado")
            zero_chat.log("Voz [orden] Moonshine=\"abre discord\" | aceptada: abre discord")
        written = self._written()
        self.assertNotIn("overlay mostrado", written)
        self.assertIn("Voz [orden]", written)

    def test_activity_lines_are_saved_when_enabled(self):
        with mock.patch("core.app_settings.activity_log_enabled", return_value=True):
            zero_chat.log("servidor listo")
        self.assertIn("servidor listo", self._written())

    def test_model_calls_follow_the_same_switch(self):
        from core.model_router import model_router

        base = Path(self._temp.name) / "router-logs"
        with mock.patch.object(model_router, "log_dir", str(base)), \
                mock.patch.object(model_router, "log_file", str(base / "zero_system.log")):
            with mock.patch("core.app_settings.activity_log_enabled", return_value=False):
                model_router.log_interaction("ollama", "qwen", 0.1, True)
            self.assertFalse((base / "zero_system.log").exists())
            with mock.patch("core.app_settings.activity_log_enabled", return_value=True):
                model_router.log_interaction("ollama", "qwen", 0.1, True)
            self.assertIn("ÉXITO", (base / "zero_system.log").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
