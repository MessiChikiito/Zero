"""Diagnóstico de la instalación de Zero: `zero.bat doctor`."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

BASE_DIR = Path(__file__).resolve().parent.parent
API_URL = os.getenv("ZERO_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
OLLAMA_URL = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
PACKAGES = {
    "fastapi": "fastapi", "uvicorn": "uvicorn", "httpx": "httpx", "python-dotenv": "dotenv",
    "pydantic": "pydantic", "pydantic-settings": "pydantic_settings", "pillow": "PIL",
    "pyautogui": "pyautogui", "pygetwindow": "pygetwindow", "playwright": "playwright",
    "ytmusicapi": "ytmusicapi", "python-docx": "docx", "numpy": "numpy",
    "opencv-python": "cv2", "sounddevice": "sounddevice", "moonshine-voice": "moonshine_voice",
}


class Check(NamedTuple):
    status: str  # ok | warn | fail
    label: str
    detail: str


def _check_python() -> Check:
    version = ".".join(map(str, sys.version_info[:3]))
    if sys.version_info < (3, 11):
        return Check("fail", "Python", f"{version} es demasiado antiguo (hace falta 3.11 o más)")
    if "venv313" not in str(sys.executable).lower():
        return Check("warn", "Python", f"{version} · {sys.executable} (Zero espera venv313)")
    return Check("ok", "Python", f"{version} · {sys.executable}")


def _check_files(base_dir: Path) -> list[Check]:
    checks = []
    for name, label in (("zero_chat.py", "Programa principal"), ("requirements.txt", "Dependencias"),
                        ("zero.bat", "Lanzador")):
        found = (base_dir / name).is_file()
        checks.append(Check("ok" if found else "fail", label, name if found else f"falta {name}"))
    env = base_dir / ".env"
    if not env.is_file():
        checks.append(Check("warn", "Archivo .env", "no existe; copia .env.example"))
    else:
        try:
            text = env.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            checks.append(Check("warn", "Archivo .env", f"no se pudo leer: {exc}"))
        else:
            empty = [line.split("=")[0].strip() for line in text.splitlines()
                     if "=" in line and not line.strip().startswith("#")
                     and not line.split("=", 1)[1].strip()]
            checks.append(Check("warn" if empty else "ok", "Archivo .env",
                                f"vacías: {', '.join(empty)}" if empty else "claves con valor"))
    return checks


def _check_packages() -> Check:
    from importlib import metadata

    missing, count = [], 0
    for distribution, module in PACKAGES.items():
        try:
            metadata.version(distribution)
            count += 1
        except metadata.PackageNotFoundError:
            missing.append(module)
    if missing:
        return Check("fail", "Dependencias", f"faltan: {', '.join(missing)} · pip install -r requirements.txt")
    return Check("ok", "Dependencias", f"{count} instaladas")


def _check_folder() -> Check:
    folder = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Zero"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        probe = folder / ".doctor-probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as exc:
        return Check("fail", "Carpeta de ajustes", f"{folder} no se puede escribir: {exc}")
    files = len(list(folder.glob("*.json")))
    return Check("ok", "Carpeta de ajustes", f"{folder} · {files} archivos de ajustes")


def _check_logs(base_dir: Path) -> Check:
    folder = base_dir / "logs"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        total = sum(file.stat().st_size for file in folder.glob("*.log"))
    except OSError as exc:
        return Check("fail", "Registros", f"{folder} no se puede usar: {exc}")
    return Check("ok", "Registros", f"{total / 1_048_576:.1f} MB en {folder.name}")


def _http_json(url, timeout=2.0):
    import urllib.request

    with urllib.request.urlopen(url, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8", "replace"))


def _check_api() -> Check:
    try:
        health = _http_json(f"{API_URL}/health")
    except Exception as exc:
        return Check("warn", "API local", f"{API_URL} no responde ({type(exc).__name__}); ábrela con zero.bat")
    detail = health.get("health") if isinstance(health.get("health"), dict) else {}
    bad = [name for name, value in detail.items() if "OK" not in str(value).upper()]
    if bad:
        return Check("warn", "API local", f"{API_URL} · revisar: {', '.join(bad)}")
    return Check("ok", "API local", f"{API_URL} · {len(detail)} servicios activos")


def _check_ollama() -> Check:
    try:
        tags = _http_json(f"{OLLAMA_URL}/api/tags")
    except Exception as exc:
        return Check("warn", "Ollama", f"{OLLAMA_URL} no responde ({type(exc).__name__})")
    models = [item.get("name", "") for item in tags.get("models", [])]
    wanted = os.getenv("OLLAMA_MODEL") or os.getenv("PRIMARY_MODEL") or ""
    if wanted and wanted not in models:
        return Check("warn", "Ollama", f"{len(models)} modelos, falta {wanted} (ollama pull {wanted})")
    return Check("ok", "Ollama", f"{len(models)} modelos instalados")


def _check_microphone() -> Check:
    try:
        import sounddevice

        inputs = [device for device in sounddevice.query_devices() if device["max_input_channels"] > 0]
    except Exception as exc:
        return Check("warn", "Micrófono", f"no se pudo consultar: {type(exc).__name__}")
    if not inputs:
        return Check("fail", "Micrófono", "Windows no reporta ninguna entrada")
    names = ", ".join(str(device["name"]).strip()[:32] for device in inputs[:3])
    return Check("ok", "Micrófono", f"{len(inputs)} entradas · {names}")


def _check_task() -> Check:
    try:
        result = subprocess.run(
            ["schtasks", "/query", "/tn", "Zero", "/fo", "list"],
            capture_output=True, text=True, timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return Check("warn", "Inicio con Windows", f"no se pudo consultar: {type(exc).__name__}")
    if result.returncode != 0:
        return Check("warn", "Inicio con Windows",
                     "la tarea «Zero» no existe (Configuración → Iniciar con Windows)")
    state = ""
    for line in result.stdout.splitlines():
        if line.lower().startswith(("status", "estado")):
            state = line.split(":", 1)[-1].strip()
    healthy = state.lower() in {"ready", "listo", "running", "en ejecución", ""}
    return Check("ok" if healthy else "warn", "Inicio con Windows", f"tarea «Zero» {state or 'registrada'}")


def _check_instance() -> Check:
    if os.name != "nt":
        return Check("ok", "Instancia", "no aplica fuera de Windows")
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    mutex = kernel32.CreateMutexW(None, False, r"Local\ZeroOverlayInstance")
    error = ctypes.get_last_error()
    if mutex:
        kernel32.CloseHandle(mutex)
    return Check("ok" if error == 183 else "warn", "Instancia",
                 "Zero está abierto" if error == 183 else "Zero no está ejecutándose ahora")


def run_checks(base_dir: Path | None = None) -> list[Check]:
    base = Path(base_dir or BASE_DIR)
    return [_check_python(), *_check_files(base), _check_packages(), _check_folder(), _check_logs(base),
            _check_api(), _check_ollama(), _check_microphone(), _check_task(), _check_instance()]


MARKS = {"ok": "[ OK ]", "warn": "[AVISO]", "fail": "[FALLA]"}


def render(checks) -> str:
    lines = ["Zero · diagnóstico", ""]
    for check in checks:
        lines.append(f"{MARKS.get(check.status, '[ ? ]')} {check.label}: {check.detail}")
    failures = sum(1 for check in checks if check.status == "fail")
    warnings = sum(1 for check in checks if check.status == "warn")
    lines.append("")
    if failures:
        lines.append(f"{failures} problemas graves y {warnings} avisos.")
    elif warnings:
        lines.append(f"Todo lo esencial funciona, con {warnings} avisos.")
    else:
        lines.append("Todo en orden.")
    return "\n".join(lines)


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    checks = run_checks()
    print(render(checks))
    return 1 if any(check.status == "fail" for check in checks) else 0


if __name__ == "__main__":
    raise SystemExit(main())
