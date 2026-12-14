"""Navegador de una sola página de Zero, con WebView2 bajo demanda."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import Future, TimeoutError
from pathlib import Path
from urllib.parse import parse_qs, quote_plus, urlsplit

from core.window_icon import APP_ID, apply_form_icon, set_app_user_model_id


TITLE = "Zero · Navegador"
MUSIC_HOME = "https://music.youtube.com/"
PROFILE = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Zero" / "browser-profile"
_REPLY = "ZERO_BROWSER "
_START_ACTIONS = {"show", "maximize", "play", "music"}
_BACKGROUND_ACTIONS = {"play", "music"}
# Acciones que tocan el reproductor: se ejecutan en serie para no cruzar
# resultados de JavaScript. Mostrar la ventana no espera a ninguna de ellas.
_SERIAL_ACTIONS = {"play", "music", "pause", "resume", "next", "previous", "volume_up",
                   "volume_down", "volume"}
_TIMEOUTS = {"play": 85, "music": 85, "resume": 85, "maximize": 25, "show": 25, "now": 4,
             "seek": 6, "skip": 6, "shuffle": 6, "like": 6}
# La X del navegador lo oculta; solo el cierre desde Zero termina el proceso.
_allow_close = False

_RANDOM_TRACK = """(() => {
    const seen = new Set();
    const ids = [];
    for (const link of document.querySelectorAll('a[href*="watch?"]')) {
        const match = /[?&]v=([A-Za-z0-9_-]{11})/.exec(link.getAttribute('href') || '');
        if (!match || seen.has(match[1])) continue;
        seen.add(match[1]);
        ids.push(match[1]);
    }
    // Cualquier tarjeta de la portada, no siempre la primera.
    return ids.length ? ids[Math.floor(Math.random() * ids.length)] : null;
})()"""

_RESUME_LOADED = """(() => {
    const v = document.querySelector('video');
    if (v?.getAttribute('src') && !v.ended && v.readyState) { v.play().catch(() => {}); return true; }
    return false;
})()"""

# Título, carátula y estado que Zero publica como presencia en Discord.
_NOW_PLAYING = """(() => {
    const bar = document.querySelector('ytmusic-player-bar');
    const video = document.querySelector('video.html5-main-video, video');
    const player = document.querySelector('#movie_player');
    let info = null;
    try {
        if (player && typeof player.getVideoData === 'function') info = player.getVideoData();
    } catch (error) {}
    const videoId = (info && info.video_id) || new URL(location.href).searchParams.get('v') || '';
    // Zero conserva el volumen entre pistas: YouTube lo reinicia al cargar
    // cada vídeo, así que se reaplica el último nivel que el usuario eligió.
    try {
        const stored = localStorage.getItem('zero-volume');
        const saved = stored === null ? NaN : Number(stored);
        if (video && Number.isFinite(saved) && saved >= 0) {
            const current = player && typeof player.getVolume === 'function'
                ? Math.round(player.getVolume()) : Math.round(video.volume * 100);
            const sameTrack = video.dataset.zeroVolumeFor === videoId;
            if (!sameTrack) {
                if (Math.abs(current - saved) > 1) {
                    if (player && typeof player.setVolume === 'function') player.setVolume(saved);
                    video.muted = false;
                    video.volume = Math.max(0, Math.min(1, saved / 100));
                }
                video.dataset.zeroVolumeFor = videoId;
            } else if (Math.abs(current - saved) > 1) {
                if (current <= 3 && saved > 3) {
                    // Un reinicio interno de YouTube vuelve al 3 %: se restaura.
                    if (player && typeof player.setVolume === 'function') player.setVolume(saved);
                    video.muted = false;
                    video.volume = Math.max(0, Math.min(1, saved / 100));
                } else {
                    // El usuario movió el volumen desde YouTube: se guarda.
                    localStorage.setItem('zero-volume', String(current));
                }
            }
        }
    } catch (error) {}
    // En reproducción automática YouTube Music engancha la pista siguiente en
    // el mismo <video>: currentTime y duration siguen la línea de tiempo
    // continua (al terminar una canción no vuelven a cero). Los tiempos de la
    // pista actual son los del reproductor.
    let position = video ? video.currentTime : 0;
    let duration = video && isFinite(video.duration) ? video.duration : 0;
    try {
        if (player) {
            const current = typeof player.getCurrentTime === 'function' ? player.getCurrentTime() : NaN;
            const total = typeof player.getDuration === 'function' ? player.getDuration() : NaN;
            if (Number.isFinite(current) && current >= 0) position = current;
            if (Number.isFinite(total) && total > 0) duration = total;
        }
    } catch (error) {}
    const artworks = navigator.mediaSession?.metadata?.artwork || [];
    const image = bar?.querySelector('#song-image img, .image img, img');
    const shape = document.querySelector(
        'ytmusic-like-button-renderer #button-shape-like, ytmusic-like-button-renderer #like-button');
    const shuffle = bar && [...bar.querySelectorAll('button, tp-yt-paper-icon-button, yt-icon-button')]
        .find(el => /shuffle|aleat/i.test(`${el.getAttribute('aria-label') || ''} ${el.getAttribute('title') || ''}`));
    return {
        id: videoId,
        title: bar?.querySelector('.title')?.textContent.trim()
            || navigator.mediaSession?.metadata?.title || (info && info.title) || '',
        artist: bar?.querySelector('.byline')?.textContent.trim()
            || navigator.mediaSession?.metadata?.artist || (info && info.author) || '',
        art: artworks.length ? artworks[artworks.length - 1].src
            : (image?.currentSrc || image?.src || ''),
        playing: Boolean(video && !video.paused && !video.ended),
        paused: Boolean(video && video.paused),
        position,
        duration,
        liked: (shape?.getAttribute('aria-pressed') === 'true')
            || (shape?.querySelector('button')?.getAttribute('aria-pressed') === 'true'),
        shuffle: shuffle?.getAttribute('aria-pressed') === 'true',
        volume: (() => {
            if (player && typeof player.getVolume === 'function') return Math.round(player.getVolume());
            return video && !video.muted ? Math.round(video.volume * 100) : 0;
        })(),
    };
})()"""

# El reproductor usa botones con nombre accesible localizado ("Aleatorio").
_SHUFFLE_TOGGLE = """(() => {
    const bar = document.querySelector('ytmusic-player-bar');
    const button = bar && [...bar.querySelectorAll('button, tp-yt-paper-icon-button, yt-icon-button')]
        .find(el => /shuffle|aleat/i.test(`${el.getAttribute('aria-label') || ''} ${el.getAttribute('title') || ''}`));
    if (!button) return null;
    button.click();
    return true;
})()"""

_LIKE_TOGGLE = """(() => {
    const shape = document.querySelector(
        'ytmusic-like-button-renderer #button-shape-like, ytmusic-like-button-renderer #like-button');
    const button = shape?.tagName === 'BUTTON' ? shape : shape?.querySelector('button');
    if (!button) return null;
    button.click();
    return true;
})()"""

_MEDIA_STATE = """(() => {
    const video = document.querySelector('video.html5-main-video, video');
    return {
        title: document.querySelector('ytmusic-player-bar .title')?.textContent.trim()
            || navigator.mediaSession?.metadata?.title,
        playing: Boolean(video && !video.paused && !video.ended && video.currentTime > 0
            && !video.muted && video.volume > 0 && !document.querySelector('#movie_player.ad-showing')),
        paused: Boolean(video?.paused)
    };
})()"""

_VOLUME_CHANGE = """(() => {
    const video = document.querySelector('video.html5-main-video, video');
    if (!video) return null;
    const player = document.querySelector('#movie_player');
    const current = player && typeof player.getVolume === 'function'
        ? player.getVolume() : Math.round(video.volume * 100);
    const level = Math.max(0, Math.min(100, Math.round(current) %+d));
    if (player && typeof player.setVolume === 'function') player.setVolume(level);
    video.muted = false;
    video.volume = level / 100;
    try {
        localStorage.setItem('zero-volume', String(level));
        video.dataset.zeroVolumeFor = new URL(location.href).searchParams.get('v') || '';
    } catch (error) {}
    return level;
})()"""
_VOLUME_STEP = 10
_VOLUME_SET = """(() => {
    const video = document.querySelector('video.html5-main-video, video');
    if (!video) return null;
    const player = document.querySelector('#movie_player');
    const level = Math.max(0, Math.min(100, Math.round(%s)));
    if (player && typeof player.setVolume === 'function') player.setVolume(level);
    video.muted = false;
    video.volume = level / 100;
    try {
        localStorage.setItem('zero-volume', String(level));
        video.dataset.zeroVolumeFor = new URL(location.href).searchParams.get('v') || '';
    } catch (error) {}
    return level;
})()"""


def navigation_url(text, *, music=False):
    text = text.strip()
    if not text or any(char in text for char in "\r\n\0"):
        raise ValueError("Escribe una dirección o una búsqueda.")
    address = urlsplit(text)
    if address.scheme:
        if address.scheme.lower() not in {"http", "https"} or not address.hostname or address.username is not None:
            raise ValueError("El navegador admite direcciones HTTP y HTTPS.")
        return text
    if not any(char.isspace() for char in text) and "." in text.partition("/")[0]:
        return navigation_url("https://" + text, music=music)
    if music:
        return "https://music.youtube.com/search?q=" + quote_plus(text)
    return "https://www.google.com/search?q=" + quote_plus(text)


class ZeroBrowser:
    def __init__(self):
        self._process = None
        self._pending = {}
        self._window = None
        self._log = None
        self._write = threading.Lock()
        self._lifecycle = threading.Lock()

    @staticmethod
    def _open_log():
        folder = Path(__file__).resolve().parents[1] / "logs"
        try:
            folder.mkdir(exist_ok=True)
            stream = open(folder / "zero_browser.log", "a", encoding="utf-8", errors="replace")
        except OSError:
            return subprocess.DEVNULL
        stream.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} navegador iniciado ===\n")
        stream.flush()
        return stream

    def _close_log(self):
        stream, self._log = self._log, None
        if stream is not None and stream is not subprocess.DEVNULL:
            try:
                stream.close()
            except OSError:
                pass

    def request(self, action, song=None, value=None):
        process = self._open(action)
        if isinstance(process, tuple):
            return process
        token = uuid.uuid4().hex
        answer = Future()
        with self._write:
            self._pending[token] = answer
            request = {"action": action, "id": song.video_id if song else None, "token": token}
            if value is not None:
                request["value"] = value
            try:
                process.stdin.write(json.dumps(request) + "\n")
                process.stdin.flush()
            except (OSError, ValueError):
                self._pending.pop(token, None)
                self.close()
                return "El navegador de Zero dejó de responder.", "error"
        try:
            reply = answer.result(timeout=_TIMEOUTS.get(action, 25))
        except TimeoutError:
            with self._write:
                self._pending.pop(token, None)
            return "El navegador de Zero tardó demasiado en responder.", "error"
        if reply is None:
            code = process.poll()
            if code is None:
                return "Se cerró el navegador de Zero o WebView2 no pudo iniciarse.", "error"
            return (f"El navegador de Zero se cerró (código {code}). "
                    "Los detalles están en logs\\zero_browser.log."), "error"
        return reply

    def _open(self, action):
        with self._lifecycle:
            process = self._process
            if process is not None and process.poll() is None:
                return process
        if action not in _START_ACTIONS:
            return "Abre el navegador de Zero para controlar YouTube Music.", "error"
        with self._lifecycle:
            process = self._process
            if process is not None and process.poll() is None:
                return process
            try:
                return self._start(background=action in _BACKGROUND_ACTIONS)
            except OSError:
                return "No pude iniciar el navegador de Zero.", "error"

    def _start(self, *, background):
        python = Path(sys.executable)
        if python.name.lower() == "pythonw.exe":
            python = python.with_name("python.exe")
        arguments = [str(python), "-X", "utf8", "-u", "-m", "core.zero_browser"]
        if background:
            arguments.append("--background")
        log = self._open_log()
        try:
            process = subprocess.Popen(
                arguments, cwd=Path(__file__).resolve().parents[1], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=log, text=True, encoding="utf-8",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError:
            if log is not subprocess.DEVNULL:
                log.close()
            raise
        self._process, self._window = process, None
        self._log = log

        def read():
            try:
                for line in process.stdout:
                    if not line.startswith(_REPLY):
                        continue
                    event = json.loads(line[len(_REPLY):])
                    if not isinstance(event, dict):
                        continue
                    if "message" in event:
                        # Fallo global (WebView2 no arrancó) o respuesta puntual.
                        result = (str(event.get("message", "")), str(event.get("status", "error")))
                        token = event.get("token")
                        if token is not None:
                            answer = self._pending.pop(token, None)
                            if answer is not None:
                                answer.set_result(result)
                        else:
                            for answer in tuple(self._pending.values()):
                                answer.set_result(result)
                            self._pending.clear()
                        continue
                    if "hwnd" in event and self._process is process:
                        self._window = process, event["pid"], event["hwnd"]
            finally:
                process.stdout.close()
                if self._log is log:
                    self._close_log()
                if self._process is process:
                    for answer in tuple(self._pending.values()):
                        answer.set_result(None)
                    self._pending.clear()

        threading.Thread(target=read, daemon=True, name="zero-browser-output").start()
        return process

    def close(self):
        with self._lifecycle:
            return self._close_process()

    def _close_process(self):
        process = self._process
        if process is None or process.poll() is not None:
            return False
        import win32con
        import win32gui
        import win32process

        target = self._window
        if target is not None and target[0] is process:
            _, pid, hwnd = target
            if (win32gui.IsWindow(hwnd) and win32process.GetWindowThreadProcessId(hwnd)[1] == pid
                    and win32gui.GetWindowText(hwnd) == TITLE):
                try:
                    win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
                except win32gui.error:
                    pass
        if process.stdin is not None:
            process.stdin.close()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.terminate()
            process.wait(timeout=3)
        self._close_log()
        return True


def _exclude_from_window_switcher(hwnd, *, no_activate=False):
    import win32con
    import win32gui

    style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
    updated = (style | win32con.WS_EX_TOOLWINDOW) & ~win32con.WS_EX_APPWINDOW
    if no_activate:
        updated |= win32con.WS_EX_NOACTIVATE
    if updated != style:
        win32gui.SetWindowLong(hwnd, win32con.GWL_EXSTYLE, updated)
        flags = win32con.SWP_FRAMECHANGED | win32con.SWP_NOACTIVATE | win32con.SWP_NOZORDER
        win32gui.SetWindowPos(hwnd, 0, 0, 0, 0, 0, flags | win32con.SWP_NOSIZE | win32con.SWP_NOMOVE)


def _include_in_window_switcher(hwnd):
    """Devuelve el botón de la barra de tareas y la entrada en Alt+Tab."""
    import win32con
    import win32gui

    style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
    updated = (style | win32con.WS_EX_APPWINDOW) & ~(win32con.WS_EX_TOOLWINDOW | win32con.WS_EX_NOACTIVATE)
    if updated != style:
        win32gui.SetWindowLong(hwnd, win32con.GWL_EXSTYLE, updated)
        flags = win32con.SWP_FRAMECHANGED | win32con.SWP_NOACTIVATE | win32con.SWP_NOZORDER
        win32gui.SetWindowPos(hwnd, 0, 0, 0, 0, 0, flags | win32con.SWP_NOSIZE | win32con.SWP_NOMOVE)


def _hide_from_shell(window):
    form = window.native
    # WinForms can recreate the handle when ShowInTaskbar changes while WebView2 is initializing.
    _exclude_from_window_switcher(form.Handle.ToInt64(), no_activate=not window.focus)
    form.update_title_bar_theme()


def _hide_instead_of_closing(window):
    """La X oculta el navegador para no cortar la música ni liberar WebView2."""
    if _allow_close:
        return None
    from System import Action

    form = window.native

    def hide():
        window.focus = False
        _hide_from_shell(window)
        form.Hide()

    # Fuera del evento de cierre: primero se cancela y después se oculta.
    form.BeginInvoke(Action(hide))
    return False


def _bring_to_front(hwnd):
    try:
        from tools.windows_control import focus_window_handle

        focus_window_handle(hwnd)
    except Exception:
        pass


def _prepare_window(window):
    apply_form_icon(window.native)
    if getattr(window, "_toolbar_attached", False):
        return
    from core.zero_browser_toolbar import attach_toolbar

    attach_toolbar(window, MUSIC_HOME, navigation_url)
    window._toolbar_attached = True


def _reveal(window):
    """Hace visible y enfocable la ventana que se creó para reproducir en segundo plano."""
    if window.focus:
        return
    from System import Action

    def reveal():
        _prepare_window(window)
        form = window.native
        release = getattr(window, "_release_activation_hook", None)
        if release is not None:
            release()
        window.focus = True
        form.Opacity = 1
        _include_in_window_switcher(form.Handle.ToInt64())
        form.update_title_bar_theme()

    window.native.Invoke(Action(reveal))


def _music_page(window):
    url = urlsplit(str(window.get_current_url() or ""))
    return url if url.hostname == "music.youtube.com" else None


def _confirm_playback(window, video_id=None):
    deadline = time.monotonic() + 42
    attempted = False
    while time.monotonic() < deadline:
        page = _music_page(window)
        if page is not None and (video_id is None or parse_qs(page.query).get("v") == [video_id]):
            state = window.evaluate_js(_MEDIA_STATE)
            if state and state.get("playing") and state.get("title"):
                return f"Reproduciendo {state['title']} en el navegador de Zero.", "verified"
            if state and state.get("paused") and not attempted:
                window.run_js("document.querySelector('video')?.play().catch(() => {})")
                attempted = True
        time.sleep(0.35)
    return "YouTube Music no confirmó la reproducción. Abre el navegador de Zero para revisar el reproductor.", "error"


def _clock(seconds):
    minutes, rest = divmod(int(max(0.0, seconds)), 60)
    return f"{minutes}:{rest:02d}"


def _browser_action(window, action, video_id, value=None):
    from core.music_search import VIDEO_ID

    if action in {"show", "maximize"}:
        _reveal(window)
        window.show()
        if action == "maximize":
            window.maximize()
        else:
            window.restore()
        _bring_to_front(window.native.Handle.ToInt64())
        if action == "maximize":
            return "Abrí YouTube Music en el navegador de Zero, maximizado.", "verified"
        return "Abrí el navegador de Zero.", "verified"
    if action == "play" and isinstance(video_id, str) and VIDEO_ID.fullmatch(video_id):
        window.load_url(f"{MUSIC_HOME}watch?v={video_id}")
        return _confirm_playback(window, video_id)
    if action == "music":
        page = _music_page(window)
        if page is None:
            window.load_url(MUSIC_HOME)
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            if _music_page(window) is not None:
                # Una pista a medias se reanuda; si no hay ninguna, se elige al azar.
                if window.evaluate_js(_RESUME_LOADED):
                    return _confirm_playback(window)
                picked = window.evaluate_js(_RANDOM_TRACK)
                if isinstance(picked, str) and VIDEO_ID.fullmatch(picked):
                    window.load_url(f"{MUSIC_HOME}watch?v={picked}")
                    return _confirm_playback(window, picked)
            time.sleep(0.4)
        return "El navegador de Zero está listo. Pide el título de una canción de YouTube Music.", "error"
    if _music_page(window) is None:
        return "Abre YouTube Music en el navegador de Zero para usar los controles.", "error"
    if action == "now":
        state = window.evaluate_js(_NOW_PLAYING)
        return (json.dumps(state, ensure_ascii=False) if isinstance(state, dict) else ""), "current"
    if action in {"seek", "skip"}:
        try:
            seconds = float(value)
        except (TypeError, ValueError):
            return "Posición de reproducción no válida.", "error"
        if seconds != seconds or abs(seconds) > 86_400:
            return "Posición de reproducción no válida.", "error"
        if action == "seek":
            script = f"""(() => {{
                const v = document.querySelector('video.html5-main-video, video');
                const player = document.querySelector('#movie_player');
                const target = Math.max(0, {seconds});
                if (player && typeof player.seekTo === 'function') {{
                    const total = typeof player.getDuration === 'function' ? player.getDuration() : NaN;
                    const capped = Number.isFinite(total) && total > 0 ? Math.min(target, total) : target;
                    player.seekTo(capped, true);
                    return typeof player.getCurrentTime === 'function' ? player.getCurrentTime() : capped;
                }}
                if (!v) return null;
                v.currentTime = Math.max(0, Math.min(target, v.duration || target));
                return v.currentTime;
            }})()"""
        else:
            script = f"""(() => {{
                const v = document.querySelector('video.html5-main-video, video');
                const player = document.querySelector('#movie_player');
                if (player && typeof player.seekTo === 'function'
                        && typeof player.getCurrentTime === 'function') {{
                    const total = typeof player.getDuration === 'function' ? player.getDuration() : NaN;
                    const target = Math.max(0, player.getCurrentTime() + {seconds});
                    const capped = Number.isFinite(total) && total > 0 ? Math.min(target, total) : target;
                    player.seekTo(capped, true);
                    return capped;
                }}
                if (!v) return null;
                v.currentTime = Math.max(0, Math.min(v.currentTime + {seconds}, v.duration || 0));
                return v.currentTime;
            }})()"""
        position = window.evaluate_js(script)
        if isinstance(position, (int, float)):
            return f"Reproducción en {_clock(position)}.", "verified"
        return "YouTube Music no confirmó la nueva posición.", "error"
    if action == "shuffle":
        if window.evaluate_js(_SHUFFLE_TOGGLE) is True:
            return "Cambié el modo aleatorio de YouTube Music.", "verified"
        return "YouTube Music no mostró el control de aleatorio.", "error"
    if action == "like":
        if window.evaluate_js(_LIKE_TOGGLE) is True:
            return "Cambié el «me gusta» de la pista.", "verified"
        return "YouTube Music no mostró el botón de «me gusta».", "error"
    if action in {"volume_up", "volume_down"}:
        step = _VOLUME_STEP if action == "volume_up" else -_VOLUME_STEP
        level = window.evaluate_js(_VOLUME_CHANGE % step)
        if isinstance(level, (int, float)):
            verb = "Subí" if action == "volume_up" else "Bajé"
            return f"{verb} el volumen de YouTube Music al {int(level)}%.", "verified"
        return "YouTube Music no tiene una pista lista para cambiar el volumen.", "error"
    if action == "volume":
        try:
            level = max(0, min(100, round(float(value))))
        except (TypeError, ValueError):
            return "Nivel de volumen no válido.", "error"
        applied = window.evaluate_js(_VOLUME_SET % level)
        if isinstance(applied, (int, float)):
            return f"Volumen de YouTube Music al {int(applied)}%.", "verified"
        return "YouTube Music no tiene una pista lista para cambiar el volumen.", "error"
    if action == "pause":
        window.run_js("document.querySelector('video')?.pause()")
        if (window.evaluate_js(_MEDIA_STATE) or {}).get("paused"):
            return "Pausé YouTube Music en el navegador de Zero.", "verified"
    elif action == "resume":
        return _confirm_playback(window)
    elif action in {"next", "previous"}:
        key = {"next": ".next-button", "previous": ".previous-button"}[action]
        clicked = window.evaluate_js(f"""(() => {{
            const button = document.querySelector('ytmusic-player-bar {key}');
            if (!button || button.disabled) return false;
            button.click();
            return true;
        }})()""")
        if clicked:
            return "Envié el cambio de canción al navegador de Zero.", "sent"
    return "YouTube Music no confirmó el control de reproducción.", "error"


def _reply_event(request, reply):
    """El protocolo con token convive con un Zero anterior ya abierto en memoria."""
    message, status = reply
    token = request.get("token")
    if token is None:
        return [message, status]
    return {"token": token, "message": message, "status": status}


def _serve_browser(window):
    global _allow_close
    if not window.events.before_show.wait(18):
        # La clave pid/hwnd mantiene compatible a un Zero que aún no se reinició.
        print(_REPLY + json.dumps({"pid": os.getpid(), "hwnd": 0, "message": "No pude abrir WebView2 en Zero.",
                                   "status": "error"}), flush=True)
        os._exit(1)
    print(_REPLY + json.dumps({"pid": os.getpid(), "hwnd": window.native.Handle.ToInt64()}), flush=True)
    output = threading.Lock()
    serial = threading.Lock()

    def handle(request):
        try:
            reply = _browser_action(window, request.get("action"), request.get("id"), request.get("value"))
        except Exception:
            reply = "No pude completar la acción en el navegador de Zero.", "error"
        event = _reply_event(request, reply)
        with output:
            try:
                print(_REPLY + json.dumps(event), flush=True)
            except (OSError, ValueError):
                pass

    def dispatch(request):
        # La ventana se muestra aunque YouTube Music siga cargando una canción.
        if request.get("action") in _SERIAL_ACTIONS:
            with serial:
                handle(request)
        else:
            handle(request)

    for line in sys.stdin:
        try:
            request = json.loads(line)
        except ValueError:
            continue
        if not isinstance(request, dict):
            continue
        threading.Thread(target=dispatch, args=(request,), daemon=True,
                         name="zero-browser-request").start()
    _allow_close = True
    window.destroy()


def _start_without_activation(window):
    import ctypes
    from ctypes import wintypes
    from webview.platforms import winforms

    # Keep the WebView rendering without activating or displaying a window.
    # The window is revealed explicitly from Zero's menu or by voice.
    winforms.init_storage()

    def run():
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        callback_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        user32.SetWindowsHookExW.argtypes = (ctypes.c_int, callback_type, wintypes.HINSTANCE, wintypes.DWORD)
        user32.SetWindowsHookExW.restype = wintypes.HHOOK
        user32.CallNextHookEx.argtypes = (wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        user32.CallNextHookEx.restype = ctypes.c_ssize_t
        user32.UnhookWindowsHookEx.argtypes = (wintypes.HHOOK,)

        @callback_type
        def prevent_activation(code, wparam, lparam):
            if code in (5, 9):  # HCBT_ACTIVATE and HCBT_SETFOCUS
                return 1
            return user32.CallNextHookEx(None, code, wparam, lparam)

        wh_cbt = 5
        hook = user32.SetWindowsHookExW(wh_cbt, prevent_activation, None,
                                       ctypes.windll.kernel32.GetCurrentThreadId())
        if not hook:
            raise ctypes.WinError(ctypes.get_last_error())

        def release():
            nonlocal hook
            if hook:
                user32.UnhookWindowsHookEx(hook)
                hook = None

        window._release_activation_hook = release
        try:
            form = winforms.BrowserView.BrowserForm(window, winforms.cache_dir)
            winforms.BrowserView.instances[window.uid] = form
            apply_form_icon(form)
            form.Opacity = 0
            _hide_from_shell(window)
            form.Shown -= form.on_shown
            form.Shown += lambda *_: form.shown.set()
            form.Show()
            window.events.before_show.set()
            winforms.WinForms.Application.Run()
        finally:
            release()

    thread = winforms.Thread(winforms.ThreadStart(run))
    thread.SetApartmentState(winforms.ApartmentState.STA)
    thread.Start()
    while thread.IsAlive:
        thread.Join(500)


def main():
    import webview

    set_app_user_model_id(APP_ID)
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
    options = os.environ.get("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", "")
    os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = f"{options} --autoplay-policy=no-user-gesture-required".strip()
    background = "--background" in sys.argv
    window = webview.create_window(TITLE, MUSIC_HOME, width=1000, height=690, min_size=(640, 440),
                                   focus=not background, background_color="#161f21")
    window.events.closing += _hide_instead_of_closing
    if not background:
        window.events.before_show += _prepare_window

    def start_commands():
        threading.Thread(target=_serve_browser, args=(window,), daemon=True, name="zero-browser-input").start()

    if background:
        backend = webview.initialize("edgechromium")
        backend.create_window = _start_without_activation
    webview.start(start_commands, gui="edgechromium", private_mode=False, storage_path=str(PROFILE),
                  icon=str(Path(__file__).with_name("zero.ico")))


zero_browser = ZeroBrowser()


if __name__ == "__main__":
    main()
