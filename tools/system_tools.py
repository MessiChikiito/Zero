import os
import sys
import platform
import subprocess
import shutil
import getpass
import time
from typing import Dict, Any

from tools.registry import tools_registry


@tools_registry.register(
    name="get_system_status",
    description="Obtiene información viva del sistema operativo local.",
    parameters={
        "type": "object",
        "properties": {}
    }
)
def get_system_status() -> Dict[str, Any]:
    free_gb = 0.0
    try:
        total, used, free = shutil.disk_usage(os.getcwd())
        free_gb = round(free / (2**30), 2)
    except Exception:
        pass

    try:
        active_user = getpass.getuser()
    except Exception:
        active_user = "LocalUser"

    return {
        "os": platform.system(),
        "os_release": platform.release(),
        "architecture": platform.machine(),
        "processor": platform.processor(),
        "python_version": sys.version.split()[0],
        "disk_free_gb": free_gb,
        "active_user": active_user,
    }


@tools_registry.register(
    name="list_directory",
    description="Lista los archivos y carpetas de una ruta local.",
    parameters={
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Ruta de la carpeta a listar."
            }
        },
        "required": []
    }
)
def list_directory(path: str = ".") -> Dict[str, Any]:
    resolved_path = os.path.abspath(path)

    if not os.path.exists(resolved_path):
        raise FileNotFoundError(f"La ruta '{resolved_path}' no existe.")

    if not os.path.isdir(resolved_path):
        raise NotADirectoryError(f"'{resolved_path}' no es una carpeta.")

    items = []
    for item in os.listdir(resolved_path):
        full_item_path = os.path.join(resolved_path, item)
        is_dir = os.path.isdir(full_item_path)

        size = 0
        if not is_dir:
            try:
                size = os.path.getsize(full_item_path)
            except Exception:
                size = 0

        items.append({
            "name": item,
            "type": "folder" if is_dir else "file",
            "size_bytes": size,
            "readable_size": "-" if is_dir else f"{round(size / 1024, 2)} KB",
        })

    return {
        "resolved_path": resolved_path,
        "total_items": len(items),
        "items": items[:100],
    }


