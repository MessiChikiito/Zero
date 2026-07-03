import os
import sys
import platform
import subprocess
import shutil
from typing import Dict, Any, Callable, List, Optional

class ToolRegistry:
    """
    Registro simple y ampliable de herramientas del sistema (System Tools).
    Permite registrar funciones decorándolas y ejecutarlas por nombre de forma dinámica.
    Su diseño está alineado con la especificación de herramientas (Tool Calling)
    de modelos de lenguaje y facilita la futura migración a MCP (Model Context Protocol).
    """
    def __init__(self):
        self._registry: Dict[str, Dict[str, Any]] = {}

    def register(self, name: str, description: str, parameters: Dict[str, Any]):
        """
        Decorador para registrar herramientas.
        Recibe el nombre, la descripción y el esquema de parámetros del estilo JSON Schema.
        """
        def decorator(func: Callable):
            self._registry[name] = {
                "name": name,
                "description": description,
                "parameters": parameters,
                "func": func
            }
            return func
        return decorator

    def list_tools(self) -> List[Dict[str, Any]]:
        """Retorna la definición de todas las herramientas registradas (esquema para el LLM)"""
        return [
            {
                "name": info["name"],
                "description": info["description"],
                "parameters": info["parameters"]
            }
            for info in self._registry.values()
        ]

    def execute(self, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """
        Ejecuta una herramienta registrada por su nombre pasándole un diccionario de argumentos.
        Envuelve la llamada con controles de errores para no tirar el sistema.
        """
        if name not in self._registry:
            return {
                "success": False,
                "error": f"La herramienta '{name}' no existe en el registro del sistema."
            }

        tool_info = self._registry[name]
        func = tool_info["func"]

        try:
            # Ejecuta la función pasándole los argumentos mapeados
            result = func(**arguments)
            return {
                "success": True,
                "tool": name,
                "result": result
            }
        except TypeError as e:
            # Fallo por parámetros incorrectos o faltantes
            return {
                "success": False,
                "tool": name,
                "error": f"Fallo al invocar parámetros para la herramienta: {str(e)}"
            }
        except Exception as e:
            # Cualquier error crítico al correr la lógica interna de la herramienta
            return {
                "success": False,
                "tool": name,
                "error": f"Error crítico al ejecutar la herramienta: {str(e)}"
            }


# Instancia única para registrar herramientas del sistema de Jarvis
tools_registry = ToolRegistry()


# ==============================================================================
# DEFINICIÓN DE LAS PRIMERAS HERRAMIENTAS DE SISTEMA (SISTEMA OPERATIVO / WINDOWS)
# ==============================================================================

@tools_registry.register(
    name="get_system_status",
    description="Obtiene información viva del sistema operativo local (Sistema Operativo, procesador, memoria RAM y espacio libre).",
    parameters={
        "type": "object",
        "properties": {}
    }
)
def get_system_status() -> Dict[str, Any]:
    """Obtiene especificaciones y estado dinámico rápido del ordenador."""
    # Obtenemos espacio en disco
    free_gb = 0.0
    try:
        total, used, free = shutil.disk_usage("/")
        free_gb = round(free / (2**30), 2)  # Convertir a Gigabytes
    except Exception:
        pass

    return {
        "os": platform.system(),
        "os_release": platform.release(),
        "architecture": platform.machine(),
        "processor": platform.processor(),
        "python_version": sys.version.split()[0],
        "disk_free_gb": free_gb,
        "active_user": os.getlogin() if hasattr(os, "getlogin") else "LocalUser"
    }

@tools_registry.register(
    name="open_url",
    description="Abre una URL en el navegador predeterminado.",
    parameters={
        "type": "object",
        "properties": {
            "url": {
                "type": "string",
                "description": "URL completa a abrir"
            }
        },
        "required": ["url"]
    }
)
@tools_registry.register(
    name="open_calculator",
    description="Abre la calculadora de Windows.",
    parameters={
        "type": "object",
        "properties": {}
    }
)
def open_calculator():
    return open_local_app("calc")

def open_url(url: str) -> Dict[str, Any]:
    import webbrowser
    webbrowser.open(url)
    return {
        "status": "opened",
        "url": url
    }

@tools_registry.register(
    name="read_file",
    description="Lee un archivo de texto local y devuelve su contenido.",
    parameters={
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Ruta completa del archivo a leer."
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
        "content": content[:20000]
    }

@tools_registry.register(
    name="list_directory",
    description="Muestra los elementos (archivos y carpetas) de una ubicación del disco local de forma amigable.",
    parameters={
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Ruta de la carpeta que se desea leer. Si se deja en blanco o es '.', usará la carpeta actual."
            }
        },
        "required": []
    }
)
def list_directory(path: str = ".") -> Dict[str, Any]:
    """Lista de archivos y directorios contenidos en una ruta específica."""
    resolved_path = os.path.abspath(path)
    
    # Validación básica de existencia
    if not os.path.exists(resolved_path):
        raise FileNotFoundError(f"La ubicación '{resolved_path}' no existe en el disco.")
    
    if not os.path.isdir(resolved_path):
        raise NotADirectoryError(f"La ruta '{resolved_path}' no es una carpeta, es un archivo.")

    items = []
    for item in os.listdir(resolved_path):
        full_item_path = os.path.join(resolved_path, item)
        is_dir = os.path.isdir(full_item_path)
        size = 0 if is_dir else os.path.getsize(full_item_path)
        items.append({
            "name": item,
            "type": "folder" if is_dir else "file",
            "size_bytes": size,
            "readable_size": f"{round(size / 1024, 2)} KB" if not is_dir else "-"
        })

    return {
        "resolved_path": resolved_path,
        "total_items": len(items),
        "items": items[:100]  # Limitar a máximo 100 elementos por si se lista un directorio muy grande
    }


