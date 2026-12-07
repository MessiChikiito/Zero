"""Detecta la frase de activación y resuelve órdenes de voz."""

from __future__ import annotations

import json
import os
import time
from concurrent.futures import Future
from queue import Empty, Queue

from core.voice_intent import (
    CLOSE_POPUP, DISCORD_CALL, FOLLOWUP_CHOICES, OPEN_ZERO_CHAT, OPEN_ZERO_SETTINGS,
    PLAY_EXPLOSION, PLAY_OPERA_TRACK, SHUTDOWN_CANCEL, WINDOWS_SHUTDOWN,
    AI_QUESTION_PREFIX, ai_command, followup_answer, normalize, requested_track, requested_track_control,
    resolve_command, windows_media_command,
)
from core.voice_settings import read_settings, save_settings

COMMAND_TIMEOUT = 5
FOLLOWUP_TIMEOUT = 8
IDLE_NOTICE = "voice_idle"
IDLE_CLOSE = "voice_idle_close"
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
        DISCORD_CALL_CONTROLS, DISCORD_STOP_SHARE_PHRASES, OPEN_DISCORD_SHARE, OPERA_TRACK_ACTIONS, PLAY_OPERA_MUSIC,
        AI_EXPLAIN_WINDOW, AI_MODE_OFF, AI_MODE_ON, AUDIO_OUTPUT_COMMANDS, NOW_PLAYING, OPEN_ZERO_LOG,
        TARGETS, WINDOWS_DEVICE_COMMANDS,
    )

    commands = set(_COMMAND_VARIANTS.values()) | set(_CATALOG_VARIANTS.values())
    commands |= set(FOLLOWUP_CHOICES) | {"que hora es", "que dia es hoy", "llamada disco", OPEN_ZERO_CHAT, OPEN_ZERO_SETTINGS}
    commands.update({OPEN_DISCORD_SHARE, CLOSE_POPUP, PLAY_EXPLOSION, PLAY_OPERA_MUSIC, OPEN_ZERO_LOG})
    commands.update(OPERA_TRACK_ACTIONS)
    commands.update(DISCORD_STOP_SHARE_PHRASES)
    commands.update(DISCORD_CALL_CONTROLS)
    commands.update(WINDOWS_DEVICE_COMMANDS)
    commands.update(AUDIO_OUTPUT_COMMANDS)
    commands.add(NOW_PLAYING)
    commands.update({AI_MODE_ON, AI_MODE_OFF, AI_EXPLAIN_WINDOW})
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


def listen_for_wake_word(on_wake, on_command, log, session=None, on_level=None, is_busy=None, *,
                         music_titles=False, ai_active=None):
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

    def transcribe_clip(clip, rate, quality="tiny", *, raw=False):
        if quality not in recognizers:
            recognizers[quality] = load_transcriber(quality)
        return transcribe(recognizers[quality], clip, rate, raw=raw)

    def track_title_candidates(clip, rate, fallback=None):
        """Los títulos en inglés se dictan mejor con base; small cubre nombres en español."""
        titles = []
        for quality in ("base", "small"):
            try:
                heard_title = transcribe_clip(clip, rate, quality)
            except Exception:
                continue
            title = requested_track(heard_title)
            if title:
                titles.append(title)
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

    def trace_enabled():
        return read_settings()["trace"] is not False and os.getenv("ZERO_VOICE_TRACE") != "0"

    def trace(stage, heard, decision):
        if trace_enabled():
            log(voice_trace_line(stage, heard, decision))

    def log_rejection(reason):
        log(f"Voz [orden acústica] descartada: {reason}")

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
                    heard = ""
                    if not acoustic_command and (not acoustic_only or dictate_title or dictate_ai):
                        heard = transcribe_clip(clip, rate)
                    if acoustic_command:
                        command = acoustic_command
                    elif heard:
                        control = (windows_media_command(heard) or requested_track_control(heard)
                                   if dictate_title else None)
                        control = (ai_command(heard) if pending_prompt is None else None) or control
                        title = requested_track(heard) if pending_prompt is None else None
                        spoken = None if acoustic_only else spoken_command(heard)
                        if control:
                            command = control
                        elif ai_enabled and not title:
                            command = spoken_command(heard) or AI_QUESTION_PREFIX + heard
                        elif dictate_title and pending_prompt is None and (title or spoken is None):
                            titles = track_title_candidates(clip, rate, title)
                            if titles:
                                command = PLAY_OPERA_TRACK + " | ".join(titles)
                            elif acoustic_only:
                                continue
                            else:
                                command = spoken
                        elif title:
                            command = PLAY_OPERA_TRACK + title
                        elif acoustic_only:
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
                        if not (isinstance(command, str) and command.startswith(AI_QUESTION_PREFIX)):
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
