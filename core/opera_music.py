"""Enlace local con la extensión de Opera que reproduce YouTube Music en tu ventana."""

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
from concurrent.futures import Future, TimeoutError
from pathlib import Path
from queue import Empty, Queue


_SOURCE = Path(__file__).resolve().parents[1] / "integrations" / "opera_music"
# Fuera de AppData: el Python de la Store redirige AppData\Local a un contenedor
# que Explorer no ve en la misma ruta y Opera no podría cargar la extensión.
EXTENSION_DIR = Path.home() / "Zero" / "opera-music"
_CONNECTION = EXTENSION_DIR / "connection.js"
_PORT = 49627
NO_EXTENSION = ("Instala la extensión de Zero en tu Opera desde «Calibrar voz → "
                "Instalar en Opera» y repite la orden.")


def stage_extension():
    _copy_extension(EXTENSION_DIR)
    if not _CONNECTION.exists():
        config = {"port": _PORT, "token": secrets.token_urlsafe(32)}
        with _CONNECTION.open("x", encoding="utf-8") as stream:
            stream.write(f"globalThis.zeroConnection = {json.dumps(config)};\n")
    return EXTENSION_DIR


def _copy_extension(folder):
    folder.mkdir(parents=True, exist_ok=True)
    for source in _SOURCE.iterdir():
        contents = source.read_bytes()
        destination = folder / source.name
        if not destination.exists() or destination.read_bytes() != contents:
            destination.write_bytes(contents)


def _extension_origin():
    manifest = json.loads((_SOURCE / "manifest.json").read_text(encoding="utf-8"))
    fingerprint = hashlib.sha256(base64.b64decode(manifest["key"])).hexdigest()[:32]
    return "chrome-extension://" + fingerprint.translate(str.maketrans("0123456789abcdef", "abcdefghijklmnop"))


def install_extension():
    """Prepara la extensión y abre la carpeta que hay que cargar en Opera."""
    stage_extension()
    if os.name == "nt":
        os.startfile(str(EXTENSION_DIR))
    return EXTENSION_DIR


