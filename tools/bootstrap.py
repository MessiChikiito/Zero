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
    import tools.pc_control  # noqa: F401
    import tools.apps  # noqa: F401
    import tools.windows_control  # noqa: F401
    import tools.input_control  # noqa: F401
    import tools.anchors  # noqa: F401
    import tools.browser_control  # noqa: F401
    import tools.web_search  # noqa: F401
    import tools.docx_tools  # noqa: F401
    import tools.pvz_knowledge  # noqa: F401
    import tools.pvz_lore  # noqa: F401
    import tools.pvz_teach  # noqa: F401
    import tools.pvz_embed  # noqa: F401
    import tools.pvz_autotrain  # noqa: F401
    import tools.pvz_sessions  # noqa: F401
    import tools.pvz_cells  # noqa: F401
    import tools.pvz_signals  # noqa: F401
    import tools.pvz_belief  # noqa: F401
    import tools.pvz_devtools  # noqa: F401
    import tools.pvz_episodes  # noqa: F401
    import tools.pvz_curriculum  # noqa: F401
