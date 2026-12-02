import platform
import time
from typing import Any, Dict, List, Optional

from config import settings
from tools.registry import tools_registry
from urllib.parse import urlparse

_SAFE_KEYS = {
    "enter",
    "tab",
    "esc",
    "space",
    "backspace",
    "delete",
    "up",
    "down",
    "left",
    "right",
    "home",
    "end",
    "pageup",
    "pagedown",
}
_SAFE_MODIFIERS = {"ctrl", "alt", "shift"}
_BLOCKED_KEYS = {"win", "winleft", "winright", "meta", "cmd"}


def _require_windows() -> None:
    if platform.system() != "Windows":
        raise RuntimeError("El control de entrada solo está habilitado en Windows.")


def _load_pyautogui():
    try:
        import pyautogui
    except ImportError as exc:
        raise RuntimeError("Instala pyautogui: pip install pyautogui") from exc
    pyautogui.FAILSAFE = True
    return pyautogui


def _require_confirmation(confirmed: bool, action: str) -> None:
    if not confirmed:
        raise PermissionError(f"'{action}' requiere confirmación explícita.")


def _read_clipboard_text() -> str:
    """Lee el texto Unicode del portapapeles (para verificar lo escrito)."""
    import ctypes

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.OpenClipboard.argtypes = [ctypes.c_void_p]
    user32.OpenClipboard.restype = ctypes.c_int
    user32.GetClipboardData.argtypes = [ctypes.c_uint]
    user32.GetClipboardData.restype = ctypes.c_void_p
    user32.CloseClipboard.restype = ctypes.c_int
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]

    if not user32.OpenClipboard(None):
        return ""
    try:
        handle = user32.GetClipboardData(13)
        if not handle:
            return ""
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            return ""
        try:
            return ctypes.wstring_at(pointer)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def _set_clipboard_text(text: str) -> bool:
    """Pone texto Unicode en el portapapeles de Windows (sin dependencias externas)."""
    import ctypes

    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    # Sin prototipos explícitos, ctypes trunca los handles a 32 bits en x64.
    user32.OpenClipboard.argtypes = [ctypes.c_void_p]
    user32.OpenClipboard.restype = ctypes.c_int
    user32.EmptyClipboard.restype = ctypes.c_int
    user32.CloseClipboard.restype = ctypes.c_int
    user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p
    kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]

    if not user32.OpenClipboard(None):
        return False
    try:
        user32.EmptyClipboard()
        buffer = ctypes.create_unicode_buffer(text)
        size = ctypes.sizeof(buffer)
        handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, size)
        if not handle:
            return False
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            return False
        ctypes.memmove(pointer, buffer, size)
        kernel32.GlobalUnlock(handle)
        return bool(user32.SetClipboardData(CF_UNICODETEXT, handle))
    finally:
        user32.CloseClipboard()


def _resolve_target(title_contains: str) -> str:
    """
    Traduce lo que pide el modelo al título real de una ventana permitida.

    El modelo suele pasar el título del documento ("Sin título", "Hola") en vez
    del nombre de la app, así que resolvemos contra la allowlist y nunca salimos
    de ella.
    """
    from tools.windows_control import window_titles

    allowed = settings.control_allowed_windows
    if not allowed:
        raise PermissionError(
            "Configura CONTROL_ALLOWED_WINDOWS antes de enviar entrada al sistema."
        )

    open_allowed = [
        title
        for title in window_titles()
        if any(entry.lower() in title.lower() for entry in allowed)
    ]
    if not open_allowed:
        raise PermissionError(
            "Ninguna ventana permitida está abierta. Abre una app de la allowlist primero."
        )

    needle = (title_contains or "").strip().lower()
    for title in open_allowed:
        if needle and needle in title.lower():
            return title

    for entry in allowed:
        if needle and (needle in entry.lower() or entry.lower() in needle):
            for title in open_allowed:
                if entry.lower() in title.lower():
                    return title

    # Sin coincidencia: solo hay una ventana permitida, así que es la única opción.
    if len(open_allowed) == 1:
        return open_allowed[0]

    raise PermissionError(
        f"'{title_contains}' no identifica una ventana permitida abierta. "
        f"Candidatas: {open_allowed}"
    )


