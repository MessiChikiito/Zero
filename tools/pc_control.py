import base64
import ctypes
import io
import os
import platform
import secrets
import subprocess
from pathlib import Path
from typing import Any, Dict
from urllib.parse import urlparse

from config import settings
from tools.registry import tools_registry


_control_token = settings.control_api_token or secrets.token_urlsafe(32)


def _enable_dpi_awareness() -> None:
    """Hace que PIL y pyautogui usen píxeles físicos, para que captura y clics coincidan."""
    if platform.system() != "Windows":
        return
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


_enable_dpi_awareness()


def get_control_token() -> str:
    return _control_token


def _allowed_path(raw_path: str) -> Path:
    candidate = Path(raw_path).expanduser().resolve()
    roots = [Path(root).expanduser().resolve() for root in settings.control_allowed_folders]
    if not roots:
        raise PermissionError("No hay carpetas permitidas configuradas.")
    if not any(candidate == root or root in candidate.parents for root in roots):
        raise PermissionError("La ruta está fuera de las carpetas permitidas.")
    return candidate


def set_control_token(value: str) -> str:
    """Fija el token en este proceso (lo usa el servidor al arrancar)."""
    global _control_token
    _control_token = value or _control_token
    return _control_token


def _grab(max_width: int, quality: int):
    from PIL import ImageGrab

    # Solo el monitor primario: es el unico espacio donde pyautogui puede
    # clicar, asi que la imagen y las coordenadas coinciden exactamente.
    image = ImageGrab.grab(all_screens=False)
    full_size = image.size
    if image.width > max_width:
        ratio = max_width / image.width
        image = image.resize((max_width, int(image.height * ratio)))
    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, format="JPEG", quality=quality)
    return base64.b64encode(buffer.getvalue()).decode("ascii"), full_size


def grab_screen_jpeg(max_width: int = 1280, quality: int = 70) -> str:
    """Captura comprimida para enviarla al modelo sin gastar tokens de más."""
    return _grab(max_width, quality)[0]


def grab_screen_with_size(max_width: int = 1280, quality: int = 70):
    """Devuelve (base64, (ancho, alto) reales) para que el agente acierte al clicar."""
    return _grab(max_width, quality)


def grab_screen_full(quality: int = 70):
    """
    Captura el monitor primario a resolución real (1:1) sin redimensionar.
    Devuelve (base64 JPEG, (ancho, alto)) con las coordenadas que usa pyautogui.
    """
    from PIL import ImageGrab

    image = ImageGrab.grab(all_screens=False)
    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, format="JPEG", quality=quality)
    return base64.b64encode(buffer.getvalue()).decode("ascii"), image.size


@tools_registry.register(
    name="look_at_screen",
    description=(
        "Observa la captura del monitor primario a resolución real."
    ),
    parameters={
        "type": "object",
        "properties": {"max_width": {"type": "integer"}},
        "required": [],
    },
)
def look_at_screen(max_width: int = 1280) -> Dict[str, Any]:
    if platform.system() != "Windows":
        raise RuntimeError("La captura solo está habilitada en Windows.")
    width = max(480, min(1600, int(max_width)))
    _, size = grab_screen_with_size(max_width=width)
    return {
        "status": "captured",
        "max_width": width,
        "screen": f"{size[0]}x{size[1]}",
        "note": (
            "En modo agente, Zero entrega la imagen al modelo de visión."
        ),
    }


@tools_registry.register(
    name="capture_screen",
    description="Captura la pantalla principal y devuelve una imagen base64.",
    parameters={"type": "object", "properties": {}},
)
def capture_screen() -> Dict[str, Any]:
    if platform.system() != "Windows":
        raise RuntimeError("La captura integrada solo está habilitada en Windows.")
    try:
        from PIL import ImageGrab
    except ImportError as exc:
        raise RuntimeError("Instala Pillow para habilitar capturas de pantalla.") from exc

    image = ImageGrab.grab(all_screens=True)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return {
        "mime": "image/png",
        "data": base64.b64encode(buffer.getvalue()).decode("ascii"),
        "width": image.width,
        "height": image.height,
    }


@tools_registry.register(
    name="open_allowed_app",
    description="Abre una aplicación previamente incluida en la allowlist.",
    parameters={
        "type": "object",
        "properties": {"app": {"type": "string"}},
        "required": ["app"],
    },
)
def open_allowed_app(app: str) -> Dict[str, Any]:
    normalized = app.strip().lower()
    configured = {
        Path(value).name.lower(): value for value in settings.control_allowed_apps
    }
    target = configured.get(normalized)
    if target is None:
        raise PermissionError("La aplicación no está en la allowlist.")
    subprocess.Popen([target], shell=False)
    return {"status": "started", "app": target}


@tools_registry.register(
    name="open_browser_url",
    description="Abre una URL HTTP(S) en el navegador predeterminado.",
    parameters={
        "type": "object",
        "properties": {"url": {"type": "string"}},
        "required": ["url"],
    },
)
def open_browser_url(url: str) -> Dict[str, Any]:
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Solo se permiten URLs HTTP(S) válidas.")
    from tools.apps import open_in_opera

    result = open_in_opera(parsed.geturl())
    return {"status": "opened", "url": result["url"], "browser": result["browser"]}


@tools_registry.register(
    name="read_allowed_file",
    description="Lee un archivo de texto dentro de una carpeta permitida.",
    parameters={
        "type": "object",
        "properties": {"path": {"type": "string"}},
        "required": ["path"],
    },
)
def read_allowed_file(path: str) -> Dict[str, Any]:
    target = _allowed_path(path)
    if not target.is_file() or target.stat().st_size > 2 * 1024 * 1024:
        raise ValueError("El archivo debe existir, ser texto y pesar como máximo 2 MB.")
    return {"path": str(target), "content": target.read_text(encoding="utf-8")}


@tools_registry.register(
    name="write_allowed_file",
    description="Escribe un archivo dentro de una carpeta permitida; requiere confirmación.",
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "content": {"type": "string"},
            "confirmed": {"type": "boolean"},
        },
        "required": ["path", "content", "confirmed"],
    },
)
def write_allowed_file(path: str, content: str, confirmed: bool = False) -> Dict[str, Any]:
    if not confirmed:
        raise PermissionError("La escritura requiere confirmación explícita.")
    target = _allowed_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return {"path": str(target), "bytes_written": len(content.encode("utf-8"))}
