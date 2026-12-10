import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import core.app_settings as app_settings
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
