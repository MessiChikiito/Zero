"""Autoarranque administrado de Zero: tarea de Windows y accesos directos."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
TASK_NAME = "Zero"
PYTHON_ENVS = ("venv313", "venv312", "venv")
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class AutostartError(RuntimeError):
    """Windows no pudo crear o consultar el inicio automático."""


def launcher(base_dir=None) -> Path:
    """pythonw.exe del entorno de Zero, con el mismo orden que zero.bat."""
    base = Path(base_dir or BASE_DIR)
    for name in PYTHON_ENVS:
        candidate = base / name / "Scripts" / "pythonw.exe"
        if candidate.exists():
            return candidate
    return Path(sys.executable)


def launch_command(base_dir=None) -> tuple[str, str, str]:
    """(ejecutable, argumentos, carpeta de trabajo) de la tarea programada."""
    base = Path(base_dir or BASE_DIR)
    return str(launcher(base)), f'-B "{base / "zero_chat.py"}" --background', str(base)


def _ps_quote(value) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def _run_powershell(script: str) -> str:
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, encoding="utf-8", errors="replace", timeout=60,
            creationflags=_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise AutostartError(f"No pude ejecutar PowerShell: {exc}") from None
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip().splitlines()
        raise AutostartError(detail[-1] if detail else "Windows rechazó la tarea de inicio.")
    return result.stdout.strip()


def install(base_dir=None) -> tuple[str, str, str]:
    """Registra la tarea al iniciar sesión y devuelve el comando usado."""
    exe, arguments, workdir = launch_command(base_dir)
    script = (
        f"$action = New-ScheduledTaskAction -Execute {_ps_quote(exe)} "
        f"-Argument {_ps_quote(arguments)} -WorkingDirectory {_ps_quote(workdir)}; "
        f"$trigger = New-ScheduledTaskTrigger -AtLogOn -User \"$env:USERDOMAIN\\$env:USERNAME\"; "
        f"$principal = New-ScheduledTaskPrincipal -UserId \"$env:USERDOMAIN\\$env:USERNAME\" "
        f"-LogonType Interactive -RunLevel Limited; "
        "$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries "
        "-DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero); "
        f"Register-ScheduledTask -TaskName {_ps_quote(TASK_NAME)} -Action $action -Trigger $trigger "
        "-Principal $principal -Settings $settings -Force | Out-Null"
    )
    _run_powershell(script)
    return exe, arguments, workdir


def remove() -> None:
    if not status()["installed"]:
        return
    _run_powershell(
        f"Unregister-ScheduledTask -TaskName {_ps_quote(TASK_NAME)} -Confirm:$false -ErrorAction Stop"
    )


def status(base_dir=None) -> dict:
    """Estado de la tarea: instalada, al día con este entorno y su comando."""
    output = _run_powershell(
        f"$t = Get-ScheduledTask -TaskName {_ps_quote(TASK_NAME)} -ErrorAction SilentlyContinue; "
        "if ($null -eq $t) { 'missing' } else { "
        "$a = $t.Actions[0]; "
        '"$($t.State)|$($a.Execute)|$($a.Arguments)|$($a.WorkingDirectory)" }'
    )
    if not output or output == "missing":
        return {"installed": False, "state": "", "current": False}
    parts = output.split("|")
    state = parts[0]
    exe, _arguments, workdir = launch_command(base_dir)
    script = str(Path(base_dir or BASE_DIR) / "zero_chat.py")
    same = (
        len(parts) >= 4
        and str(parts[1]).casefold() == exe.casefold()
        and parts[3].rstrip("\\").casefold() == workdir.rstrip("\\").casefold()
        and script.casefold() in parts[2].casefold()
    )
    return {"installed": True, "state": state, "current": same}


def shortcut_paths() -> list[Path]:
    home = Path(os.environ.get("USERPROFILE", Path.home()))
    appdata = Path(os.environ.get("APPDATA", home / "AppData" / "Roaming"))
    return [
        home / "Desktop" / "Zero.lnk",
        appdata / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Zero.lnk",
    ]


def create_shortcuts(base_dir=None) -> list[Path]:
    """Crea los accesos directos con PowerShell (sin COM en este proceso)."""
    base = Path(base_dir or BASE_DIR)
    exe, arguments, workdir = launch_command(base)
    icon = base / "core" / "zero.ico"
    paths = shortcut_paths()
    commands = ["$ws = New-Object -ComObject WScript.Shell;"]
    for path in paths:
        commands.append(
            f"New-Item -ItemType Directory -Force -Path (Split-Path -Parent {_ps_quote(path)}) "
            "| Out-Null;"
        )
        shortcut = (
            f"$s = $ws.CreateShortcut({_ps_quote(path)}); "
            f"$s.TargetPath = {_ps_quote(exe)}; "
            f"$s.Arguments = {_ps_quote(arguments)}; "
            f"$s.WorkingDirectory = {_ps_quote(workdir)}; "
            "$s.Description = 'Zero, asistente de escritorio'; "
        )
        if icon.exists():
            shortcut += f"$s.IconLocation = {_ps_quote(f'{icon},0')}; "
        commands.append(shortcut + "$s.Save();")
    _run_powershell(" ".join(commands))
    return paths


def remove_shortcuts() -> list[Path]:
    removed = []
    for path in shortcut_paths():
        try:
            path.unlink(missing_ok=True)
            removed.append(path)
        except OSError:
            pass
    return removed


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    command = argv[0] if argv else "status"
    try:
        if command == "install":
            exe, arguments, workdir = install()
            shortcuts = [] if "--no-shortcuts" in argv else create_shortcuts()
            print(f"Tarea «{TASK_NAME}» creada: {exe} {arguments} (cwd {workdir})")
            for path in shortcuts:
                print(f"Acceso directo: {path}")
        elif command == "remove":
            remove()
            for path in remove_shortcuts():
                print(f"Eliminado: {path}")
            print(f"Tarea «{TASK_NAME}» eliminada.")
        elif command == "status":
            info = status()
            print(f"instalada={info['installed']} estado={info['state'] or '-'} al_dia={info['current']}")
        else:
            print("Uso: autostart.py [install|remove|status]")
            return 2
    except AutostartError as exc:
        print(f"Error: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
