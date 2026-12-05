"""Controles del Reproductor lateral de Opera y del perfil de Netflix."""

import os
import subprocess
import threading
import time
from urllib.parse import urlsplit

from core.voice_intent import OPEN_NETFLIX_MESSI, PLAY_OPERA_MUSIC, normalize


_LOCK = threading.Lock()
_NETFLIX_URL = "https://www.netflix.com/browse"
_MUSIC_HOST = "music.youtube.com"
_NETFLIX_HOSTS = {"netflix.com", "www.netflix.com"}
_PLAYER_PANES = {"ventana de superposicion de vista de contenido de barra lateral del navegador",
                 "browser sidebar content view overlay window"}


def _name(control):
    return normalize(control.window_text())


def _controls(container, kind):
    return [item for item in container.descendants(control_type=kind) if item.is_visible() and item.is_enabled()]


def _url(control):
    from pywinauto.uia_defines import NoPatternInterfaceError

    try:
        return urlsplit(control.iface_value.CurrentValue or "")
    except (NoPatternInterfaceError, ValueError):
        return urlsplit("")


def _wait(find, timeout=9):
    from comtypes import COMError

    deadline = time.monotonic() + timeout
    while True:
        try:
            result = find()
        except COMError:
            result = None  # Chromium puede reemplazar los controles durante la carga.
        if result or time.monotonic() >= deadline:
            return result
        time.sleep(0.25)


def _opera_window(desktop):
    import win32api
    import win32con
    import win32gui
    import win32process

    foreground = win32gui.GetForegroundWindow()
    candidates = []
    for window in desktop.windows(class_name="Chrome_WidgetWin_1"):
        if not window.window_text().casefold().endswith(" - opera"):
            continue
        try:
            process = win32api.OpenProcess(win32con.PROCESS_QUERY_INFORMATION | win32con.PROCESS_VM_READ,
                                           False, window.process_id())
            try:
                executable = win32process.GetModuleFileNameEx(process, 0)
            finally:
                process.Close()
        except OSError:
            continue
        if os.path.basename(executable).casefold() == "opera.exe":
            if window.handle == foreground:
                return window
            candidates.append(window)
    return next(iter(candidates), None)


def _click(control, window):
    from pywinauto.uia_defines import NoPatternInterfaceError
    import win32con
    import win32gui

    from tools.windows_control import window_at_point

    try:
        control.iface_invoke.Invoke()
        return
    except NoPatternInterfaceError:
        pass
    point = control.rectangle().mid_point()
    foreground = win32gui.GetForegroundWindow()
    target = window_at_point(point.x, point.y)
    if (win32gui.GetAncestor(foreground, win32con.GA_ROOTOWNER) != window.handle
            or win32gui.GetAncestor(target, win32con.GA_ROOTOWNER) != window.handle):
        raise RuntimeError("Opera perdió el foco antes de pulsar el control.")
    control.click_input()


def _player_panel(window):
    return next((pane for pane in _controls(window, "Pane") if _name(pane) in _PLAYER_PANES), None)


def _sidebar_button(window):
    sidebar = next((group for group in _controls(window, "Group")
                    if _name(group) in {"barra lateral del navegador", "browser sidebar"}), None)
    if sidebar is None:
        return None
    return next((button for button in _controls(sidebar, "Button") if _name(button) in {"reproductor", "player"}), None)


def _music_document(window):
    panel = _player_panel(window)
    if panel is None:
        return None
    return next((doc for doc in _controls(panel, "Document") if _url(doc).hostname == _MUSIC_HOST), None)


def _first_track(document):
    for link in _controls(document, "Hyperlink"):
        address = _url(link)
        if address.hostname != _MUSIC_HOST or address.path != "/watch":
            continue
        for button in _controls(link, "Button"):
            if (button.element_info.automation_id == "play-button"
                    and _name(button).startswith(("reproducir ", "play ", "pausar ", "pause "))):
                return button
    return None


