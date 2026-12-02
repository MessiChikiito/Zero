from typing import Dict, Any, Callable, List


class ToolRegistry:
    """
    Registro simple y ampliable de herramientas.
    """

    def __init__(self):
        self._registry: Dict[str, Dict[str, Any]] = {}

    def register(self, name: str, description: str, parameters: Dict[str, Any]):
        def decorator(func: Callable):
            self._registry[name] = {
                "name": name,
                "description": description,
                "parameters": parameters,
                "func": func,
            }
            return func
        return decorator

    def list_tools(self) -> List[Dict[str, Any]]:
        return [
            {
                "name": info["name"],
                "description": info["description"],
                "parameters": info["parameters"],
            }
            for info in self._registry.values()
        ]

    def execute(self, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        if name not in self._registry:
            return {
                "success": False,
                "error": f"La herramienta '{name}' no existe en el registro.",
            }

        tool_info = self._registry[name]
        func = tool_info["func"]

        schema = tool_info.get("parameters") or {}
        properties = schema.get("properties") or {}
        if properties:
            # El modelo a veces inventa argumentos (p. ej. "profile"); se ignoran
            # en lugar de tumbar una accion que por lo demas era correcta.
            arguments = {key: value for key, value in arguments.items() if key in properties}
        required = [item for item in schema.get("required", []) if item not in arguments]
        if required:
            return {
                "success": False,
                "tool": name,
                "error": (
                    f"Faltan argumentos obligatorios: {required}. "
                    f"Esquema esperado: {schema}"
                ),
            }

        try:
            result = func(**arguments)
            if isinstance(result, dict):
                failed = any(result.get(key) is False for key in ("success", "ok", "sent", "found", "applied"))
                if name == "browser_navigate" and isinstance(result.get("status"), int):
                    failed |= result["status"] >= 400
                if failed:
                    return {
                        "success": False,
                        "tool": name,
                        "result": result,
                        "error": result.get("error") or result.get("reason") or "El resultado de la herramienta indica un fallo.",
                    }
            return {
                "success": True,
                "tool": name,
                "result": result,
            }
        except TypeError as e:
            return {
                "success": False,
                "tool": name,
                "error": f"Parámetros inválidos: {str(e)}",
            }
        except Exception as e:
            return {
                "success": False,
                "tool": name,
                "error": f"Error al ejecutar la herramienta: {str(e)}",
            }


tools_registry = ToolRegistry()