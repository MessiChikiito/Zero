import unittest

from core.moonshine_asr import SpeechChunks


class SpeechChunksTests(unittest.TestCase):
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
        for _ in range(7):
            result = chunks.feed(b"fan", 220)
        self.assertIn(b"speech" * 8, result)

    def test_silence_does_not_emit_and_short_pause_keeps_words_together(self):
        chunks = SpeechChunks(rate=16000, block=800)
        for _ in range(10):
            self.assertIsNone(chunks.feed(b"quiet", 0))
        for level, marker in ((500, b"first"), (500, b"word"), (0, b"pause"), (700, b"second")):
            self.assertIsNone(chunks.feed(marker, level))
        result = None
        for _ in range(7):
            result = chunks.feed(b"quiet", 0)
        self.assertIn(b"firstwordpausesecond", result)

    def test_single_transient_is_not_transcribed(self):
        chunks = SpeechChunks(rate=16000, block=800)
        chunks.feed(b"noise", 1000)
        for _ in range(10):
            self.assertIsNone(chunks.feed(b"quiet", 0))
