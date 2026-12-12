"""Registros de Zero con rotación: nunca crecen sin límite."""

from __future__ import annotations

import os
import time
from pathlib import Path

MAX_BYTES = 5 * 1024 * 1024
BACKUPS = 3
_CHECK_SECONDS = 5.0
_checked = {}


def rotate(path, *, max_bytes=MAX_BYTES, backups=BACKUPS) -> bool:
    """Mueve el registro actual a .1 y descarta los más antiguos."""
    path = Path(path)
    try:
        size = path.stat().st_size
    except OSError:
        return False
    if size < max_bytes:
        return False
    for index in range(backups, 1, -1):
        source = path.with_name(f"{path.name}.{index - 1}")
        if source.exists():
            try:
                source.replace(path.with_name(f"{path.name}.{index}"))
            except OSError:
                pass
    archive = path.with_name(f"{path.name}.1")
    try:
        if size > max_bytes * 4:
            # Archivo enorme de una versión anterior: conserva solo la cola.
            with path.open("rb") as handle:
                handle.seek(-max_bytes, os.SEEK_END)
                tail = handle.read()
            archive.write_bytes(tail)
            path.unlink()
        else:
            path.replace(archive)
    except OSError:
        return False
    return True


def append(path, line, *, max_bytes=MAX_BYTES, backups=BACKUPS) -> None:
    """Escribe una línea comprobando el tamaño cada pocos segundos."""
    path = Path(path)
    key = str(path)
    now = time.monotonic()
    if now - _checked.get(key, 0.0) >= _CHECK_SECONDS:
        _checked[key] = now
        rotate(path, max_bytes=max_bytes, backups=backups)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(line)
    except OSError:
        pass


def tail_lines(path, *, limit, max_bytes=2 * 1024 * 1024):
    """Lee solo el final del registro en vez del archivo completo."""
    path = Path(path)
    with path.open("rb") as handle:
        size = handle.seek(0, os.SEEK_END) or handle.tell()
        start = max(0, size - max_bytes)
        handle.seek(start)
        data = handle.read()
    lines = data.decode("utf-8", errors="replace").splitlines(keepends=True)
    if start and lines:
        lines = lines[1:]
    return lines[-limit:]
