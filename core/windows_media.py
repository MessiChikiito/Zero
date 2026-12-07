"""Metadatos de la sesión multimedia que Windows tiene seleccionada."""

import base64
import io
import json
import os
import subprocess
from pathlib import Path
from threading import Thread
from typing import NamedTuple

from PIL import Image


class MediaPlayback(NamedTuple):
    title: str
    details: str
    cover: Image.Image | None = None
    source: str = ""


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


def now_playing():
    if os.name != "nt":
        return MediaPlayback("Multimedia", "La consulta de reproducción está disponible en Windows.")
    result = subprocess.run(
        _media_command(),
        capture_output=True, encoding="utf-8", errors="replace", timeout=8,
        creationflags=subprocess.CREATE_NO_WINDOW, check=True,
    )
    data = json.loads(result.stdout)
    if data is None:
        return MediaPlayback("Multimedia", "Windows no tiene una sesión multimedia activa.")

    title = (data["title"] or "").strip() or "Contenido sin título"
    metadata = dict.fromkeys(value.strip() for value in
                             (data["artist"], data["album"], data["subtitle"]) if value and value.strip())
    metadata.pop(title, None)
    if not metadata and data["source"]:
        source = data["source"]
        metadata["Opera GX" if source.startswith("OperaSoftware.OperaGX") else source] = None
    if data["playback"] == "Paused":
        metadata["En pausa"] = None
    return MediaPlayback(title, " · ".join(metadata), _cover_image(data["cover"]), data["source"] or "")
