import unittest
from types import SimpleNamespace
from unittest import mock

from core.discord_routine import (
    _channel_position, _sidebar_position, join_discord_channel, join_discord_voice,
)
from core.discord_rpc import VoiceDestination
from core.fast_actions import match_fast_action
from core.voice_intent import DISCORD_CALL, DISCORD_QUESTION, discord_channel_answer
from core.wake_word import spoken_command


class DiscordScreenShareTests(unittest.TestCase):
    @staticmethod
    def _discord_control(kind, label="", *, aria_role=""):
        element = SimpleNamespace(control_type=kind, element=SimpleNamespace(CurrentAriaRole=aria_role))
        return mock.Mock(window_text=mock.Mock(return_value=label), element_info=element,
                         is_visible=mock.Mock(return_value=True), is_enabled=mock.Mock(return_value=True),
                         children=mock.Mock(return_value=[]))

    def _screen_picker(self):
        share = self._discord_control("Button")
        share.iface_toggle.CurrentToggleState = 0
        label = self._discord_control("Text", "Compartir pantalla", aria_role="description")
        label.parent.return_value.children.return_value = [share, label]

        tab = self._discord_control("TabItem", "Pantalla completa")
        dialog = self._discord_control("Window")
        tab.parent.return_value = dialog
        primary = self._discord_control("Button", "Pantalla 1")
        secondary = self._discord_control("Button", "Pantalla 2")
        dialog.descendants.return_value = [secondary, primary]

        window = self._discord_control("Window")
        window.descendants.side_effect = lambda *, control_type: {
            "Button": [share],
            "Text": [label],
            "TabItem": [tab] if share.iface_toggle.Toggle.called else [],
        }[control_type]
        return window, share, tab, primary, secondary

    def test_starts_only_screen_one_and_checks_new_accessibility_tree(self):
        from comtypes import COMError

        from core import discord_routine as routine

        window, share, tab, primary, secondary = self._screen_picker()
        live = self._discord_control("Window")
        live.descendants.return_value = [self._discord_control("Button", "Dejar de transmitir")]
        returning_to_call = COMError(-2147220991, "UIA element no longer available", None)
        current_window = mock.Mock(side_effect=[window, returning_to_call, live])
        with mock.patch.object(routine.autonomy, "stopped", return_value=False):
            _, status = routine._share_screen_in_window(
                current_window, 2, background=True, took_focus=lambda: False,
            )
        self.assertEqual(status, "verified")
        share.iface_toggle.Toggle.assert_called_once()
        share.iface_invoke.Invoke.assert_not_called()
        tab.iface_selection_item.Select.assert_called_once()
        primary.iface_invoke.Invoke.assert_called_once()
        secondary.iface_invoke.Invoke.assert_not_called()

    def test_background_prefers_the_panel_toggle_over_the_call_bar_button(self):
        from pywinauto.uia_defines import NoPatternInterfaceError

        from core import discord_routine as routine

        class _InvokeOnlyButton(mock.Mock):
            @property
            def iface_toggle(self):
                raise NoPatternInterfaceError()

        call_bar = _InvokeOnlyButton(
            window_text=mock.Mock(return_value="Compartir pantalla"),
            element_info=SimpleNamespace(control_type="Button",
                                         element=SimpleNamespace(CurrentAriaRole="")),
            is_visible=mock.Mock(return_value=True),
            is_enabled=mock.Mock(return_value=True),
            children=mock.Mock(return_value=[]),
        )
        share = self._discord_control("Button")
        share.iface_toggle.CurrentToggleState = 0
        label = self._discord_control("Text", "Compartir pantalla", aria_role="description")
        label.parent.return_value.children.return_value = [share, label]

        tab = self._discord_control("TabItem", "Pantalla completa")
        dialog = self._discord_control("Window")
        tab.parent.return_value = dialog
        primary = self._discord_control("Button", "Pantalla 1")
        dialog.descendants.return_value = [primary]

        window = self._discord_control("Window")
        window.descendants.side_effect = lambda *, control_type: {
            "Button": [call_bar, share],
            "Text": [label],
            "TabItem": [tab] if share.iface_toggle.Toggle.called else [],
        }[control_type]
        live = self._discord_control("Window")
        live.descendants.return_value = [self._discord_control("Button", "Dejar de transmitir")]
        current_window = mock.Mock(side_effect=[window, live])
        with mock.patch.object(routine.autonomy, "stopped", return_value=False):
            _, status = routine._share_screen_in_window(
                current_window, 1, background=True, took_focus=lambda: False,
            )
        self.assertEqual(status, "verified")
        share.iface_toggle.Toggle.assert_called_once()
        call_bar.iface_invoke.Invoke.assert_not_called()

    def test_aborts_before_starting_if_discord_activates(self):
        from core import discord_routine as routine

        window, share, _, primary, secondary = self._screen_picker()
        with mock.patch.object(routine.autonomy, "stopped", return_value=False):
            _, status = routine._share_screen_in_window(
                lambda: window, 2, background=True, took_focus=lambda: share.iface_toggle.Toggle.called,
            )
        self.assertEqual(status, "focus_changed")
        primary.iface_invoke.Invoke.assert_not_called()
        secondary.iface_invoke.Invoke.assert_not_called()


