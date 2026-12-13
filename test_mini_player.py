import json
import tempfile
import time
import tkinter as tk
import unittest
from io import BytesIO
from pathlib import Path
from unittest import mock

from PIL import Image
from PIL import ImageTk

import core.app_settings as app_settings
import core.album_backdrop as album_backdrop
import core.mini_player as mini_player
import core.zero_browser as zero_browser


def _cover_bytes():
    """Carátula sintética: mitad roja y mitad azul."""
    image = Image.new("RGB", (64, 64), (200, 30, 40))
    for x in range(32, 64):
        for y in range(64):
            image.putpixel((x, y), (20, 60, 190))
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


class BackdropTests(unittest.TestCase):
    def test_dominant_colors_come_from_the_cover(self):
        with Image.open(BytesIO(_cover_bytes())) as cover:
            colors = album_backdrop.dominant_colors(cover.convert("RGB"))

        self.assertGreaterEqual(len(colors), 2)
        reds = [color for color in colors if color[0] > color[2]]
        blues = [color for color in colors if color[2] > color[0]]
        self.assertTrue(reds and blues, colors)

    def test_frames_cycle_and_match_the_requested_size(self):
        colors = [(120, 30, 40), (20, 40, 120)]
        frames = album_backdrop.frames(colors, (120, 24), "aurora", count=8)

        self.assertEqual(len(frames), 8)
        self.assertTrue(all(frame.size == (120, 24) for frame in frames))
        # Un bucle perfecto no repite el primer fotograma al final.
        self.assertNotEqual(frames[0].tobytes(), frames[4].tobytes())

    def test_every_pattern_draws_something_different(self):
        colors = [(120, 30, 40), (20, 40, 120), (30, 120, 70)]
        seen = set()
        for pattern in album_backdrop.PATTERNS:
            frames = album_backdrop.frames(colors, (80, 16), pattern, count=4, edge=(32, 32, 32))
            self.assertEqual(len(frames), 4)
            self.assertEqual(frames[0].size, (80, 16))
            seen.add(frames[1].tobytes())
        self.assertEqual(len(seen), len(album_backdrop.PATTERNS))

    def test_every_pattern_survives_a_short_palette(self):
        # Una carátula puede dar uno o dos tonos: ningún patrón debe romperse.
        for colors in ([(120, 30, 40), (20, 40, 120)], [(90, 90, 90)]):
            for pattern in album_backdrop.PATTERNS:
                frames = album_backdrop.frames(colors, (80, 16), pattern, count=3,
                                               edge=(32, 32, 32))
                self.assertEqual(len(frames), 3, pattern)
                self.assertEqual(frames[0].size, (80, 16), pattern)

    def test_animation_loop_closes_without_a_jump(self):
        colors = [(120, 40, 60), (30, 90, 160), (200, 120, 40)]

        def distance(first, second):
            left, right = first.load(), second.load()
            return sum(abs(left[x, y][0] - right[x, y][0]) for x in range(0, 120, 4)
                       for y in range(0, 16, 4))

        for pattern in album_backdrop.PATTERNS:
            frames = album_backdrop.frames(colors, (120, 16), pattern, count=30, edge=(28, 28, 28))
            steps = [distance(a, b) for a, b in zip(frames, frames[1:])]
            # El salto de cierre no puede ser mayor que un paso normal (con un
            # margen por el redondeo de la rejilla de muestreo).
            self.assertLessEqual(distance(frames[-1], frames[0]), max(steps) * 1.15, pattern)

    def test_refresh_rate_is_reasonable(self):
        self.assertTrue(24 <= album_backdrop.refresh_rate() <= 360)

    def test_feather_alpha_goes_from_transparent_to_opaque(self):
        mask = album_backdrop.feather_alpha(40, 8, 0.6, "left")
        self.assertEqual(mask.size, (40, 8))
        column = [mask.getpixel((x, 4)) for x in range(40)]

        self.assertEqual(column[0], 0)
        self.assertEqual(column[-1], round(255 * 0.6))
        self.assertEqual(column, sorted(column))
        self.assertLess(column[1], column[-1])

    def test_feather_alpha_is_mirrored_on_the_right(self):
        left = album_backdrop.feather_alpha(30, 4, 1.0, "left")
        right = album_backdrop.feather_alpha(30, 4, 1.0, "right")

        self.assertEqual([left.getpixel((x, 0)) for x in range(30)],
                         [right.getpixel((29 - x, 0)) for x in range(30)])

    def test_feather_edges_repeat_the_border_colour(self):
        frame = album_backdrop.frame_image([(120, 30, 40), (20, 40, 120)], (80, 10), 0.0, "onda")
        left, right = album_backdrop.feather_edges(frame, 24)

        self.assertEqual(left.size, (24, 10))
        self.assertEqual(right.size, (24, 10))
        for y in range(10):
            self.assertEqual({left.getpixel((x, y)) for x in range(24)},
                             {frame.getpixel((0, y))})
            self.assertEqual({right.getpixel((x, y)) for x in range(24)},
                             {frame.getpixel((79, y))})


