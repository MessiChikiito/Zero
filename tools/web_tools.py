import webbrowser
import urllib.parse

from tools.registry import tools_registry


@tools_registry.register(
    name="search_web",
    description="Busca información en Internet usando el navegador.",
    parameters={
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Texto a buscar"
            }
        },
        "required": ["query"]
    }
)
def search_web(query: str):

    encoded = urllib.parse.quote_plus(query)

    url = f"https://www.google.com/search?q={encoded}"

    webbrowser.open(url)

    return {
        "query": query,
        "url": url,
        "status": "opened"
    }