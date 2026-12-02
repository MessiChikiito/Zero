from tools.registry import tools_registry


@tools_registry.register(
    name="search_web",
    description="Busca en Internet abriendo la busqueda en el Opera del usuario.",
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

    from tools.apps import search_in_opera

    result = search_in_opera(query, "google")

    return {
        "query": query,
        "url": result["url"],
        "browser": result["browser"],
        "results": result["results"],
        "status": "opened"
    }