@tools_registry.register(
    name="open_local_app",
    description="Abre una app local segura como notepad, calc o explorer.",
    parameters={
        "type": "object",
        "properties": {
            "app_name": {
                "type": "string",
                "description": "notepad, calc o explorer"
            }
        },
        "required": ["app_name"]
    }
)
def open_local_app(app_name: str) -> Dict[str, Any]:
    system = platform.system().lower()
    app_normalized = app_name.lower().strip()

    if system == "windows":
        cmd_map = {
            "notepad": ["notepad.exe"],
            "calc": ["calc.exe"],
            "explorer": ["explorer.exe", "."],
        }
    elif system == "darwin":
        cmd_map = {
            "notepad": ["open", "-a", "TextEdit"],
            "calc": ["open", "-a", "Calculator"],
            "explorer": ["open", "."],
        }
    else:
        cmd_map = {
            "notepad": ["gedit"],
            "calc": ["gnome-calculator"],
            "explorer": ["xdg-open", "."],
        }

    if app_normalized not in cmd_map:
        raise ValueError(
            f"Aplicación '{app_name}' no soportada. Usa: {list(cmd_map.keys())}"
        )

    subprocess.Popen(
        cmd_map[app_normalized],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    return {
        "status": "triggered",
        "app_called": app_normalized,
        "operating_system": platform.system(),
        "message": f"Se abrió {app_normalized} correctamente.",
    }
@tools_registry.register(
    name="open_steam_game",
    description=(
        "Abre un juego instalado de Steam por su App ID (usa steam://rungameid). "
        "Requiere confirmación."
    ),
    parameters={
        "type": "object",
        "properties": {
            "app_id": {"type": "string"},
            "confirmed": {"type": "boolean"},
        },
        "required": ["app_id", "confirmed"],
    },
)
def open_steam_game(app_id: str, confirmed: bool = False) -> Dict[str, Any]:
    if not confirmed:
        raise PermissionError("Abrir un juego requiere confirmación explícita.")
    if platform.system() != "Windows":
        raise RuntimeError("Steam solo está soportado en Windows.")

    value = str(app_id).strip()
    if not value.isdigit():
        raise ValueError("app_id debe ser numérico (ej. 105600 para Terraria).")

    url = f"steam://rungameid/{value}"
    os.startfile(url)
    return {"launched": value, "protocol": url}


def _wallpaper_engine_dir():
    candidates = [
        os.getenv("WALLPAPER_ENGINE_DIR", ""),
        r"D:\SteamLibrary\steamapps\common\wallpaper_engine",
        r"C:\Program Files (x86)\Steam\steamapps\common\wallpaper_engine",
        r"C:\Program Files\Steam\steamapps\common\wallpaper_engine",
    ]
    for candidate in candidates:
        if candidate and os.path.isfile(os.path.join(candidate, "wallpaper64.exe")):
            return candidate
    raise RuntimeError(
        "No encuentro Wallpaper Engine. Define WALLPAPER_ENGINE_DIR en .env."
    )


def _resolve_wallpaper(target: str) -> str:
    from pathlib import Path

    we_dir = Path(_wallpaper_engine_dir())
    roots = [we_dir / "projects"]
    # La biblioteca de workshop vive junto a steamapps.
    workshop = we_dir.parent.parent / "workshop" / "content" / "431960"
    roots.append(workshop)

    candidate = Path(target)
    if not candidate.suffix:
        candidate = candidate / "project.json"
    if not candidate.is_absolute():
        candidate = workshop / candidate

    resolved = candidate.resolve()
    if not any(resolved == root.resolve() or root.resolve() in resolved.parents for root in roots):
        raise PermissionError(
            "El fondo debe estar dentro de la biblioteca de Wallpaper Engine."
        )
    if not resolved.is_file():
        raise FileNotFoundError(f"No existe el fondo: {resolved}")
    return str(resolved)


def _current_wallpaper() -> str:
    import json
    from pathlib import Path

    config = Path(_wallpaper_engine_dir()) / "config.json"
    try:
        data = json.loads(config.read_text(encoding="utf-8"))
    except Exception:
        return ""
    for user_value in data.values():
        if not isinstance(user_value, dict):
            continue
        try:
            monitors = user_value["general"]["wallpaperconfig"]["selectedwallpapers"]
        except (KeyError, TypeError):
            continue
        for monitor in monitors.values():
            if isinstance(monitor, dict) and monitor.get("file"):
                return monitor["file"]
    return ""


@tools_registry.register(
    name="wallpaper_engine",
    description=(
        "Controla Wallpaper Engine: action='set' cambia el fondo (target = id de "
        "workshop o ruta a project.json), 'pause' lo pausa y 'play' lo reanuda. "
        "Requiere confirmación."
    ),
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string"},
            "target": {"type": "string"},
            "confirmed": {"type": "boolean"},
        },
        "required": ["action", "confirmed"],
    },
)
def wallpaper_engine(
    action: str,
    target: str = "",
    confirmed: bool = False,
) -> Dict[str, Any]:
    if not confirmed:
        raise PermissionError("Controlar Wallpaper Engine requiere confirmación.")
    if platform.system() != "Windows":
        raise RuntimeError("Wallpaper Engine solo está soportado en Windows.")

    we_dir = _wallpaper_engine_dir()
    exe = os.path.join(we_dir, "wallpaper64.exe")
    action = (action or "").strip().lower()

    if action == "set":
        if not target:
            raise ValueError("Para action='set' indica target (id o project.json).")
        path = _resolve_wallpaper(target)
        subprocess.Popen(
            [exe, "-control", "openWallpaper", "-file", path],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        wanted = path.replace("\\", "/").lower()
        applied = False
        for _ in range(30):
            if _current_wallpaper().replace("\\", "/").lower() == wanted:
                applied = True
                break
            time.sleep(0.1)
        return {"action": "set", "requested": path, "applied": applied, "current": _current_wallpaper()}

    if action in {"pause", "play"}:
        subprocess.Popen(
            [exe, "-control", action],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        time.sleep(1.0)
        return {"action": action, "current": _current_wallpaper()}

    if action == "status":
        return {"action": "status", "current": _current_wallpaper()}

    raise ValueError("action debe ser 'set', 'pause', 'play' o 'status'.")
