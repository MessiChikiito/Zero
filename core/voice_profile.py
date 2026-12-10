"""Compact local templates for the user's wake phrase."""

from __future__ import annotations

import os
import tempfile
import threading
import time
from pathlib import Path
from typing import NamedTuple

import numpy as np


_profile_lock = threading.Lock()
PROFILE_PATH = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Zero" / "wake-profile-v1.npy"
WAKE_PROFILE_LABELS = {None: "Perfil anterior", "wake_low": "Voz baja", "wake_high": "Voz alta"}
_WAKE_PROFILE_FILES = {"wake_low": "wake-profile-low-v1.npy", "wake_high": "wake-profile-high-v1.npy"}
WAKE_RECOMMENDED_SAMPLES = 6
SHAPE = (32, 20)
WAKE_MIN_SIMILARITY = 0.88
PNP_WAKE_MIN_SIMILARITY = 0.70
WAKE_MIN_TEMPORAL_SIMILARITY = 0.20
_WAKE_ALIGNMENT_CANDIDATES = 12
_WAKE_ALIGNMENT_MARGIN = 0.015
_ACOUSTIC_MODES = {"acoustic_record", "acoustic_test", "wake_acoustic", "wake_record"}


class WakeComparison(NamedTuple):
    fixed: float
    aligned: float
    threshold: float = WAKE_MIN_SIMILARITY
    temporal: float = 0.0
    profile: str | None = None

    @property
    def accepted(self) -> bool:
        if self.fixed >= self.threshold:
            return self.temporal >= WAKE_MIN_TEMPORAL_SIMILARITY
        return self.fixed >= self.threshold - _WAKE_ALIGNMENT_MARGIN and self.aligned_accepted

    @property
    def aligned_accepted(self) -> bool:
        return self.aligned >= self.threshold


def wake_threshold(*, usb_pnp=False):
    return PNP_WAKE_MIN_SIMILARITY if usb_pnp else WAKE_MIN_SIMILARITY


def wake_profile_path(profile):
    return PROFILE_PATH if profile is None else PROFILE_PATH.with_name(_WAKE_PROFILE_FILES[profile])


def minimum_wake_samples(profile):
    return 2 if profile is None else WAKE_RECOMMENDED_SAMPLES


