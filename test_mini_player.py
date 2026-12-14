import json
import tempfile
import time
import tkinter as tk
import unittest
from io import BytesIO
from pathlib import Path
from unittest import mock

from PIL import Image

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
            # El bucle completo: hay efectos que casi siempre están apagados.
            seen.add(b"".join(frame.tobytes() for frame in frames))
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

    def test_mix3_survives_a_short_palette(self):
        for colors in ([], [(10, 20, 30)], [(10, 20, 30), (40, 50, 60)]):
            self.assertEqual(len(album_backdrop._mix3(colors, 0.9)), 3, colors)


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
        self.assertIn("player.seekTo(capped, true)", window.scripts[0])
        self.assertIn("v.currentTime = Math.max(0, Math.min(target", window.scripts[0])

    def test_skip_is_relative_and_rejects_invalid_values(self):
        window = _Window(result=42.0)

        self.assertEqual(zero_browser._browser_action(window, "skip", None, -10)[1], "verified")
        self.assertIn("player.getCurrentTime() + -10.0", window.scripts[0])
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
        # El resultado de foreground_is_fullscreen depende del escritorio real:
        # durante el arranque de la barra se fija para que las pruebas no se
        # escondan solo porque la terminal esté maximizada.
        with mock.patch.object(mini_player, "foreground_is_fullscreen", return_value=False):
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
        # La primera lectura de una canción nueva arranca el reloj en 0:00 y
        # pide el estado otra vez (el navegador aún devuelve la posición vieja).
        player._apply((json.dumps(state), "current"))

        self.assertEqual(player.pip_text(player.title), "Magnetic")
        self.assertEqual(player.pip_text(player.artist), "ILLIT")
        self.assertEqual(player.pip_text(player.elapsed), "2:15")
        self.assertEqual(player.pip_text(player.total), "2:40")
        self.assertEqual(player.pip_text(player.play),
                         mini_player.glyphs_for(player._icon_family)["pause"])
        self.assertEqual(player.pip_text(player.like),
                         mini_player.glyphs_for(player._icon_family)["heart_on"])

    def test_the_clock_starts_over_when_the_song_changes(self):
        player = self._player()
        first = {"title": "Magnetic", "artist": "ILLIT", "playing": True,
                 "position": 135.0, "duration": 160.0, "id": "uno"}
        second = {"title": "Nocturne", "artist": "Laufey", "playing": True,
                  # Posición y duración de la canción anterior: las que devuelve
                  # el navegador mientras cambia el vídeo.
                  "position": 135.0, "duration": 160.0, "id": "dos"}
        player._apply((json.dumps(first), "current"))
        player._apply((json.dumps(first), "current"))
        self.assertEqual(player.pip_text(player.elapsed), "2:15")

        with mock.patch.object(player, "_refresh_state") as refreshed, \
                mock.patch.object(mini_player, "_forget_state") as forgotten:
            player._apply((json.dumps(second), "current"))

        self.assertEqual(player.pip_text(player.elapsed), "0:00")
        # La barra también arranca desde el principio, no donde iba la anterior.
        thumb = player.pip_canvas.coords(player.pip_canvas.find_withtag("pip-thumb")[0])
        self.assertLessEqual(thumb[0], player._pip_bar_rect[0] + player.px(4))
        self.assertTrue(forgotten.called, "hay que pedir el estado de la canción nueva")
        self.assertTrue(refreshed.called)

    def test_the_bar_starts_over_when_the_track_reaches_the_end(self):
        player = self._player()
        state = {"title": "Magnetic", "artist": "ILLIT", "playing": True,
                 "position": 159.6, "duration": 160.0, "id": "uno"}
        player._apply((json.dumps(state), "current"))

        self.assertEqual(player._bar_value(), 0.0)
        # Si se pausa en el último instante, la barra vuelve a mostrar el final.
        player._apply((json.dumps({**state, "playing": False, "paused": True}), "current"))
        self.assertAlmostEqual(player._bar_value(), 0.9975, places=3)

    def test_the_bar_clears_while_autoplay_loads_the_next_track(self):
        player = self._player()
        first = {"title": "Magnetic", "artist": "ILLIT", "playing": True,
                 "position": 159.9, "duration": 160.0, "id": "uno"}
        player._apply((json.dumps(first), "current"))

        # El vídeo terminó y el navegador todavía no ha cambiado de pista.
        ended = {**first, "position": 160.0, "playing": False, "paused": False}
        player._apply((json.dumps(ended), "current"))
        self.assertTrue(player._awaiting_next)
        self.assertEqual(player._bar_value(), 0.0)

        # La pista siguiente empieza antes de que cambie el identificador.
        started = {**first, "position": 0.4, "duration": 200.0}
        player._apply((json.dumps(started), "current"))
        self.assertFalse(player._awaiting_next)
        self.assertAlmostEqual(player._bar_value(), 0.002, places=3)

    def test_autoplay_with_the_players_own_times_starts_the_bar_over(self):
        player = self._player()
        first = {"title": "Thriller", "artist": "Michael Jackson", "playing": True,
                 "position": 598.76, "duration": 599.0, "id": "thriller1"}
        second = {"title": "I Will Survive", "artist": "Gloria Gaynor", "playing": True,
                  "position": 0.27, "duration": 194.0, "id": "survive01"}
        player._apply((json.dumps(first), "current"))
        player._apply((json.dumps(first), "current"))

        with mock.patch.object(player, "_refresh_state"), \
                mock.patch.object(mini_player, "_forget_state"):
            player._apply((json.dumps(second), "current"))
            player._apply((json.dumps({**second, "position": 1.0}), "current"))

        self.assertAlmostEqual(player._bar_value(), 1.0 / 194.0, places=4)
        left, _right = player._strip_bar_span()
        _x1, _y1, end, _y2 = player.strip_canvas.coords(player.strip_bar)
        self.assertLess(end, left + 5)

    def test_a_position_rewind_resets_the_bar_even_without_a_new_id(self):
        player = self._player()
        first = {"title": "Magnetic", "artist": "ILLIT", "playing": True,
                 "position": 155.0, "duration": 160.0, "id": "uno"}
        player._apply((json.dumps(first), "current"))
        player._apply((json.dumps(first), "current"))

        with mock.patch.object(player, "_refresh_state"), \
                mock.patch.object(mini_player, "_forget_state"):
            player._apply((json.dumps({**first, "position": 0.0}), "current"))

        self.assertEqual(player._bar_value(), 0.0)
        self.assertGreater(player._fresh_until, time.monotonic())

    def test_a_new_song_keeps_the_bar_at_zero_when_the_backdrop_repaints(self):
        player = self._player()
        first = {"title": "Magnetic", "artist": "ILLIT", "playing": True,
                 "position": 135.0, "duration": 160.0, "id": "uno"}
        second = {"title": "Nocturne", "artist": "Laufey", "playing": True,
                  # El navegador aún devuelve la posición de la canción anterior.
                  "position": 135.0, "duration": 160.0, "id": "dos"}
        player._apply((json.dumps(first), "current"))
        player._apply((json.dumps(first), "current"))

        with mock.patch.object(player, "_refresh_state"), \
                mock.patch.object(mini_player, "_forget_state"):
            player._apply((json.dumps(second), "current"))

        # Al cargar la portada nueva el fondo se reconstruye y repinta la barra
        # desde el estado: no debe recuperar la posición de la canción anterior.
        player._fingerprint = None
        player._rebuild_backdrop()

        self.assertEqual(player._bar_value(), 0.0)
        left, _right = player._strip_bar_span()
        _x1, _y1, end, _y2 = player.strip_canvas.coords(player.strip_bar)
        self.assertEqual(end, left)
        thumb = player.pip_canvas.coords(player.pip_canvas.find_withtag("pip-thumb")[0])
        self.assertLessEqual(thumb[0], player._pip_bar_rect[0] + player.px(4))

        # El siguiente sondeo todavía puede traer la posición vieja: la barra
        # sigue a cero hasta que el navegador informe de una posición nueva.
        player._apply((json.dumps(second), "current"))
        self.assertEqual(player._bar_value(), 0.0)

        reset = {**second, "position": 0.5, "duration": 200.0}
        player._apply((json.dumps(reset), "current"))
        self.assertAlmostEqual(player._bar_value(), 0.5 / 200.0)

    def test_the_strip_backdrop_crossfades_between_songs(self):
        player = self._player()
        player._build_strip_scene([(220, 20, 20), (20, 20, 20)], "onda")
        player._strip_old = None
        player._build_strip_scene([(20, 20, 220), (20, 20, 20)], "onda")
        self.assertIsNotNone(player._strip_old)

        player._fade_at = time.monotonic() - mini_player.TRANSITION_S / 2
        middle = player._strip_frame(0.0)
        player._fade_at = time.monotonic() - mini_player.TRANSITION_S * 2
        final = player._strip_frame(0.0)

        def mean(image, channel):
            return image.resize((1, 1), Image.Resampling.BOX).getpixel((0, 0))[channel]

        # A mitad del fundido hay de los dos colores: no es un salto seco.
        self.assertGreater(mean(middle, 0), mean(final, 0) + 15)
        self.assertLess(mean(middle, 2), mean(final, 2) - 15)
        player._stop_frames()

    def test_a_static_backdrop_also_fades_between_songs(self):
        player = self._player()
        player._pattern = "fijo"
        player._strip_shown = True
        player._build_strip_scene([(220, 20, 20), (20, 20, 20)], "fijo")
        player._strip_old = None
        player._build_strip_scene([(20, 20, 220), (20, 20, 20)], "fijo")
        player._fade_at = time.monotonic() - mini_player.TRANSITION_S / 2

        player._fade_step()

        # El lienzo se repinta con el fundido a medias y no se queda el de antes.
        self.assertIsNotNone(player._bg_photo)
        self.assertIsNotNone(player._strip_old)

    def test_the_card_backdrop_crossfades_between_songs(self):
        player = self._player()
        player._build_pip_scene([(220, 30, 40), (20, 20, 20)], "onda")
        player._pip_old = None
        player._build_pip_scene([(20, 30, 220), (20, 20, 20)], "onda")
        self.assertIsNotNone(player._pip_old)

        player._pip_fade_at = time.monotonic() - mini_player.TRANSITION_S / 2
        middle = player._pip_frame_image(0.0).convert("RGB")
        player._pip_fade_at = time.monotonic() - mini_player.TRANSITION_S * 2
        final = player._pip_frame_image(0.0).convert("RGB")

        def mean(image, channel):
            return image.resize((1, 1), Image.Resampling.BOX).getpixel((0, 0))[channel]

        self.assertGreater(mean(middle, 0), mean(final, 0) + 20)
        self.assertLess(mean(middle, 2), mean(final, 2) - 20)

    def test_the_cover_crossfades_between_songs(self):
        player = self._player()
        red = Image.new("RGB", (20, 20), (200, 10, 10))
        blue = Image.new("RGB", (20, 20), (10, 10, 200))
        player._cover_url = "uno"
        player._set_cover(red, red, "uno", red)
        player._cover_url = "dos"
        player._set_cover(blue, blue, "dos", blue)
        self.assertIsNotNone(player._cover_old)

        blended = []
        with mock.patch.object(mini_player, "mix_image",
                               side_effect=lambda a, b, amount: blended.append(amount) or b):
            player._cover_at = time.monotonic() - mini_player.TRANSITION_S / 2
            player._paint_cover_fade()

        # Funde la portada pequeña y la grande, no las cambia de golpe.
        self.assertEqual(len(blended), 2)
        self.assertTrue(0.2 < blended[0] < 0.8, blended)

        player._cover_at = time.monotonic() - mini_player.TRANSITION_S * 2
        player._paint_cover_fade()
        self.assertIsNone(player._cover_old)

    def test_rounded_bar_clips_its_corners(self):
        player = self._player()
        frame = Image.new("RGB", (player._strip_width, player._bar_height), (40, 70, 90))

        player._apply_rounded(True)
        card = player._round_strip_frame(frame)

        # Sin degradados a los lados y con las esquinas en el color clave.
        self.assertEqual(player._wing_extent(), (0, 0))
        self.assertEqual(card.getpixel((0, 0)), mini_player.STRIP_KEY_RGB)
        self.assertEqual(card.getpixel((card.width - 1, card.height - 1)),
                         mini_player.STRIP_KEY_RGB)
        self.assertNotEqual(card.getpixel((card.width // 2, card.height // 2)),
                            mini_player.STRIP_KEY_RGB)
        self.assertEqual(str(player.strip.attributes("-transparentcolor")),
                         mini_player.STRIP_KEY)

        player._apply_rounded(False)
        self.assertEqual(player._wing_extent()[0], player._feather_px)
        self.assertEqual(str(player.strip.attributes("-transparentcolor")), "")

    def test_the_bar_x_position_comes_from_the_setting(self):
        player = self._player()

        def refresh():
            with mock.patch.object(mini_player, "foreground_is_fullscreen",
                                   return_value=False), \
                    mock.patch.object(mini_player.MiniPlayer, "_raise_window"):
                player._update_visibility()

        app_settings.save_settings({"mini_player_x": 300})
        refresh()
        self.assertEqual(player._strip_x, player._area[0] + 300)
        self.assertEqual(int(player.strip.geometry().split("+")[1]), player._strip_x)

        # Pegada al borde derecho del monitor, nunca fuera.
        app_settings.save_settings({"mini_player_x": 3900})
        refresh()
        self.assertEqual(player._strip_x,
                         max(player._area[0], player._area[2] - player._strip_width))

        # Automática: deja sitio al degradado.
        app_settings.save_settings({"mini_player_x": -1})
        refresh()
        self.assertEqual(player._strip_x - player._area[0],
                         max(player.px(12), player._feather_px))

        # Con esquinas redondeadas no hay degradado: se queda a 12 px del borde.
        player._rounded = True
        player._place_strip()
        self.assertEqual(player._strip_x - player._area[0], player.px(12))

    def _pip_event(self, player, x, y, root_x=None, root_y=None):
        left, top = player._pip_position()
        return type("Event", (), {
            "x": x, "y": y,
            "x_root": left + x if root_x is None else root_x,
            "y_root": top + y if root_y is None else root_y,
            "widget": player.pip_canvas,
        })()

    def test_dragging_the_edge_resizes_the_card(self):
        player = self._player()
        player._pip_enabled = True
        player.show_pip()
        player.root.update()
        width, height = player._pip_size()
        left, top = player._pip_position()

        player._pip_press(self._pip_event(player, width - 3, height // 2))
        self.assertIsNotNone(player._resize_edges, "el filo debe agarrarse para cambiar el tamaño")
        for step in range(1, 9):
            player._pip_motion(self._pip_event(player, width - 3 + step * 12,
                                               height // 2,
                                               root_x=left + width - 3 + step * 12,
                                               root_y=top + height // 2))
        player._pip_release(self._pip_event(player, width - 3, height // 2))

        self.assertGreater(player._pip_scale, 1.1)
        self.assertGreater(player._pip_size()[0], width)
        # El lado que no se toca no se mueve.
        self.assertEqual(player._pip_position()[0], left)
        self.assertEqual(app_settings.mini_player_pip_scale(),
                         int(round(player._pip_scale * 100)))

    def test_dragging_the_left_edge_keeps_the_right_side_still(self):
        player = self._player()
        player._pip_enabled = True
        player.show_pip()
        width, height = player._pip_size()
        # Lejos del borde de la pantalla: si no, el ajuste la frenaría.
        player._apply_pip_scale(100, position=(player._area[0] + 400, 240))
        player.root.update()
        left, top = player._pip_position()
        right = left + width

        player._pip_press(self._pip_event(player, 2, height // 2))
        for step in range(1, 6):
            player._pip_motion(self._pip_event(player, 2 - step * 6, height // 2,
                                               root_x=left + 2 - step * 6,
                                               root_y=top + height // 2))
        player._pip_release(self._pip_event(player, 2, height // 2))

        new_left, _new_top = player._pip_position()
        self.assertLess(new_left, left)
        self.assertLessEqual(abs(new_left + player._pip_size()[0] - right), 2)

    def test_the_close_button_is_not_a_resize_edge(self):
        player = self._player()
        player._pip_enabled = True
        player.show_pip()
        player.root.update()
        width, height = player._pip_size()

        with mock.patch.object(player.pip_canvas, "find_withtag",
                               return_value=(player.pip_close,)):
            edges = player._pip_edge_at(self._pip_event(player, width - 4, 6))

        self.assertIsNone(edges, "en la ✕ manda el botón de cerrar")

    def test_the_middle_of_the_card_is_not_a_resize_edge(self):
        player = self._player()
        player._pip_enabled = True
        player.show_pip()
        player.root.update()
        width, height = player._pip_size()

        self.assertIsNone(player._pip_edge_at(self._pip_event(player, width // 2,
                                                              height // 2)))
        player._pip_hover(self._pip_event(player, width - 3, height // 2))
        self.assertEqual(str(player.pip_canvas.cget("cursor")), "size_we")
        player._pip_hover(self._pip_event(player, width // 2, height // 2))
        self.assertEqual(str(player.pip_canvas.cget("cursor")), "")
        self.assertEqual(player._resize_cursor((False, True, False, False)), "size_we")
        self.assertEqual(player._resize_cursor((True, False, True, False)), "size_nwse")
        self.assertEqual(player._resize_cursor((False, True, True, False)), "size_nesw")
        self.assertEqual(player._resize_cursor((False, False, False, True)), "size_ns")

    def test_the_progress_line_stays_inside_the_rounded_bar(self):
        player = self._player()
        player._rounded = True
        player._layout_strip()
        left, right = player._strip_bar_span()

        self.assertEqual(left, player._strip_radius())
        self.assertEqual(right, player._strip_width - player._strip_radius())
        player._paint_strip_bar(0.5)
        track = player.strip_canvas.coords(player.strip_bar_track)
        self.assertEqual((track[0], track[2]), (left, right))
        fill = player.strip_canvas.coords(player.strip_bar)
        self.assertAlmostEqual(fill[2], left + (right - left) * 0.5, places=1)

        # Sin esquinas redondeadas la línea vuelve a ir de lado a lado.
        player._rounded = False
        self.assertEqual(player._strip_bar_span(), (0, player._strip_width))

    def test_progress_line_stays_visible_with_near_black_art(self):
        player = self._player()
        player._palette = [(8, 8, 8), (20, 20, 20), (40, 40, 40)]

        track, progress = player._bar_colours()
        channels = lambda value: [int(value[index:index + 2], 16) for index in (1, 3, 5)]
        self.assertGreater(sum(channels(progress)), sum(channels(track)) + 250)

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
            thumbs = player.pip_canvas.find_withtag("pip-thumb")
            self.assertEqual(len(thumbs), 1, fraction)

        player._paint_strip_bar(0.0)
        self.assertTrue(player.strip_canvas.itemcget(player.strip_bar_track, "fill"))

    def test_pip_draws_its_backdrop_on_the_fly(self):
        player = self._player()
        app_settings.save_settings({"mini_player_pattern": "particulas"})
        player._pattern = "particulas"
        with Image.open(BytesIO(_cover_bytes())) as cover:
            player._cover_image = cover.convert("RGB").copy()

        player._rebuild_backdrop()

        first = player._pip_frame_image(0.0)
        later = player._pip_frame_image(0.35)
        self.assertIsNotNone(player._pip_scene)
        self.assertEqual(first.size, (player._pip_px(mini_player.PIP_WIDTH),
                                      player._pip_px(mini_player.PIP_HEIGHT)))
        self.assertNotEqual(first.tobytes(), later.tobytes())
        self.assertEqual(player.pip_canvas.type(player._pip_bg), "image")

        # Los patrones que no son escena (degradados) también se dibujan al vuelo.
        player._build_pip_scene(player._palette, "onda")
        self.assertIsNone(player._pip_scene)
        self.assertEqual(player._pip_frame_image(0.2).size, first.size)

    def test_pip_size_follows_its_setting(self):
        player = self._player()
        app_settings.save_settings({"mini_player_pip_scale": 130})

        with mock.patch.object(mini_player, "foreground_is_fullscreen", return_value=False), \
                mock.patch.object(mini_player.MiniPlayer, "_raise_window"):
            player._update_visibility()

        self.assertAlmostEqual(player._pip_scale, 1.3, places=2)
        self.assertEqual(player._pip_size(), (player._pip_px(mini_player.PIP_WIDTH),
                                              player._pip_px(mini_player.PIP_HEIGHT)))
        self.assertGreater(player._pip_size()[0], player.px(mini_player.PIP_WIDTH))

    def test_showing_the_pip_keeps_it_off_the_taskbar(self):
        player = self._player()
        width, height = player._pip_size()
        player.pip.geometry(f"{width}x{height}+{player._area[0] + 20}"
                            f"+{player._area[3] - 5}")
        player.root.update()

        player.show_pip()
        player.root.update()

        self.assertLessEqual(player.pip.winfo_y() + height, player._area[3])

    def test_growing_the_card_keeps_it_out_of_the_taskbar(self):
        player = self._player()
        player._pip_enabled = True
        width, height = player._pip_size()
        player.pip.geometry(f"{width}x{height}+{player._area[0] + 20}"
                            f"+{player._area[3] - height}")
        player.root.update()
        player.show_pip()
        player.root.update()

        player._apply_pip_scale(150)
        player.root.update()

        big_width, big_height = player._pip_size()
        self.assertGreater(big_height, height)
        self.assertEqual(player.pip.winfo_x(), player._area[0] + 20)
        self.assertLessEqual(player.pip.winfo_y() + big_height, player._area[3])
        self.assertLessEqual(player.pip.winfo_x() + big_width, player._area[2])

    def test_pip_texts_are_trimmed_instead_of_cut(self):
        player = self._player()
        state = {"title": "Earth Song", "playing": True,
                 "artist": "Michael Jackson • HIStory: PAST, PRESENT AND FUTURE, BOOK I",
                 "duration": 160.0, "position": 10.0, "art": ""}

        player._apply((json.dumps(state), "current"))

        text = player.pip_text(player.artist)
        self.assertTrue(text.endswith("…"), text)
        self.assertLessEqual(player._pip_artist_font.measure(text), player._pip_text_width)

    def test_pip_shows_a_note_while_there_is_no_cover(self):
        player = self._player()

        self.assertNotEqual(player.pip_canvas.itemcget(player._pip_cover_card, "state"),
                            "hidden")
        self.assertNotEqual(player.pip_canvas.itemcget(player._pip_cover_note, "state"),
                            "hidden")

    def test_cover_is_cleared_when_nothing_is_playing(self):
        player = self._player()
        with Image.open(BytesIO(_cover_bytes())) as cover:
            image = cover.convert("RGB")
            small = image.resize((36, 36), Image.Resampling.LANCZOS)
            large = image.resize((58, 58), Image.Resampling.LANCZOS)
        player._cover_url = "probe"
        player._set_cover(small, large, "probe", image)
        self.assertEqual(player.pip_canvas.itemcget(player._pip_cover_card, "state"), "hidden")

        player._apply((json.dumps({"title": "", "art": ""}), "current"))

        self.assertEqual(player._cover_url, "")
        self.assertNotEqual(player.pip_canvas.itemcget(player._pip_cover_card, "state"),
                            "hidden")

    def test_the_whole_pip_card_moves_with_the_pointer(self):
        player = self._player()
        player.show_pip()
        player.root.update()

        self.assertTrue(player.pip_canvas.bind("<ButtonPress-1>"))
        self.assertTrue(player.pip_canvas.bind("<B1-Motion>"))
        start = (player.pip.winfo_x(), player.pip.winfo_y())
        press = type("E", (), {"x": 200, "y": 150, "x_root": start[0] + 200,
                               "y_root": start[1] + 150})()
        move = type("E", (), {"x": 240, "y": 180, "x_root": start[0] + 240,
                              "y_root": start[1] + 180})()
        player._pip_press(press)
        self.assertFalse(player._seeking_bar)
        player._pip_motion(move)
        player.root.update()

        self.assertEqual((player.pip.winfo_x(), player.pip.winfo_y()),
                         (start[0] + 40, start[1] + 30))
        player._pip_release(move)
        self.assertIsNone(player._drag_from)

    def test_context_menu_is_not_left_under_the_bar(self):
        player = self._player()
        seen = {}

        def popup(*_args):
            seen["open"] = player._menu_open
            seen["topmost"] = bool(int(player.strip.attributes("-topmost")))
            seen["covered"] = player._covered()

        with mock.patch.object(mini_player.tk.Menu, "tk_popup", popup), \
                mock.patch.object(mini_player.tk.Menu, "grab_release"), \
                mock.patch.object(mini_player.tk.Menu, "destroy"), \
                mock.patch("win32gui.SetWindowPos"):
            player._show_pattern_menu(type("E", (), {"x_root": 100, "y_root": 1000})())

        # Mientras la lista está abierta la barra deja de ir por delante y no
        # se vuelve a subir aunque el menú la cubra.
        self.assertTrue(seen["open"])
        self.assertFalse(seen["topmost"])
        self.assertFalse(seen["covered"])
        self.assertFalse(player._menu_open)
        self.assertTrue(bool(int(player.strip.attributes("-topmost"))))

    def test_pip_has_rounded_corners_and_a_thin_border(self):
        player = self._player()

        card = player._round_pip_frame(player._pip_frame_image(0.0))

        self.assertEqual(card.size, (player._pip_px(mini_player.PIP_WIDTH),
                                     player._pip_px(mini_player.PIP_HEIGHT)))
        # Las esquinas llevan el color clave (se recortan) y el canto no es el
        # del fondo: la tarjeta acaba en curva, no en un corte recto.
        self.assertEqual(card.getpixel((0, 0)), mini_player.PIP_KEY_RGB)
        self.assertNotEqual(card.getpixel((card.width // 2, card.height // 2)),
                            mini_player.PIP_KEY_RGB)
        self.assertNotEqual(card.getpixel((card.width // 2, 0)),
                            card.getpixel((card.width // 2, 8)))

    def test_icon_colours_follow_the_cover(self):
        player = self._player()
        with Image.open(BytesIO(_cover_bytes())) as cover:
            player._cover_image = cover.convert("RGB").copy()

        player._rebuild_backdrop()
        player._set_enabled(True)

        self.assertIsNotNone(player._icon_accent)
        self.assertEqual(player.strip_canvas.itemcget(player.strip_prev, "fill"),
                         player._icon_accent)
        self.assertEqual(player.pip_canvas.itemcget(player.play, "fill"),
                         player._icon_accent)

    def test_text_speed_and_size_come_from_the_settings(self):
        player = self._player()
        app_settings.save_settings({"mini_player_text_speed": 50,
                                    "mini_player_text_scale": 150})

        with mock.patch.object(mini_player, "foreground_is_fullscreen", return_value=False), \
                mock.patch.object(mini_player.MiniPlayer, "_raise_window"):
            player._update_visibility()

        self.assertEqual(player._marquee_ms, mini_player.MARQUEE_MS * 2)
        self.assertEqual(int(player._title_font.cget("size")),
                         -player._text_px(mini_player.STRIP_TITLE_SIZE))
        self.assertEqual(int(player._artist_font.cget("size")),
                         -player._text_px(mini_player.STRIP_ARTIST_SIZE))
        self.assertGreater(int(player._artist_font.cget("size")),
                           int(player._title_font.cget("size")))
        self.assertGreater(player._text_px(9), player.s(9))

    def test_the_title_is_bigger_than_the_artist(self):
        player = self._player()

        self.assertGreater(abs(int(player._title_font.cget("size"))),
                           abs(int(player._artist_font.cget("size"))))
        self.assertGreater(player._pip_title_font.cget("size"),
                           player._pip_artist_font.cget("size"))

    def test_seek_bar_sends_an_absolute_position(self):
        player = self._player()
        player._state = {"duration": 200.0}
        player._send = mock.Mock()
        left, top, right, bottom = player._pip_bar_rect
        event = type("Event", (), {"x": left + (right - left) // 2,
                                   "y": (top + bottom) // 2})()

        player._pip_press(event)
        player._pip_release(event)

        player._send.assert_called_once()
        self.assertEqual(player._send.call_args[0][0], "seek")
        self.assertGreater(player._send.call_args[0][1], 0)

    def test_strip_hides_while_another_app_is_fullscreen(self):
        player = self._player()
        # Sin la superposición activada: es la opción que el usuario puede
        # desmarcar; por defecto la barra sí se superpone.
        app_settings.save_settings({"mini_player_over_fullscreen": False})
        with mock.patch.object(mini_player, "foreground_is_fullscreen", return_value=True):
            player._update_visibility()
            self.assertFalse(player._strip_shown)
            root_state = player.strip.state()
        self.assertEqual(root_state, "withdrawn")
        with mock.patch.object(mini_player, "foreground_is_fullscreen", return_value=False):
            player._update_visibility()
        self.assertTrue(player._strip_shown)

    def test_the_over_fullscreen_setting_keeps_the_strip_visible(self):
        player = self._player()
        app_settings.save_settings({"mini_player_over_fullscreen": True})

        with mock.patch.object(mini_player, "foreground_is_fullscreen", return_value=True), \
                mock.patch.object(mini_player.MiniPlayer, "_covered", return_value=False):
            player._update_visibility()

        self.assertTrue(player._strip_shown)
        self.assertEqual(player.strip.state(), "normal")

    def test_the_over_fullscreen_mode_reasserts_the_strip_above_the_game(self):
        player = self._player()
        app_settings.save_settings({"mini_player_over_fullscreen": True})

        with mock.patch.object(mini_player, "foreground_is_fullscreen", return_value=True), \
                mock.patch.object(mini_player.MiniPlayer, "_covered", return_value=False):
            player._update_visibility()

        self.assertTrue(player._over_fullscreen_active)
        with mock.patch.object(mini_player.MiniPlayer, "_raise_window") as raised, \
                mock.patch.object(player, "_raise_all") as full:
            player._topmost_tick()

        self.assertTrue(raised.called, "la barra debe reafirmarse sobre el juego")
        self.assertFalse(full.called)

    def test_over_fullscreen_makes_the_bar_transparent_to_the_mouse(self):
        player = self._player()
        app_settings.save_settings({"mini_player_over_fullscreen": True})

        with mock.patch.object(mini_player, "foreground_is_fullscreen", return_value=True), \
                mock.patch.object(mini_player.MiniPlayer, "_covered", return_value=False), \
                mock.patch.object(player, "_apply_mouse_passthrough") as passthrough:
            player._update_visibility()

        passthrough.assert_called_once_with(True)

    def test_fullscreen_hides_the_unusable_controls_and_narrows_the_bar(self):
        player = self._player()
        full_width = player._strip_width
        app_settings.save_settings({"mini_player_over_fullscreen": True})

        with mock.patch.object(mini_player, "foreground_is_fullscreen", return_value=True), \
                mock.patch.object(mini_player.MiniPlayer, "_covered", return_value=False):
            player._update_visibility()

        self.assertTrue(player._compact_fullscreen)
        self.assertLess(player._strip_width, full_width)
        self.assertEqual(player.strip_canvas.itemcget(player.strip_play, "state"), "hidden")

        with mock.patch.object(mini_player, "foreground_is_fullscreen", return_value=False):
            player._update_visibility()

        self.assertFalse(player._compact_fullscreen)
        self.assertEqual(player._strip_width, full_width)
        self.assertNotEqual(player.strip_canvas.itemcget(player.strip_play, "state"), "hidden")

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

    def test_the_volume_icon_sits_level_with_the_row(self):
        player = self._player()
        row = player.s(24)

        # En Fluent todos los glifos son de la misma fuente: no hay que moverlo.
        player._set_icon_theme("fluent")
        self.assertEqual(player._volume_lift(player.s(player._icon_size)), 0)
        self.assertEqual(player.strip_canvas.coords(player.strip_volume)[1], row)

        # En el tema de símbolos Windows dibuja el altavoz con otra fuente y
        # sale unos píxeles alto: se baja para dejarlo a nivel de la fila.
        player._set_icon_theme("clasico")
        lift = player._volume_lift(player.s(player._icon_size))
        self.assertGreater(lift, 0)
        self.assertEqual(player.strip_canvas.coords(player.strip_volume)[1], row + lift)
        self.assertEqual(player.strip_canvas.coords(player.strip_play)[1], row)
        self.assertEqual(player.pip_canvas.coords(player.volume_button)[1],
                         player.px(134) + player._volume_lift(
                             player._pip_px(player._icon_size + 1)))

        # El altavoz de Cyberpunk es un emoji y ya viene centrado.
        player._set_icon_theme("cyber")
        self.assertEqual(player._volume_lift(player.s(player._icon_size)), 0)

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
        # El altavoz cambia con el nivel y se apaga al silenciar.
        self.assertEqual(mini_player.volume_glyph(0.0, "cyber"),
                         mini_player._GLYPH_SPEAKER_OFF)
        self.assertEqual(mini_player.volume_glyph(1.0, "cyber"), mini_player._VOLUME_SPEAKERS[2])
        self.assertNotEqual(mini_player.volume_glyph(0.1, "cyber"),
                            mini_player.volume_glyph(0.9, "cyber"))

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

    def _volume_event(self, player, widget, fraction):
        height = max(1, widget.winfo_height())
        top, bottom = player.px(8), height - player.px(4)
        span = max(1.0, float(bottom - top))
        return mock.Mock(widget=widget, y=round(bottom - fraction * span))

    def _wait_volume(self, player, timeout=2.0):
        limit = time.monotonic() + timeout
        while player._volume_sending and time.monotonic() < limit:
            time.sleep(0.01)

    def test_volume_follows_the_slider_while_dragging(self):
        player = self._player()
        player._pip_enabled = True
        player.toggle_volume_panel()
        player.root.update()
        sent = []

        def answer(action, song=None, value=None):
            sent.append((action, value))
            return f"Volumen de YouTube Music al {value}%.", "verified"

        with mock.patch("core.zero_browser.zero_browser.request", side_effect=answer):
            player._volume_press(self._volume_event(player, player.volume_panel, 0.2))
            player._volume_move(self._volume_event(player, player.volume_panel, 0.8))
            self._wait_volume(player)
            player._volume_release(self._volume_event(player, player.volume_panel, 0.6))
            self._wait_volume(player)

        # Antes solo se mandaba al soltar: el sonido no seguía al dedo.
        values = [value for action, value in sent if action == "volume"]
        self.assertTrue(values, "el volumen debe mandarse sin soltar el deslizador")
        self.assertTrue(any(abs(value - 20) <= 2 for value in values), values)
        self.assertTrue(any(abs(value - 80) <= 2 for value in values), values)
        self.assertAlmostEqual(sent[-1][1], 60, delta=2)

    def test_the_poll_does_not_snap_the_slider_back(self):
        player = self._player()
        player._volume = 0.8

        with mock.patch("core.zero_browser.zero_browser.request",
                        return_value=("Volumen de YouTube Music al 80%.", "verified")):
            player._queue_volume(80)
            self._wait_volume(player)
            player._apply((json.dumps({"title": "Magnetic", "volume": 12}), "current"))

        # La lectura del navegador llega con retraso: no puede devolver el pomo.
        self.assertAlmostEqual(player._volume, 0.8, places=2)

    def test_the_card_slider_stays_open_while_dragging(self):
        player = self._player()
        player.toggle_volume_panel()

        player._volume_dragging = True
        player._hide_volume_when_idle()
        self.assertTrue(player._volume_open)

        player._volume_dragging = False
        player._hide_volume_when_idle()
        self.assertFalse(player._volume_open)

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
        # El carácter que entra por la derecha va en la segunda copia.
        self.assertTrue(player.strip_canvas.itemcget(player.strip_title_next, "text"))
        visible = player.strip_text(player.strip_title)
        self.assertLessEqual(player._title_font.measure(visible), player._text_max)
        self.assertNotEqual(visible, long_title)

        player._marquee_last -= 0.2
        player._marquee_tick()
        player._stop_marquee()
        self.assertTrue(state["index"] > 0 or state["offset"] > 0)
        slid = player.strip_text(player.strip_title)
        self.assertLess(player.strip_canvas.coords(player.strip_title)[0], player._text_x)
        self.assertLessEqual(player._title_font.measure(slid), player._text_max)

    def test_the_carousel_moves_in_pixels_between_characters(self):
        player = self._player()
        long_title = ("NieR Replicant Song of the Ancients / Fate Headphone Mix "
                      "(Orchestral Arrangement Deluxe Edition)")
        player._apply_text(long_title, "Nuadacube")
        state = player._marquees["title"]
        index = state["index"]

        player._marquee_last -= 0.03
        player._marquee_tick()
        player._stop_marquee()

        self.assertEqual(state["index"], index)
        self.assertGreater(state["offset"], 0.0)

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
        player._pattern = "onda"
        with Image.open(BytesIO(_cover_bytes())) as cover:
            player._cover_image = cover.convert("RGB").copy()

        player._rebuild_backdrop()

        expected = (player._strip_width, player._bar_height)
        first = player._strip_frame(0.0)
        second = player._strip_frame(0.4)
        self.assertEqual(first.size, expected)
        self.assertNotEqual(first.tobytes(), second.tobytes(), "el fondo debe moverse")
        self.assertEqual((player._bg_photo.width(), player._bg_photo.height()), expected)

    def test_static_pattern_does_not_schedule_animation_frames(self):
        player = self._player()
        player._pattern = "fijo"
        with Image.open(BytesIO(_cover_bytes())) as cover:
            player._cover_image = cover.convert("RGB").copy()

        player._rebuild_backdrop()

        self.assertIsNone(player._frame_job)
        self.assertEqual((player._bg_photo.width(), player._bg_photo.height()),
                         (player._strip_width, player._bar_height))

    def test_fps_limit_never_exceeds_the_screen(self):
        player = self._player()

        with mock.patch.object(mini_player.ui_layout, "on_battery", return_value=False):
            player._fps_setting = 30
            self.assertEqual(player._target_fps(), 30)
            player._fps_setting = 0
            self.assertEqual(player._target_fps(),
                             min(album_backdrop.refresh_rate(), 60))

    def test_low_speed_caps_the_backdrop_at_60_fps(self):
        player = self._player()
        player._speed = 0.1

        with mock.patch.object(mini_player.album_backdrop, "refresh_rate", return_value=144), \
                mock.patch.object(mini_player.ui_layout, "on_battery", return_value=False):
            self.assertEqual(player._target_fps(), 60)

        player._speed = 0.5
        with mock.patch.object(mini_player.album_backdrop, "refresh_rate", return_value=144), \
                mock.patch.object(mini_player.ui_layout, "on_battery", return_value=False):
            self.assertEqual(player._target_fps(), 144)

    def test_battery_falls_back_to_30_fps(self):
        player = self._player()

        with mock.patch.object(mini_player.ui_layout, "on_battery", return_value=True):
            player._fps_setting = 0
            self.assertEqual(player._target_fps(), 30)

    def test_placing_the_strip_reads_its_monitor_refresh_rate(self):
        player = self._player()
        player._fps = 60
        player._speed = 0.5

        with mock.patch.object(mini_player, "window_handle", return_value=123), \
                mock.patch.object(mini_player.album_backdrop, "refresh_rate",
                                  return_value=144) as rate:
            player._place_strip()

        rate.assert_called_once_with(123)
        self.assertEqual(player._fps, 144)

    def test_shell_windows_are_not_treated_as_fullscreen(self):
        with mock.patch.object(mini_player, "_process_name", return_value="explorer.exe"), \
                mock.patch.object(mini_player, "_shell_fullscreen", return_value=3):
            self.assertFalse(mini_player.foreground_is_fullscreen())

    def test_exclusive_fullscreen_games_shrink_the_strip(self):
        # D3DProxyWindow no cubre el monitor, así que la geometría no basta:
        # Windows informa del juego D3D en exclusiva con el estado 3.
        with mock.patch.object(mini_player, "_process_name", return_value="re6.exe"), \
                mock.patch.object(mini_player, "_shell_fullscreen", return_value=3), \
                mock.patch("win32gui.IsWindowVisible", return_value=True), \
                mock.patch("win32gui.IsIconic", return_value=False), \
                mock.patch("win32gui.GetClassName", return_value="RE6"), \
                mock.patch("win32gui.GetWindowLong", return_value=0), \
                mock.patch("ctypes.windll.user32.GetForegroundWindow", return_value=4242):
            self.assertTrue(mini_player.foreground_is_fullscreen())

    def test_a_presentation_state_alone_does_not_count_as_fullscreen(self):
        with mock.patch.object(mini_player, "_process_name", return_value="app.exe"), \
                mock.patch.object(mini_player, "_shell_fullscreen", return_value=4), \
                mock.patch("win32gui.IsWindowVisible", return_value=True), \
                mock.patch("win32gui.IsIconic", return_value=False), \
                mock.patch("win32gui.GetClassName", return_value="Window"), \
                mock.patch("win32gui.GetWindowLong", return_value=0), \
                mock.patch("ctypes.windll.dwmapi.DwmGetWindowAttribute", return_value=1), \
                mock.patch("ctypes.windll.user32.GetForegroundWindow", return_value=4243):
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

    def test_every_speed_advances_the_phase_at_the_same_cadence(self):
        player = self._player()
        player._fps = 100
        player._reactive = False

        for speed in (0.2, 0.5, 1.0, 2.0, 3.0):
            player._speed = speed
            # Un turno por refresco, sea cual sea la velocidad: lo que cambia es
            # cuánto avanza la fase en ese turno.
            self.assertEqual(player._frame_interval(), 10)
            self.assertGreater(player._advance_speed(), 0)

    def test_sound_keeps_the_cadence_and_only_changes_the_pace(self):
        player = self._player()
        player._fps = 100
        player._reactive = True
        player._speed = 0.5
        player._state = {"title": "Magnetic", "playing": True}
        cadence = player._frame_interval()
        previous = 0.0
        cadence = player._frame_interval()

        for level in (0.0, 0.15, 0.4, 1.0):
            player._level.value = level
            # El ritmo no cambia con el sonido (eso era lo que daba tirones);
            # lo que cambia es cuánto avanza el fondo en cada turno.
            self.assertEqual(player._frame_interval(), cadence)
            pace = player._advance_speed()
            self.assertGreaterEqual(pace, previous, msg=f"nivel {level}")
            previous = pace
        player._level.value = 0.0

    def test_idle_backdrop_is_as_fluid_as_playing(self):
        player = self._player()
        player._fps = 100
        player._reactive = False
        player._speed = 3.0

        self.assertEqual(player._state, {})
        intervalo, _avance = player._next_step()
        # Sin música no se congela ni baja de ~50 fps: se nota a tirones.
        self.assertGreaterEqual(1000 / intervalo, 50)

        player._state = {"title": "Magnetic", "playing": True}
        suave, avance = player._next_step()
        self.assertEqual(suave, player._frame_interval())
        self.assertAlmostEqual(avance, player._advance_speed())
        # Sin canción va más despacio (menos CPU) pero nunca más a tirones.
        self.assertGreaterEqual(intervalo, suave)

    def test_the_wings_are_repainted_only_when_the_edge_changes(self):
        player = self._player()
        frame = Image.new("RGB", (player._strip_width, player._bar_height), (40, 70, 90))

        player._paint_feathers()
        with mock.patch.object(mini_player.album_backdrop, "wings_bytes",
                               wraps=album_backdrop.wings_bytes) as spy:
            player._paint_strip_edge(frame)
            player._paint_strip_edge(frame)

        self.assertEqual(spy.call_count, 1, "el borde no cambió: no hay que repintarlo")

    def test_hidden_strip_does_not_start_the_frame_timer(self):
        player = self._player()
        player._fps = 100
        player._pattern = "onda"
        player._strip_shown = False

        player._start_frames()

        self.assertIsNone(player._frame_job)
        player._strip_shown = True
        player._start_frames()
        self.assertIsNotNone(player._frame_job)
        player._stop_frames()

    def test_the_card_animates_even_with_the_strip_hidden(self):
        player = self._player()
        player._fps = 100
        player._speed = 1.0
        player._reactive = False
        player._state = {"title": "Magnetic", "playing": True}
        player._pattern = "particulas"
        player._strip_shown = False
        painted = []

        with mock.patch.object(mini_player.MiniPlayer, "pip_visible", True), \
                mock.patch.object(player, "_paint_pip_frame",
                                  side_effect=lambda *args: painted.append(player._phase)):
            player._start_frames()
            self.assertIsNotNone(player._frame_job)
            player._animate(10)
            player._animate(10)
        player._stop_frames()

        # La tarjeta no se congela cuando la franja está oculta (pantalla completa).
        self.assertEqual(len(painted), 2)
        self.assertAlmostEqual(player._phase, 0.02, places=3)

    def test_the_cadence_is_one_turn_per_refresh(self):
        player = self._player()

        player._fps = 100
        self.assertEqual(player._frame_interval(), 10)
        player._fps = 60
        self.assertEqual(player._frame_interval(), 17)
        # La velocidad solo cambia el avance de la fase, no la cadencia.
        player._speed = 0.25
        self.assertEqual(player._frame_interval(), 17)

    def test_speed_changes_the_animation_pace(self):
        player = self._player()
        player._fps = 100
        player._speed = 1.0
        player._reactive = False
        player._strip_shown = True
        player._state = {"title": "Magnetic", "playing": True}

        player._animate(10)
        player._animate(10)
        player._stop_frames()

        self.assertAlmostEqual(player._phase, 0.02, places=3)

    def test_sound_reacts_even_at_the_slowest_speed(self):
        player = self._player()
        player._fps = 100
        player._speed = 0.01
        player._reactive = True
        player._level.value = 1.0
        player._gain = 1.0
        player._state = {"title": "Magnetic", "playing": True}

        self.assertGreater(player._advance_speed(), 0.02)

        player._speed = 0.2
        fast = player._advance_speed()
        self.assertGreater(fast, 0.2)
        player._speed = 0.01
        self.assertLess(player._advance_speed(), fast)
        player._level.value = 0.0

    def test_idle_backdrop_is_slower_and_ignores_external_audio(self):
        player = self._player()
        player._speed = 0.2
        player._reactive = True
        player._level.value = 1.0
        player._state = {}

        idle = player._advance_speed()
        self.assertAlmostEqual(idle, 0.1, places=3)

        player._state = {"title": "Magnetic", "playing": False, "paused": True}
        self.assertAlmostEqual(player._advance_speed(), 0.1, places=3)

        player._state = {"title": "Magnetic", "playing": True}
        playing = player._advance_speed()
        self.assertGreater(playing, idle)
        self.assertLessEqual(playing, 1.0)
        player._level.value = 0.0

    def test_music_makes_the_animation_move_faster(self):
        player = self._player()
        player._fps = 100
        player._speed = 0.2
        player._strip_shown = True
        player._state = {"title": "Magnetic", "playing": True}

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
        player._fingerprint = ("algo",)

        player._rebuild_backdrop()

        self.assertAlmostEqual(player._phase, 0.42, places=3)
        player._stop_frames()

    def test_long_titles_are_trimmed_to_the_strip_width(self):
        player = self._player()
        player._apply_text("T" * 200, "Artista")
        text = player.strip_text(player.strip_title)

        self.assertLess(len(text), 200)
        self.assertLessEqual(player._title_font.measure(text), player._text_max)
        # La ventana se corta y el resto entra por la segunda copia.
        self.assertTrue(player.strip_canvas.itemcget(player.strip_title_next, "text")
                        or text.endswith("…"))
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
        player._paint_feathers()

        self.assertIsNotNone(player._wings)
        wings = player._wings
        left, right = player._wing_extent()
        self.assertEqual(wings.width, left + player._strip_width + right)
        self.assertEqual(wings._point.x + left, player._strip_x)
        self.assertEqual(wings._point.y, player._screen_bottom - player._bar_height)

    def test_fade_never_leaves_the_monitor_of_the_bar(self):
        player = self._player()
        left, right = player._wing_extent()

        self.assertEqual(left, player._strip_x - player._area[0])
        self.assertGreaterEqual(player._strip_x - left, player._area[0])
        self.assertLessEqual(player._strip_x + player._strip_width + right, player._area[2])

        player._strip_x = player._area[0]
        self.assertEqual(player._wing_extent()[0], 0)
        player._strip_x = player._area[2] - player._strip_width
        self.assertEqual(player._wing_extent()[1], 0)

    def test_left_fade_has_room_so_it_never_looks_cut(self):
        player = self._player()

        left, _right = player._wing_extent()

        self.assertEqual(left, player._feather_px)
        self.assertGreaterEqual(player._strip_x - player._area[0], player._feather_px)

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
        player._paint_feathers()
        app_settings.save_settings({"mini_player_opacity": 40})

        with mock.patch.object(mini_player.album_backdrop, "wings_bytes",
                               wraps=album_backdrop.wings_bytes) as spy, \
                mock.patch.object(mini_player, "foreground_is_fullscreen", return_value=False):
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
