import unittest

from core.voice_animation import STYLES, render


class VoiceAnimationTests(unittest.TestCase):
    def test_styles_move_in_silence_and_react_to_amplitude(self):
        frames = set()
        size = (122, 91)
        for style in STYLES:
            with self.subTest(style=style):
                still = render(style, size, 0, 0)
                rotated = render(style, size, 0.75, 0)
                spoken = render(style, size, 0.75, 0.9)
                self.assertEqual(still.size, size)
                self.assertNotEqual(still.tobytes(), rotated.tobytes())
                self.assertNotEqual(rotated.tobytes(), spoken.tobytes())
                frames.add(rotated.tobytes())
        self.assertEqual(len(frames), 8)
