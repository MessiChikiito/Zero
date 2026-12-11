"""Plantillas acústicas locales para órdenes cortas y personalizadas."""

from __future__ import annotations

import base64
import json
import tempfile
import threading
from functools import lru_cache
from pathlib import Path

import numpy as np

from core.voice_intent import (
    AUDIO_OUTPUT_COMMANDS, CLOSE_POPUP, DISCORD_MUSIC_PROMPT, DISCORD_STOP_SHARE_PHRASES,
    SHUTDOWN_ANSWERS, STOP_DISCORD_SHARE,
)
from core.voice_profile import PROFILE_PATH as WAKE_PROFILE_PATH


PROFILE_PATH = WAKE_PROFILE_PATH.with_name("acoustic-commands-v1.json")
LEGACY_PATH = WAKE_PROFILE_PATH.with_name("fortnite-acoustic-v1.npy")
_write_lock = threading.Lock()
REQUIRED_SAMPLES = 3
SHAPE = (40, 12)
SAMPLE_DTYPE = np.dtype([("duration_ms", "<u2"), ("bands", "i1", SHAPE)])
MAX_DISTANCE = 0.415
COMMAND_DURATION_MS = (220, 2600)
SHORT_REPLY_DURATION_MS = (120, 1000)
MIN_DURATION_RATIO = 0.74
MAX_DURATION_RATIO = 1.35
# Ventaja mínima de distancia para resolver un empate acústico entre órdenes parecidas
# («audio a monitor» frente a «audio a audífonos»). Sin ventaja clara se descarta.
COMMAND_MARGIN = 0.02


