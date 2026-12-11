import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import core.ui_theme as ui_theme


class ColorProfileTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "colors-v1.json"
        patcher = mock.patch.object(ui_theme, "COLOR_PATH", self.path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_every_preset_defines_every_color(self):
        for name, palette in ui_theme.COLOR_PRESETS.items():
            self.assertEqual(set(palette), set(ui_theme.COLOR_FIELDS), name)
            self.assertTrue(ui_theme.valid_palette(palette), name)

    def test_presets_inherit_the_reactive_figure_colors(self):
        for name, palette in ui_theme.COLOR_PRESETS.items():
            self.assertEqual(palette["FIGURE"], palette["ACCENT"], name)
            self.assertEqual(palette["FIGURE_ACCENT"], palette["SIGNAL"], name)
            self.assertEqual(palette["FIGURE_BACKDROP"], palette["PANEL"], name)

    def test_many_presets_are_available(self):
        profiles, active = ui_theme.color_profiles()
        self.assertEqual(active, "Cian y coral")
        self.assertGreaterEqual(len(profiles), 16)
        for name in (
            "Rosa cuarzo", "Ámbar cálido", "Violeta neón", "Bosque oliva", "Alto contraste",
            "Rojo rubí", "Turquesa abisal", "Lavanda suave", "Grafito y lima", "Magenta cyber",
            "Océano glacial", "Solar naranja", "Menta oscura",
        ):
            self.assertIn(name, profiles)

    def test_legacy_custom_profiles_gain_the_new_colors(self):
        legacy = {
            "BG": "#010203", "PANEL": "#040506", "SURFACE": "#070809", "ACCENT": "#0a0b0c",
            "SIGNAL": "#0d0e0f", "BLUE": "#101112", "YELLOW": "#131415",
            "ERROR_COLOR": "#161718", "TEXT": "#191a1b",
        }
        self.path.write_text(json.dumps({"active": "mío", "custom": {"mío": legacy}}), encoding="utf-8")
        profiles, active = ui_theme.color_profiles()
        self.assertEqual(active, "mío")
        palette = profiles["mío"]
        self.assertEqual(set(palette), set(ui_theme.COLOR_FIELDS))
        self.assertEqual(palette["BORDER"], legacy["SURFACE"])
        self.assertEqual(palette["ACCENT_HOVER"], legacy["ACCENT"])
        self.assertEqual(palette["USER_SURFACE"], legacy["SURFACE"])
        self.assertEqual(palette["USER_COLOR"], legacy["TEXT"])
        self.assertEqual(palette["SELECT"], legacy["PANEL"])
        self.assertEqual(palette["MUTED"], ui_theme.COLOR_PRESETS["Cian y coral"]["MUTED"])
        self.assertEqual(palette["FIGURE"], legacy["ACCENT"])
        self.assertEqual(palette["FIGURE_ACCENT"], legacy["SIGNAL"])
        self.assertEqual(palette["FIGURE_BACKDROP"], legacy["PANEL"])
        self.assertEqual(palette["HUD_PANEL"], legacy["PANEL"])
        self.assertEqual(palette["HUD_BORDER"], legacy["SURFACE"])
        self.assertEqual(palette["HUD_TEXT"], legacy["TEXT"])
        self.assertEqual(palette["HUD_MUTED"], ui_theme.COLOR_PRESETS["Cian y coral"]["MUTED"])
        self.assertEqual(palette["HUD_ACCENT"], legacy["ACCENT"])
        self.assertEqual(palette["HUD_SIGNAL"], legacy["SIGNAL"])
        self.assertEqual(palette["HUD_LISTEN"], legacy["BLUE"])
        self.assertEqual(palette["HUD_WARN"], legacy["YELLOW"])
        self.assertEqual(palette["HUD_ERROR"], legacy["ERROR_COLOR"])

    def test_hud_colors_stay_independent_from_the_interface(self):
        palette = dict(ui_theme.COLOR_PRESETS["Cian y coral"])
        palette.update({
            "ACCENT": "#ff0000", "SIGNAL": "#00ff00", "BLUE": "#0000ff",
            "HUD_PANEL": "#010203", "HUD_SIGNAL": "#040506", "HUD_TEXT": "#070809",
        })
        self.assertEqual(ui_theme.hud_color(palette, "HUD_PANEL"), "#010203")
        self.assertEqual(ui_theme.hud_color(palette, "HUD_SIGNAL"), "#040506")
        self.assertEqual(ui_theme.hud_color(palette, "HUD_TEXT"), "#070809")
        legacy = {key: value for key, value in palette.items() if not key.startswith("HUD_")}
        self.assertEqual(ui_theme.hud_color(legacy, "HUD_SIGNAL"), legacy["SIGNAL"])
        self.assertEqual(ui_theme.hud_color(legacy, "HUD_LISTEN"), legacy["BLUE"])
        self.assertEqual(ui_theme.hud_state(ui_theme.SIGNAL), ui_theme.HUD_SIGNAL)
        self.assertEqual(ui_theme.hud_state(ui_theme.BLUE), ui_theme.HUD_LISTEN)
        self.assertEqual(ui_theme.hud_state("#123456"), "#123456")

    def test_custom_profile_round_trips_and_rejects_invalid_values(self):
        colors = dict(ui_theme.COLOR_PRESETS["Alto contraste"])
        ui_theme.save_color_profile("Mi tema", colors)
        profiles, active = ui_theme.color_profiles()
        self.assertEqual(active, "Mi tema")
        self.assertEqual(profiles["Mi tema"], colors)

        with self.assertRaises(ValueError):
            ui_theme.save_color_profile("Alto contraste", colors)
        with self.assertRaises(ValueError):
            ui_theme.save_color_profile("Otro tema", {**colors, "ACCENT": "rojo"})
        with self.assertRaises(ValueError):
            ui_theme.save_color_profile("", colors)


if __name__ == "__main__":
    unittest.main()
