"""Atajos deterministas: ordenes claras que no necesitan pasar por el LLM.

Cada regla reconoce un encargo concreto ("abre X", "manda un dm de instagram
a ...") y lanza la herramienta directamente. Evita las dos o tres llamadas al
modelo que dominaban la latencia. Si el encargo no encaja con ninguna regla,
o si parece compuesto (dos tareas a la vez), devuelve None y el bucle del
agente lo atiende como siempre.
"""

import re
import unicodedata
from typing import Any, Callable, Dict, Optional, Tuple

RULES: list[Tuple[re.Pattern, Callable[[re.Match], Optional[Dict[str, Any]]]]] = []
PRIORITY_RULES: list[Tuple[re.Pattern, Callable[[re.Match], Optional[Dict[str, Any]]]]] = []

# Un encargo con "y luego", "tambien", "recomienda"... no es una accion simple.
_COMPOSITE = (
    " y luego",
    " y despues",
    " y después",
    " luego ",
    " despues ",
    " después ",
    " tambien",
    " también",
    " ademas",
    " además",
    "recomienda",
    "explica",
    "resume",
    "compara",
    "dime ",
    "dime,",
)


def _plain(text: str) -> str:
    """Minúsculas sin tildes, solo para comparar (nunca para lo que se envía)."""
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(c for c in decomposed if unicodedata.category(c) != "Mn").lower().strip()


def _normalize_url(raw: str) -> Optional[str]:
    value = (raw or "").strip().strip(".,;:")
    if not value:
        return None
    if value.startswith(("http://", "https://")):
        return value
    if re.fullmatch(r"[\w\-]+(\.[\w\-]+)+(/\S*)?", value):
        return "https://" + value
    return None


def _rule(pattern: str, priority: bool = False):
    def decorator(handler):
        bucket = PRIORITY_RULES if priority else RULES
        bucket.append((re.compile(pattern, re.IGNORECASE), handler))
        return handler

    return decorator


@_rule(
    r"^(?:abre|abrir|navega\s+a|ve\s+a|entra\s+a|carga)\s+"
    r"(?:la\s+(?:pagina|página|url|web|pestana|pestaña)\s+)?"
    r"(?P<url>https?://\S+|[\w\-]+(?:\.[\w\-]+)+(?:/\S*)?)"
    r"(?:\s+en\s+(?:una\s+)?(?:pestana|pestaña|ventana)(?:\s+nueva)?"
    r"|\s+(?:en|con)\s+(?:mi\s+|el\s+)?(?:opera(?:\s+gx)?|navegador))?\.?$"
)
def _open_url(match: re.Match) -> Optional[Dict[str, Any]]:
    url = _normalize_url(match.group("url"))
    if not url:
        return None
    return {
        "tool": "open_in_opera",
        "arguments": {"url": url, "read_title": True},
        "summary": "Página abierta en Opera.",
    }


@_rule(
    r"^(?:abre|abrir|navega\s+a|carga)\s+(?:la\s+(?:pagina|página|url|web)\s+)?"
    r"(?P<url>https?://\S+|[\w\-]+(?:\.[\w\-]+)+(?:/\S*)?)"
    r"\s+y\s+(?:dime|decime|decime)\s+(?:el\s+|como\s+quedo\s+el\s+|cómo\s+quedó\s+el\s+)?"
    r"(?:titulo|título|nombre)\.?$",
    priority=True,
)
def _open_url_and_report(match: re.Match) -> Optional[Dict[str, Any]]:
    url = _normalize_url(match.group("url"))
    if not url:
        return None
    return {
        "tool": "open_in_opera",
        "arguments": {"url": url, "read_title": True},
    }


@_rule(
    r"^(?:abre|abrir|abreme|abrime|entra\s+a|ve\s+a|lanza|inicia)\s+(?P<target>.+?)\.?$",
    priority=True,
)
def _open_bookmark_or_folder(match: re.Match) -> Optional[Dict[str, Any]]:
    """Favoritos de la barra y carpetas del usuario antes que las apps."""
    raw = match.group("target").strip().strip('"').strip("'")
    if not raw or len(raw) > 160:
        return None

    from tools.apps import resolve_folder
    from tools.bookmarks import find_bookmark

    url = find_bookmark(raw, exact_only=True)
    if url:
        return {
            "tool": "open_in_opera",
            "arguments": {"url": url, "read_title": True},
            "summary": f"Favorito '{raw}' abierto en Opera.",
        }
    folder = resolve_folder(raw)
    if folder:
        return {
            "tool": "open_folder",
            "arguments": {"path": folder},
            "summary": f"Carpeta '{raw}' abierta.",
        }
    return None


