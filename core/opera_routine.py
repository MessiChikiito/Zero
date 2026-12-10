"""Reproductor lateral de YouTube Music y perfil de Netflix en Opera."""

import os
import re
import subprocess
import threading
import time
import unicodedata
from urllib.parse import parse_qs, urlsplit

from core.voice_intent import OPEN_NETFLIX_MESSI, OPERA_TRACK_ACTIONS, PLAY_OPERA_MUSIC, normalize


_LOCK = threading.Lock()
_NETFLIX_URL = "https://www.netflix.com/browse"
_MUSIC_HOST = "music.youtube.com"
_NETFLIX_HOSTS = {"netflix.com", "www.netflix.com"}
_PLAYER_PANES = {"ventana de superposicion de vista de contenido de barra lateral del navegador",
                 "browser sidebar content view overlay window"}
_PLAYING = {"pausa", "pausar", "pause"}
_PAUSED = {"reproducir", "play"}
_PLAYER_BARS = {"barra del reproductor", "barra de reproductor", "player bar"}
_PLAY_PREFIX = re.compile(r"^(?:reproducir|play|pausar|pause)\s+", re.I)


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

    foreground = win32gui.GetAncestor(win32gui.GetForegroundWindow(), win32con.GA_ROOTOWNER)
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
    return next((button for button in _controls(sidebar, "Button")
                 if _name(button) in {"reproductor", "player", "music player"}), None) if sidebar else None


def _sidebar_music(window):
    panel = _player_panel(window)
    if panel is None:
        return None
    return next((doc for doc in _controls(panel, "Document") if _url(doc).hostname == _MUSIC_HOST), None)


def _search_field(page):
    if page is None:
        return None
    return next((field for kind in ("ComboBox", "Edit") for field in _controls(page, kind)
                 if field.element_info.automation_id == "input"), None)


def _search(window, query):
    import win32con
    import win32gui
    from pywinauto.keyboard import KeyAction, send_keys

    def in_foreground():
        return win32gui.GetAncestor(win32gui.GetForegroundWindow(), win32con.GA_ROOTOWNER) == window.handle

    page = _sidebar_music(window)
    field = _search_field(page)
    if field is None and page is not None:
        button = next((button for button in _controls(page, "Button")
                       if _name(button) in {"iniciar busqueda", "buscar", "start search", "search"}), None)
        if button is not None:
            _click(button, window)
        field = _wait(lambda: _search_field(_sidebar_music(window)), timeout=4)
    if field is None or not in_foreground():
        raise RuntimeError("No pude enfocar el buscador del reproductor lateral de Opera.")
    field.set_focus()
    if not _wait(field.has_keyboard_focus, timeout=1):
        _click(field, window)
    if not _wait(field.has_keyboard_focus, timeout=1) or not in_foreground():
        raise RuntimeError("Opera perdió el foco del buscador lateral.")
    if field.iface_value.CurrentValue != query:
        send_keys("^a", pause=0)
        units = query.encode("utf-16-le")
        for offset in range(0, len(units), 2):
            if not in_foreground():
                raise RuntimeError("Opera perdió el foco del buscador lateral.")
            KeyAction(chr(int.from_bytes(units[offset:offset + 2], "little"))).run()
    written = _wait(lambda: field.iface_value.CurrentValue == query, timeout=2)
    if not written or not field.has_keyboard_focus() or not in_foreground():
        raise RuntimeError("No pude escribir la búsqueda en el reproductor lateral de Opera.")
    send_keys("{ENTER}", pause=0)


def _words(text):
    text = unicodedata.normalize("NFD", text.casefold())
    return re.findall(r"[^\W_]+", "".join(char for char in text if not unicodedata.combining(char)))


def _track_name(title):
    title = re.split(r"\s+(?:\(\s*)?(?:feat\.?|featuring|ft\.?)\s+|\s+\(con\s+", title, maxsplit=1, flags=re.I)[0]
    return " ".join(_words(title))


def _matching_track(page, query, video_id=None):
    if page is None:
        return None
    address = _url(page)
    if address.path != "/search" or parse_qs(address.query).get("q") != [query]:
        return None
    words = set(_words(query))
    required = words - {"de", "por", "by"} or words
    matches = []
    for button in _controls(page, "Button"):
        if button.element_info.automation_id != "play-button":
            continue
        text, count = _PLAY_PREFIX.subn("", button.window_text().strip())
        if not count:
            continue
        title, separator, artist = text.rpartition(" - ")
        title = title if separator else text
        if video_id is not None:
            # El resultado superior enlaza desde el botón; las filas enlazan desde su contenedor.
            parent = button.parent()
            if parent is None:
                continue
            links = [parent] if parent.element_info.control_type == "Hyperlink" else _controls(parent, "Hyperlink")
            ids = {parse_qs(address.query).get("v", [None])[0] for link in links
                   if (address := _url(link)).hostname == _MUSIC_HOST and address.path == "/watch"}
            if ids == {video_id}:
                return button, title
            continue
        title_words = set(_words(title))
        artist_words = set(_words(artist))
        if required & title_words and required <= title_words | artist_words:
            rank = (len(required & artist_words), -len(set(_words(_track_name(title))) - required))
            matches.append((rank, button, title))
    return max(matches, key=lambda match: match[0])[1:] if matches else None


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


