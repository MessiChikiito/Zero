"""Favoritos de los navegadores instalados.

ZERO necesita reconocer «abre <nombre del favorito>» y abrirlo en el Opera
real del usuario (con sus cookies), no en un perfil automatizado. Este módulo
lee los archivos Bookmarks de Chromium/Opera/Edge/Brave, sin dependencias y
sin abrir ningún navegador.
"""

from __future__ import annotations

import json
import os
import re
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path
from typing import Iterator

_HTTP_PREFIXES = ("http://", "https://")

# (base, subcarpeta) de cada producto; se expanden con variables de entorno.
_BROWSER_ROOTS = (
    ("APPDATA", "Opera Software/Opera GX Stable"),
    ("APPDATA", "Opera Software/Opera Stable"),
    ("LOCALAPPDATA", "Google/Chrome/User Data"),
    ("LOCALAPPDATA", "Microsoft/Edge/User Data"),
    ("LOCALAPPDATA", "BraveSoftware/Brave-Browser/User Data"),
)

_cache: dict[str, str] | None = None
_bar_cache: dict[str, str] | None = None


def normalize(text: str) -> str:
    """Minúsculas sin tildes ni puntuación, para comparar nombres."""
    decomposed = unicodedata.normalize("NFD", text or "")
    plain = "".join(c for c in decomposed if unicodedata.category(c) != "Mn").lower()
    plain = re.sub(r"[^a-z0-9ñ]+", " ", plain)
    return " ".join(plain.split())


def bookmark_files() -> list[Path]:
    override = os.getenv("ZERO_BOOKMARKS_FILE")
    if override:
        return [Path(part) for part in override.split(os.pathsep) if part and Path(part).is_file()]

    files: list[Path] = []
    for env, suffix in _BROWSER_ROOTS:
        base = os.getenv(env)
        if not base:
            continue
        root = Path(base) / suffix
        if not root.is_dir():
            continue
        direct = root / "Bookmarks"
        if direct.is_file():
            files.append(direct)
        try:
            # Opera guarda los suyos en <perfil>\Default\Bookmarks; Chrome en
            # <perfil>\Default o <perfil>\Profile N.
            files.extend(path for path in root.glob("*/Bookmarks") if path.is_file())
        except OSError:
            continue
    return files


def _url_nodes(node, *, bar_only: bool) -> Iterator[tuple[str, str]]:
    if not isinstance(node, dict):
        return
    if node.get("type") == "url":
        name = str(node.get("name") or "").strip()
        url = str(node.get("url") or "").strip()
        if name and url.startswith(_HTTP_PREFIXES):
            yield name, url
        return
    children = node.get("children")
    if isinstance(children, list):
        for child in children:
            yield from _url_nodes(child, bar_only=bar_only)


def _read(path: Path, *, bar_only: bool) -> Iterator[tuple[str, str]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig", errors="replace"))
    except (OSError, ValueError):
        return
    roots = data.get("roots") if isinstance(data, dict) else None
    if not isinstance(roots, dict):
        return
    if bar_only:
        yield from _url_nodes(roots.get("bookmark_bar"), bar_only=True)
        return
    for root in roots.values():
        yield from _url_nodes(root, bar_only=False)


def _index(*, bar_only: bool) -> dict[str, str]:
    index: dict[str, str] = {}
    for path in bookmark_files():
        for name, url in _read(path, bar_only=bar_only):
            key = normalize(name)
            if key:
                index.setdefault(key, url)
    return index


def load_bookmarks() -> dict[str, str]:
    """Todos los favoritos: nombre normalizado -> URL."""
    global _cache
    if _cache is None:
        _cache = _index(bar_only=False)
    return _cache


def load_bar_bookmarks() -> dict[str, str]:
    """Solo la barra de favoritos (la que el usuario ve siempre)."""
    global _bar_cache
    if _bar_cache is None:
        _bar_cache = _index(bar_only=True)
    return _bar_cache


def refresh() -> None:
    global _cache, _bar_cache
    _cache = None
    _bar_cache = None


def find_bookmark(name: str, *, exact_only: bool = False) -> str | None:
    """URL del favorito cuyo nombre coincide con lo dicho (exacto o difuso)."""
    key = normalize(name)
    if not key or len(key) < 2:
        return None
    catalog = load_bookmarks()
    if not catalog:
        return None
    if key in catalog:
        return catalog[key]
    if exact_only:
        return None

    best_key, best_score = None, 0.0
    for candidate in catalog:
        if key == candidate or key in candidate.split() or candidate.startswith(key):
            score = 0.97
        else:
            score = SequenceMatcher(None, key, candidate).ratio()
        if score > best_score:
            best_key, best_score = candidate, score
    return catalog[best_key] if best_key and best_score >= 0.86 else None


def bar_names(limit: int = 160) -> list[str]:
    """Nombres de la barra de favoritos, para la gramática de voz."""
    names = sorted(load_bar_bookmarks())
    return names[:limit]


def name_for_url(url: str) -> str | None:
    """Nombre legible del favorito que apunta a esa URL (para la interfaz)."""
    target = (url or "").strip().rstrip("/").lower()
    if not target.startswith(_HTTP_PREFIXES):
        return None
    for path in bookmark_files():
        for name, candidate in _read(path, bar_only=False):
            if candidate.rstrip("/").lower() == target:
                return name
    return None
