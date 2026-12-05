"""Superficie OpenGL transparente que compone la supernova directamente en el monitor."""

from pathlib import Path

import glfw
import moderngl
import numpy as np
from math import cos, sin
import win32con
import win32gui

from core.supernova import (
    DISK_VIEW, DURATION, IGNITION, SHAKE_DURATION, STAR_COUNT, galaxy_rotation, galaxy_stars, shake_offset,
)


_VERTEX = """#version 330
void main() {
    vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
    gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0);
}
"""


class GlassSupernova:
    def __init__(self, bounds, desktop):
        self.window = self.ctx = None
        self.visible = False
        left, top, right, bottom = bounds
        self.size = right - left, bottom - top
        if not glfw.init():
            raise RuntimeError("No se pudo iniciar GLFW")
        try:
            glfw.default_window_hints()
            for hint, value in (
                (glfw.VISIBLE, False), (glfw.DECORATED, False), (glfw.FLOATING, True),
                (glfw.FOCUSED, False), (glfw.FOCUS_ON_SHOW, False), (glfw.MOUSE_PASSTHROUGH, True),
                (glfw.TRANSPARENT_FRAMEBUFFER, True), (glfw.ALPHA_BITS, 8),
                (glfw.CONTEXT_VERSION_MAJOR, 3), (glfw.CONTEXT_VERSION_MINOR, 3),
                (glfw.OPENGL_PROFILE, glfw.OPENGL_CORE_PROFILE),
            ):
                glfw.window_hint(hint, value)
            self.window = glfw.create_window(*self.size, "Zero · Supernova", None, None)
            if not self.window or not glfw.get_window_attrib(self.window, glfw.TRANSPARENT_FRAMEBUFFER):
                raise RuntimeError("El compositor no ofrece transparencia OpenGL")
            handle = glfw.get_win32_window(self.window)
            flags = win32gui.GetWindowLong(handle, win32con.GWL_EXSTYLE)
            win32gui.SetWindowLong(handle, win32con.GWL_EXSTYLE,
                                   flags | win32con.WS_EX_TOOLWINDOW | win32con.WS_EX_NOACTIVATE)
            glfw.set_window_pos(self.window, left, top)
            glfw.make_context_current(self.window)
            # Tk marca los plazos. Otra espera vertical aquí puede saltarse un refresco.
            glfw.swap_interval(0)
            self.ctx = moderngl.create_context(require=330)
            self.ctx.viewport = (0, 0, *glfw.get_framebuffer_size(self.window))
            shaders = Path(__file__).parent
            fragment = (shaders / "supernova.frag").read_text(encoding="utf-8")
            self.program = self.ctx.program(vertex_shader=_VERTEX, fragment_shader=fragment)
            self.triangle = self.ctx.vertex_array(self.program, [])
            self.star_program = self.ctx.program(
                vertex_shader=(shaders / "galaxy_stars.vert").read_text(encoding="utf-8"),
                fragment_shader=(shaders / "galaxy_stars.frag").read_text(encoding="utf-8"),
            )
            self.star_buffer = self.ctx.buffer(galaxy_stars(STAR_COUNT))
            self.stars = self.ctx.vertex_array(self.star_program, [
                (self.star_buffer, "4f 4f /i", "star", "velocity"),
            ])
            self.ctx.blend_func = (
                moderngl.ONE, moderngl.ONE_MINUS_SRC_COLOR, moderngl.ONE, moderngl.ONE_MINUS_SRC_ALPHA,
            )
            grain = np.random.default_rng(1572).integers(0, 256, (64, 64, 64), dtype=np.uint8)
            self.noise = self.ctx.texture3d((64, 64, 64), 1, grain)
            self.noise.build_mipmaps()
            self.noise.filter = (moderngl.LINEAR_MIPMAP_LINEAR, moderngl.LINEAR)
            self.noise.use(0)
            self.program["grain"].value = 0
            if desktop is None:
                self.desktop = self.ctx.texture((1, 1), 3, bytes(3))
            else:
                self.desktop = self.ctx.texture(desktop.size, 3, desktop.convert("RGB").tobytes())
            self.desktop.repeat_x = self.desktop.repeat_y = False
            self.desktop.use(1)
            self.program["desktop"].value = 1
            self.program["hasDesktop"].value = desktop is not None
            for program in (self.program, self.star_program):
                program["size"].value = self.ctx.viewport[2:]
                program["ignition"].value = IGNITION
                program["duration"].value = DURATION
            self.program["shakeDuration"].value = SHAKE_DURATION
            # Completa la primera compilación del controlador antes del reloj de animación.
            self._render(0.0)
            self.ctx.finish()
        except Exception:
            self.close()
            raise

    def _render(self, elapsed):
        orbit = galaxy_rotation(elapsed)
        t = min(1.0, max(0.0, elapsed / IGNITION))
        tilt = 0.86 + 0.44*sin(4.2*t)
        roll = 0.30 + 0.26*sin(3.2*t)
        c, s = cos(roll), sin(roll)
        view = (c, s, -s*cos(tilt), c*cos(tilt))
        for program in (self.program, self.star_program):
            program["diskView"].value = view
            program["seconds"].value = elapsed
            program["orbit"].value = orbit
        self.program["offset"].value = shake_offset(elapsed, self.size)
        self.ctx.disable(moderngl.BLEND)
        self.triangle.render(vertices=3)
        shutter = 0.014 + min(0.010, max(0.0, elapsed - IGNITION) * 0.06)
        previous = elapsed - shutter
        self.star_program["previousOrbit"].value = galaxy_rotation(previous)
        self.star_program["previousAge"].value = max(0.0, previous - IGNITION)
        self.ctx.enable(moderngl.BLEND)
        self.stars.render(mode=moderngl.TRIANGLE_STRIP, vertices=4, instances=STAR_COUNT)

    def draw(self, elapsed):
        self._render(elapsed)
        glfw.swap_buffers(self.window)
        if not self.visible:
            glfw.show_window(self.window)
            self.visible = True

    def close(self):
        if self.ctx is not None:
            self.ctx.release()
            self.ctx = None
        if self.window:
            glfw.destroy_window(self.window)
            self.window = None
        glfw.terminate()