class _Window:
    def __init__(self, url="https://music.youtube.com/watch?v=dQw4w9WgXcQ", result=True):
        self.url = url
        self.result = result
        self.scripts = []

    def get_current_url(self):
        return self.url

    def evaluate_js(self, script):
        self.scripts.append(script)
        return self.result


class ClockTests(unittest.TestCase):
    def test_clock_and_seek_helpers(self):
        self.assertEqual(mini_player.clock(0), "0:00")
        self.assertEqual(mini_player.clock(135), "2:15")
        self.assertEqual(mini_player.clock(-5), "0:00")
        self.assertEqual(mini_player.seek_seconds(0.5, 200), 100)
        self.assertEqual(mini_player.seek_seconds(0.5, 0), 0)
        self.assertEqual(mini_player.seek_seconds(2, 10), 10)
        self.assertEqual(mini_player.seek_seconds(-1, 10), 0)


class BrowserActionTests(unittest.TestCase):
    def test_seek_moves_the_player_and_reports_the_position(self):
        window = _Window(result=90.0)

        message, status = zero_browser._browser_action(window, "seek", None, 90)

        self.assertEqual(status, "verified")
        self.assertIn("1:30", message)
        self.assertIn("v.currentTime = Math.max(0, Math.min(90.0", window.scripts[0])

    def test_skip_is_relative_and_rejects_invalid_values(self):
        window = _Window(result=42.0)

        self.assertEqual(zero_browser._browser_action(window, "skip", None, -10)[1], "verified")
        self.assertIn("v.currentTime + -10.0", window.scripts[0])
        self.assertEqual(zero_browser._browser_action(window, "seek", None, "mucho")[1], "error")

    def test_shuffle_and_like_toggle_the_player_buttons(self):
        self.assertEqual(zero_browser._browser_action(_Window(result=True), "shuffle", None)[1], "verified")
        self.assertEqual(zero_browser._browser_action(_Window(result=True), "like", None)[1], "verified")
        self.assertEqual(zero_browser._browser_action(_Window(result=None), "shuffle", None)[1], "error")

    def test_actions_need_the_music_page(self):
        window = _Window(url="https://example.com/")

        self.assertEqual(zero_browser._browser_action(window, "shuffle", None)[1], "error")
        self.assertEqual(window.scripts, [])


