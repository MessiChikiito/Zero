import unittest
from unittest import mock


class DiscordPickerTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk

        from core.discord_rpc import VoiceDestination

        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(self.root.destroy)
        self.root.withdraw()
        self.destinations = tuple(
            VoiceDestination(f"g{index}", f"Servidor {index}", f"c{index}", f"Canal {index}")
            for index in range(8)
        )

    def _picker(self, choose=None, **options):
        from core.discord_picker import show_discord_picker

        with (
            mock.patch("core.discord_picker.monitor_bounds", return_value=(0, 0, 1920, 1080)),
            mock.patch("core.discord_picker.place_window"),
        ):
            picker = show_discord_picker(
                self.root, self.destinations[:6], choose or (lambda _number: None),
                lambda: None, **options,
            )
        self.addCleanup(picker.destroy)
        return picker

    def test_rows_name_the_server_and_channel(self):
        picker = self._picker()
        self.assertEqual(len(picker.rows), 6)
        self.assertIn("Canal 0", picker.rows["c0"].cget("text"))
        self.assertIn("Servidor 0", picker.rows["c0"].cget("text"))

    def test_next_page_repaints_rows_and_keeps_the_panel_width(self):
        picker = self._picker()
        picker.show_page(self.destinations[6:], page=1, pages=2)
        self.assertEqual(set(picker.rows), {item.channel_id for item in self.destinations[6:]})
        self.assertIn("Página 2 de 2", picker.footer.cget("text"))
        self.assertTrue(picker.window.geometry().startswith("438x"))

    def test_clicking_a_row_selects_that_voice_channel(self):
        chosen = []
        picker = self._picker(chosen.append)
        picker.window.update()
        picker.rows["c2"].event_generate("<Button-1>")
        picker.window.update()
        self.assertEqual(chosen, [3])


if __name__ == "__main__":
    unittest.main()
