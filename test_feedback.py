import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import core.feedback as feedback


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        self._original_dir = feedback._CACHE_DIR
        self._temp = tempfile.TemporaryDirectory()
        feedback._CACHE_DIR = Path(self._temp.name)
        feedback._files.clear()

    def tearDown(self):
        feedback._CACHE_DIR = self._original_dir
        feedback._files.clear()
        self._temp.cleanup()

    def test_every_event_renders_a_valid_wav(self):
        for event in feedback.EVENTS:
            data = feedback.render(event)
            self.assertIsNotNone(data, event)
            self.assertTrue(data.startswith(b"RIFF"), event)
            self.assertIn(b"WAVE", data[:16], event)
            self.assertGreater(len(data), 100, event)

    def test_files_are_written_once_and_reused(self):
        first = feedback.file_for("ack")
        second = feedback.file_for("ack")
        self.assertIsNotNone(first)
        self.assertEqual(first, second)
        self.assertTrue(first.exists())
        self.assertTrue(first.read_bytes().startswith(b"RIFF"))

    def test_unknown_events_are_ignored(self):
        self.assertIsNone(feedback.render("nope"))
        self.assertIsNone(feedback.file_for("nope"))
        self.assertFalse(feedback.play("nope"))

    def test_sounds_can_be_disabled(self):
        with mock.patch.dict(os.environ, {"ZERO_SFX": "0"}):
            self.assertFalse(feedback.play("wake"))

    def test_play_is_async_and_from_file(self):
        calls = []
        fake = types.ModuleType("winsound")
        fake.SND_FILENAME = 1
        fake.SND_ASYNC = 2
        fake.SND_NODEFAULT = 4
        fake.PlaySound = lambda path, flags: calls.append((path, flags))
        with mock.patch.dict(sys.modules, {"winsound": fake}):
            with mock.patch.dict(os.environ, {"ZERO_SFX": "1"}):
                self.assertTrue(feedback.play("success"))
        self.assertEqual(len(calls), 1)
        path, flags = calls[0]
        self.assertTrue(str(path).endswith("success.wav"))
        self.assertEqual(flags, 1 | 2 | 4)

    def test_supernova_chooses_each_impact_without_affecting_charge(self):
        alternate = feedback._CACHE_DIR / "alternate.wav"
        alternate.write_bytes(feedback.render("ack"))
        fake = mock.Mock(SND_FILENAME=1, SND_ASYNC=2, SND_NODEFAULT=4)
        with (
            mock.patch.dict(sys.modules, {"winsound": fake}),
            mock.patch.object(feedback, "enabled", return_value=True),
            mock.patch.object(feedback, "_SUPERNOVA_ALTERNATE", alternate),
            mock.patch.object(feedback, "random", side_effect=[0.0, 0.5]) as roll,
        ):
            self.assertTrue(feedback.play("supernova-charge"))
            self.assertTrue(feedback.play("supernova"))
            self.assertTrue(feedback.play("supernova"))
            alternate.unlink()
            self.assertTrue(feedback.play("supernova"))
        self.assertEqual(roll.call_count, 2)
        self.assertEqual(
            [Path(call.args[0]).name for call in fake.PlaySound.call_args_list],
            ["supernova-charge.wav", "alternate.wav", "supernova.wav", "supernova.wav"],
        )


if __name__ == "__main__":
    unittest.main()
