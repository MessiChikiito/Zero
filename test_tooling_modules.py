import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import app_profiles, chat_history, crash_log, update_check, usage_stats


class CrashLogTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.folder = Path(self._temp.name)

    def _fail(self, message="boom"):
        try:
            raise ValueError(message)
        except ValueError:
            return sys.exc_info()

    def test_records_traceback_and_breadcrumbs(self):
        crash_log.note("orden: abre opera")
        crash_log.record("prueba", *self._fail(), folder=self.folder)

        text = crash_log.path(self.folder).read_text(encoding="utf-8")
        self.assertIn("ValueError: boom", text)
        self.assertIn("orden: abre opera", text)
        self.assertIn("MainThread", text)

    def test_repeats_are_summarised(self):
        for _ in range(crash_log.MAX_SAME + 3):
            crash_log.record("prueba", *self._fail("igual"), folder=self.folder)

        text = crash_log.path(self.folder).read_text(encoding="utf-8")
        self.assertIn("Traceback", text)
        self.assertIn("repetido", text)

    def test_large_file_is_rotated_on_install(self):
        target = crash_log.path(self.folder)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("x" * (crash_log.MAX_BYTES + 10), encoding="utf-8")
        try:
            crash_log.install(self.folder)
        finally:
            crash_log.close()

        self.assertTrue(target.with_suffix(".1.log").exists())
        self.assertLess(target.stat().st_size, crash_log.MAX_BYTES)

    def test_install_hooks_python_exceptions(self):
        original = sys.excepthook
        try:
            crash_log.install(self.folder)
            self.assertIs(sys.excepthook, crash_log._hooked)
        finally:
            sys.excepthook = original
            crash_log.close()

    def test_install_rotates_before_opening(self):
        target = crash_log.path(self.folder)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("x" * (crash_log.MAX_BYTES + 10), encoding="utf-8")
        try:
            crash_log.install(self.folder)
        finally:
            crash_log.close()

        self.assertTrue(target.with_suffix(".1.log").exists())
        self.assertLess(target.stat().st_size, crash_log.MAX_BYTES)

    def test_install_rotates_before_opening(self):
        target = crash_log.path(self.folder)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("x" * (crash_log.MAX_BYTES + 10), encoding="utf-8")
        try:
            crash_log.install(self.folder)
        finally:
            crash_log.close()

        self.assertTrue(target.with_suffix(".1.log").exists())
        self.assertLess(target.stat().st_size, crash_log.MAX_BYTES)

    def test_tk_handler_is_attached(self):
        class FakeRoot:
            report_callback_exception = None

        root = FakeRoot()
        crash_log.attach_tk(root)

        self.assertTrue(callable(root.report_callback_exception))


class DoctorTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.base = Path(self._temp.name)

    def test_render_marks_failures_and_warns(self):
        from tools import doctor

        output = doctor.render([
            doctor.Check("ok", "Python", "3.13"),
            doctor.Check("warn", "Ollama", "no responde"),
            doctor.Check("fail", "Dependencias", "faltan 2"),
        ])

        self.assertIn("[ OK ] Python: 3.13", output)
        self.assertIn("[AVISO] Ollama", output)
        self.assertIn("[FALLA] Dependencias", output)
        self.assertIn("1 problemas graves y 1 avisos", output)

    def test_missing_project_files_are_reported(self):
        from tools import doctor

        checks = doctor._check_files(self.base)
        required = [check for check in checks if check.label != "Archivo .env"]

        self.assertEqual(len(required), 3)
        self.assertTrue(all(check.status == "fail" for check in required))
        self.assertTrue(all("falta" in check.detail for check in required))

    def test_env_without_values_warns(self):
        from tools import doctor

        (self.base / ".env").write_text("ZERO_MIC=\nDEEPSEEK_API_KEY=abc\n", encoding="utf-8")

        checks = doctor._check_files(self.base)
        env = next(check for check in checks if check.label == "Archivo .env")

        self.assertEqual(env.status, "warn")
        self.assertIn("ZERO_MIC", env.detail)


class ChatHistoryTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.folder = Path(self._temp.name)

    def test_add_and_recent_keep_order(self):
        chat_history.add("TÚ", "abre opera", folder=self.folder)
        chat_history.add("ZERO", "Listo", folder=self.folder)

        messages = chat_history.recent(folder=self.folder)

        self.assertEqual([message["text"] for message in messages], ["abre opera", "Listo"])
        self.assertEqual(chat_history.count(folder=self.folder), 2)

    def test_search_filters_by_text(self):
        chat_history.add("TÚ", "pon música de sabrina", folder=self.folder)
        chat_history.add("TÚ", "abre discord", folder=self.folder)

        found = chat_history.search("sabrina", folder=self.folder)

        self.assertEqual(len(found), 1)
        self.assertIn("sabrina", found[0]["text"])

    def test_empty_text_is_not_stored(self):
        chat_history.add("TÚ", "   ", folder=self.folder)
        self.assertEqual(chat_history.count(folder=self.folder), 0)

    def test_clear_removes_everything(self):
        chat_history.add("TÚ", "hola", folder=self.folder)
        chat_history.clear(folder=self.folder)
        self.assertEqual(chat_history.count(folder=self.folder), 0)

    def test_restored_messages_are_not_saved_again(self):
        import tkinter as tk

        import zero_chat

        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(root.destroy)
        root.withdraw()
        chat = zero_chat.ZeroChat.__new__(zero_chat.ZeroChat)
        chat.transcript = tk.Text(root)
        chat.welcome = mock.Mock()
        chat.welcome.winfo_manager.return_value = ""
        chat.transcript.tag_configure("recalled", foreground="gray")

        chat._append("mensaje recuperado", "user", remember=False)
        chat._append("— Ahora —", "recalled", remember=False)

        self.assertIn("mensaje recuperado", chat.transcript.get("1.0", "end-1c"))
        self.assertEqual(chat_history.count(folder=self.folder), 0)

    def test_previous_session_returns_only_the_closed_one(self):
        chat_history.begin_session(folder=self.folder)
        chat_history.add("TÚ", "sesión vieja", folder=self.folder)
        chat_history.add("ZERO", "respuesta vieja", folder=self.folder)
        chat_history.begin_session(folder=self.folder)
        chat_history.add("TÚ", "sesión nueva", folder=self.folder)
        chat_history.begin_session(folder=self.folder)

        messages = chat_history.previous_session(folder=self.folder)

        self.assertEqual([message["text"] for message in messages], ["sesión nueva"])

    def test_first_session_has_nothing_to_restore(self):
        chat_history.begin_session(folder=self.folder)

        self.assertEqual(chat_history.previous_session(folder=self.folder), [])

    def test_an_empty_launch_does_not_hide_the_last_conversation(self):
        chat_history.begin_session(folder=self.folder)
        chat_history.add("TÚ", "hola", folder=self.folder)
        chat_history.begin_session(folder=self.folder)  # arranque que no escribe nada
        chat_history.begin_session(folder=self.folder)

        self.assertEqual([m["text"] for m in chat_history.previous_session(folder=self.folder)], ["hola"])

    def test_restore_is_limited(self):
        chat_history.begin_session(folder=self.folder)
        for index in range(30):
            chat_history.add("TÚ", f"mensaje {index}", folder=self.folder)
        chat_history.begin_session(folder=self.folder)

        messages = chat_history.previous_session(limit=5, folder=self.folder)

        self.assertEqual([message["text"] for message in messages],
                         [f"mensaje {index}" for index in range(25, 30)])


class UsageStatsTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.folder = Path(self._temp.name)

    def test_summary_counts_orders_and_latency(self):
        usage_stats.record("abre opera", ok=True, ms=1.5, folder=self.folder)
        usage_stats.record("abre opera", ok=True, ms=0.5, folder=self.folder)
        usage_stats.record("rompe", ok=False, folder=self.folder)
        usage_stats.record("", kind="activacion", folder=self.folder)

        data = usage_stats.summary(folder=self.folder)

        self.assertEqual((data["orders"], data["ok"], data["fail"]), (3, 2, 1))
        self.assertEqual(data["avg_ms"], 1000)
        self.assertEqual(data["wakes"], 1)
        self.assertEqual(data["failures"][0][0], "rompe")
        self.assertIn("3 órdenes", usage_stats.describe(data))

    def test_describe_without_data(self):
        text = usage_stats.describe(usage_stats.summary(folder=self.folder))
        self.assertIn("todavía", text.lower())

    def test_clear_removes_events(self):
        usage_stats.record("x", folder=self.folder)
        usage_stats.clear(folder=self.folder)

        self.assertEqual(usage_stats.summary(folder=self.folder)["orders"], 0)


class AppProfileTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.path = Path(self._temp.name) / "profiles-v1.json"

    def test_save_and_load_roundtrip(self):
        with mock.patch.object(app_profiles, "PATH", self.path):
            app_profiles.save([{"exe": "Opera.EXE", "volume": 30, "quiet": True}])
            profiles = app_profiles.load()

        self.assertEqual(profiles[0]["exe"], "opera.exe")
        self.assertEqual(profiles[0]["volume"], 30)
        self.assertTrue(profiles[0]["quiet"])
        self.assertEqual(profiles[0]["label"], "opera.exe")

    def test_invalid_volume_and_entries_are_discarded(self):
        with mock.patch.object(app_profiles, "PATH", self.path):
            app_profiles.save([{"exe": "opera.exe", "volume": 300}, {"volume": 20}, "basura"])
            profiles = app_profiles.load()

        self.assertEqual(len(profiles), 1)
        self.assertIsNone(profiles[0]["volume"])

    def test_match_ignores_case(self):
        profiles = [{"exe": "opera.exe", "label": "Opera", "volume": None, "quiet": False}]

        self.assertIsNotNone(app_profiles.match("OPERA.EXE", profiles))
        self.assertIsNone(app_profiles.match("discord.exe", profiles))
        self.assertIsNone(app_profiles.match("", profiles))

    def test_corrupt_file_returns_empty(self):
        self.path.write_text("{no es json", encoding="utf-8")
        with mock.patch.object(app_profiles, "PATH", self.path):
            self.assertEqual(app_profiles.load(), [])


class UpdateCheckTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.folder = Path(self._temp.name)

    def test_folder_without_git_reports_it(self):
        info = update_check.check(self.folder, fetch=False)
        self.assertEqual(info["state"], "sin-git")

    def test_behind_and_ahead_are_parsed(self):
        with mock.patch.object(update_check, "_git") as git:
            git.side_effect = [
                (0, "main"),
                (0, ""),
                (0, "origin/main"),
                (0, ""),
                (0, "2\t1"),
                (0, "abc123 commit nuevo\n"),
            ]

            info = update_check.check(self.folder, fetch=True)

        self.assertEqual(info["state"], "nuevos")
        self.assertEqual((info["ahead"], info["behind"]), (2, 1))
        self.assertEqual(info["commits"], ["abc123 commit nuevo"])

    def test_offline_fetch_is_reported(self):
        with mock.patch.object(update_check, "_git") as git:
            git.side_effect = [(0, "main"), (0, ""), (0, "origin/main"),
                               (128, "fatal: unable to access")]

            info = update_check.check(self.folder, fetch=True)

        self.assertEqual(info["state"], "sin-red")
        self.assertIn("unable to access", info["detail"])

    def test_apply_refuses_with_local_changes(self):
        with mock.patch.object(update_check, "_git", return_value=(0, " M zero_chat.py")):
            ok, message = update_check.apply(self.folder)

        self.assertFalse(ok)
        self.assertIn("sin confirmar", message)


if __name__ == "__main__":
    unittest.main()
