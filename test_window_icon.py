import sys
import unittest
from unittest.mock import MagicMock, Mock, call, patch

from core import window_icon


class WindowIconTests(unittest.TestCase):
    def tearDown(self):
        window_icon._icon = None
        window_icon._form_icon = None

    def test_tk_icon_is_applied_and_becomes_the_default(self):
        window, icon = Mock(), Mock()
        icon.exists.return_value = True
        with patch.object(window_icon, "ICON_PATH", icon):
            window_icon.apply_tk_icon(window)
        path = str(icon)
        self.assertEqual(window.iconbitmap.call_args_list, [call(path), call(default=path)])

    def test_app_user_model_id_keeps_zero_separate_from_python(self):
        shell32 = Mock()
        windll = Mock(shell32=shell32)
        with (
            patch.object(window_icon.os, "name", "nt"),
            patch.object(window_icon.ctypes, "windll", windll, create=True),
            patch.object(window_icon, "register_app_user_model_id") as register,
        ):
            window_icon.set_app_user_model_id()
        shell32.SetCurrentProcessExplicitAppUserModelID.assert_called_once_with(window_icon.APP_ID)
        register.assert_called_once_with(window_icon.APP_ID)

    def test_app_user_model_id_registers_the_zero_icon_for_the_taskbar(self):
        key = Mock()
        fake_winreg = MagicMock(HKEY_CURRENT_USER="HKCU", REG_SZ=1)
        fake_winreg.CreateKey.return_value.__enter__.return_value = key
        icon = Mock()
        icon.exists.return_value = True
        with (
            patch.dict(sys.modules, {"winreg": fake_winreg}),
            patch.object(window_icon, "ICON_PATH", icon),
            patch.object(window_icon.os, "name", "nt"),
        ):
            window_icon.register_app_user_model_id()
        fake_winreg.CreateKey.assert_called_once_with(
            "HKCU", rf"Software\Classes\AppUserModelId\{window_icon.APP_ID}",
        )
        fake_winreg.SetValueEx.assert_any_call(key, "DisplayName", 0, 1, "Zero")
        fake_winreg.SetValueEx.assert_any_call(key, "IconUri", 0, 1, str(icon))

    def test_hwnd_icon_sets_the_big_and_small_taskbar_icons(self):
        with (
            patch.object(window_icon.os, "name", "nt"),
            patch("win32gui.LoadImage", return_value=42) as load,
            patch("win32gui.SendMessage") as send,
        ):
            window_icon.apply_window_icon(1234)
        load.assert_called_once()
        self.assertEqual([item.args[2] for item in send.call_args_list], [1, 0, 2])
        self.assertTrue(all(item.args[0] == 1234 and item.args[3] == 42 for item in send.call_args_list))


if __name__ == "__main__":
    unittest.main()
