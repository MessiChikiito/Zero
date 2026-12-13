import json
import unittest
from unittest import mock

from core import zero_media
from core.windows_media import MediaPlayback


class ZeroMediaTests(unittest.TestCase):
    def test_playback_reads_only_zero_browser_state(self):
        state = {"playing": True, "title": " Magnetic ", "artist": "ILLIT", "position": 3,
                 "duration": 0, "id": "dQw4w9WgXcQ",
                 "art": "https://lh3.googleusercontent.com/x=w60-h60"}
        with mock.patch("core.zero_browser.zero_browser.request",
                        return_value=(json.dumps(state), "current")) as request:
            found = zero_media.playback()
        self.assertEqual(found.track, MediaPlayback(
            "Magnetic", "ILLIT", source="Zero", playback="Playing",
            position=3.0, duration=0.0, artist="ILLIT",
        ))
        self.assertEqual(found.link, "https://music.youtube.com/watch?v=dQw4w9WgXcQ")
        self.assertEqual(found.art, state["art"])
        request.assert_called_once_with("now")

    def test_paused_and_stopped_state(self):
        paused = {"playing": False, "paused": True, "title": "Magnetic", "artist": "ILLIT"}
        stopped = {"playing": False, "paused": False, "title": "Magnetic"}
        closed = ("Abre el navegador de Zero para controlar YouTube Music.", "error")
        with mock.patch("core.zero_browser.zero_browser.request",
                        return_value=(json.dumps(paused), "current")):
            self.assertEqual(zero_media.track().playback, "Paused")
        with mock.patch("core.zero_browser.zero_browser.request",
                        return_value=(json.dumps(stopped), "current")):
            self.assertIsNone(zero_media.track())
        with mock.patch("core.zero_browser.zero_browser.request", return_value=closed):
            self.assertIsNone(zero_media.track())

    def test_cover_uses_the_public_cdn_size_for_the_hud_card(self):
        with mock.patch("core.music_search.fetch_cover", return_value="image") as fetch:
            self.assertEqual(
                zero_media.cover("https://lh3.googleusercontent.com/x=w60-h60", (300, 300)), "image",
            )
        fetch.assert_called_once_with("https://lh3.googleusercontent.com/x=w544-h544", (300, 300))
        self.assertIsNone(zero_media.cover(""))


if __name__ == "__main__":
    unittest.main()
