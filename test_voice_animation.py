import sys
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
        self.assertEqual(len(frames), len(STYLES))

    def test_reactive_figure_uses_the_active_color_profile(self):
        size = (122, 91)
        default = render("sphere", size, 0.75, 0.6)
        themed = render("sphere", size, 0.75, 0.6, {
            "FIGURE": "#ff0000", "FIGURE_ACCENT": "#00ff00", "FIGURE_BACKDROP": "#0000ff",
        })
        self.assertNotEqual(default.tobytes(), themed.tobytes())
        import numpy as np

        pixels = np.asarray(themed.convert("RGB"), dtype=int)
        reds = int(((pixels[:, :, 0] > pixels[:, :, 1] + 25) & (pixels[:, :, 0] > pixels[:, :, 2] + 25)).sum())
        greens = int(((pixels[:, :, 1] > pixels[:, :, 0] + 25) & (pixels[:, :, 1] > pixels[:, :, 2] + 25)).sum())
        self.assertGreater(reds, 0)
        self.assertGreater(greens, 0)

    def test_galaxy_rotates_faster_as_its_orbit_shrinks(self):
        import numpy as np
        from core.supernova import IGNITION, galaxy_rotation

        orbit = np.array([complex(*galaxy_rotation(t)) for t in np.linspace(0, IGNITION, 80)])
        angles = np.unwrap(np.angle(orbit))
        self.assertTrue((np.diff(np.abs(orbit)) < 0).all())
        self.assertTrue((np.diff(angles, n=2) > 0).all())
        self.assertGreater(angles[-1] - angles[0], 4 * np.pi)

    def test_supernova_expands_then_clears_the_screen(self):
        import numpy as np
        from core.supernova import DURATION, IGNITION, SHAKE_DURATION, Supernova, shake_offset

        size = (320, 180)
        scene = Supernova(size)
        self.assertEqual(shake_offset(IGNITION - 0.05, size), (0, 0))
        self.assertNotEqual(shake_offset(IGNITION, size), (0, 0))
        self.assertEqual(shake_offset(IGNITION + SHAKE_DURATION, size), (0, 0))
        self.assertIsNone(scene.render(0).getbbox())
        self.assertIsNone(scene.render(DURATION).getbbox())
        y, x = np.mgrid[:size[1], :size[0]]
        distance = np.hypot(x - size[0]/2, y - size[1]/2) / min(size)
        outer_disk = (distance > 0.22) & (distance < 0.52)

        def outer_light(t):
            rgba = np.array(scene.render(t), dtype=float) / 255
            light = rgba[:, :, :3].max(axis=2) * rgba[:, :, 3]
            return light[outer_disk].mean()

        collapsed = outer_light(IGNITION - 0.06)
        self.assertGreater(outer_light(0.45), collapsed + 0.02)
        self.assertGreater(outer_light(IGNITION + 0.65), collapsed + 0.02)

    @unittest.skipUnless(sys.platform == "win32", "El compositor OpenGL utiliza DWM")
    def test_gpu_supernova_expands_and_keeps_the_desktop_upright(self):
        import numpy as np
        from PIL import Image
        from core.supernova import DURATION, IGNITION
        from core.supernova_gl import GlassSupernova

        width, height = 640, 360
        desktop = Image.new("RGB", (width, height), "lime")
        desktop.paste("red", (0, 0, width, height // 2))
        try:
            scene = GlassSupernova((0, 0, width, height), desktop)
        except RuntimeError as exc:
            if str(exc) in {"No se pudo iniciar GLFW", "El compositor no ofrece transparencia OpenGL"}:
                self.skipTest(str(exc))
            raise
        self.addCleanup(scene.close)
        target = scene.ctx.simple_framebuffer((width, height), components=4)
        self.addCleanup(target.release)
        target.use()

        def frame(seconds):
            scene._render(seconds)
            pixels = target.read(components=4)
            return np.frombuffer(pixels, dtype=np.uint8).reshape(height, width, 4)[::-1]

        self.assertFalse(frame(0.0).any())
        self.assertFalse(frame(DURATION).any())
        impact = frame(IGNITION + 0.10)
        self.assertGreater(impact[8, 8, 0], 150)
        self.assertGreater(impact[-8, 8, 1], 150)
        galaxy = frame(0.42)
        collapsed = frame(IGNITION - 0.08)
        debris = frame(IGNITION + 0.70)
        y, x = np.ogrid[:height, :width]
        outside_core = np.hypot(x - width / 2, y - height / 2) > height * 0.22
        outer_light = collapsed[outside_core, :3].mean()
        self.assertGreater(galaxy[outside_core, :3].mean(), outer_light + 2)
        self.assertGreater(debris[outside_core, :3].mean(), outer_light + 2)
        for stage in (galaxy, debris):
            self.assertGreater(stage[:, :, 2].mean(), stage[:, :, 0].mean())
        self.assertTrue((debris[:, :, :3] <= debris[:, :, 3:]).all())
