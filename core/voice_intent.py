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
DISCORD_CHANNEL_PICKER = "canales de discord"
DISCORD_CHANNEL_PICKER_PHRASES = frozenset({
    DISCORD_CHANNEL_PICKER,
    "canal de discord",
    "canales de voz",
    "canales de voz de discord",
    "elige un canal de voz",
    "elije un canal de voz",
    "elegir canal de voz",
    "elige canal de discord",
    "unirme a un canal de voz",
    "entrar a un canal de voz",
    "meterme a un canal de voz",
    "muestrame los canales de voz",
    "abre los canales de voz",
})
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
TOGGLE_PRESENCE = "modo desconectado"
WINDOWS_DEVICE_COMMANDS = {"activa cam": ("camera", True), "desactiva cam": ("camera", False),
                           "activa micro": ("microphone", True), "desactiva micro": ("microphone", False)}
NOW_PLAYING = "que esta sonando"
AI_MODE_ON = "modo ia"
AI_MODE_OFF = "sal del modo ia"
AI_EXPLAIN_WINDOW = "explicame esta ventana"
AI_QUESTION_PREFIX = "pregunta al modo ia "
_AI_COMMANDS = {
    AI_MODE_ON: AI_MODE_ON, "modo i a": AI_MODE_ON, "modo i.a": AI_MODE_ON,
    "activa modo ia": AI_MODE_ON, "activa el modo ia": AI_MODE_ON,
    AI_MODE_OFF: AI_MODE_OFF, "salir del modo ia": AI_MODE_OFF, "desactiva el modo ia": AI_MODE_OFF,
    "cierra el modo ia": AI_MODE_OFF, AI_EXPLAIN_WINDOW: AI_EXPLAIN_WINDOW,
    "explica esta ventana": AI_EXPLAIN_WINDOW, "que hay en esta ventana": AI_EXPLAIN_WINDOW,
}


def ai_command(text: str) -> str | None:
    return _AI_COMMANDS.get(normalize(text).strip(" ."))


AUDIO_OUTPUT_COMMANDS = {f"audio a {target}": target for target in ("monitor", "audifonos", "pc")}
_AUDIO_TARGETS = {
    "monitor": "monitor", "pantalla": "monitor",
    "audifonos": "audifonos", "auriculares": "audifonos", "cascos": "audifonos", "diadema": "audifonos",
    "pc": "pc", "altavoces": "pc", "parlantes": "pc", "bocinas": "pc",
}
_AUDIO_OUTPUT_REQUEST = re.compile(
    r"(?:"
    r"(?:(?:cambia|cambiar|pasa|pasar|manda|mandar|pon|poner|ponme)\s+)?"
    r"(?:(?:el|la)\s+)?(?:audio|sonido|salida(?:\s+de\s+audio)?)\s+"
    r"(?:(?:a|al|en|por|hacia|para)\s+)?"
    r"|(?:cambia|cambiar|pasa|pasar|manda|mandar|pon|poner|ponme)\s+"
    r"(?:(?:a|al|en|para)\s+)?"
    r")"
    r"(?:(?:el|la|los|las|mi|mis)\s+)?"
    r"(" + "|".join(_AUDIO_TARGETS) + r")"
    r"(?:\s+por\s+favor)?"
)


def windows_media_command(text: str) -> str | None:
    plain = normalize(text).strip(" .")
    if plain in {NOW_PLAYING, "que suena", "que se esta reproduciendo", "que cancion esta sonando"}:
        return NOW_PLAYING
    match = _AUDIO_OUTPUT_REQUEST.fullmatch(plain)
    if match:
        return f"audio a {_AUDIO_TARGETS[match[1]]}"
    return None

