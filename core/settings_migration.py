"""Recupera la configuración que el Python de Microsoft Store guardaba virtualizada.

Los procesos empaquetados de la Store redirigen ``%LOCALAPPDATA%`` a
``Packages\\<paquete>\\LocalCache\\Local``. Al ejecutar Zero con un Python normal
esos ajustes quedan en la ruta antigua, así que se copian una sola vez.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from pathlib import Path

CONFIG_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Zero"
MARKER = "store-migration-v1.done"
VOICE_SETTINGS = "voice-settings-v1.json"
_VOICE_DEFAULTS = {
    "trace": None, "aliases": {}, "acoustic_only": True, "wake_monitor": "any", "push_to_talk": "",
}


def store_config_dirs():
    if os.name != "nt":
        return []
    packages = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Packages"
    try:
        found = sorted(packages.glob("PythonSoftwareFoundation.Python.*/LocalCache/Local/Zero"))
    except OSError:
        return []
    return [path for path in found if path.is_dir()]


def _write_json(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        temporary = Path(stream.name)
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _merge_voice_settings(destination, source):
    try:
        current = json.loads(destination.read_text(encoding="utf-8"))
        legacy = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(current, dict) or not isinstance(legacy, dict):
        return False
    merged = dict(legacy)
    for key, value in current.items():
        # Los valores nuevos solo mandan si el usuario los cambió de verdad.
        if value != _VOICE_DEFAULTS.get(key):
            merged[key] = value
    merged["aliases"] = {**legacy.get("aliases", {}), **current.get("aliases", {})}
    try:
        _write_json(destination, merged)
    except OSError:
        return False
    return True


def migrate_store_settings(target=None, sources=None):
    """Copia una vez los ajustes antiguos; nunca pisa los archivos ya existentes."""
    target = Path(target or CONFIG_DIR)
    if sources is None:
        sources = store_config_dirs()
    sources = [Path(source) for source in sources]
    if not sources or (target / MARKER).exists():
        return False
    migrated = False
    for source in sources:
        try:
            files = [item for item in source.iterdir() if item.is_file()]
        except OSError:
            continue
        for item in files:
            destination = target / item.name
            try:
                target.mkdir(parents=True, exist_ok=True)
                if not destination.exists():
                    shutil.copy2(item, destination)
                    migrated = True
                elif item.name == VOICE_SETTINGS:
                    migrated |= _merge_voice_settings(destination, item)
            except OSError:
                continue
    try:
        (target / MARKER).write_text("ok", encoding="utf-8")
    except OSError:
        pass
    return migrated
