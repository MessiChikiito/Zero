"""Coreografía y estrellas de la galaxia de Zero, con una ruta de dibujo por CPU."""

from math import cos, exp, sin, tau

import cv2
import numpy as np
from PIL import Image


IGNITION = 6.5
DURATION = 16.0
SHAKE_DURATION = 0.43
MAX_SHAKE_PIXELS = 24
STAR_COUNT = 1800
# Inclinación aparente de un disco visto de tres cuartos.
DISK_VIEW = np.array([[0.955, -0.296 * 0.68], [0.296, 0.955 * 0.68]], dtype="f4")


def galaxy_rotation(elapsed):
    """Rotación y escala en un número complejo: la nube y sus estrellas giran juntas."""
    t = min(1.0, max(0.0, elapsed / IGNITION))
    angle = 1.5 * t + 2.8 * t**2 + 16.0 * t**4
    scale = 0.49 * (1.0 - 0.987 * t**3.1)
    return scale * cos(angle), scale * sin(angle)


def galaxy_stars(count):
    """Cada fila conserva la identidad de una estrella desde la órbita hasta la eyección."""
    rng = np.random.default_rng(1572)
    # Modelo de createFieldGalaxy en Recuerdo-3D de Conciencia inmortal.
    index = np.arange(count)

    def field_hash(n):
        value = np.sin(n * 127.1 + 47.7) * 43758.5453
        return value - np.floor(value)

    ring, core, band = index < 160, index >= 1600, index % 5
    seed = field_hash(index + 307)
    radius = np.where(ring, 30 + band * 28 + (field_hash(index + 911) - .5) * 6,
                      np.where(core, seed**1.6 * 35, 17 + seed**1.04 * 135))
    spread = (field_hash(index + 911) + field_hash(index + 2461) - 1) * (.31 - radius * .001)
    angle = np.where(ring | core, field_hash(index) * tau,
                     index % 6 * tau / 6 + 2.5 * np.log1p(radius / 21) + spread)
    altitude = (field_hash(index + 1101) + field_hash(index + 1741) - 1)
    altitude *= np.where(ring, 8, np.where(core, 24, 7 + 11 * (1 - radius / 152)))
    orbit_speed = np.where(ring, .32 - band * .045, np.where(core, .24, .145))
    brightness = field_hash(index + 413)
    color = np.where(ring, np.floor(brightness * 2), np.where(core, 3 + np.floor(brightness * 2),
                     1 + np.floor(brightness * np.where(radius < 98, 4, 3))))
    # Expulsión en tres dimensiones. Una minoría forma chorros de material más rápido.
    bearing = rng.uniform(0, tau, count)
    jets = rng.random(count) < 0.15
    bearing[jets] = rng.choice([0.41, 2.76, 4.17, 5.48], jets.sum()) + rng.normal(0, 0.065, jets.sum())
    z = rng.uniform(-1.0, 1.0, count)
    speed = (0.13 + 1.18 * rng.random(count)**1.35) * (1 + jets * 0.30)
    planar = speed * np.sqrt(1.0 - z*z)
    return np.column_stack((
        radius * np.cos(angle) / 145, radius * np.sin(angle) / 145, 2.8 * altitude / 145,
        field_hash(index + 6), planar * np.cos(bearing), planar * np.sin(bearing),
        speed * z, rng.random(count), orbit_speed, color / 4,
    )).astype("f4")


def shake_offset(elapsed, size):
    age = (elapsed - IGNITION) / SHAKE_DURATION
    if not 0 <= age < 1:
        return 0, 0
    strength = min(MAX_SHAKE_PIXELS, min(size) * 0.021) * (1 - age) ** 2.4
    return (round(strength * sin(age * 31 + 0.9)),
            round(strength * 0.7 * cos(age * 39 + 0.4)))


