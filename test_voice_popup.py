import queue
import tkinter as tk
import unittest
from threading import Event
from unittest.mock import Mock, patch

from PIL import Image, ImageTk

from core.hud_settings import HudSettings, panel_height, panel_position
from core.voice_hud import VisorProjection, wake_allowed_on_monitor
from core.window_motion import animate_frames, smootherstep
from zero_chat import ACCENT, VoicePopup, ZeroChat


class AnimationTests(unittest.TestCase):
    def test_wake_monitor_filter_uses_the_foreground_window(self):
        with patch("core.voice_hud._foreground_monitor_info", return_value={
            "Device": r"\\.\DISPLAY2", "Flags": 0,
        }) as foreground:
            self.assertTrue(wake_allowed_on_monitor("any"))
            foreground.assert_not_called()
            self.assertTrue(wake_allowed_on_monitor(r"\\.\DISPLAY2"))
            self.assertFalse(wake_allowed_on_monitor(r"\\.\DISPLAY1"))
            self.assertFalse(wake_allowed_on_monitor("primary"))
            foreground.return_value = {"Device": r"\\.\DISPLAY2", "Flags": 1}
            self.assertTrue(wake_allowed_on_monitor("primary"))
            foreground.return_value = None
            self.assertFalse(wake_allowed_on_monitor("primary"))

    def test_smootherstep_starts_and_ends_soft(self):
        self.assertEqual(smootherstep(0.0), 0.0)
        self.assertAlmostEqual(smootherstep(0.5), 0.5, places=6)
        self.assertEqual(smootherstep(1.0), 1.0)
        values = [smootherstep(index / 20) for index in range(21)]
        self.assertEqual(values, sorted(values))
        # Los primeros y últimos tramos avanzan poco: entrada y salida suaves.
        self.assertLess(values[1] - values[0], 0.01)
        self.assertLess(values[-1] - values[-2], 0.01)

    def test_window_motion_uses_more_frames_at_higher_refresh_without_changing_duration(self):
        frame_counts = []
        for refresh in (100, 144):
            with self.subTest(refresh=refresh):
                clock = [0.0]
                scheduled = []
                window = Mock()
                window.after.side_effect = lambda delay, callback: scheduled.append((delay, callback))
                frames = []
                done = Mock()
                with (patch("core.window_motion.display_refresh_rate", return_value=refresh),
                      patch("core.window_motion.time.perf_counter", side_effect=lambda: clock[0])):
                    animate_frames(window, 340, frames.append, on_done=done)
                    while scheduled:
                        delay, callback = scheduled.pop(0)
                        clock[0] += delay / 1000
                        callback()
                self.assertAlmostEqual(clock[0], 0.340, delta=0.001)
                self.assertEqual((frames[0], frames[-1]), (0.0, 1.0))
                done.assert_called_once()
                frame_counts.append(len(frames))
        self.assertGreater(frame_counts[1], frame_counts[0])

    def test_popup_slide_is_slow_enough_to_read(self):
        self.assertGreaterEqual(HudSettings().enter_ms, 400)
        self.assertGreaterEqual(HudSettings().exit_ms, 300)

    def test_curvature_bends_all_edges_and_magnifies_the_center_even_without_tilt(self):
        straight = VisorProjection(tilt=0, curve=0)
        curved = VisorProjection(tilt=0, curve=300)
        middle = curved.width / 2
        self.assertEqual(straight.point(0, 0), (0, 0))
        self.assertEqual(curved.point(middle, 0), straight.point(middle, 0))
        self.assertGreater(curved.point(0, 0)[1], 10)
        self.assertAlmostEqual(curved.point(0, 0)[1], curved.point(curved.width, 0)[1])
        mid_height = curved.height / 2
        self.assertEqual(curved.point(0, mid_height)[0], 0)
        self.assertGreater(curved.point(0, 0)[0], 20)
        self.assertGreater(curved.point(middle + 20, mid_height)[0] - middle, 22)

    def test_lens_inverse_maps_rendered_points_back_to_the_content(self):
        for tilt in (-250, 0, 250):
            visor = VisorProjection(height=250, tilt=tilt, curve=300, scale=1.55)
            for x, y in ((0, 0), (476, 250), (20, 223), (75, 55), (238, 125), (340, 28)):
                source = visor.unproject(*visor.point(x, y))
                self.assertAlmostEqual(source[0], x)
                self.assertAlmostEqual(source[1], y)


class VoicePopupTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(self.root.destroy)
        self.root.withdraw()

    def test_ai_answer_streams_in_place_among_other_chat_messages(self):
        chat = ZeroChat.__new__(ZeroChat)
        chat.transcript = tk.Text(self.root)
        chat.welcome = Mock()
        chat.welcome.winfo_manager.return_value = ""
        chat._append("Pregunta", "user")
        chat._show_ai_text("Van ", False)
        self.assertIn("ZERO\nVan ", chat.transcript.get("1.0", "end-1c"))
        chat._append("Otro comando", "system")
        chat._show_ai_text("dos", False)
        self.assertTrue(chat._finish_ai_text("Van **dos**"))
        history = chat.transcript.get("1.0", "end-1c")
        self.assertIn("ZERO\nVan dos\nOtro comando", history)
        self.assertEqual(history.count("ZERO"), 1)

        chat._append("Segunda pregunta", "user")
        chat._show_ai_text("Respuesta cancelada", False)
        chat._append("Resultado independiente", "system")
        self.assertTrue(chat._finish_ai_text())
        history = chat.transcript.get("1.0", "end-1c")
        self.assertNotIn("Respuesta cancelada", history)
        self.assertIn("Otro comando", history)
        self.assertIn("Resultado independiente", history)

    def test_window_description_keeps_animated_hud_until_completion_or_explicit_close(self):
        from core.voice_intent import AI_EXPLAIN_WINDOW, CLOSE_POPUP
        from core.wake_word import IDLE_CLOSE, IDLE_NOTICE

        with patch.dict("os.environ", {"ZERO_ANIM": "1"}):
            popup = VoicePopup(self.root)
        chat = ZeroChat.__new__(ZeroChat)
        chat.root, chat.voice_popup, chat.events = self.root, popup, queue.Queue()
        chat.voice_session = Event()
        chat.voice_session.set()
        chat.voice_level = 0
        chat.busy = chat._ai_busy = chat._ai_hud_pending = False
        chat.pending_voice_command = None
        chat.accept_voice_command = True
        chat._ai_generation = 0
        chat._ai_exchanges = []
        chat._append = Mock()
        chat._finish_ai_text = Mock(return_value=False)
        with (patch("zero_chat.threading.Thread"), patch("zero_chat.log"), patch("zero_chat.sound")):
            chat._on_voice_command(AI_EXPLAIN_WINDOW)
            self.assertTrue(chat._voice_listener_busy())
            self.assertEqual(popup._view._caption_text[0], "Pensando…")
            self.assertEqual(popup._mode, "working")
            self.assertIsNone(popup._dismiss_job)
            for command in (IDLE_NOTICE, IDLE_CLOSE, AI_EXPLAIN_WINDOW):
                chat._on_voice_command(command)
            self.assertEqual(popup._view._caption_text[0], "Pensando…")

            chat.events.put(("ai_response", 0, True, True, "Modo IA", "No respondió.", True, "prompt"))
            chat._drain()
            self.assertFalse(chat._voice_listener_busy())
            self.assertEqual(popup._view._caption_text[1], "No respondió.")
            self.assertEqual(popup._mode, "error")
            self.assertIsNotNone(popup._dismiss_job)

            chat._on_voice_wake()
            chat._on_voice_command(AI_EXPLAIN_WINDOW)
            cancel = chat._ai_cancel
            chat._on_voice_command(CLOSE_POPUP)
            self.assertTrue(cancel.is_set())
            self.assertFalse(chat._ai_hud_pending)
            chat.events.put(("ai_response", 0, True, True, "Ollama", "Respuesta tardía", False, "prompt"))
            chat._drain()
            self.assertFalse(chat._ai_busy)
            self.assertNotEqual(popup._view._caption_text[1], "Respuesta tardía")

    def test_media_card_is_below_the_hud_and_preserves_its_size(self):
        with patch.dict("os.environ", {"ZERO_ANIM": "0"}):
            popup = VoicePopup(self.root)
        with patch("zero_chat.monitor_bounds", return_value=(0, 0, 1000, 700)):
            popup.show(HudSettings(y_pct=100, padding_y=0, show_figure=False, show_edges=False))
        self.root.update_idletasks()
        layout_size = (popup.window.winfo_width(), popup.window.winfo_height())
        self.assertIsNone(popup._view.art)
        cover = Image.new("RGBA", (80, 80), "blue")
        popup.show_media("Pista", "Artista · En pausa", cover)
        self.root.update_idletasks()
        media = popup._media_card
        self.assertEqual(popup.canvas.itemcget(media.item, "state"), "normal")
        self.assertIsNone(popup._view.art)
        self.assertEqual(popup._view._caption_text, ("Multimedia", ""))
        left, seam, width = popup._view.media_join
        self.assertEqual(popup.canvas.coords(media.item), [left, seam])
        self.assertEqual(media.size[0], width)
        self.assertLessEqual(popup.window.winfo_rooty() + popup.window.winfo_height(), 700)
        self.assertEqual((popup.window.winfo_width(), popup.window.winfo_height()),
                         (layout_size[0], seam + media.size[1]))
        self.assertEqual(media.visible, media.size[1])
        self.assertEqual(popup.canvas.find_below(popup._view.frame), (media.item,))
        anchor = popup.window.winfo_rooty()
        popup._media_reveal = 0.5
        popup._paint_position(0, 1)
        self.root.update_idletasks()
        self.assertEqual(popup.window.winfo_rooty(), anchor)
        self.assertEqual(popup.canvas.coords(media.item), [left, seam])
        self.assertEqual(media.photo.height(), round(media.size[1] / 2))
        popup.hide()
        self.root.update_idletasks()
        self.assertEqual(popup.canvas.itemcget(media.item, "state"), "hidden")
        self.assertEqual(popup._window_size, layout_size)
        popup.show(HudSettings(show_figure=False, show_edges=False))
        self.root.update_idletasks()
        self.assertEqual((popup.window.winfo_width(), popup.window.winfo_height()), popup._window_size)
        popup.show_media("Multimedia", "Sin sesión", None)
        self.assertEqual(popup.canvas.itemcget(media.item, "state"), "normal")
        popup.update("Escuchando", "", mode="listen")
        self.assertEqual(popup.canvas.itemcget(media.item, "state"), "hidden")
        self.assertIsNone(popup._view.art)

    def test_media_displays_for_at_least_eight_seconds_after_reveal(self):
        popup = VoicePopup(self.root)
        popup.show(HudSettings(result_ms=1500, show_edges=False))
        with patch.object(popup, "_animate_media_card") as animate, patch.object(popup, "dismiss_after") as dismiss:
            popup.show_media("Pista", "", None)
            self.assertEqual(animate.call_args.args, (1.0, 580))
            self.assertEqual(dismiss.call_count, 1)
            animate.call_args.kwargs["on_done"]()
            self.assertGreaterEqual(dismiss.call_args.args[0], 8000)

    def test_media_bars_fall_silent_and_release_monitor_when_hidden(self):
        with patch.dict("os.environ", {"ZERO_ANIM": "0"}):
            popup = VoicePopup(self.root)
        popup.show(HudSettings(show_edges=False))
        with patch("core.windows_media.PlaybackPeak") as meter:
            meter.return_value.sample.side_effect = [0.18, 0]
            popup.show_media("Pista", "", None, source="Music.Test")
        bar = popup._view.playback_bars[-1]
        self.assertEqual(popup.canvas.itemcget(bar, "state"), "normal")
        self.assertIs(popup._media_card.canvas, popup.canvas)
        self.assertNotIn(bar, popup.canvas.find_below(popup._view.frame))

        def last_bar_height():
            y_positions = popup.canvas.coords(bar)[1::2]
            return max(y_positions) - min(y_positions)

        idle = last_bar_height()
        popup.window.after_cancel(popup._playback_job)
        popup._sample_playback_meter()
        self.assertGreater(last_bar_height(), idle)
        popup.window.after_cancel(popup._playback_job)
        popup._sample_playback_meter()
        self.assertEqual(last_bar_height(), idle)
        popup.hide()
        meter.return_value.close.assert_called_once()
        self.assertIsNone(popup._playback_job)
        self.assertEqual(popup.canvas.itemcget(bar, "state"), "hidden")

    def test_calibration_targets_each_new_wake_profile_separately(self):
        import numpy as np

        from core.voice_profile import SHAPE
        from zero_chat import VoiceCalibration

        with (
            patch("core.voice_acoustic.load_profiles", return_value={}),
            patch("core.voice_profile.load_profile", return_value=np.empty((0, *SHAPE), dtype=np.int8)),
        ):
            calibration = VoiceCalibration(self.root)
        calibration.window.withdraw()
        with patch.object(calibration, "_run_diagnostic") as run:
            for key, label in (("wake_low", "Voz baja"), ("wake_high", "Voz alta")):
                with self.subTest(profile=label):
                    calibration._show_profile(key)
                    self.assertEqual(calibration.title.cget("text"), label)
                    self.assertIn("faltan 6", calibration.detail.cget("text"))
                    self.assertEqual(calibration.test_button.cget("state"), "disabled")
                    calibration._record_selected()
                    run.assert_called_with("wake_record", f"Di «Oye Zero» una vez en {label.lower()}.")
        calibration.window.destroy()

    def test_question_stays_visible_and_close_stops_listening(self):
        from unittest.mock import Mock

        closed = Mock()
        with patch.dict("os.environ", {"ZERO_ANIM": "0"}):
            popup = VoicePopup(self.root, closed)
        popup.show()
        popup.update("¿Juegos o Hablar?", "Di el nombre del canal.", ACCENT, mode="question")
        self.assertEqual(popup._view._symbol, "?")
        self.assertEqual(popup.canvas.itemcget(popup._view.glyph.item, "state"), "normal")
        self.assertEqual(popup.window.state(), "normal")
        self.assertIsNone(popup._pulse_job)
        closed.assert_not_called()
        popup.hide()
        self.assertEqual(popup.window.state(), "withdrawn")
        closed.assert_called_once()

    def test_suspend_releases_the_window_without_closing_the_voice_session(self):
        from unittest.mock import Mock

        closed = Mock()
        popup = VoicePopup(self.root, closed)
        popup.show()
        popup.suspend()
        self.assertEqual(popup.window.state(), "withdrawn")
        closed.assert_not_called()
        popup.show()
        self.assertEqual(popup.window.state(), "normal")

    def test_result_schedules_dismissal_and_new_wake_cancels_it(self):
        popup = VoicePopup(self.root)
        popup.show()
        popup.update("Windows", "Micrófono silenciado.", mode="success")
        job = popup._dismiss_job
        self.assertIsNotNone(job)
        self.assertIn(job, self.root.tk.call("after", "info"))
        popup.show()
        self.assertIsNone(popup._dismiss_job)
        self.assertNotIn(job, self.root.tk.call("after", "info"))

    def test_edges_use_the_selected_palette_and_close_with_the_popup(self):
        import os

        if os.name != "nt":
            self.skipTest("Los bordes pasivos usan ventanas de Windows.")
        with patch.dict("os.environ", {"ZERO_ANIM": "0"}):
            popup = VoicePopup(self.root)
        with patch("core.ui_theme.color_profiles", return_value=({"prueba": {
            "PANEL": "#10231e", "SIGNAL": "#9ddb65",
        }}, "prueba")):
            popup.show()
        self.root.update()
        self.assertEqual(len(popup._side_edges.windows), 2)
        for window, canvas, _ in popup._side_edges.windows:
            self.assertEqual(window.state(), "normal")
            traces = canvas.find_all()
            self.assertTrue(all(canvas.type(item) == "line" for item in traces))
            self.assertEqual(canvas.itemcget(traces[-1], "fill"), "#9ddb65")
            self.assertEqual(float(canvas.itemcget(traces[-1], "width")), 2)
            self.assertLessEqual(max(float(canvas.itemcget(item, "width")) for item in traces), 7)
        popup.hide()
        self.assertTrue(all(window.state() == "withdrawn" for window, _, _ in popup._side_edges.windows))

    def test_reactive_figure_uses_the_active_color_profile(self):
        popup = VoicePopup(self.root)
        palette = {
            "PANEL": "#10231e", "SIGNAL": "#9ddb65", "TEXT": "#e9f7ef", "ACCENT": "#bbff66",
            "FIGURE": "#ff3355", "FIGURE_ACCENT": "#33ff99", "FIGURE_BACKDROP": "#001122",
        }
        with patch("core.ui_theme.color_profiles", return_value=({"prueba": palette}, "prueba")):
            popup.show()
        self.root.update()
        self.assertEqual(popup._view._palette["FIGURE"], "#ff3355")
        self.assertEqual(popup._view._palette["FIGURE_ACCENT"], "#33ff99")
        self.assertEqual(popup._view._palette["FIGURE_BACKDROP"], "#001122")
        popup.hide()

    def test_indicator_paints_with_its_own_colors_not_the_interface_ones(self):
        popup = VoicePopup(self.root)
        palette = {
            "PANEL": "#101010", "SIGNAL": "#202020", "TEXT": "#303030", "MUTED": "#404040",
            "BORDER": "#505050", "ACCENT": "#606060", "BLUE": "#707070", "YELLOW": "#808080",
            "ERROR_COLOR": "#909090",
            "HUD_PANEL": "#010203", "HUD_BORDER": "#040506", "HUD_TEXT": "#070809",
            "HUD_MUTED": "#0a0b0c", "HUD_SIGNAL": "#0d0e0f", "HUD_LISTEN": "#101112",
            "FIGURE": "#ff3355", "FIGURE_ACCENT": "#33ff99", "FIGURE_BACKDROP": "#001122",
        }
        with patch("core.ui_theme.color_profiles", return_value=({"prueba": palette}, "prueba")):
            popup.show()
        self.root.update()
        view = popup._view
        self.assertEqual(view.frame_fill, "#010203")
        self.assertEqual(view.frame_stroke, "#040506")
        self.assertEqual(view._text_color, "#070809")
        self.assertEqual(view._muted_color, "#0a0b0c")
        self.assertEqual(popup._listen_color, "#101112")
        popup.hide()

    def test_custom_layout_controls_monitor_position_and_overlays(self):
        layout = HudSettings(monitor="primary", x_pct=0, y_pct=100, padding_x=12, padding_y=20,
                             scale_pct=125, show_edges=False, show_figure=False, motion=False)
        bounds = (0, 0, 1680, 1050)
        popup = VoicePopup(self.root)
        with (patch("zero_chat.monitor_bounds", return_value=bounds) as find_monitor,
              patch("zero_chat.window_opacity", return_value=0.58)):
            popup.show(layout)
        self.root.update()
        find_monitor.assert_called_once_with(popup.window, "primary")
        self.assertEqual(popup._placement, panel_position(bounds, layout))
        self.assertEqual(popup._placement[:2], (12, 798))
        self.assertAlmostEqual(float(popup.window.attributes("-alpha")), 0.58, delta=0.01)
        self.assertIsNone(popup._view.glyph)
        self.assertTrue(all(window.state() == "withdrawn" for window, _, _ in popup._side_edges.windows))

    def test_popup_projects_confirmation_at_both_tilt_extremes(self):
        popup = VoicePopup(self.root)
        headline, message = "¿Confirmas la orden?", "Di «sí» para continuar o «no» para cancelar la orden."
        for tilt in (-250, 0, 250):
            for figure in (False, True):
                with self.subTest(tilt=tilt, figure=figure):
                    layout = HudSettings(tilt_pct=tilt, curve_pct=300, scale_pct=60, show_edges=False,
                                         show_figure=figure, motion=False)
                    popup.show(layout)
                    popup.update(headline, message, mode="question")
                    view = popup._view
                    self.assertEqual(view._caption_text, (headline, message))
                    width, height = popup._placement[2:4]
                    self.assertEqual(height, round(0.6 * panel_height(layout)))
                    for layer in (view._header, view.caption):
                        self.assertIsNotNone(ImageTk.getimage(layer.photo).getchannel("A").getbbox())
                        left, top, right, bottom = popup.canvas.bbox(layer.item)
                        self.assertGreater(left, 0)
                        self.assertGreater(top, 0)
                        self.assertLess(right, width)
                        self.assertLess(bottom, height)
                    if figure:
                        self.assertIsNotNone(ImageTk.getimage(view.glyph.photo).getchannel("A").getbbox())

    def test_caption_baseline_changes_direction_with_the_frame(self):
        popup = VoicePopup(self.root)
        for tilt in (-250, 250):
            with self.subTest(tilt=tilt):
                popup.show(HudSettings(tilt_pct=tilt, curve_pct=0, motion=False, show_edges=False))
                popup.update("HHHHHHHHHHHHH", "")
                image = ImageTk.getimage(popup._view.caption.photo).getchannel("A")
                first = image.crop((4, 0, 24, image.height)).getbbox()
                last = image.crop((150, 0, 170, image.height)).getbbox()
                self.assertIsNotNone(first)
                self.assertIsNotNone(last)
                self.assertGreater((first[3] - last[3]) * tilt, 0)

    def test_visual_reacts_to_microphone_and_pauses_when_suspended(self):
        with patch.dict("os.environ", {"ZERO_ANIM": "1"}):
            popup = VoicePopup(self.root, lambda: None)
        popup.show()
        initial = popup._phase
        popup._cancel_jobs()
        popup.set_input_level(0.9)
        self.assertGreater(popup._level, 0)
        self.assertGreater(popup._phase, initial)
        popup.suspend()
        self.assertIsNone(popup._pulse_job)

    def test_voice_explosion_animates_and_returns_to_listening(self):
        with patch.dict("os.environ", {"ZERO_ANIM": "1"}):
            popup = VoicePopup(self.root)
        chat = ZeroChat.__new__(ZeroChat)
        chat.voice_popup = popup
        chat.accept_voice_command = True
        chat.busy = False
        chat._ai_hud_pending = False
        chat.pending_voice_command = None

        for figure in (True, False):
            with (self.subTest(figure=figure), patch("zero_chat.time.monotonic", return_value=10) as clock,
                  patch("core.supernova_overlay.ImageGrab.grab") as capture):
                from PIL import Image
                from core.supernova import DURATION, IGNITION

                capture.return_value = Image.new("RGB", (500, 300), "#455681")
                popup.show(HudSettings(show_figure=figure, show_edges=False))
                chat._on_voice_command("explota")
                overlay = popup._explosion
                self.assertEqual(overlay.bounds, popup._monitor)
                self.assertEqual(popup._mode, "explosion")
                self.assertIsNotNone(popup._pulse_job)
                self.assertTrue(chat._voice_listener_busy())

                from core.wake_word import IDLE_NOTICE

                clock.return_value = 15
                chat._on_voice_command(IDLE_NOTICE)
                self.assertIs(popup._explosion, overlay)

                clock.return_value = 10 + IGNITION + 0.07
                popup._cancel_jobs()
                with patch.object(overlay._surface, "draw", wraps=overlay._surface.draw) as draw:
                    popup._paint_motion()
                    self.assertAlmostEqual(draw.call_args.args[0], IGNITION + 0.07)
                    self.assertEqual(overlay._surface.size, overlay.size)
                capture.assert_called_once_with(bbox=popup._monitor, all_screens=True)

                clock.return_value = 10 + DURATION + 0.01
                popup._cancel_jobs()
                popup._paint_motion()
                self.assertEqual(popup._mode, "listen")
                self.assertEqual(popup._view._caption_text[0], "Escuchando")
                self.assertIsNone(popup._explosion)
                self.assertFalse(chat._voice_listener_busy())
                popup.suspend()

    def test_show_reverses_an_outgoing_transition(self):
        with patch.dict("os.environ", {"ZERO_ANIM": "1"}):
            popup = VoicePopup(self.root, lambda: None)
        with patch("zero_chat.time.monotonic", return_value=10):
            popup.show()
            popup._paint_position(17, 0.42)
            popup.hide()
            self.assertTrue(popup._leaving)
            self.assertEqual((popup._offset, popup._alpha), (17, 0.42))
            popup.show()
            self.assertFalse(popup._leaving)
            self.assertEqual((popup._offset, popup._alpha), (17, 0.42))
        self.assertEqual(popup._view._caption_text[0], "Escuchando")
        self.assertIsNotNone(popup._pulse_job)

    def test_next_and_close_commands_act_on_the_song_list(self):
        from core.voice_intent import CLOSE_POPUP, MUSIC_MORE

        chat = ZeroChat.__new__(ZeroChat)
        chat._ai_hud_pending = False
        chat.accept_voice_command = True
        chat.busy = False
        chat.pending_voice_command = None
        chat.voice_popup = Mock()
        chat.voice_popup._media_active = False
        chat.voice_popup.explosion_active = False
        chat._music_picker = Mock()
        chat._music_results = (Mock(),)
        chat._music_next_page = Mock()
        chat._close_music_picker = Mock()

        with patch("zero_chat.log"):
            chat._on_voice_command(MUSIC_MORE)
            chat._music_next_page.assert_called_once_with()
            chat._on_voice_command(CLOSE_POPUP)
        chat._close_music_picker.assert_called_once_with()
        chat.voice_popup.hide.assert_not_called()

    def test_music_picker_closes_when_its_timer_expires(self):
        chat = ZeroChat.__new__(ZeroChat)
        chat._music_hud_job = "timer"
        chat._music_picker = Mock()
        chat._close_music_picker = Mock()

        chat._music_hud_idle()

        chat._close_music_picker.assert_called_once_with()
        self.assertIsNone(chat._music_hud_job)

    def test_next_page_restarts_the_thirty_second_window(self):
        import time

        from core.music_search import Song

        chat = ZeroChat.__new__(ZeroChat)
        chat._music_results = tuple(Song(f"khnokW3Mw{index:02d}", f"Canción {index}", "Artista")
                                    for index in range(12))
        chat._music_page = 0
        chat._music_picker = Mock()
        chat._show_music_page = Mock()
        chat._show_music_hud = Mock()
        chat._music_listen_until = 0.0

        with patch("zero_chat.sound"):
            chat._music_next_page()

        self.assertEqual(chat._music_page, 1)
        self.assertGreater(chat._music_listen_until, time.monotonic())
        chat._show_music_page.assert_called_once_with()
        self.assertIn("Página 2 de 2", chat._show_music_hud.call_args.args[0])

    def test_typed_next_and_close_act_on_the_song_list(self):
        chat = ZeroChat.__new__(ZeroChat)
        chat.busy = False
        chat._placeholder_active = False
        chat.entry = Mock()
        chat.entry.get.return_value = "siguiente"
        chat._music_picker = Mock()
        chat._music_next_page = Mock()
        chat._close_music_picker = Mock()
        chat._append = Mock()

        chat._send()
        chat._music_next_page.assert_called_once_with(voice=False)

        chat.entry.get.return_value = "cerrar"
        chat._send()
        chat._close_music_picker.assert_called_once_with()

    def test_music_commands_are_in_the_calibration_tree(self):
        from core.voice_intent import DISCORD_MUSIC_PROMPT, MUSIC_MORE, SHOW_OPERA_TRACK
        from zero_chat import VoiceCalibration

        self.assertEqual(VoiceCalibration._profile_group(DISCORD_MUSIC_PROMPT), ("Discord", "Música"))
        self.assertEqual(VoiceCalibration._profile_name(DISCORD_MUSIC_PROMPT), "Pon en Discord la canción")
        self.assertEqual(VoiceCalibration._profile_group(MUSIC_MORE), ("Música", "Elegir canción"))
        self.assertEqual(VoiceCalibration._profile_name(MUSIC_MORE), "Siguiente (más resultados)")
        self.assertEqual(VoiceCalibration._profile_group(SHOW_OPERA_TRACK), ("Música", "YouTube Music"))
        self.assertEqual(VoiceCalibration._profile_name(SHOW_OPERA_TRACK),
                         "Abre reproductor de música (maximizado)")

    def test_next_and_close_commands_act_on_the_discord_channel_list(self):
        from core.voice_intent import CLOSE_POPUP, MUSIC_MORE

        chat = ZeroChat.__new__(ZeroChat)
        chat._ai_hud_pending = False
        chat.accept_voice_command = True
        chat.busy = False
        chat.pending_voice_command = None
        chat.voice_popup = Mock()
        chat.voice_popup._media_active = False
        chat.voice_popup.explosion_active = False
        chat._handsfree = False
        chat._music_picker = None
        chat._discord_picker = Mock()
        chat._discord_destinations = (Mock(),)
        chat._discord_next_page = Mock()
        chat._close_discord_picker = Mock()

        with patch("zero_chat.log"):
            chat._on_voice_command(MUSIC_MORE)
            chat._discord_next_page.assert_called_once_with()
            chat._on_voice_command(CLOSE_POPUP)
        chat._close_discord_picker.assert_called_once_with()

    def test_discord_picker_closes_when_its_timer_expires(self):
        chat = ZeroChat.__new__(ZeroChat)
        chat._discord_hud_job = "timer"
        chat._discord_picker = Mock()
        chat._close_discord_picker = Mock()

        chat._discord_hud_idle()

        chat._close_discord_picker.assert_called_once_with()
        self.assertIsNone(chat._discord_hud_job)

    def test_typed_next_and_close_act_on_the_discord_channel_list(self):
        chat = ZeroChat.__new__(ZeroChat)
        chat.busy = False
        chat._placeholder_active = False
        chat.entry = Mock()
        chat.entry.get.return_value = "siguiente"
        chat._discord_picker = Mock()
        chat._discord_next_page = Mock()
        chat._close_discord_picker = Mock()
        chat._append = Mock()

        chat._send()
        chat._discord_next_page.assert_called_once_with(voice=False)

        chat.entry.get.return_value = "cerrar"
        chat._send()
        chat._close_discord_picker.assert_called_once_with()

    def test_channel_picker_command_opens_the_list_and_has_a_calibration_label(self):
        from core.voice_intent import DISCORD_CHANNEL_PICKER
        from zero_chat import VoiceCalibration

        chat = ZeroChat.__new__(ZeroChat)
        chat._ai_hud_pending = False
        chat.accept_voice_command = True
        chat.busy = False
        chat.pending_voice_command = None
        chat.voice_popup = Mock()
        chat.voice_popup._media_active = False
        chat.voice_popup.explosion_active = False
        chat._open_discord_picker = Mock()

        with patch("zero_chat.log"):
            chat._on_voice_command(DISCORD_CHANNEL_PICKER)
        chat._open_discord_picker.assert_called_once_with()
        self.assertEqual(VoiceCalibration._profile_group(DISCORD_CHANNEL_PICKER), ("Discord", "Elegir canal"))
        self.assertEqual(VoiceCalibration._profile_name(DISCORD_CHANNEL_PICKER), "Canales de voz de Discord")

    def test_now_playing_reads_only_the_zero_browser_and_shows_its_card(self):
        from core import zero_media
        from core.windows_media import MediaPlayback

        class InlineThread:
            def __init__(self, target, **_kwargs):
                self.target = target

            def start(self):
                self.target()

        chat = ZeroChat.__new__(ZeroChat)
        chat.events = Mock()
        chat.voice_popup = Mock()
        found = zero_media.Playback(
            MediaPlayback("Magnetic", "ILLIT", source="Zero", playback="Playing", artist="ILLIT"),
            "https://lh3.googleusercontent.com/x=w60-h60",
        )
        with (
            patch.object(zero_media, "playback", return_value=found),
            patch.object(zero_media, "cover", return_value="cover-image"),
            patch("core.windows_media.now_playing") as windows_media,
            patch("zero_chat.threading.Thread", InlineThread),
        ):
            chat._run_windows_media(None)
        windows_media.assert_not_called()
        chat.events.put.assert_called_once_with(
            ("windows_media", "Magnetic", "ILLIT", "result", "cover-image", True, ""),
        )

    def test_now_playing_reports_when_the_zero_browser_is_silent(self):
        from core import zero_media

        class InlineThread:
            def __init__(self, target, **_kwargs):
                self.target = target

            def start(self):
                self.target()

        chat = ZeroChat.__new__(ZeroChat)
        chat.events = Mock()
        chat.voice_popup = Mock()
        with (
            patch.object(zero_media, "playback", return_value=None),
            patch("core.windows_media.now_playing") as windows_media,
            patch("zero_chat.threading.Thread", InlineThread),
        ):
            chat._run_windows_media(None)
        windows_media.assert_not_called()
        chat.events.put.assert_called_once_with((
            "windows_media", "Multimedia", "El navegador de Zero no está reproduciendo nada.",
            "result", None, True, "",
        ))