def _player_session(page):
    if page is None:
        return None
    for bar in _controls(page, "ToolBar"):
        controls = _controls(bar, "Button")
        toggle = next((button for button in controls if button.element_info.automation_id == "play-pause-button"), None)
        if toggle is None and _name(bar) in _PLAYER_BARS:
            toggle = next((button for button in controls if _name(button) in _PLAYING | _PAUSED), None)
        if toggle is None:
            continue
        texts = (item.window_text().strip() for item in bar.children(control_type="Text"))
        title = next((text for text in texts if text and not re.fullmatch(r"[\d:]+\s*/\s*[\d:]+", text)), "")
        state = _name(toggle)
        if title and state in _PLAYING | _PAUSED:
            return title, state in _PLAYING, toggle, controls
    return None


def _run_sidebar_music(window, queries, action, video_id=None):
    def page():
        return _sidebar_music(window)

    def session():
        return _player_session(page())

    def playing(expected=None):
        current = session()
        if current and current[1] and (not expected or _track_name(current[0]) == _track_name(expected)):
            return current[0]
        return None

    panel = _player_panel(window)
    if panel is None or (page() is None and not any(
        _name(label) in {"reproductor", "player", "music player"} for label in _controls(panel, "Text")
    )):
        button = _sidebar_button(window)
        if button is None:
            return "Activa Reproductor en la barra lateral de Opera GX y vuelve a pedir la música.", "error"
        _click(button, window)
    if _wait(page) is None:
        return "Selecciona YouTube Music en el Reproductor lateral de Opera y vuelve a pedir la música.", "error"
    if action == "show":
        return "Abrí YouTube Music en el reproductor lateral de Opera.", "verified"
    if queries:
        for query in queries:
            _search(window, query)
            match = _wait(lambda: _matching_track(page(), query, video_id), timeout=7)
            if match:
                button, title = match
                if _name(button).startswith(("reproducir ", "play ")):
                    _click(button, window)
                if confirmed := _wait(lambda: playing(title), timeout=12):
                    return f"Reproduciendo {confirmed} en el reproductor de Opera.", "verified"
                return f"El reproductor lateral no confirmó que esté sonando «{title}».", "error"
        return f"No encontré una canción que coincida con «{queries[0]}» en el reproductor de Opera.", "error"

    current = session()
    if action in {"previous", "next"}:
        names = {"previous": {"anterior", "previous"}, "next": {"siguiente", "next"}}[action]
        button = next((button for button in current[3] if _name(button) in names), None) if current else None
        if button is None:
            return "El reproductor lateral no tiene una cola disponible.", "error"
        _click(button, window)
        return "Envié el cambio de canción al reproductor lateral.", "sent"
    if current:
        title, is_playing, toggle, _ = current
        want_playing = action != "pause"
        if is_playing != want_playing:
            _click(toggle, window)
        if _wait(lambda: (state := session()) and state[1] == want_playing, timeout=5):
            return (f"Reproduciendo {title} en el reproductor de Opera." if want_playing
                    else "Pausé YouTube Music en el reproductor de Opera."), "verified"
        return "El reproductor lateral no confirmó el control de reproducción.", "error"
    if action in {"pause", "resume"}:
        return "El reproductor lateral de Opera todavía no tiene una canción activa.", "error"

    home = next((link for link in _controls(page(), "Hyperlink") if _name(link) in {"inicio", "home"}), None)
    if home is not None and _url(page()).path not in {"", "/"}:
        _click(home, window)

    def home_track():
        current_page = page()
        return _first_track(current_page) if current_page is not None and _url(current_page).path in {"", "/"} else None

    button = _wait(home_track)
    if button is not None:
        _click(button, window)
        if confirmed := _wait(playing):
            return f"Reproduciendo {confirmed} en el reproductor de Opera.", "verified"
    return "Inicio no mostró una canción reproducible en el reproductor lateral de Opera.", "error"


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


def run_opera_command(command, *, queries=(), video_id=None):
    import pythoncom
    import win32con
    import win32gui
    from pywinauto import Desktop

    from core.discord_tas import physical_pixels
    from tools.apps import opera_executable
    from tools.windows_control import focus_window_handle

    action = OPERA_TRACK_ACTIONS.get(command)
    if command not in {PLAY_OPERA_MUSIC, OPEN_NETFLIX_MESSI} and action is None:
        raise ValueError("Orden de Opera desconocida.")
    with _LOCK, physical_pixels():
        pythoncom.CoInitialize()
        previous = win32gui.GetAncestor(win32gui.GetForegroundWindow(), win32con.GA_ROOTOWNER)
        window = None
        try:
            desktop = Desktop(backend="uia")
            window = _opera_window(desktop)
            if window is None:
                if command != OPEN_NETFLIX_MESSI:
                    return "Abre tu ventana de Opera GX para usar su reproductor de YouTube Music.", "error"
                executable = opera_executable()
                if executable is None:
                    return "No encontré Opera instalado.", "error"
                subprocess.Popen([str(executable), _NETFLIX_URL], cwd=executable.parent)
                window = _wait(lambda: _opera_window(desktop))
            if window is None:
                return "Opera no abrió una ventana disponible.", "error"
            if win32gui.GetAncestor(win32gui.GetForegroundWindow(), win32con.GA_ROOTOWNER) != window.handle:
                focus_window_handle(window.handle)
            if command == OPEN_NETFLIX_MESSI:
                return _open_messi(window)
            return _run_sidebar_music(window, queries, action, video_id)
        finally:
            try:
                if (command != OPEN_NETFLIX_MESSI and action != "show" and window is not None
                        and previous != window.handle and win32gui.IsWindow(previous)
                        and win32gui.GetAncestor(win32gui.GetForegroundWindow(), win32con.GA_ROOTOWNER) == window.handle):
                    focus_window_handle(previous)
            except (OSError, RuntimeError):
                pass
            finally:
                pythoncom.CoUninitialize()