def _play_music(window):
    if _player_panel(window) is None:
        player = _sidebar_button(window)
        if player is None:
            return "No encontré el Reproductor en la barra lateral de Opera.", "error"
        _click(player, window)
    document = _wait(lambda: _music_document(window))
    if document is None:
        return "El Reproductor no mostró YouTube Music.", "error"

    if _url(document).path not in {"", "/"}:
        home = next((link for link in _controls(document, "Hyperlink")
                     if _name(link) in {"inicio", "home"} and _url(link).path == "/"
                     and _url(link).hostname == _MUSIC_HOST), None)
        if home is None:
            return "No encontré Inicio en YouTube Music.", "error"
        _click(home, window)

    def home_track():
        page = _music_document(window)
        if page is not None and _url(page).path in {"", "/"}:
            return _first_track(page)
        return None

    track = _wait(home_track)
    if track is None:
        return "Inicio de YouTube Music no mostró una canción reproducible.", "error"
    title = track.window_text().split(maxsplit=1)[1]
    if _name(track).startswith(("reproducir ", "play ")):
        _click(track, window)

    def is_playing():
        page = _music_document(window)
        if page is not None:
            for bar in _controls(page, "ToolBar"):
                if any(_name(item) == normalize(title) for item in bar.children(control_type="Text")):
                    return any(control.element_info.automation_id == "play-pause-button"
                               and _name(control) in {"pausa", "pausar", "pause"}
                               for control in bar.descendants())
        return False

    if _wait(is_playing):
        return f"Reproduciendo {title}.", "verified"
    return "Pulsé la primera canción, pero YouTube Music no confirmó la reproducción.", "error"


def _netflix_document(window):
    return next((doc for doc in _controls(window, "Document") if _url(doc).hostname in _NETFLIX_HOSTS), None)


def _profile_menu(document):
    return next((button for button in _controls(document, "Button")
                 if "haspopup=menu" in button.element_info.element.CurrentAriaProperties
                 and button.parent().element_info.element.CurrentAriaRole == "navigation"
                 and any(_name(image) == _name(button) for image in button.children(control_type="Image"))), None)


def _open_messi(window):
    from tools.apps import open_in_opera

    if _player_panel(window) is not None:
        player = _sidebar_button(window)
        if player is not None:
            _click(player, window)
    document = _netflix_document(window)
    if document is None:
        tab = next((item for item in _controls(window, "TabItem")
                    if _name(item) == "netflix" or _name(item).endswith(" netflix")), None)
        if tab is not None:
            tab.iface_selection_item.Select()
        else:
            open_in_opera(_NETFLIX_URL)
        document = _wait(lambda: _netflix_document(window))
    if document is None:
        return "Netflix no mostró una página que Zero pueda leer en Opera.", "error"

    def profile_menu():
        page = _netflix_document(window)
        return _profile_menu(page) if page is not None else None

    def messi_choice():
        page = _netflix_document(window)
        if page is None:
            return None
        return next((item for kind in ("Button", "Hyperlink", "MenuItem") for item in _controls(page, kind)
                     if _name(item) == "messi"), None)

    menu = _wait(lambda: profile_menu() or messi_choice())
    if menu is None:
        return "Netflix no mostró el perfil Messi. Revisa si ya iniciaste sesión.", "error"
    active = profile_menu()
    if active is not None:
        if _name(active) == "messi":
            return "Netflix está abierto con el perfil Messi.", "verified"
        if "expanded=true" not in active.element_info.element.CurrentAriaProperties:
            _click(active, window)
    choice = _wait(messi_choice)
    if choice is None:
        return "No encontré el perfil Messi en el selector de Netflix.", "error"
    _click(choice, window)

    def messi_active():
        current = profile_menu()
        return current is not None and _name(current) == "messi"

    if _wait(messi_active):
        return "Netflix está abierto con el perfil Messi.", "verified"
    return "Netflix no confirmó el perfil Messi. Si pide un PIN, introdúcelo en Opera.", "error"


def run_opera_command(command):
    import pythoncom
    from pywinauto import Desktop

    from core.discord_tas import physical_pixels
    from tools.apps import opera_executable
    from tools.windows_control import focus_window_handle

    if command not in {PLAY_OPERA_MUSIC, OPEN_NETFLIX_MESSI}:
        raise ValueError("Orden de Opera desconocida.")
    with _LOCK, physical_pixels():
        pythoncom.CoInitialize()
        try:
            desktop = Desktop(backend="uia")
            window = _opera_window(desktop)
            if window is None:
                executable = opera_executable()
                if executable is None:
                    return "No encontré Opera instalado.", "error"
                args = [str(executable)]
                if command == OPEN_NETFLIX_MESSI:
                    args.append(_NETFLIX_URL)
                subprocess.Popen(args, cwd=executable.parent)
                window = _wait(lambda: _opera_window(desktop))
            if window is None:
                return "Opera no abrió una ventana disponible.", "error"
            focus_window_handle(window.handle)
            return _play_music(window) if command == PLAY_OPERA_MUSIC else _open_messi(window)
        finally:
            pythoncom.CoUninitialize()
