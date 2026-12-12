"""Copia de seguridad de los ajustes de Zero en un único archivo ZIP."""

from __future__ import annotations

import json
import os
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

CONFIG_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Zero"
MANIFEST = "zero-ajustes.json"
BUNDLE_VERSION = 1
BACKUP_DIR = "backups"

SECTIONS = {
    "settings": ("settings-v1.json",),
    "voice": ("voice-settings-v1.json",),
    "colors": ("colors-v1.json",),
    "calibration": (
        "acoustic-commands-v1.json",
        "wake-profile-v1.npy",
        "wake-profile-low-v1.npy",
        "wake-profile-high-v1.npy",
    ),
    "discord": ("discord-tas-v1.json",),
    "tas": ("tas-sequences-v1.json",),
    "profiles": ("profiles-v1.json",),
}
SECTION_LABELS = {
    "settings": "Preferencias",
    "voice": "Frases y atajos de voz",
    "colors": "Perfiles de color",
    "calibration": "Calibración de voz",
    "discord": "Puntos TAS de Discord",
    "tas": "Secuencias TAS",
    "profiles": "Perfiles por app",
}

_KNOWN = {name: section for section, names in SECTIONS.items() for name in names}


class BundleError(RuntimeError):
    """El archivo no es una copia de ajustes válida."""


def _wanted(sections=None) -> dict[str, str]:
    if sections is None:
        return dict(_KNOWN)
    unknown = set(sections) - set(SECTIONS)
    if unknown:
        raise BundleError(f"Sección desconocida: {', '.join(sorted(unknown))}.")
    return {name: section for name, section in _KNOWN.items() if section in sections}


def _timestamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def export_bundle(destination, *, sections=None, base_dir=None) -> dict:
    """Guarda en `destination` los archivos existentes de las secciones pedidas."""
    base = Path(base_dir or CONFIG_DIR)
    destination = Path(destination)
    wanted = _wanted(sections)
    included = {name for name in wanted if (base / name).is_file()}
    if not included:
        raise BundleError("No hay ajustes que exportar en este equipo.")
    manifest = {
        "app": "zero",
        "version": BUNDLE_VERSION,
        "created": datetime.now().isoformat(timespec="seconds"),
        "sections": sorted({wanted[name] for name in included}),
        "files": sorted(included),
    }
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        temporary = Path(temp) / destination.name
        with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as bundle:
            for name in sorted(included):
                bundle.write(base / name, arcname=name)
            bundle.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=2))
        temporary.replace(destination)
    return manifest


def read_manifest(source) -> dict:
    try:
        with zipfile.ZipFile(source) as bundle:
            data = json.loads(bundle.read(MANIFEST).decode("utf-8"))
    except (zipfile.BadZipFile, KeyError, ValueError, OSError) as exc:
        raise BundleError("El archivo no es una copia de ajustes de Zero.") from exc
    if not isinstance(data, dict) or data.get("app") != "zero":
        raise BundleError("El archivo no es una copia de ajustes de Zero.")
    if data.get("version") != BUNDLE_VERSION:
        raise BundleError("La copia pertenece a otra versión de Zero.")
    files = data.get("files")
    if not isinstance(files, list) or not all(name in _KNOWN for name in files):
        raise BundleError("La copia contiene archivos desconocidos.")
    return data


def backup_current(base_dir=None, *, sections=None) -> Path | None:
    """Guarda un ZIP con los ajustes actuales antes de importar otros."""
    base = Path(base_dir or CONFIG_DIR)
    target = base / BACKUP_DIR / f"Zero-antes-de-importar-{_timestamp()}.zip"
    try:
        export_bundle(target, sections=sections, base_dir=base)
    except BundleError:
        return None
    except OSError:
        return None
    return target


def import_bundle(source, *, sections=None, base_dir=None, backup=True) -> dict:
    """Restaura las secciones pedidas; devuelve el manifiesto y lo importado."""
    base = Path(base_dir or CONFIG_DIR)
    manifest = read_manifest(source)
    wanted = _wanted(sections)
    available = [name for name in manifest["files"] if name in wanted]
    if not available:
        raise BundleError("La copia no trae los ajustes seleccionados.")
    saved = backup_current(base, sections=sections) if backup else None
    base.mkdir(parents=True, exist_ok=True)
    imported = []
    try:
        with zipfile.ZipFile(source) as bundle:
            for name in available:
                data = bundle.read(name)
                with tempfile.NamedTemporaryFile(dir=base, delete=False) as handle:
                    handle.write(data)
                    temporary = Path(handle.name)
                try:
                    temporary.replace(base / name)
                finally:
                    temporary.unlink(missing_ok=True)
                imported.append(name)
    except (zipfile.BadZipFile, KeyError, OSError) as exc:
        raise BundleError("No pude leer la copia de ajustes.") from exc
    return {"manifest": manifest, "imported": imported, "backup": saved}
