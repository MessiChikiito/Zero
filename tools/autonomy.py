"""Control de autonomía: interruptor de emergencia y auditoría."""

import ctypes
import ctypes.wintypes
import threading
import time
from pathlib import Path
from typing import Optional

from config import settings

LOG_PATH = Path("logs") / "autonomy.log"
STOP_HOTKEY = "Ctrl+Shift+F8"
_stop_event = threading.Event()
_started_at: Optional[float] = None
_hotkey_ready = False
_lock = threading.Lock()


def audit(action: str, detail: str = "") -> None:
    try:
        LOG_PATH.parent.mkdir(exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as handle:
            handle.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {action} {detail}\n")
    except OSError:
        pass


def begin(task: str = "") -> None:
    global _started_at
    _stop_event.clear()
    _started_at = time.monotonic()
    audit("AUTONOMY_START", task[:200])


def end() -> None:
    global _started_at
    elapsed = round(time.monotonic() - _started_at, 1) if _started_at else 0
    _started_at = None
    audit("AUTONOMY_END", f"{elapsed}s")


def stop(reason: str = "manual") -> None:
    _stop_event.set()
    audit("AUTONOMY_STOP", reason)


def stopped() -> bool:
    return _stop_event.is_set()


def elapsed() -> float:
    return time.monotonic() - _started_at if _started_at else 0.0


def budget_exceeded() -> bool:
    return elapsed() > settings.control_autonomy_seconds


def install_stop_hotkey() -> bool:
    """Registra la parada global de tareas autónomas."""
    global _hotkey_ready
    with _lock:
        if _hotkey_ready:
            return True
        ready = threading.Event()
        registered = False

        def listen() -> None:
            nonlocal registered
            try:
                user32 = ctypes.windll.user32
                mods = 0x0002 | 0x0004 | 0x4000  # Ctrl, Shift, sin repeticiones
                registered = bool(user32.RegisterHotKey(None, 2, mods, 0x77))  # VK_F8
                if not registered:
                    audit("HOTKEY_UNAVAILABLE", STOP_HOTKEY)
            except Exception as exc:
                audit("HOTKEY_ERROR", str(exc))
            finally:
                ready.set()

            if not registered:
                return
            message = ctypes.wintypes.MSG()
            try:
                while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
                    if message.message == 0x0312 and message.wParam == 2:
                        stop(f"hotkey {STOP_HOTKEY}")
            finally:
                user32.UnregisterHotKey(None, 2)

        threading.Thread(target=listen, name="zero-stop-hotkey", daemon=True).start()
        ready.wait()
        _hotkey_ready = registered
        if registered:
            audit("HOTKEY_READY", STOP_HOTKEY)
        return registered
