import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest import mock

from core import discord_presence
from core.windows_media import MediaPlayback


class _Response:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


def _track(**changes):
    values = {
        "title": "Magnetic", "details": "ILLIT · Super Real Me", "source": "Spotify.exe",
        "playback": "Playing", "position": 135.0, "duration": 160.0,
        "artist": "ILLIT", "album": "Super Real Me",
    }
    values.update(changes)
    return MediaPlayback(**values)


class ActivityTests(unittest.TestCase):
    def test_listening_activity_shows_the_same_track_as_the_media_card(self):
        activity = discord_presence.activity_for(
            _track(), art="https://cdn.example/cover.jpg", now=1_700_000_000,
        )

        self.assertEqual(activity["type"], discord_presence.LISTENING)
        self.assertEqual(activity["details"], "Magnetic")
        self.assertEqual(activity["state"], "ILLIT · Super Real Me")
        self.assertEqual(activity["assets"], {
            "large_image": "https://cdn.example/cover.jpg", "large_text": "Super Real Me",
        })
        self.assertEqual(activity["timestamps"], {
            "start": 1_700_000_000 - 135, "end": 1_700_000_000 - 135 + 160,
        })

    def test_paused_track_has_no_progress_bar(self):
        activity = discord_presence.activity_for(
            _track(playback="Paused", details="ILLIT · Super Real Me · En pausa"),
        )

        self.assertNotIn("timestamps", activity)
        self.assertEqual(activity["state"], "ILLIT · Super Real Me · En pausa")

    def test_without_a_cover_the_card_is_text_only(self):
        self.assertNotIn("large_image", discord_presence.activity_for(_track())["assets"])

    def test_the_title_is_not_repeated_when_there_is_no_album(self):
        activity = discord_presence.activity_for(_track(album=""))

        self.assertNotIn("large_text", activity.get("assets", {}))
        self.assertNotIn("Life Will Change", [
            value for value in activity.get("assets", {}).values() if isinstance(value, str)
        ])

    def test_long_fields_are_trimmed_to_discord_limits(self):
        activity = discord_presence.activity_for(_track(title="T" * 400, details="D" * 400))

        self.assertEqual(len(activity["details"]), 128)
        self.assertEqual(len(activity["state"]), 128)

    def test_song_link_makes_the_title_clickable(self):
        activity = discord_presence.activity_for(
            _track(), link="https://music.youtube.com/watch?v=dQw4w9WgXcQ",
        )

        self.assertEqual(activity["details_url"], "https://music.youtube.com/watch?v=dQw4w9WgXcQ")
        self.assertNotIn("buttons", activity)
        self.assertNotIn("details_url", discord_presence.activity_for(_track()))


class CoverArtTests(unittest.TestCase):
    def test_itunes_cover_matches_artist_and_title_and_is_cached(self):
        payload = {"results": [
            {"trackName": "Magnetic (Live)", "artistName": "Otro Grupo", "artworkUrl100": "https://x/1.jpg"},
            {"trackName": "Magnetic", "artistName": "ILLIT",
             "artworkUrl100": "https://is1-ssl.mzstatic.com/image/thumb/a/100x100bb.jpg"},
        ]}
        catalog = discord_presence.CoverArt((discord_presence._itunes,))
        with mock.patch.object(discord_presence.httpx, "get", return_value=_Response(payload)) as get:
            expected = discord_presence.Artwork("https://is1-ssl.mzstatic.com/image/thumb/a/600x600bb.jpg")
            self.assertEqual(catalog.cover("Magnetic", "ILLIT"), expected)
            self.assertEqual(catalog.cover("Magnetic", "ILLIT"), expected)
        self.assertEqual(get.call_count, 1)

    def test_deezer_is_used_when_itunes_has_no_match(self):
        deezer = {"data": [
            {"title": "Magnetic", "artist": {"name": "ILLIT"},
             "album": {"cover_xl": "https://cdn-images.dzcdn.net/cover/1000x1000.jpg"}},
        ]}
        catalog = discord_presence.CoverArt((discord_presence._itunes, discord_presence._deezer))
        with mock.patch.object(discord_presence.httpx, "get") as get:
            get.side_effect = [_Response({"results": []}), _Response(deezer)]
            self.assertEqual(catalog.cover("Magnetic", "ILLIT"),
                             discord_presence.Artwork("https://cdn-images.dzcdn.net/cover/1000x1000.jpg"))

    def test_missing_cover_is_remembered_and_failures_do_not_raise(self):
        catalog = discord_presence.CoverArt((discord_presence._itunes, discord_presence._deezer))
        with mock.patch.object(discord_presence.httpx, "get") as get:
            get.side_effect = [discord_presence.httpx.ConnectError("sin red"), _Response({"data": []})]
            self.assertEqual(catalog.cover("Otra canción", "Otro artista"), discord_presence.Artwork())
            self.assertEqual(catalog.cover("Otra canción", "Otro artista"), discord_presence.Artwork())
        self.assertEqual(get.call_count, 2)


