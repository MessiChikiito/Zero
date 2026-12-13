"""Metadatos de la sesión multimedia que Windows tiene seleccionada."""

import base64
import io
import json
import os
import subprocess
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
from typing import NamedTuple

from PIL import Image

# `MediaWatcher.next` lo devuelve cuando pasó el tiempo sin novedades.
NO_UPDATE = object()


class MediaPlayback(NamedTuple):
    title: str
    details: str
    cover: Image.Image | None = None
    source: str = ""
    playback: str = ""
    position: float = 0.0
    duration: float = 0.0
    artist: str = ""
    album: str = ""

    @property
    def playing(self):
        return self.playback.casefold() == "playing"


def _media_command(*args):
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    return [str(powershell), "-NoProfile", "-NonInteractive", "-File", str(Path(__file__).with_suffix(".ps1")), *args]


class PlaybackPeak:
    """Mide el pico de la salida multimedia mientras la sesión seleccionada reproduce."""

    def __init__(self, source):
        self._playing = False
        self._meter = None
        self._watch = None
        if os.name != "nt" or not source:
            return
        try:
            self._watch = subprocess.Popen(
                _media_command("-WatchSource", source), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                text=True, encoding="utf-8", creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except OSError:
            return
        Thread(target=self._read_status, args=(self._watch,), daemon=True).start()

    def _read_status(self, watch):
        with watch.stdout:
            for status in watch.stdout:
                if self._watch is not watch:
                    break
                self._playing = status.strip() == "playing"
        self._playing = False
        watch.wait()

    def sample(self):
        if not self._playing:
            return 0.0
        try:
            from comtypes import CLSCTX_ALL, COMError
            from pycaw.pycaw import AudioUtilities, EDataFlow, ERole, IAudioMeterInformation
        except ImportError:
            return 0.0
        try:
            if self._meter is None:
                enumerator = AudioUtilities.GetDeviceEnumerator()
                endpoint = enumerator.GetDefaultAudioEndpoint(EDataFlow.eRender.value, ERole.eMultimedia.value)
                self._meter = endpoint.Activate(IAudioMeterInformation._iid_, CLSCTX_ALL, None).QueryInterface(
                    IAudioMeterInformation)
            return self._meter.GetPeakValue()
        except (COMError, OSError):
            self._meter = None
            return 0.0

    def close(self):
        watch, self._watch = self._watch, None
        self._playing = False
        self._meter = None
        if watch is not None:
            try:
                watch.terminate()
            except OSError:
                pass


def _cover_image(encoded):
    if not encoded:
        return None
    try:
        with Image.open(io.BytesIO(base64.b64decode(encoded, validate=True))) as image:
            image.thumbnail((300, 300))
            return image.convert("RGBA")
    except (ValueError, OSError, Image.DecompressionBombError):
        return None


def _seconds(value):
    return float(value) if type(value) in {int, float} and 0 < value else 0.0


def _playback(data, *, cover=True):
    if data is None:
        return MediaPlayback("Multimedia", "Windows no tiene una sesión multimedia activa.")
    title = (data["title"] or "").strip() or "Contenido sin título"
    details = dict.fromkeys(value.strip() for value in
                            (data.get("artist"), data.get("album"), data.get("subtitle"))
                            if value and value.strip())
    details.pop(title, None)
    source = data.get("source") or ""
    if not details and source:
        details["Opera GX" if source.startswith("OperaSoftware.OperaGX") else source] = None
    if data.get("playback") == "Paused":
        details["En pausa"] = None
    return MediaPlayback(
        title, " · ".join(details), _cover_image(data.get("cover")) if cover else None, source,
        data.get("playback") or "", _seconds(data.get("position")), _seconds(data.get("duration")),
        (data.get("artist") or "").strip(), (data.get("album") or "").strip(),
    )


def now_playing(*, cover=True):
    if os.name != "nt":
        return MediaPlayback("Multimedia", "La consulta de reproducción está disponible en Windows.")
    result = subprocess.run(
        _media_command(*(() if cover else ("-NoCover",))),
        capture_output=True, encoding="utf-8", errors="replace", timeout=8,
        creationflags=subprocess.CREATE_NO_WINDOW, check=True,
    )
    return _playback(json.loads(result.stdout), cover=cover)


class MediaWatcher:
    """Avisa en cuanto Windows cambia de pista, con un solo proceso abierto."""

    def __init__(self):
        self._process = None
        self._updates = Queue()
        if os.name != "nt":
            return
        try:
            self._process = subprocess.Popen(
                _media_command("-Watch"), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                text=True, encoding="utf-8", errors="replace",
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except OSError:
            return
        Thread(target=self._read, args=(self._process,), daemon=True).start()

    def _read(self, process):
        with process.stdout:
            for line in process.stdout:
                line = line.strip()
                try:
                    data = json.loads(line)
                except ValueError:
                    continue
                self._updates.put(None if data is None else _playback(data, cover=False))
        # El proceso terminó: se trata como sesión cerrada.
        self._updates.put(None)

    def next(self, timeout=1.0):
        try:
            return self._updates.get(timeout=timeout)
        except Empty:
            return NO_UPDATE

    def drain(self):
        """Última novedad pendiente sin esperar; NO_UPDATE si no hay ninguna."""
        latest = NO_UPDATE
        while True:
            try:
                latest = self._updates.get_nowait()
            except Empty:
                return latest

    @property
    def alive(self):
        return self._process is not None and self._process.poll() is None

    def close(self):
        process, self._process = self._process, None
        if process is not None:
            try:
                process.terminate()
                process.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                pass
