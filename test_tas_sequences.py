import tempfile
import tkinter as tk
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock, call, patch

from core import tas_sequences as tas
from core import voice_settings, wake_word
from core.tas_editor import TASEditor


TARGET = {"title": "Aplicación de prueba", "exe": r"C:\Apps\Example.exe"}
CLICK = {"kind": "click", "point": {"x": 50, "y": 75, "width": 800, "height": 500, "patch": "00" * tas.PATCH_LENGTH}}
KEY = {"kind": "key", "keys": "ctrl+s"}
WAIT = {"kind": "wait", "seconds": 0.1}
BOUNDS = (100, 200, 900, 700)
WINDOW = (42, TARGET["title"], BOUNDS)
IDENTITY = {"handle": 42, "pid": 456, "started": "2026-12-02T10:00:00+00:00"}


class TASStorageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        for module, name in ((tas, "tas.json"), (voice_settings, "voice.json")):
            fix = patch.object(module, "PATH", folder / name)
            fix.start()
            self.addCleanup(fix.stop)

    def test_voice_uses_stable_id_when_renamed_and_never_runs_deleted_sequence(self):
        data = {"name": "Guardar captura", "window": TARGET, "steps": [CLICK, KEY, WAIT]}
        key = tas.save_sequence(data)
        command = tas.sequence_command(key)
        wake_word.save_command_aliases(command, ["guarda la captura"])
        self.assertEqual(wake_word.spoken_command("Guarda la captura."), command)
        self.assertEqual(tas.parse_command("Ejecuta TAS Guardar captura."), ("guardar captura", None))
        self.assertEqual(tas.find_sequence("guardar captura"), (key, data))

        tas.save_sequence({**data, "name": "Guardar imagen"}, key)
        self.assertEqual(wake_word.spoken_command("guarda la captura"), command)
        self.assertEqual(wake_word.spoken_command("ejecuta tas guardar imagen"), command)
        tas.delete_sequence(key)
        self.assertIsNone(wake_word.spoken_command("guarda la captura"))
        self.assertIsNone(wake_word.spoken_command("ejecuta tas guardar imagen"))

    def test_command_validation_keeps_reserved_phrases_and_unsafe_keys_out(self):
        for keys in ("win+r", "f8", "alt+tab", "ctrl+alt+delete", "ctrl+shift+f8", "a+b"):
            with self.subTest(keys=keys), self.assertRaises(ValueError):
                tas.validate_keys(keys)
        self.assertEqual(tas.validate_keys("Ctrl + Shift + S"), "ctrl+shift+s")
        with self.assertRaisesRegex(ValueError, "reservada"):
            wake_word.validate_command_aliases("abre discord", ["ejecuta tas nueva"])
        with self.assertRaisesRegex(ValueError, "ya corresponde"):
            wake_word.validate_command_aliases("abre discord", ["discord"])

    def test_editor_orders_steps_and_sends_saved_action_to_voice_editor(self):
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(root.destroy)
        root.withdraw()
        voice = Mock()
        editor = TASEditor(root, Mock(), voice)
        editor.name.set("Guardar captura")
        editor.target = TARGET
        editor._set_step(KEY, None)
        editor._set_step(WAIT, None)
        editor._move(-1)
        self.assertEqual(editor.timeline.item("0", "values"), ("Espera", "0.1 s"))
        editor._voice()
        key = editor.sequence_id
        self.assertEqual(tas.load_sequences()[key]["steps"], [WAIT, KEY])
        voice.assert_called_once_with(tas.sequence_command(key))


class TASChatTests(unittest.IsolatedAsyncioTestCase):
    async def test_typed_selected_step_goes_through_desktop_lock_without_model(self):
        from config import settings
        from core import agent_service
        from schemas import ChatRequest

        payload = ChatRequest(message="ejecuta paso 2 de tas guardar captura", mode="chat")
        with (
            patch.object(settings, "control_autonomy", True),
            patch.object(agent_service.autonomy, "audit"),
            patch.object(agent_service, "save_message", return_value={"id": 1}),
            patch.object(agent_service, "get_chat_history", return_value=[]),
            patch.object(agent_service, "remembered_corrections", return_value=[]),
            patch.object(tas, "run_command", return_value=("Paso completado.", "unverified")) as run,
        ):
            result = await agent_service.handle_chat(payload)
        self.assertEqual(result.model_used, "atajo:tas_sequence")
        self.assertEqual(result.assistant_response, "Paso completado.")
        run.assert_called_once_with("guardar captura", 2, progress=agent_service._progress)