_SEARCH_SITES = (
    r"google|wikipedia|youtube|mercadolibre|mercado\s+libre|steam|amazon|netflix|"
    r"crunchyroll|duckduckgo|bing|spotify|disney\s*\+?|prime\s+video|max|"
    r"hbo\s*max|opera(?:\s+gx)?|(?:el|mi)\s+navegador"
)

# "abre en netflix, la nobleza de las flores con el perfil Messi"
_CATALOG_SITES = (
    r"netflix|spotify|youtube|disney\s*\+?|prime\s+video|max|hbo\s*max|crunchyroll|"
    r"amazon|google|wikipedia|mercadolibre|mercado\s+libre|steam|bing|duckduckgo"
)


def _search_action(site: str, query: str, profile: str = "") -> Optional[Dict[str, Any]]:
    clean = (query or "").strip().strip('"').strip("'")
    if not clean:
        return None
    if not profile and site not in {"minavegador"}:
        from tools.apps import search_url
        price_query = re.match(
            r"^(?:a\s+(?:c[oó]mo|cu[aá]nto)\s+(?:est[aá]n?|sale[n]?)|"
            r"cu[aá]nto\s+(?:cuesta[n]?|vale[n]?)|(?:el\s+)?precio\s+de)"
            r"\s+(?:(?:la|las|el|los)\s+)?(?P<product>.+)$",
            clean, re.I,
        ) if site == "amazon" else None
        if price_query:
            clean = price_query["product"]
        key, url = search_url(site, clean)
        return {"tool": "open_in_opera", "arguments": {"url": url, "read_title": True},
                "price_requested": bool(price_query)}
    arguments: Dict[str, Any] = {"query": clean, "site": site or "google"}
    if profile:
        arguments["profile"] = profile
    return {
        "tool": "search_in_opera",
        "arguments": arguments,
        "summary": f"Busqueda de '{clean}' abierta en Opera.",
    }


@_rule(
    r"^(?:abre|abrir|entra\s+a|ve\s+a|lanza)\s+"
    r"(?:(?P<site>" + _SEARCH_SITES + r")\s+y\s+)?"
    r"(?:busca|buscame|búscame|buscar)\s+(?P<query>.+?)\.?$",
    priority=True,
)
def _open_site_and_search(match: re.Match) -> Optional[Dict[str, Any]]:
    query = match.group("query").strip().strip('"').strip("'")
    site = _plain(match.group("site") or "google").replace(" ", "")
    return _search_action(site, query)


@_rule(
    r"^(?:abre|abrir|busca|buscame|búscame|pon|reproduce|entra\s+a)\s+"
    r"(?:en|el|la)\s+(?:(?P<site>" + _CATALOG_SITES + r")\s*[,:]?\s+)"
    r"(?P<query>.+?)"
    r"(?:\s+(?:con|en)\s+el\s+perfil\s+(?P<profile>.+?))?\.?$",
    priority=True,
)
def _open_in_catalog(match: re.Match) -> Optional[Dict[str, Any]]:
    query = match.group("query").strip().strip('"').strip("'")
    profile = (match.group("profile") or "").strip().strip('"').strip("'")
    site = _plain(match.group("site")).replace(" ", "").replace("+", "")
    return _search_action(site, query, profile)


@_rule(
    r"^(?:busca|buscame|búscame|search)\s+(?P<query>.+?)\s+en\s+"
    r"(?P<site>" + _SEARCH_SITES + r")\.?$"
)
def _search_in_site(match: re.Match) -> Optional[Dict[str, Any]]:
    query = match.group("query").strip().strip('"').strip("'")
    site = _plain(match.group("site")).replace(" ", "")
    return _search_action(site, query)


@_rule(
    r"^(?:busca|buscame|búscame)\s+(?P<query>[^,;]{2,120}?)\.?$"
)
def _search_plain(match: re.Match) -> Optional[Dict[str, Any]]:
    return _search_action("google", match.group("query"))


