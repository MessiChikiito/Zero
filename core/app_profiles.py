"""Perfiles por aplicación: volumen del sistema y silencio de Zero según la app activa."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

CONFIG_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Zero"
PATH = CONFIG_DIR / "profiles-v1.json"
MAX_PROFILES = 20


def _clean(profile) -> dict | None:
    if not isinstance(profile, dict):
        return None
    exe = str(profile.get("exe") or "").strip().lower()
    if not exe:
        return None
    volume = profile.get("volume")
    if type(volume) is not int or not 0 <= volume <= 100:
        volume = None
    return {
        "exe": exe[:80],
        "label": (str(profile.get("label") or exe).strip() or exe)[:60],
        "volume": volume,
        "quiet": bool(profile.get("quiet", False)),
    }


def load() -> list[dict]:
    try:
        data = json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    raw = data.get("profiles") if isinstance(data, dict) else data
    if not isinstance(raw, list):
        return []
    profiles = [profile for profile in map(_clean, raw) if profile]
    return profiles[:MAX_PROFILES]


def save(profiles) -> None:
    cleaned = [profile for profile in map(_clean, profiles or ()) if profile][:MAX_PROFILES]
    PATH.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=PATH.parent, mode="w", encoding="utf-8", delete=False) as file:
        json.dump({"profiles": cleaned}, file, ensure_ascii=False, indent=2)
        temporary = Path(file.name)
    try:
        temporary.replace(PATH)
    finally:
        temporary.unlink(missing_ok=True)


def match(exe, profiles) -> dict | None:
    wanted = str(exe or "").strip().lower()
    if not wanted:
        return None
    return next((profile for profile in profiles if profile["exe"] == wanted), None)


def foreground_process() -> str:
    """Nombre del ejecutable de la ventana activa, en minúsculas."""
    if os.name != "nt":
        return ""
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return ""
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return ""
        handle = kernel32.OpenProcess(0x1000, False, pid.value)  # QUERY_LIMITED_INFORMATION
        if not handle:
            return ""
        try:
            size = wintypes.DWORD(1024)
            buffer = ctypes.create_unicode_buffer(size.value)
            if not kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
                return ""
            return Path(buffer.value).name.lower()
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        return ""


def _endpoint_volume():
    """Interfaz de volumen general del dispositivo de salida predeterminado."""
    from ctypes import POINTER, cast

    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import AudioUtilities, EDataFlow, ERole, IAudioEndpointVolume

    enumerator = AudioUtilities.GetDeviceEnumerator()
    endpoint = enumerator.GetDefaultAudioEndpoint(EDataFlow.eRender.value, ERole.eMultimedia.value)
    return cast(endpoint.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None),
                POINTER(IAudioEndpointVolume))


def set_volume(percent: int) -> bool:
    """Cambia el volumen general del sistema; True si lo consiguió."""
    try:
        volume = _endpoint_volume()
        volume.SetMasterVolumeLevelScalar(max(0.0, min(1.0, percent / 100)), None)
        if percent > 0:
            volume.SetMute(0, None)
        return True
    except Exception:
        return False


def read_volume() -> int | None:
    try:
        return round(_endpoint_volume().GetMasterVolumeLevelScalar() * 100)
    except Exception:
        return None
