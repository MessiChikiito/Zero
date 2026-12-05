"""Resuelve frases en español contra las acciones y destinos conocidos de Zero."""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher
from typing import NamedTuple, Optional


class Target(NamedTuple):
    name: str
    aliases: tuple[str, ...]
    url: str = ""
    kind: str = "app"


def _site(name: str, url: str, *aliases: str) -> Target:
    return Target(name, aliases, url=url, kind="site")


def _game(name: str, *aliases: str) -> Target:
    return Target(name, aliases, kind="game")


def _app(name: str, *aliases: str) -> Target:
    return Target(name, aliases)


# destino canónico -> nombre visible, variantes habladas y tipo
TARGETS: dict[str, Target] = {
    "youtube": _site("YouTube", "youtube.com", "youtube", "you tube", "yutub", "yu tub"),
    "google": _site("Google", "google.com", "google", "gugel"),
    "wikipedia": _site("Wikipedia", "wikipedia.org", "wikipedia", "la wikipedia", "wiki pedia"),
    "netflix": _site("Netflix", "netflix.com", "netflix", "net flix", "netflis"),
    "github": _site("GitHub", "github.com", "github", "git hub", "guithub"),
    "amazon": _site("Amazon", "amazon.com", "amazon", "amason"),
    "mercadolibre": _site("Mercado Libre", "mercadolibre.com", "mercadolibre", "mercado libre"),
    "crunchyroll": _site("Crunchyroll", "crunchyroll.com", "crunchyroll", "crunchy rol"),
    "twitch": _site("Twitch", "twitch.tv", "twitch", "tuich"),
    "disney plus": _site("Disney+", "disneyplus.com", "disney plus", "disney"),
    "prime video": _site("Prime Video", "primevideo.com", "prime video", "amazon prime"),
    "instagram": _site("Instagram", "instagram.com", "instagram", "insta gram"),
    "minecraft": _game(
        "Minecraft", "minecraft", "main craft", "maincraft", "main kraft", "mai kraft",
        "maicraft", "mi craft", "imagen kraft", "maine craft", "minicraft",
    ),
    "fortnite": _game("Fortnite", "fortnite", "fort night", "fort nait", "fortnait"),
    "roblox": _game("Roblox", "roblox", "ro blox", "roblos"),
    "valorant": _game("Valorant", "valorant", "balorant", "valoran"),
    "league of legends": _game("League of Legends", "league of legends", "league", "lol"),
    "nier automata": _game("NieR:Automata", "nier automata", "near automata", "nir automata"),
    "epic games": _app("Epic Games", "epic games", "epik games", "epic game"),
    "steam": _app("Steam", "steam", "estin", "stim"),
    "discord": _app("Discord", "discord", "discor", "dis cord"),
    "spotify": _app("Spotify", "spotify", "espotifai", "spotifai"),
    "opera": _app("Opera", "opera", "opera gx"),
    "chrome": _app("Chrome", "chrome", "crome", "google chrome"),
    "bloc de notas": _app("Bloc de notas", "bloc de notas", "notepad", "bloc"),
    "calculadora": _app("Calculadora", "calculadora", "calculator"),
    "paint": _app("Paint", "paint", "pintura"),
    "explorador": _app("Explorador", "explorador", "explorador de archivos"),
    "cmd": _app("Símbolo del sistema", "cmd", "simbolo del sistema"),
    "powershell": _app("PowerShell", "powershell", "power shell"),
    "terminal": _app("Terminal", "terminal"),
    "administrador de tareas": _app(
        "Administrador de tareas", "administrador de tareas", "task manager",
    ),
    "configuracion": _app("Configuración", "configuracion", "ajustes", "settings"),
}