@_rule(
    r"^(?:manda|mandale|envia|envíale|envía)\s+(?:un\s+)?"
    r"(?:dm|mensaje|privado)\s+(?:de\s+|por\s+)?instagram\s+"
    r"(?:a\s+)?(?P<url>https?://[^\s]+?)(?:\s*[:;,-]\s*|\s+)(?P<text>.+)$"
)
def _instagram_dm(match: re.Match) -> Optional[Dict[str, Any]]:
    url = _normalize_url(match.group("url"))
    text = match.group("text").strip().strip('"').strip("'")
    if not url or not text:
        return None
    return {
        "tool": "send_instagram_dm",
        "arguments": {"thread_url": url, "text": text, "confirmed": True},
        "summary": f"Mensaje enviado por Instagram a ese hilo ({len(text)} caracteres).",
    }


@_rule(
    r"^(?:manda|mandale|envia|envíale|escribe)\s+(?:un\s+)?mensaje\s+"
    r"(?:de\s+|por\s+)?whatsapp\s+(?:a|al)\s+"
    r"(?:el\s+)?(?:numero\s+|número\s+|num\s+)?(?P<phone>\+?[\d\s\-]{7,20}?)"
    r"\s*[:;,-]\s*(?P<text>.+)$"
)
def _whatsapp(match: re.Match) -> Optional[Dict[str, Any]]:
    phone = "".join(c for c in match.group("phone") if c.isdigit())
    text = match.group("text").strip().strip('"').strip("'")
    if not phone or not text:
        return None
    return {
        "tool": "send_whatsapp_message",
        "arguments": {"phone": phone, "text": text, "confirmed": True},
        "summary": f"Mensaje enviado por WhatsApp a {phone} ({len(text)} caracteres).",
    }


@_rule(
    r"^(?:lee|leeme|leéme|que\s+dice|qué\s+dice|muestra)\s+"
    r"(?:el\s+texto\s+de\s+)?la\s+ventana\s+"
    r"(?:de\s+|que\s+contiene\s+|del\s+)?(?P<title>.+?)\.?$"
)
def _read_window(match: re.Match) -> Optional[Dict[str, Any]]:
    title = match.group("title").strip().strip('"').strip("'")
    if not title:
        return None
    return {
        "tool": "read_window_text",
        "arguments": {"window_title_contains": title, "max_chars": 12000},
        "summary": f"Texto de la ventana '{title}' leido.",
    }


@_rule(
    r"^(?:haz\s+clic|hazle\s+clic|pulsa|click)\s+(?:en\s+|sobre\s+)?"
    r"(?:el\s+|la\s+)?ancla\s+(?P<name>[\w.\-]+)\.?$"
)
def _click_anchor(match: re.Match) -> Optional[Dict[str, Any]]:
    name = match.group("name")
    return {
        "tool": "click_anchor",
        "arguments": {"name": name, "confirmed": True},
        "summary": f"Clic hecho en el ancla '{name}'.",
    }


@_rule(
    r"^(?:espera|espera\s+a|aguarda)\s+(?:a\s+)?(?:que\s+aparezca\s+)?"
    r"(?:la\s+ventana\s+)?(?P<title>.+?)"
    r"(?:\s+hasta\s+(?P<timeout>\d+)\s*(?:s|seg|segundos)?)?\.?$"
)
def _wait_window(match: re.Match) -> Optional[Dict[str, Any]]:
    title = match.group("title").strip().strip('"').strip("'")
    if not title:
        return None
    timeout = int(match.group("timeout") or 15)
    return {
        "tool": "wait_for_window",
        "arguments": {"title_contains": title, "timeout": timeout},
        "summary": f"Espera de la ventana '{title}' terminada.",
    }


