import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

from core import app_settings, ui_layout, window_state
import zero_chat


class GeometryTests(unittest.TestCase):
    def setUp(self):
        self.window = mock.Mock()
        self.area = (0, 0, 1920, 1032)

    def test_anchor_position_covers_the_work_area_corners(self):
        self.assertEqual(ui_layout.anchor_position("center", 100, 50, self.area, 0), (910, 491))
        self.assertEqual(ui_layout.anchor_position("bottom-right", 100, 50, self.area, 10), (1810, 972))
        self.assertEqual(ui_layout.anchor_position("bottom-left", 100, 50, self.area, 10), (10, 972))
        self.assertEqual(ui_layout.anchor_position("top-right", 100, 50, self.area, 10), (1810, 10))
        self.assertEqual(ui_layout.anchor_position("top-left", 100, 50, self.area, 10), (10, 10))

    def test_clamp_rect_keeps_a_window_inside_the_work_area(self):
        self.assertEqual(ui_layout.clamp_rect(500, 400, -80, 2000, self.area, 10), (500, 400, 10, 622))
        self.assertEqual(ui_layout.clamp_rect(4000, 4000, 100, 100, self.area, 20), (1880, 992, 20, 20))

    def test_fit_shrinks_to_the_free_area_and_sets_a_minimum(self):
        with (
            mock.patch.object(ui_layout, "work_area", return_value=self.area),
            mock.patch.object(ui_layout, "ui_factor", return_value=1.0),
        ):
            size = ui_layout.fit(self.window, 800, 2000, margin=20, min_width=700, min_height=600)
        self.assertEqual(size, (800, 992))
        self.window.geometry.assert_called_once_with("800x992+560+20")
        self.window.minsize.assert_called_once_with(700, 600)

    def test_fit_scales_with_dpi_and_user_preference(self):
        with (
            mock.patch.object(ui_layout, "work_area", return_value=self.area),
            mock.patch.object(ui_layout, "ui_factor", return_value=1.5),
        ):
            size = ui_layout.fit(self.window, 600, 400, margin=10, min_width=400, min_height=300)
        self.assertEqual(size, (900, 600))
        self.window.geometry.assert_called_once_with("900x600+510+216")
        self.window.minsize.assert_called_once_with(600, 450)

    def test_place_keeps_requested_position_but_never_off_screen(self):
        with (
            mock.patch.object(ui_layout, "work_area", return_value=self.area),
            mock.patch.object(ui_layout, "ui_factor", return_value=1.0),
        ):
            ui_layout.place(self.window, 400, 300, 1700, 1000)
        self.window.geometry.assert_called_once_with("400x300+1520+732")

    def test_ui_factor_combines_dpi_and_the_saved_preference(self):
        with (
            mock.patch.object(ui_layout, "system_scale", return_value=1.25),
            mock.patch.object(app_settings, "ui_scale", return_value=120),
        ):
            self.assertAlmostEqual(ui_layout.ui_factor(self.window), 1.5)


class DebouncerTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(self.root.destroy)
        self.root.withdraw()

    def test_a_burst_runs_the_callback_once(self):
        calls = []
        debouncer = ui_layout.Debouncer(self.root, 30, lambda: calls.append(1))
        for _ in range(5):
            debouncer.schedule()
        self.root.after(120, self.root.quit)
        self.root.mainloop()
        self.assertEqual(calls, [1])

    def test_a_destroyed_widget_cancels_the_pending_call(self):
        calls = []
        frame = tk.Frame(self.root)
        debouncer = ui_layout.Debouncer(frame, 30, lambda: calls.append(1))
        debouncer.schedule()
        frame.destroy()
        self.root.after(120, self.root.quit)
        self.root.mainloop()
        self.assertEqual(calls, [])


class WindowStateTests(unittest.TestCase):
    def setUp(self):
        self.window = mock.Mock()
        self.area = (0, 0, 1920, 1032)

    def _restore(self, saved):
        with (
            mock.patch.object(app_settings, "window_geometry", return_value=saved),
            mock.patch.object(ui_layout, "work_area", return_value=self.area),
            mock.patch.object(ui_layout, "ui_factor", return_value=1.0),
        ):
            return window_state.restore(self.window, "settings", 800, 600, margin=20,
                                        min_width=660, min_height=500)

    def test_restore_reuses_the_saved_size_and_pulls_it_back_on_screen(self):
        size = self._restore([900, 700, 5000, -300])
        self.assertEqual(size, (900, 700))
        self.window.geometry.assert_called_once_with("900x700+1000+20")
        self.window.minsize.assert_called_once_with(660, 500)

    def test_restore_without_a_saved_rect_uses_the_default_anchor(self):
        size = self._restore(None)
        self.assertEqual(size, (800, 600))
        self.window.geometry.assert_called_once_with("800x600+560+216")

    def test_hidden_windows_are_not_saved(self):
        self.window.state.return_value = "withdrawn"
        with mock.patch.object(app_settings, "save_window_geometry") as save:
            window_state.save(self.window, "logs")
        save.assert_not_called()

    def test_visible_windows_are_saved_with_their_geometry(self):
        self.window.state.return_value = "normal"
        self.window.winfo_width.return_value = 900
        self.window.winfo_height.return_value = 600
        self.window.winfo_x.return_value = 40
        self.window.winfo_y.return_value = 30
        with mock.patch.object(app_settings, "save_window_geometry") as save:
            window_state.save(self.window, "logs")
        save.assert_called_once_with("logs", 900, 600, 40, 30)


class ScrollablePageTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(self.root.destroy)
        self.root.geometry("320x180")

    def test_scrollbar_appears_only_when_the_content_does_not_fit(self):
        from core.scroll_frame import ScrollablePage

        page = ScrollablePage(self.root)
        page.pack(fill="both", expand=True)
        tk.Label(page.content, text="corto").pack()
        self.root.update()
        self.assertFalse(page.scrollbar.winfo_manager())

        tk.Frame(page.content, height=600).pack(fill="x")
        self.root.update()
        self.assertTrue(page.scrollbar.winfo_manager())
        page.scroll_by(-120)
        self.root.update()
        self.assertGreater(page.canvas.yview()[0], 0.0)

    def test_widgets_with_their_own_scroll_keep_the_wheel(self):
        from core.scroll_frame import ScrollablePage

        page = ScrollablePage(self.root)
        page.pack(fill="both", expand=True)
        tk.Frame(page.content, height=600).pack(fill="x")
        text = tk.Text(page.content, height=3)
        text.pack(fill="x")
        self.root.update()
        self.assertFalse(page.scroll_by(-120, text))
        self.assertTrue(page.scroll_by(-120))


class DpiRescaleTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(self.root.destroy)
        self.root.withdraw()

    def test_watch_dpi_reports_the_ratio_once(self):
        events = []
        values = iter([96, 96, 144])

        def current_dpi(_window=None):
            return next(values, 144)

        with mock.patch.object(ui_layout, "window_dpi", side_effect=current_dpi):
            cancel = ui_layout.watch_dpi(self.root, events.append, interval_ms=5)
            self.root.after(120, self.root.quit)
            self.root.mainloop()
            cancel()
        self.assertEqual(events, [1.5])

    def test_point_fonts_are_rewritten_in_pixels(self):
        from tkinter import font as tkfont

        label = tk.Label(self.root, text="Hola", font=("Segoe UI", 10, "bold"))
        ui_layout.rescale_widget_fonts(label, 2.0)
        reference = tkfont.Font(root=self.root, family="Segoe UI", size=-20, weight="bold").actual()
        actual = tkfont.Font(root=self.root, font=label.cget("font")).actual()
        self.assertEqual(actual, reference)

    def test_ttk_style_fonts_are_rewritten_in_pixels(self):
        from tkinter import font as tkfont
        from tkinter import ttk

        from core import editor_style

        editor_style.editor_theme(self.root)
        editor_style.rescale_style_fonts(self.root, 1.5)
        spec = ttk.Style(self.root).lookup("Zero.TButton", "font")
        reference = tkfont.Font(root=self.root, family="Segoe UI", size=-14).actual()
        self.assertEqual(tkfont.Font(root=self.root, font=spec).actual(), reference)


class ChatCompactTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(self.root.destroy)
        self.root.withdraw()
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        patcher = mock.patch.object(app_settings, "PATH", Path(self._temp.name) / "settings-v1.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ("_install_hotkey", "_restore_tas_hotkeys", "_restore_push_to_talk"):
            patcher = mock.patch.object(zero_chat.ZeroChat, name, lambda _self: None)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_compact_mode_hides_the_identity_and_is_remembered(self):
        chat = zero_chat.ZeroChat(self.root, background=True, voice_enabled=False)
        self.root.update()
        self.assertTrue(chat.identity.winfo_manager())
        normal_height = int(chat.header["height"])

        chat._toggle_compact()
        self.root.update()
        self.assertFalse(chat.identity.winfo_manager())
        self.assertFalse(chat.mark.winfo_manager())
        self.assertLess(int(chat.header["height"]), normal_height)
        self.assertTrue(app_settings.chat_compact())

        chat._toggle_compact()
        self.root.update()
        self.assertTrue(chat.identity.winfo_manager())
        self.assertTrue(chat.mark.winfo_manager())
        self.assertFalse(app_settings.chat_compact())

    def test_chat_text_follows_the_window_width(self):
        from tkinter import font as tkfont

        chat = zero_chat.ZeroChat(self.root, background=True, voice_enabled=False)
        self.root.update()

        chat._apply_chat_fonts(420)
        small = abs(int(tkfont.Font(root=self.root, font=chat.transcript.cget("font")).cget("size")))
        chat._apply_chat_fonts(760)
        large = abs(int(tkfont.Font(root=self.root, font=chat.transcript.cget("font")).cget("size")))

        self.assertLess(small, large)


if __name__ == "__main__":
    unittest.main()
