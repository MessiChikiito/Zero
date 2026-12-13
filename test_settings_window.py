import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

import core.app_settings as app_settings
import core.voice_settings as voice_settings
import zero_chat


class SettingsWindowTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(self.root.destroy)
        self.root.withdraw()

        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        base = Path(self._temp.name)
        for module, name in ((app_settings, "settings-v1.json"), (voice_settings, "voice-settings-v1.json")):
            patcher = mock.patch.object(module, "PATH", base / name)
            patcher.start()
            self.addCleanup(patcher.stop)

        self.logs = base / "logs"
        patcher = mock.patch.object(zero_chat, "LOGS_DIR", self.logs)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_log_toggle_is_saved(self):
        window = zero_chat.SettingsWindow(self.root)
        self.addCleanup(window.window.destroy)
        window.log_enabled.set(False)
        window._toggle_log()
        self.assertFalse(app_settings.read_settings()["log_enabled"])
        window.log_enabled.set(True)
        window._toggle_log()
        self.assertTrue(app_settings.read_settings()["log_enabled"])

    def test_discord_presence_toggle_is_saved_and_announced(self):
        events = []
        window = zero_chat.SettingsWindow(self.root, on_discord_presence=events.append)
        self.addCleanup(window.window.destroy)
        self.assertFalse(window.discord_presence.get())

        patcher = mock.patch("core.discord_rpc.linked_client_id", return_value="1577799706489135204")
        patcher.start()
        self.addCleanup(patcher.stop)

        window.discord_presence.set(True)
        window._toggle_discord_presence()
        self.assertTrue(app_settings.read_settings()["discord_presence"])
        self.assertEqual(events, [True])

        window.discord_presence.set(False)
        window._toggle_discord_presence()
        self.assertFalse(app_settings.read_settings()["discord_presence"])
        self.assertEqual(events, [True, False])

    def test_mini_player_tab_saves_its_options(self):
        events = []
        window = zero_chat.SettingsWindow(self.root, on_mini_player=events.append)
        self.addCleanup(window.window.destroy)
        window.tabs.select(4)
        self.root.update()

        self.assertFalse(window.mini_player.get())
        window.mini_player.set(True)
        window._toggle_mini_player()
        self.assertTrue(app_settings.read_settings()["mini_player"])
        self.assertEqual(events, [True])

        window.player_pattern.set("Onda")
        window.player_fps.set("60 fps")
        window._save_player_backdrop()
        self.assertEqual(app_settings.mini_player_pattern(0), "onda")
        self.assertEqual(app_settings.mini_player_fps(), 60)

        window.player_width.set(700)
        window._save_player_width()
        self.assertEqual(app_settings.mini_player_width(0), 700)

        window.player_speed.set(2.4)
        window._save_player_speed()
        self.assertAlmostEqual(app_settings.mini_player_speed(), 2.4, places=2)

        window.sync_mini_player(False)
        self.assertFalse(window.mini_player.get())

    def test_player_tab_has_one_column_per_group_of_options(self):
        window = zero_chat.SettingsWindow(self.root)
        self.addCleanup(window.window.destroy)
        window.tabs.select(4)
        self.root.update()

        self.assertTrue(window._monitor_boxes)
        self.assertIn(0, window._monitor_boxes)
        self.assertEqual(window.player_monitor.get(), "Monitor 1")

        window._monitor_boxes[0].set(True)
        window._save_player_monitors()
        self.assertIn(0, app_settings.mini_player_monitors())

    def test_player_tab_previews_the_animation(self):
        window = zero_chat.SettingsWindow(self.root)
        self.addCleanup(window.window.destroy)
        window.tabs.select(4)
        self.root.update()

        self.assertEqual(window.preview.winfo_class(), "Canvas")
        deadline = time.time() + 15
        while time.time() < deadline and not window._preview_frames:
            window._preview_tick()
            self.root.update()
            time.sleep(0.05)
        self.assertTrue(window._preview_frames)

        before = window._preview_phase
        window._preview_tick()
        self.assertGreater(window._preview_phase, before)
        window._stop_preview()

    def test_settings_window_opens_big_and_text_rewraps(self):
        window = zero_chat.SettingsWindow(self.root)
        self.addCleanup(window.window.destroy)
        window.tabs.select(3)
        self.root.update()
        page = window.window.nametowidget(window.tabs.select())

        def walk(widget):
            for child in widget.winfo_children():
                yield child
                yield from walk(child)

        labels = [w for w in walk(page)
                  if w.winfo_class() in {"TLabel", "Label"} and int(w.cget("wraplength") or 0) > 0]
        self.assertTrue(labels)
        before = int(labels[0].cget("wraplength"))

        window.window.geometry("1120x900")
        for _ in range(6):
            self.root.update()
            time.sleep(0.05)

        self.assertGreaterEqual(window.window.winfo_width(), 1000)
        self.assertGreater(int(labels[0].cget("wraplength")), before)

    def test_one_opacity_applies_to_chat_voice_panel_and_dropdowns(self):
        from core.hud_settings import HudSettings

        self.root.deiconify()
        anchor = tk.Button(self.root, text="Opciones")
        anchor.pack()
        menu = tk.Menu(anchor, tearoff=False)
        action = mock.Mock()
        menu.add_command(label="Acción", command=action)
        voice_popup = zero_chat.VoicePopup(self.root)
        voice_popup.show(HudSettings(motion=False, show_edges=False))
        chat = mock.Mock(root=self.root, _root_pose=None, voice_popup=voice_popup)
        window = zero_chat.SettingsWindow(self.root, on_opacity=lambda: zero_chat.ZeroChat._apply_window_opacity(chat))
        self.addCleanup(window.window.destroy)
        window.tabs.select(window.tabs.tabs()[-1])
        self.root.update()
        panel = window.window.nametowidget(window.tabs.select())

        def walk(widget):
            for child in widget.winfo_children():
                yield child
                yield from walk(child)

        widgets = list(walk(panel))
        scale = next(widget for widget in widgets if widget.winfo_class() == "TScale")
        scale.set(72)
        next(widget for widget in widgets
             if widget.winfo_class() == "TButton" and widget.cget("text") == "Guardar opacidad").invoke()
        self.root.update()

        self.assertEqual(app_settings.window_opacity(), 0.72)
        self.assertAlmostEqual(self.root.attributes("-alpha"), 0.72, delta=0.005)
        self.assertAlmostEqual(voice_popup.window.attributes("-alpha"), 0.72, delta=0.005)
        self.assertAlmostEqual(window.window.attributes("-alpha"), 0.72, delta=0.005)
        window.tabs.select(window.voice_tab)
        self.root.update()
        combo = window.command
        combo.tk.call("ttk::combobox::Post", combo)
        self.root.update()
        popdown = combo.tk.call("ttk::combobox::PopdownWindow", combo)
        self.assertAlmostEqual(float(combo.tk.call("wm", "attributes", popdown, "-alpha")), 0.72, delta=0.005)
        combo.tk.call("ttk::combobox::Unpost", combo)

        zero_chat.show_menu_dropdown(anchor, menu)
        self.root.update()
        popup = anchor._zero_menu_popup
        self.assertAlmostEqual(popup.attributes("-alpha"), 0.72, delta=0.005)
        popup.winfo_children()[0].winfo_children()[0].invoke()
        action.assert_called_once()

    def test_push_to_talk_settings_save_and_disable_a_global_key(self):
        from core.tas_hotkeys import PUSH_TO_TALK_ID

        chat = mock.Mock()
        chat._tas_hotkeys.change = mock.MagicMock()
        window = zero_chat.SettingsWindow(
            self.root, on_push_to_talk=lambda key: zero_chat.ZeroChat._save_push_to_talk(chat, key),
        )
        self.addCleanup(window.window.destroy)
        buttons = {button.cget("text"): button for button in window.push_to_talk.master.winfo_children()
                   if button.winfo_class() == "TButton"}
        self.assertIn("Suprimir", window.push_to_talk["values"])
        window.push_to_talk.set("delete")
        buttons["Guardar"].invoke()
        self.assertEqual(window.push_to_talk.get(), "Suprimir")
        self.assertEqual(voice_settings.read_settings()["push_to_talk"], "Suprimir")
        chat._tas_hotkeys.change.assert_called_once_with(PUSH_TO_TALK_ID, "Suprimir")

        window.push_to_talk.set("F8")
        buttons["Guardar"].invoke()
        self.assertEqual(voice_settings.read_settings()["push_to_talk"], "Suprimir")
        self.assertIn("excepto F8", window.status.get())

        buttons["Desactivar"].invoke()
        self.assertEqual(window.push_to_talk.get(), "")
        self.assertEqual(voice_settings.read_settings()["push_to_talk"], "")
        chat._tas_hotkeys.change.assert_called_with(PUSH_TO_TALK_ID, "")

    def test_animation_picker_applies_and_persists_each_available_style(self):
        from core.voice_animation import STYLES

        update = mock.Mock()
        window = zero_chat.SettingsWindow(self.root, on_visual=update)
        self.addCleanup(window.window.destroy)
        self.root.update()
        self.assertEqual(tuple(window.visual_picker["values"]), tuple(STYLES.values()))
        window.tabs.select(1)
        self.root.update()
        for key, label in STYLES.items():
            window.visual_choice.set(label)
            window.visual_picker.event_generate("<<ComboboxSelected>>")
            self.root.update()
            self.assertEqual(app_settings.voice_style(), key)
        self.assertEqual(update.call_args_list, [mock.call(key) for key in STYLES])

    def test_hud_editor_drag_saves_on_request_and_reset_stays_in_draft(self):
        from types import SimpleNamespace

        window = zero_chat.SettingsWindow(self.root)
        self.addCleanup(window.window.destroy)
        window.tabs.select(1)
        window.hud_editor_button.invoke()
        self.root.update()
        editor = window._hud_editor
        x, y, width, height = editor._screen[-1]
        editor._begin_drag(SimpleNamespace(x=x + width / 2, y=y + height / 2))
        editor._move_panel(SimpleNamespace(x=x + width / 2 - 100, y=y + height / 2 + 60))
        editor._end_drag(None)
        editor.variables["tilt_pct"].set("-80")
        editor.variables["edge_color"].set("#3290ff")
        self.root.update()
        self.assertLess(editor._collect().x_pct, 100)
        self.assertGreater(editor._collect().y_pct, 0)
        self.assertEqual(app_settings.voice_hud_settings().tilt_pct, 100)

        editor.save_button.invoke()
        self.assertEqual(app_settings.voice_hud_settings(), editor._collect())
        editor._restore()
        self.root.update()
        self.assertEqual(editor._collect().tilt_pct, 100)
        self.assertEqual(app_settings.voice_hud_settings().tilt_pct, -80)

    def test_hud_settings_ignore_invalid_values_without_losing_other_preferences(self):
        from core.hud_settings import HudSettings

        app_settings.save_settings({"log_enabled": False, "voice_style": "cube", "voice_hud": {
            "monitor": r"\\.\DISPLAY6", "scale_pct": 9999, "motion": False, "edge_color": "invalid",
            "tilt_pct": -80,
        }})
        self.assertEqual(app_settings.voice_hud_settings(), HudSettings(monitor=r"\\.\DISPLAY6", motion=False, tilt_pct=-80))
        self.assertEqual(app_settings.voice_style(), "cube")
        self.assertFalse(app_settings.activity_log_enabled())

    def test_hud_editor_moves_side_at_the_same_height_and_saves_expanded_ranges(self):
        window = zero_chat.SettingsWindow(self.root)
        self.addCleanup(window.window.destroy)
        window.tabs.select(1)
        window.hud_editor_button.invoke()
        editor = window._hud_editor
        editor.variables["y_pct"].set("37")
        editor.variables["tilt_pct"].set("250")
        editor.variables["curve_pct"].set("300")
        editor.preview_mode.set("Detalle")
        self.root.update()

        editor.left_button.invoke()
        self.root.update()
        self.assertEqual((editor._collect().x_pct, editor._collect().y_pct), (0, 37))
        self.assertEqual(editor.preview_mode.get(), "Pantalla")
        editor.right_button.invoke()
        self.root.update()
        self.assertEqual((editor._collect().x_pct, editor._collect().y_pct), (100, 37))

        editor.variables["tilt_pct"].set("-250")
        self.root.update()
        editor.save_button.invoke()
        self.assertEqual(app_settings.voice_hud_settings(), editor._collect())
        self.assertEqual(app_settings.voice_hud_settings().tilt_pct, -250)
        self.assertEqual(app_settings.voice_hud_settings().curve_pct, 300)

    def test_phrases_are_saved_for_a_command(self):
        window = zero_chat.SettingsWindow(self.root)
        self.addCleanup(window.window.destroy)
        window.command.set("abre discord")
        window._load()
        self.assertEqual(window.target, "abre discord")
        window.phrases.delete("1.0", "end")
        window.phrases.insert("1.0", "abre el discord\nentra al discord")
        window._save()
        saved = voice_settings.read_settings()["aliases"]["abre discord"]
        self.assertIn("abre el discord", saved)
        self.assertIn("entra al discord", saved)

    def test_reloading_the_same_command_preserves_the_draft_when_declined(self):
        window = zero_chat.SettingsWindow(self.root)
        self.addCleanup(window.window.destroy)
        window.phrases.insert("end", "\nfrase todavía sin guardar")
        with mock.patch("tkinter.messagebox.askyesno", side_effect=[False, True]) as confirm:
            window._load()
            self.assertIn("frase todavía sin guardar", window.phrases.get("1.0", "end"))
            window._load()
            self.assertNotIn("frase todavía sin guardar", window.phrases.get("1.0", "end"))
        self.assertEqual(confirm.call_count, 2)

    def test_probe_explains_known_and_unknown_phrases(self):
        window = zero_chat.SettingsWindow(self.root)
        self.addCleanup(window.window.destroy)
        window.probe.set("aurel discord")
        window._probe()
        self.assertIn("abre discord", window.status.get())
        window.probe.set("hazme un cafe")
        window._probe()
        self.assertIn("no ejecuta nada", window.status.get())

    def test_calibration_is_available_and_voice_mode_is_saved(self):
        open_calibration = mock.Mock()
        window = zero_chat.SettingsWindow(self.root, open_calibration=open_calibration)
        self.addCleanup(window.window.destroy)
        self.assertTrue(window.acoustic_only.get())
        window.calibration_button.invoke()
        open_calibration.assert_called_once()
        window.acoustic_only.set(False)
        window._toggle_acoustic_only()
        self.assertFalse(voice_settings.read_settings()["acoustic_only"])

    def test_wake_monitor_is_configurable_without_changing_the_panel_placement(self):
        window = zero_chat.SettingsWindow(self.root)
        self.addCleanup(window.window.destroy)
        window.tabs.select(3)
        self.root.update()
        self.assertEqual(window.wake_monitor_picker.get(), "Cualquier pantalla")
        hud = app_settings.voice_hud_settings()
        window.wake_monitor_picker.set("Monitor principal")
        window.wake_monitor_picker.event_generate("<<ComboboxSelected>>")
        self.root.update()
        self.assertEqual(voice_settings.read_settings()["wake_monitor"], "primary")
        self.assertEqual(app_settings.voice_hud_settings(), hud)

    def test_settings_window_restores_when_it_was_minimized(self):
        window = zero_chat.SettingsWindow(self.root)
        self.addCleanup(window.window.destroy)
        window.window.deiconify()
        self.root.update()
        window.window.iconify()
        self.root.update()
        self.assertEqual(window.window.state(), "iconic")

        window.show_voice_action(None)
        self.root.update()

        self.assertEqual(window.window.state(), "normal")

    def test_apply_and_restart_saves_the_profile_and_requests_a_restart(self):
        import core.ui_theme as ui_theme

        restart = mock.Mock()
        colors_path = Path(self._temp.name) / "colors-v1.json"
        with mock.patch.object(ui_theme, "COLOR_PATH", colors_path):
            window = zero_chat.SettingsWindow(self.root, on_restart=restart)
            self.addCleanup(window.window.destroy)
            self.assertIsNotNone(window.apply_color_button)
            window.apply_color_button.invoke()

        restart.assert_called_once_with()
        self.assertTrue(colors_path.exists())

    def test_indicator_and_interface_colors_live_in_separate_tabs(self):
        window = zero_chat.SettingsWindow(self.root)
        self.addCleanup(window.window.destroy)
        self.assertEqual(len(window.tabs.tabs()), 8)
        self.assertEqual(window.tabs.tab(4, "text"), "Reproductor")
        self.assertEqual(window.tabs.tab(5, "text"), "Datos")
        self.assertIsNotNone(window.save_color_button)

        def labels(index):
            window.tabs.select(index)
            self.root.update()
            frame = window.window.nametowidget(window.tabs.tabs()[index])
            found = []

            def walk(widget):
                for child in widget.winfo_children():
                    if child.winfo_class() in {"TLabel", "Label"}:
                        found.append(child.cget("text"))
                    walk(child)

            walk(frame)
            return found

        voice = labels(1)
        colors = labels(2)
        self.assertIn("Colores del indicador", voice)
        self.assertNotIn("Colores del perfil", voice)
        self.assertIn("Colores del perfil", colors)
        self.assertIn("Colores de la interfaz", colors)
        self.assertNotIn("Colores del indicador", colors)

    def test_lazy_tabs_are_styled_when_they_are_built(self):
        window = zero_chat.SettingsWindow(self.root)
        self.addCleanup(window.window.destroy)
        for index in (1, 2, 6):
            window.tabs.select(index)
            self.root.update()
            page = window.window.nametowidget(window.tabs.tabs()[index])
            self.assertEqual(str(page.canvas.cget("bg")).lower(), zero_chat.BG.lower())
            pending = list(page.winfo_children())
            while pending:
                widget = pending.pop()
                pending.extend(widget.winfo_children())
                if widget.winfo_class() == "TFrame":
                    self.assertTrue(widget.cget("style"), f"pestaña {index}: TFrame sin estilo")

    def test_log_viewer_reads_only_the_tail_of_a_big_file(self):
        self.logs.mkdir(parents=True, exist_ok=True)
        target = self.logs / "zero_ui.log"
        target.write_text(
            "".join(f"2026-11-30 10:00:00 evento {index}\n" for index in range(40000)),
            encoding="utf-8", newline="\n",
        )
        viewer = zero_chat.LogViewer(self.root)
        self.addCleanup(viewer._close)
        content = viewer.text.get("1.0", "end-1c")
        self.assertIn("evento 39999", content)
        self.assertNotIn("evento 0\n", content)
        self.assertLessEqual(len(content.splitlines()), viewer.MAX_LINES)

    def test_log_viewer_reads_and_filters(self):
        self.logs.mkdir(parents=True, exist_ok=True)
        (self.logs / "zero_ui.log").write_text(
            "2026-11-30 10:00:00 overlay mostrado\n2026-11-30 10:00:01 servidor listo\n",
            encoding="utf-8",
        )
        viewer = zero_chat.LogViewer(self.root)
        self.addCleanup(viewer._close)
        content = viewer.text.get("1.0", "end")
        self.assertIn("servidor listo", content)
        viewer.filter.set("overlay")
        viewer.refresh()
        content = viewer.text.get("1.0", "end")
        self.assertIn("overlay mostrado", content)
        self.assertNotIn("servidor listo", content)

    def test_handsfree_toggle_saves_and_notifies(self):
        applied = mock.Mock()
        window = zero_chat.SettingsWindow(self.root, on_handsfree=applied)
        self.addCleanup(window.window.destroy)
        window._ensure_tab("calibration")

        window.handsfree.set(True)
        window._toggle_handsfree(window.handsfree)

        self.assertTrue(app_settings.handsfree())
        applied.assert_called_once_with(True)
        self.assertIn("Manos libres activado", window.status.get())

        window.handsfree.set(False)
        window._toggle_handsfree(window.handsfree)

        self.assertFalse(app_settings.handsfree())
        self.assertEqual(applied.call_args.args, (False,))

    def test_handsfree_checkbox_follows_a_change_made_by_voice(self):
        window = zero_chat.SettingsWindow(self.root)
        self.addCleanup(window.window.destroy)
        window._ensure_tab("calibration")
        window.handsfree.set(True)

        window.sync_handsfree(False)

        self.assertFalse(window.handsfree.get())

    def test_data_tab_groups_backup_history_and_activity(self):
        window = zero_chat.SettingsWindow(self.root)
        self.addCleanup(window.window.destroy)

        def labels_of(key):
            window._ensure_tab(key)
            self.root.update()
            panel = window._tab_pages[key].content
            found = []

            def walk(widget):
                for child in widget.winfo_children():
                    text = ""
                    try:
                        text = child.cget("text")
                    except tk.TclError:
                        pass
                    if text:
                        found.append(text)
                    walk(child)

            walk(panel)
            return found

        data = labels_of("data")
        general = labels_of("general")

        for expected in ("Copia de seguridad", "Conversaciones", "Actividad",
                         "Exportar ajustes…", "Importar ajustes…", "Ver historial…"):
            self.assertIn(expected, data)
        self.assertIn("Actualizaciones", general)
        for moved in ("Copia de seguridad", "Conversaciones", "Actividad"):
            self.assertNotIn(moved, general)

    def test_all_tabs_fit_at_the_minimum_width(self):
        from tkinter import font as tkfont

        window = zero_chat.SettingsWindow(self.root)
        self.addCleanup(window.window.destroy)
        labels = [window.tabs.tab(index, "text") for index in range(len(window.tabs.tabs()))]
        text = sum(tkfont.nametofont("TkDefaultFont").measure(label) for label in labels)

        self.assertEqual(labels, ["Comandos de voz", "Panel de voz", "Colores", "General",
                                  "Reproductor", "Datos", "Calibración de voz", "Ventanas"])
        # 690 px de ventana menos márgenes; cada pestaña añade 22 px de relleno.
        self.assertLess(text + 22 * len(labels), 660)

    def test_profile_name_field_and_save_button_are_easy_to_tell_apart(self):
        from tkinter import ttk

        window = zero_chat.SettingsWindow(self.root, on_restart=lambda: None)
        self.addCleanup(window.window.destroy)
        window._ensure_tab("colors")
        self.root.update()

        style = ttk.Style(self.root)
        self.assertNotEqual(style.lookup("Zero.TEntry", "fieldbackground"),
                            style.lookup("Zero.TButton", "background"))
        self.assertNotEqual(style.lookup("Zero.TEntry", "bordercolor"),
                            style.lookup("Zero.TEntry", "bordercolor", ["focus"]))
        self.assertEqual(str(window.save_color_button.cget("style")), "Primary.Zero.TButton")

    def test_enter_in_the_profile_field_saves_the_profile(self):
        import core.ui_theme as ui_theme

        colors_path = Path(self._temp.name) / "colors-v1.json"
        patcher = mock.patch.object(ui_theme, "COLOR_PATH", colors_path)
        patcher.start()
        self.addCleanup(patcher.stop)

        window = zero_chat.SettingsWindow(self.root, on_restart=lambda: None)
        self.addCleanup(window.window.destroy)
        window.tabs.select(2)
        self.root.update()

        def walk(widget):
            for child in widget.winfo_children():
                yield child
                yield from walk(child)

        field = next(widget for widget in walk(window._tab_pages["colors"].content)
                     if widget.winfo_class() == "TEntry")
        field.focus_force()
        self.root.update()
        field.delete(0, "end")
        field.insert(0, "Perfil de prueba")
        field.event_generate("<Return>")
        self.root.update()

        profiles, _active = ui_theme.color_profiles()
        self.assertIn("Perfil de prueba", profiles)
        self.assertIn("Perfil de prueba", window.status.get())

    def test_chat_history_toggle_is_saved(self):
        window = zero_chat.SettingsWindow(self.root)
        self.addCleanup(window.window.destroy)
        window._ensure_tab("data")
        self.assertTrue(window.chat_history.get())

        window.chat_history.set(False)
        window._toggle_chat_history()

        self.assertFalse(app_settings.chat_history_enabled())
        self.assertIn("ya no guarda", window.status.get())


