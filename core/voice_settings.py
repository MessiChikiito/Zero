"""Preferencias locales para el reconocimiento de voz."""

from __future__ import annotations

import json
import os
import re
import tempfile
from functools import lru_cache
from pathlib import Path

from core.hud_settings import DISPLAY_PREFIX

PATH = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Zero" / "voice-settings-v1.json"


@lru_cache(maxsize=4)
def _load(path: Path, mtime: int, size: int):
    try:
        if size > 128_000:
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {}
        aliases = data.get("aliases")
        monitor = data.get("wake_monitor")
        if not isinstance(monitor, str) or not (
            monitor == "primary" or re.fullmatch(re.escape(DISPLAY_PREFIX) + r"[0-9]{1,5}", monitor)
        ):
            monitor = "any"
        return {
            "trace": data.get("trace") if type(data.get("trace")) is bool else None,
            "acoustic_only": data.get("acoustic_only") is not False,
            "wake_monitor": monitor,
            "push_to_talk": data.get("push_to_talk") if isinstance(data.get("push_to_talk"), str) else "",
            "aliases": {
                command: tuple(phrase for phrase in phrases if isinstance(phrase, str))
                for command, phrases in aliases.items() if isinstance(phrases, list)
            } if isinstance(aliases, dict) else {},
        }
    except (OSError, ValueError):
        return {}


def read_settings():
    try:
        info = PATH.stat()
        data = _load(PATH, info.st_mtime_ns, info.st_size)
    except OSError:
        data = {}
    return {
        "trace": data.get("trace"),
        "aliases": dict(data.get("aliases", {})),
        "acoustic_only": data.get("acoustic_only", True),
        "wake_monitor": data.get("wake_monitor", "any"),
        "push_to_talk": data.get("push_to_talk", ""),
    }


def save_settings(data):
    PATH.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=PATH.parent, mode="w", encoding="utf-8", delete=False) as file:
        json.dump(data, file, ensure_ascii=False, indent=2)
        temporary = Path(file.name)
    try:
        temporary.replace(PATH)
    finally:
        temporary.unlink(missing_ok=True)
    _load.cache_clear()