class WakeDiagnostic:
    """Una prueba temporal del detector en vivo que conserva solo métricas."""

    def __init__(self):
        self.lock = threading.Lock()
        self.deadline = 0.0
        self.result = None
        self.peak = 0
        self.candidate = False
        self.blocks = 0
        self.overflow = False
        self.last_transcript = None
        self.mode = "wake"
        self.target = None
        self.started = 0.0
        self.threshold = WAKE_MIN_SIMILARITY

    def start(self, mode="wake", target=None, *, threshold=WAKE_MIN_SIMILARITY):
        with self.lock:
            self.started = time.monotonic()
            self.deadline = self.started + 6.0
            self.mode = mode
            self.target = target
            self.threshold = threshold
            self.result = None
            self.peak = 0
            self.candidate = False
            self.blocks = 0
            self.overflow = False
            self.last_transcript = None

    def active(self) -> bool:
        with self.lock:
            return self.deadline > time.monotonic()

    def acoustic_active(self) -> bool:
        with self.lock:
            return self.deadline > time.monotonic() and self.mode in _ACOUSTIC_MODES

    def acoustic_clip(self, audio: bytes, rate: int, *, verify_wake=None, confirm_music_or_ai=None) -> None:
        from core import voice_acoustic
        from core.voice_intent import MUSIC_OR_AI, SHUTDOWN_ANSWERS

        with self.lock:
            if self.deadline <= time.monotonic():
                return
            if self.mode in {"wake_acoustic", "wake_record"}:
                self.result = self._wake_sample(audio, rate, verify_wake)
                self.deadline = 0.0
                return
            if self.mode not in {"acoustic_record", "acoustic_test"}:
                return
            target = self.target
            short_reply = target in SHUTDOWN_ANSWERS
            signature = voice_acoustic.command_signature(audio, rate, short_reply=short_reply)
            if signature is None:
                result = ("señal débil", "No capté una frase clara y corta. Repite el intento.")
            elif self.mode == "acoustic_record":
                try:
                    count = voice_acoustic.save_sample(target, signature)
                    result = ("detectada", f"Muestra guardada ({count}) para «{target}».")
                except OSError:
                    result = ("error", "No pude guardar la muestra en el perfil local.")
            else:
                profiles = voice_acoustic.recognition_profiles(shutdown=short_reply)
                matches = voice_acoustic.matching_commands(signature, profiles)
                command = voice_acoustic.resolve_matches(signature, profiles, matches)
                confirmed = (confirm_music_or_ai(audio, rate)
                             if confirm_music_or_ai and target in MUSIC_OR_AI else None)
                if confirmed:
                    result = ("detectada" if confirmed == target else "otra orden",
                              f"Moonshine distinguió «{confirmed}» al transcribir las palabras.")
                elif len(matches) > 1:
                    _, scores = voice_acoustic.clear_winner(signature, profiles, matches)
                    names = ", ".join(f"«{name}»" for _, name in scores[:3])
                    extra = f" y {len(scores) - 3} más" if len(scores) > 3 else ""
                    if command and target in matches:
                        result = ("detectada", f"Coincide con {names}{extra}. Ganó «{command}» por cercanía.")
                    elif command:
                        result = ("otra orden", f"Coincide con {names}{extra}. Ganó «{command}» por cercanía.")
                    else:
                        result = ("ambigua", f"Coincide con {names}{extra}. El empate impide elegir una orden.")
                elif matches == (target,):
                    result = ("detectada", f"El patrón coincide con «{target}».")
                elif matches:
                    result = ("otra orden", f"El audio coincide con «{matches[0]}».")
                else:
                    result = ("no reconocida", "El audio no coincide con ningún patrón entrenado.")
            self.result = result
            self.deadline = 0.0

    def _wake_sample(self, audio, rate, verify_wake):
        profile = self.target
        label = WAKE_PROFILE_LABELS[profile]
        candidate = voice_signature(audio, rate)
        if candidate is None:
            message = f"No pude extraer una frase clara. Nivel máximo: {self.peak}."
            if self.mode == "wake_acoustic":
                message += " No se llamó a Moonshine."
            return "sin frase", message
        if self.mode == "wake_record":
            try:
                count = save_sample(candidate, wake_profile_path(profile))
            except OSError:
                return "error", "No pude guardar la muestra de activación."
            return "detectada", f"Muestra {count} guardada en {label}."
        comparison = compare_wake_signature(candidate, load_profile(wake_profile_path(profile)),
                                            threshold=self.threshold, profile=profile)
        if comparison is None:
            return "pocas muestras", (
                f"{label} necesita {minimum_wake_samples(profile)} muestras de «Oye Zero». No se llamó a Moonshine."
            )
        details = (f"{label}. Segunda mejor coincidencia: {comparison.fixed:.3f} · mínimo {comparison.threshold:.2f}. "
                   f"Secuencia: {comparison.temporal:.3f} · mínimo {WAKE_MIN_TEMPORAL_SIMILARITY:.2f}. "
                   f"Nivel: {self.peak}.")
        if not comparison.accepted:
            return "no reconocida", f"No se llamó a Moonshine. {details}"
        if verify_wake is not None:
            accepted, report = verify_wake(audio, rate, comparison)
            if not accepted:
                return "no reconocida", f"{report}\n{details}"
            return "detectada", f"Patrón y transcripción confirmados. {details}"
        return "detectada", details

    def observe(self, audio: bytes, overflow: bool):
        with self.lock:
            if self.deadline <= time.monotonic():
                return
            signal = np.frombuffer(audio, dtype="<i2").astype(np.float32)
            if signal.size:
                signal -= signal.mean()
                self.peak = max(self.peak, round(float(np.sqrt(np.mean(signal ** 2)))))
                self.blocks += 1
            self.overflow |= overflow

    def heard(self, text: str):
        with self.lock:
            if self.deadline > time.monotonic() and self.mode == "wake":
                self.last_transcript = text

    def transcription_error(self, error_name: str):
        with self.lock:
            if self.deadline > time.monotonic():
                self.result = ("error", f"Moonshine no devolvió texto: error de transcripción ({error_name}).")
                self.deadline = 0.0

    def decision(self, confirmed: bool) -> bool:
        with self.lock:
            if self.deadline <= time.monotonic():
                return False
            self.candidate = True
            if confirmed:
                self.result = ("detectada", f"Frase de activación detectada. Nivel máximo: {self.peak}.")
                self.deadline = 0.0
            return True

    def command(self, text, command):
        with self.lock:
            if self.deadline <= time.monotonic() or self.mode != "command":
                return False
            elapsed = time.monotonic() - self.started
            if command:
                self.result = ("detectada", f"Reconocí «{text}» como «{command}» en {elapsed:.1f} s.")
            else:
                self.result = ("no reconocida", f"Escuché «{text}», pero no reconocí la orden.")
            self.deadline = 0.0
            return True

    def poll(self):
        with self.lock:
            if self.deadline > time.monotonic():
                return None
            if self.result is not None:
                return self.result
            if self.last_transcript is not None:
                from core.moonshine_asr import wake_transcription_detail

                code = "segundo filtro"
                reason = "Frase no confirmada" if self.last_transcript.strip() else "Sin transcripción"
                message = f"{reason}. {wake_transcription_detail(self.last_transcript)}."
            elif self.blocks == 0:
                code, message = "sin captura", "El detector no recibió bloques del micrófono."
            elif self.overflow:
                code, message = "audio perdido", "El micrófono perdió parte del audio durante la prueba."
            elif self.peak < 35:
                code, message = "señal débil", "La señal llegó muy baja. Prueba más cerca del micrófono."
            elif self.mode in _ACOUSTIC_MODES:
                code, message = "sin frase", "No capté una frase completa. Repite el intento."
            elif self.candidate:
                code, message = "segundo filtro", "Llegó una frase parecida, pero el perfil de voz no la confirmó."
            else:
                code, message = "frase no detectada", "Llegó señal, pero Zero no reconoció la frase de activación."
            detail = ""
            if self.mode in {"wake", "wake_acoustic"} and self.last_transcript is None:
                detail = " No se llamó a Moonshine."
            self.result = (code, f"{message}{detail} Nivel máximo: {self.peak}.")
            return self.result


