"""Tarjeta de Discord con lo que Zero detecta que está sonando.

Discord no acepta imágenes en memoria: la portada grande tiene que ser una URL
pública. Se busca la carátula por artista y título en catálogos abiertos y, si
no aparece, la tarjeta se publica solo con texto.
"""

from __future__ import annotations

import asyncio
import os
import re
import threading
import time
import unicodedata
from collections import OrderedDict
from typing import NamedTuple

import httpx

from core import discord_rpc, zero_media
from core.windows_media import NO_UPDATE, MediaPlayback

_zero_state = zero_media.state
zero_browser_track = zero_media.track

LISTENING = 2
_LIMIT = 128
_CACHE_TTL = 6 * 3600
_MISS_TTL = 600
_CACHE_SIZE = 64
_UA = {"User-Agent": "Zero/1.0"}
_DEFAULT_WATCHER = object()


class Artwork(NamedTuple):
    image: str = ""
    link: str = ""


class _Sent(NamedTuple):
    key: tuple
    position: float
    tick: float
    artwork: Artwork
    activity: dict
    sent_at: float


def _text(value, limit=_LIMIT):
    value = " ".join(str(value or "").split())
    return value[:limit].strip()


def _normalized(value):
    value = unicodedata.normalize("NFKD", str(value or ""))
    value = "".join(char for char in value if not unicodedata.combining(char))
    return " ".join(re.findall(r"[0-9a-z]+", value.casefold()))


def _matches(title, artist, candidate):
    wanted, found = _normalized(title), _normalized(candidate.get("title"))
    if not wanted or not found:
        return False
    if wanted != found and wanted not in found and found not in wanted:
        return False
    if not artist:
        return True
    wanted_artist, found_artist = _normalized(artist), _normalized(candidate.get("artist"))
    return not found_artist or wanted_artist in found_artist or found_artist in wanted_artist


def _public_url(value):
    value = value.strip() if isinstance(value, str) else ""
    return value if value.startswith("https://") and " " not in value else ""


_ART_SIZE = re.compile(r"=w\d+-h\d+")


def _zero_browser(title, _artist):
    """Carátula y enlace exactos cuando Zero reproduce la pista en su navegador."""
    state = _zero_state()
    if not state or not state.get("playing"):
        return None
    if not _matches(title, "", {"title": state.get("title")}):
        return None
    art = _public_url(state.get("art"))
    # El reproductor usa una miniatura pequeña; el mismo CDN sirve 544 px.
    return Artwork(_ART_SIZE.sub("=w544-h544", art) if art else "", zero_media.link(state))


def _itunes(title, artist):
    response = httpx.get(
        "https://itunes.apple.com/search",
        params={"term": " ".join(part for part in (title, artist) if part), "entity": "song", "limit": 8},
        headers=_UA, timeout=5, follow_redirects=True,
    )
    response.raise_for_status()
    payload = response.json()
    results = payload.get("results") if isinstance(payload, dict) else None
    for item in results if isinstance(results, list) else ():
        if not isinstance(item, dict):
            continue
        candidate = {"title": item.get("trackName"), "artist": item.get("artistName")}
        if not _matches(title, artist, candidate):
            continue
        art = _public_url(item.get("artworkUrl100"))
        if art:
            # Apple sirve cualquier tamaño cambiando el sufijo del CDN.
            return Artwork(re.sub(r"/\d+x\d+bb\.(?:jpg|png)$", "/600x600bb.jpg", art))
    return None


def _deezer(title, artist):
    response = httpx.get(
        "https://api.deezer.com/search",
        params={"q": " ".join(part for part in (title, artist) if part), "limit": 8},
        headers=_UA, timeout=5, follow_redirects=True,
    )
    response.raise_for_status()
    payload = response.json()
    results = payload.get("data") if isinstance(payload, dict) else None
    for item in results if isinstance(results, list) else ():
        if not isinstance(item, dict):
            continue
        album = item.get("album") if isinstance(item.get("album"), dict) else {}
        candidate = {"title": item.get("title"), "artist": (item.get("artist") or {}).get("name")}
        if not _matches(title, artist, candidate):
            continue
        art = _public_url(album.get("cover_xl")) or _public_url(album.get("cover_big"))
        if art:
            return Artwork(art)
    return None