_VERB_RE = re.compile(
    r"^(?:(?:oye|hey|ok|okay)\s+)?(?:(?:cero|zero)\s+)?(?:(?:por favor)\s+)?"
    r"(?:abre|abreme|abrime|abrir|abrirme|lanza|inicia|ejecuta|arranca|juega a|juega)\s+(.+)$"
)
_URL_RE = re.compile(r"^[a-z0-9-]+(?:\.[a-z0-9-]+)+(?:/\S*)?$")
_IN_OPERA_RE = re.compile(r"\s+en\s+(?:mi\s+|el\s+)?(?:opera(?:\s+gx)?|navegador)$")


def normalize(text: str) -> str:
    """Minúsculas, sin tildes y sin puntuación (salvo puntos de dominios)."""
    decomposed = unicodedata.normalize("NFD", text or "")
    plain = "".join(c for c in decomposed if unicodedata.category(c) != "Mn").lower()
    plain = re.sub(r"[^a-z0-9ñ ./]+", " ", plain)
    return re.sub(r"\s+", " ", plain).strip()


DISCORD_CALL = "abre discord y conectate a la llamada"
DISCORD_CALL_PHRASES = (
    DISCORD_CALL,
    "discord",
    "abre discord conectate a la llamada",
    "abre discord y entra a la llamada",
    "conectate a la llamada de discord",
    "entra a la llamada de discord",
    "abre la llamada de voz",
    "abre la llamada",
    "llamada de discord",
    "llamada disco",
    "llamada en discord",
    "discord llamada",
    "entra a la llamada",
    "conecta a la llamada",
    "conecta con la llamada",
    "unete a la llamada",
    "unete a la llamada de discord",
    "abre discord y unete a la llamada",
    "metete a la llamada",
    "metete en la llamada",
    "metete a la llamada de discord",
    "metete en la llamada de discord",
    "abre discord y metete a la llamada",
)


DISCORD_CHANNELS = ("juegos", "hablar")
DISCORD_QUESTION = "¿Juegos o Hablar?"
WINDOWS_SHUTDOWN = "apagar la pc"
SHUTDOWN_CONFIRM = "confirmar apagado"
SHUTDOWN_CANCEL = "cancelar apagado"
SHUTDOWN_REPLIES = {"si": SHUTDOWN_CONFIRM, "no": SHUTDOWN_CANCEL}
SHUTDOWN_ANSWERS = frozenset(SHUTDOWN_REPLIES.values())


def discord_channel_answer(text: str) -> str | None:
    plain = normalize(text).strip(" .")
    for prefix in ("en el canal de ", "en el canal ", "al canal de ", "al canal ", "al de ", "en ", "a "):
        if plain.startswith(prefix):
            plain = plain.removeprefix(prefix)
            break
    plain = {"juego": "juegos"}.get(plain, plain)
    return plain if plain in DISCORD_CHANNELS else None


def discord_call_command(text: str) -> str | None:
    plain = normalize(text).rstrip(".")
    if plain in DISCORD_CALL_PHRASES:
        return DISCORD_CALL
    for phrase in DISCORD_CALL_PHRASES:
        for suffix in (" en ", " al canal ", " en el canal ", " "):
            if plain.startswith(phrase + suffix):
                channel = discord_channel_answer(plain.removeprefix(phrase + suffix))
                if channel:
                    return f"{DISCORD_CALL} en {channel}"
    match = re.fullmatch(r"(?:abre discord y )?(?:entra|conectate|unete|metete) (?:a|en|al canal) (juegos|hablar)(?: (?:en|de) discord)?", plain)
    if match and "discord" in plain:
        return f"{DISCORD_CALL} en {match[1]}"
    return None