class DiscordRoutineTests(unittest.TestCase):
    def test_connection_requires_voice_indicator_and_target_in_same_panel(self):
        from core.discord_routine import _voice_connection_visible

        def line(text, x, y):
            return [{"text": word, "x": x + index * 35, "y": y, "w": 30, "h": 12}
                    for index, word in enumerate(text.split())]

        connected = [line("Voz conectada", 90, 650), line("Juegos / Los Papus", 90, 675)]
        self.assertTrue(_voice_connection_visible(connected, "juegos", 1000, 800))
        self.assertFalse(_voice_connection_visible(connected, "hablar", 1000, 800))
        self.assertFalse(_voice_connection_visible(connected[1:], "juegos", 1000, 800))
        self.assertFalse(_voice_connection_visible([connected[0], line("Juegos / Los Papus", 500, 675)],
                                                   "juegos", 1000, 800))

    def test_voice_and_chat_select_the_same_fixed_routine(self):
        phrase = "Abre Discord y conéctate a la llamada"
        self.assertEqual(spoken_command(phrase), DISCORD_CALL)
        self.assertEqual(spoken_command("Discord."), DISCORD_CALL)
        self.assertEqual(match_fast_action("discord")["arguments"], {"channel": None})
        self.assertEqual(match_fast_action(phrase)["arguments"], {"channel": None})
        self.assertEqual(match_fast_action(phrase + " en Juegos")["arguments"], {"channel": "juegos"})
        self.assertEqual(match_fast_action("Entra a Hablar en Discord")["arguments"], {"channel": "hablar"})
        self.assertEqual(match_fast_action("abre discord")["tool"], "open_application")

    def test_discord_variants_require_the_whole_phrase(self):
        for heard in ("Únete a la llamada", "Métete a la llamada", "Métete en la llamada",
                      "Llamada de Disco."):
            self.assertEqual(spoken_command(heard), DISCORD_CALL)
        self.assertEqual(spoken_command("Aurea Discord."), "abre discord")
        self.assertIsNone(spoken_command("métete a la casa"))
        self.assertIsNone(spoken_command("ayer hablamos de Discord"))
        self.assertIsNone(spoken_command("aurea discordia"))
        self.assertEqual(spoken_command("métete a la llamada en juegos"), f"{DISCORD_CALL} en juegos")

    def test_channel_answer_and_conflicting_destinations(self):
        self.assertEqual(discord_channel_answer("Hablar."), "hablar")
        self.assertEqual(discord_channel_answer("Al canal de Juegos."), "juegos")
        self.assertEqual(discord_channel_answer("En juego."), "juegos")
        self.assertIsNone(discord_channel_answer("quiero hablar de juegos"))
        self.assertIsNone(discord_channel_answer("juegos o hablar"))
        self.assertEqual(join_discord_voice(None), (DISCORD_QUESTION, "blocked"))

    def test_picker_join_uses_the_linked_channel_and_reports_missing_link(self):
        from core import discord_routine

        destination = VoiceDestination("1", "Taller", "2", "Cocina")
        with (
            mock.patch.object(discord_routine, "join_linked_channel",
                              return_value=("Discord confirmó la conexión a «Cocina» de Taller.", "verified")),
            mock.patch.object(discord_routine.autonomy, "stopped", return_value=False),
            mock.patch.object(discord_routine.autonomy, "audit"),
        ):
            self.assertEqual(join_discord_channel(destination),
                             ("Discord confirmó la conexión a «Cocina» de Taller.", "verified"))
        with (
            mock.patch.object(discord_routine, "join_linked_channel", return_value=None),
            mock.patch.object(discord_routine.autonomy, "stopped", return_value=False),
        ):
            message, status = join_discord_channel(destination)
        self.assertEqual(status, "not_linked")
        self.assertIn("Vincula Discord", message)

    def test_opens_discord_and_focuses_it_before_replaying_without_prompt(self):
        from core import discord_routine as routine
        from core import discord_tas

        window = SimpleNamespace(handle=42)
        bounds = (0, 0, 1000, 800)
        points = {"servidor": {}, "juegos": {}}
        actions = mock.Mock()
        progress = mock.Mock()
        with (
            mock.patch.object(routine, "join_linked_discord", return_value=None),
            mock.patch.object(routine, "_wait_for_connection", return_value=("Sin verificar", "unverified")),
            mock.patch.object(routine, "_discord_window", side_effect=[None, None, window]),
            mock.patch("tools.apps.open_application", actions.open),
            mock.patch.object(routine, "focus_window_handle", actions.focus),
            mock.patch.object(routine, "foreground_window_state",
                              side_effect=[(9, "", bounds)] + [(42, "", bounds)] * 3),
            mock.patch.object(routine.time, "sleep"),
            mock.patch.object(routine.autonomy, "stopped", return_value=False),
            mock.patch.object(routine.autonomy, "budget_exceeded", return_value=False),
            mock.patch.object(routine.autonomy, "audit"),
            mock.patch.object(discord_tas, "load_points", return_value=points),
            mock.patch.object(discord_tas, "physical_pixels"),
            mock.patch.object(discord_tas, "replay", actions.replay),
        ):
            self.assertEqual(join_discord_voice("juegos", progress=progress)[1], "unverified")
        self.assertEqual(actions.mock_calls, [
            mock.call.open("discord"),
            mock.call.focus(42),
            mock.call.replay(points, "juegos", 42, bounds),
        ])
        progress.assert_not_called()

    def test_focus_denied_waits_for_discord_before_replaying(self):
        import win32con

        from core import discord_routine as routine
        from core import discord_tas

        bounds = (0, 0, 1000, 800)
        points = {"servidor": {}, "juegos": {}}
        with (
            mock.patch.object(routine, "join_linked_discord", return_value=None),
            mock.patch.object(routine, "_wait_for_connection", return_value=("Sin verificar", "unverified")),
            mock.patch.object(routine, "_discord_window", return_value=SimpleNamespace(handle=42)),
            mock.patch.object(routine, "focus_window_handle") as request_focus,
            mock.patch("win32gui.FlashWindowEx") as flash,
            mock.patch.object(routine, "foreground_window_state",
                              side_effect=[(9, "", bounds)] * 3 + [(42, "", bounds)] * 3),
            mock.patch.object(routine.time, "sleep"),
            mock.patch.object(routine.autonomy, "stopped", return_value=False),
            mock.patch.object(routine.autonomy, "budget_exceeded", return_value=False),
            mock.patch.object(routine.autonomy, "audit"),
            mock.patch.object(discord_tas, "load_points", return_value=points),
            mock.patch.object(discord_tas, "physical_pixels"),
            mock.patch.object(discord_tas, "replay") as replay,
        ):
            progress = mock.Mock(side_effect=lambda _: replay.assert_not_called())
            self.assertEqual(join_discord_voice("juegos", progress=progress)[1], "unverified")
        self.assertEqual(progress.call_args_list, [mock.call("discord_focus"), mock.call("acting")])
        request_focus.assert_called_once_with(42)
        flash.assert_called_once_with(42, win32con.FLASHW_TRAY, 5, 0)
        replay.assert_called_once_with(points, "juegos", 42, bounds)

    def test_focus_timeout_never_sends_input(self):
        from core import discord_routine as routine

        with (
            mock.patch.object(routine, "join_linked_discord", return_value=None),
            mock.patch.object(routine, "_discord_window", return_value=SimpleNamespace(handle=42)),
            mock.patch.object(routine, "focus_window_handle"),
            mock.patch("win32gui.FlashWindowEx"),
            mock.patch.object(routine, "foreground_window_state", return_value=(9, "", (0, 0, 1000, 800))),
            mock.patch.object(routine.time, "sleep"),
            mock.patch.object(routine.time, "monotonic", side_effect=[0, 0, 12]),
            mock.patch.object(routine.autonomy, "stopped", return_value=False),
            mock.patch.object(routine.autonomy, "budget_exceeded", return_value=False),
            mock.patch.object(routine.autonomy, "audit"),
            mock.patch("core.discord_tas.replay") as replay,
            mock.patch("pyautogui.click") as click,
            mock.patch("pyautogui.hotkey") as hotkey,
        ):
            message, status = join_discord_voice("hablar")
        self.assertEqual(status, "blocked")
        self.assertIn("Alt+Tab", message)
        replay.assert_not_called()
        click.assert_not_called()
        hotkey.assert_not_called()

    def test_mouse_failsafe_reports_a_stop_without_using_the_visual_fallback(self):
        from contextlib import nullcontext

        import pyautogui

        from core import discord_routine as routine
        from core import discord_tas

        with (
            mock.patch.object(routine, "join_linked_discord", return_value=None),
            mock.patch.object(routine, "autonomy"),
            mock.patch.object(routine.autonomy, "stopped", return_value=False),
            mock.patch.object(routine, "_discord_window", return_value=SimpleNamespace(handle=42)),
            mock.patch.object(routine, "_wait_for_discord_focus"),
            mock.patch.object(routine, "_check_focus", return_value=(0, 0, 1000, 800)),
            mock.patch.object(discord_tas, "load_points", return_value={"servidor": {}, "juegos": {}}),
            mock.patch.object(discord_tas, "physical_pixels", nullcontext),
            mock.patch.object(discord_tas, "replay", side_effect=pyautogui.FailSafeException),
            mock.patch.object(routine, "_read_visible_text") as ocr,
        ):
            message, status = join_discord_voice("juegos")
        self.assertEqual(status, "stopped")
        self.assertIn("parada de seguridad", message)
        ocr.assert_not_called()

    def test_open_discord_ignores_overlay_and_browser_windows(self):
        from tools.apps import _verify_launch

        entries = [
            {"title": "Discord Overlay", "process": "discord"},
            {"title": "Juegos - Discord", "process": "chrome"},
            {"title": "#general | Los Papus - Discord", "process": "discord"},
        ]
        with mock.patch("tools.windows_control.window_entries", return_value=entries):
            self.assertEqual(_verify_launch(("discord",), "menu inicio", set(), 1),
                             {"window_title": "#general | Los Papus - Discord"})

    def test_sidebar_recovery_uses_only_the_voice_section(self):
        def word(text, x, y):
            return {"text": text, "x": x, "y": y, "w": 40, "h": 14}

        lines = [
            [word("Juegos", 100, 150)],
            [word("Canales", 100, 200), word("de", 146, 200), word("voz", 163, 200), word("v", 208, 200)],
            [word("d))", 100, 241), word("Juegos", 125, 240)],
            [word("Juegos", 440, 240)],
        ]
        self.assertEqual(_sidebar_position(lines, "juegos", 1000), (145, 247))
        self.assertIsNone(_sidebar_position(lines, "hablar", 1000))

    def test_visual_match_prefers_los_papus_over_same_named_channels(self):
        def word(text, x, y, width=26):
            return {"text": text, "x": x, "y": y, "w": width, "h": 12}

        heading = [word(text, 500 + i * 55, 400) for i, text in enumerate("Buscando canales de voz".split())]
        lines = [
            heading,
            [word("Juegos", 531, 440)],
            [word("Juegos", 531, 480)],
            [word("Los", 1000, 480), word("Papus", 1030, 480)],
            [word("Juegos", 180, 480)],
        ]
        self.assertEqual(_channel_position(lines, "juegos"), (544, 486))
        self.assertIsNone(_channel_position(lines, "hablar"))
        lines[2] = [word("d))", 507, 480, 16), word("Hablar", 531, 480)]
        self.assertEqual(_channel_position(lines[:4], "hablar"), (544, 486))
        lines[2] = [word("Juegos", 531, 480)]
        self.assertIsNone(_channel_position(lines[1:], "juegos"))
        self.assertIsNone(_channel_position(lines[:3], "juegos"))
        self.assertIsNone(_channel_position(lines + [
            [word("Juegos", 531, 520)],
            [word("Los", 1000, 520), word("Papus", 1030, 520)],
        ], "juegos"))