class RestartTests(unittest.TestCase):
    def test_restart_marks_the_request_and_closes_the_chat(self):
        chat = mock.Mock(_restart_requested=False)
        zero_chat.ZeroChat._restart(chat)
        self.assertTrue(chat._restart_requested)
        chat.root.destroy.assert_called_once_with()

    def test_restart_preserves_the_launch_arguments_and_uses_the_launcher(self):
        with (
            mock.patch.object(zero_chat, "launcher_python", return_value=Path("pyw.exe")),
            mock.patch.object(zero_chat, "BASE_DIR", Path("C:/Zero")),
            mock.patch.object(zero_chat.sys, "argv", ["zero_chat.py", "--background"]),
            mock.patch.object(zero_chat.subprocess, "Popen") as spawn,
        ):
            zero_chat.launch_zero_overlay()
        command = spawn.call_args.args[0]
        self.assertEqual(command[0], "pyw.exe")
        self.assertEqual(Path(command[1]), Path("C:/Zero/zero_chat.py"))
        self.assertEqual(command[2:], ["--background"])

    def test_launcher_prefers_venv313_then_venv312_then_venv(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            legacy = base / "venv" / "Scripts" / "pythonw.exe"
            py312 = base / "venv312" / "Scripts" / "pythonw.exe"
            py313 = base / "venv313" / "Scripts" / "pythonw.exe"
            for path in (legacy, py312, py313):
                path.parent.mkdir(parents=True)
                path.write_bytes(b"")
            with mock.patch.object(zero_chat, "BASE_DIR", base):
                self.assertEqual(zero_chat.launcher_python(), py313)
                py313.unlink()
                self.assertEqual(zero_chat.launcher_python(), py312)
                py312.unlink()
                self.assertEqual(zero_chat.launcher_python(), legacy)


if __name__ == "__main__":
    unittest.main()