def _prepare_focus(target: str) -> None:
    """
    Deja la ventana destino realmente enfocada.

    Otras apps pueden robar el foco y las apps muestran diálogos que bloquean el
    teclado, así que reintentamos y cerramos solo los diálogos del proceso destino.
    """
    from tools.windows_control import (
        dismiss_dialogs,
        focus_window,
        force_foreground,
        foreground_title,
        open_dialogs,
        window_pid,
    )

    pid = window_pid(target)
    needle = target.strip().lower()

    for attempt in range(5):
        # El título de una pestaña cambia mientras carga, así que el que
        # resolvimos antes puede haber caducado: se vuelve a resolver.
        if attempt and window_pid(target) is None:
            target = _resolve_target(target)
            needle = target.strip().lower()
            pid = window_pid(target)

        if pid is not None and open_dialogs(process_id=pid):
            dismiss_dialogs(process_id=pid)
            time.sleep(0.2)

        try:
            focus_window(target)
        except Exception:
            force_foreground(target)
        time.sleep(0.12)

        if needle in (foreground_title() or "").lower():
            return

    raise PermissionError(
        f"No pude poner '{target}' en primer plano; otra ventana le roba el foco. "
        "Cierra la app que roba el foco o vuelve a intentarlo."
    )


@tools_registry.register(
    name="move_mouse",
    description="Mueve el cursor a coordenadas absolutas de la pantalla.",
    parameters={
        "type": "object",
        "properties": {
            "x": {"type": "integer"},
            "y": {"type": "integer"},
            "duration": {"type": "number"},
        },
        "required": ["x", "y"],
    },
)
def move_mouse(x: int, y: int, duration: float = 0.2) -> Dict[str, Any]:
    _require_windows()
    pyautogui = _load_pyautogui()
    size = pyautogui.size()
    if not (0 <= int(x) < size.width and 0 <= int(y) < size.height):
        raise ValueError(
            f"Coordenadas fuera de pantalla (0-{size.width - 1}, 0-{size.height - 1})."
        )
    pyautogui.moveTo(int(x), int(y), duration=min(2.0, max(0.0, float(duration))))
    return {"x": int(x), "y": int(y)}


@tools_registry.register(
    name="click",
    description="Hace clic en unas coordenadas; requiere confirmación explícita.",
    parameters={
        "type": "object",
        "properties": {
            "x": {"type": "integer"},
            "y": {"type": "integer"},
            "button": {"type": "string"},
            "clicks": {"type": "integer"},
            "confirmed": {"type": "boolean"},
        },
        "required": ["x", "y", "confirmed"],
    },
)
def click(
    x: int,
    y: int,
    button: str = "left",
    clicks: int = 1,
    confirmed: bool = False,
) -> Dict[str, Any]:
    _require_confirmation(confirmed, "click")
    _require_windows()
    pyautogui = _load_pyautogui()
    if button not in {"left", "right", "middle"}:
        raise ValueError("button debe ser left, right o middle.")
    size = pyautogui.size()
    if not (0 <= int(x) < size.width and 0 <= int(y) < size.height):
        raise ValueError("Coordenadas fuera de pantalla.")
    pyautogui.click(x=int(x), y=int(y), button=button, clicks=min(2, max(1, int(clicks))))
    return {"x": int(x), "y": int(y), "button": button, "clicks": clicks}


@tools_registry.register(
    name="drag",
    description="Arrastra el ratón de un punto a otro manteniendo pulsado el botón izquierdo; requiere confirmación.",
    parameters={
        "type": "object",
        "properties": {
            "x1": {"type": "integer"},
            "y1": {"type": "integer"},
            "x2": {"type": "integer"},
            "y2": {"type": "integer"},
            "duration": {"type": "number"},
            "confirmed": {"type": "boolean"},
        },
        "required": ["x1", "y1", "x2", "y2", "confirmed"],
    },
)
def drag(
    x1: int,
    y1: int,
    x2: int,
    y2: int,
    duration: float = 0.5,
    confirmed: bool = False,
) -> Dict[str, Any]:
    _require_confirmation(confirmed, "drag")
    _require_windows()
    pyautogui = _load_pyautogui()
    size = pyautogui.size()
    if not (0 <= int(x1) < size.width and 0 <= int(y1) < size.height):
        raise ValueError("El punto inicial está fuera de pantalla.")
    if not (0 <= int(x2) < size.width and 0 <= int(y2) < size.height):
        raise ValueError("El punto final está fuera de pantalla.")
    pyautogui.moveTo(int(x1), int(y1), duration=0.2)
    pyautogui.dragTo(int(x2), int(y2), duration=min(2.0, max(0.0, float(duration))), button="left")
    return {"from": [int(x1), int(y1)], "to": [int(x2), int(y2)]}


