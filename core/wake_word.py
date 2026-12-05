"""Detecta la frase de activación y resuelve órdenes de voz."""

from __future__ import annotations

import json
import os
import time
from concurrent.futures import Future
from queue import Empty, Queue

from core.voice_intent import (
    CLOSE_POPUP, DISCORD_CALL, FOLLOWUP_CHOICES, OPEN_ZERO_CHAT, OPEN_ZERO_SETTINGS, PLAY_EXPLOSION, SHUTDOWN_CANCEL,
    WINDOWS_SHUTDOWN, followup_answer, normalize, resolve_command,
)
from core.voice_settings import read_settings, save_settings

COMMAND_TIMEOUT = 5
FOLLOWUP_TIMEOUT = 8
IDLE_NOTICE = "voice_idle"
LISTENER_STATUS = {"state": "iniciando", "device": "", "error": ""}
_INPUT_REQUESTS = Queue()


def switch_listener_input(*, usb_pnp):
    request = Future()
    _INPUT_REQUESTS.put((usb_pnp, request))
    try:
        request.result(timeout=8)
    except TimeoutError:
        if request.cancel():
            raise RuntimeError("Zero no respondió al cambio de micrófono.") from None
        request.result()


def _next_input_request():
    while True:
        try:
            usb_pnp, request = _INPUT_REQUESTS.get_nowait()
        except Empty:
            return None
        if request.set_running_or_notify_cancel():
            return usb_pnp, request
WAKE_SPELLINGS = {"hola", "oye cero", "oye zero", "hola cero", "hola zero", "ola cero", "ola zero", "hoy es cero", "hoy es zero"}
PROFILE_SPELLINGS = {
    "cero", "zero", "hoy cero", "hoy zero", "hoy el cero", "hoy en cero",
    "oye el cero", "oye y cero",
    # Transcripciones observadas cuando el audio coincidió con el perfil de «Oye Zero».
    "hoy es oro", "oye cerro", "hoy es enero", "oislo", "oye eso no",
    "oye solo", "oisdro", "oyeselo", "oye se lo",
}
WAKE_CONFIRMATIONS = (WAKE_SPELLINGS | PROFILE_SPELLINGS) - {"hola", "cero", "zero"}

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
    "ahora es fortnite": "abre fortnite",
    "aura informate": "abre fortnite",
    "aura y fortnite": "abre fortnite",
    "aure for mate": "abre fortnite",
    "aure for night": "abre fortnite",
    "aure fort knight": "abre fortnite",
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
    from core.voice_intent import (
        DISCORD_CALL_CONTROLS, DISCORD_STOP_SHARE_PHRASES, OPEN_DISCORD_SHARE, PLAY_OPERA_MUSIC,
        TARGETS, WINDOWS_DEVICE_COMMANDS,
    )

    commands = set(_COMMAND_VARIANTS.values()) | set(_CATALOG_VARIANTS.values())
    commands |= set(FOLLOWUP_CHOICES) | {"que hora es", "que dia es hoy", "llamada disco", OPEN_ZERO_CHAT, OPEN_ZERO_SETTINGS}
    commands.update({OPEN_DISCORD_SHARE, CLOSE_POPUP, PLAY_EXPLOSION, PLAY_OPERA_MUSIC})
    commands.update(DISCORD_STOP_SHARE_PHRASES)
    commands.update(DISCORD_CALL_CONTROLS)
    commands.update(WINDOWS_DEVICE_COMMANDS)
    commands.update(command for _, choices in FOLLOWUP_CHOICES.values() for command in choices.values())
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


def confirms_wake(text: str) -> bool:
    phrase = " ".join(normalize(text).replace(".", " ").split())
    return phrase in WAKE_CONFIRMATIONS


def voice_trace_line(stage: str, text: str, decision: str) -> str:
    excerpt = json.dumps(" ".join(text.split())[:120], ensure_ascii=False)
    return f"Voz [{stage}] Moonshine={excerpt} | {decision}"