class CoverArt:
    """Carátula pública de una pista, memorizada por artista y título."""

    def __init__(self, providers=None):
        self._providers = providers if providers is not None else (_zero_browser, _itunes, _deezer)
        self._cache = OrderedDict()

    def cover(self, title, artist):
        key = (_normalized(title), _normalized(artist))
        cached = self._cache.get(key)
        if cached is not None:
            self._cache.move_to_end(key)
            if cached[1] > time.monotonic():
                return cached[0]
        artwork = Artwork()
        for provider in self._providers:
            try:
                found = provider(title, artist)
            except (httpx.HTTPError, OSError, ValueError, TypeError, AttributeError):
                found = None
            if isinstance(found, str):
                found = Artwork(found)
            if found is not None:
                artwork = Artwork(artwork.image or found.image, artwork.link or found.link)
            if artwork.image:
                break
        self._cache[key] = (artwork, time.monotonic() + (_CACHE_TTL if artwork.image else _MISS_TTL))
        while len(self._cache) > _CACHE_SIZE:
            self._cache.popitem(last=False)
        return artwork


def activity_for(track, *, art="", link="", now=None):
    """Actividad de Discord (tipo «escuchando») para la pista actual."""
    title = _text(track.title)
    if len(title) < 2:
        return None
    now = time.time() if now is None else now
    state = _text(track.details) or "En Zero"
    activity = {"type": LISTENING, "details": title, "state": state, "instance": False}
    assets = {}
    if track.album:
        assets["large_text"] = _text(track.album)
    if art:
        assets["large_image"] = art
    if assets:
        activity["assets"] = assets
    if link:
        activity["details_url"] = link[:512]
    duration = track.duration if track.duration > 0 else 0.0
    position = min(track.position, duration) if duration else track.position
    if track.playing:
        start = round(now - max(position, 0.0))
        activity["timestamps"] = {"start": start}
        if duration:
            activity["timestamps"]["end"] = start + round(duration)
    return activity


def _active(track):
    return (isinstance(track, MediaPlayback) and bool(track.title)
            and track.playback.casefold() in {"playing", "paused"})


def _key(track):
    return (track.title, track.details, track.playback)


def _artist(track):
    if track.artist:
        return track.artist
    # La tarjeta muestra «artista · álbum» cuando la sesión no separa los campos.
    return track.details.partition(" · ")[0]


