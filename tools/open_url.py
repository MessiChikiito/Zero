import webbrowser

from tools.apps import open_in_opera
from tools.registry import tools_registry


@tools_registry.register(
    name="open_url",
    description="Abre una URL en el Opera del usuario (su perfil y su sesion real).",
    parameters={
        "type": "object",
        "properties": {
            "url": {
                "type": "string"
            }
        },
        "required": ["url"]
    }
)
def open_url(url: str):

    try:
        result = open_in_opera(url)
    except ValueError:
        # Solo HTTP(S) pasa por Opera; otros esquemas quedan en el sistema.
        webbrowser.open(url)
        return {
            "status": "opened",
            "url": url,
            "browser": "sistema"
        }

    return {
        "status": result["status"],
        "url": result["url"],
        "browser": result["browser"]
    }