@tools_registry.register(
    name="scroll",
    description="Desplaza la rueda del ratón.",
    parameters={
        "type": "object",
        "properties": {"amount": {"type": "integer"}},
        "required": ["amount"],
    },
)
def scroll(amount: int) -> Dict[str, Any]:
    _require_windows()
    pyautogui = _load_pyautogui()
    # Cada "notch" de Windows mueve ~120 px; se permiten hasta 200 para listas largas.
    total = max(-200, min(200, int(amount)))
    step = 20 if total > 0 else -20
    remaining = total
    while remaining != 0:
        chunk = step if abs(remaining) >= 20 else remaining
        pyautogui.scroll(chunk)
        remaining -= chunk
        time.sleep(0.05)
    return {"scrolled": total}


@tools_registry.register(
    name="wait",
    description="Espera unos segundos para dejar asentar la interfaz entre pasos.",
    parameters={
        "type": "object",
        "properties": {"seconds": {"type": "number"}},
        "required": ["seconds"],
    },
)
def wait(seconds: float) -> Dict[str, Any]:
    bounded = max(0.1, min(30.0, float(seconds)))
    time.sleep(bounded)
    return {"waited": bounded}


def _wait_until(predicate, timeout: float, interval: float = 0.15) -> bool:
    """Sondea hasta que la condición se cumple o vence el plazo."""
    deadline = time.time() + max(0.0, timeout)
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return bool(predicate())


@tools_registry.register(
    name="wait_for_window",
    description=(
        "Espera hasta que aparezca (o cambie) una ventana cuyo título contenga el "
        "texto indicado. Retorna en cuanto ocurre: mucho mejor que 'wait' fijo."
    ),
    parameters={
        "type": "object",
        "properties": {
            "title_contains": {"type": "string"},
            "timeout": {"type": "number"},
            "different_from": {"type": "string"},
        },
        "required": ["title_contains"],
    },
)
def wait_for_window(
    title_contains: str,
    timeout: float = 15.0,
    different_from: str = "",
) -> Dict[str, Any]:
    _require_windows()
    from tools.windows_control import foreground_title, window_titles

    needle = (title_contains or "").strip().lower()
    if not needle:
        raise ValueError("Indica el texto del título a esperar.")
    avoid = (different_from or "").strip().lower()

    started = time.time()

    def matched() -> bool:
        return any(
            needle in (title or "").lower()
            and (not avoid or avoid not in (title or "").lower())
            for title in window_titles()
        )

    found = _wait_until(matched, max(0.5, min(60.0, float(timeout))))
    return {
        "found": found,
        "title_contains": needle,
        "foreground": foreground_title(),
        "elapsed": round(time.time() - started, 2),
    }


