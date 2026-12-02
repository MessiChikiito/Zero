"""Detecta la frase de activación y resuelve órdenes de voz con Moonshine."""

from __future__ import annotations

import json
import os
import time

from core.voice_intent import CLOSE_POPUP, DISCORD_CALL, FOLLOWUP_CHOICES, followup_answer, normalize, resolve_command
from core.voice_settings import read_settings, save_settings

COMMAND_TIMEOUT = 5
FOLLOWUP_TIMEOUT = 8
IDLE_NOTICE = "voice_idle"
LISTENER_STATUS = {"state": "iniciando", "device": "", "error": ""}
WAKE_SPELLINGS = {"hola", "oye cero", "oye zero", "hola cero", "hola zero", "ola cero", "ola zero", "hoy es cero", "hoy es zero"}
PROFILE_SPELLINGS = {
    "cero", "zero", "hoy cero", "hoy zero", "hoy el cero", "hoy en cero",
    "oye el cero", "oye y cero",
}

_COMMAND_VARIANTS = {
    "sierra": CLOSE_POPUP,
    "cerrar cerrar": CLOSE_POPUP,
    "aurea discord": "abre discord",
    "aurel discord": "abre discord",
    "llamada de disco": DISCORD_CALL,
    "llamada de discovery": DISCORD_CALL,
    "llamada de discourd": DISCORD_CALL,
    "llamada de discogr": DISCORD_CALL,
    "abre blog de notas": "abre bloc de notas",
    "abre obs": "abre obs studio",
}


_CATALOG_VARIANTS = {
    "abre al ministratiftools": "abre administrative tools",
    "abre armory create": "abre armoury crate",
    "abre cepe u zeta": "abre cpu z",
    "abre chat gpt": "abre chatgpt",
    "abre cloud": "abre claude",
    "abre crom": "abre chrome",
    "abre curse force": "abre curseforge",
    "abre edge": "abre microsoft edge",
    "abre mod rind av": "abre modrinth app",
    "abre obedes studio": "abre obs studio",
    "abre ortluck": "abre outlook",
    "abre task en steam": "juega a dusk en steam",
    "abre teams": "abre microsoft teams",
    "ahora es administrador de hypervie": "abre administrador de hyper v",
    "aure nieto tomat": "abre nier automata",
    "g. aurex otta y miami en steam": "juega a hotline miami en steam",
    "juega a blasfemus en steam": "juega a blasphemous en steam",
    "juega a bouchut rulette en steam": "juega a buckshot roulette en steam",
    "juega a brauhal en steam": "juega a brawlhalla en steam",
    "juega a dead ast disco ensting": "juega a dead as disco en steam",
    "juega a halo de master east collection en el st": "juega a halo the master chief collection en steam",
    "juega a left ford dead dunst en steam": "juega a left 4 dead 2 en steam",
    "juega a super hot ennisting": "juega a superhot en steam",
    "juega a ultra kill en steam": "juega a ultrakill en steam",
    "juega a walpa perez jenn en steam": "juega a wallpaper engine en steam",
    "juega arris con frain dos en steam": "juega a risk of rain 2 en steam",
}


def default_aliases(command: str) -> tuple[str, ...]:
    return tuple(sorted(
        phrase for source in (_COMMAND_VARIANTS, _CATALOG_VARIANTS)
        for phrase, destination in source.items() if destination == command
    ))


def editable_commands() -> tuple[str, ...]:
    from core.voice_intent import TARGETS

    commands = set(_COMMAND_VARIANTS.values()) | set(_CATALOG_VARIANTS.values())
    commands |= set(FOLLOWUP_CHOICES) | {"que hora es", "que dia es hoy"}
    commands |= {f"abre {canonical}" for canonical in TARGETS}
    commands |= {
        "abre descargas", "abre documentos", "abre escritorio", "abre imagenes",
        "abre musica", "abre videos", "abre capturas",
    }
    return tuple(sorted(commands))


