"""Detecta la frase de activación y resuelve órdenes de voz."""

from __future__ import annotations

import json
import os
import time
from collections import deque
from concurrent.futures import Future
from queue import Empty, Queue

from core.voice_intent import (
    CLOSE_PHRASES, CLOSE_POPUP, DISCORD_CALL, DISCORD_MUSIC_PHRASES, DISCORD_MUSIC_PROMPT, PLAY_OPERA_MUSIC,
    FOLLOWUP_CHOICES, OPEN_ZERO_CHAT, OPEN_ZERO_SETTINGS,
    CHOOSE_MUSIC_TRACK, MUSIC_MORE, MUSIC_OPTIONS, MUSIC_OR_AI, PLAY_DISCORD_TRACK, PLAY_EXPLOSION, PLAY_OPERA_TRACK,
    SHUTDOWN_CANCEL, WINDOWS_SHUTDOWN,
    AI_QUESTION_PREFIX, ai_command, discord_music_prompt_request, followup_answer, music_choice, music_or_ai_command,
    normalize, requested_discord_track,
    requested_track, requested_track_control,
    resolve_command, windows_media_command,
)
from core.voice_settings import read_settings, save_settings

COMMAND_TIMEOUT = 5
FOLLOWUP_TIMEOUT = 8
# Audio previo a detectar la tecla: cubre el sondeo y los toques muy cortos.
PUSH_PREROLL = 0.3
PUSH_MAX_SECONDS = 15
IDLE_NOTICE = "voice_idle"
IDLE_CLOSE = "voice_idle_close"
PUSH_TO_TALK_MISSED = "push_to_talk_missed"
PUSH_TO_TALK_EMPTY = "push_to_talk_empty"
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
_WAKE_NEAR_MISREADS = {
    "oye dero": 0.55, "hoy es dero": 0.55, "hoy es ero": 0.55, "hoy a cero": 0.55, "oye sev": 0.55,
    # Transcripciones reales de «Oye Zero» en el equipo del usuario.
    "oye celo": 0.55, "oye cello": 0.55, "hoy es celo": 0.55,
    "hoy es de rodriguez": 0.45, "hoy es rodriguez": 0.45, "hoy es el dia de hoy": 0.45,
}
_WAKE_AMBIGUOUS_MISREADS = {
    "hoy es de lo", "hoy es de los", "oye espero", "hoy es de ropa", "hoy es dr", "hoy es de europa",
    "hoy es de noviembre", "hoy es derog", "hoy es de rock", "hoy es el op",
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
        DISCORD_CALL_CONTROLS, DISCORD_STOP_SHARE_PHRASES, OPEN_DISCORD_SHARE, OPERA_TRACK_ACTIONS,
        AI_EXPLAIN_WINDOW, AI_MODE_OFF, AI_MODE_ON, AUDIO_OUTPUT_COMMANDS, DISCORD_CHANNEL_PICKER,
        MUSIC_MORE, NOW_PLAYING, OPEN_ZERO_LOG, TOGGLE_PRESENCE, TARGETS, WINDOWS_DEVICE_COMMANDS,
    )

    commands = set(_COMMAND_VARIANTS.values()) | set(_CATALOG_VARIANTS.values())
    commands |= set(FOLLOWUP_CHOICES) | {
        "que hora es", "que dia es hoy", "llamada disco", DISCORD_CHANNEL_PICKER,
        OPEN_ZERO_CHAT, OPEN_ZERO_SETTINGS,
    }
    commands.update({OPEN_DISCORD_SHARE, CLOSE_POPUP, PLAY_EXPLOSION, PLAY_OPERA_MUSIC, OPEN_ZERO_LOG})
    commands.add(DISCORD_MUSIC_PROMPT)
    commands.update(OPERA_TRACK_ACTIONS)
    commands.update(MUSIC_OPTIONS)
    commands.add(MUSIC_MORE)
    commands.update(DISCORD_STOP_SHARE_PHRASES)
    commands.update(DISCORD_CALL_CONTROLS)
    commands.update(WINDOWS_DEVICE_COMMANDS)
    commands.add(TOGGLE_PRESENCE)
    commands.update(AUDIO_OUTPUT_COMMANDS)
    commands.add(NOW_PLAYING)
    commands.update({AI_MODE_ON, AI_MODE_OFF, AI_EXPLAIN_WINDOW})
    commands.update(command for _, choices in FOLLOWUP_CHOICES.values() for command in choices.values())
    commands |= {f"abre {canonical}" for canonical in TARGETS}
    commands |= {
        "abre descargas", "abre documentos", "abre escritorio", "abre imagenes",
        "abre videos", "abre capturas",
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

    if (choice := music_choice(text)) is not None:
        return MUSIC_OPTIONS[choice - 1]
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


def confirms_wake(text: str, comparison=None) -> bool:
    phrase = " ".join(normalize(text).replace(".", " ").split())
    if phrase in WAKE_CONFIRMATIONS or phrase in {"oye 0", "hoy es 0", "oye selo"}:
        return True
    if comparison is None:
        return False
    if comparison.fixed < comparison.threshold:
        # Moonshine emitió esta frase con dos coincidencias después de alinear el ritmo.
        return (phrase == "hoy es de europa" and comparison.accepted
                and comparison.fixed >= comparison.threshold - 0.008
                and comparison.aligned >= comparison.threshold + 0.004)
    if phrase in _WAKE_NEAR_MISREADS:
        return comparison.temporal >= _WAKE_NEAR_MISREADS[phrase]
    if phrase == "oye espero" and comparison.fixed >= comparison.threshold + 0.03:
        return comparison.temporal >= 0.54
    return (phrase in _WAKE_AMBIGUOUS_MISREADS and comparison.fixed >= comparison.threshold + 0.02
            and comparison.temporal >= 0.65)


def voice_trace_line(stage: str, text: str, decision: str) -> str:
    excerpt = json.dumps(" ".join(text.split())[:120], ensure_ascii=False)
    return f"Voz [{stage}] Moonshine={excerpt} | {decision}"


def _followup_choices(prompt):
    """Opciones acústicas de la pregunta pendiente: nunca el catálogo completo."""
    if prompt not in FOLLOWUP_CHOICES:
        return None
    return tuple(dict.fromkeys(FOLLOWUP_CHOICES[prompt][1].values())) + (CLOSE_POPUP,)


def _acoustic_followup(prompt, command):
    choices = FOLLOWUP_CHOICES[prompt][1].values()
    return next((choice for choice in dict.fromkeys(choices)
                 if command == choice or command == resolve_voice_action(choice)), None)


def listen_for_wake_word(on_wake, on_command, log, session=None, on_level=None, is_busy=None, *,
                         music_titles=False, ai_active=None, music_selection=None, on_music_choice=None,
                         push_to_talk=None, on_push_to_talk=None, continuous=None):
    try:
        import numpy as np
        import sounddevice as audio
        from core.moonshine_asr import (
            MODEL_LABEL, SpeechChunks, load_transcriber, prepare_wake_retry, transcribe, wake_transcription_detail,
        )
        from core import voice_acoustic
        from core.voice_hud import wake_allowed_on_monitor
        from core.voice_profile import (
            WAKE_DIAGNOSTIC, WAKE_MIN_TEMPORAL_SIMILARITY, WAKE_PROFILE_LABELS, WakeAudioGain,
            compare_wake_audio, input_device, wake_threshold,
        )

    except Exception as exc:
        LISTENER_STATUS.update(state="error", error=str(exc))
        log(f"Activación por voz no disponible: {exc}")
        return

    recognizers = {}
    discord_title_language = os.getenv("ZERO_DISCORD_TITLE_LANGUAGE", "es").strip().lower()
    discord_title_model = "medium_en" if discord_title_language == "en" else "small"

    def transcribe_clip(clip, rate, quality="tiny", *, raw=False):
        if quality not in recognizers:
            recognizers[quality] = load_transcriber(quality)
        return transcribe(recognizers[quality], clip, rate, raw=raw)

    def confirm_music_or_ai(clip, rate):
        try:
            heard = transcribe_clip(clip, rate)
        except Exception as exc:
            trace("confirmación música o IA", "", f"sin transcripción: {type(exc).__name__}")
            return None
        command = music_or_ai_command(heard)
        if command is not None:
            trace("confirmación música o IA", heard, f"entendí: {command}")
        return command

    def music_transcriptions(clip, rate, qualities=("base", "small")):
        for quality in qualities:
            try:
                yield transcribe_clip(clip, rate, quality)
            except Exception:
                continue

    def track_title_candidates(transcriptions, fallback=None, *, parse_title=requested_track):
        """Los títulos en inglés se dictan mejor con base; small cubre nombres en español."""
        titles = [title for phrase in transcriptions if (title := parse_title(phrase))]
        if fallback:
            titles.append(fallback)
        unique = []
        seen = set()
        for title in titles:
            key = normalize(title)
            if key and key not in seen:
                seen.add(key)
                unique.append(title)
        return unique[:2]

    def discord_title_reply(phrase):
        if normalize(phrase).strip(" .") in CLOSE_PHRASES | DISCORD_MUSIC_PHRASES:
            return None
        return (requested_discord_track(phrase) or requested_track(phrase)
                or requested_track(f"pon la canción {phrase}"))

    def dictate_discord_title(clip, rate):
        heard = transcribe_clip(clip, rate, discord_title_model)
        if normalize(heard).strip(" .") in CLOSE_PHRASES:
            return CLOSE_POPUP
        title = discord_title_reply(heard)
        trace("título de Discord", heard,
              f"buscando: {title}" if title else "sin título reconocido")
        return PLAY_DISCORD_TRACK + title if title else None

    def trace_enabled():
        return read_settings()["trace"] is not False and os.getenv("ZERO_VOICE_TRACE") != "0"

    def trace(stage, heard, decision):
        if trace_enabled():
            log(voice_trace_line(stage, heard, decision))

    def log_rejection(reason):
        log(f"Voz [orden acústica] descartada: {reason}")

    def recognize_push_command(clip, rate, prompt, choices=None):
        if prompt == WINDOWS_SHUTDOWN:
            answer = voice_acoustic.recognize_shutdown_answer(clip, rate) if clip else None
            return answer or SHUTDOWN_CANCEL
        if prompt == DISCORD_MUSIC_PROMPT:
            return dictate_discord_title(clip, rate) if clip else None
        if choices is None:
            choices = _followup_choices(prompt)
        command = None
        if clip:
            def log_push_rejection(reason):
                log(f"Voz [pulsar para hablar] descartada: {reason}")

            command = voice_acoustic.recognize_command(
                clip, rate, choices=choices, on_rejection=log_push_rejection if trace_enabled() else None,
            )
        if command in {CLOSE_POPUP, OPEN_ZERO_CHAT, OPEN_ZERO_SETTINGS}:
            return command
        if prompt in FOLLOWUP_CHOICES:
            return _acoustic_followup(prompt, command)
        return command

    last_verification_error = float("-inf")

    def verify_wake(clip, rate, comparison=None):
        nonlocal last_verification_error
        profile = WAKE_PROFILE_LABELS[comparison.profile if comparison is not None else None]
        attempts = []
        stage = "confirmación de activación"
        accepted = False
        failure = ""

        def check(audio):
            heard = transcribe_clip(audio, rate, raw=True)
            confirmed = confirms_wake(heard, comparison)
            outcome = "aceptada" if confirmed else (
                "descartada: frase no confirmada" if heard.strip() else "descartada: sin transcripción"
            )
            attempts.append((stage, outcome, heard))
            return confirmed

        try:
            accepted = check(clip)
            if not accepted:
                stage = "segundo intento de activación"
                if comparison is None or comparison.fixed < comparison.threshold or comparison.temporal < 0.65:
                    attempts.append((stage, "no se llamó a Moonshine: no alcanzó el umbral del reintento", None))
                else:
                    stage = "preparación del reintento"
                    retry = prepare_wake_retry(clip, rate)
                    stage = "segundo intento de activación"
                    if retry is None:
                        attempts.append((stage, "no se llamó a Moonshine: no se pudo preparar el audio", None))
                    else:
                        accepted = check(retry)
        except Exception as exc:
            issue = "no se llamó a Moonshine: error al preparar el audio" if stage == "preparación del reintento" else (
                "error de transcripción"
            )
            failure = f"{issue} ({type(exc).__name__})"
            attempts.append((stage, failure, None))

        details = []
        tracing = trace_enabled()
        for name, outcome, heard in attempts:
            if not accepted and heard is not None:
                outcome = f"{outcome} · {wake_transcription_detail(heard)}"
            details.append(f"{name.capitalize()}: {outcome}")
            if tracing:
                log(f"Voz [{name}] perfil={profile} · {outcome}")
        if failure and not tracing:
            now = time.monotonic()
            if now - last_verification_error >= 30:
                log(f"Voz [{stage}] perfil={profile} · {failure}")
                last_verification_error = now
        return accepted, "\n".join(details)

    last_error = None
    current_pnp = False
    pending_input = None
    while True:
        active = False
        pending_prompt = None
        idle_notified = False
        deadline = 0.0
        push_token = None
        push_clip = None
        push_started = False
        push_selection = None
        push_followup = False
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
            push_preroll = deque(maxlen=max(1, round(PUSH_PREROLL / (block / rate))))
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
                        push_preroll.clear()
                        push_started = False
                        push_clip = None
                        continue
                    if continuous is not None and not diagnostic and pending_prompt is None:
                        # Manos libres: se escucha sin «Oye Zero» y el silencio no cierra la sesión.
                        try:
                            always_on = bool(continuous())
                        except Exception:
                            always_on = False
                        if always_on:
                            deadline = now + COMMAND_TIMEOUT
                            idle_notified = False
                            if session is not None and not session.is_set():
                                session.set()
                            if not active:
                                active = True
                    if active and (diagnostic or (session is not None and not session.is_set())):
                        active = False
                        pending_prompt = None
                        push_followup = False
                        chunks.reset()
                    if pending_prompt == WINDOWS_SHUTDOWN and now >= deadline:
                        pending_prompt = None
                        active = False
                        chunks.reset()
                        if session is not None:
                            session.clear()
                        on_command(SHUTDOWN_CANCEL)
                        continue
                    if push_followup and now >= deadline:
                        active = push_followup = False
                        pending_prompt = None
                        push_started = False
                        push_clip = None
                        if session is not None:
                            session.clear()
                        on_command(IDLE_CLOSE)

                    samples = np.frombuffer(raw, dtype="<i2").astype(np.float32)
                    rms = float(np.sqrt(np.mean((samples - samples.mean()) ** 2)))
                    push_preroll.append(raw)
                    if push_to_talk is not None:
                        binding, held = push_to_talk()
                        if held:
                            if binding != push_token:
                                push_token = binding
                                chunks.reset()
                                push_started = not diagnostic and not (is_busy and is_busy())
                                # Incluye el audio inmediatamente anterior a la tecla: así un
                                # toque corto o un sondeo tardío no pierden el inicio de la orden.
                                push_clip = b"".join(list(push_preroll)[:-1]) if push_started else None
                                if push_started:
                                    push_selection = (music_selection() if music_selection and on_music_choice
                                                      and pending_prompt is None else None)
                                    if session is not None:
                                        session.set()
                                    if on_push_to_talk is not None:
                                        on_push_to_talk(pending_prompt is not None or push_selection is not None)
                            if diagnostic or (session is not None and not session.is_set()):
                                push_started = False
                            if push_started and len(push_clip) < rate * 2 * PUSH_MAX_SECONDS:
                                push_clip += raw
                            if push_started and on_level:
                                on_level(min(1.0, max(0.0, (rms - 60) / 1800)))
                            if not diagnostic:
                                continue
                        elif push_token is not None:
                            clip = b""
                            if binding == push_token and not diagnostic:
                                # El bloque leído al soltar aún contiene el final de la frase.
                                clip = (push_clip or b"") + raw
                            push_token = None
                            push_clip = None
                            chunks.reset()
                            if on_level:
                                on_level(0.0)
                            if diagnostic or not push_started or (session is not None and not session.is_set()):
                                continue
                            if push_selection is not None:
                                generation, count = push_selection
                                choices = MUSIC_OPTIONS[:count] + (MUSIC_MORE, CLOSE_POPUP)
                                command = recognize_push_command(clip, rate, None, choices)
                                active = False
                                if session is not None:
                                    session.clear()
                                if music_selection() == push_selection:
                                    if command in MUSIC_OPTIONS[:count]:
                                        on_music_choice(generation, choices.index(command) + 1)
                                    elif command in (MUSIC_MORE, CLOSE_POPUP):
                                        on_command(command)
                                continue
                            command = recognize_push_command(clip, rate, pending_prompt)
                            if command is None and pending_prompt in FOLLOWUP_CHOICES and clip:
                                heard = transcribe_clip(clip, rate)
                                command = followup_answer(pending_prompt, heard)
                                trace("respuesta", heard,
                                      f"aceptada: {command}" if command else "descartada")
                            if command is None and pending_prompt is None and clip:
                                tail = voice_acoustic.discord_music_prefix(clip, rate)
                                if tail:
                                    command = dictate_discord_title(tail, rate)
                            if command is None and pending_prompt is not None:
                                continue
                            if command == DISCORD_MUSIC_PROMPT and trace_enabled():
                                log(f"Voz [pulsar para hablar] patrón aceptado: {DISCORD_MUSIC_PROMPT}")
                            push_followup = command in FOLLOWUP_CHOICES or command == DISCORD_MUSIC_PROMPT
                            active = push_followup
                            pending_prompt = command if push_followup else None
                            if push_followup:
                                deadline = now + FOLLOWUP_TIMEOUT
                            elif session is not None:
                                session.clear()
                            if command is None and not voice_acoustic.has_voice(clip, rate):
                                # Mantener Suprimir para borrar texto no debe terminar en un error.
                                on_command(PUSH_TO_TALK_EMPTY)
                            else:
                                on_command(command or PUSH_TO_TALK_MISSED)
                            continue
                        if push_followup and pending_prompt != DISCORD_MUSIC_PROMPT:
                            continue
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
                            on_command(IDLE_CLOSE)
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
                        WAKE_DIAGNOSTIC.acoustic_clip(clip, rate, verify_wake=verify_wake,
                                                     confirm_music_or_ai=confirm_music_or_ai)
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

                    if pending_prompt == DISCORD_MUSIC_PROMPT:
                        command = dictate_discord_title(clip, rate)
                        if command:
                            pending_prompt = None
                            push_followup = False
                            active = command != CLOSE_POPUP and session is not None
                            if command == CLOSE_POPUP and session is not None:
                                session.clear()
                            deadline = time.monotonic() + COMMAND_TIMEOUT
                            on_command(command)
                        continue

                    selection = music_selection() if music_selection and on_music_choice and not diagnostic else None
                    if selection is not None and pending_prompt is None:
                        generation, count = selection
                        choices = MUSIC_OPTIONS[:count] + (MUSIC_MORE, CLOSE_POPUP)
                        calibrated = voice_acoustic.recognize_command(clip, rate, choices=choices)
                        if calibrated in (MUSIC_MORE, CLOSE_POPUP):
                            on_command(calibrated)
                            continue
                        if calibrated in choices:
                            number = choices.index(calibrated) + 1
                        else:
                            heard = transcribe_clip(clip, rate)
                            plain = normalize(heard).strip(" .")
                            if plain == MUSIC_MORE:
                                on_command(MUSIC_MORE)
                                continue
                            if plain in CLOSE_PHRASES:
                                on_command(CLOSE_POPUP)
                                continue
                            number = music_choice(heard)
                        if number is not None and number <= count and music_selection() == selection:
                            on_music_choice(generation, number)
                            continue

                    settings = read_settings()
                    acoustic_only = settings.get("acoustic_only", True)
                    followup_choices = _followup_choices(pending_prompt)
                    acoustic_command = None
                    if active and not diagnostic:
                        acoustic_command = voice_acoustic.recognize_command(
                            clip, rate, on_rejection=log_rejection if trace_enabled() else None,
                            allow_close_tail=True, choices=followup_choices,
                        )
                        if acoustic_command is None and pending_prompt is None:
                            tail = voice_acoustic.discord_music_prefix(clip, rate)
                            if tail:
                                title_command = dictate_discord_title(tail, rate)
                                if title_command and title_command.startswith(PLAY_DISCORD_TRACK):
                                    if trace_enabled():
                                        log("Voz [orden acústica] prefijo de música en Discord aceptado")
                                    deadline = time.monotonic() + COMMAND_TIMEOUT
                                    on_command(title_command)
                                    continue
                    acoustic_wake = False
                    comparison = None
                    if not active and not diagnostic:
                        tracing = trace_enabled()
                        comparison = compare_wake_audio(clip, rate, threshold=threshold, trace_alignment=tracing)
                        if comparison is not None:
                            acoustic_wake = comparison.accepted
                            profile = WAKE_PROFILE_LABELS[comparison.profile]
                            if (tracing and comparison.fixed >= threshold and not acoustic_wake
                                    and now - last_sequence_log >= 5):
                                log(f"Voz [activación acústica] descartada por secuencia: perfil={profile}, "
                                    f"similitud={comparison.fixed:.3f}, secuencia={comparison.temporal:.3f}"
                                    f"/{WAKE_MIN_TEMPORAL_SIMILARITY:.2f} · no se llamó a Moonshine")
                                last_sequence_log = now
                            if (tracing and comparison.fixed < threshold and comparison.aligned_accepted
                                    and now - last_alignment_log >= 5):
                                result = ("pendiente de transcripción" if acoustic_wake
                                          else "fuera del margen; no se llamó a Moonshine")
                                log(f"Voz [alineación] perfil={profile} ({result}): "
                                    f"actual={comparison.fixed:.3f}, alineado={comparison.aligned:.3f}")
                                last_alignment_log = now
                    if WAKE_DIAGNOSTIC.acoustic_active():
                        continue
                    if not active:
                        if diagnostic:
                            if WAKE_DIAGNOSTIC.mode == "wake":
                                try:
                                    heard = transcribe_clip(clip, rate, raw=True)
                                except Exception as exc:
                                    WAKE_DIAGNOSTIC.transcription_error(type(exc).__name__)
                                    continue
                            else:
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
                                log("Voz [activación] descartada: ventana fuera del monitor configurado · "
                                    "no se llamó a Moonshine")
                            continue
                        if comparison is not None and trace_enabled():
                            log(f"Voz [activación acústica] patrón coincide, pendiente de transcripción: Oye Zero · "
                                f"perfil={WAKE_PROFILE_LABELS[comparison.profile]} · similitud {comparison.fixed:.3f}/{threshold:.2f} "
                                f"· secuencia {comparison.temporal:.3f}")
                        confirmed, _ = verify_wake(clip, rate, comparison)
                        if not confirmed:
                            continue
                        if session is not None:
                            session.set()
                        active = True
                        idle_notified = False
                        deadline = time.monotonic() + COMMAND_TIMEOUT
                        log(f"Activación de voz confirmada · perfil={WAKE_PROFILE_LABELS[comparison.profile]}")
                        on_wake()
                        continue

                    if session is not None and not session.is_set():
                        active = False
                        pending_prompt = None
                        continue
                    dictate_title = music_titles and pending_prompt is None
                    dictate_ai = ai_active is not None and pending_prompt is None
                    ai_enabled = dictate_ai and ai_active()
                    followup_text = pending_prompt is not None and acoustic_command is None
                    heard = ""
                    if not acoustic_command and (not acoustic_only or dictate_title or dictate_ai or followup_text):
                        heard = transcribe_clip(clip, rate)
                    if acoustic_command:
                        confirmed = (confirm_music_or_ai(clip, rate)
                                     if pending_prompt is None and acoustic_command in MUSIC_OR_AI else None)
                        command = confirmed or acoustic_command
                    elif heard or dictate_title:
                        spoken = None if acoustic_only else spoken_command(heard)
                        if (pending_prompt is None and (spoken == DISCORD_MUSIC_PROMPT
                                or discord_music_prompt_request(heard) or requested_discord_track(heard))):
                            trace("orden", heard, "Discord requiere la frase acústica entrenada")
                            continue
                        control = (windows_media_command(heard) or requested_track_control(heard)
                                   if dictate_title else None)
                        choice = music_choice(heard) if dictate_title else None
                        if choice is not None:
                            control = CHOOSE_MUSIC_TRACK + str(choice)
                        control = (ai_command(heard) if pending_prompt is None else None) or control
                        title = requested_track(heard) if pending_prompt is None else None
                        if control:
                            command = control
                        elif ai_enabled and heard and not title:
                            suggestion = spoken_command(heard)
                            if suggestion == DISCORD_MUSIC_PROMPT:
                                continue
                            command = suggestion or AI_QUESTION_PREFIX + heard
                        elif dictate_title and pending_prompt is None and (title or spoken is None):
                            transcriptions = tuple(phrase for phrase in music_transcriptions(clip, rate)
                                                   if not (discord_music_prompt_request(phrase)
                                                           or requested_discord_track(phrase)))
                            titles = track_title_candidates(transcriptions, title)
                            retry = next((phrase for phrase in transcriptions
                                          if requested_track_control(phrase) == PLAY_OPERA_MUSIC), None)
                            if titles:
                                command = PLAY_OPERA_TRACK + " | ".join(titles)
                            elif retry:
                                command = PLAY_OPERA_MUSIC
                                heard = retry
                            elif acoustic_only:
                                trace("orden", heard, "descartada: sin orden de música reconocida")
                                continue
                            else:
                                command = spoken
                        elif title:
                            command = PLAY_OPERA_TRACK + title
                        elif acoustic_only and pending_prompt is None:
                            continue
                        else:
                            command = spoken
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
                            answer = _acoustic_followup(pending_prompt, acoustic_command)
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
                        if not (isinstance(command, str) and command.startswith(AI_QUESTION_PREFIX)):
                            trace("orden", heard, f"aceptada: {command}" if command else "descartada")

                    followup = command in FOLLOWUP_CHOICES or command == DISCORD_MUSIC_PROMPT
                    active = session is not None or followup
                    if command is not None:
                        idle_notified = False
                        if followup:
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