@tools_registry.register(
    name="open_url_in_window",
    description=(
        "Abre una URL en una pestaña nueva de una ventana de navegador ya abierta "
        "(conserva la sesión del usuario). Verifica que la pestaña nueva existe "
        "antes de pegar, así nunca escribe la URL dentro de la página. Requiere confirmación."
    ),
    parameters={
        "type": "object",
        "properties": {
            "url": {"type": "string"},
            "window_title_contains": {"type": "string"},
            "confirmed": {"type": "boolean"},
        },
        "required": ["url", "window_title_contains", "confirmed"],
    },
)
def open_url_in_window(
    url: str,
    window_title_contains: str,
    confirmed: bool = False,
) -> Dict[str, Any]:
    _require_confirmation(confirmed, "open_url_in_window")
    _require_windows()

    parsed = urlparse((url or "").strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Solo se permiten URLs HTTP(S) válidas.")

    from tools.windows_control import foreground_title

    target = _resolve_target(window_title_contains)
    _prepare_focus(target)
    pyautogui = _load_pyautogui()

    markers = ("acceso r", "nueva pesta", "new tab", "speed dial", "página de inicio", "inicio")

    pyautogui.hotkey("ctrl", "t")

    def tab_ready() -> bool:
        return any(marker in (foreground_title() or "").lower() for marker in markers)

    if not _wait_until(tab_ready, 3.5):
        pyautogui.hotkey("ctrl", "w")
        raise RuntimeError(
            f"No se abrió una pestaña nueva en '{target}' "
            f"(título: '{foreground_title()}'). "
            "No pegué la URL para no escribirla dentro de la página."
        )

    if not _set_clipboard_text(parsed.geturl()):
        raise RuntimeError("No pude poner la URL en el portapapeles.")

    pyautogui.hotkey("ctrl", "v")
    time.sleep(0.12)
    pyautogui.press("enter")

    def navigated() -> bool:
        return not tab_ready()

    loaded = _wait_until(navigated, 6.0, interval=0.2)
    return {
        "opened": parsed.geturl(),
        "window": target,
        "title_after": foreground_title(),
        "loaded": loaded,
    }


def _composer_point(site: str, anchor_name: str, rect) -> tuple[int, int]:
    """Punto del compositor: usa el ancla guardada si existe, si no lo calcula."""
    try:
        from tools.anchors import resolve_anchor

        anchor = resolve_anchor(anchor_name)
        if anchor.get("window") == site:
            return int(anchor["x"]), int(anchor["y"])
    except Exception:
        pass
    left, _top, right, bottom = rect
    return (left + right) // 2, bottom - 40


def _save_composer(site: str, anchor_name: str, x: int, y: int) -> None:
    """Recuerda el compositor para no volver a calcularlo en la proxima tarea."""
    try:
        from tools.anchors import save_anchor

        save_anchor(anchor_name, int(x), int(y), site, "compositor de texto")
    except Exception:
        pass


@tools_registry.register(
    name="send_instagram_dm",
    description=(
        "Envia un mensaje privado de Instagram en un hilo concreto: abre el hilo, "
        "escribe el texto, lo verifica leyendo el campo y solo entonces pulsa Enter. "
        "Requiere confirmación."
    ),
    parameters={
        "type": "object",
        "properties": {
            "thread_url": {"type": "string"},
            "text": {"type": "string"},
            "confirmed": {"type": "boolean"},
        },
        "required": ["thread_url", "text", "confirmed"],
    },
)
def send_instagram_dm(
    thread_url: str,
    text: str,
    confirmed: bool = False,
) -> Dict[str, Any]:
    _require_confirmation(confirmed, "send_instagram_dm")
    _require_windows()
    if not text or len(text) > 2000:
        raise ValueError("El texto debe tener entre 1 y 2000 caracteres.")

    parsed = urlparse((thread_url or "").strip())
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not (host == "instagram.com" or host.endswith(".instagram.com")):
        raise ValueError("thread_url debe ser una URL https de instagram.com.")
    if not parsed.path.startswith("/direct/"):
        raise ValueError("thread_url debe apuntar a un hilo: /direct/t/<id>/")

    from tools.windows_control import foreground_title, window_rect

    open_url_in_window(parsed.geturl(), "Opera", confirmed=True)
    _wait_until(lambda: "instagram" in (foreground_title() or "").lower(), 6.0, 0.15)

    rect = window_rect(_resolve_target("Instagram"))
    if rect is None:
        raise RuntimeError("No encuentro la ventana de Instagram.")
    click_x, click_y = _composer_point("Instagram", "instagram.composer", rect)

    type_text(
        text,
        "Instagram",
        confirmed=True,
        replace_all=True,
        click_x=click_x,
        click_y=click_y,
    )

    pyautogui = _load_pyautogui()
    time.sleep(0.2)
    pyautogui.hotkey("ctrl", "a")
    time.sleep(0.12)
    pyautogui.hotkey("ctrl", "c")
    time.sleep(0.25)
    echoed = _read_clipboard_text()
    if echoed.strip() != text.strip():
        return {
            "sent": False,
            "reason": "El campo no contiene el texto esperado; no se envio nada.",
            "field_content": echoed[:500],
        }

    pyautogui.press("enter")
    time.sleep(0.2)
    _save_composer("Instagram", "instagram.composer", click_x, click_y)
    return {
        "sent": True,
        "thread": parsed.geturl(),
        "chars": len(text),
        "text": text,
    }


@tools_registry.register(
    name="send_whatsapp_message",
    description=(
        "Envia un mensaje por WhatsApp Web en el navegador ya abierto. Abre el chat "
        "del numero indicado, verifica el texto en el campo y solo entonces envia. "
        "Requiere confirmación."
    ),
    parameters={
        "type": "object",
        "properties": {
            "phone": {"type": "string"},
            "text": {"type": "string"},
            "confirmed": {"type": "boolean"},
        },
        "required": ["phone", "text", "confirmed"],
    },
)
def send_whatsapp_message(
    phone: str,
    text: str,
    confirmed: bool = False,
) -> Dict[str, Any]:
    _require_confirmation(confirmed, "send_whatsapp_message")
    _require_windows()
    if not text or len(text) > 2000:
        raise ValueError("El texto debe tener entre 1 y 2000 caracteres.")

    digits = "".join(char for char in str(phone) if char.isdigit())
    if not 8 <= len(digits) <= 15:
        raise ValueError("phone debe tener entre 8 y 15 digitos (con prefijo pais).")

    from urllib.parse import quote

    from tools.windows_control import foreground_title, window_rect

    url = (
        "https://web.whatsapp.com/send?phone="
        f"{digits}&text={quote(text, safe='')}"
    )
    open_url_in_window(url, "Opera", confirmed=True)
    _wait_until(lambda: "whatsapp" in (foreground_title() or "").lower(), 6.0, 0.15)

    rect = window_rect(_resolve_target("WhatsApp"))
    if rect is None:
        raise RuntimeError("No encuentro la ventana de WhatsApp Web.")
    click_x, click_y = _composer_point("WhatsApp", "whatsapp.composer", rect)

    pyautogui = _load_pyautogui()
    pyautogui.click(int(click_x), int(click_y))
    time.sleep(0.2)
    pyautogui.hotkey("ctrl", "a")
    time.sleep(0.12)
    pyautogui.hotkey("ctrl", "c")
    time.sleep(0.25)
    echoed = _read_clipboard_text()
    if echoed.strip() != text.strip():
        return {
            "sent": False,
            "reason": "El campo no contiene el texto esperado; no se envio nada.",
            "field_content": echoed[:300],
        }

    pyautogui.press("enter")
    time.sleep(0.2)
    _save_composer("WhatsApp", "whatsapp.composer", click_x, click_y)
    return {"sent": True, "phone": digits, "chars": len(text), "text": text}


@tools_registry.register(
    name="read_window_text",
    description=(
        "Copia el texto visible de una ventana ya abierta (por ejemplo el navegador "
        "del usuario con su sesión real) y lo devuelve. Solo lee, no modifica nada."
    ),
    parameters={
        "type": "object",
        "properties": {
            "window_title_contains": {"type": "string"},
            "max_chars": {"type": "integer"},
        },
        "required": [],
    },
)
def read_window_text(
    window_title_contains: str = "Opera",
    max_chars: int = 12000,
) -> Dict[str, Any]:
    _require_windows()
    from tools.windows_control import window_rect

    target = _resolve_target(window_title_contains)
    _prepare_focus(target)
    pyautogui = _load_pyautogui()

    pyautogui.press("escape")
    time.sleep(0.2)

    text = ""
    for _ in range(2):
        pyautogui.hotkey("ctrl", "a")
        time.sleep(0.25)
        pyautogui.hotkey("ctrl", "c")
        time.sleep(0.6)
        text = _read_clipboard_text()
        if len(text) > 200:
            break
        rect = window_rect(target)
        if rect:
            left, top, right, bottom = rect
            # Un clic en el cuerpo de la pagina saca el foco de la barra de direcciones.
            pyautogui.click((left + right) // 2, top + (bottom - top) // 3)
            time.sleep(0.3)

    limit = max(200, int(max_chars))
    return {"window": target, "chars": len(text), "text": text[:limit]}


@tools_registry.register(
    name="open_url_in_new_window",
    description=(
        "Abre una URL en una VENTANA nueva del navegador ya abierto (Ctrl+N). "
        "Verifica que la ventana nueva existe antes de pegar. Requiere confirmación."
    ),
    parameters={
        "type": "object",
        "properties": {
            "url": {"type": "string"},
            "window_title_contains": {"type": "string"},
            "confirmed": {"type": "boolean"},
        },
        "required": ["url", "window_title_contains", "confirmed"],
    },
)
def open_url_in_new_window(
    url: str,
    window_title_contains: str = "Opera",
    confirmed: bool = False,
) -> Dict[str, Any]:
    _require_confirmation(confirmed, "open_url_in_new_window")
    _require_windows()

    parsed = urlparse((url or "").strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Solo se permiten URLs HTTP(S) válidas.")

    from tools.windows_control import foreground_title

    target = _resolve_target(window_title_contains)
    _prepare_focus(target)
    pyautogui = _load_pyautogui()

    before = (foreground_title() or "").lower()
    pyautogui.hotkey("ctrl", "n")
    time.sleep(2.0)
    after = (foreground_title() or "").lower()

    markers = ("acceso r", "nueva pesta", "new tab", "speed dial", "página de inicio", "inicio")
    if after == before and not any(marker in after for marker in markers):
        raise RuntimeError(
            f"No se abrió una ventana nueva (título: '{after}'). No pegué la URL."
        )

    if not _set_clipboard_text(parsed.geturl()):
        raise RuntimeError("No pude poner la URL en el portapapeles.")

    pyautogui.hotkey("ctrl", "v")
    time.sleep(0.4)
    pyautogui.press("enter")
    time.sleep(2.0)
    return {
        "opened": parsed.geturl(),
        "new_window": True,
        "title_after": foreground_title(),
    }


@tools_registry.register(
    name="type_text",
    description=(
        "Escribe texto en la ventana permitida (la enfoca sola). Con "
        "replace_all=true selecciona todo antes de escribir, para reemplazar. "
        "En apps web pasa click_x y click_y del campo de texto. "
        "Requiere confirmación."
    ),
    parameters={
        "type": "object",
        "properties": {
            "text": {"type": "string"},
            "window_title_contains": {"type": "string"},
            "confirmed": {"type": "boolean"},
            "use_clipboard": {"type": "boolean"},
            "replace_all": {"type": "boolean"},
            "click_x": {"type": "integer"},
            "click_y": {"type": "integer"},
        },
        "required": ["text", "window_title_contains", "confirmed"],
    },
)
def type_text(
    text: str,
    window_title_contains: str,
    confirmed: bool = False,
    use_clipboard: bool = True,
    replace_all: bool = False,
    click_x: Optional[int] = None,
    click_y: Optional[int] = None,
) -> Dict[str, Any]:
    _require_confirmation(confirmed, "type_text")
    _require_windows()
    if not text or len(text) > 5000:
        raise ValueError("El texto debe tener entre 1 y 5000 caracteres.")

    target = _resolve_target(window_title_contains)

    _prepare_focus(target)
    pyautogui = _load_pyautogui()
    if any(name in target.casefold() for name in ("bloc de notas", "notepad")) and click_x is None:
        from tools.windows_control import focus_notepad_document

        pyautogui.press("escape")
        focus_notepad_document(target)

    # En apps web, activar la ventana no devuelve el cursor al campo de texto:
    # si se indican coordenadas, se pulsa el campo antes de escribir.
    if click_x is not None and click_y is not None:
        pyautogui.click(int(click_x), int(click_y))
        time.sleep(0.18)

    # Seleccionar y pegar en el mismo instante: si el foco cambia entre pasos,
    # la selección se pierde y el texto se duplica.
    if replace_all:
        pyautogui.hotkey("ctrl", "a")
        time.sleep(0.15)

    # Escribir con pyautogui pierde caracteres en apps rápidas; pegar es fiable.
    if use_clipboard and _set_clipboard_text(text):
        time.sleep(0.1)
        pyautogui.hotkey("ctrl", "v")
        return {
            "typed_chars": len(text),
            "window": target,
            "requested": window_title_contains,
            "method": "clipboard",
        }

    pyautogui.write(text, interval=0.05)
    return {
        "typed_chars": len(text),
        "window": target,
        "requested": window_title_contains,
        "method": "keystrokes",
    }


@tools_registry.register(
    name="press_hotkey",
    description="Pulsa una combinación de teclas segura; requiere confirmación explícita.",
    parameters={
        "type": "object",
        "properties": {
            "keys": {"type": "array", "items": {"type": "string"}},
            "confirmed": {"type": "boolean"},
        },
        "required": ["keys", "confirmed"],
    },
)
def press_hotkey(keys: List[str], confirmed: bool = False) -> Dict[str, Any]:
    _require_confirmation(confirmed, "press_hotkey")
    _require_windows()
    if not isinstance(keys, list) or not 1 <= len(keys) <= 3:
        raise ValueError("keys debe ser una lista de 1 a 3 teclas.")

    normalized = [str(key).strip().lower() for key in keys]
    if any(key in _BLOCKED_KEYS for key in normalized):
        raise PermissionError("Las combinaciones con la tecla Windows están bloqueadas.")

    for key in normalized:
        valid = (
            key in _SAFE_MODIFIERS
            or key in _SAFE_KEYS
            or (len(key) == 1 and key.isalnum())
        )
        if not valid:
            raise ValueError(f"Tecla no permitida: '{key}'.")

    pyautogui = _load_pyautogui()
    pyautogui.hotkey(*normalized)
    return {"pressed": normalized}