FOLLOWUP_CHOICES = {
    WINDOWS_SHUTDOWN: ("¿Apago la PC?", SHUTDOWN_REPLIES),
    DISCORD_CALL: (
        DISCORD_QUESTION, {channel: f"{DISCORD_CALL} en {channel}" for channel in DISCORD_CHANNELS},
    ),
    "abre una herramienta": (
        "¿Calculadora, Bloc de notas o Paint?",
        {"calculadora": "abre calculadora", "bloc de notas": "abre bloc de notas",
         "paint": "abre paint", "pintura": "abre paint"},
    ),
    "abre un sitio": (
        "¿YouTube, Netflix o Wikipedia?",
        {"youtube": "abre youtube.com", "you tube": "abre youtube.com", "netflix": "abre netflix.com",
         "wikipedia": "abre wikipedia.org"},
    ),
    "abre un navegador": (
        "¿Chrome u Opera?", {"chrome": "abre chrome", "crome": "abre chrome", "opera": "abre opera"},
    ),
}

OPEN_DISCORD_SHARE = "compartir pantalla en discord"
STOP_DISCORD_SHARE = "corta directo"
DISCORD_CALL_CONTROLS = {"silencia micro": "mute", "descilencia micro": "unmute",
                         "sal de la llamada": "leave"}
DISCORD_LEGACY_MIC = {"silencia mi micro": "silencia micro", "activa mi micro": "descilencia micro"}
WINDOWS_DEVICE_COMMANDS = {"activa cam": ("camera", True), "desactiva cam": ("camera", False),
                           "activa micro": ("microphone", True), "desactiva micro": ("microphone", False)}
DISCORD_STOP_SHARE_PHRASES = {STOP_DISCORD_SHARE, "corta pantalla", "deja de compartir pantalla"}
DISCORD_SHARE_PHRASES = {OPEN_DISCORD_SHARE, "comparte pantalla", "compartir pantalla", "transmite mi pantalla"}
OPEN_ZERO_CHAT = "chat"
OPEN_ZERO_SETTINGS = "configuracion"
PANEL_COMMANDS = {
    "chat": OPEN_ZERO_CHAT, "abre el chat": OPEN_ZERO_CHAT, "abre chat": OPEN_ZERO_CHAT,
    "configuracion": OPEN_ZERO_SETTINGS, "abre configuracion de zero": OPEN_ZERO_SETTINGS,
}
CLOSE_POPUP = "cerrar"
CLOSE_PHRASES = {"cerrar", "cierra", "cerrar ventana", "cierra la ventana", "cierra el popup"}
PLAY_EXPLOSION = "explota"
PLAY_OPERA_MUSIC = "pon musica"
OPEN_NETFLIX_MESSI = "abre netflix.com"


QUESTION_COMMANDS = {
    "que hora es": "que hora es",
    "dime la hora": "que hora es",
    "que dia es hoy": "que dia es hoy",
    "cual es la fecha": "que dia es hoy",
}


def followup_answer(prompt: str, text: str) -> str | None:
    _, choices = FOLLOWUP_CHOICES[prompt]
    if prompt == DISCORD_CALL:
        channel = discord_channel_answer(text)
        return choices.get(channel)
    plain = normalize(text).strip(" .")
    for article in ("el ", "la "):
        plain = plain.removeprefix(article)
    return choices.get(plain)


def local_answer(text: str, now=None) -> str | None:
    from datetime import datetime

    plain = normalize(text).strip(" .")
    if plain == "hola":
        return "¡Hola! ¿En qué te ayudo?"
    question = QUESTION_COMMANDS.get(plain)
    if question is None:
        return None
    now = now if now is not None else datetime.now()
    if question == "que hora es":
        return f"Son las {now:%H:%M}."
    days = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
    months = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
              "agosto", "septiembre", "octubre", "noviembre", "diciembre")
    return f"Hoy es {days[now.weekday()]} {now.day} de {months[now.month - 1]} de {now.year}."


def _compact(text: str) -> str:
    return normalize(text).replace(" ", "")


def _skeleton(text: str) -> str:
    """Consonantes normalizadas: «imagen kraft» y «minecraft» quedan cerca."""
    plain = _compact(text)
    plain = re.sub(r"[^a-zñ]", "", plain)
    plain = plain.replace("ch", "x").replace("qu", "k").replace("ck", "k")
    plain = plain.replace("ph", "f").replace("ll", "y").replace("w", "u")
    plain = re.sub(r"g(?=[ei])", "j", plain)
    plain = plain.replace("c", "k").replace("z", "s").replace("v", "b")
    plain = re.sub(r"h", "", plain)
    plain = re.sub(r"([bdfgjklmnprstxy])\1+", r"\1", plain)
    return re.sub(r"[aeiou]", "", plain)


