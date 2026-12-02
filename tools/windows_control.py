import os
import platform
from typing import Any, Dict, List

from tools.registry import tools_registry


def _require_windows() -> None:
    if platform.system() != "Windows":
        raise RuntimeError("La gestión de ventanas solo está habilitada en Windows.")


def _load_pygetwindow():
    try:
        import pygetwindow
    except ImportError as exc:
        raise RuntimeError("Instala pygetwindow: pip install pygetwindow") from exc
    return pygetwindow


def _find_window(title_contains: str):
    pygetwindow = _load_pygetwindow()
    needle = (title_contains or "").strip().lower()
    if not needle:
        raise ValueError("Indica parte del título de la ventana.")
    matches = [
        window
        for window in pygetwindow.getAllWindows()
        if needle in (window.title or "").lower()
    ]
    if not matches:
        raise LookupError(f"No hay ninguna ventana cuyo título contenga '{title_contains}'.")
    return matches[0]


@tools_registry.register(
    name="list_windows",
    description="Lista las ventanas abiertas con su título, posición y tamaño.",
    parameters={
        "type": "object",
        "properties": {"limit": {"type": "integer"}},
        "required": [],
    },
)
def list_windows(limit: int = 50) -> Dict[str, Any]:
    _require_windows()
    pygetwindow = _load_pygetwindow()
    windows = [
        {
            "title": window.title,
            "left": window.left,
            "top": window.top,
            "width": window.width,
            "height": window.height,
            "active": bool(window.isActive),
            "minimized": bool(window.isMinimized),
        }
        for window in pygetwindow.getAllWindows()
        if window.title
    ]
    return {"total": len(windows), "windows": windows[: max(1, int(limit))]}


@tools_registry.register(
    name="focus_window",
    description="Trae al frente la ventana cuyo título contenga el texto indicado.",
    parameters={
        "type": "object",
        "properties": {"title_contains": {"type": "string"}},
        "required": ["title_contains"],
    },
)
def focus_window(title_contains: str) -> Dict[str, Any]:
    _require_windows()
    titles = force_foreground(title_contains)
    return {"focused": titles}


def force_foreground(title_contains: str) -> str:
    """
    Enfoca una ventana sin depender de pygetwindow.activate().

    Delega la activación al mismo mecanismo que usan las rutinas de escritorio.
    """
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]

    needle = (title_contains or "").strip().lower()
    if not needle:
        raise ValueError("Indica parte del título de la ventana.")

    target = None
    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd, _lparam):
        nonlocal target
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length == 0:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        if needle in buffer.value.lower():
            target = hwnd
            return False
        return True

    user32.EnumWindows(callback, 0)
    if target is None:
        raise LookupError(f"No hay ninguna ventana cuyo título contenga '{title_contains}'.")

    return focus_window_handle(target)