DISCORD_STOP_SHARE_PHRASES = {STOP_DISCORD_SHARE, "corta pantalla", "deja de compartir pantalla"}
DISCORD_SHARE_PHRASES = {OPEN_DISCORD_SHARE, "comparte pantalla", "compartir pantalla", "transmite mi pantalla"}
OPEN_ZERO_CHAT = "chat"
OPEN_ZERO_SETTINGS = "configuracion"
OPEN_ZERO_LOG = "log"
PANEL_COMMANDS = {
    "chat": OPEN_ZERO_CHAT, "abre el chat": OPEN_ZERO_CHAT, "abre chat": OPEN_ZERO_CHAT,
    "configuracion": OPEN_ZERO_SETTINGS, "abre configuracion de zero": OPEN_ZERO_SETTINGS,
    "log": OPEN_ZERO_LOG, "abre el log": OPEN_ZERO_LOG, "abre los logs": OPEN_ZERO_LOG,
    "muestra el log": OPEN_ZERO_LOG, "abre el registro": OPEN_ZERO_LOG,
    "abre los registros": OPEN_ZERO_LOG, "ver registros": OPEN_ZERO_LOG,
}
CLOSE_POPUP = "cerrar"
CLOSE_PHRASES = {"cerrar", "cierra", "cerrar ventana", "cierra la ventana", "cierra el popup"}
PLAY_EXPLOSION = "explota"
PLAY_OPERA_MUSIC = "pon musica"
PLAY_OPERA_TRACK = "reproduce cancion "
PLAY_DISCORD_TRACK = "reproduce en discord cancion "
DISCORD_MUSIC_PROMPT = "pon en discord la cancion"
DISCORD_MUSIC_QUESTION = "¿Qué canción pongo en Discord?"
DISCORD_MUSIC_PHRASES = frozenset({DISCORD_MUSIC_PROMPT, "reproduce en discord la cancion",
                                   "pon en discord cancion", "reproduce en discord cancion"})
CHOOSE_MUSIC_TRACK = "elige cancion "
MUSIC_OPTIONS = tuple(f"{CHOOSE_MUSIC_TRACK}{number}" for number in range(1, 7))
PAUSE_OPERA_TRACK = "pausa la musica"
RESUME_OPERA_TRACK = "reproduce la musica"
NEXT_OPERA_TRACK = "siguiente cancion"
PREVIOUS_OPERA_TRACK = "cancion anterior"
SHOW_OPERA_TRACK = "abre reproductor de musica"
VOLUME_UP_MUSIC = "sube el volumen de la musica"
VOLUME_DOWN_MUSIC = "baja el volumen de la musica"
MUSIC_MORE = "siguiente"
OPERA_TRACK_ACTIONS = {
    PAUSE_OPERA_TRACK: "pause",
    RESUME_OPERA_TRACK: "resume",
    NEXT_OPERA_TRACK: "next",
    PREVIOUS_OPERA_TRACK: "previous",
    # Abrir el reproductor y «abre música» eran dos órdenes iguales: se queda una.
    SHOW_OPERA_TRACK: "maximize",
    VOLUME_UP_MUSIC: "volume_up",
    VOLUME_DOWN_MUSIC: "volume_down",
}
OPEN_NETFLIX_MESSI = "abre netflix.com"