def _variants(target: Target, canonical: str):
    yield canonical
    yield target.name
    yield from target.aliases


def _alias_index() -> dict[str, str]:
    index: dict[str, str] = {}
    for canonical, target in TARGETS.items():
        for variant in _variants(target, canonical):
            normalized = normalize(variant)
            if normalized:
                index.setdefault(normalized.replace(" ", ""), canonical)
                index.setdefault(normalized, canonical)
    return index


def _match_exact(heard: str) -> Optional[str]:
    key = _compact(heard)
    if not key:
        return None
    index = _alias_index()
    return index.get(key) or index.get(normalize(heard))


def _match_target(heard: str) -> Optional[str]:
    exact = _match_exact(heard)
    if exact:
        return exact

    key = _compact(heard)
    if not key:
        return None

    best_key = None
    best_score = 0.0
    for canonical, target in TARGETS.items():
        for variant in _variants(target, canonical):
            candidate = _compact(variant)
            if not candidate:
                continue
            direct = SequenceMatcher(None, key, candidate).ratio()
            score = direct
            heard_skel, candidate_skel = _skeleton(heard), _skeleton(variant)
            if len(heard_skel) >= 3 and len(candidate_skel) >= 4:
                score = max(score, SequenceMatcher(None, heard_skel, candidate_skel).ratio())
            if score > best_score:
                best_key, best_score = canonical, score
    return best_key if best_score >= 0.82 else None


def _validate(message: str) -> Optional[str]:
    from core.fast_actions import match_fast_action

    action = match_fast_action(message)
    if action and action["tool"] in {
        "open_application", "browser_navigate", "open_in_opera", "open_folder",
    }:
        return message
    return None


def _bookmark_url(text: str, *, exact_only: bool) -> Optional[str]:
    try:
        from tools.bookmarks import find_bookmark

        return find_bookmark(text, exact_only=exact_only)
    except Exception:
        return None


def _clean_target(text: str) -> str:
    text = re.sub(r"^(?:el|la|los|las|un|una)\s+", "", text)
    text = re.sub(
        r"^(?:juego|app|aplicacion|programa|pagina|sitio|carpeta|favorito|marcador)"
        r"(?:\s+web)?\s+(?:de\s+|del\s+)?",
        "", text,
    )
    return text.strip(" .")