def focus_window_handle(handle: int) -> str:
    """Enfoca la ventana identificada por su HWND."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    hwnd = wintypes.HWND(handle)
    if not user32.IsWindow(hwnd):
        raise RuntimeError("La ventana ya no está disponible.")
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE

    user32.GetForegroundWindow.restype = wintypes.HWND
    foreground = user32.GetForegroundWindow()
    current_thread = ctypes.windll.kernel32.GetCurrentThreadId()
    foreground_thread = user32.GetWindowThreadProcessId(foreground, None) if foreground else 0
    target_thread = user32.GetWindowThreadProcessId(hwnd, None)
    # Un trabajador de Zero puede no tener cola de mensajes todavía.
    user32.PeekMessageW(ctypes.byref(wintypes.MSG()), None, 0, 0, 0)
    attached = []
    for thread in dict.fromkeys((foreground_thread, target_thread)):
        if thread and thread != current_thread and user32.AttachThreadInput(current_thread, thread, True):
            attached.append(thread)
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        for thread in reversed(attached):
            user32.AttachThreadInput(current_thread, thread, False)

    if user32.GetForegroundWindow() != handle:
        # Windows solo concede el primer plano a procesos "activos"; pulsar Alt
        # desbloquea SetForegroundWindow para el resto de casos.
        user32.keybd_event(0x12, 0, 0, 0)
        try:
            user32.SwitchToThisWindow(hwnd, True)
            user32.SetForegroundWindow(hwnd)
        finally:
            user32.keybd_event(0x12, 0, 2, 0)

    length = user32.GetWindowTextLengthW(hwnd)
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, length + 1)
    return buffer.value


@tools_registry.register(
    name="move_window",
    description="Mueve y redimensiona una ventana identificada por su título.",
    parameters={
        "type": "object",
        "properties": {
            "title_contains": {"type": "string"},
            "x": {"type": "integer"},
            "y": {"type": "integer"},
            "width": {"type": "integer"},
            "height": {"type": "integer"},
        },
        "required": ["title_contains", "x", "y", "width", "height"],
    },
)
def move_window(
    title_contains: str,
    x: int,
    y: int,
    width: int,
    height: int,
) -> Dict[str, Any]:
    _require_windows()
    if width < 200 or height < 200:
        raise ValueError("El tamaño mínimo es 200x200 píxeles.")
    window = _find_window(title_contains)
    window.moveTo(int(x), int(y))
    window.resizeTo(int(width), int(height))
    return {
        "title": window.title,
        "bounds": {
            "x": window.left,
            "y": window.top,
            "width": window.width,
            "height": window.height,
        },
    }


@tools_registry.register(
    name="close_window",
    description="Cierra una ventana por título; requiere confirmación explícita.",
    parameters={
        "type": "object",
        "properties": {
            "title_contains": {"type": "string"},
            "confirmed": {"type": "boolean"},
        },
        "required": ["title_contains", "confirmed"],
    },
)
def close_window(title_contains: str, confirmed: bool = False) -> Dict[str, Any]:
    if not confirmed:
        raise PermissionError("Cerrar una ventana requiere confirmación explícita.")
    _require_windows()
    window = _find_window(title_contains)
    title = window.title
    window.close()
    return {"closed": title}


def window_titles() -> List[str]:
    """Títulos actuales, usado para validar destinos de entrada."""
    _require_windows()
    pygetwindow = _load_pygetwindow()
    return [window.title for window in pygetwindow.getAllWindows() if window.title]


def window_entries() -> List[Dict[str, Any]]:
    """(título, proceso) de cada ventana visible; verifica aperturas reales."""
    if os.name != "nt":
        return []
    import ctypes
    from ctypes import wintypes
    from pathlib import Path

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    entries: List[Dict[str, Any]] = []

    def collect(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if not length:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        process = ""
        if handle:
            path = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(1024)
            if kernel32.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size)):
                process = Path(path.value).stem.lower()
            kernel32.CloseHandle(handle)
        entries.append({"title": buffer.value, "process": process})
        return True

    user32.EnumWindows(WNDENUMPROC(collect), 0)
    return entries


def window_rect(title_contains: str):
    """Rectángulo (left, top, right, bottom) de la ventana que coincide."""
    _require_windows()
    import ctypes
    from ctypes import wintypes

    # Instancia privada: fijar argtypes en ctypes.windll.user32 rompe pygetwindow,
    # que comparte ese objeto y pasa su propio tipo RECT.
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetWindowRect.restype = ctypes.c_bool

    needle = (title_contains or "").strip().lower()
    result = None

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd, _lparam):
        nonlocal result
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length == 0:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        if needle in buffer.value.lower():
            rect = wintypes.RECT()
            user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
            result = (rect.left, rect.top, rect.right, rect.bottom)
            return False
        return True

    user32.EnumWindows(callback, 0)
    return result


def foreground_window_state():
    """Identidad, título y rectángulo de la ventana activa en píxeles."""
    _require_windows()
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = wintypes.HWND
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        raise RuntimeError("No hay una ventana activa.")
    length = user32.GetWindowTextLengthW(hwnd)
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, length + 1)
    rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        raise RuntimeError("No pude leer la posición de la ventana activa.")
    return hwnd, buffer.value, (rect.left, rect.top, rect.right, rect.bottom)


def window_at_point(x: int, y: int) -> int:
    _require_windows()
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.WindowFromPoint.argtypes = [wintypes.POINT]
    user32.WindowFromPoint.restype = wintypes.HWND
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetAncestor.restype = wintypes.HWND
    child = user32.WindowFromPoint(wintypes.POINT(x, y))
    return user32.GetAncestor(child, 2) if child else 0  # GA_ROOT


def foreground_title() -> str:
    """Título de la ventana que tiene el foco ahora mismo."""
    _require_windows()
    try:
        return foreground_window_state()[1]
    except RuntimeError:
        return ""


def _uia_window(title_contains: str):
    from pywinauto import Desktop

    needle = title_contains.strip().casefold()
    if not needle:
        raise ValueError("Indica parte del título de la ventana.")
    matches = [
        window for window in Desktop(backend="uia").windows()
        if needle in window.window_text().casefold()
    ]
    if len(matches) != 1:
        raise ValueError(f"Se esperaba una ventana con ese título y se encontraron {len(matches)}.")
    return matches[0]


@tools_registry.register(
    name="inspect_window",
    description="Lee controles accesibles de una ventana por título y el valor de los campos de texto.",
    parameters={
        "type": "object",
        "properties": {"title_contains": {"type": "string"}},
        "required": ["title_contains"],
    },
)
def inspect_window(title_contains: str) -> Dict[str, Any]:
    _require_windows()
    import comtypes
    from collections import deque

    comtypes.CoInitialize()
    try:
        window = _uia_window(title_contains)
        controls = []
        pending = deque(window.children())
        for _ in range(100):
            if not pending or len(controls) >= 20:
                break
            control = pending.popleft()
            info = control.element_info
            if info.control_type in {"Button", "MenuItem", "Edit", "Document", "Text", "TabItem", "CheckBox", "ComboBox"}:
                row = {"name": info.name, "type": info.control_type}
                if info.automation_id:
                    row["id"] = info.automation_id
                if info.control_type in {"Edit", "Document"} and not info.element.CurrentIsPassword:
                    try:
                        row["value"] = (control.iface_value.CurrentValue or "")[:1200]
                    except (AttributeError, comtypes.COMError):
                        pass
                    if not row.get("value"):
                        try:
                            row["value"] = control.iface_text.DocumentRange.GetText(1200)
                        except (AttributeError, comtypes.COMError):
                            pass
                controls.append(row)
            pending.extend(control.children())
        if not controls:
            raise ValueError("La ventana no expone controles accesibles. Usa look_at_screen.")
        return {"window": window.window_text(), "controls": controls}
    finally:
        comtypes.CoUninitialize()


def focus_notepad_document(title: str) -> None:
    _require_windows()
    import comtypes

    comtypes.CoInitialize()
    try:
        window = _uia_window(title)
        documents = [
            control for control in window.descendants(control_type="Document")
            if control.is_visible() and control.is_enabled()
        ]
        if len(documents) != 1:
            raise PermissionError("No pude identificar un editor activo de Bloc de notas.")
        documents[0].set_focus()
        if not documents[0].has_keyboard_focus():
            raise PermissionError("No pude enfocar el editor de Bloc de notas.")
    finally:
        comtypes.CoUninitialize()


@tools_registry.register(
    name="invoke_window_control",
    description="Activa un botón o elemento accesible por nombre exacto, sin usar coordenadas.",
    parameters={
        "type": "object",
        "properties": {
            "title_contains": {"type": "string"}, "name": {"type": "string"},
            "automation_id": {"type": "string"}, "confirmed": {"type": "boolean"},
        },
        "required": ["title_contains", "name", "confirmed"],
    },
)
def invoke_window_control(
    title_contains: str, name: str, automation_id: str = "", confirmed: bool = False,
) -> Dict[str, Any]:
    _require_windows()
    if not confirmed or not (name.strip() or automation_id.strip()):
        raise ValueError("Indica el control y confirma la acción.")
    import comtypes
    from config import settings

    comtypes.CoInitialize()
    try:
        window = _uia_window(title_contains)
        title = window.window_text()
        if not any(value.casefold() in title.casefold() for value in settings.control_allowed_windows):
            raise PermissionError("La ventana no está habilitada para entrada.")
        matches = [
            control for control in window.descendants()
            if control.element_info.name == name
            and (not automation_id or control.element_info.automation_id == automation_id)
            and control.is_enabled() and control.is_visible()
        ]
        if len(matches) != 1:
            raise ValueError(f"El control debe ser único. Coincidencias: {len(matches)}.")
        matches[0].invoke()
        return {"invoked": name, "window": title}
    finally:
        comtypes.CoUninitialize()


def _dialog_handles() -> List[int]:
    """HWNDs de diálogos modales visibles (clase estándar #32770)."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    handles: List[int] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        class_buffer = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, class_buffer, 64)
        if class_buffer.value == "#32770":
            handles.append(hwnd)
        return True

    user32.EnumWindows(callback, 0)
    return handles


def open_dialogs(process_id: int | None = None) -> List[str]:
    """Títulos de los diálogos modales abiertos (opcionalmente, de un proceso)."""
    _require_windows()
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    titles: List[str] = []
    for hwnd in _dialog_handles():
        if process_id is not None:
            owner = wintypes.DWORD()
            user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(owner))
            if owner.value != process_id:
                continue
        length = user32.GetWindowTextLengthW(wintypes.HWND(hwnd))
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(wintypes.HWND(hwnd), buffer, length + 1)
        titles.append(buffer.value)
    return titles


