import tkinter as tk
import unittest
from unittest.mock import patch

from zero_chat import ACCENT, VoicePopup, smootherstep


class AnimationTests(unittest.TestCase):
    def test_smootherstep_starts_and_ends_soft(self):
        self.assertEqual(smootherstep(0.0), 0.0)
        self.assertAlmostEqual(smootherstep(0.5), 0.5, places=6)
        self.assertEqual(smootherstep(1.0), 1.0)
        values = [smootherstep(index / 20) for index in range(21)]
        self.assertEqual(values, sorted(values))
        # Los primeros y últimos tramos avanzan poco: entrada y salida suaves.
        self.assertLess(values[1] - values[0], 0.01)
        self.assertLess(values[-1] - values[-2], 0.01)

    def test_popup_slide_is_slow_enough_to_read(self):
        self.assertGreaterEqual(VoicePopup.SLIDE_MS, 400)
        self.assertGreaterEqual(VoicePopup.HIDE_MS, 300)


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
            popup = VoicePopup(self.root, lambda: None, closed)
        popup.show()
        popup.update("¿Juegos o Hablar?", "Di el nombre del canal.", ACCENT, mode="question")
        self.assertEqual(popup.canvas.itemcget(popup.glyph, "text"), "?")
        self.assertEqual(popup.window.state(), "normal")
        self.assertIsNone(popup._pulse_job)
        closed.assert_not_called()
        popup.hide()
        self.assertEqual(popup.window.state(), "withdrawn")
        closed.assert_called_once()

    def test_suspend_releases_the_window_without_closing_the_voice_session(self):
        from unittest.mock import Mock

        closed = Mock()
        popup = VoicePopup(self.root, lambda: None, closed)
        popup.show()
        popup.suspend()
        self.assertEqual(popup.window.state(), "withdrawn")
        closed.assert_not_called()
        popup.show()
        self.assertEqual(popup.window.state(), "normal")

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
        self.assertEqual(popup.canvas.itemcget(popup.status, "text"), "Escuchando")
        self.assertIsNotNone(popup._pulse_job)