@tools_registry.register(
    name="open_local_app",
    description="Dispara/abre una aplicación típica o una carpeta directamente en tu PC con Windows (ej: notepad, calculator, explorer).",
    parameters={
        "type": "object",
        "properties": {
            "app_name": {
                "type": "string",
                "description": "Identificador o ejecutable de la app. Opciones seguras: 'notepad', 'calc' (calculadora), 'explorer' (explorador de archivos, abre carpeta actual)."
            }
        },
        "required": ["app_name"]
    }
)
def open_local_app(app_name: str) -> Dict[str, Any]:
    """Abre aplicaciones del sistema de forma no bloqueante."""
    system = platform.system().lower()
    
    # Esta base está optimizada para el PC Windows del cliente
    if system != "windows":
        # Logica genérica de fallback para macOS y Linux
        if system == "darwin":  # macOS
            cmd_map = {"notepad": ["open", "-a", "TextEdit"], "calc": ["open", "-a", "Calculator"], "explorer": ["open", "."]}
        else:  # Linux o similar
            cmd_map = {"notepad": ["gedit"], "calc": ["gnome-calculator"], "explorer": ["xdg-open", "."]}
    else:
        # Mapeos nativos para Windows
        cmd_map = {
            "notepad": ["notepad.exe"],
            "calc": ["calc.exe"],
            "explorer": ["explorer.exe", "."]
        }

    app_normalized = app_name.lower().strip()
    
    if app_normalized not in cmd_map:
        # Permitimos intentar comandos del sistema directo que sean seguros, o fallamos si no coincide
        # Para seguridad e higiene limitamos a un conjunto acotado e invitamos a extenderlo.
        raise ValueError(
            f"Aplicación '{app_name}' no soportada por razones de seguridad. "
            f"Usa una de las siguientes: {list(cmd_map.keys())}"
        )

    # Dispara de forma no bloqueante (Popen en vez de run/check_output) para no congelar la API
    subprocess.Popen(cmd_map[app_normalized], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    
    return {
        "status": "triggered",
        "app_called": app_normalized,
        "operating_system": platform.system(),
        "message": f"Se ha enviado la instrucción de abrir {app_normalized} de forma asíncrona."
    }


# Prueba de diagnóstico rápida
if __name__ == "__main__":
    print("=== TEST DE HERRAMIENTAS REGISTRADAS ===")
    print("Herramientas disponibles:")
    for t in tools_registry.list_tools():
        print(f" - {t['name']}: {t['description']}")
        
    print("\nEjecutando get_system_status:")
    print(tools_registry.execute("get_system_status", {}))
    
    print("\nIntentando levantar calculadora de forma segura:")
    # Solo imprimirá el mapeado o tirará error si corre fuera de un OS principal
    try:
        resultado = tools_registry.execute("open_local_app", {"app_name": "calc"})
        print(resultado)
    except Exception as err:
        print("Error de test:", err)
