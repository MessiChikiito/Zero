import os
from typing import Dict, Any

from tools.registry import tools_registry


@tools_registry.register(
    name="read_file",
    description="Lee un archivo de texto local y devuelve su contenido.",
    parameters={
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Ruta completa del archivo."
            }
        },
        "required": ["path"]
    }
)
def read_file(path: str) -> Dict[str, Any]:
    resolved_path = os.path.abspath(path)

    if not os.path.exists(resolved_path):
        raise FileNotFoundError(f"El archivo '{resolved_path}' no existe.")

    if not os.path.isfile(resolved_path):
        raise IsADirectoryError(f"'{resolved_path}' no es un archivo.")

    with open(resolved_path, "r", encoding="utf-8") as f:
        content = f.read()

    return {
        "path": resolved_path,
        "content": content[:50000],
    }


@tools_registry.register(
    name="write_file",
    description="Crea o sobrescribe un archivo de texto local.",
    parameters={
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Ruta del archivo."
            },
            "content": {
                "type": "string",
                "description": "Contenido a escribir."
            }
        },
        "required": ["path", "content"]
    }
)
def write_file(path: str, content: str) -> Dict[str, Any]:
    resolved_path = os.path.abspath(path)
    parent_dir = os.path.dirname(resolved_path)

    if parent_dir and not os.path.exists(parent_dir):
        os.makedirs(parent_dir, exist_ok=True)

    with open(resolved_path, "w", encoding="utf-8") as f:
        f.write(content)

    return {
        "path": resolved_path,
        "bytes_written": len(content.encode("utf-8")),
        "status": "written",
    }


@tools_registry.register(
    name="append_file",
    description="Agrega contenido al final de un archivo de texto local.",
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "content": {"type": "string"}
        },
        "required": ["path", "content"]
    }
)
def append_file(path: str, content: str) -> Dict[str, Any]:
    resolved_path = os.path.abspath(path)
    parent_dir = os.path.dirname(resolved_path)

    if parent_dir and not os.path.exists(parent_dir):
        os.makedirs(parent_dir, exist_ok=True)

    with open(resolved_path, "a", encoding="utf-8") as f:
        f.write(content)

    return {
        "path": resolved_path,
        "bytes_appended": len(content.encode("utf-8")),
        "status": "appended",
    }


@tools_registry.register(
    name="delete_file",
    description="Elimina un archivo local.",
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string"}
        },
        "required": ["path"]
    }
)
def delete_file(path: str) -> Dict[str, Any]:
    resolved_path = os.path.abspath(path)

    if not os.path.exists(resolved_path):
        raise FileNotFoundError(f"El archivo '{resolved_path}' no existe.")

    if not os.path.isfile(resolved_path):
        raise IsADirectoryError(f"'{resolved_path}' no es un archivo.")

    os.remove(resolved_path)

    return {
        "path": resolved_path,
        "status": "deleted",
    }