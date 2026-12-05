import tkinter as tk
import unittest
from unittest.mock import Mock, patch

from PIL import ImageTk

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

    def test_custom_layout_controls_monitor_position_and_overlays(self):
        layout = HudSettings(monitor="primary", x_pct=0, y_pct=100, padding_x=12, padding_y=20,
                             scale_pct=125, opacity_pct=58, show_edges=False, show_figure=False, motion=False)
        bounds = (0, 0, 1680, 1050)
        popup = VoicePopup(self.root)
        with patch("zero_chat.monitor_bounds", return_value=bounds) as find_monitor:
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