class ZeroBrowserCoverTests(unittest.TestCase):
    def test_youtube_music_cover_comes_from_zero_browser(self):
        state = {"playing": True, "title": "Magnetic", "id": "dQw4w9WgXcQ",
                 "art": "https://lh3.googleusercontent.com/xyz=w60-h60-l90-rj"}
        with mock.patch("core.zero_browser.zero_browser.request", return_value=(json.dumps(state), "current")):
            self.assertEqual(discord_presence._zero_browser("Magnetic", "ILLIT"),
                             discord_presence.Artwork(
                                 "https://lh3.googleusercontent.com/xyz=w544-h544-l90-rj",
                                 "https://music.youtube.com/watch?v=dQw4w9WgXcQ",
                             ))

    def test_youtube_music_cover_ignores_other_tracks_and_pauses(self):
        other = {"playing": True, "title": "Otra canción", "art": "https://x/y"}
        paused = {"playing": False, "title": "Magnetic", "art": "https://x/y"}
        with mock.patch("core.zero_browser.zero_browser.request", return_value=(json.dumps(other), "current")):
            self.assertEqual(discord_presence._zero_browser("Magnetic", "ILLIT"), None)
        with mock.patch("core.zero_browser.zero_browser.request", return_value=(json.dumps(paused), "current")):
            self.assertEqual(discord_presence._zero_browser("Magnetic", "ILLIT"), None)

    def test_youtube_music_cover_is_skipped_when_the_browser_is_not_open(self):
        with mock.patch("core.zero_browser.zero_browser.request",
                        return_value=("Abre el navegador de Zero.", "error")):
            self.assertEqual(discord_presence._zero_browser("Magnetic", "ILLIT"), None)


class ZeroBrowserTrackTests(unittest.TestCase):
    def test_track_only_comes_from_zero_browser(self):
        state = {"playing": True, "title": "Magnetic", "artist": "ILLIT",
                 "position": 12.5, "duration": 160}
        with mock.patch("core.zero_browser.zero_browser.request",
                        return_value=(json.dumps(state), "current")) as request:
            track = discord_presence.zero_browser_track()
        self.assertEqual(track, MediaPlayback(
            "Magnetic", "ILLIT", source="Zero", playback="Playing",
            position=12.5, duration=160.0, artist="ILLIT",
        ))
        request.assert_called_once_with("now")

    def test_paused_track_keeps_the_card_without_progress(self):
        state = {"playing": False, "paused": True, "title": "Magnetic", "artist": "ILLIT"}
        with mock.patch("core.zero_browser.zero_browser.request",
                        return_value=(json.dumps(state), "current")):
            track = discord_presence.zero_browser_track()
        self.assertEqual(track.playback, "Paused")
        self.assertNotIn("timestamps", discord_presence.activity_for(track))

    def test_no_track_when_the_browser_is_closed_or_stopped(self):
        closed = ("Abre el navegador de Zero para controlar YouTube Music.", "error")
        stopped = {"playing": False, "paused": False, "title": "Magnetic"}
        with mock.patch("core.zero_browser.zero_browser.request", return_value=closed):
            self.assertIsNone(discord_presence.zero_browser_track())
        with mock.patch("core.zero_browser.zero_browser.request",
                        return_value=(json.dumps(stopped), "current")):
            self.assertIsNone(discord_presence.zero_browser_track())

    def test_presence_never_opens_a_windows_media_watcher(self):
        presence = discord_presence.DiscordPresence("200000000000000001")
        self.assertIs(presence._read, discord_presence.zero_browser_track)
        self.assertIsNone(presence._watcher)


