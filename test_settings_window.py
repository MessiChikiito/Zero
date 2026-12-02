import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

import core.app_settings as app_settings
import core.voice_settings as voice_settings
import zero_chat


class SettingsWindowTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(self.root.destroy)
        self.root.withdraw()

        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        base = Path(self._temp.name)
        for module, name in ((app_settings, "settings-v1.json"), (voice_settings, "voice-settings-v1.json")):
            patcher = mock.patch.object(module, "PATH", base / name)
            patcher.start()
            self.addCleanup(patcher.stop)

        self.logs = base / "logs"
        patcher = mock.patch.object(zero_chat, "LOGS_DIR", self.logs)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_log_toggle_is_saved(self):
        window = zero_chat.SettingsWindow(self.root)
        self.addCleanup(window.window.destroy)
        window.log_enabled.set(False)
        window._toggle_log()
        self.assertFalse(app_settings.read_settings()["log_enabled"])
        window.log_enabled.set(True)
        window._toggle_log()
        self.assertTrue(app_settings.read_settings()["log_enabled"])

    def test_animation_picker_applies_and_persists_each_available_style(self):
        from core.voice_animation import STYLES

        update = mock.Mock()
        window = zero_chat.SettingsWindow(self.root, on_visual=update)
        self.addCleanup(window.window.destroy)
        self.root.update()
        self.assertEqual(tuple(window.visual_picker["values"]), tuple(STYLES.values()))
        window.tabs.select(1)
        self.root.update()
        for key, label in STYLES.items():
            window.visual_choice.set(label)
            window.visual_picker.event_generate("<<ComboboxSelected>>")
            self.root.update()
            self.assertEqual(app_settings.voice_style(), key)
        self.assertEqual(update.call_args_list, [mock.call(key) for key in STYLES])

    def test_phrases_are_saved_for_a_command(self):
        window = zero_chat.SettingsWindow(self.root)
        self.addCleanup(window.window.destroy)
        window.command.set("abre discord")
        window._load()
        self.assertEqual(window.target, "abre discord")
        window.phrases.delete("1.0", "end")
        window.phrases.insert("1.0", "abre el discord\nentra al discord")
        window._save()
        saved = voice_settings.read_settings()["aliases"]["abre discord"]
        self.assertIn("abre el discord", saved)
        self.assertIn("entra al discord", saved)

    def test_reloading_the_same_command_preserves_the_draft_when_declined(self):
        window = zero_chat.SettingsWindow(self.root)
        self.addCleanup(window.window.destroy)
        window.phrases.insert("end", "\nfrase todavía sin guardar")
        with mock.patch("tkinter.messagebox.askyesno", side_effect=[False, True]) as confirm:
            window._load()
            self.assertIn("frase todavía sin guardar", window.phrases.get("1.0", "end"))
            window._load()
            self.assertNotIn("frase todavía sin guardar", window.phrases.get("1.0", "end"))
        self.assertEqual(confirm.call_count, 2)

    def test_probe_explains_known_and_unknown_phrases(self):
        window = zero_chat.SettingsWindow(self.root)
        self.addCleanup(window.window.destroy)
        window.probe.set("aurel discord")
        window._probe()
        self.assertIn("abre discord", window.status.get())
        window.probe.set("hazme un cafe")
        window._probe()
        self.assertIn("no ejecuta nada", window.status.get())

    def test_log_viewer_reads_and_filters(self):
        self.logs.mkdir(parents=True, exist_ok=True)
        (self.logs / "zero_ui.log").write_text(
            "2026-11-30 10:00:00 overlay mostrado\n2026-11-30 10:00:01 servidor listo\n",
            encoding="utf-8",
        )
        viewer = zero_chat.LogViewer(self.root)
        self.addCleanup(viewer._close)
        content = viewer.text.get("1.0", "end")
        self.assertIn("servidor listo", content)
        viewer.filter.set("overlay")
        viewer.refresh()
        content = viewer.text.get("1.0", "end")
        self.assertIn("overlay mostrado", content)
        self.assertNotIn("servidor listo", content)


if __name__ == "__main__":
    unittest.main()
