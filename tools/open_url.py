import webbrowser

from tools.registry import tools_registry


@tools_registry.register(
    name="open_url",
    description="Abre una URL en el navegador.",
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

    webbrowser.open(url)

    return {
        "status": "opened",
        "url": url
    }