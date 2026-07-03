def load_tools() -> None:
    """
    Importa los modulos que registran herramientas en tools.registry.

    Las herramientas se registran por efecto del decorador @tools_registry.register,
    asi que centralizamos aqui la lista de modulos activos del agente.
    """
    import tools.file_tools  # noqa: F401
    import tools.memory_tools  # noqa: F401
    import tools.open_url  # noqa: F401
    import tools.system_tools  # noqa: F401
    import tools.web_tools  # noqa: F401
