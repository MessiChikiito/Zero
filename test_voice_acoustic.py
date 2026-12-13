import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from core import voice_acoustic, voice_profile, wake_word


class AcousticVoiceTests(unittest.TestCase):
    rate = 16000

    def phrase(self, durations=(0.22, 0.24, 0.22, 0.24), volume=1, prefix=False, reverse=False):
        syllables = [(240, 760, 2100), (330, 1550, 2700), (210, 520, 900), (480, 1800, 3100)]
        if reverse:
            syllables.reverse()
        if prefix:
            syllables = [(670, 1200, 1800)] * 2 + syllables
            durations = (0.32, 0.32, *durations)
        parts = [np.zeros(self.rate // 4)]
        for duration, frequencies in zip(durations, syllables):
            elapsed = np.arange(round(duration * self.rate)) / self.rate
            envelope = np.sin(np.pi * elapsed / duration) ** 2
            voiced = sum(np.sin(2 * np.pi * f * elapsed) for f in frequencies)
            parts.append(voiced * envelope * 1500 * volume)
        parts.append(parts[0])
        return np.concatenate(parts).astype("<i2").tobytes()

    def test_local_profile_matches_timing_variants_and_rejects_a_longer_phrase(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.multiple(voice_acoustic,
                                PROFILE_PATH=Path(folder) / "commands.json",
                                LEGACY_PATH=Path(folder) / "legacy.npy"):
                command = "abre discord"
                signature = voice_acoustic.command_signature(self.phrase(), self.rate)
                for _ in range(voice_acoustic.REQUIRED_SAMPLES - 1):
                    voice_acoustic.save_sample(command, signature)
                self.assertIsNone(voice_acoustic.recognize_command(self.phrase(), self.rate))
                voice_acoustic.save_sample(command, signature)
                self.assertEqual(voice_acoustic.recognize_command(
                    self.phrase(durations=(0.27, 0.20, 0.26, 0.21), volume=0.50), self.rate,
                ), command)
                self.assertIsNone(voice_acoustic.recognize_command(self.phrase(prefix=True), self.rate))
                self.assertIsNone(voice_acoustic.recognize_command(bytes(self.rate * 2), self.rate))
                voice_acoustic.clear_samples(command)
                self.assertIsNone(voice_acoustic.recognize_command(self.phrase(), self.rate))

    def test_keeps_more_than_thirty_samples_per_command(self):
        with tempfile.TemporaryDirectory() as folder, patch.multiple(
            voice_acoustic, PROFILE_PATH=Path(folder) / "commands.json", LEGACY_PATH=Path(folder) / "legacy.npy",
        ):
            command = "abre discord"
            for index in range(33):
                bands = np.full(voice_acoustic.SHAPE, index, dtype=np.int8)
                self.assertEqual(voice_acoustic.save_sample(command, (bands, 900)), index + 1)
            profiles = voice_acoustic.load_profiles()
            np.testing.assert_array_equal(profiles[command]["bands"][:, 0, 0], np.arange(33))

    def test_rejection_logs_partial_matches_and_discord_duration_filter(self):
        from core.voice_intent import DISCORD_MUSIC_PROMPT

        profiles = {name: np.zeros(3, dtype=voice_acoustic.SAMPLE_DTYPE)
                    for name in (DISCORD_MUSIC_PROMPT, "configuracion")}
        profiles[DISCORD_MUSIC_PROMPT]["duration_ms"] = 900
        profiles["configuracion"]["duration_ms"] = 1400
        signature = (profiles["configuracion"][0]["bands"], 1400)
        log = Mock()
        with (
            patch.object(voice_acoustic, "recognition_profiles", return_value=profiles),
            patch.object(voice_acoustic, "command_signature", return_value=signature),
            patch.object(voice_acoustic, "acoustic_distance", side_effect=[0.4, 0.5, 0.6]) as distance,
        ):
            self.assertIsNone(voice_acoustic.recognize_command(b"", self.rate, on_rejection=log))
        self.assertEqual(distance.call_count, 3)
        message = log.call_args.args[0]
        self.assertIn("«configuracion» (1/2 coincidencias, duración compatible con 3/3 muestras", message)
        self.assertIn(f"«{DISCORD_MUSIC_PROMPT}» (0/2 coincidencias, duración compatible con 0/3 muestras)", message)

    def test_multiple_targets_and_ambiguous_audio(self):
        with tempfile.TemporaryDirectory() as folder, patch.multiple(
            voice_acoustic, PROFILE_PATH=Path(folder) / "commands.json", LEGACY_PATH=Path(folder) / "legacy.npy",
        ):
            first = self.phrase()
            second = self.phrase(reverse=True)
            for _ in range(voice_acoustic.REQUIRED_SAMPLES):
                voice_acoustic.save_sample("abre discord", voice_acoustic.command_signature(first, self.rate))
                voice_acoustic.save_sample("abre steam", voice_acoustic.command_signature(second, self.rate))
            self.assertEqual(voice_acoustic.recognize_command(first, self.rate), "abre discord")
            self.assertEqual(voice_acoustic.recognize_command(second, self.rate), "abre steam")
            for _ in range(voice_acoustic.REQUIRED_SAMPLES):
                voice_acoustic.save_sample("abre calculadora", voice_acoustic.command_signature(first, self.rate))
            self.assertIsNone(voice_acoustic.recognize_command(first, self.rate))
            voice_acoustic.clear_samples("abre calculadora")
            self.assertEqual(voice_acoustic.recognize_command(first, self.rate), "abre discord")
            self.assertEqual(voice_acoustic.recognize_command(second, self.rate), "abre steam")

    def test_overlapping_stop_phrases_execute_only_their_shared_action(self):
        self.assertEqual(voice_acoustic.command_from_matches(
            ("corta pantalla", "deja de compartir pantalla"),
        ), "corta directo")
        self.assertIsNone(voice_acoustic.command_from_matches(
            ("corta pantalla", "deja de compartir pantalla", "compartir pantalla en discord"),
        ))
        self.assertIsNone(voice_acoustic.command_from_matches(("activa micro", "desactiva micro")))

    def test_audio_outputs_break_ties_by_distance_but_never_risky_orders(self):
        import numpy as np

        from core.voice_intent import AUDIO_OUTPUT_COMMANDS

        profiles = {command: np.zeros((3, *voice_acoustic.SHAPE), dtype=np.int8)
                    for command in AUDIO_OUTPUT_COMMANDS}
        signature = (np.zeros(voice_acoustic.SHAPE, dtype=np.int8), 1200)
        pair = ("audio a monitor", "audio a audifonos")

        def resolve(distances, matches=pair):
            with patch.object(voice_acoustic, "best_distance",
                              side_effect=lambda _signature, samples: distances[id(samples)]):
                return voice_acoustic.resolve_matches(signature, profiles, matches)

        self.assertEqual(resolve({id(profiles["audio a monitor"]): 0.402,
                                  id(profiles["audio a audifonos"]): 0.360}), "audio a audifonos")
        self.assertIsNone(resolve({id(profiles["audio a monitor"]): 0.400,
                                   id(profiles["audio a audifonos"]): 0.402}))
        # «sí»/«no» y el micro nunca se desempatan por cercanía.
        with patch.object(voice_acoustic, "best_distance", return_value=0.1):
            self.assertIsNone(voice_acoustic.resolve_matches(signature, profiles, ("si", "no")))

    def test_close_can_be_recovered_after_a_pause_in_a_longer_clip(self):
        close = self.phrase(durations=(0.10, 0.10, 0.11, 0.10))
        padding = (self.rate // 4) * 2
        prefix = self.phrase(reverse=True)[:-padding]
        joined = prefix + bytes(2 * round(self.rate * 0.14)) + close[padding:]
        continuous = prefix + close[padding:]
        with tempfile.TemporaryDirectory() as folder, patch.multiple(
            voice_acoustic, PROFILE_PATH=Path(folder) / "commands.json", LEGACY_PATH=Path(folder) / "legacy.npy",
        ):
            for _ in range(voice_acoustic.REQUIRED_SAMPLES):
                voice_acoustic.save_sample("cerrar", voice_acoustic.command_signature(close, self.rate))
            self.assertIsNone(voice_acoustic.recognize_command(joined, self.rate))
            self.assertEqual(voice_acoustic.recognize_command(joined, self.rate, allow_close_tail=True), "cerrar")
            self.assertIsNone(voice_acoustic.recognize_command(continuous, self.rate, allow_close_tail=True))

    def test_shutdown_recognition_requires_both_answers_and_rejects_overlap(self):
        from core.voice_intent import SHUTDOWN_CANCEL, SHUTDOWN_CONFIRM

        yes, no = self.phrase(), self.phrase(reverse=True)
        with tempfile.TemporaryDirectory() as folder, patch.multiple(
            voice_acoustic, PROFILE_PATH=Path(folder) / "commands.json", LEGACY_PATH=Path(folder) / "legacy.npy",
        ):
            for _ in range(voice_acoustic.REQUIRED_SAMPLES):
                voice_acoustic.save_sample(SHUTDOWN_CONFIRM, voice_acoustic.command_signature(yes, self.rate))
            self.assertIsNone(voice_acoustic.recognize_shutdown_answer(yes, self.rate))

            for _ in range(voice_acoustic.REQUIRED_SAMPLES):
                voice_acoustic.save_sample(SHUTDOWN_CANCEL, voice_acoustic.command_signature(no, self.rate))
            self.assertEqual(voice_acoustic.recognize_shutdown_answer(yes, self.rate), SHUTDOWN_CONFIRM)
            self.assertIsNone(voice_acoustic.recognize_command(yes, self.rate))
            self.assertEqual(voice_acoustic.recognize_shutdown_answer(no, self.rate), SHUTDOWN_CANCEL)
            for _ in range(voice_acoustic.REQUIRED_SAMPLES):
                voice_acoustic.save_sample(SHUTDOWN_CANCEL, voice_acoustic.command_signature(yes, self.rate))
            self.assertIsNone(voice_acoustic.recognize_shutdown_answer(yes, self.rate))

    def test_shutdown_samples_under_220_ms_survive_reload(self):
        from core.voice_intent import SHUTDOWN_CANCEL

        with tempfile.TemporaryDirectory() as folder, patch.multiple(
            voice_acoustic, PROFILE_PATH=Path(folder) / "commands.json", LEGACY_PATH=Path(folder) / "legacy.npy",
        ):
            bands = np.zeros(voice_acoustic.SHAPE, dtype=np.int8)
            for count, duration in enumerate((140, 190, 210), 1):
                self.assertEqual(voice_acoustic.save_sample(SHUTDOWN_CANCEL, (bands, duration)), count)
            self.assertEqual(voice_acoustic.load_profiles()[SHUTDOWN_CANCEL]["duration_ms"].tolist(), [140, 190, 210])

    def test_reads_previous_fortnite_profile_and_keeps_it_on_first_save(self):
        with tempfile.TemporaryDirectory() as folder, patch.multiple(
            voice_acoustic, PROFILE_PATH=Path(folder) / "commands.json", LEGACY_PATH=Path(folder) / "legacy.npy",
        ):
            bands, duration_ms = voice_acoustic.command_signature(self.phrase(), self.rate)
            np.save(voice_acoustic.LEGACY_PATH, np.array(
                [(duration_ms, bands)] * 3, dtype=voice_acoustic.SAMPLE_DTYPE,
            ))
            self.assertEqual(voice_acoustic.recognize_command(self.phrase(), self.rate), "abre fortnite")
            voice_acoustic.save_sample("abre steam", (bands, duration_ms))
            self.assertEqual(set(voice_acoustic.load_profiles()), {"abre fortnite", "abre steam"})
            voice_acoustic.clear_samples("abre fortnite")
            self.assertEqual(set(voice_acoustic.load_profiles()), {"abre steam"})

    def test_record_and_test_use_audio_only(self):
        with tempfile.TemporaryDirectory() as folder:
            probe = voice_profile.WakeDiagnostic()
            with patch.multiple(voice_acoustic,
                                PROFILE_PATH=Path(folder) / "commands.json",
                                LEGACY_PATH=Path(folder) / "legacy.npy"):
                for _ in range(voice_acoustic.REQUIRED_SAMPLES):
                    probe.start("acoustic_record", "abre spotify")
                    probe.acoustic_clip(self.phrase(), self.rate)
                    self.assertEqual(probe.poll()[0], "detectada")
                probe.start("acoustic_test", "abre spotify")
                probe.acoustic_clip(self.phrase(prefix=True), self.rate)
                self.assertEqual(probe.poll()[0], "no reconocida")
                probe.start("acoustic_test", "abre spotify")
                probe.acoustic_clip(self.phrase(), self.rate)
                self.assertEqual(probe.poll()[0], "detectada")
                self.assertEqual(len(voice_acoustic.load_profiles()["abre spotify"]), voice_acoustic.REQUIRED_SAMPLES)

    def test_deleting_one_sample_keeps_other_samples_and_profiles(self):
        with tempfile.TemporaryDirectory() as folder, patch.multiple(
            voice_acoustic, PROFILE_PATH=Path(folder) / "commands.json", LEGACY_PATH=Path(folder) / "legacy.npy",
        ):
            for value in (1, 2, 3):
                bands = np.full(voice_acoustic.SHAPE, value, dtype=np.int8)
                voice_acoustic.save_sample("abre discord", (bands, 900))
            voice_acoustic.save_sample("abre steam", (bands, 900))
            voice_acoustic.delete_sample("abre discord", 1)
            profiles = voice_acoustic.load_profiles()
            self.assertEqual(profiles["abre discord"]["bands"][:, 0, 0].tolist(), [1, 3])
            self.assertEqual(len(profiles["abre steam"]), 1)
            with self.assertRaises(ValueError):
                voice_acoustic.delete_sample("abre discord", 2)
            voice_acoustic.delete_sample("abre steam", 0)
            self.assertNotIn("abre steam", voice_acoustic.load_profiles())

    def test_acoustic_only_transcribes_wake_but_not_commands(self):
        from contextlib import nullcontext
        from core.voice_intent import DISCORD_CALL

        class EndOfAudio(BaseException):
            pass

        session = threading.Event()
        audio = Mock()
        stream = Mock()
        stream.read.side_effect = [(bytes(1600), False)] * 5 + [EndOfAudio()]
        audio.RawInputStream.return_value = nullcontext(stream)
        wake, received, log = Mock(), Mock(), Mock()
        with (
            patch.dict("sys.modules", {"sounddevice": audio}),
            patch("core.voice_profile.input_device", return_value=(None, {
                "default_samplerate": self.rate, "name": "Micrófono de prueba",
            })),
            patch("core.voice_profile.compare_wake_audio",
                  return_value=voice_profile.WakeComparison(0.94, 0.96, temporal=0.8)),
            patch("core.moonshine_asr.load_transcriber") as load_transcriber,
            patch("core.moonshine_asr.SpeechChunks") as chunks,
            patch("core.moonshine_asr.transcribe", return_value="Hoy es cero.") as transcribe,
            patch.object(voice_acoustic, "recognize_command",
                         side_effect=[None, DISCORD_CALL, "abre steam", f"{DISCORD_CALL} en juegos"]),
            patch.object(wake_word, "read_settings", return_value={"trace": False, "acoustic_only": True}),
            self.assertRaises(EndOfAudio),
        ):
            chunks.return_value.feed.side_effect = [b"wake", b"noise", b"prompt", b"unrelated", b"reply"]
            wake_word.listen_for_wake_word(wake, received, log, session)
        wake.assert_called_once()
        self.assertEqual([item.args[0] for item in received.call_args_list],
                         [DISCORD_CALL, f"{DISCORD_CALL} en juegos"])
        load_transcriber.assert_called_once()
        self.assertEqual([call.args[1] for call in transcribe.call_args_list], [b"wake"])

    def test_followup_scopes_acoustic_matches_and_falls_back_to_transcription(self):
        from contextlib import nullcontext
        from core.voice_intent import DISCORD_CALL

        class EndOfAudio(BaseException):
            pass

        session = threading.Event()
        audio = Mock()
        stream = Mock()
        stream.read.side_effect = [(bytes(1600), False)] * 3 + [EndOfAudio()]
        audio.RawInputStream.return_value = nullcontext(stream)
        wake, received = Mock(), Mock()
        with (
            patch.dict("sys.modules", {"sounddevice": audio}),
            patch("core.voice_profile.input_device", return_value=(None, {
                "default_samplerate": self.rate, "name": "Micrófono de prueba",
            })),
            patch("core.voice_profile.compare_wake_audio",
                  return_value=voice_profile.WakeComparison(0.94, 0.96, temporal=0.8)),
            patch("core.moonshine_asr.load_transcriber"),
            patch("core.moonshine_asr.transcribe", side_effect=["Hoy es cero.", "juegos"]) as transcribe,
            patch.object(voice_acoustic, "recognize_command",
                         side_effect=[DISCORD_CALL, None]) as recognize,
            patch.object(wake_word, "read_settings", return_value={"trace": False, "acoustic_only": True}),
            self.assertRaises(EndOfAudio),
        ):
            with patch("core.moonshine_asr.SpeechChunks") as chunks:
                chunks.return_value.feed.side_effect = [b"wake", b"prompt", b"reply"]
                wake_word.listen_for_wake_word(wake, received, Mock(), session)
        self.assertEqual([item.args[0] for item in received.call_args_list],
                         [DISCORD_CALL, f"{DISCORD_CALL} en juegos"])
        self.assertEqual([call.args[1] for call in transcribe.call_args_list], [b"wake", b"reply"])
        self.assertEqual(recognize.call_args_list[1].kwargs["choices"],
                         (f"{DISCORD_CALL} en juegos", f"{DISCORD_CALL} en hablar", wake_word.CLOSE_POPUP))

    def test_hands_free_listens_without_the_wake_word(self):
        from contextlib import nullcontext

        class EndOfAudio(BaseException):
            pass

        session = threading.Event()
        audio = Mock()
        stream = Mock()
        stream.read.side_effect = [(bytes(1600), False)] * 3 + [EndOfAudio()]
        audio.RawInputStream.return_value = nullcontext(stream)
        wake, received = Mock(), Mock()
        with (
            patch.dict("sys.modules", {"sounddevice": audio}),
            patch("core.voice_profile.input_device", return_value=(None, {
                "default_samplerate": self.rate, "name": "Micrófono de prueba",
            })),
            patch("core.voice_profile.compare_wake_audio", return_value=None) as compare,
            patch.object(voice_acoustic, "recognize_command", return_value="abre opera"),
            patch.object(wake_word, "read_settings",
                         return_value={"trace": False, "acoustic_only": True}),
            self.assertRaises(EndOfAudio),
        ):
            with patch("core.moonshine_asr.SpeechChunks") as chunks:
                chunks.return_value.feed.side_effect = [b"clip", None, None]
                wake_word.listen_for_wake_word(wake, received, Mock(), session,
                                               continuous=lambda: True)
        wake.assert_not_called()
        self.assertEqual([call.args[0] for call in received.call_args_list], ["abre opera"])
        compare.assert_not_called()
        self.assertTrue(session.is_set())

    def test_without_hands_free_a_clip_needs_the_wake_word(self):
        from contextlib import nullcontext

        class EndOfAudio(BaseException):
            pass

        audio = Mock()
        stream = Mock()
        stream.read.side_effect = [(bytes(1600), False)] * 3 + [EndOfAudio()]
        audio.RawInputStream.return_value = nullcontext(stream)
        received = Mock()
        with (
            patch.dict("sys.modules", {"sounddevice": audio}),
            patch("core.voice_profile.input_device", return_value=(None, {
                "default_samplerate": self.rate, "name": "Micrófono de prueba",
            })),
            patch("core.voice_profile.compare_wake_audio", return_value=None),
            patch.object(voice_acoustic, "recognize_command", return_value="abre opera") as recognize,
            patch.object(wake_word, "read_settings",
                         return_value={"trace": False, "acoustic_only": True}),
            self.assertRaises(EndOfAudio),
        ):
            with patch("core.moonshine_asr.SpeechChunks") as chunks:
                chunks.return_value.feed.side_effect = [b"clip", None, None]
                wake_word.listen_for_wake_word(Mock(), received, Mock(),
                                               threading.Event(), continuous=lambda: False)
        recognize.assert_not_called()
        received.assert_not_called()

    def test_push_to_talk_matches_only_acoustic_profiles_on_release(self):
        from contextlib import nullcontext
        from core.voice_intent import DISCORD_CALL, PLAY_OPERA_MUSIC

        class EndOfAudio(BaseException):
            pass

        class PassthroughChunks:
            def __init__(self, *_args, **_kwargs):
                self.parts = []

            def feed(self, prepared, _rms):
                self.parts.append(prepared)
                return None

            def reset(self):
                self.parts.clear()

        audio = Mock()
        stream = Mock()
        # Bloques con voz: la última liberación debe distinguirse de un toque vacío.
        voiced = bytes(800) + (2000).to_bytes(2, "little", signed=True) * 400
        stream.read.side_effect = [(voiced, False)] * 13 + [EndOfAudio()]
        audio.RawInputStream.return_value = nullcontext(stream)
        wake, push, received = Mock(), Mock(), Mock()
        held = Mock(side_effect=[(1, state) for state in
                                 (True, True, False, False, True, True, False, True, True, False, True, True, False)])
        with (
            patch.dict("sys.modules", {"sounddevice": audio}),
            patch("core.moonshine_asr.SpeechChunks", PassthroughChunks),
            patch("core.voice_profile.input_device", return_value=(None, {
                "default_samplerate": self.rate, "name": "Micrófono de prueba",
            })),
            patch("core.voice_profile.compare_wake_audio") as compare_wake,
            patch("core.moonshine_asr.load_transcriber") as load,
            patch("core.moonshine_asr.transcribe") as transcribe,
            patch.object(wake_word, "read_settings", return_value={"trace": False, "acoustic_only": False}),
            patch.object(voice_acoustic, "recognize_command",
                         side_effect=[DISCORD_CALL, f"{DISCORD_CALL} en juegos", PLAY_OPERA_MUSIC, None]) as recognize,
            self.assertRaises(EndOfAudio),
        ):
            wake_word.listen_for_wake_word(
                wake, received, Mock(), threading.Event(), music_titles=True, ai_active=lambda: True,
                push_to_talk=held, on_push_to_talk=push,
            )
        wake.assert_not_called()
        compare_wake.assert_not_called()
        load.assert_not_called()
        transcribe.assert_not_called()
        self.assertEqual([call.args for call in push.call_args_list], [(False,), (True,), (False,), (False,)])
        self.assertEqual([call.args[0] for call in received.call_args_list],
                         [DISCORD_CALL, f"{DISCORD_CALL} en juegos", PLAY_OPERA_MUSIC, wake_word.PUSH_TO_TALK_MISSED])
        # Cada clip incluye el audio anterior a la tecla, los bloques mantenidos y el del soltar.
        self.assertEqual([len(call.args[0]) for call in recognize.call_args_list], [4800, 11200, 12800, 12800])

    def test_push_to_talk_keeps_a_command_released_between_polls(self):
        from contextlib import nullcontext

        class EndOfAudio(BaseException):
            pass

        audio, stream, received = Mock(), Mock(), Mock()
        audio.RawInputStream.return_value = nullcontext(stream)
        stream.read.side_effect = [(bytes(1600), False)] * 4 + [EndOfAudio()]
        # El toque dura un solo bloque; el anterior queda como audio previo.
        held = Mock(side_effect=[(1, False), (1, False), (1, True), (1, False)])
        with (
            patch.dict("sys.modules", {"sounddevice": audio}),
            patch("core.voice_profile.input_device", return_value=(None, {
                "default_samplerate": self.rate, "name": "Micrófono de prueba",
            })),
            patch("core.voice_profile.compare_wake_audio") as compare_wake,
            patch("core.moonshine_asr.load_transcriber"),
            patch("core.moonshine_asr.transcribe"),
            patch.object(wake_word, "read_settings", return_value={"trace": False, "acoustic_only": True}),
            patch.object(voice_acoustic, "recognize_command", return_value="abre steam") as recognize,
            self.assertRaises(EndOfAudio),
        ):
            wake_word.listen_for_wake_word(Mock(), received, Mock(), threading.Event(), push_to_talk=held)

        compare_wake.assert_not_called()
        recognize.assert_called_once()
        self.assertEqual(len(recognize.call_args.args[0]), 6400)
        self.assertEqual([call.args[0] for call in received.call_args_list], ["abre steam"])

    def test_push_to_talk_stays_silent_when_the_key_was_not_used_to_dictate(self):
        from contextlib import nullcontext

        class EndOfAudio(BaseException):
            pass

        audio, stream, received = Mock(), Mock(), Mock()
        audio.RawInputStream.return_value = nullcontext(stream)
        stream.read.side_effect = [(bytes(1600), False)] * 4 + [EndOfAudio()]
        held = Mock(side_effect=[(1, True), (1, True), (1, False), (1, False)])
        with (
            patch.dict("sys.modules", {"sounddevice": audio}),
            patch("core.voice_profile.input_device", return_value=(None, {
                "default_samplerate": self.rate, "name": "Micrófono de prueba",
            })),
            patch("core.voice_profile.compare_wake_audio"),
            patch("core.moonshine_asr.load_transcriber"),
            patch("core.moonshine_asr.transcribe"),
            patch.object(wake_word, "read_settings", return_value={"trace": False, "acoustic_only": True}),
            patch.object(voice_acoustic, "recognize_command", return_value=None),
            self.assertRaises(EndOfAudio),
        ):
            wake_word.listen_for_wake_word(Mock(), received, Mock(), threading.Event(), push_to_talk=held)

        # Suprimir usado para borrar texto no muestra «Orden sin reconocer».
        self.assertEqual([call.args[0] for call in received.call_args_list], [wake_word.PUSH_TO_TALK_EMPTY])

    def test_push_to_talk_ignores_room_noise_around_the_trained_phrase(self):
        from contextlib import nullcontext

        class EndOfAudio(BaseException):
            pass

        rng = np.random.default_rng(17)
        command = "abre steam"
        phrase = self.phrase()

        def room_noise():
            samples = rng.normal(0, 45, self.rate // 20)
            return np.rint(samples).clip(-32768, 32767).astype("<i2").tobytes()

        blocks = [phrase[start:start + 1600] for start in range(0, len(phrase) - 1599, 1600)]
        audio = Mock()
        stream = Mock()
        stream.read.side_effect = ([(block, False) for block in [room_noise()] * 12 + blocks + [room_noise()] * 24]
                                   + [(room_noise(), False), EndOfAudio()])
        audio.RawInputStream.return_value = nullcontext(stream)
        held = Mock(side_effect=[(1, True)] * (36 + len(blocks)) + [(1, False)])
        received = Mock()

        with tempfile.TemporaryDirectory() as folder:
            with patch.multiple(voice_acoustic,
                                PROFILE_PATH=Path(folder) / "commands.json",
                                LEGACY_PATH=Path(folder) / "legacy.npy"):
                signature = voice_acoustic.command_signature(phrase, self.rate)
                for _ in range(voice_acoustic.REQUIRED_SAMPLES):
                    voice_acoustic.save_sample(command, signature)
                with (
                    patch.dict("sys.modules", {"sounddevice": audio}),
                    patch("core.voice_profile.input_device", return_value=(None, {
                        "default_samplerate": self.rate, "name": "Micrófono de prueba",
                    })),
                    patch("core.voice_profile.compare_wake_audio") as compare_wake,
                    patch("core.moonshine_asr.load_transcriber"),
                    patch("core.moonshine_asr.transcribe"),
                    patch.object(wake_word, "read_settings", return_value={"trace": False, "acoustic_only": True}),
                    self.assertRaises(EndOfAudio),
                ):
                    wake_word.listen_for_wake_word(Mock(), received, Mock(), threading.Event(), push_to_talk=held)

        self.assertEqual([call.args[0] for call in received.call_args_list], [command])
        compare_wake.assert_not_called()

    def test_push_to_talk_starts_discord_dictation_with_an_acoustic_command(self):
        from contextlib import nullcontext
        from core.voice_intent import DISCORD_MUSIC_PROMPT, PLAY_DISCORD_TRACK

        class EndOfAudio(BaseException):
            pass

        for hold_for_title in (False, True):
            with self.subTest(hold_for_title=hold_for_title):
                audio, stream, received = Mock(), Mock(), Mock()
                audio.RawInputStream.return_value = nullcontext(stream)
                states = [True, True, False] + ([True, False] if hold_for_title else [False])
                stream.read.side_effect = [(bytes(1600), False)] * len(states) + [EndOfAudio()]
                held = Mock(side_effect=[(1, state) for state in states])
                heard = []

                def transcribe_title(recognizer, _clip, _rate, **_options):
                    heard.append((recognizer, received.call_args.args[0]))
                    return "I Will Survive de Gloria Gaynor"

                with (
                    patch.dict("os.environ", {"ZERO_DISCORD_TITLE_LANGUAGE": "en"}),
                    patch.dict("sys.modules", {"sounddevice": audio}),
                    patch("core.voice_profile.input_device", return_value=(None, {
                        "default_samplerate": self.rate, "name": "Micrófono de prueba",
                    })),
                    patch("core.voice_profile.compare_wake_audio") as compare_wake,
                    patch("core.moonshine_asr.load_transcriber", side_effect=lambda quality: quality),
                    patch("core.moonshine_asr.SpeechChunks") as chunks,
                    patch("core.moonshine_asr.transcribe", side_effect=transcribe_title),
                    patch.object(voice_acoustic, "recognize_command", return_value=DISCORD_MUSIC_PROMPT) as recognize,
                    patch.object(wake_word, "read_settings", return_value={"trace": False, "acoustic_only": True}),
                    self.assertRaises(EndOfAudio),
                ):
                    chunks.return_value.feed.return_value = b"title!"
                    wake_word.listen_for_wake_word(
                        Mock(), received, Mock(), threading.Event(), music_titles=True, push_to_talk=held,
                    )
                recognize.assert_called_once()
                compare_wake.assert_not_called()
                self.assertEqual(heard, [("medium_en", DISCORD_MUSIC_PROMPT)])
                self.assertEqual([call.args[0] for call in received.call_args_list], [
                    DISCORD_MUSIC_PROMPT, PLAY_DISCORD_TRACK + "I Will Survive de Gloria Gaynor",
                ])

    def test_named_music_can_be_dictated_in_acoustic_only_mode(self):
        from contextlib import nullcontext
        from core.voice_intent import (
            NEXT_OPERA_TRACK, PLAY_OPERA_TRACK, PREVIOUS_OPERA_TRACK, RESUME_OPERA_TRACK, SHOW_OPERA_TRACK,
        )

        class EndOfAudio(BaseException):
            pass

        audio, stream, received = Mock(), Mock(), Mock()
        audio.RawInputStream.return_value = nullcontext(stream)
        stream.read.side_effect = [(bytes(1600), False)] * 7 + [EndOfAudio()]
        tiny_transcripts = iter((
            "Oye cero", "Abre Discord", "Pon la canción Instant Crush de Daft Punk.",
            "Siguiente canción.", "Pon la canción anterior.", "Reproduce la música.", "Abre YouTube Music.",
        ))
        with (
            patch.dict("sys.modules", {"sounddevice": audio}),
            patch("core.voice_profile.input_device", return_value=(None, {
                "default_samplerate": self.rate, "name": "Micrófono de prueba",
            })),
            patch("core.voice_profile.compare_wake_audio",
                  return_value=voice_profile.WakeComparison(0.94, 0.96, temporal=0.8)),
            patch("core.moonshine_asr.load_transcriber", side_effect=lambda quality: quality),
            patch("core.moonshine_asr.SpeechChunks") as chunks,
            patch("core.moonshine_asr.transcribe",
                  side_effect=lambda model, *_args, **_kwargs: next(tiny_transcripts) if model == "tiny" else ""),
            patch.object(voice_acoustic, "recognize_command", return_value=None),
            patch.object(wake_word, "read_settings", return_value={"trace": False, "acoustic_only": True}),
            self.assertRaises(EndOfAudio),
        ):
            chunks.return_value.feed.side_effect = [b"wake", b"other", b"music", b"next", b"previous", b"resume", b"show"]
            wake_word.listen_for_wake_word(Mock(), received, Mock(), threading.Event(), music_titles=True)
        self.assertEqual([call.args[0] for call in received.call_args_list], [
            PLAY_OPERA_TRACK + "Instant Crush de Daft Punk", NEXT_OPERA_TRACK, PREVIOUS_OPERA_TRACK,
            RESUME_OPERA_TRACK, SHOW_OPERA_TRACK,
        ])

    def test_pon_musica_uses_the_other_transcriptions_after_an_acoustic_miss(self):
        from contextlib import nullcontext
        from core.voice_intent import AI_MODE_ON, PLAY_OPERA_MUSIC, PLAY_OPERA_TRACK

        class EndOfAudio(BaseException):
            pass

        audio, stream, received = Mock(), Mock(), Mock()
        audio.RawInputStream.return_value = nullcontext(stream)
        stream.read.side_effect = [(bytes(1600), False)] * 6 + [EndOfAudio()]
        transcripts = {
            ("tiny", b"wake"): "Oye cero",
            ("tiny", b"missed"): "Cómo siga",
            ("small", b"missed"): "Pon música",
            ("base", b"empty"): "Ponme algo de música",
            ("tiny", b"polite"): "Pon música, por favor.",
            ("tiny", b"title"): "Pon la canción Instant Crush",
            ("small", b"title"): "Pon música",
            ("tiny", b"ai"): "Modo IA",
        }
        with (
            patch.dict("sys.modules", {"sounddevice": audio}),
            patch("core.voice_profile.input_device", return_value=(None, {
                "default_samplerate": self.rate, "name": "Micrófono de prueba",
            })),
            patch("core.voice_profile.compare_wake_audio",
                  return_value=voice_profile.WakeComparison(0.94, 0.96, temporal=0.8)),
            patch("core.moonshine_asr.load_transcriber", side_effect=lambda quality: quality),
            patch("core.moonshine_asr.SpeechChunks") as chunks,
            patch("core.moonshine_asr.transcribe",
                  side_effect=lambda model, clip, *_args, **_kwargs: transcripts.get((model, clip), "")) as transcribe,
            patch.object(voice_acoustic, "recognize_command", return_value=None),
            patch.object(wake_word, "read_settings", return_value={"trace": False, "acoustic_only": True}),
            self.assertRaises(EndOfAudio),
        ):
            chunks.return_value.feed.side_effect = [b"wake", b"missed", b"empty", b"polite", b"title", b"ai"]
            wake_word.listen_for_wake_word(Mock(), received, Mock(), threading.Event(), music_titles=True)
        self.assertEqual([call.args[0] for call in received.call_args_list], [
            PLAY_OPERA_MUSIC, PLAY_OPERA_MUSIC, PLAY_OPERA_MUSIC, PLAY_OPERA_TRACK + "Instant Crush", AI_MODE_ON,
        ])
        self.assertEqual([call.args[0] for call in transcribe.call_args_list if call.args[1] == b"polite"], ["tiny"])

    def test_discord_music_requires_an_acoustic_prompt_and_uses_one_spanish_model(self):
        from contextlib import nullcontext
        from core.voice_intent import CLOSE_POPUP, DISCORD_MUSIC_PROMPT, PLAY_DISCORD_TRACK

        class EndOfAudio(BaseException):
            pass

        audio, stream, received = Mock(), Mock(), Mock()
        audio.RawInputStream.return_value = nullcontext(stream)
        stream.read.side_effect = [(bytes(1600), False)] * 6 + [EndOfAudio()]
        transcripts = {
            b"wake": "Oye Zero",
            b"title!": "Instant Crush de Daft Punk",
            b"inline": "Reproduce en Discord la canción Get Lucky",
            b"close!": "Cierra",
        }
        with (
            patch.dict("os.environ", {"ZERO_DISCORD_TITLE_LANGUAGE": "es"}),
            patch.dict("sys.modules", {"sounddevice": audio}),
            patch("core.voice_profile.input_device", return_value=(None, {
                "default_samplerate": self.rate, "name": "Micrófono de prueba",
            })),
            patch("core.voice_profile.compare_wake_audio",
                  return_value=voice_profile.WakeComparison(0.94, 0.96, temporal=0.8)),
            patch("core.moonshine_asr.load_transcriber", side_effect=lambda quality: quality),
            patch("core.moonshine_asr.SpeechChunks") as chunks,
            patch("core.moonshine_asr.transcribe",
                  side_effect=lambda _, clip, *_args, **_kwargs: transcripts[clip]) as transcribe,
            patch.object(voice_acoustic, "recognize_command",
                         side_effect=[DISCORD_MUSIC_PROMPT, None, DISCORD_MUSIC_PROMPT]),
            patch.object(wake_word, "read_settings", return_value={"trace": False, "acoustic_only": True}),
            self.assertRaises(EndOfAudio),
        ):
            chunks.return_value.feed.side_effect = [b"wake", b"trained", b"title!", b"inline", b"trained", b"close!"]
            wake_word.listen_for_wake_word(Mock(), received, Mock(), threading.Event(), music_titles=True)
        self.assertEqual([call.args[0] for call in received.call_args_list], [
            DISCORD_MUSIC_PROMPT, PLAY_DISCORD_TRACK + "Instant Crush de Daft Punk",
            DISCORD_MUSIC_PROMPT, CLOSE_POPUP,
        ])
        self.assertEqual([(call.args[0], call.args[1]) for call in transcribe.call_args_list], [
            ("tiny", b"wake"), ("small", b"title!"), ("tiny", b"inline"), ("small", b"close!"),
        ])

    def test_words_distinguish_music_and_ai_in_acoustic_mode(self):
        from contextlib import nullcontext
        from core.voice_intent import AI_MODE_ON, PLAY_OPERA_MUSIC

        class EndOfAudio(BaseException):
            pass

        audio, stream, received = Mock(), Mock(), Mock()
        audio.RawInputStream.return_value = nullcontext(stream)
        stream.read.side_effect = [(bytes(1600), False)] * 4 + [EndOfAudio()]
        with (
            patch.dict("sys.modules", {"sounddevice": audio}),
            patch("core.voice_profile.input_device", return_value=(None, {
                "default_samplerate": self.rate, "name": "Micrófono de prueba",
            })),
            patch("core.voice_profile.compare_wake_audio",
                  return_value=voice_profile.WakeComparison(0.94, 0.96, temporal=0.8)),
            patch("core.moonshine_asr.load_transcriber"),
            patch("core.moonshine_asr.SpeechChunks") as chunks,
            patch("core.moonshine_asr.transcribe", side_effect=["Oye Zero", "Pon música", "Modo IA", "Pon música"]),
            patch.object(voice_acoustic, "recognize_command", side_effect=[None, PLAY_OPERA_MUSIC, AI_MODE_ON]),
            patch.object(wake_word, "read_settings", return_value={"trace": False, "acoustic_only": True}),
            self.assertRaises(EndOfAudio),
        ):
            chunks.return_value.feed.side_effect = [b"wake", b"ambiguous", b"false music", b"false ai"]
            wake_word.listen_for_wake_word(Mock(), received, Mock(), threading.Event(),
                                           music_titles=True, ai_active=lambda: True)
        self.assertEqual([item.args[0] for item in received.call_args_list],
                         [PLAY_OPERA_MUSIC, AI_MODE_ON, PLAY_OPERA_MUSIC])

    def test_calibration_explains_the_transcription_of_a_music_or_ai_tie(self):
        from core.voice_intent import AI_MODE_ON, PLAY_OPERA_MUSIC

        probe = voice_profile.WakeDiagnostic()
        probe.start("acoustic_test", target=PLAY_OPERA_MUSIC)
        with patch.object(voice_acoustic, "matching_commands", return_value=(PLAY_OPERA_MUSIC, AI_MODE_ON)):
            probe.acoustic_clip(self.phrase(), self.rate, confirm_music_or_ai=lambda *_: PLAY_OPERA_MUSIC)
        self.assertEqual(probe.result[0], "detectada")
        self.assertIn("Moonshine", probe.result[1])

    def test_song_picker_accepts_calibrated_or_spoken_option_without_wake(self):
        from contextlib import nullcontext
        from core.voice_intent import CLOSE_POPUP, MUSIC_MORE, MUSIC_OPTIONS

        class EndOfAudio(BaseException):
            pass

        audio, stream = Mock(), Mock()
        wake, ordinary_command, pick, transcription = Mock(), Mock(), Mock(), Mock(return_value="Opción tres.")
        audio.RawInputStream.return_value = nullcontext(stream)
        stream.read.side_effect = [(bytes(1600), False)] * 2 + [EndOfAudio()]
        with (
            patch.dict("sys.modules", {"sounddevice": audio}),
            patch("core.voice_profile.input_device", return_value=(None, {
                "default_samplerate": self.rate, "name": "Micrófono de prueba",
            })),
            patch("core.moonshine_asr.load_transcriber"),
            patch("core.moonshine_asr.SpeechChunks") as chunks,
            patch("core.moonshine_asr.transcribe", transcription),
            patch.object(voice_acoustic, "recognize_command", side_effect=[MUSIC_OPTIONS[1], None]) as recognize,
            self.assertRaises(EndOfAudio),
        ):
            chunks.return_value.feed.side_effect = [b"calibrated", b"transcribed"]
            wake_word.listen_for_wake_word(wake, ordinary_command, Mock(), threading.Event(),
                                           music_selection=lambda: (7, 3), on_music_choice=pick)
        wake.assert_not_called()
        ordinary_command.assert_not_called()
        self.assertEqual([item.args for item in pick.call_args_list], [(7, 2), (7, 3)])
        self.assertEqual(recognize.call_args_list[0].kwargs["choices"],
                         MUSIC_OPTIONS[:3] + (MUSIC_MORE, CLOSE_POPUP))
        transcription.assert_called_once()

    def test_listener_skips_transcription_on_command_match_and_keeps_text_fallback(self):
        from contextlib import nullcontext

        class EndOfAudio(BaseException):
            pass

        session = threading.Event()
        stream = Mock()
        stream.read.side_effect = [(bytes(1600), False)] * 3 + [EndOfAudio()]
        audio = Mock()
        audio.RawInputStream.return_value = nullcontext(stream)
        wake = Mock()
        received = Mock()
        log = Mock()
        with (
            patch.dict("sys.modules", {"sounddevice": audio}),
            patch("core.voice_profile.input_device", return_value=(None, {
                "default_samplerate": self.rate, "name": "Micrófono de prueba",
            })),
            patch("core.moonshine_asr.load_transcriber"),
            patch("core.voice_profile.compare_wake_audio",
                  return_value=voice_profile.WakeComparison(0.94, 0.96, temporal=0.8)),
            patch("core.moonshine_asr.SpeechChunks") as chunks,
            patch("core.moonshine_asr.transcribe", side_effect=["oye cero", "abre discord"]) as transcribe,
            patch.object(voice_acoustic, "recognize_command", side_effect=["abre steam", None]),
            patch.object(wake_word, "read_settings", return_value={"trace": True, "aliases": {}, "acoustic_only": False}),
            patch.dict("os.environ", {"ZERO_VOICE_TRACE": "1"}),
            self.assertRaises(EndOfAudio),
        ):
            chunks.return_value.feed.side_effect = [b"wake", b"steam", b"discord"]
            wake_word.listen_for_wake_word(wake, received, log, session)
        wake.assert_called_once()
        self.assertEqual([call.args[0] for call in received.call_args_list], ["abre steam", "abre discord"])
        self.assertEqual([call.args[1] for call in transcribe.call_args_list], [b"wake", b"discord"])
        log.assert_any_call("Voz [orden acústica] patrón aceptado: abre steam")

    def test_aligned_detector_records_its_disagreement_without_activating_zero(self):
        from contextlib import nullcontext

        class EndOfAudio(BaseException):
            pass

        audio = Mock()
        stream = Mock()
        stream.read.side_effect = [(bytes(1600), False), EndOfAudio()]
        audio.RawInputStream.return_value = nullcontext(stream)
        wake, received, log = Mock(), Mock(), Mock()
        with (
            patch.dict("sys.modules", {"sounddevice": audio}),
            patch("core.voice_profile.input_device", return_value=(None, {
                "default_samplerate": self.rate, "name": "Micrófono de prueba",
            })),
            patch("core.voice_profile.compare_wake_audio",
                  return_value=voice_profile.WakeComparison(0.84, 0.90)),
            patch("core.moonshine_asr.SpeechChunks") as chunks,
            patch("core.moonshine_asr.load_transcriber") as load_transcriber,
            patch.dict("os.environ", {"ZERO_VOICE_TRACE": "1"}),
            patch.object(wake_word, "read_settings", return_value={"trace": True, "acoustic_only": True}),
            self.assertRaises(EndOfAudio),
        ):
            chunks.return_value.feed.return_value = b"wake"
            wake_word.listen_for_wake_word(wake, received, log, threading.Event())
        wake.assert_not_called()
        received.assert_not_called()
        load_transcriber.assert_not_called()
        log.assert_any_call("Voz [alineación] perfil=Perfil anterior (fuera del margen; no se llamó a Moonshine): "
                            "actual=0.840, alineado=0.900")

    def test_named_wake_profile_retries_transcription_without_logging_raw_text(self):
        from contextlib import nullcontext

        class EndOfAudio(BaseException):
            pass

        audio, stream, log, wake = Mock(), Mock(), Mock(), Mock()
        stream.read.side_effect = [(bytes(1600), False), EndOfAudio()]
        audio.RawInputStream.return_value = nullcontext(stream)
        comparison = voice_profile.WakeComparison(0.94, 0.95, temporal=0.8, profile="wake_high")
        with (
            patch.dict("sys.modules", {"sounddevice": audio}),
            patch.dict("os.environ", {"ZERO_VOICE_TRACE": "1"}),
            patch("core.voice_profile.input_device", return_value=(None, {
                "default_samplerate": self.rate, "name": "Entrada de prueba",
            })),
            patch("core.voice_profile.compare_wake_audio", return_value=comparison),
            patch("core.moonshine_asr.SpeechChunks") as chunks,
            patch("core.moonshine_asr.load_transcriber"),
            patch("core.moonshine_asr.prepare_wake_retry", return_value=b"retry"),
            patch("core.moonshine_asr.transcribe", side_effect=["marcador de prueba", "oye cero"]) as asr,
            patch.object(wake_word, "read_settings", return_value={"trace": True, "acoustic_only": True}),
            self.assertRaises(EndOfAudio),
        ):
            chunks.return_value.feed.return_value = b"wake"
            wake_word.listen_for_wake_word(wake, Mock(), log, threading.Event())
        wake.assert_called_once()
        self.assertEqual([call.args[1] for call in asr.call_args_list], [b"wake", b"retry"])
        log.assert_any_call("Voz [segundo intento de activación] perfil=Voz alta · aceptada")
        self.assertNotIn("marcador de prueba", str(log.call_args_list))

    def test_rejected_wake_logs_raw_first_pass_and_distinguishes_retry_results(self):
        from contextlib import nullcontext

        class EndOfAudio(BaseException):
            pass

        for sequence, reply, retry_outcome in (
            (0.8, " Otro. ", 'descartada: frase no confirmada · Moonshine=" Otro. "'),
            (0.8, "", 'descartada: sin transcripción · Moonshine=""'),
            (0.8, RuntimeError("detalle interno"), "error de transcripción (RuntimeError)"),
            (0.4, None, "no se llamó a Moonshine: no alcanzó el umbral del reintento"),
        ):
            with self.subTest(retry=retry_outcome):
                audio, stream, log, wake = Mock(), Mock(), Mock(), Mock()
                stream.read.side_effect = [(bytes(1600), False), EndOfAudio()]
                audio.RawInputStream.return_value = nullcontext(stream)
                comparison = voice_profile.WakeComparison(0.94, 0.95, temporal=sequence, profile="wake_high")
                with (
                    patch.dict("sys.modules", {"sounddevice": audio}),
                    patch.dict("os.environ", {"ZERO_VOICE_TRACE": "1"}),
                    patch("core.voice_profile.input_device", return_value=(None, {
                        "default_samplerate": self.rate, "name": "Entrada de prueba",
                    })),
                    patch("core.voice_profile.compare_wake_audio", return_value=comparison),
                    patch("core.moonshine_asr.SpeechChunks") as chunks,
                    patch("core.moonshine_asr.load_transcriber"),
                    patch("core.moonshine_asr.prepare_wake_retry", return_value=b"retry"),
                    patch("core.moonshine_asr.transcribe", side_effect=["  Otra\nfrase. ", reply]) as asr,
                    patch.object(wake_word, "read_settings", return_value={"trace": True, "acoustic_only": True}),
                    self.assertRaises(EndOfAudio),
                ):
                    chunks.return_value.feed.return_value = b"wake"
                    wake_word.listen_for_wake_word(wake, Mock(), log, threading.Event())
                wake.assert_not_called()
                self.assertEqual(asr.call_count, 1 if reply is None else 2)
                log.assert_any_call('Voz [confirmación de activación] perfil=Voz alta · descartada: '
                                    'frase no confirmada · Moonshine="  Otra\\nfrase. "')
                log.assert_any_call(f"Voz [segundo intento de activación] perfil=Voz alta · {retry_outcome}")
                self.assertNotIn("detalle interno", str(log.call_args_list))