def listen_for_wake_word(on_wake, on_command, log, session=None, on_level=None, is_busy=None):
    try:
        import numpy as np
        import sounddevice as audio
        from core.moonshine_asr import MODEL_LABEL, SpeechChunks, load_transcriber, transcribe
        from core import voice_acoustic
        from core.voice_hud import wake_allowed_on_monitor
        from core.voice_profile import (
            WAKE_DIAGNOSTIC, WakeAudioGain, compare_wake_audio, input_device, matches_profile, wake_threshold,
        )

    except Exception as exc:
        LISTENER_STATUS.update(state="error", error=str(exc))
        log(f"Activación por voz no disponible: {exc}")
        return

    recognizer = None

    def transcribe_clip(clip, rate):
        nonlocal recognizer
        if recognizer is None:
            recognizer = load_transcriber()
        return transcribe(recognizer, clip, rate)

    def trace_enabled():
        return read_settings()["trace"] is not False and os.getenv("ZERO_VOICE_TRACE") != "0"

    def trace(stage, heard, decision):
        if trace_enabled():
            log(voice_trace_line(stage, heard, decision))

    def log_rejection(reason):
        log(f"Voz [orden acústica] descartada: {reason}")

    last_verification_error = float("-inf")

    def verify_wake(clip, rate):
        nonlocal last_verification_error
        try:
            heard = transcribe_clip(clip, rate)
        except Exception as exc:
            now = time.monotonic()
            if now - last_verification_error >= 30:
                log(f"Voz [activación] no se pudo comprobar la transcripción: {exc}")
                last_verification_error = now
            return False
        accepted = confirms_wake(heard)
        trace("confirmación de activación", heard, "aceptada" if accepted else "descartada")
        return accepted

    last_error = None
    current_pnp = False
    pending_input = None
    while True:
        active = False
        pending_prompt = None
        idle_notified = False
        deadline = 0.0
        if pending_input is None:
            pending_input = _next_input_request()
        usb_pnp = pending_input[0] if pending_input is not None else current_pnp
        threshold = wake_threshold(usb_pnp=usb_pnp)
        try:
            device_index, device = input_device(audio, usb_pnp=usb_pnp)
            rate = int(device["default_samplerate"])
            block = rate // 20
            gain = WakeAudioGain()
            chunks = SpeechChunks(rate, block, minimum_onset=48.0 if usb_pnp else 75.0)
            was_acoustic_practice = False
            last_alignment_log = float("-inf")
            last_sequence_log = float("-inf")
            with audio.RawInputStream(samplerate=rate, channels=1, dtype="int16", device=device_index) as stream:
                LISTENER_STATUS.update(state="escuchando", device=device["name"], error="", usb_pnp=usb_pnp)
                log(f"Escuchando «Oye Zero» en {device['name']} con perfil acústico y confirmación {MODEL_LABEL}")
                last_error = None
                if pending_input is not None:
                    current_pnp = usb_pnp
                    pending_input[1].set_result(None)
                    pending_input = None
                while True:
                    pending_input = _next_input_request()
                    if pending_input is not None:
                        if session is not None:
                            session.clear()
                        break
                    data, overflow = stream.read(block)
                    raw = bytes(data)
                    now = time.monotonic()
                    acoustic_practice = WAKE_DIAGNOSTIC.acoustic_active()
                    if acoustic_practice != was_acoustic_practice:
                        chunks.reset()
                        was_acoustic_practice = acoustic_practice
                    diagnostic = acoustic_practice or WAKE_DIAGNOSTIC.active()
                    if diagnostic:
                        WAKE_DIAGNOSTIC.observe(raw, overflow)
                    if overflow:
                        chunks.reset()
                        continue
                    if active and (diagnostic or (session is not None and not session.is_set())):
                        active = False
                        pending_prompt = None
                        chunks.reset()
                    if pending_prompt == WINDOWS_SHUTDOWN and now >= deadline:
                        pending_prompt = None
                        active = False
                        chunks.reset()
                        if session is not None:
                            session.clear()
                        on_command(SHUTDOWN_CANCEL)
                        continue

                    samples = np.frombuffer(raw, dtype="<i2").astype(np.float32)
                    rms = float(np.sqrt(np.mean((samples - samples.mean()) ** 2)))
                    if active and pending_prompt != WINDOWS_SHUTDOWN and is_busy is not None and is_busy():
                        idle_notified = False
                        deadline = now + COMMAND_TIMEOUT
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
                    if active and on_level:
                        on_level(min(1.0, max(0.0, (rms - 60) / 1800)))
                    clip = chunks.feed(gain.apply(raw), rms)
                    if clip is None:
                        continue

                    if acoustic_practice:
                        WAKE_DIAGNOSTIC.acoustic_clip(clip, rate, verify_wake=verify_wake)
                        continue

                    if pending_prompt == WINDOWS_SHUTDOWN:
                        answer = voice_acoustic.recognize_shutdown_answer(clip, rate)
                        pending_prompt = None
                        active = False
                        chunks.reset()
                        if session is not None:
                            session.clear()
                        on_command(answer or SHUTDOWN_CANCEL)
                        continue

                    settings = read_settings()
                    acoustic_only = settings.get("acoustic_only", True)
                    acoustic_command = None
                    if active and not diagnostic:
                        acoustic_command = voice_acoustic.recognize_command(
                            clip, rate, on_rejection=log_rejection if trace_enabled() else None,
                            allow_close_tail=True,
                        )
                    acoustic_wake = False
                    comparison = None
                    if not active and not diagnostic:
                        if trace_enabled():
                            comparison = compare_wake_audio(clip, rate, threshold=threshold)
                            if comparison is not None:
                                acoustic_wake = comparison.accepted
                                if (comparison.fixed >= threshold and not acoustic_wake
                                        and now - last_sequence_log >= 5):
                                    log(f"Voz [activación acústica] descartada por secuencia: "
                                        f"similitud={comparison.fixed:.3f}, secuencia={comparison.temporal:.3f}")
                                    last_sequence_log = now
                                if ((comparison.fixed >= threshold) != comparison.aligned_accepted
                                        and now - last_alignment_log >= 5):
                                    log(f"Voz [alineación en prueba] {device['name']}: "
                                        f"actual={comparison.fixed:.3f}, alineado={comparison.aligned:.3f}")
                                    last_alignment_log = now
                        else:
                            acoustic_wake = matches_profile(clip, rate, threshold=threshold)
                    if WAKE_DIAGNOSTIC.acoustic_active():
                        continue
                    if not active:
                        if diagnostic:
                            heard = transcribe_clip(clip, rate)
                            WAKE_DIAGNOSTIC.heard(heard)
                            if heard and WAKE_DIAGNOSTIC.command(heard, spoken_command(heard)):
                                continue
                            WAKE_DIAGNOSTIC.decision(confirms_wake(heard))
                            continue
                        if not acoustic_wake:
                            continue
                        if not wake_allowed_on_monitor(settings.get("wake_monitor", "any")):
                            if trace_enabled():
                                log("Voz [activación] descartada: la ventana en foco está fuera del monitor configurado")
                            continue
                        if comparison is not None:
                            log(f"Voz [activación acústica] patrón coincide, pendiente de transcripción: Oye Zero · "
                                f"{device['name'].strip()} · similitud {comparison.fixed:.3f}/{threshold:.2f} "
                                f"· secuencia {comparison.temporal:.3f}")
                        if not verify_wake(clip, rate):
                            continue
                        if session is not None:
                            session.set()
                        active = True
                        idle_notified = False
                        deadline = time.monotonic() + COMMAND_TIMEOUT
                        log("Activación de voz confirmada")
                        on_wake()
                        continue

                    if session is not None and not session.is_set():
                        active = False
                        pending_prompt = None
                        continue
                    heard = transcribe_clip(clip, rate) if not acoustic_command and not acoustic_only else ""
                    if acoustic_command:
                        command = acoustic_command
                    elif heard:
                        command = spoken_command(heard)
                    else:
                        if not acoustic_only:
                            trace("orden", "", "sin transcripción")
                        continue
                    if command in {CLOSE_POPUP, OPEN_ZERO_CHAT, OPEN_ZERO_SETTINGS}:
                        if acoustic_command and trace_enabled():
                            log(f"Voz [orden acústica] patrón aceptado: {command}")
                        elif not acoustic_command:
                            trace("orden", heard, f"aceptada: {command}")
                        if session is not None:
                            session.clear()
                        active = False
                        pending_prompt = None
                        on_command(command)
                        continue

                    if pending_prompt is not None:
                        if acoustic_command:
                            choices = FOLLOWUP_CHOICES[pending_prompt][1].values()
                            answer = next(
                                (choice for choice in dict.fromkeys(choices)
                                 if acoustic_command == choice or acoustic_command == resolve_voice_action(choice)),
                                None,
                            )
                            if trace_enabled():
                                result = f"patrón aceptado: {answer}" if answer else "fuera de las opciones"
                                log(f"Voz [respuesta acústica] {result}")
                        else:
                            answer = followup_answer(pending_prompt, heard)
                            trace("respuesta", heard, f"aceptada: {answer}" if answer else "descartada")
                        if answer is None and now < deadline:
                            continue
                        pending_prompt = None
                        command = answer
                    elif acoustic_command:
                        if trace_enabled():
                            log(f"Voz [orden acústica] patrón aceptado: {command}")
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
            if pending_input is not None:
                pending_input[1].set_exception(exc)
                pending_input = None
                continue
            LISTENER_STATUS.update(state="error", error=str(exc))
            if session is not None:
                session.clear()
            if str(exc) != last_error:
                last_error = str(exc)
                log(f"Micrófono no disponible, reintentando: {exc}")
            time.sleep(5)