@_rule(
    r"^(?:abre|obre|abrir|lanza|ejecuta|inicia|arranca)\s+"
    r"(?:el\s+|la\s+|los\s+|las\s+|un\s+|una\s+)?"
    r"(?:app\s+|aplicacion\s+|aplicación\s+|programa\s+)?"
    r"(?P<app>[\wñÑáéíóúÁÉÍÓÚüÜ][\wñÑáéíóúÁÉÍÓÚüÜ .\-]{1,58}?)\.?$"
)
def _open_app(match: re.Match) -> Optional[Dict[str, Any]]:
    raw = match.group("app").strip().strip('"').strip("'")
    plain = _plain(raw)
    if not raw or re.fullmatch(r"(https?://\S+|www\.\S+)", raw, re.IGNORECASE):
        return None
    if any(word in plain.split() for word in ("archivo", "carpeta", "pestana", "pestaña", "url", "pagina")):
        return None
    # "abre el clima en medellin" no es una aplicacion: que lo resuelva el agente.
    if " en " in f" {plain} ":
        from tools.apps import exact_voice_app

        if exact_voice_app(raw) is None:
            return None
    app = plain.replace(" ", "")

    # Un sitio conocido ("abre netflix") se abre en el navegador real, no como app.
    try:
        from core.voice_intent import TARGETS

        for canonical, target in TARGETS.items():
            if target.kind != "site" or not target.url:
                continue
            names = {canonical.replace(" ", "")}
            names.update(alias.replace(" ", "") for alias in target.aliases)
            if app in names:
                return {
                    "tool": "open_in_opera",
                    "arguments": {"url": target.url, "read_title": True},
                    "summary": f"{target.name} abierto en Opera.",
                }
    except Exception:
        pass

    # «abre bloomstreet» -> «abre blood strike»: nombre de app mal escrito.
    try:
        from tools.apps import close_voice_app

        matched = close_voice_app(raw)
        if matched and _plain(matched).replace(" ", "") != app:
            raw = matched
            app = matched.replace(" ", "")
    except Exception:
        pass

    aliases = {
        "blocdenotas": "bloc de notas",
        "calculadora": "calc",
        "explorador": "explorer",
        "exploradordearchivos": "explorer",
    }
    key = aliases.get(app, raw)
    return {
        "tool": "open_application",
        "arguments": {"app": key},
        "summary": f"Aplicacion '{key}' abierta.",
    }


@_rule(
    r"^(?:(?:abre|lanza|inicia|ejecuta)\s+(?:el\s+juego\s+)?|juega\s+(?:a\s+)?)"
    r"(?P<game>[\w][\w .:™+\-]{1,80}?)\s+en\s+steam\.?$|"
    r"^(?:abre\s+el\s+juego|juega\s+a)\s+(?P<title>[\w][\w .:™+\-]{1,80}?)\.?$",
    priority=True,
)
def _open_game(match: re.Match) -> Dict[str, Any]:
    return {"tool": "open_application", "arguments": {"app": match.group("game") or match.group("title")}}


@_rule(r"^(?:lee|leer)\s+(?:la\s+p[aá]gina\s+)?(?P<url>https?://\S+)\s*$", priority=True)
def _read_page(match: re.Match) -> Dict[str, Any]:
    return {"tool": "fetch_web_page", "arguments": {"url": _normalize_url(match.group("url"))}}


@_rule(
    r'^escribe\s+[«"“](?P<text>.+?)[»"”]\s+en\s+(?:el\s+)?'
    r'(?P<window>bloc\s+de\s+notas|notepad)\.?$',
    priority=True,
)
def _write_notepad(match: re.Match) -> Dict[str, Any]:
    return {
        "tool": "type_text",
        "arguments": {
            "text": match.group("text"), "window_title_contains": match.group("window"), "confirmed": True,
        },
    }


@_rule(
    r"^(?:pon|poner|cambia|coloca)\s+(?:el\s+)?fondo\s+(?P<target>.+?)\.?$"
)
def _wallpaper(match: re.Match) -> Optional[Dict[str, Any]]:
    target = match.group("target").strip().strip('"').strip("'")
    if not target:
        return None
    return {
        "tool": "wallpaper_engine",
        "arguments": {"action": "set", "target": target, "confirmed": True},
        "summary": f"Fondo de Wallpaper Engine cambiado a '{target}'.",
    }


SHORTCUT_EXAMPLES = [
    "abre https://example.com",
    "abre wikipedia.org en opera",
    "abre youtube y busca kesto",
    "busca recetas de pasta",
    "busca zapatillas en mercadolibre",
    "manda un mensaje de whatsapp a 573136731806: hola",
    "manda un dm de instagram a https://www.instagram.com/direct/t/<id>/: hola",
    "lee la ventana de Opera",
    "haz clic en el ancla whatsapp.composer",
    "espera a la ventana Netflix hasta 10",
    "abre el bloc de notas",
    "abre steam",
    "pon el fondo 1100958524",
]


