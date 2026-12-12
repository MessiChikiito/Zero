import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools import autostart


def make_base(root: Path, envs=("venv313",)) -> Path:
    for name in envs:
        scripts = root / name / "Scripts"
        scripts.mkdir(parents=True)
        (scripts / "pythonw.exe").write_bytes(b"")
    (root / "zero_chat.py").write_text("", encoding="utf-8")
    return root


class LaunchCommandTests(unittest.TestCase):
    def test_prefers_venv313_and_builds_the_task_command(self):
        with tempfile.TemporaryDirectory() as temp:
            base = make_base(Path(temp), ("venv", "venv312", "venv313"))

            exe, arguments, workdir = autostart.launch_command(base)

            self.assertEqual(Path(exe), base / "venv313" / "Scripts" / "pythonw.exe")
            self.assertIn(str(base / "zero_chat.py"), arguments)
            self.assertIn("--background", arguments)
            self.assertEqual(Path(workdir), base)

    def test_falls_back_to_the_named_environments_in_order(self):
        with tempfile.TemporaryDirectory() as temp:
            base = make_base(Path(temp), ("venv",))
            self.assertEqual(Path(autostart.launch_command(base)[0]),
                             base / "venv" / "Scripts" / "pythonw.exe")

    def test_without_environments_uses_the_current_interpreter(self):
        with tempfile.TemporaryDirectory() as temp:
            base = make_base(Path(temp), ())
            self.assertEqual(Path(autostart.launch_command(base)[0]), Path(autostart.sys.executable))


class TaskTests(unittest.TestCase):
    def test_paths_are_quoted_for_powershell(self):
        self.assertEqual(autostart._ps_quote("C:\\O'Brien"), "'C:\\O''Brien'")

    def test_install_registers_the_task_with_the_launcher(self):
        with tempfile.TemporaryDirectory() as temp:
            base = make_base(Path(temp))
            with mock.patch.object(autostart, "_run_powershell", return_value="") as run:
                exe, arguments, _workdir = autostart.install(base)

        script = run.call_args.args[0]
        self.assertIn("Register-ScheduledTask", script)
        self.assertIn(autostart._ps_quote(exe), script)
        self.assertIn("--background", script)
        self.assertIn("-AtLogOn", script)

    def test_status_accepts_the_current_launcher(self):
        with tempfile.TemporaryDirectory() as temp:
            base = make_base(Path(temp))
            exe, arguments, workdir = autostart.launch_command(base)
            with mock.patch.object(autostart, "_run_powershell",
                                   return_value=f"Ready|{exe}|{arguments}|{workdir}"):
                info = autostart.status(base)
        self.assertEqual(info, {"installed": True, "state": "Ready", "current": True})

    def test_status_flags_another_python_as_outdated(self):
        with tempfile.TemporaryDirectory() as temp:
            base = make_base(Path(temp))
            _exe, arguments, workdir = autostart.launch_command(base)
            current = f"Ready|C:\\otro\\pythonw.exe|{arguments}|{workdir}"
            with mock.patch.object(autostart, "_run_powershell", return_value=current):
                info = autostart.status(base)
        self.assertTrue(info["installed"])
        self.assertFalse(info["current"])

    def test_missing_task_is_reported(self):
        with mock.patch.object(autostart, "_run_powershell", return_value="missing"):
            self.assertEqual(autostart.status(),
                             {"installed": False, "state": "", "current": False})

    def test_remove_does_nothing_when_there_is_no_task(self):
        with mock.patch.object(autostart, "_run_powershell", return_value="missing") as run:
            autostart.remove()
        self.assertEqual(run.call_count, 1)

    def test_remove_unregisters_an_existing_task(self):
        with (
            mock.patch.object(autostart, "status", return_value={"installed": True, "state": "Ready",
                                                                 "current": True}),
            mock.patch.object(autostart, "_run_powershell", return_value="") as run,
        ):
            autostart.remove()
        self.assertIn("Unregister-ScheduledTask", run.call_args.args[0])

    def test_powershell_errors_become_autostart_errors(self):
        with mock.patch("subprocess.run") as run:
            run.return_value = mock.Mock(returncode=1, stderr="Acceso denegado", stdout="")
            with self.assertRaisesRegex(autostart.AutostartError, "Acceso denegado"):
                autostart._run_powershell("Get-ScheduledTask")

    def test_shortcuts_live_on_the_desktop_and_the_start_menu(self):
        paths = autostart.shortcut_paths()
        self.assertEqual([path.name for path in paths], ["Zero.lnk", "Zero.lnk"])
        self.assertIn("Desktop", str(paths[0]))
        self.assertIn("Start Menu", str(paths[1]))

    def test_shortcuts_are_created_with_powershell(self):
        with tempfile.TemporaryDirectory() as temp:
            base = make_base(Path(temp))
            with mock.patch.object(autostart, "_run_powershell", return_value="") as run:
                created = autostart.create_shortcuts(base)
        script = run.call_args.args[0]
        self.assertIn("CreateShortcut", script)
        self.assertIn("TargetPath", script)
        self.assertIn(autostart._ps_quote(autostart.shortcut_paths()[0]), script)
        self.assertEqual(created, autostart.shortcut_paths())

    def test_install_command_creates_shortcuts_unless_disabled(self):
        with (
            mock.patch.object(autostart, "install", return_value=("exe", "-B script", "cwd")),
            mock.patch.object(autostart, "create_shortcuts", return_value=[]) as shortcuts,
        ):
            self.assertEqual(autostart.main(["install"]), 0)
            self.assertEqual(autostart.main(["install", "--no-shortcuts"]), 0)
        self.assertEqual(shortcuts.call_count, 1)

    def test_unknown_command_returns_usage_error(self):
        with mock.patch("builtins.print"):
            self.assertEqual(autostart.main(["otra-cosa"]), 2)


if __name__ == "__main__":
    unittest.main()