WAKE_DIAGNOSTIC = WakeDiagnostic()


def input_device(audio, *, usb_pnp=False):
    if usb_pnp:
        matches = [(index, info) for index, info in enumerate(audio.query_devices())
                   if info.get("max_input_channels", 0)
                   and "usb pnp audio device" in info["name"].casefold()
                   and "wasapi" in audio.query_hostapis(info["hostapi"])["name"].casefold()]
        if len(matches) != 1:
            raise RuntimeError("No encontré una única entrada USB PnP Audio Device.")
        return matches[0]
    wanted = os.getenv("ZERO_MIC", "").strip().casefold()
    if wanted:
        for index, info in enumerate(audio.query_devices()):
            if info.get("max_input_channels", 0) and wanted in info["name"].casefold():
                return index, info
    return None, audio.query_devices(kind="input")


class WakeAudioGain:
    """Levanta bloques suaves sin subir el silencio ni comprimir los fuertes."""

    def __init__(self):
        self.gain = 1.0

    def apply(self, audio: bytes) -> bytes:
        signal = np.frombuffer(audio, dtype="<i2").astype(np.float32)
        if not len(signal):
            return audio
        centered = signal - signal.mean()
        rms = float(np.sqrt(np.mean(centered ** 2)))
        if rms < 18:
            self.gain = 1.0
            return audio
        peak = float(np.max(np.abs(signal)))
        target = float(np.clip(420 / rms, 1.0, 4.0))
        target = min(target, max(1.0, 32767 / max(1.0, peak)))
        initial = min(self.gain, target)
        self.gain = target
        if initial == target == 1.0:
            return audio
        ramp_samples = max(1, len(signal) // 5)
        signal[:ramp_samples] *= np.linspace(initial, target, ramp_samples, dtype=np.float32)
        signal[ramp_samples:] *= target
        return np.rint(signal).clip(-32768, 32767).astype("<i2").tobytes()


def voice_signature(audio: bytes, rate: int) -> np.ndarray | None:
    signal = np.frombuffer(audio, dtype="<i2").astype(np.float32)
    hop = rate // 100
    size = (rate * 25) // 1000
    if len(signal) < size:
        return None
    frames = np.lib.stride_tricks.sliding_window_view(signal, size)[::hop]
    energy = np.sqrt(np.mean(frames ** 2, axis=1))
    peak = float(np.max(energy))
    background = float(np.percentile(energy, 20))
    if peak < max(35, background * 2.5):
        return None
    voiced = np.flatnonzero(energy >= max(24, peak * 0.10, background * 1.6))
    if voiced.size < 12 or not 22 <= voiced[-1] - voiced[0] <= 260:
        return None

    start, end = voiced[0], voiced[-1]
    indexes = np.rint(np.linspace(start, end, SHAPE[0])).astype(int)
    windowed = frames[indexes] * np.hanning(size)
    fft_size = 1 << (rate // 12).bit_length()
    spectra = np.abs(np.fft.rfft(windowed, n=fft_size)) ** 2
    frequencies = np.fft.rfftfreq(fft_size, 1 / rate)
    edges = np.geomspace(100, 4200, SHAPE[1] + 1)
    bands = np.stack([
        np.mean(spectra[:, (frequencies >= low) & (frequencies < high)], axis=1)
        for low, high in zip(edges, edges[1:])
    ], axis=1)
    bands = np.log1p(bands)
    bands -= bands.mean(axis=1, keepdims=True)
    bands /= np.maximum(np.linalg.norm(bands, axis=1, keepdims=True), 1e-6)
    return np.rint(bands * 127).astype(np.int8)


def load_profile(path: Path | None = None) -> np.ndarray:
    try:
        data = np.load(PROFILE_PATH if path is None else path, allow_pickle=False)
        if data.dtype == np.int8 and data.ndim == 3 and data.shape[1:] == SHAPE:
            return data
    except (OSError, ValueError, EOFError):
        pass
    return np.empty((0, *SHAPE), dtype=np.int8)


def _write_profile(samples: np.ndarray, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # La lectura desde el detector debe ver el perfil anterior o el nuevo completo.
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".npy", delete=False) as stream:
        temporary = Path(stream.name)
    try:
        np.save(temporary, samples, allow_pickle=False)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def save_sample(signature: np.ndarray, path: Path = PROFILE_PATH) -> int:
    with _profile_lock:
        samples = np.concatenate((load_profile(path), signature[None]))
        _write_profile(samples, path)
    return len(samples)


def delete_sample(index: int, path: Path = PROFILE_PATH) -> None:
    with _profile_lock:
        samples = load_profile(path)
        if not 0 <= index < len(samples):
            raise ValueError("Esa muestra ya no existe.")
        _write_profile(np.delete(samples, index, axis=0), path)


def clear_wake_samples(path: Path = PROFILE_PATH) -> None:
    with _profile_lock:
        _write_profile(np.empty((0, *SHAPE), dtype=np.int8), path)


def _wake_scores(candidate: np.ndarray, samples: np.ndarray) -> np.ndarray:
    # Compara la evolución espectral de la frase, incluyendo el timbre.
    return np.mean(np.sum(samples.astype(np.float32) * candidate, axis=2), axis=1) / 127 ** 2


def _temporal_vectors(signatures: np.ndarray) -> np.ndarray:
    # Promedia cinco tramos para amortiguar el ruido y resta el timbre medio de cada banda.
    smooth = np.lib.stride_tricks.sliding_window_view(signatures, 5, axis=-2).mean(axis=-1, dtype=np.float32)
    motion = smooth - smooth.mean(axis=-2, keepdims=True)
    flat = motion.reshape(*motion.shape[:-2], -1)
    return flat / np.maximum(np.linalg.norm(flat, axis=-1, keepdims=True), 1e-6)


def _second_temporal_score(candidate, samples, fixed_scores, threshold):
    eligible = samples[fixed_scores >= threshold]
    if len(eligible) < 2:
        return 0.0
    scores = _temporal_vectors(eligible) @ _temporal_vectors(candidate)
    return float(np.partition(scores, -2)[-2])


def matches_profile(audio: bytes, rate: int, *, threshold=WAKE_MIN_SIMILARITY) -> bool:
    comparison = compare_wake_audio(audio, rate, threshold=threshold, trace_alignment=False)
    return comparison is not None and comparison.accepted


def compare_wake_signature(candidate: np.ndarray, samples: np.ndarray | None = None, *,
                           threshold=WAKE_MIN_SIMILARITY, profile=None, trace_alignment=True) -> WakeComparison | None:
    if samples is not None:
        return _compare_profile(candidate, samples, threshold, profile, trace_alignment)
    results = (
        _compare_profile(candidate, load_profile(wake_profile_path(key)), threshold, key, trace_alignment)
        for key in WAKE_PROFILE_LABELS
    )
    return max((result for result in results if result is not None), key=_wake_rank, default=None)


def _wake_rank(result):
    direct = result.accepted and result.fixed >= result.threshold
    score = result.aligned if result.accepted and not direct else result.fixed
    return result.accepted, direct, score, result.temporal


def _compare_profile(candidate, samples, threshold, profile, trace_alignment):
    if len(samples) < minimum_wake_samples(profile):
        return None
    fixed = _wake_scores(candidate, samples)
    second = float(np.partition(fixed, -2)[-2])
    temporal = _second_temporal_score(candidate, samples, fixed, threshold)
    aligned = 0.0
    if trace_alignment or threshold - _WAKE_ALIGNMENT_MARGIN <= second < threshold:
        from core.voice_acoustic import acoustic_distance

        size = min(len(samples), _WAKE_ALIGNMENT_CANDIDATES)
        closest = np.argpartition(fixed, -size)[-size:]
        aligned = sorted(1 - acoustic_distance(candidate, samples[index]) for index in closest)[-2]
    return WakeComparison(second, aligned, threshold, temporal, profile)


def compare_wake_audio(audio: bytes, rate: int, *, threshold=WAKE_MIN_SIMILARITY,
                       trace_alignment=True) -> WakeComparison | None:
    candidate = voice_signature(audio, rate)
    if candidate is None:
        return None
    return compare_wake_signature(candidate, threshold=threshold, trace_alignment=trace_alignment)
