import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from core import voice_profile


class VoiceProfileTests(unittest.TestCase):
    def utterance(self, frequency):
        rate = 16000
        t = np.arange(rate) / rate
        phrase = np.sin(2 * np.pi * frequency * t) * np.sin(np.pi * t) ** 2
        signal = np.concatenate((np.zeros(rate // 4), phrase * 4500, np.zeros(rate // 4)))
        return signal.astype("<i2").tobytes(), rate

    def test_gain_amplifies_soft_audio_and_leaves_silence_and_loud_audio(self):
        gain = voice_profile.WakeAudioGain()
        silence = bytes(3200)
        constant_offset = np.full(1600, 50, dtype="<i2").tobytes()
        self.assertEqual(gain.apply(silence), silence)
        self.assertEqual(gain.apply(constant_offset), constant_offset)
        soft = np.resize(np.array([-80, 80], dtype="<i2"), 1600)
        boosted = np.frombuffer(gain.apply(soft.tobytes()), dtype="<i2")
        self.assertGreater(np.max(np.abs(boosted)), 80)
        self.assertLessEqual(np.max(np.abs(boosted)), 320)
        loud = np.resize(np.array([-32768, 32767], dtype="<i2"), 1600)
        self.assertEqual(gain.apply(loud.tobytes()), loud.tobytes())
        self.assertEqual(gain.apply(silence), silence)

    def test_diagnostic_distinguishes_rejection_from_missing_capture(self):
        probe = voice_profile.WakeDiagnostic()
        signal = np.resize(np.array([-100, 100], dtype="<i2"), 1600).tobytes()
        with patch("core.voice_profile.time.monotonic", return_value=10):
            probe.start()
            probe.observe(signal, False)
            self.assertTrue(probe.decision(False))
            self.assertIsNone(probe.poll())
        with patch("core.voice_profile.time.monotonic", return_value=16):
            self.assertEqual(probe.poll()[0], "segundo filtro")
            probe.start()
        with patch("core.voice_profile.time.monotonic", return_value=22):
            self.assertEqual(probe.poll()[0], "sin captura")
            probe.start()
            probe.observe(signal, False)
            self.assertTrue(probe.decision(True))
            self.assertEqual(probe.poll()[0], "detectada")

    def test_command_diagnostic_reports_recognition_without_execution(self):
        probe = voice_profile.WakeDiagnostic()
        with patch("core.voice_profile.time.monotonic", return_value=10):
            probe.start("command")
        with patch("core.voice_profile.time.monotonic", return_value=11.5):
            self.assertTrue(probe.command("Abre Discord", "abre discord"))
            code, message = probe.poll()
        self.assertEqual(code, "detectada")
        self.assertIn("abre discord", message)
        self.assertIn("1.5 s", message)

    def test_signature_ignores_silence_and_uses_compact_int8(self):
        self.assertIsNone(voice_profile.voice_signature(bytes(32000), 16000))
        sig = voice_profile.voice_signature(*self.utterance(210))
        self.assertEqual(sig.shape, voice_profile.SHAPE)
        self.assertEqual(sig.dtype, np.int8)
        self.assertGreater(np.count_nonzero(sig), 300)

    def test_profile_caps_size_and_requires_two_matching_samples(self):
        phrase = self.utterance(210)
        sig = voice_profile.voice_signature(*phrase)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profile.npy"
            voice_profile.save_sample(sig, path)
            with patch.object(voice_profile, "load_profile", return_value=np.array([sig])):
                self.assertFalse(voice_profile.matches_profile(*phrase))
            for _ in range(voice_profile.MAX_SAMPLES + 1):
                voice_profile.save_sample(sig, path)
            data = voice_profile.load_profile(path)
            self.assertEqual(len(data), voice_profile.MAX_SAMPLES)
            self.assertLess(path.stat().st_size, 6000)
            with patch.object(voice_profile, "load_profile", return_value=data):
                self.assertTrue(voice_profile.matches_profile(*phrase))
                self.assertFalse(voice_profile.matches_profile(*self.utterance(1450)))