class Supernova:
    def __init__(self, size):
        scale = min(1, 640 / max(size))
        self.size = width, height = tuple(max(1, round(n * scale)) for n in size)
        self.span = min(self.size)
        y, x = np.mgrid[:height, :width].astype("f4")
        x = (x + 0.5 - width / 2) / self.span
        y = (height / 2 - y - 0.5) / self.span
        self.radius = np.hypot(x, y)
        flat = np.linalg.inv(DISK_VIEW) @ np.stack((x.ravel(), y.ravel()))
        u, v = flat.reshape(2, height, width)
        self.disc_radius = np.hypot(u, v)
        self.disc_angle = np.arctan2(v, u)
        self.stars = galaxy_stars(STAR_COUNT)

    def render(self, elapsed):
        if not 0 < elapsed < DURATION:
            return Image.new("RGBA", self.size)
        width, height = self.size
        age = max(0.0, elapsed - IGNITION)
        fade = min(1.0, elapsed / 0.65, (DURATION - elapsed) / 3.2)
        fade = fade * fade * (3.0 - 2.0 * fade)
        rot_x, rot_y = galaxy_rotation(elapsed)
        scale = np.hypot(rot_x, rot_y)
        r = self.disc_radius / scale
        light = np.zeros((height, width, 3), "f4")
        if age < 0.18:
            phase = 3 * (self.disc_angle - np.arctan2(rot_y, rot_x) - 2.5 * np.log1p(145/21 * r))
            arms = np.exp(-5.0 * np.sin(phase)**2) * np.exp(-2.0 * r*r)
            light += (arms * (1 - min(1.0, age / 0.18)))[:, :, None] * (0.19, 0.48, 0.92)
            light += np.exp(-9 * r)[:, :, None] * (1.7, 2.2, 2.8)
        if age > 0:
            travel = 1.0 - exp(-2.55 * age)
            front = np.exp(-((self.radius - 0.90 * travel) / (0.008 + 0.014 * travel))**2)
            light += (front * exp(-3.8 * age))[:, :, None] * (0.21, 0.36, 0.60)
            flash = min(1, age / 0.045) * exp(-5.0 * age)
            light += (flash * np.exp(-self.radius / 0.11))[:, :, None] * (2.2, 2.8, 3.4)

        stars = self.stars
        rot = np.array([[rot_x, -rot_y], [rot_y, rot_x]], dtype="f4")
        drift = stars[:, 8] * min(elapsed, IGNITION)
        u, v = stars[:, :2].T
        rotating = np.column_stack((u*np.cos(drift) - v*np.sin(drift), u*np.sin(drift) + v*np.cos(drift)))
        positions = rotating @ (DISK_VIEW @ rot).T
        positions[:, 1] += scale * stars[:, 2]
        distance = 0.78 * (1.0 - exp(-1.48 * age)) + 0.042 * age
        positions += stars[:, 4:6] * (distance / np.maximum(0.48, 1 - 0.40 * distance * stars[:, 6]))[:, None]
        px = positions[:, 0] * self.span + width / 2 - 0.5
        py = height / 2 - positions[:, 1] * self.span - 0.5
        ix, iy = np.floor(px).astype(int), np.floor(py).astype(int)
        fx, fy = px - ix, py - iy
        sparks = np.zeros_like(light)
        ice = (0.24 + 0.58*stars[:, 9] + 0.18*stars[:, 7])[:, None]
        colors = (1 - ice)*np.array([0.16, 0.43, 1.0]) + ice*np.array([0.67, 0.87, 1.0])
        colors *= ((0.17 + stars[:, 3]) * (0.7 + min(1, age * 4)) * exp(-0.27 * age))[:, None]
        for dx, dy, weight in ((0, 0, (1-fx)*(1-fy)), (1, 0, fx*(1-fy)),
                               (0, 1, (1-fx)*fy), (1, 1, fx*fy)):
            x, y = ix + dx, iy + dy
            inside = (x >= 0) & (x < width) & (y >= 0) & (y < height)
            np.add.at(sparks, (y[inside], x[inside]), colors[inside] * weight[inside, None])
        light += sparks + cv2.GaussianBlur(sparks, (0, 0), 1.6)
        rgb = (1.0 - np.exp(-light)) * fade
        veil = fade * (0.12 + 0.28 * np.exp(-3 * self.radius**2))
        alpha = 1.0 - (1.0 - rgb.max(axis=2)) * (1.0 - veil)
        rgba = np.dstack((rgb / np.maximum(alpha[:, :, None], 0.0001), alpha))
        return Image.fromarray(np.uint8(np.clip(rgba * 255, 0, 255)))