class OperaMusicBridge:
    def __init__(self):
        self._peer = None
        self._ready = threading.Condition()
        self._server = None
        self._start_lock = threading.Lock()
        self._commands = threading.Lock()

    @property
    def connected(self):
        with self._ready:
            return self._peer is not None

    def start(self):
        from websockets.sync.server import serve

        with self._start_lock:
            if self._server is not None:
                return
            stage_extension()
            source = _CONNECTION.read_text(encoding="utf-8")
            self._token = json.loads(source.split("=", 1)[1].strip().removesuffix(";"))["token"]
            server = serve(self._browser, "127.0.0.1", _PORT, origins=[_extension_origin()],
                           max_size=8192, open_timeout=4, close_timeout=2)
            self._server = server
            threading.Thread(target=server.serve_forever, name="zero-opera-music", daemon=True).start()

    def _browser(self, connection):
        from websockets.exceptions import ConnectionClosed

        work = Queue()
        pending = None
        try:
            hello = json.loads(connection.recv(timeout=4))
            token = hello.get("token", "") if isinstance(hello, dict) else ""
            if not isinstance(token, str) or not hmac.compare_digest(token, self._token):
                connection.close(code=1008)
                return
            with self._ready:
                self._peer = work
                self._ready.notify_all()
            while True:
                try:
                    request, pending = work.get(timeout=12)
                except Empty:
                    connection.send('{"type":"heartbeat"}')
                    continue
                if not pending.set_running_or_notify_cancel():
                    pending = None
                    continue
                connection.send(json.dumps(request, ensure_ascii=False))
                reply = json.loads(connection.recv(timeout=68))
                if not isinstance(reply, dict):
                    raise ValueError("Respuesta inválida de Opera.")
                pending.set_result(reply)
                pending = None
        except (ConnectionClosed, ValueError, TimeoutError):
            if pending is not None:
                pending.set_result({"error": "Opera se desconectó antes de confirmar la reproducción."})
        finally:
            with self._ready:
                if self._peer is work:
                    self._peer = None
                    self._ready.notify_all()

    def play(self, query):
        queries = [query] if isinstance(query, str) else [str(item) for item in query if str(item).strip()]
        # `query` mantiene compatible la extensión que aún no se haya recargado.
        reply = self._request({"type": "play", "queries": queries, "query": queries[0] if queries else ""})
        title = reply.get("title")
        if reply.get("playing") is True and isinstance(title, str) and title.strip():
            return f"Reproduciendo {title.strip()}.", "verified"
        return str(reply.get("error", "YouTube Music no confirmó la reproducción.")), "error"

    def pause(self):
        return self._control("pause")

    def resume(self):
        return self._control("resume")

    def show(self):
        reply = self._request({"type": "show"})
        if reply.get("shown") is True:
            return "Abrí YouTube Music en tu ventana de Opera.", "verified"
        return str(reply.get("error", "No pude abrir YouTube Music en Opera.")), "error"

    def skip(self, direction):
        if direction not in {"next", "previous"}:
            raise ValueError("Dirección de la cola no válida.")
        return self._control(direction)

    def control(self, action):
        """Usa la pestaña activa o delega el control multimedia a Windows."""
        if action not in {"pause", "resume", "next", "previous"}:
            raise ValueError("Control de reproducción desconocido.")
        return self._control(action, system_fallback=True)

    def _control(self, action, *, system_fallback=False):
        request = {"type": action}
        if system_fallback:
            request["preferActiveSession"] = True
        reply = self._request(request)
        if system_fallback and (reply.get("systemFallback") is True or reply.get("error") == NO_EXTENSION):
            return _send_media_key(action)
        if action == "pause" and reply.get("paused") is True:
            return "Pausé YouTube Music.", "verified"
        if action == "resume" and reply.get("playing") is True:
            return "Reanudé YouTube Music.", "verified"
        title = reply.get("title")
        if reply.get("changed") is True and isinstance(title, str) and title.strip():
            return f"En la cola de YouTube Music: {title.strip()}.", "verified"
        failure = {
            "pause": "la pausa",
            "resume": "la reproducción",
            "next": "el cambio de canción",
            "previous": "el cambio de canción",
        }[action]
        return str(reply.get("error", f"YouTube Music no confirmó {failure}.")), "error"

    def _request(self, request):
        self.start()
        with self._commands:
            with self._ready:
                peer = self._peer
            if peer is None:
                return {"error": NO_EXTENSION}
            return self._send(peer, request)

    @staticmethod
    def _send(peer, request, timeout=70):
        answer = Future()
        peer.put((request, answer))
        try:
            return answer.result(timeout=timeout)
        except TimeoutError:
            answer.cancel()
            return {"error": "Opera tardó demasiado en confirmar YouTube Music."}


def _send_media_key(action):
    if os.name != "nt":
        return "El control multimedia del sistema está disponible en Windows.", "error"

    import win32api
    import win32con

    key, label = {
        "pause": (win32con.VK_MEDIA_PLAY_PAUSE, "Reproducir/Pausar"),
        "resume": (win32con.VK_MEDIA_PLAY_PAUSE, "Reproducir/Pausar"),
        "next": (win32con.VK_MEDIA_NEXT_TRACK, "Siguiente"),
        "previous": (win32con.VK_MEDIA_PREV_TRACK, "Anterior"),
    }[action]
    win32api.keybd_event(key, 0, win32con.KEYEVENTF_EXTENDEDKEY, 0)
    win32api.keybd_event(key, 0, win32con.KEYEVENTF_EXTENDEDKEY | win32con.KEYEVENTF_KEYUP, 0)
    return f"Envié {label} al control multimedia de Windows.", "sent"


music_bridge = OperaMusicBridge()