def window_pid(title_contains: str) -> int | None:
    """PID del proceso dueño de la primera ventana que coincide con el título."""
    _require_windows()
    import ctypes
    from ctypes import wintypes

    pygetwindow = _load_pygetwindow()
    user32 = ctypes.windll.user32
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]

    needle = (title_contains or "").strip().lower()
    for window in pygetwindow.getAllWindows():
        if needle and needle in (window.title or "").lower():
            hwnd = getattr(window, "_hWnd", None)
            if not hwnd:
                continue
            owner = wintypes.DWORD()
            user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(owner))
            return owner.value
    return None


def dismiss_dialogs(process_id: int | None = None) -> List[str]:
    """Cierra con Escape los diálogos modales abiertos y devuelve sus títulos."""
    _require_windows()
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    targets = [
        hwnd
        for hwnd in _dialog_handles()
        if process_id is None
        or _owner_pid(hwnd) == process_id
    ]
    closed: List[str] = []
    for hwnd in targets:
        length = user32.GetWindowTextLengthW(wintypes.HWND(hwnd))
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(wintypes.HWND(hwnd), buffer, length + 1)
        try:
            user32.SetForegroundWindow(wintypes.HWND(hwnd))
        except Exception:
            pass
        try:
            import pyautogui

            pyautogui.press("escape")
        except Exception:
            user32.PostMessageW(wintypes.HWND(hwnd), 0x0010, 0, 0)  # WM_CLOSE
        closed.append(buffer.value)
    return closed


def _owner_pid(hwnd: int) -> int:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    owner = wintypes.DWORD()
    user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(owner))
    return owner.value


@tools_registry.register(
    name="dismiss_dialog",
    description="Cierra el diálogo modal que esté bloqueando una aplicación; requiere confirmación.",
    parameters={
        "type": "object",
        "properties": {"confirmed": {"type": "boolean"}},
        "required": ["confirmed"],
    },
)
def dismiss_dialog(confirmed: bool = False) -> Dict[str, Any]:
    if not confirmed:
        raise PermissionError("Cerrar un diálogo requiere confirmación explícita.")
    _require_windows()
    handles = _dialog_handles()
    if not handles:
        return {"dismissed": None, "note": "No hay diálogos abiertos."}

    closed = dismiss_dialogs()
    return {
        "dismissed": closed[0] if closed else None,
        "remaining": max(0, len(handles) - len(closed)),
    }