class MiniPlayerWindowTests(unittest.TestCase):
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
        request = mock.patch.object(zero_browser.zero_browser, "request", return_value=("", "error"))
        self.request = request.start()
        self.addCleanup(request.stop)

    def _player(self):
        player = mini_player.MiniPlayer(self.root)
        self.addCleanup(lambda: player.close(notify=False))
        return player

    def test_shows_the_current_song_and_toggles_like(self):
        player = self._player()
        state = {
            "title": "Magnetic", "artist": "ILLIT", "playing": True, "paused": False,
            "position": 135.0, "duration": 160.0, "liked": True, "shuffle": False,
            "art": "", "id": "dQw4w9WgXcQ",
        }

        player._apply((json.dumps(state), "current"))

        self.assertEqual(player.title.cget("text"), "Magnetic")
        self.assertEqual(player.artist.cget("text"), "ILLIT")
        self.assertEqual(player.elapsed.cget("text"), "2:15")
        self.assertEqual(player.total.cget("text"), "2:40")
        self.assertEqual(player.play.cget("text"), mini_player.glyphs_for(player._icon_family)["pause"])
        self.assertEqual(player.like.cget("text"), mini_player.glyphs_for(player._icon_family)["heart_on"])

    def test_copy_link_uses_the_current_video(self):
        player = self._player()
        player._state = {"id": "dQw4w9WgXcQ"}

        with mock.patch("win32clipboard.OpenClipboard") as opened, \
                mock.patch("win32clipboard.EmptyClipboard"), \
                mock.patch("win32clipboard.CloseClipboard"), \
                mock.patch("win32clipboard.SetClipboardText") as copied:
            player._copy_link()

        self.assertTrue(opened.called)
        self.assertEqual(copied.call_args[0][0], "https://music.youtube.com/watch?v=dQw4w9WgXcQ")

    def test_seek_thumb_never_disappears(self):
        player = self._player()

        for fraction in (0.0, 0.5, 1.0):
            player._paint_bar(fraction)
            thumbs = [item for item in player.bar.find_all()
                      if player.bar.type(item) == "oval"]
            self.assertEqual(len(thumbs), 1, fraction)

        player._paint_strip_bar(0.0)
        self.assertTrue(player.strip_canvas.itemcget(player.strip_bar_track, "fill"))

    def test_seek_bar_sends_an_absolute_position(self):
        player = self._player()
        player._state = {"duration": 200.0}
        player._send = mock.Mock()
        event = type("Event", (), {"x": 50})()

        player._bar_press(event)
        player._bar_release(event)

        player._send.assert_called_once()
        self.assertEqual(player._send.call_args[0][0], "seek")
        self.assertGreater(player._send.call_args[0][1], 0)

    def test_strip_hides_while_another_app_is_fullscreen(self):
        player = self._player()
        with mock.patch.object(mini_player, "foreground_is_fullscreen", return_value=True):
            player._update_visibility()
            self.assertFalse(player._strip_shown)
            root_state = player.strip.state()
        self.assertEqual(root_state, "withdrawn")
        with mock.patch.object(mini_player, "foreground_is_fullscreen", return_value=False):
            player._update_visibility()
        self.assertTrue(player._strip_shown)

    def test_strip_has_the_full_set_of_controls(self):
        player = self._player()
        g = mini_player.glyphs_for(player._icon_family)

        texts = [player.strip_text(item) for item in (
            player.strip_prev, player.strip_play, player.strip_next,
            player.strip_shuffle, player.strip_like, player.strip_copy,
            player.strip_volume, player.strip_open,
        )]
        # Todos los iconos salen del mismo juego: la fila se ve homogénea.
        self.assertEqual(texts[:6], [g["prev"], g["play"], g["next"], g["shuffle"],
                                     g["heart"], g["copy"]])
        self.assertEqual(texts[6], mini_player.volume_glyph(None))
        self.assertEqual(texts[7], g["open"])

    def test_strip_icons_share_one_size(self):
        player = self._player()
        tamaños = {player.strip_canvas.itemcget(item, "font") for item in (
            player.strip_prev, player.strip_play, player.strip_next,
            player.strip_shuffle, player.strip_like, player.strip_copy,
            player.strip_volume, player.strip_open,
        )}

        self.assertEqual(len(tamaños), 1, tamaños)
        self.assertIn(player._icon_family, tamaños.pop())

    def test_volume_icon_follows_the_level(self):
        player = self._player()

        player._volume = 0.0
        player._paint_volume()
        self.assertEqual(player.strip_text(player.strip_volume), mini_player.GLYPH_MUTE)

        player._volume = 0.8
        player._paint_volume()
        self.assertEqual(player.strip_text(player.strip_volume), "\uE995")
        self.assertNotEqual(mini_player.GLYPH_MUTE, "\uE995")

    def test_every_icon_theme_is_complete(self):
        claves = ("prev", "play", "pause", "next", "shuffle", "heart", "heart_on",
                  "copy", "open", "close", "gallery")
        for nombre, info in mini_player.ICON_THEMES.items():
            for clave in claves:
                self.assertIn(clave, info["glyphs"], f"{nombre} sin {clave}")
            self.assertTrue(info["glyphs"]["prev"] and info["glyphs"]["heart_on"])

    def test_cyberpunk_theme_uses_its_own_glyphs_and_colour(self):
        player = self._player()
        player._set_enabled(True)
        player._set_icon_theme("cyber")

        g = mini_player.ICON_THEMES["cyber"]["glyphs"]
        self.assertEqual(player._icon_theme, "cyber")
        self.assertEqual(player.strip_text(player.strip_prev), g["prev"])
        self.assertEqual(player.strip_text(player.strip_open), g["open"])
        self.assertEqual(player.strip_canvas.itemcget(player.strip_prev, "fill"),
                         mini_player.ICON_THEMES["cyber"]["colour"])
        self.assertEqual(player.strip_text(player.strip_volume),
                         mini_player.volume_glyph(player._volume, "cyber"))
        # Las barras del volumen cambian con el nivel.
        self.assertEqual(mini_player.volume_glyph(0.0, "cyber"),
                         mini_player._VOLUME_BARS[0])
        self.assertEqual(mini_player.volume_glyph(1.0, "cyber"),
                         mini_player._VOLUME_BARS[3])

    def test_switching_theme_keeps_the_row_inside_the_strip(self):
        player = self._player()
        for theme in mini_player.ICON_THEME_KEYS:
            player._set_icon_theme(theme)
            x = player.strip_canvas.coords(player.strip_prev)[0]
            self.assertGreater(x, player._text_x)
            self.assertLessEqual(player._text_x + player._text_max, x)

    def test_strip_volume_button_opens_a_vertical_slider(self):
        player = self._player()
        player._volume = 0.4

        player.toggle_strip_volume()

        self.assertTrue(player._strip_volume_open)
        self.assertEqual(player.strip_volume_window.state(), "normal")
        painted = player.strip_volume_panel.find_all()
        self.assertTrue(painted, "el deslizador debe pintarse al abrirse")
        player.hide_strip_volume()
        self.assertFalse(player._strip_volume_open)
        self.assertEqual(player.strip_volume_window.state(), "withdrawn")

    def test_title_and_artist_start_on_the_left(self):
        player = self._player()

        self.assertEqual(player.strip_canvas.itemcget(player.strip_title, "anchor"), "w")
        self.assertEqual(player.strip_canvas.itemcget(player.strip_artist, "anchor"), "w")
        title_x = player.strip_canvas.coords(player.strip_title)[0]
        artist_x = player.strip_canvas.coords(player.strip_artist)[0]
        self.assertEqual(title_x, artist_x)
        self.assertLess(title_x, player._strip_width // 2)

    def test_long_titles_start_a_carousel(self):
        player = self._player()
        long_title = ("NieR Replicant Song of the Ancients / Fate Headphone Mix "
                      "(Orchestral Arrangement Deluxe Edition)")
        player._apply_text(long_title, "Nuadacube")

        state = player._marquees["title"]
        self.assertTrue(state["active"])
        # Una sola copia: el trozo visible nunca puede superponerse con otro.
        self.assertEqual(player.strip_canvas.itemcget(player.strip_title_next, "text"), "")
        visible = player.strip_text(player.strip_title)
        self.assertLessEqual(player._title_font.measure(visible), player._text_max)
        self.assertNotEqual(visible, long_title)

        player._marquee_tick()
        player._stop_marquee()
        self.assertGreater(state["index"], 0)
        slid = player.strip_text(player.strip_title)
        self.assertLessEqual(player._title_font.measure(slid), player._text_max)
        self.assertNotEqual(slid, visible)

    def test_short_titles_do_not_scroll(self):
        player = self._player()
        player._apply_text("Corta", "Artista")

        self.assertFalse(player._marquees["title"]["active"])
        self.assertEqual(player.strip_canvas.itemcget(player.strip_title_next, "text"), "")
        self.assertEqual(player.strip_canvas.itemcget(player.strip_title, "text"), "Corta")
        self.assertEqual(player.strip_canvas.coords(player.strip_title)[0], player._text_x)
        player._stop_marquee()

    def test_album_colors_build_the_animated_backdrop(self):
        player = self._player()
        app_settings.save_settings({"mini_player_pattern": "onda"})
        player._pattern = "onda"
        with Image.open(BytesIO(_cover_bytes())) as cover:
            player._cover_image = cover.convert("RGB").copy()

        player._rebuild_backdrop()

        deadline = time.time() + 20
        while time.time() < deadline and not player._frames:
            player._drain()
            player.root.update()
            time.sleep(0.05)
        self.assertTrue(player._frames, "el fondo animado no se generó")
        self.assertEqual(len(player._frames), player._frame_count())
        expected = (player._strip_width, player._bar_height)
        self.assertEqual((player._frames[0].width(), player._frames[0].height()), expected)

    def test_static_pattern_does_not_schedule_animation_frames(self):
        player = self._player()
        app_settings.save_settings({"mini_player_pattern": "fijo"})
        player._pattern = "fijo"
        with Image.open(BytesIO(_cover_bytes())) as cover:
            player._cover_image = cover.convert("RGB").copy()

        player._rebuild_backdrop()
        deadline = time.time() + 20
        while time.time() < deadline and not player._frames:
            player._drain()
            player.root.update()
            time.sleep(0.05)

        self.assertTrue(player._frames)
        self.assertIsNone(player._frame_job)

    def test_fps_limit_never_exceeds_the_screen(self):
        player = self._player()

        with mock.patch.object(mini_player.ui_layout, "on_battery", return_value=False):
            player._fps_setting = 30
            self.assertEqual(player._target_fps(), 30)
            player._fps_setting = 0
            self.assertEqual(player._target_fps(), album_backdrop.refresh_rate())

    def test_battery_falls_back_to_30_fps(self):
        player = self._player()

        with mock.patch.object(mini_player.ui_layout, "on_battery", return_value=True):
            player._fps_setting = 0
            self.assertEqual(player._target_fps(), 30)

    def test_shell_windows_are_not_treated_as_fullscreen(self):
        with mock.patch.object(mini_player, "_process_name", return_value="explorer.exe"):
            self.assertFalse(mini_player.foreground_is_fullscreen())

    def test_visible_strip_is_raised_when_something_covers_it(self):
        player = self._player()
        player._strip_shown = True

        with mock.patch.object(mini_player, "foreground_is_fullscreen", return_value=False), \
                mock.patch.object(mini_player.MiniPlayer, "_covered", return_value=True), \
                mock.patch.object(mini_player.MiniPlayer, "_raise_window") as raised:
            player._update_visibility()

        self.assertTrue(raised.called)

    def test_strip_is_not_re_raised_when_it_is_already_on_top(self):
        player = self._player()
        player._strip_shown = True

        with mock.patch.object(mini_player, "foreground_is_fullscreen", return_value=False), \
                mock.patch.object(mini_player.MiniPlayer, "_covered", return_value=False), \
                mock.patch.object(mini_player.MiniPlayer, "_raise_window") as raised:
            player._update_visibility()

        self.assertFalse(raised.called)

    def test_covered_detects_the_taskbar_over_the_strip(self):
        player = self._player()

        with mock.patch.object(mini_player, "window_handle", return_value=4242), \
                mock.patch("win32gui.WindowFromPoint", return_value=4242), \
                mock.patch("win32gui.GetAncestor", return_value=4242):
            self.assertFalse(player._covered())

        with mock.patch.object(mini_player, "window_handle", return_value=4242), \
                mock.patch("win32gui.WindowFromPoint", return_value=4242), \
                mock.patch("win32gui.GetAncestor", return_value=132280), \
                mock.patch("win32gui.GetClassName", return_value="Shell_TrayWnd"):
            self.assertTrue(player._covered())

    def test_a_user_window_over_the_strip_is_left_alone(self):
        player = self._player()

        with mock.patch.object(mini_player, "window_handle", return_value=4242), \
                mock.patch("win32gui.WindowFromPoint", return_value=4242), \
                mock.patch("win32gui.GetAncestor", return_value=999), \
                mock.patch("win32gui.GetClassName", return_value="Chrome_WidgetWin_1"):
            self.assertFalse(player._covered())

    def test_every_pattern_has_a_label_and_a_group(self):
        self.assertEqual(set(mini_player._PATTERN_LABELS), set(album_backdrop.PATTERNS))
        grouped = [key for _title, keys in mini_player._PATTERN_GROUPS for key in keys]
        self.assertEqual(sorted(grouped), sorted(album_backdrop.PATTERNS))
        self.assertEqual(len(grouped), len(set(grouped)))

    def test_every_speed_advances_one_frame_per_tick(self):
        player = self._player()
        player._fps = 100
        player._reactive = False

        for speed in (0.2, 0.5, 1.0, 2.0, 3.0):
            player._speed = speed
            count = player._frame_count()
            player._frames = [None] * count
            interval = player._frame_interval()
            steps = player._advance_speed() * interval / 1000.0 * count
            self.assertAlmostEqual(steps, 1.0, delta=0.1, msg=f"velocidad {speed}")

    def test_sound_never_repeats_a_frame(self):
        player = self._player()
        player._fps = 100
        player._reactive = True
        player._speed = 0.5
        count = player._frame_count()
        player._frames = [None] * count

        for level in (0.0, 0.15, 0.4, 1.0):
            player._level.value = level
            interval = player._frame_interval()
            steps = player._advance_speed() * interval / 1000.0 * count
            # Nunca se queda en el mismo fotograma (eso sí se vería a tirones);
            # con mucho volumen el bucle puede saltarse alguno, que no se nota.
            self.assertGreaterEqual(steps, 0.85, msg=f"nivel {level}")
            self.assertLessEqual(steps, 1.35, msg=f"nivel {level}")
        player._level.value = 0.0

    def test_idle_backdrop_is_as_fluid_as_playing(self):
        player = self._player()
        player._fps = 100
        player._frames = [None] * player._frame_count()

        self.assertEqual(player._state, {})
        intervalo, _avance = player._next_step()
        # Sin música no se congela ni baja de ~50 fps: se nota a tirones.
        self.assertGreaterEqual(1000 / intervalo, 50)

        player._state = {"title": "Magnetic", "playing": True}
        intervalo, avance = player._next_step()
        self.assertGreaterEqual(1000 / intervalo, 50)
        self.assertAlmostEqual(avance, player._advance_speed())

    def test_clean_edges_keep_the_fade_still(self):
        colors = [(120, 30, 40), (20, 40, 120)]
        scenes = album_backdrop.frames(colors, (200, 32), "particulas", count=8)
        gradient = album_backdrop.frames(colors, (200, 32), "barrido", count=8)

        self.assertTrue(mini_player.MiniPlayer._edges_are_static(scenes))
        self.assertFalse(mini_player.MiniPlayer._edges_are_static(gradient))
        self.assertFalse(mini_player.MiniPlayer._edges_are_static([]))

    def test_hidden_strip_does_not_start_the_frame_timer(self):
        player = self._player()
        player._fps = 100
        player._frames = [ImageTk.PhotoImage(Image.new("RGB", (8, 8), "red"), master=player.strip)]
        player._pattern = "onda"
        player._strip_shown = False

        player._start_frames()

        self.assertIsNone(player._frame_job)
        player._strip_shown = True
        player._start_frames()
        self.assertIsNotNone(player._frame_job)
        player._stop_frames()

    def test_low_speed_gets_more_frames(self):
        player = self._player()
        player._fps = 100
        player._speed = 1.0

        self.assertGreater(player._frame_count(), 0)
        slow = player._frame_count()
        player._speed = 0.5
        self.assertGreater(player._frame_count(), slow)
        self.assertLessEqual(player._frame_count(), mini_player.FRAME_CAP)

    def test_speed_changes_the_animation_pace(self):
        player = self._player()
        player._fps = 100
        player._speed = 2.0
        player._reactive = False
        player._strip_shown = True
        player._state = {"title": "Magnetic", "playing": True}
        player._frames = [ImageTk.PhotoImage(Image.new("RGB", (8, 8), "red"), master=player.strip)]

        player._animate(10)
        player._animate(10)
        player._stop_frames()

        self.assertAlmostEqual(player._phase, 0.04, places=3)

    def test_music_makes_the_animation_move_faster(self):
        player = self._player()
        player._fps = 100
        player._speed = 2.0
        player._strip_shown = True
        player._state = {"title": "Magnetic", "playing": True}
        player._frames = [ImageTk.PhotoImage(Image.new("RGB", (8, 8), "red"), master=player.strip)]

        player._reactive = False
        player._animate(10)
        player._animate(10)
        quiet = player._phase
        player._stop_frames()

        player._phase = 0.0
        player._reactive = True
        player._level.value = 0.5
        player._animate(10)
        player._animate(10)
        self.assertGreater(player._phase, quiet)
        player._level.value = 0.0
        player._stop_frames()

    def test_rebuilding_the_backdrop_keeps_the_loop_phase(self):
        player = self._player()
        player._phase = 0.42
        frames = [Image.new("RGB", (player._strip_width, player._bar_height), "red")]

        player._fingerprint = ("algo",)
        player._set_frames(("algo",), frames)

        self.assertAlmostEqual(player._phase, 0.42, places=3)
        player._stop_frames()

    def test_long_titles_are_trimmed_to_the_strip_width(self):
        player = self._player()
        player._apply_text("T" * 200, "Artista")
        text = player.strip_text(player.strip_title)

        self.assertTrue(text.endswith("…"))
        self.assertLessEqual(player._title_font.measure(text), player._text_max)
        player._stop_marquee()

    def test_width_setting_relayouts_the_strip(self):
        player = self._player()
        app_settings.save_settings({"mini_player_width": 900})

        with mock.patch.object(mini_player, "foreground_is_fullscreen", return_value=False), \
                mock.patch.object(mini_player.MiniPlayer, "_raise_window"):
            player._update_visibility()

        self.assertEqual(player._strip_width, 900)
        self.assertGreater(player._text_max, 400)
        player._stop_frames()

    def test_opacity_follows_the_saved_setting(self):
        player = self._player()
        app_settings.save_settings({"mini_player_opacity": 55})

        player._update_visibility()

        self.assertAlmostEqual(float(player.strip.attributes("-alpha")), 0.55, places=2)
        self.assertAlmostEqual(float(player.pip.attributes("-alpha")), 0.55, places=2)

    def test_strip_is_finished_with_a_fade_on_both_sides(self):
        player = self._player()
        player._paint_feathers(0)

        self.assertIsNotNone(player._wings)
        wings = player._wings
        self.assertEqual(wings.width, player._feather_px * 2 + player._strip_width)
        self.assertEqual(wings._point.x + player._feather_px, player._strip_x)
        self.assertEqual(wings._point.y, player._screen_bottom - player._bar_height)

    def test_wings_leave_the_middle_transparent(self):
        frame = album_backdrop.frame_image([(200, 60, 40), (30, 90, 160)], (300, 20), 0.0, "onda")
        image = album_backdrop.wings(frame, 40, 0.6, 300)

        self.assertEqual(image.size, (380, 20))
        self.assertEqual(image.getpixel((40 + 150, 10))[3], 0)
        self.assertEqual(image.getpixel((0, 10))[3], 0)
        self.assertEqual(image.getpixel((39, 10))[3], round(255 * 0.6))
        self.assertEqual(image.getpixel((340, 10))[3], round(255 * 0.6))
        self.assertEqual(image.getpixel((379, 10))[3], 0)

    def test_fade_follows_the_strip_transparency(self):
        player = self._player()
        player._paint_feathers(0)
        app_settings.save_settings({"mini_player_opacity": 40})

        with mock.patch.object(mini_player.album_backdrop, "wings_bytes",
                               wraps=album_backdrop.wings_bytes) as spy:
            player._update_visibility()

        self.assertAlmostEqual(player._alpha, 0.4, places=2)
        self.assertTrue(spy.called)
        self.assertAlmostEqual(spy.call_args[0][2], 0.4, places=2)

    def test_edge_images_feed_the_same_fade(self):
        frame = album_backdrop.frame_image([(200, 60, 40), (30, 90, 160)], (120, 16), 0.3, "onda")
        completo = album_backdrop.wings_bytes(frame, 30, 0.7, 120)
        edges = mini_player.MiniPlayer._edge_image(frame)
        reducido = album_backdrop.wings_bytes(edges, 30, 0.7, 120)

        self.assertEqual(edges.size, (2, 16))
        self.assertEqual(completo, reducido)

    def test_wings_bytes_match_the_reference_image(self):
        frame = album_backdrop.frame_image([(200, 60, 40), (30, 90, 160)], (120, 16), 0.3, "onda")
        reference = album_backdrop.wings(frame, 30, 0.7, 120)
        raw = album_backdrop.wings_bytes(frame, 30, 0.7, 120)

        self.assertEqual(len(raw), 180 * 16 * 4)
        for x, y in ((0, 4), (29, 8), (60, 8), (150, 8), (179, 12)):
            blue, green, red, alpha = raw[(y * 180 + x) * 4:(y * 180 + x) * 4 + 4]
            expected_red, expected_green, expected_blue, expected_alpha = reference.getpixel((x, y))
            self.assertEqual(alpha, expected_alpha, (x, y))
            if expected_alpha:
                self.assertAlmostEqual(red, expected_red * expected_alpha / 255, delta=1)
                self.assertAlmostEqual(green, expected_green * expected_alpha / 255, delta=1)
                self.assertAlmostEqual(blue, expected_blue * expected_alpha / 255, delta=1)
