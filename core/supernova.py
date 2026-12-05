"""Coreografía y estrellas de la galaxia de Zero, con una ruta de dibujo por CPU."""

from math import cos, exp, sin, tau

import cv2
import numpy as np
from PIL import Image


IGNITION = 4.0
DURATION = 8.0
SHAKE_DURATION = 0.43
MAX_SHAKE_PIXELS = 24
STAR_COUNT = 7000
# Inclinación aparente de un disco visto de tres cuartos.
DISK_VIEW = np.array([[0.955, -0.296 * 0.68], [0.296, 0.955 * 0.68]], dtype="f4")


def galaxy_rotation(elapsed):
    """Rotación y escala en un número complejo: la nube y sus estrellas giran juntas."""
    t = min(1.0, max(0.0, elapsed / IGNITION))
    angle = 1.5 * t + 2.8 * t**2 + 14.2 * t**4
    scale = 0.49 * (1.0 - 0.987 * t**2.1)
    return scale * cos(angle), scale * sin(angle)


def galaxy_stars(count):
    """Cada fila conserva la identidad de una estrella desde la órbita hasta la eyección."""
    rng = np.random.default_rng(1572)
    radius = 0.015 + 1.18 * (0.72 * rng.random(count) + 0.28 * rng.random(count))
    angle = np.pi * rng.integers(0, 2, count) + 2.8 * np.log1p(3.7 * radius)
    angle += rng.normal(0, 0.11 + 0.09 / (radius + 0.22), count)
    diffuse = rng.random(count) < 0.19
    angle[diffuse] += rng.uniform(-np.pi, np.pi, diffuse.sum())
    # Expulsión en tres dimensiones. Una minoría forma chorros de material más rápido.
    bearing = rng.uniform(0, tau, count)
    jets = rng.random(count) < 0.15
    bearing[jets] = rng.choice([0.41, 2.76, 4.17, 5.48], jets.sum()) + rng.normal(0, 0.065, jets.sum())
    z = rng.uniform(-1.0, 1.0, count)
    speed = (0.13 + 1.18 * rng.random(count)**1.35) * (1 + jets * 0.30)
    planar = speed * np.sqrt(1.0 - z*z)
    return np.column_stack((
        radius * np.cos(angle), radius * np.sin(angle),
        rng.normal(0, 0.022 + 0.12 * np.exp(-3 * radius) + 0.11 * diffuse, count),
        rng.random(count)**3, planar * np.cos(bearing), planar * np.sin(bearing),
        speed * z, rng.random(count),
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
        self.stars = galaxy_stars(2500)

    def render(self, elapsed):
        if not 0 < elapsed < DURATION:
            return Image.new("RGBA", self.size)
        width, height = self.size
        age = max(0.0, elapsed - IGNITION)
        fade = min(1.0, elapsed / 0.24, (DURATION - elapsed) / 1.45)
        fade = fade * fade * (3.0 - 2.0 * fade)
        rot_x, rot_y = galaxy_rotation(elapsed)
        scale = np.hypot(rot_x, rot_y)
        r = self.disc_radius / scale
        light = np.zeros((height, width, 3), "f4")
        if age < 0.18:
            phase = self.disc_angle - np.arctan2(rot_y, rot_x) - 2.8 * np.log1p(3.7 * r)
            arms = np.exp(-5.0 * np.sin(phase)**2) * np.exp(-2.0 * r*r)
            light += (arms * (1 - min(1.0, age / 0.18)))[:, :, None] * (0.23, 0.34, 0.68)
            light += np.exp(-9 * r)[:, :, None] * (2.8, 1.4, 0.60)
        if age > 0:
            travel = 1.0 - exp(-2.55 * age)
            front = np.exp(-((self.radius - 0.90 * travel) / (0.008 + 0.014 * travel))**2)
            light += (front * exp(-3.8 * age))[:, :, None] * (0.21, 0.36, 0.60)
            flash = min(1, age / 0.045) * exp(-5.0 * age)
            light += (flash * np.exp(-self.radius / 0.11))[:, :, None] * (3.1, 2.0, 1.4)

        stars = self.stars
        rot = np.array([[rot_x, -rot_y], [rot_y, rot_x]], dtype="f4")
        positions = stars[:, :2] @ (DISK_VIEW @ rot).T
        positions[:, 1] += scale * stars[:, 2]
        distance = 0.74 * (1.0 - exp(-2.05 * age)) + 0.085 * age
        positions += stars[:, 4:6] * (distance / np.maximum(0.48, 1 - 0.40 * distance * stars[:, 6]))[:, None]
        px = positions[:, 0] * self.span + width / 2 - 0.5
        py = height / 2 - positions[:, 1] * self.span - 0.5
        ix, iy = np.floor(px).astype(int), np.floor(py).astype(int)
        fx, fy = px - ix, py - iy
        sparks = np.zeros_like(light)
        warm = stars[:, 7] > 0.64
        colors = np.where(warm[:, None], (1.0, 0.66, 0.38), (0.48, 0.70, 1.0))
        colors *= ((0.17 + stars[:, 3]) * (0.7 + min(1, age * 4)) * exp(-0.50 * age))[:, None]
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