def has_voice(audio: bytes, rate: int) -> bool:
    """Energía sostenida sobre el ruido de fondo: un clic de tecla no cuenta."""
    if rate < 12000 or len(audio) % 2:
        return False
    signal = np.frombuffer(audio, dtype="<i2").astype(np.float32)
    window = max(1, rate // 50)
    frames = signal[: len(signal) // window * window].reshape(-1, window)
    if len(frames) < 4:
        return False
    levels = np.sqrt(np.mean(frames ** 2, axis=1))
    threshold = max(48.0, float(np.percentile(levels, 20)) * 2.2)
    return int(np.count_nonzero(levels >= threshold)) >= 4


@lru_cache(maxsize=4)
def _spectral_filters(rate: int, fft_size: int) -> tuple[np.ndarray, np.ndarray]:
    frequencies = np.fft.rfftfreq(fft_size, 1 / rate)
    mel_edges = np.log10(1 + np.array([100, 5500]) / 700)
    centers = 700 * (10 ** np.linspace(*mel_edges, 34) - 1)
    rising = (frequencies[:, None] - centers[:-2]) / (centers[1:-1] - centers[:-2])
    falling = (centers[2:] - frequencies[:, None]) / (centers[2:] - centers[1:-1])
    filters = np.maximum(0, np.minimum(rising, falling))
    filters /= filters.sum(axis=0)
    cepstrum = np.cos(np.pi / 32 * (np.arange(32)[:, None] + 0.5) * np.arange(1, SHAPE[1] + 1))
    return filters, cepstrum


def command_signature(audio: bytes, rate: int, *, short_reply=False) -> tuple[np.ndarray, int] | None:
    if rate < 12000 or len(audio) % 2:
        return None
    signal = np.frombuffer(audio, dtype="<i2").astype(np.float32)
    hop = rate // 100
    size = round(rate * 0.030)
    if len(signal) < size:
        return None
    frames = np.lib.stride_tricks.sliding_window_view(signal, size)[::hop]
    rms = np.std(frames, axis=1)
    peak = float(rms.max())
    floor = float(np.percentile(rms, 20))
    if peak < max(35, floor * 2.5):
        return None
    voiced = np.flatnonzero(rms >= max(24, peak * 0.07, floor * 1.6))
    if len(voiced) < 12:
        return None
    duration_ms = round((voiced[-1] - voiced[0]) * hop * 1000 / rate)
    minimum, maximum = SHORT_REPLY_DURATION_MS if short_reply else COMMAND_DURATION_MS
    if not minimum <= duration_ms <= maximum:
        return None
    indexes = np.rint(np.linspace(voiced[0], voiced[-1], SHAPE[0])).astype(int)
    selected = frames[indexes]
    preemphasis = selected[:, 1:] - 0.95 * selected[:, :-1]
    fft_size = 1 << (size - 1).bit_length()
    filters, cepstrum = _spectral_filters(rate, fft_size)
    power = np.abs(np.fft.rfft(preemphasis * np.hanning(size - 1), n=fft_size)) ** 2
    mel = power @ filters
    coefficients = np.log(np.maximum(mel, max(1.0, mel.max() * 1e-5))) @ cepstrum
    # Atenúa el timbre constante y conserva los cambios de sonido entre sílabas.
    coefficients -= 0.80 * coefficients.mean(axis=0)
    coefficients /= np.maximum(np.linalg.norm(coefficients, axis=1, keepdims=True), 1e-6)
    return np.rint(coefficients * 127).astype(np.int8), duration_ms


def _valid_samples(samples: np.ndarray, *, short_reply=False) -> bool:
    minimum, maximum = SHORT_REPLY_DURATION_MS if short_reply else COMMAND_DURATION_MS
    return (
        samples.dtype == SAMPLE_DTYPE
        and samples.ndim == 1
        and len(samples) > 0
        and np.all((samples["duration_ms"] >= minimum) & (samples["duration_ms"] <= maximum))
    )


@lru_cache(maxsize=4)
def _load_profiles(path: Path, mtime: int, size: int) -> dict[str, np.ndarray]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    profiles = {}
    for command, encoded in data.items():
        try:
            samples = np.frombuffer(base64.b64decode(encoded, validate=True), dtype=SAMPLE_DTYPE)
        except (TypeError, ValueError):
            continue
        if command and (not len(samples) or _valid_samples(samples, short_reply=command in SHUTDOWN_ANSWERS)):
            profiles[command] = samples
    return profiles


@lru_cache(maxsize=2)
def _load_legacy(path: Path, mtime: int, size: int) -> dict[str, np.ndarray]:
    if size > 8192:
        return {}
    try:
        samples = np.load(path, allow_pickle=False)
        if _valid_samples(samples):
            samples.setflags(write=False)
            return {"abre fortnite": samples}
    except (OSError, ValueError, EOFError, AttributeError):
        pass
    return {}


def load_profiles() -> dict[str, np.ndarray]:
    try:
        info = PROFILE_PATH.stat()
    except FileNotFoundError:
        try:
            info = LEGACY_PATH.stat()
            return dict(_load_legacy(LEGACY_PATH, info.st_mtime_ns, info.st_size))
        except OSError:
            return {}
    except OSError:
        return {}
    return dict(_load_profiles(PROFILE_PATH, info.st_mtime_ns, info.st_size))


def _write_profiles(profiles: dict[str, np.ndarray]) -> None:
    data = {command: base64.b64encode(samples.tobytes()).decode("ascii")
            for command, samples in profiles.items()}
    payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
    PROFILE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=PROFILE_PATH.parent, delete=False) as stream:
        temporary = Path(stream.name)
    try:
        temporary.write_bytes(payload)
        temporary.replace(PROFILE_PATH)
    finally:
        temporary.unlink(missing_ok=True)
    _load_profiles.cache_clear()


def save_sample(command: str, signature: tuple[np.ndarray, int]) -> int:
    bands, duration_ms = signature
    sample = np.array([(duration_ms, bands)], dtype=SAMPLE_DTYPE)
    with _write_lock:
        profiles = load_profiles()
        previous = profiles.get(command, np.empty(0, dtype=SAMPLE_DTYPE))
        samples = np.concatenate((previous, sample))
        profiles[command] = samples
        _write_profiles(profiles)
    return len(samples)


def clear_samples(command: str) -> None:
    with _write_lock:
        profiles = load_profiles()
        if profiles.pop(command, None) is not None:
            _write_profiles(profiles)


def delete_sample(command: str, index: int) -> None:
    with _write_lock:
        profiles = load_profiles()
        samples = profiles.get(command, ())
        if not 0 <= index < len(samples):
            raise ValueError("Esa muestra ya no existe.")
        if len(samples) == 1:
            profiles.pop(command)
        else:
            profiles[command] = np.delete(samples, index)
        _write_profiles(profiles)


def acoustic_distance(bands: np.ndarray, template: np.ndarray) -> float:
    """Alinea la frase completa con DTW, limitando la deformación temporal."""
    candidate = bands.astype(np.float32)
    reference = template.astype(np.float32)
    distances = 1.0 - np.clip(candidate @ reference.T / 127**2, -1.0, 1.0)
    frames = len(candidate)
    costs = np.full((frames + 1, frames + 1), np.inf)
    costs[0, 0] = 0
    for row in range(1, frames + 1):
        for column in range(max(1, row - 4), min(frames, row + 4) + 1):
            costs[row, column] = distances[row - 1, column - 1] + min(
                costs[row - 1, column - 1],
                costs[row - 1, column] + 0.06,
                costs[row, column - 1] + 0.06,
            )
    return float(costs[frames, frames] / frames)


def _compatible_distances(signature, samples):
    bands, duration_ms = signature
    for sample in samples:
        duration_ratio = duration_ms / int(sample["duration_ms"])
        if MIN_DURATION_RATIO <= duration_ratio <= MAX_DURATION_RATIO:
            yield acoustic_distance(bands, sample["bands"])


def _match_details(signature, samples):
    votes = compatible = 0
    best = float("inf")
    for distance in _compatible_distances(signature, samples):
        compatible += 1
        best = min(best, distance)
        if distance <= MAX_DISTANCE:
            votes += 1
            if votes == 2:
                break
    return votes, compatible, best


def matches_signature(signature: tuple[np.ndarray, int], samples: np.ndarray) -> bool:
    return len(samples) >= REQUIRED_SAMPLES and _match_details(signature, samples)[0] == 2


def matching_commands(signature: tuple[np.ndarray, int], profiles: dict[str, np.ndarray],
                      *, rejected=None) -> tuple[str, ...]:
    matches = []
    for command, samples in profiles.items():
        if len(samples) < REQUIRED_SAMPLES:
            continue
        votes, compatible, distance = _match_details(signature, samples)
        if votes == 2:
            matches.append(command)
        elif rejected is not None:
            rejected[command] = (votes, compatible, distance)
    return tuple(matches)


def discord_music_prefix(audio: bytes, rate: int) -> bytes | None:
    if len(audio) % 2 or len(audio) < rate * 2:
        return None
    profiles = recognition_profiles()
    samples = profiles.get(DISCORD_MUSIC_PROMPT)
    if samples is None or len(samples) < REQUIRED_SAMPLES:
        return None
    signal = np.frombuffer(audio, dtype="<i2")
    block = rate // 100
    if not block:
        return None
    levels = np.std(signal[:len(signal) // block * block].reshape(-1, block), axis=1)
    voiced = np.flatnonzero(levels >= max(35, float(levels.max()) * 0.10)) if len(levels) else []
    if len(voiced) < 2:
        return None
    start = max(0, int(voiced[0]) - 3)
    minimum = int(np.percentile(samples["duration_ms"], 20) * MIN_DURATION_RATIO / 10)
    maximum = int(np.percentile(samples["duration_ms"], 90) * MAX_DURATION_RATIO / 10)
    for end in range(start + maximum, start + minimum - 1, -10):
        if end + 30 >= len(levels):
            continue
        signature = command_signature(audio[start * block * 2:end * block * 2], rate)
        if signature is not None and matches_signature(signature, samples):
            if resolve_matches(signature, profiles, matching_commands(signature, profiles)) == DISCORD_MUSIC_PROMPT:
                return audio[end * block * 2:]
    return None


def best_distance(signature: tuple[np.ndarray, int], samples) -> float:
    """Distancia mínima entre la frase y las muestras de duración compatible."""
    return min(_compatible_distances(signature, samples), default=float("inf"))


def clear_winner(signature: tuple[np.ndarray, int], profiles: dict[str, np.ndarray],
                 matches: tuple[str, ...]) -> tuple[str | None, list[tuple[str, float]]]:
    """Gana la orden claramente más cercana; si el empate es real, no hay orden."""
    scores = sorted((best_distance(signature, profiles[command]), command) for command in matches)
    if len(scores) < 2 or not np.isfinite(scores[0][0]):
        return None, []
    margin = scores[1][0] - scores[0][0]
    return (scores[0][1] if margin >= COMMAND_MARGIN else None), scores


def resolve_matches(signature: tuple[np.ndarray, int], profiles: dict[str, np.ndarray],
                    matches: tuple[str, ...]) -> str | None:
    """Orden final para las coincidencias acústicas de una frase.

    Solo la salida de audio desempata por cercanía: son acciones equivalentes y
    reversibles. Apagar la PC o silenciar el micro exigen un patrón sin dudas.
    """
    command = command_from_matches(matches)
    if command is not None or not set(matches) <= set(AUDIO_OUTPUT_COMMANDS) or len(matches) < 2:
        return command
    return clear_winner(signature, profiles, matches)[0]


def command_from_matches(matches: tuple[str, ...]) -> str | None:
    if len(matches) == 1:
        return matches[0]
    if matches and DISCORD_STOP_SHARE_PHRASES.issuperset(matches):
        return STOP_DISCORD_SHARE
    return None


def recognition_profiles(*, shutdown=False) -> dict[str, np.ndarray]:
    return {command: samples for command, samples in load_profiles().items()
            if (command in SHUTDOWN_ANSWERS) == shutdown}


def shutdown_answers_trained(profiles=None) -> bool:
    if profiles is None:
        profiles = recognition_profiles(shutdown=True)
    return all(len(profiles.get(answer, ())) >= REQUIRED_SAMPLES for answer in SHUTDOWN_ANSWERS)


def recognize_shutdown_answer(audio: bytes, rate: int) -> str | None:
    profiles = recognition_profiles(shutdown=True)
    if not shutdown_answers_trained(profiles):
        return None
    signature = command_signature(audio, rate, short_reply=True)
    return command_from_matches(matching_commands(signature, profiles)) if signature is not None else None


def _closing_tail_signature(audio, rate, samples):
    """Busca una pausa previa a una última palabra de duración compatible con «cerrar»."""
    if rate < 12000 or len(audio) % 2 or len(samples) < REQUIRED_SAMPLES:
        return None
    block = rate // 100
    signal = np.frombuffer(audio, dtype="<i2")
    complete = (len(signal) // block) * block
    if not complete:
        return None
    levels = np.std(signal[:complete].reshape(-1, block), axis=1, dtype=np.float32)
    voiced = np.flatnonzero(levels >= max(35, float(levels.max()) * 0.10))
    if len(voiced) < 2:
        return None
    remaining_ms = (voiced[-1] - voiced[1:] + 1) * 10
    durations = samples["duration_ms"]
    starts = voiced[1:][
        (np.diff(voiced) >= 11)
        & (remaining_ms >= durations.min() * MIN_DURATION_RATIO)
        & (remaining_ms <= durations.max() * MAX_DURATION_RATIO)
    ]
    if not len(starts):
        return None
    # Un pequeño margen silencioso conserva el inicio de la sílaba.
    return command_signature(audio[max(0, int(starts[-1]) - 3) * block * 2:], rate)


def recognize_command(audio: bytes, rate: int, *, on_rejection=None, allow_close_tail=False, choices=None) -> str | None:
    profiles = recognition_profiles()
    if choices is not None:
        profiles = {command: profiles[command] for command in choices if command in profiles}
    if not any(len(samples) >= REQUIRED_SAMPLES for samples in profiles.values()):
        if on_rejection is not None:
            on_rejection("ninguna orden tiene suficientes muestras")
        return None
    signature = command_signature(audio, rate)
    rejected = {} if on_rejection is not None else None
    matches = matching_commands(signature, profiles, rejected=rejected) if signature is not None else ()
    if allow_close_tail and not matches and CLOSE_POPUP in profiles:
        tail = _closing_tail_signature(audio, rate, profiles[CLOSE_POPUP])
        if tail is not None and matching_commands(tail, profiles) == (CLOSE_POPUP,):
            return CLOSE_POPUP
    if signature is None:
        if on_rejection is not None:
            on_rejection("no pude extraer una frase válida del audio")
        return None
    command = resolve_matches(signature, profiles, matches)
    if command is None and on_rejection is not None:
        if matches:
            _, scores = clear_winner(signature, profiles, matches)
            names = ", ".join(f"{name} ({score:.3f})" for score, name in scores[:4])
            extra = f" y {len(scores) - 4} más" if len(scores) > 4 else ""
            on_rejection(f"coincidencia ambigua entre {names}{extra}")
        else:
            closest = sorted((name for name in rejected if rejected[name][1]),
                             key=lambda name: (-rejected[name][0], rejected[name][2]))[:3]
            if DISCORD_MUSIC_PROMPT in rejected and DISCORD_MUSIC_PROMPT not in closest:
                closest.append(DISCORD_MUSIC_PROMPT)
            details = []
            for name in closest:
                votes, compatible, distance = rejected[name]
                score = f", distancia mínima {distance:.3f}" if compatible else ""
                details.append(f"«{name}» ({votes}/2 coincidencias, duración compatible con "
                               f"{compatible}/{len(profiles[name])} muestras{score})")
            suffix = f" · límite {MAX_DISTANCE:.3f} · " + "; ".join(details) if details else ""
            on_rejection(f"ninguna orden obtuvo dos coincidencias (frase de {signature[1]} ms){suffix}")
    return command