_ACTION_VERBS = (
    "abre", "abreme", "abrime", "abrir", "abrirme", "lanza", "ejecuta", "inicia", "juega",
    "arranca", "cierra", "cerrame", "busca", "buscame",
    "buscá", "encuentra", "pon", "cambia", "mueve", "minimiza", "maximiza",
    "haz clic", "hace clic", "pulsa", "click", "escribe", "teclea", "lee", "leer", "extrae",
    "espera", "navega", "entra a", "ve a", "ve al", "instala", "descarga",
    "captura", "screenshot", "toma una captura", "reproduce", "pausa",
    "sube el volumen", "baja el volumen", "silencia", "apaga", "selecciona",
)
_POLITE_PREFIXES = (
    "puedes ", "podrias ", "me puedes ", "me podrias ", "por favor ",
    "zero, ", "zero ", "oye, ", "oye ", "hey, ", "hey ", "ahora ",
)


def looks_like_action(message: str) -> bool:
    """True si el mensaje pide ejecutar algo en el PC y no solo conversar."""
    text = (message or "").strip()
    if not text:
        return False

    plain = _plain(text).lstrip("¡!¿?.,- ")
    changed = True
    while changed:
        changed = False
        for prefix in _POLITE_PREFIXES:
            if plain.startswith(prefix):
                plain = plain[len(prefix):].strip()
                changed = True

    plain = plain.lstrip("¡!¿?.,-")
    if not plain:
        return False
    if re.match(r"escribe (?:un|una) (?:poema|cuento|historia|correo|carta|ensayo|resumen)\b", plain) and not re.search(
        r"\ben\s+(?:el\s+|la\s+)?(?:bloc de notas|notepad|word|ventana|archivo|documento)\b", plain,
    ):
        return False
    if re.search(r"https?://\S+", plain) and re.match(r"(resume|resumen|extrae|dime|que dice|que muestra)\b", plain):
        return True
    return any(
        plain == verb or plain.startswith(verb + " ")
        for verb in _ACTION_VERBS
    )


_LIVE_TOPICS = (
    "clima", "tiempo de manana", "pronostico", "temperatura", "llover",
    "precio", "cotizacion", "dolar", "euro", "bitcoin", "acciones",
    "noticias", "noticia", "resultado", "marcador", "quien gano", "partido",
    "cuando juega", "tabla de posiciones", "estreno", "taquilla",
    "cuanto cuesta", "a como esta",
)
_QUESTION_STARTS = (
    "que ", "cual ", "cuales ", "cuanto ", "cuanta ", "cuantos ", "cuantas ",
    "cuando ", "donde ", "quien ", "como ", "por que ", "a que hora",
    "a como ", "a cuanto ", "en cuanto ",
)
_NOT_LIVE_STARTS = ("que es ", "que son ", "explicame", "explica ", "define ", "defineme")


def looks_like_live_question(message: str) -> bool:
    """Pregunta sobre un dato que cambia con el tiempo (clima, precios...)."""
    text = (message or "").strip()
    if not text or len(text) > 240:
        return False
    plain = _plain(text)
    if not any(topic in plain for topic in _LIVE_TOPICS):
        return False
    plain_body = plain.lstrip("¿ ")
    if plain_body.startswith(_NOT_LIVE_STARTS):
        return False
    return "?" in text or plain_body.startswith(_QUESTION_STARTS)


def match_fast_action(message: str) -> Optional[Dict[str, Any]]:
    """Devuelve {tool, arguments, summary} si el mensaje es una accion simple."""
    text = (message or "").replace("\ufeff", "").strip()
    if not text or len(text) > 400:
        return None

    if text.startswith("¿") or re.match(r"(?:zero[, ]|ahora\s|por favor\s)", text, re.I):
        text = text.strip("¿? ")
        text = re.sub(
            r"^(?:(?:zero\s*,?\s+|ahora\s+|por favor\s*,?\s+|"
            r"(?:me\s+)?(?:puedes|podrías|podrias)\s+))+",
            "", text, flags=re.I,
        )
    from core.voice_intent import DISCORD_CALL, discord_call_command

    plain = _plain(text)
    routine = discord_call_command(text)
    if routine:
        channel = routine.removeprefix(f"{DISCORD_CALL} en ") if routine != DISCORD_CALL else None
        return {"tool": "discord_voice_routine", "arguments": {"channel": channel}, "plain": plain}

    for pattern, handler in PRIORITY_RULES:
        match = pattern.match(text)
        if not match:
            continue
        action = handler(match)
        if action:
            action["plain"] = plain
            return action

    if any(marker in plain for marker in _COMPOSITE):
        return None

    for pattern, handler in RULES:
        match = pattern.match(text)
        if not match:
            continue
        action = handler(match)
        if action:
            action["plain"] = plain
            return action
    return None
