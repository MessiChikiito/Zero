import os
import sys
import platform
import subprocess
import shutil
import getpass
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