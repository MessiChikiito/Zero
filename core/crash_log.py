"""Volcado de fallos de Zero en logs/zero_crash.log.

Con `pythonw.exe` no hay consola: una excepción en un callback de Tk o en un hilo
desaparece sin dejar rastro. Este módulo engancha las tres vías (sys, threading y
Tk) y guarda la pila junto con las últimas acciones del usuario.
"""

from __future__ import annotations

import faulthandler
import sys
import threading
import time
import traceback
from collections import deque
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CRASH_NAME = "zero_crash.log"
MAX_BYTES = 2_000_000
MAX_SAME = 3
BREADCRUMBS = 25

_breadcrumbs: deque[str] = deque(maxlen=BREADCRUMBS)
_lock = threading.Lock()
_handle = None
_signature = None
_repeats = 0


def path(folder: Path | None = None) -> Path:
    return Path(folder or BASE_DIR) / "logs" / CRASH_NAME


def note(message) -> None:
    """Deja una migaja de pan que se guarda si Zero falla después."""
    text = " ".join(str(message).split())[:200]
    if text:
        _breadcrumbs.append(f"{time.strftime('%H:%M:%S')} {text}")


def breadcrumbs() -> list[str]:
    return list(_breadcrumbs)


def _signature_of(kind, exc_type, exc) -> str:
    tb = exc.__traceback__
    line = ""
    while tb is not None:
        line = f"{Path(tb.tb_frame.f_code.co_filename).name}:{tb.tb_lineno}"
        tb = tb.tb_next
    return f"{kind}:{exc_type.__name__}:{line}"


def _rotate(target: Path) -> None:
    try:
        if target.stat().st_size > MAX_BYTES:
            target.replace(target.with_suffix(".1.log"))
    except OSError:
        pass


def record(kind, exc_type, exc, tb=None, *, folder: Path | None = None, extra=None) -> Path | None:
    """Escribe un fallo con su pila; devuelve el archivo usado."""
    global _signature, _repeats
    signature = _signature_of(kind, exc_type, exc)
    with _lock:
        repeated = signature == _signature
        _repeats = _repeats + 1 if repeated else 1
        _signature = signature
        silent = repeated and _repeats > MAX_SAME
    target = path(folder)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        _rotate(target)
        with target.open("a", encoding="utf-8") as file:
            if silent:
                file.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} · repetido "
                           f"{_repeats} veces · {exc_type.__name__}\n")
                return target
            file.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} · {kind} · "
                       f"{threading.current_thread().name} =====\n")
            for crumb in _breadcrumbs:
                file.write(f"· {crumb}\n")
            if extra:
                for key, value in dict(extra).items():
                    file.write(f"· {key}: {value}\n")
            traceback.print_exception(exc_type, exc, tb if tb is not None else exc.__traceback__, file=file)
    except OSError:
        return None
    return target


def _hooked(exc_type, exc, tb):
    record("hilo" if threading.current_thread() is not threading.main_thread() else "excepción", exc_type, exc, tb)


def _thread_hooked(args):
    _hooked(args.exc_type, args.exc_value, args.exc_traceback)


def install(folder: Path | None = None, *, all_threads: bool = True) -> Path:
    """Activa el volcado: fallos de Python, de hilos y de Tk."""
    global _handle
    target = path(folder)
    target.parent.mkdir(parents=True, exist_ok=True)
    _rotate(target)
    if _handle is not None:
        try:
            _handle.close()
        except OSError:
            pass
    _handle = target.open("a", encoding="utf-8")
    try:
        faulthandler.enable(file=_handle, all_threads=all_threads)
    except (OSError, ValueError, RuntimeError):
        pass
    sys.excepthook = _hooked
    threading.excepthook = _thread_hooked
    note("Zero iniciado")
    try:
        with target.open("a", encoding="utf-8") as file:
            file.write(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} · Zero iniciado · "
                       f"Python {sys.version.split()[0]} ---\n")
    except OSError:
        pass
    return target


def close() -> None:
    """Cierra el archivo del volcado (lo usan las pruebas y el reinicio)."""
    global _handle
    handle, _handle = _handle, None
    if handle is not None:
        try:
            handle.close()
        except OSError:
            pass


def attach_tk(root) -> None:
    """Envía los fallos de los callbacks de Tk al mismo archivo."""
    def handler(exc_type, exc, tb):
        record("ventana", exc_type, exc, tb)

    try:
        root.report_callback_exception = handler
    except Exception:
        pass
