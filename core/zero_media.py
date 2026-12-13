"""Lo que reproduce el navegador propio de Zero, nunca la sesión de otros programas."""

from __future__ import annotations

import json
import re
from typing import NamedTuple

from core.windows_media import MediaPlayback

_VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
_ART_SIZE = re.compile(r"=w\d+-h\d+")


class Playback(NamedTuple):
    track: MediaPlayback
    art: str = ""
    link: str = ""


def state() -> dict | None:
    """Estado del reproductor de Zero; None si el navegador no está abierto."""
    try:
        from core.zero_browser import zero_browser

        message, status = zero_browser.request("now")
    except Exception:
        return None
    if status != "current" or not message:
        return None
    try:
        value = json.loads(message)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def link(value: dict) -> str:
    video_id = value.get("id")
    return (f"https://music.youtube.com/watch?v={video_id}"
            if isinstance(video_id, str) and _VIDEO_ID.fullmatch(video_id) else "")


def playback() -> Playback | None:
    value = state()
    if not value:
        return None
    playing = bool(value.get("playing"))
    paused = bool(value.get("paused"))
    if not (playing or paused):
        return None
    title = " ".join(str(value.get("title") or "").split())
    if not title:
        return None
    artist = " ".join(str(value.get("artist") or "").split())

    def number(item):
        return float(item) if type(item) in {int, float} and item > 0 else 0.0

    track = MediaPlayback(
        title, artist, source="Zero", playback="Playing" if playing else "Paused",
        position=number(value.get("position")), duration=number(value.get("duration")),
        artist=artist,
    )
    art = value.get("art")
    public_art = art.strip() if isinstance(art, str) and art.strip().startswith("https://") else ""
    return Playback(track, public_art, link(value))


def track() -> MediaPlayback | None:
    found = playback()
    return found.track if found else None


def cover(url, size=(300, 300)):
    """Carátula del reproductor de Zero, a la resolución de la tarjeta del HUD."""
    if not url:
        return None
    from core.music_search import fetch_cover

    # El reproductor usa una miniatura pequeña; el mismo CDN sirve 544 px.
    return fetch_cover(_ART_SIZE.sub("=w544-h544", url), size)