class PresenceLoopTests(unittest.TestCase):
    def _run(self, responses, catalog=None, watcher=None):
        sent = []

        async def command(name, args=None):
            self.assertEqual(name, "SET_ACTIVITY")
            sent.append(args["activity"])

        presence = discord_presence.DiscordPresence(
            "200000000000000001", read=lambda: None, catalog=catalog or _Catalog(""),
            watcher=watcher, interval=0.01, idle_interval=0.01, settle=0, min_gap=0, grace=0,
            connect=lambda _id: None,
        )

        def read():
            value = responses.pop(0) if responses else None
            if not responses:
                presence._stop.set()
            return value

        presence._read = read
        asyncio.run(presence._loop(SimpleNamespace(command=command)))
        return sent

    def test_activity_is_sent_once_and_cleared_when_the_session_ends(self):
        track = _track()
        sent = self._run([track, track, None], _Catalog("https://cdn.example/cover.jpg"))

        self.assertEqual(len(sent), 2)
        self.assertEqual(sent[0]["details"], "Magnetic")
        self.assertEqual(sent[0]["assets"]["large_image"], "https://cdn.example/cover.jpg")
        self.assertIsNone(sent[1])

    def test_paused_session_never_publishes_progress(self):
        sent = self._run([_track(playback="Paused")])
        self.assertNotIn("timestamps", sent[0])

    def test_a_duration_that_arrives_late_republishes_the_progress_bar(self):
        loading = _track(duration=0.0, position=1.0)
        ready = _track(duration=160.0, position=1.0)
        sent = self._run([loading, ready, None], _Catalog(""))

        self.assertEqual(len(sent), 3)
        self.assertNotIn("end", sent[0]["timestamps"])
        self.assertEqual(sent[1]["timestamps"]["end"] - sent[1]["timestamps"]["start"], 160)
        self.assertIsNone(sent[2])

    def test_watcher_publishes_track_changes_as_they_happen(self):
        watcher = _FakeWatcher([_track(title="Heaven", details="Shihoko Hirata"), None])

        sent = self._run([None], watcher=lambda: watcher)

        self.assertEqual([activity and activity["details"] for activity in sent], ["Heaven", None])
        self.assertTrue(watcher.closed)

    def test_the_card_stays_visible_while_the_next_song_starts(self):
        following = _track(title="Color Your Night", details="Lotus Juice")
        watcher = _FakeWatcher(
            [_track(title="Heaven", details="Shihoko Hirata"), None],
            drains=[discord_presence.NO_UPDATE, following],
        )

        sent = self._run([None], watcher=lambda: watcher)

        details = [activity and activity["details"] for activity in sent]
        self.assertEqual(details[:2], ["Heaven", "Color Your Night"])
        self.assertNotIn(None, details[:2])


class _FakeWatcher:
    def __init__(self, updates, drains=None):
        self.updates = list(updates)
        self.drains = list(drains or [])
        self.closed = False

    @property
    def alive(self):
        return bool(self.updates)

    def next(self, timeout):
        return self.updates.pop(0) if self.updates else discord_presence.NO_UPDATE

    def drain(self):
        return self.drains.pop(0) if self.drains else discord_presence.NO_UPDATE

    def close(self):
        self.closed = True


class _Catalog:
    def __init__(self, url):
        self.url = url
        self.calls = []

    def cover(self, title, artist):
        self.calls.append((title, artist))
        return discord_presence.Artwork(self.url)


if __name__ == "__main__":
    unittest.main()