class DiscordPresence:
    """Publica lo que suena mientras Zero está abierto y lo retira al cerrar."""

    def __init__(self, client_id, *, read=None, catalog=None, watcher=_DEFAULT_WATCHER, interval=5.0,
                 idle_interval=15.0, retry=25.0, settle=0.8, min_gap=2.0, keep_alive=25.0, grace=4.0,
                 log=None, connect=None):
        self.client_id = client_id
        self._read = read or zero_browser_track
        self._catalog = catalog or CoverArt()
        if watcher is _DEFAULT_WATCHER:
            # Solo el reproductor de Zero: no se escucha la sesión global de Windows.
            watcher = None
        self._watcher = watcher
        self._interval = interval
        self._idle_interval = idle_interval
        self._retry = retry
        self._settle = settle
        self._min_gap = min_gap
        self._keep_alive = keep_alive
        self._grace = grace
        self._log = log
        self._connect = connect or discord_rpc._connect
        self._stop = threading.Event()
        self._thread = None
        self._last_report = ""

    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive()

    def start(self):
        if self.running:
            return False
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="zero-discord-presence", daemon=True)
        self._thread.start()
        return True

    def stop(self):
        thread, self._thread = self._thread, None
        self._stop.set()
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=3)

    def _report(self, message):
        if self._log is None or message == self._last_report:
            return
        self._last_report = message
        if message:
            self._log(message)

    def _run(self):
        while not self._stop.is_set():
            try:
                asyncio.run(self._serve())
            except (discord_rpc.DiscordRPCError, asyncio.IncompleteReadError, asyncio.TimeoutError,
                    OSError, ValueError) as exc:
                self._report(f"Presencia de Discord: {exc}")
            except Exception as exc:  # pragma: no cover - el hilo no debe morir en silencio
                self._report(f"Presencia de Discord: error inesperado ({type(exc).__name__})")
            if self._stop.wait(self._retry):
                break

    async def _serve(self):
        async with self._connect(self.client_id) as rpc:
            self._last_report = ""
            try:
                await self._loop(rpc)
            finally:
                try:
                    await rpc.command("SET_ACTIVITY", {"pid": os.getpid(), "activity": None})
                except (discord_rpc.DiscordRPCError, asyncio.IncompleteReadError, asyncio.TimeoutError, OSError):
                    pass

    async def _loop(self, rpc):
        sent = None
        watcher = None
        try:
            while not self._stop.is_set():
                if watcher is None:
                    watcher = self._open_watcher()
                    if watcher is None:
                        # Sin proceso vigía: sondeo clásico, más lento.
                        sent = await self._poll(rpc, sent)
                        continue
                update = await asyncio.to_thread(watcher.next, 1.0)
                if update is NO_UPDATE:
                    if watcher.alive:
                        sent = await self._refresh(rpc, sent)
                        continue
                    watcher.close()
                    watcher = None
                    if await asyncio.to_thread(self._stop.wait, min(1.0, self._interval)):
                        break
                    continue
                if update is None or not _active(update):
                    if sent is None:
                        continue
                    # Entre dos canciones Windows puede cerrar la sesión un par de
                    # segundos: se mantiene la tarjeta anterior hasta ver si sigue.
                    await asyncio.sleep(self._grace)
                    drained = watcher.drain()
                    update = None if drained is NO_UPDATE else drained
                    if update is None or not _active(update):
                        await rpc.command("SET_ACTIVITY", {"pid": os.getpid(), "activity": None})
                        sent = None
                        continue
                    sent = await self._publish(rpc, update, sent)
                    continue
                if sent is not None and sent.key == _key(update):
                    sent = await self._publish(rpc, update, sent)
                    continue
                # Al saltar canciones llegan varias pistas seguidas: se espera a que
                # se estabilice para no saturar los límites de Discord.
                await asyncio.sleep(self._settle)
                drained = watcher.drain()
                if drained is not NO_UPDATE:
                    update = drained
                if update is None or not _active(update):
                    if sent is not None:
                        await rpc.command("SET_ACTIVITY", {"pid": os.getpid(), "activity": None})
                        sent = None
                    continue
                gap = self._min_gap - (time.monotonic() - sent.sent_at) if sent is not None else 0.0
                if gap > 0:
                    await asyncio.sleep(min(gap, self._min_gap))
                sent = await self._publish(rpc, update, sent)
        finally:
            if watcher is not None:
                watcher.close()

    async def _poll(self, rpc, sent):
        try:
            track = await asyncio.to_thread(self._read)
        except Exception:
            # Un fallo al consultar Windows no debe cerrar la presencia.
            track = None
        if _active(track):
            sent = await self._publish(rpc, track, sent)
        elif sent is not None:
            await rpc.command("SET_ACTIVITY", {"pid": os.getpid(), "activity": None})
            sent = None
        await asyncio.to_thread(self._stop.wait, self._interval if sent else self._idle_interval)
        return sent

    def _open_watcher(self):
        if self._watcher is None:
            return None
        try:
            watcher = self._watcher()
        except OSError:
            return None
        return watcher if watcher.alive else None

    async def _publish(self, rpc, track, sent=None):
        key = _key(track)
        same = sent is not None and sent.key == key
        if same:
            elapsed = time.monotonic() - sent.tick if track.playing else 0.0
            timestamps = sent.activity.get("timestamps") or {}
            # Si la duración llegó después del primer envío, la actividad se
            # quedó sin «end» y Discord no dibuja la barra. Hay que reenviarla
            # con los timestamps completos aunque la pista sea la misma.
            progress_changed = (track.playing
                                and bool(track.duration) != ("end" in timestamps))
            if not progress_changed and abs(track.position - (sent.position + elapsed)) <= 4:
                return await self._refresh(rpc, sent)
            artwork = sent.artwork
        else:
            artwork = await asyncio.to_thread(self._catalog.cover, track.title, _artist(track))
        activity = activity_for(track, art=artwork.image, link=artwork.link)
        await rpc.command("SET_ACTIVITY", {"pid": os.getpid(), "activity": activity})
        if activity is not None:
            origin = ""
            if not artwork.image:
                origin = " (sin portada)"
            elif artwork.link:
                origin = " (enlace y carátula de YouTube Music)"
            elif any(host in artwork.image for host in ("googleusercontent.com", "ggpht.com", "ytimg.com")):
                origin = " (carátula de YouTube Music)"
            self._report(f"Discord: escuchando «{activity['details']}»{origin}")
        tick = time.monotonic()
        return _Sent(key, track.position, tick, artwork, activity, tick)

    async def _refresh(self, rpc, sent):
        """Reenvía la actividad cada cierto tiempo: Discord descarta las viejas."""
        if sent is None or time.monotonic() - sent.sent_at < self._keep_alive:
            return sent
        await rpc.command("SET_ACTIVITY", {"pid": os.getpid(), "activity": sent.activity})
        return sent._replace(sent_at=time.monotonic())