def validate_command_aliases(command: str, phrases) -> tuple[str, ...]:
    from core.tas_sequences import parse_command

    cleaned = tuple(dict.fromkeys(normalize(phrase).strip(" .") for phrase in phrases if phrase.strip()))
    if len(cleaned) > 30 or any(len(phrase) < 3 or len(phrase) > 100 for phrase in cleaned):
        raise ValueError("Usa hasta 30 frases de entre 3 y 100 caracteres.")
    for phrase in cleaned:
        if phrase in WAKE_SPELLINGS or phrase in PROFILE_SPELLINGS:
            raise ValueError(f"«{phrase}» está reservada para la activación.")
        if parse_command(phrase):
            raise ValueError(f"«{phrase}» está reservada para ejecutar secuencias TAS por nombre.")
        existing = spoken_command(phrase)
        if existing is not None and existing != command:
            raise ValueError(f"«{phrase}» ya corresponde a «{existing}».")
    return cleaned


def save_command_aliases(command: str, phrases) -> None:
    settings = read_settings()
    overrides = settings["aliases"]
    if phrases is None:
        overrides.pop(command, None)
    else:
        overrides[command] = validate_command_aliases(command, phrases)
    save_settings(settings)


def resolve_voice_action(text: str) -> str | None:
    from core.tas_sequences import resolve_voice_sequence

    return resolve_voice_sequence(text) or resolve_command(text, exact_only=True)


def spoken_command(text: str) -> str | None:
    plain = normalize(text).strip(" .")
    overrides = read_settings()["aliases"]
    fixed = _COMMAND_VARIANTS.get(plain)
    if fixed is not None and fixed not in overrides:
        return fixed
    command = resolve_voice_action(plain)
    if command is not None:
        return command
    for target, phrases in overrides.items():
        if plain in phrases:
            return resolve_voice_action(target)
    learned = _CATALOG_VARIANTS.get(plain)
    return resolve_command(learned, exact_only=True) if learned and learned not in overrides else None


def wake_candidate(text: str) -> str | None:
    plain = normalize(text).strip(" .")
    if plain in WAKE_SPELLINGS:
        return "literal"
    if plain in PROFILE_SPELLINGS:
        return "perfil"
    return None


def voice_trace_line(stage: str, text: str, decision: str) -> str:
    excerpt = json.dumps(" ".join(text.split())[:120], ensure_ascii=False)
    return f"Voz [{stage}] Moonshine={excerpt} | {decision}"


