import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlsplit

import core.opera_music as opera_music
from core import opera_routine


class _OfflineBridge(opera_music.OperaMusicBridge):
    """Puente arrancado sin ninguna extensión conectada."""

    def start(self):
        pass


class OperaMusicTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.folder = Path(self._temp.name) / "opera-music"
        connection = self.folder / "connection.js"
        for name, value in (("EXTENSION_DIR", self.folder), ("_CONNECTION", connection)):
            patcher = mock.patch.object(opera_music, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_stage_extension_copies_files_and_keeps_the_token(self):
        folder = opera_music.stage_extension()

        self.assertEqual(folder, self.folder)
        for name in ("manifest.json", "background.js", "player.js"):
            self.assertEqual(
                (folder / name).read_bytes(), (opera_music._SOURCE / name).read_bytes(),
            )
        token = self._token()
        self.assertTrue(token)

        opera_music.stage_extension()
        self.assertEqual(self._token(), token)

    def test_commands_without_extension_explain_how_to_install_it(self):
        bridge = _OfflineBridge()

        self.assertFalse(bridge.connected)
        for message, status in (
            bridge.play("Instant Crush"),
            bridge.pause(),
            bridge.show(),
            bridge.skip("next"),
        ):
            self.assertEqual(status, "error")
            self.assertIn("Instalar en Opera", message)

    def test_play_sends_every_title_candidate(self):
        bridge = _OfflineBridge()
        requests = []

        def fake_request(request):
            requests.append(request)
            return {"playing": True, "title": "Moonlight Sunrise"}

        bridge._request = fake_request

        message, status = bridge.play(["Moonlight Sunrise", "Moonlight Sundays"])
        self.assertEqual((message, status), ("Reproduciendo Moonlight Sunrise.", "verified"))
        self.assertEqual(requests[0]["queries"], ["Moonlight Sunrise", "Moonlight Sundays"])
        self.assertEqual(requests[0]["query"], "Moonlight Sunrise")

        bridge.play("Instant Crush")
        self.assertEqual(requests[1]["queries"], ["Instant Crush"])

    def test_controls_use_windows_when_extension_reports_no_active_tab(self):
        bridge = _OfflineBridge()
        with mock.patch.object(opera_music, "_send_media_key", return_value=("Enviada", "sent")) as send:
            self.assertEqual(bridge.control("next"), ("Enviada", "sent"))
            bridge._request = mock.Mock(return_value={"systemFallback": True})
            self.assertEqual(bridge.control("resume"), ("Enviada", "sent"))
        bridge._request.assert_called_once_with({"type": "resume", "preferActiveSession": True})
        self.assertEqual(send.call_args_list, [mock.call("next"), mock.call("resume")])

    def test_tab_confirmation_or_error_does_not_repeat_the_control_in_windows(self):
        bridge = _OfflineBridge()
        bridge._request = mock.Mock(side_effect=[{"paused": True}, {"error": "Sin confirmación"}])
        with mock.patch.object(opera_music, "_send_media_key") as send:
            self.assertEqual(bridge.control("pause")[1], "verified")
            self.assertEqual(bridge.control("previous"), ("Sin confirmación", "error"))
        send.assert_not_called()

    def _token(self):
        source = (self.folder / "connection.js").read_text(encoding="utf-8")
        return json.loads(source.split("=", 1)[1].strip().removesuffix(";"))["token"]


class OperaSidebarTests(unittest.TestCase):
    @staticmethod
    def _button(label):
        button = mock.Mock()
        button.element_info.automation_id = "play-button"
        button.window_text.return_value = label
        return button

    def test_search_selects_the_requested_artist_and_ignores_stale_results(self):
        page = mock.Mock()
        cover = self._button("Reproducir Instant Crush - Pomplamoose")
        original = self._button("Reproducir Instant Crush (feat. Julian Casablancas) - Daft Punk")
        with (
            mock.patch.object(opera_routine, "_url", return_value=urlsplit(
                "https://music.youtube.com/search?q=Instant+Crush+de+Daft+Punk",
            )),
            mock.patch.object(opera_routine, "_controls", return_value=[cover, original]),
        ):
            self.assertEqual(opera_routine._matching_track(page, "Instant Crush de Daft Punk"),
                             (original, "Instant Crush (feat. Julian Casablancas)"))
            self.assertIsNone(opera_routine._matching_track(page, "Get Lucky de Daft Punk"))

    def test_only_the_music_document_inside_the_sidebar_can_be_used(self):
        window, panel, music_tab, music_panel = (mock.Mock() for _ in range(4))
        with (
            mock.patch.object(opera_routine, "_player_panel", return_value=panel),
            mock.patch.object(opera_routine, "_controls", side_effect=lambda host, _: (
                [music_tab, music_panel] if host is window else [music_panel]
            )) as controls,
            mock.patch.object(opera_routine, "_url", return_value=urlsplit("https://music.youtube.com/")),
        ):
            self.assertIs(opera_routine._sidebar_music(window), music_panel)
            controls.assert_called_once_with(panel, "Document")

    def test_music_never_launches_a_browser_when_existing_opera_is_unavailable(self):
        from core.voice_intent import PLAY_OPERA_MUSIC

        with (
            mock.patch.object(opera_routine, "_opera_window", return_value=None),
            mock.patch.object(opera_routine.subprocess, "Popen") as launch,
        ):
            message, status = opera_routine.run_opera_command(PLAY_OPERA_MUSIC)

        self.assertEqual(status, "error")
        self.assertIn("tu ventana de Opera GX", message)
        launch.assert_not_called()

    def test_selection_plays_the_exact_track_in_zero_browser(self):
        from queue import SimpleQueue

        from core.music_search import Song
        from zero_chat import ZeroChat

        chat = ZeroChat.__new__(ZeroChat)
        selected = Song("khnokW3Mw24", "Instant Crush", "Daft Punk, Julian Casablancas")
        chat._music_results = (selected,)
        chat._music_destination = "opera"
        chat._dismiss_music = mock.Mock()
        chat._close_voice_session = mock.Mock()
        chat.voice_popup = mock.Mock()
        chat.events = SimpleQueue()

        with (
            mock.patch("core.zero_browser.zero_browser.request",
                       return_value=("Reproduciendo la pista", "verified")) as play,
            mock.patch("zero_chat.log"),
            mock.patch("zero_chat.threading.Thread", side_effect=lambda *, target, **_: mock.Mock(start=target)),
        ):
            chat._choose_music(1)

        play.assert_called_once_with("play", selected)
        self.assertEqual(chat.events.get_nowait(), ("opera_action", "Reproduciendo la pista", "YouTube Music", "verified"))

    def test_open_music_order_maximizes_the_zero_browser(self):
        from core.voice_intent import SHOW_OPERA_TRACK
        from zero_chat import ZeroChat

        chat = ZeroChat.__new__(ZeroChat)
        chat._run_browser = mock.Mock()
        chat.voice_popup = mock.Mock()

        chat._run_opera_action(SHOW_OPERA_TRACK)

        chat._run_browser.assert_called_once_with("maximize")

    def test_chat_routes_music_locally_while_disconnected(self):
        from zero_chat import ZeroChat
        from core.voice_intent import PLAY_DISCORD_TRACK, PLAY_OPERA_TRACK, PREVIOUS_OPERA_TRACK

        chat = ZeroChat.__new__(ZeroChat)
        chat.busy = chat._placeholder_active = chat.connected = False
        chat.entry = mock.Mock()
        chat._append = mock.Mock()
        chat._run_opera_action = mock.Mock()
        chat.entry.get.return_value = "Pon la canción Instant Crush de Daft Punk"
        chat._send()
        chat.entry.get.return_value = "Pon la canción anterior"
        chat._send()
        chat.entry.get.return_value = "Reproduce en Discord la canción Instant Crush de Daft Punk"
        chat._send()
        self.assertEqual(chat._run_opera_action.call_args_list, [
            mock.call(PLAY_OPERA_TRACK + "Instant Crush de Daft Punk"), mock.call(PREVIOUS_OPERA_TRACK),
            mock.call(PLAY_DISCORD_TRACK + "Instant Crush de Daft Punk"),
        ])

    def test_discord_selection_uses_the_chat_sender_for_the_chosen_song(self):
        from queue import SimpleQueue

        from core.music_search import Song
        from zero_chat import ZeroChat

        chat = ZeroChat.__new__(ZeroChat)
        selected = Song("khnokW3Mw24", "Instant Crush", "Daft Punk")
        chat._music_results = (Song("a5uQMwRMHcs", "Instant Crush (video)", "Daft Punk"), selected)
        chat._music_destination = "discord"
        chat._dismiss_music = mock.Mock()
        chat._close_voice_session = mock.Mock()
        chat.voice_popup = mock.Mock()
        chat.events = SimpleQueue()

        with (
            mock.patch("core.discord_music.send_song", return_value=("Publicada en el chat", "verified")) as send,
            mock.patch("zero_chat.log"),
            mock.patch("zero_chat.threading.Thread", side_effect=lambda *, target, **_: mock.Mock(start=target)),
        ):
            chat._choose_music(2)

        send.assert_called_once_with(selected, focus_observed=mock.ANY)
        self.assertEqual(chat.events.get_nowait(), ("opera_action", "Publicada en el chat", "Discord · #general", "verified"))


class ZeroBrowserTests(unittest.TestCase):
    def test_browser_x_hides_the_window_instead_of_closing_it(self):
        import clr  # noqa: F401 · WebView2 ya carga pythonnet cuando ocurre el cierre
        from core import zero_browser

        hidden = []

        class Form:
            def BeginInvoke(self, action):
                action()

            def Hide(self):
                hidden.append(True)

        window = mock.Mock()
        window.native = Form()
        window.focus = True
        with mock.patch.object(zero_browser, "_hide_from_shell") as hide_from_shell:
            self.assertIs(zero_browser._hide_instead_of_closing(window), False)
        hide_from_shell.assert_called_once_with(window)
        self.assertIs(window.focus, False)
        self.assertEqual(hidden, [True])

    def test_closing_from_zero_releases_the_browser(self):
        from core import zero_browser

        window = mock.Mock()
        with mock.patch.object(zero_browser, "_allow_close", True):
            self.assertIsNone(zero_browser._hide_instead_of_closing(window))
        window.native.BeginInvoke.assert_not_called()

    def test_media_controls_do_not_launch_a_closed_browser(self):
        from core.zero_browser import ZeroBrowser

        browser = ZeroBrowser()
        with mock.patch("core.zero_browser.subprocess.Popen") as start:
            for action in ("pause", "resume", "next", "previous", "volume_up", "volume_down"):
                self.assertEqual(browser.request(action)[1], "error")
            self.assertFalse(browser.close())
        start.assert_not_called()

    def test_volume_changes_happen_in_the_player_without_taking_focus(self):
        from core import zero_browser

        window = mock.Mock()
        window.get_current_url.return_value = "https://music.youtube.com/watch?v=khnokW3Mw24"
        window.evaluate_js.return_value = 60
        with mock.patch.object(zero_browser, "_reveal") as reveal:
            message, status = zero_browser._browser_action(window, "volume_up", None)
        self.assertEqual(status, "verified")
        self.assertIn("60%", message)
        self.assertIn("+10", window.evaluate_js.call_args.args[0])
        reveal.assert_not_called()
        window.show.assert_not_called()

        window.evaluate_js.reset_mock()
        window.evaluate_js.return_value = 20
        message, status = zero_browser._browser_action(window, "volume_down", None)
        self.assertEqual(status, "verified")
        self.assertIn("20%", message)
        self.assertIn("-10", window.evaluate_js.call_args.args[0])

    def test_volume_can_be_set_to_an_exact_level(self):
        from core import zero_browser

        window = mock.Mock()
        window.get_current_url.return_value = "https://music.youtube.com/watch?v=khnokW3Mw24"
        window.evaluate_js.return_value = 45
        message, status = zero_browser._browser_action(window, "volume", None, 45)
        self.assertEqual(status, "verified")
        self.assertIn("45%", message)
        self.assertIn("45", window.evaluate_js.call_args.args[0])

        message, status = zero_browser._browser_action(window, "volume", None, 140)
        self.assertIn("100", window.evaluate_js.call_args.args[0])
        message, status = zero_browser._browser_action(window, "volume", None, "alto")
        self.assertEqual(status, "error")

    def test_volume_reports_when_the_player_has_no_track(self):
        from core import zero_browser

        window = mock.Mock()
        window.get_current_url.return_value = "https://music.youtube.com/"
        window.evaluate_js.return_value = None
        message, status = zero_browser._browser_action(window, "volume_up", None)
        self.assertEqual(status, "error")
        self.assertIn("volumen", message)

    def test_now_playing_prefers_the_players_per_track_times(self):
        from core import zero_browser

        # En autoplay el <video> engancha las pistas en una línea de tiempo
        # continua; la posición y la duración de la canción son las del
        # reproductor, no las de ese elemento.
        script = zero_browser._NOW_PLAYING
        self.assertIn("player.getCurrentTime()", script)
        self.assertIn("player.getDuration()", script)

    def test_seek_uses_the_player_timeline(self):
        from core import zero_browser

        window = mock.Mock()
        window.get_current_url.return_value = "https://music.youtube.com/watch?v=khnokW3Mw24"
        window.evaluate_js.return_value = 30.0
        message, status = zero_browser._browser_action(window, "seek", None, 30.0)
        self.assertEqual(status, "verified")
        script = window.evaluate_js.call_args.args[0]
        self.assertIn("player.seekTo", script)
        self.assertIn("player.getCurrentTime()", script)

    def test_show_answers_before_a_slow_song_request_finishes(self):
        import time
        from queue import Queue
        from threading import Thread

        from core.zero_browser import ZeroBrowser

        browser = ZeroBrowser()
        output, written, results = Queue(), [], {}

        class Reader:
            def __iter__(self):
                return self

            def __next__(self):
                line = output.get()
                if line is None:
                    raise StopIteration
                return line

            def close(self):
                pass

        class Writer:
            def write(self, line):
                written.append(json.loads(line))

            def flush(self):
                pass

        process = mock.Mock()
        process.poll.return_value = None
        process.stdout = Reader()
        process.stdin = Writer()
        with mock.patch("core.zero_browser.subprocess.Popen", return_value=process):
            browser._start(background=True)
        self.addCleanup(output.put, None)

        def reply(action, message):
            token = next(item["token"] for item in written if item["action"] == action)
            output.put(f"ZERO_BROWSER {json.dumps({'token': token, 'message': message, 'status': 'verified'})}\n")

        def request(action):
            results[action] = browser.request(action)

        def wait_for(count):
            deadline = time.monotonic() + 5
            while len(written) < count and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertEqual(len(written), count)

        play = Thread(target=request, args=("play",))
        play.start()
        wait_for(1)
        show = Thread(target=request, args=("show",))
        show.start()
        wait_for(2)
        reply("show", "Abrí el navegador de Zero.")
        show.join(5)
        self.assertFalse(show.is_alive())
        self.assertTrue(play.is_alive(), "show no debe esperar a que termine la canción")
        self.assertEqual(results["show"], ("Abrí el navegador de Zero.", "verified"))

        reply("play", "Reproduciendo la pista.")
        play.join(5)
        self.assertEqual(results["play"], ("Reproduciendo la pista.", "verified"))

    def test_replies_keep_working_with_a_zero_started_before_the_update(self):
        from core.zero_browser import _reply_event

        # Un Zero ya abierto envía peticiones sin token y espera una lista.
        self.assertEqual(_reply_event({"action": "show"}, ("Abrí", "verified")), ["Abrí", "verified"])
        self.assertEqual(
            _reply_event({"action": "show", "token": "abc"}, ("Abrí", "verified")),
            {"token": "abc", "message": "Abrí", "status": "verified"},
        )

    def test_browser_address_supports_search_and_web_urls(self):
        from core.zero_browser import navigation_url

        self.assertEqual(navigation_url("music.youtube.com"), "https://music.youtube.com")
        self.assertEqual(navigation_url("Daft Punk"), "https://www.google.com/search?q=Daft+Punk")
        self.assertEqual(navigation_url("Daft Punk", music=True),
                         "https://music.youtube.com/search?q=Daft+Punk")
        self.assertEqual(navigation_url("https://example.com/x", music=True),
                         "https://example.com/x")
        with self.assertRaises(ValueError):
            navigation_url("file:///C:/Windows")


class MusicPickerTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk

        from core.music_search import Song

        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(self.root.destroy)
        self.root.withdraw()
        self.songs = tuple(Song(f"khnokW3Mw{index:02d}", f"Canción {index}", "Artista") for index in range(12))

    def _picker(self, **options):
        from core.music_picker import show_music_picker

        with (
            mock.patch("core.music_picker.monitor_bounds", return_value=(0, 0, 1920, 1080)),
            mock.patch("core.music_picker.place_window"),
        ):
            picker = show_music_picker(self.root, "consulta", self.songs[:6], "opera", lambda: None, **options)
        self.addCleanup(picker.destroy)
        return picker

    def test_list_matches_the_voice_panel_width_and_monitor(self):
        anchor = (1474, 23, 395, 154)
        geometry = self._picker(anchor=anchor, bounds=(0, 0, 1920, 1080)).window.geometry()
        self.assertEqual(geometry, "395x%s+1474+185" % geometry.split("x")[1].split("+")[0])

    def test_list_starts_at_the_shared_margin_without_a_panel(self):
        geometry = self._picker().window.geometry()
        self.assertTrue(geometry.startswith("438x"), geometry)
        self.assertTrue(geometry.endswith("+1474+8"), geometry)

    def test_next_page_repaints_the_rows_and_keeps_the_panel_width(self):
        anchor = (1474, 23, 395, 154)
        picker = self._picker(anchor=anchor, bounds=(0, 0, 1920, 1080), pages=2)
        self.assertEqual(len(picker.rows), 6)
        picker.show_page(self.songs[6:], page=1, pages=2)
        self.assertEqual(set(picker.rows), {song.video_id for song in self.songs[6:]})
        self.assertIn("Página 2 de 2", picker.footer.cget("text"))
        self.assertTrue(picker.window.geometry().startswith("395x"))

    def test_list_follows_the_voice_panel_to_the_secondary_monitor(self):
        geometry = self._picker(anchor=(-1000, 23, 395, 154), bounds=(-1536, 0, 0, 864)).window.geometry()
        self.assertTrue(geometry.endswith("-1000+185"), geometry)


if __name__ == "__main__":
    unittest.main()