def resolve_command(text: str, *, exact_only: bool = False) -> Optional[str]:
    """Convierte lo dictado en un mensaje ejecutable («abre minecraft»)."""
    plain = normalize(text).strip(" .")
    if plain in {"hola", PLAY_EXPLOSION, PLAY_OPERA_MUSIC}:
        return plain
    if plain in {"pon musica en opera", "reproduce musica", "reproduce musica en opera"}:
        return PLAY_OPERA_MUSIC
    if plain in {"abre netflix", "abre netflix con messi", "abre netflix con el perfil messi", "abre netflix perfil messi",
                 "abre netflix en opera", "abre netflix.com en mi opera"}:
        return OPEN_NETFLIX_MESSI
    if plain in {"apagar", "apaga la pc", WINDOWS_SHUTDOWN}:
        return WINDOWS_SHUTDOWN
    if plain in SHUTDOWN_ANSWERS:
        return plain
    if plain in DISCORD_SHARE_PHRASES:
        return OPEN_DISCORD_SHARE
    if plain in DISCORD_STOP_SHARE_PHRASES:
        return STOP_DISCORD_SHARE
    if plain in DISCORD_LEGACY_MIC:
        return DISCORD_LEGACY_MIC[plain]
    if plain in DISCORD_CALL_CONTROLS or plain in WINDOWS_DEVICE_COMMANDS:
        return plain
    if plain in PANEL_COMMANDS:
        return PANEL_COMMANDS[plain]
    if plain in CLOSE_PHRASES:
        return CLOSE_POPUP
    if plain in QUESTION_COMMANDS:
        return QUESTION_COMMANDS[plain]
    if plain in FOLLOWUP_CHOICES:
        return plain
    routine = discord_call_command(text)
    if routine:
        return routine
    if not plain:
        return None
    match = _VERB_RE.match(plain)
    if not match:
        return None

    target_text = match.group(1).strip()
    in_opera = bool(_IN_OPERA_RE.search(target_text))
    target_text = _IN_OPERA_RE.sub("", target_text).strip()
    in_steam = target_text.endswith(" en steam")
    if in_steam:
        target_text = target_text.removesuffix(" en steam")
    target_text = re.sub(r"\s+punto\s+", ".", target_text)
    spoken_target = target_text
    target_text = _clean_target(target_text)
    if not target_text:
        return None

    suffix = " en mi opera" if in_opera else ""
    if in_steam:
        from tools.apps import close_voice_app, exact_voice_app

        game = exact_voice_app(spoken_target, steam_only=True)
        if not game and target_text != spoken_target:
            game = exact_voice_app(target_text, steam_only=True)
        if not game:
            game = close_voice_app(spoken_target, steam_only=True)
        if not game and target_text != spoken_target:
            game = close_voice_app(target_text, steam_only=True)
        return _validate(f"juega a {game} en steam") if game else None
    if _URL_RE.fullmatch(target_text):
        return _validate(f"abre {target_text}{suffix}")

    bookmark = _bookmark_url(target_text, exact_only=True)
    if bookmark:
        return _validate(f"abre {bookmark}{suffix}")

    if exact_only:
        # En la pasada exacta solo se aceptan destinos ciertos: alias estático,
        # favorito o carpeta conocida. Un nombre de app inventado no vale.
        canonical = _match_exact(target_text)
        if canonical is not None:
            target = TARGETS[canonical]
            return _validate(f"abre {target.url or canonical}{suffix}")
        try:
            from tools.apps import close_voice_app, exact_voice_app, resolve_folder

            folder = resolve_folder(target_text)
            if folder:
                destination = target_text if folder.startswith("shell:") else folder
                return _validate(f"abre {destination}{suffix}")
            if not in_opera:
                app = exact_voice_app(spoken_target) or exact_voice_app(target_text)
                if not app:
                    app = close_voice_app(spoken_target) or close_voice_app(target_text)
                if app:
                    return _validate(f"abre {app}")
        except (OSError, ValueError):
            pass
        return None

    canonical = _match_target(target_text)
    if canonical is not None:
        target = TARGETS[canonical]
        destination = target.url or canonical
        return _validate(f"abre {destination}{suffix}")

    # Nombre de app mal pronunciado por el reconocedor («bloomstreet»).
    try:
        from tools.apps import close_voice_app

        app = close_voice_app(spoken_target) or close_voice_app(target_text)
    except (OSError, ValueError):
        app = None
    if app and not in_opera:
        return _validate(f"abre {app}")

    message = _validate(f"abre {target_text}{suffix}")
    if message is not None:
        return message

    # Último intento: un favorito con nombre parecido («gmail» por «g mail»).
    bookmark = _bookmark_url(target_text, exact_only=False)
    if bookmark:
        return _validate(f"abre {bookmark}{suffix}")
    return None


def display_name(target: str) -> str:
    """Nombre presentable para la tarjeta flotante."""
    key = normalize(target)
    if not key:
        return target
    for canonical, item in TARGETS.items():
        if key == normalize(canonical) or key == normalize(item.name):
            return item.name
        if item.url and key == normalize(item.url):
            return item.name
        if any(key == normalize(alias) for alias in item.aliases):
            return item.name
    return target