class TASReplayTests(unittest.TestCase):
    def setUp(self):
        for target, value in (
            ("core.tas_sequences.physical_pixels", nullcontext),
            ("core.tas_sequences.foreground_window_state", Mock(return_value=WINDOW)),
            ("core.tas_sequences._window_process", Mock(return_value=(TARGET["exe"], IDENTITY))),
            ("core.tas_sequences.window_at_point", Mock(return_value=42)),
            ("core.tas_sequences._patch_at", Mock(return_value=bytes(tas.PATCH_LENGTH))),
            ("core.tas_sequences.autonomy.stopped", Mock(return_value=False)),
            ("core.tas_sequences.autonomy.budget_exceeded", Mock(return_value=False)),
            ("win32api.GetAsyncKeyState", Mock(return_value=0)),
            ("pyautogui.click", Mock()),
            ("pyautogui.keyDown", Mock()),
            ("pyautogui.platformModule._keyUp", Mock()),
        ):
            fix = patch(target, value)
            fix.start()
            self.addCleanup(fix.stop)

    def test_runs_only_the_selected_step_and_releases_keys_in_reverse(self):
        import pyautogui

        tas.replay({"window": TARGET, "steps": [CLICK, KEY]}, step=2)
        pyautogui.click.assert_not_called()
        self.assertEqual(pyautogui.keyDown.call_args_list, [call("ctrl", _pause=False), call("s", _pause=False)])
        self.assertEqual(pyautogui.platformModule._keyUp.call_args_list, [call("s"), call("ctrl")])

    def test_text_step_injects_literal_unicode_without_parsing_shortcuts(self):
        text = "Á+😀"
        step = tas.validate_step({"kind": "text", "text": text})
        with patch("pywinauto.keyboard.KeyAction") as sender:
            tas.replay({"window": TARGET, "steps": [step]})
        self.assertEqual(sender.call_args_list, [call("Á"), call("+"), call("\ud83d"), call("\ude00")])
        self.assertEqual(sender.return_value.run.call_count, 4)
        with self.assertRaises(ValueError):
            tas.validate_step({"kind": "text", "text": "a\nb"})

    def test_manual_click_coordinates_are_relative_to_the_target_window(self):
        with patch.object(tas, "capture_point", return_value=CLICK["point"]) as capture:
            result = tas.capture_click(TARGET, (50, 75))
        self.assertEqual(result, CLICK)
        capture.assert_called_once_with(42, BOUNDS, 150, 275, application="la aplicación")

    def test_reports_the_selected_step_number(self):
        progress = Mock()
        tas.replay({"window": TARGET, "steps": [CLICK, KEY]}, step=2, progress=progress)
        self.assertIn(call("tas_step:2:2"), progress.call_args_list)

    def test_focus_loss_between_keys_releases_modifier_and_does_not_finish_chord(self):
        import pyautogui

        def move_focus(*args, **kwargs):
            tas.foreground_window_state.return_value = (99, "Otra aplicación", BOUNDS)

        pyautogui.keyDown.side_effect = move_focus
        with self.assertRaisesRegex(RuntimeError, "perdió el foco"):
            tas.replay({"window": TARGET, "steps": [KEY, CLICK]})
        pyautogui.keyDown.assert_called_once_with("ctrl", _pause=False)
        pyautogui.platformModule._keyUp.assert_called_once_with("ctrl")
        pyautogui.click.assert_not_called()

    def test_f8_stops_before_any_input(self):
        import pyautogui
        import win32api

        win32api.GetAsyncKeyState.return_value = -32768
        with self.assertRaises(tas.TASStopped):
            tas.replay({"window": TARGET, "steps": [CLICK, KEY]})
        pyautogui.click.assert_not_called()
        pyautogui.keyDown.assert_not_called()

    def test_changed_click_is_blocked_before_input(self):
        import pyautogui

        tas._patch_at.return_value = b"\xff" * tas.PATCH_LENGTH
        with self.assertRaisesRegex(RuntimeError, "Paso 1: El punto de clic en X 50, Y 75 cambió"):
            tas.replay({"window": TARGET, "steps": [CLICK]})
        pyautogui.click.assert_not_called()

    def test_valid_click_uses_relative_coordinates(self):
        import pyautogui

        tas.replay({"window": TARGET, "steps": [CLICK]})
        pyautogui.click.assert_called_once_with(150, 275)

    def test_reactivates_the_captured_window_after_its_title_changes(self):
        import pyautogui

        target = {**TARGET, "identity": IDENTITY}
        # Otra ventana del mismo proceso conserva el título original.
        tas.foreground_window_state.side_effect = [(99, TARGET["title"], BOUNDS)] + [
            (42, "Título nuevo", BOUNDS),
        ] * 3
        with (patch("win32gui.IsWindowVisible", return_value=True),
              patch.object(tas, "focus_window_handle") as focus,
              patch.object(tas.time, "sleep")):
            tas.replay({"window": target, "steps": [CLICK]})
        focus.assert_called_once_with(42)
        pyautogui.click.assert_called_once_with(150, 275)

    def test_legacy_target_activates_only_a_unique_exact_match(self):
        with (patch("win32gui.IsWindowVisible", return_value=True),
              patch("win32gui.GetWindowText", return_value=TARGET["title"]),
              patch("win32gui.EnumWindows") as enumerate_windows):
            enumerate_windows.side_effect = lambda visit, data: visit(42, data)
            self.assertEqual(tas._find_target_window(TARGET, 90, "Otra aplicación"), 42)
            enumerate_windows.side_effect = lambda visit, data: (visit(42, data), visit(43, data))
            self.assertIsNone(tas._find_target_window(TARGET, 90, "Otra aplicación"))

    def test_reused_handle_does_not_match_a_renamed_target(self):
        target = {**TARGET, "identity": IDENTITY}
        tas._window_process.return_value = (TARGET["exe"], {**IDENTITY, "pid": 457})
        with (patch("win32gui.IsWindowVisible", return_value=True),
              patch("win32gui.EnumWindows")):
            self.assertIsNone(tas._find_target_window(target, 42, "Título nuevo"))