class DiscordLeaveTests(unittest.TestCase):
    @staticmethod
    def _window(buttons):
        window = mock.Mock()
        window.descendants.return_value = buttons
        return window

    @staticmethod
    def _button(label):
        button = mock.Mock()
        button.window_text.return_value = label
        button.is_visible.return_value = True
        button.is_enabled.return_value = True
        return button

    def test_leave_clicks_disconnect_and_confirms_the_panel_is_gone(self):
        from core import discord_routine as routine

        button = self._button("Desconectar")
        window = self._window([button])
        window.descendants.side_effect = (
            lambda *, control_type: [] if button.iface_invoke.Invoke.called else [button]
        )
        with mock.patch.object(routine.autonomy, "stopped", return_value=False):
            message, status = routine._leave_discord_in_window(lambda: window)
        self.assertEqual(status, "verified")
        button.iface_invoke.Invoke.assert_called_once()

    def test_leave_reports_a_missing_disconnect_button_as_not_connected(self):
        from core import discord_routine as routine

        window = self._window([self._button("Dejar de transmitir")])
        with (
            mock.patch.object(routine.autonomy, "stopped", return_value=False),
            mock.patch.object(routine.time, "monotonic", side_effect=[0, 0, 10]),
            mock.patch.object(routine.time, "sleep"),
        ):
            message, status = routine._leave_discord_in_window(lambda: window)
        self.assertEqual(status, "not_connected")
        self.assertIn("llamada", message)

    def test_leave_falls_back_to_the_voice_panel_when_the_link_is_rejected(self):
        from core import discord_routine as routine
        from core.discord_rpc import DiscordRPCError

        with (
            mock.patch.object(routine, "leave_linked_discord", side_effect=DiscordRPCError("Autorización rechazada.")),
            mock.patch.object(routine, "_leave_discord_call_in_window", return_value=("Salí", "verified")),
            mock.patch.object(routine.autonomy, "audit"),
        ):
            self.assertEqual(routine.leave_discord_call(), ("Salí", "verified"))

    def test_leave_without_a_link_uses_the_voice_panel(self):
        from core import discord_routine as routine

        with (
            mock.patch.object(routine, "leave_linked_discord", return_value=("Vincula Discord.", "not_linked")),
            mock.patch.object(routine, "_leave_discord_call_in_window", return_value=("Salí", "verified")),
            mock.patch.object(routine.autonomy, "audit"),
        ):
            self.assertEqual(routine.leave_discord_call(), ("Salí", "verified"))

    def test_leave_prefers_a_verified_rpc_result(self):
        from core import discord_routine as routine

        with (
            mock.patch.object(routine, "leave_linked_discord", return_value=("RPC", "verified")),
            mock.patch.object(routine, "_leave_discord_call_in_window") as fallback,
        ):
            self.assertEqual(routine.leave_discord_call(), ("RPC", "verified"))
        fallback.assert_not_called()


class DiscordMusicTests(unittest.TestCase):
    def test_posted_messages_ignore_items_without_automation_id(self):
        from core.discord_music import _posted_ids

        link = "m!play https://music.youtube.com/watch?v=dQw4w9WgXcQ"
        posted = mock.Mock()
        posted.element_info = SimpleNamespace(automation_id="chat-messages-42", name=f"Tú {link}")
        broken = mock.Mock()
        broken.element_info = SimpleNamespace(automation_id=None, name=None)
        other = mock.Mock()
        other.element_info = SimpleNamespace(automation_id="chat-messages-43", name="hola")
        page = mock.Mock()
        page.descendants.return_value = [broken, other, posted]

        self.assertEqual(_posted_ids(page, link), {"chat-messages-42"})
        self.assertEqual(_posted_ids(None, link), set())