_TRACK_CONTROLS = {
    PLAY_OPERA_MUSIC: PLAY_OPERA_MUSIC,
    "pon musica en opera": PLAY_OPERA_MUSIC,
    "reproduce musica": PLAY_OPERA_MUSIC,
    "reproduce musica en opera": PLAY_OPERA_MUSIC,
    PAUSE_OPERA_TRACK: PAUSE_OPERA_TRACK,
    "pausa la cancion": PAUSE_OPERA_TRACK,
    RESUME_OPERA_TRACK: RESUME_OPERA_TRACK,
    "reproducir": RESUME_OPERA_TRACK,
    "reanuda la musica": RESUME_OPERA_TRACK,
    "reanuda la cancion": RESUME_OPERA_TRACK,
    "continua la musica": RESUME_OPERA_TRACK,
    SHOW_OPERA_TRACK: SHOW_OPERA_TRACK,
    "abre el reproductor de musica": SHOW_OPERA_TRACK,
    "abre youtube music": SHOW_OPERA_TRACK,
    "muestra youtube music": SHOW_OPERA_TRACK,
    "abre musica": SHOW_OPERA_TRACK,
    "abre music": SHOW_OPERA_TRACK,
    "abre la musica": SHOW_OPERA_TRACK,
    NEXT_OPERA_TRACK: NEXT_OPERA_TRACK,
    "pon la siguiente": NEXT_OPERA_TRACK,
    "pon la siguiente cancion": NEXT_OPERA_TRACK,
    "pasa a la siguiente cancion": NEXT_OPERA_TRACK,
    "pon la cancion siguiente": NEXT_OPERA_TRACK,
    PREVIOUS_OPERA_TRACK: PREVIOUS_OPERA_TRACK,
    "pon la anterior": PREVIOUS_OPERA_TRACK,
    "pon la cancion anterior": PREVIOUS_OPERA_TRACK,
    "vuelve a la cancion anterior": PREVIOUS_OPERA_TRACK,
    VOLUME_UP_MUSIC: VOLUME_UP_MUSIC,
    "sube el volumen de youtube music": VOLUME_UP_MUSIC,
    "sube el volumen de yt music": VOLUME_UP_MUSIC,
    "sube el volumen de zero": VOLUME_UP_MUSIC,
    "sube el volumen del reproductor": VOLUME_UP_MUSIC,
    "sube el volumen de la musica de zero": VOLUME_UP_MUSIC,
    "subele el volumen a la musica": VOLUME_UP_MUSIC,
    VOLUME_DOWN_MUSIC: VOLUME_DOWN_MUSIC,
    "baja el volumen de youtube music": VOLUME_DOWN_MUSIC,
    "baja el volumen de yt music": VOLUME_DOWN_MUSIC,
    "baja el volumen de zero": VOLUME_DOWN_MUSIC,
    "baja el volumen del reproductor": VOLUME_DOWN_MUSIC,
    "baja el volumen de la musica de zero": VOLUME_DOWN_MUSIC,
    "bajale el volumen a la musica": VOLUME_DOWN_MUSIC,
}

_GENERAL_MUSIC = re.compile(
    r"(?:por favor )?(?:(?:pon(?:me)?|reproduce|coloca(?:me)?) (?:(?:la|algo de|un poco de) )?"
    r"|(?:quiero|me gustaria) (?:escuchar|oir) )musica"
    r"(?: en (?:youtube music|yt music|zero|(?:mi )?opera(?: gx)?))?(?: por favor)?"
)

_TRACK_REQUEST = re.compile(
    r"^(?:pon(?:me)?|reproduce)\s+(?:(?:(?:la\s+)?canci[oó]n|el tema)\s+)(.+)$",
    re.IGNORECASE,
)
_TRACK_SERVICE = re.compile(r"\s+en\s+(?:youtube\s+music|yt\s+music|opera(?:\s+gx)?)$", re.IGNORECASE)
_DISCORD_TRACK_REQUEST = re.compile(
    r"^(?:pon(?:me)?|reproduce)\s+en\s+discord\s+(?:la\s+)?canci[oó]n\s+(.+)$", re.IGNORECASE,
)
_TRACK_VERB_START = re.compile(
    r"^(?:por favor\s+)?(?:pon(?:er|e|en|me|ga)?|reproduce|reproducir|coloca(?:me)?)\b"
)
_TRACK_NOUN_TITLE = re.compile(r"\b(?:canci[oó]n|tema)\s+(.+)$", re.IGNORECASE)
_TRACK_NOUN = re.compile(r"\b(?:cancion|tema)\b")


def _discord_like(word: str) -> bool:
    return len(word) >= 5 and SequenceMatcher(None, word, "discord").ratio() >= 0.8


def looks_like_discord(text: str) -> bool:
    """Moonshine escribe «disco», «discor» o «discod» por «discord».

    Solo cuenta en la posición del servicio (antes de «canción») o al final
    («… en disco»), para no confundir títulos como «Disco Inferno».
    """
    words = normalize(text).split()
    noun = next((index for index, word in enumerate(words) if word in {"cancion", "tema"}), None)
    for index, word in enumerate(words):
        if not _discord_like(word):
            continue
        if noun is None or index < noun:
            return True
        if index and words[index - 1] == "en":
            return True
    return False


