import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import discord_tas


class DiscordTASTests(unittest.TestCase):
    def setUp(self):
        self.patch = bytes(range(200))
        self.bounds = (-500, 30, 500, 730)
        self.point = {"x": 100, "y": 150, "width": 1000, "height": 700, "patch": self.patch.hex()}

    def test_points_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tas.json"
            discord_tas.save_points({"servidor": self.point, "juegos": self.point, "otro": {}}, path)
            self.assertEqual(discord_tas.load_points(path), {"servidor": self.point, "juegos": self.point})

    def test_replay_skips_server_on_correct_server_and_preview_never_clicks(self):
        with patch("core.discord_tas.foreground_window_state", return_value=(92, "", self.bounds)), patch(
            "core.discord_tas.window_at_point", return_value=92
        ), patch("core.discord_tas._patch_at", return_value=self.patch), patch(
            "win32gui.GetWindowText", return_value="#general | Los Papus - Discord"
        ), patch("pyautogui.click") as click:
            points = {"juegos": self.point}
            discord_tas.replay(points, "juegos", 92, self.bounds, preview=True)
            click.assert_not_called()
            discord_tas.replay(points, "juegos", 92, self.bounds)
            click.assert_called_once_with(-400, 180)

    def test_window_resize_keeps_a_matching_sidebar_point(self):
        resized = (-500, 30, 350, 650)
        with patch("core.discord_tas.foreground_window_state", return_value=(92, "", resized)), patch(
            "core.discord_tas.window_at_point", return_value=92
        ), patch("core.discord_tas._patch_at", return_value=self.patch), patch(
            "win32gui.GetWindowText", return_value="#general | Los Papus - Discord"
        ), patch("pyautogui.click") as click:
            discord_tas.replay({"juegos": self.point}, "juegos", 92, resized)
            click.assert_called_once_with(-400, 180)

    def test_changed_image_stops_replay(self):
        with patch("core.discord_tas.foreground_window_state", return_value=(92, "", self.bounds)), patch(
            "core.discord_tas.window_at_point", return_value=92
        ), patch("core.discord_tas._patch_at", return_value=bytes(reversed(self.patch))), patch(
            "win32gui.GetWindowText", return_value="#general | Los Papus - Discord"
        ), patch("pyautogui.click") as click:
            with self.assertRaisesRegex(RuntimeError, "cambió"):
                discord_tas.replay({"juegos": self.point}, "juegos", 92, self.bounds)
            click.assert_not_called()
