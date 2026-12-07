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

    def test_calibration_reports_rejected_verification_and_missing_moonshine_call(self):
        phrase = self.utterance(210)
        signature = voice_profile.voice_signature(*phrase)
        probe = voice_profile.WakeDiagnostic()
        report = 'Confirmación de activación: Moonshine=" Hola. "\nSegundo intento de activación: Moonshine=""'
        with patch.object(voice_profile, "load_profile", return_value=np.stack((signature, signature))):
            probe.start("wake_acoustic")
            probe.acoustic_clip(*phrase, verify_wake=lambda *_: (False, report))
            code, message = probe.poll()
            self.assertEqual(code, "no reconocida")
            self.assertIn(report, message)
        with patch.object(voice_profile, "load_profile", return_value=np.stack((signature,))):
            probe.start("wake_acoustic")
            probe.acoustic_clip(*phrase, verify_wake=self.fail)
            self.assertIn("No se llamó a Moonshine", probe.poll()[1])

    def test_live_wake_recording_and_test_use_the_same_signature(self):
        phrase = self.utterance(210)
        signature = voice_profile.voice_signature(*phrase)
        probe = voice_profile.WakeDiagnostic()
        with patch.object(voice_profile, "save_sample", return_value=3) as save:
            probe.start("wake_record")
            self.assertTrue(probe.acoustic_active())
            probe.acoustic_clip(*phrase)
            np.testing.assert_array_equal(save.call_args.args[0], signature)
            self.assertEqual(probe.poll()[0], "detectada")

        for samples, code in (([signature, signature], "detectada"),
                              ([signature, np.zeros_like(signature)], "no reconocida")):
            with self.subTest(code=code), patch.object(voice_profile, "load_profile", return_value=np.array(samples)):
                probe.start("wake_acoustic")
                probe.acoustic_clip(*phrase)
                self.assertEqual(probe.poll()[0], code)
                self.assertIn("Segunda mejor coincidencia", probe.poll()[1])
                self.assertEqual(voice_profile.matches_profile(*phrase), code == "detectada")

    def test_signature_ignores_silence_and_uses_compact_int8(self):
        self.assertIsNone(voice_profile.voice_signature(bytes(32000), 16000))
        sig = voice_profile.voice_signature(*self.utterance(210))
        self.assertEqual(sig.shape, voice_profile.SHAPE)
        self.assertEqual(sig.dtype, np.int8)
        self.assertGreater(np.count_nonzero(sig), 300)

    def test_deleting_wake_sample_keeps_the_remaining_samples_in_order(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "profile.npy"
            for value in (1, 2, 3):
                signature = np.full(voice_profile.SHAPE, value, dtype=np.int8)
                voice_profile.save_sample(signature, path)
            voice_profile.delete_sample(1, path)
            self.assertEqual(voice_profile.load_profile(path)[:, 0, 0].tolist(), [1, 3])

    def test_profile_retains_samples_and_requires_two_matches(self):
        phrase = self.utterance(210)
        sig = voice_profile.voice_signature(*phrase)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profile.npy"
            voice_profile.save_sample(sig, path)
            with patch.object(voice_profile, "load_profile", return_value=np.array([sig])):
                self.assertFalse(voice_profile.matches_profile(*phrase))
            for _ in range(33):
                voice_profile.save_sample(sig, path)
            data = voice_profile.load_profile(path)
            self.assertEqual(len(data), 34)
            self.assertLessEqual(path.stat().st_size, data.nbytes + 512)
            with patch.object(voice_profile, "load_profile", return_value=data):
                self.assertTrue(voice_profile.matches_profile(*phrase))
                self.assertFalse(voice_profile.matches_profile(*self.utterance(1450)))

    def test_alignment_tolerates_timing_changes_without_changing_live_decision(self):
        reference = np.zeros(voice_profile.SHAPE, dtype=np.int8)
        candidate = np.zeros_like(reference)
        for index, (start, end) in enumerate(zip((0, 8, 16, 24), (8, 16, 24, 32))):
            reference[start:end, index] = 127
        for index, (start, end) in enumerate(zip((0, 10, 18, 26), (10, 18, 26, 32))):
            candidate[start:end, index] = 127
        samples = np.stack((reference, reference))
        comparison = voice_profile.compare_wake_signature(candidate, samples)
        self.assertFalse(comparison.accepted)
        self.assertTrue(comparison.aligned_accepted)
        self.assertIsNone(voice_profile.compare_wake_signature(candidate, samples[:1]))

    def test_similar_timbre_without_the_phrase_sequence_cannot_trigger_wake(self):
        sustained = np.zeros(voice_profile.SHAPE, dtype=np.int8)
        sustained[:, :2] = (85, -85)
        phrase = sustained.copy()
        phrase[:16, 2:4] = (26, -26)
        phrase[16:, 2:4] = (-26, 26)
        samples = np.stack([phrase, phrase])
        for threshold in (voice_profile.wake_threshold(), voice_profile.wake_threshold(usb_pnp=True)):
            comparison = voice_profile.compare_wake_signature(sustained, samples, threshold=threshold)
            self.assertGreaterEqual(comparison.fixed, threshold)
            self.assertFalse(comparison.accepted)
            self.assertTrue(voice_profile.compare_wake_signature(phrase, samples, threshold=threshold).accepted)
            with patch.object(voice_profile, "load_profile", return_value=samples), patch.object(
                voice_profile, "voice_signature", side_effect=[sustained, phrase],
            ):
                self.assertFalse(voice_profile.matches_profile(b"", 16000, threshold=threshold))
                self.assertTrue(voice_profile.matches_profile(b"", 16000, threshold=threshold))

    def test_named_wake_profiles_persist_independently_and_keep_legacy_working(self):
        previous, low, high = [voice_profile.voice_signature(*self.utterance(freq)) for freq in (210, 650, 1450)]
        with tempfile.TemporaryDirectory() as folder, patch.object(
            voice_profile, "PROFILE_PATH", Path(folder) / "wake-profile-v1.npy",
        ):
            original = voice_profile.wake_profile_path(None)
            for _ in range(2):
                voice_profile.save_sample(previous, original)
            original_bytes = original.read_bytes()
            self.assertTrue(voice_profile.compare_wake_signature(previous).accepted)
            self.assertIsNone(voice_profile.compare_wake_signature(previous).profile)

            for key, signature in (("wake_low", low), ("wake_high", high)):
                path = voice_profile.wake_profile_path(key)
                for _ in range(5):
                    voice_profile.save_sample(signature, path)
                comparison = voice_profile.compare_wake_signature(signature)
                self.assertFalse(comparison.accepted)
                voice_profile.save_sample(signature, path)

            self.assertEqual(voice_profile.compare_wake_signature(low).profile, "wake_low")
            self.assertEqual(voice_profile.compare_wake_signature(high).profile, "wake_high")
            self.assertIsNone(voice_profile.compare_wake_signature(previous).profile)
            voice_profile.clear_wake_samples(voice_profile.wake_profile_path("wake_low"))
            self.assertEqual(voice_profile.compare_wake_signature(high).profile, "wake_high")
            self.assertEqual(original.read_bytes(), original_bytes)

    def test_one_matching_template_per_profile_cannot_be_combined(self):
        phrase = voice_profile.voice_signature(*self.utterance(210))
        with tempfile.TemporaryDirectory() as folder, patch.object(
            voice_profile, "PROFILE_PATH", Path(folder) / "wake-profile-v1.npy",
        ):
            for profile in ("wake_low", "wake_high"):
                path = voice_profile.wake_profile_path(profile)
                voice_profile.save_sample(phrase, path)
                for _ in range(5):
                    voice_profile.save_sample(np.zeros_like(phrase), path)
            self.assertFalse(voice_profile.compare_wake_signature(phrase).accepted)

    def test_selection_keeps_all_metrics_of_best_valid_profile(self):
        low = voice_profile.WakeComparison(0.93, 0.96, temporal=0.30, profile="wake_low")
        high = voice_profile.WakeComparison(0.97, 0.99, temporal=0.09, profile="wake_high")
        previous = voice_profile.WakeComparison(0.89, 0.97, temporal=0.70)
        with patch.object(voice_profile, "_compare_profile", side_effect=[previous, low, high]):
            self.assertIs(voice_profile.compare_wake_signature(np.zeros(voice_profile.SHAPE)), low)

        aligned = voice_profile.WakeComparison(0.875, 0.99, profile="wake_high")
        with patch.object(voice_profile, "_compare_profile", side_effect=[None, low, aligned]):
            self.assertIs(voice_profile.compare_wake_signature(np.zeros(voice_profile.SHAPE)), low)