def listen_for_wake_word(on_wake, on_command, log, session=None, on_level=None, is_busy=None):
    try:
        import numpy as np
        import sounddevice as audio
        from core.moonshine_asr import MODEL_LABEL, SpeechChunks, load_transcriber, transcribe
        from core.voice_profile import CALIBRATING, WAKE_DIAGNOSTIC, WakeAudioGain, input_device, matches_profile

        recognizer = load_transcriber()
    except Exception as exc:
        LISTENER_STATUS.update(state="error", error=str(exc))
        log(f"Activación por voz no disponible (Moonshine): {exc}")
        return

    def trace(stage, heard, decision):
        enabled = read_settings()["trace"]
        # Activa por defecto: es la única forma de saber qué oyó Zero.
        if enabled is False or os.getenv("ZERO_VOICE_TRACE") == "0":
            return
        log(voice_trace_line(stage, heard, decision))

    last_error = None
    while True:
        active = False
        pending_prompt = None
        idle_notified = False
        wake_fragment = None
        deadline = 0.0
        try:
            device_index, device = input_device(audio)
            rate = int(device["default_samplerate"])
            block = rate // 20
            gain = WakeAudioGain()
            chunks = SpeechChunks(rate, block)
            with audio.RawInputStream(samplerate=rate, channels=1, dtype="int16", device=device_index) as stream:
                LISTENER_STATUS.update(state="escuchando", device=device["name"], error="")
                log(f"Escuchando «Hola» o «Oye Zero» en {device['name']} con {MODEL_LABEL}")
                last_error = None
                while True:
                    data, overflow = stream.read(block)
                    raw = bytes(data)
                    now = time.monotonic()
                    diagnostic = WAKE_DIAGNOSTIC.active()
                    if diagnostic:
                        WAKE_DIAGNOSTIC.observe(raw, overflow)
                    if overflow or CALIBRATING.is_set():
                        chunks.reset()
                        wake_fragment = None
                        continue
                    if active and (diagnostic or (session is not None and not session.is_set())):
                        active = False
                        pending_prompt = None
                        chunks.reset()

                    samples = np.frombuffer(raw, dtype="<i2").astype(np.float32)
                    rms = float(np.sqrt(np.mean((samples - samples.mean()) ** 2)))
                    if active and is_busy is not None and is_busy():
                        idle_notified = False
                        deadline = now + COMMAND_TIMEOUT
                    if active and on_level:
                        on_level(min(1.0, max(0.0, (rms - 60) / 1800)))
                    clip = chunks.feed(gain.apply(raw), rms)
                    if clip is None:
                        if active and now >= deadline and not chunks.parts:
                            pending_prompt = None
                            if session is None:
                                active = False
                                on_command("")
                            elif idle_notified:
                                session.clear()
                                active = False
                                log("Voz: popup cerrado tras dos esperas sin orden")
                                on_command(CLOSE_POPUP)
                            else:
                                on_command(IDLE_NOTICE)
                                idle_notified = True
                                deadline = now + COMMAND_TIMEOUT
                        continue

                    heard = transcribe(recognizer, clip, rate)
                    if not active:
                        plain_wake = normalize(heard).strip(" .")
                        if diagnostic:
                            WAKE_DIAGNOSTIC.heard(heard)
                            if heard and WAKE_DIAGNOSTIC.command(heard, spoken_command(heard)):
                                continue
                        if plain_wake in {"oye", "ola"}:
                            wake_fragment = (plain_wake, now)
                            continue
                        if wake_fragment and plain_wake in {"cero", "zero"} and now - wake_fragment[1] <= 1.25:
                            heard = f"{wake_fragment[0]} {plain_wake}"
                        if plain_wake:
                            wake_fragment = None
                        candidate = wake_candidate(heard)
                        if candidate is None:
                            continue
                        accepted = candidate == "literal" or matches_profile(clip, rate)
                        trace("activación", heard, "aceptada" if accepted else "descartada")
                        if diagnostic:
                            WAKE_DIAGNOSTIC.decision(accepted)
                        elif accepted:
                            if session is not None:
                                session.set()
                            active = True
                            idle_notified = False
                            deadline = now + COMMAND_TIMEOUT
                            log("Activación de voz confirmada")
                            on_wake()
                        continue

                    if session is not None and not session.is_set():
                        active = False
                        pending_prompt = None
                        continue
                    if not heard:
                        trace("orden", "", "sin transcripción")
                        continue
                    command = spoken_command(heard)
                    if command == CLOSE_POPUP:
                        trace("orden", heard, "cerrar ventana")
                        if session is not None:
                            session.clear()
                        active = False
                        pending_prompt = None
                        on_command(CLOSE_POPUP)
                        continue

                    if pending_prompt is not None:
                        answer = followup_answer(pending_prompt, heard)
                        trace("respuesta", heard, f"aceptada: {answer}" if answer else "descartada")
                        if answer is None and pending_prompt == DISCORD_CALL and now < deadline:
                            continue
                        pending_prompt = None
                        command = answer
                    else:
                        trace("orden", heard, f"aceptada: {command}" if command else "descartada")

                    active = session is not None or command in FOLLOWUP_CHOICES
                    if command is not None:
                        idle_notified = False
                        if command in FOLLOWUP_CHOICES:
                            pending_prompt = command
                            deadline = now + FOLLOWUP_TIMEOUT
                        else:
                            deadline = now + COMMAND_TIMEOUT
                    on_command(command)
        except Exception as exc:
            LISTENER_STATUS.update(state="error", error=str(exc))
            if session is not None:
                session.clear()
            if str(exc) != last_error:
                last_error = str(exc)
                log(f"Micrófono no disponible, reintentando: {exc}")
            time.sleep(5)
