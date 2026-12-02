import unittest
from unittest import mock

import tools.apps as apps
from core.voice_intent import resolve_command


CATALOG = {
    "blood strike": "blood strike",
    "halo the master chief collection": "halo the master chief collection",
    "wondershare filmora 14": "wondershare filmora 14",
    "calculadora": "calculadora",
    "blasphemous": "blasphemous",
}


class CloseVoiceAppTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(apps, "_voice_catalog", lambda steam_only=False: CATALOG)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_misheard_names_resolve_to_installed_apps(self):
        cases = {
            "bloomstreet": "blood strike",
            "vlad straik": "blood strike",
            "bloodstrike": "blood strike",
            "blod estraik": "blood strike",
        }
        for heard, expected in cases.items():
            self.assertEqual(apps.close_voice_app(heard), expected, heard)

    def test_unique_prefix_matches_full_title(self):
        self.assertEqual(
            apps.close_voice_app("halo"), "halo the master chief collection",
        )

    def test_mute_h_and_j_confusions_are_tolerated(self):
        self.assertEqual(
            apps.close_voice_app("jalo"), "halo the master chief collection",
        )
        self.assertEqual(
            apps.close_voice_app("jalo the master chief collection"),
            "halo the master chief collection",
        )

    def test_distinctive_word_and_extra_words_resolve(self):
        self.assertEqual(apps.close_voice_app("filmora"), "wondershare filmora 14")
        self.assertEqual(apps.close_voice_app("filmora 14"), "wondershare filmora 14")
        self.assertEqual(apps.close_voice_app("master chief"), "halo the master chief collection")

    def test_unrelated_words_are_rejected(self):
        for heard in ("clima", "documentos", "hazme un cafe"):
            self.assertIsNone(apps.close_voice_app(heard), heard)

    def test_ambiguous_candidates_are_rejected(self):
        catalog = {"blabla uno": "blabla uno", "blabla dos": "blabla dos"}
        with mock.patch.object(apps, "_voice_catalog", lambda steam_only=False: catalog):
            self.assertIsNone(apps.close_voice_app("blabla"))


class LaunchVerificationTests(unittest.TestCase):
    def test_store_windows_from_launchers_do_not_count(self):
        entries = [{"title": "Halo: The Master Chief Collection", "process": "steamwebhelper"}]
        with mock.patch("tools.windows_control.window_entries", return_value=entries), \
                mock.patch.object(apps, "_steam_game_processes", return_value=set()):
            result = apps._verify_launch(["halo"], "Steam", set(), timeout=0.05)
        self.assertIsNone(result)

    def test_real_game_window_counts(self):
        entries = [{"title": "Halo: The Master Chief Collection", "process": "mcc-win64-shipping"}]
        with mock.patch("tools.windows_control.window_entries", return_value=entries):
            result = apps._verify_launch(["halo the master chief collection"], "Steam", set(), timeout=0.2)
        self.assertEqual(result, {"window_title": "Halo: The Master Chief Collection"})

    def test_new_steam_game_process_counts(self):
        with mock.patch("tools.windows_control.window_entries", return_value=[]), \
                mock.patch.object(apps, "_steam_game_processes", return_value={"mccwin64shipping"}):
            result = apps._verify_launch(["halo"], "Steam", set(), timeout=0.2)
        self.assertEqual(result, {"process": "mccwin64shipping"})


class MenuShortcutTests(unittest.TestCase):
    def test_steam_url_shortcuts_report_steam(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as folder:
            shortcut = Path(folder) / "Halo.url"
            shortcut.write_text(
                "[InternetShortcut]\nURL=steam://rungameid/976730\n", encoding="utf-8",
            )
            self.assertEqual(apps._menu_via(str(shortcut)), "Steam")
            other = Path(folder) / "Otro.url"
            other.write_text("[InternetShortcut]\nURL=https://example.com\n", encoding="utf-8")
            self.assertEqual(apps._menu_via(str(other)), "menu inicio")


class VoiceCommandIntegrationTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(apps, "_voice_catalog", lambda steam_only=False: CATALOG)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_voice_resolves_misheard_app_names(self):
        with mock.patch("tools.apps.exact_voice_app", return_value=None):
            self.assertEqual(resolve_command("abre bloomstreet", exact_only=True), "abre blood strike")
            self.assertEqual(resolve_command("abre halo", exact_only=True),
                             "abre halo the master chief collection")
            self.assertEqual(resolve_command("abre vlad straik"), "abre blood strike")

    def test_unknown_order_is_still_rejected(self):
        with mock.patch("tools.apps.exact_voice_app", return_value=None):
            self.assertIsNone(resolve_command("abre el clima en medellin", exact_only=True))


if __name__ == "__main__":
    unittest.main()
