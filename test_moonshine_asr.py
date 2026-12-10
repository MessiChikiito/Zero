import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np

from core.moonshine_asr import SpeechChunks, prepare_wake_retry, transcribe, wake_transcription_detail


class WakeTranscriptionTests(unittest.TestCase):
    def test_raw_transcription_preserves_spacing_and_line_boundaries(self):
        engine = Mock()
        engine.transcribe_without_streaming.return_value.lines = [
            SimpleNamespace(text="  ¡Prueba! "), SimpleNamespace(text=" Segunda.  "),
        ]
        self.assertEqual(transcribe(engine, bytes(32000), 16000, raw=True), "  ¡Prueba! \n Segunda.  ")
        self.assertEqual(transcribe(engine, bytes(32000), 16000), "¡Prueba! Segunda.")

    def test_wake_log_escapes_line_breaks_and_bounds_the_excerpt(self):
        self.assertEqual(wake_transcription_detail(' "Hola"\r\n\u2028 '),
                         'Moonshine=" \\"Hola\\"\\r\\n\\u2028 "')
        self.assertEqual(wake_transcription_detail(""), 'Moonshine=""')
        self.assertEqual(wake_transcription_detail("x" * 121), f'Moonshine="{"x" * 120}" [texto recortado]')


class SpeechChunksTests(unittest.TestCase):
    def test_wake_retry_keeps_both_words_and_raises_their_level(self):
        rate = 16000
        signal = np.zeros(rate * 2, dtype="<i2")
        signal[rate//2:rate] = np.tile([850, -850], rate//4)
        signal[rate+rate//5:rate+rate//2] = np.tile([500, -500], rate*3//20)
        retry = np.frombuffer(prepare_wake_retry(signal.tobytes(), rate), dtype="<i2")
        self.assertLess(len(retry), len(signal))
        self.assertEqual(np.count_nonzero(retry), np.count_nonzero(signal))
        self.assertGreater(np.abs(retry).max(), np.abs(signal).max())
        self.assertIsNone(prepare_wake_retry(bytes(rate * 2), rate))

    def test_quiet_background_and_one_peak_do_not_open_a_phrase(self):
        chunks = SpeechChunks(rate=16000, block=800)
        for level in [55] * 10 + [500] + [55] * 10:
            self.assertIsNone(chunks.feed(b"background", level))
            self.assertFalse(chunks.parts)

    def test_adapts_to_background_noise_that_started_a_chunk(self):
        chunks = SpeechChunks(rate=16000, block=800)
        for _ in range(60):
            chunks.feed(b"fan", 220)
        self.assertFalse(chunks.parts)
        for _ in range(8):
            chunks.feed(b"speech", 750)
        result = None
        for _ in range(15):
            result = chunks.feed(b"fan", 220)
            if result is not None:
                break
        self.assertIn(b"speech" * 8, result)

    def test_silence_does_not_emit_and_short_pause_keeps_words_together(self):
        chunks = SpeechChunks(rate=16000, block=800)
        for _ in range(10):
            self.assertIsNone(chunks.feed(b"quiet", 0))
        for level, marker in ((500, b"first"), (500, b"word"), (0, b"pause"), (700, b"second")):
            self.assertIsNone(chunks.feed(marker, level))
        result = None
        for _ in range(15):
            result = chunks.feed(b"quiet", 0)
        self.assertIn(b"firstwordpausesecond", result)

    def test_a_short_fragment_waits_for_the_rest_of_the_phrase(self):
        chunks = SpeechChunks(rate=16000, block=800)
        for _ in range(10):
            chunks.feed(b"quiet", 0)
        # «audio a» (250 ms) y una pausa de 400 ms que antes cortaba la frase.
        for marker in range(5):
            self.assertIsNone(chunks.feed(b"audio-a", 700))
        for _ in range(8):
            self.assertIsNone(chunks.feed(b"pause", 0))
        self.assertTrue(chunks.parts, "el fragmento corto no debe cerrarse")
        for _ in range(6):
            self.assertIsNone(chunks.feed(b"audifonos", 800))
        result = None
        for _ in range(20):
            result = chunks.feed(b"quiet", 0)
            if result is not None:
                break
        self.assertIn(b"audifonos", result)
        self.assertIn(b"audio-a", result)

    def test_single_transient_is_not_transcribed(self):
        chunks = SpeechChunks(rate=16000, block=800)
        chunks.feed(b"noise", 1000)
        for _ in range(10):
            self.assertIsNone(chunks.feed(b"quiet", 0))