def _without_discord_tail(title: str) -> str:
    words = title.split()
    if len(words) >= 2 and words[-2].casefold() == "en" and _discord_like(normalize(words[-1])):
        return " ".join(words[:-2])
    return title


def requested_track(text: str) -> str | None:
    phrase = " ".join(text.split()).strip(" .,!¡¿?")
    service = _TRACK_SERVICE.search(phrase)
    phrase = _TRACK_SERVICE.sub("", phrase)
    match = _TRACK_REQUEST.fullmatch(phrase)
    if match is None and service:
        match = re.fullmatch(r"(?:pon(?:me)?|reproduce)\s+(.+)", phrase, re.IGNORECASE)
    if match is None:
        return None
    title = match[1].strip(" .,!¡¿?«»\"")
    if 1 <= len(title) <= 160 and normalize(title) != "musica" and any(char.isalnum() for char in title):
        return title
    return None


def requested_discord_track(text: str) -> str | None:
    phrase = " ".join(text.split()).strip(" .,!¡¿?")
    match = _DISCORD_TRACK_REQUEST.fullmatch(phrase)
    if match:
        return requested_track(f"pon la canción {match[1]}")
    # «Ponen disco en la canción X»: el destino se acerca a «discord» pero no es exacto.
    if not (looks_like_discord(phrase) and _TRACK_VERB_START.match(normalize(phrase))):
        return None
    noun = _TRACK_NOUN_TITLE.search(phrase)
    if not noun:
        return None
    title = _without_discord_tail(noun[1])
    return requested_track(f"pon la canción {title}")


def discord_music_prompt_request(text: str) -> str | None:
    """«Pon en Discord la canción» sin título, aunque el destino llegue mal transcrito."""
    plain = normalize(text).strip(" .")
    if plain in DISCORD_MUSIC_PHRASES:
        return DISCORD_MUSIC_PROMPT
    if (looks_like_discord(plain) and _TRACK_VERB_START.match(plain)
            and _TRACK_NOUN.search(plain) and not _TRACK_NOUN_TITLE.search(plain)):
        return DISCORD_MUSIC_PROMPT
    return None


def music_choice(text: str) -> int | None:
    plain = normalize(text).strip(" .")
    match = re.fullmatch(r"(?:pon la|elige la|elige cancion|opcion|cancion) ([1-6]|uno|una|dos|tres|cuatro|cinco|seis)", plain)
    if match:
        value = match[1]
        return int(value) if value.isdigit() else {"uno": 1, "una": 1, "dos": 2, "tres": 3,
                                                    "cuatro": 4, "cinco": 5, "seis": 6}[value]
    return None


def requested_track_control(text: str) -> str | None:
    phrase = normalize(text).strip(" .")
    if control := _TRACK_CONTROLS.get(phrase):
        return control
    if _GENERAL_MUSIC.fullmatch(phrase):
        return PLAY_OPERA_MUSIC
    return None


MUSIC_OR_AI = {PLAY_OPERA_MUSIC, AI_MODE_ON}


def music_or_ai_command(text: str) -> str | None:
    command = ai_command(text) or requested_track_control(text)
    return command if command in MUSIC_OR_AI else None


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
    media = ai_command(plain) or windows_media_command(plain)
    if media:
        return media
    if plain in {"hola", PLAY_EXPLOSION}:
        return plain
    if control := requested_track_control(plain):
        return control
    if plain in DISCORD_MUSIC_PHRASES or discord_music_prompt_request(plain):
        return DISCORD_MUSIC_PROMPT
    if plain in {"abre netflix", "abre netflix con messi", "abre netflix con el perfil messi", "abre netflix perfil messi",
                 "abre netflix en opera", "abre netflix.com en mi opera"}:
        return OPEN_NETFLIX_MESSI
    if plain in {"apagar", "apaga la pc", WINDOWS_SHUTDOWN}:
        return WINDOWS_SHUTDOWN
    if plain in SHUTDOWN_ANSWERS:
        return plain
    if plain == TOGGLE_PRESENCE:
        return TOGGLE_PRESENCE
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
    if plain in DISCORD_CHANNEL_PICKER_PHRASES:
        return DISCORD_CHANNEL_PICKER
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
