import unittest

from core.moonshine_asr import SpeechChunks


class SpeechChunksTests(unittest.TestCase):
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
