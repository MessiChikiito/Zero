"""Escenas animadas del indicador de voz, renderizadas en CPU."""

from __future__ import annotations

from functools import lru_cache
from itertools import combinations, product
from math import cos, hypot, pi, sin, sqrt, tau
from random import Random

from PIL import Image, ImageDraw, ImageOps

STYLES = {
    "comet": "Cometa de voz",
    "grid": "Retícula reactiva",
    "membrane": "Membrana acústica",
    "swarm": "Enjambre estelar",
    "cube": "Cubo de luz",
    "icosahedron": "Icosaedro",
    "crystal": "Cristal flotante",
    "sphere": "Esfera de fotones",
    "pulse": "Pulso radial",
    "helix": "Hélice de luz",
    "torus": "Anillo orbital",
    "vortex": "Vórtice",
}
DEFAULT_STYLE = "sphere"
BACKDROP = "#102122"

_PALETTES = {
    "comet": ((198, 255, 112), (75, 240, 159)),
    "grid": ((111, 246, 165), (52, 163, 111)),
    "membrane": ((142, 255, 173), (70, 196, 151)),
    "swarm": ((220, 255, 131), (77, 224, 164)),
    "cube": ((135, 255, 194), (97, 182, 98)),
    "icosahedron": ((181, 255, 128), (73, 210, 174)),
    "crystal": ((165, 255, 170), (55, 143, 104)),
    "sphere": ((182, 255, 139), (84, 211, 165)),
    "pulse": ((255, 210, 122), (255, 120, 160)),
    "helix": ((170, 245, 255), (86, 180, 255)),
    "torus": ((215, 190, 255), (120, 140, 255)),
    "vortex": ((255, 180, 120), (230, 90, 140)),
}
_phi = (1 + sqrt(5)) / 2
_CUBE = tuple(product((-1, 1), repeat=3))
_ICOSAHEDRON = tuple(v for a, b in product((-1, 1), repeat=2)
                     for v in ((0, a, b * _phi), (a, b * _phi, 0), (b * _phi, 0, a)))
_MESHES = {
    "cube": _CUBE,
    "icosahedron": _ICOSAHEDRON,
}
_EDGES = {kind: tuple((a, b) for a, b in combinations(range(len(points)), 2)
                     if abs(sum((x - y) ** 2 for x, y in zip(points[a], points[b])) - 4) < 0.01)
          for kind, points in _MESHES.items()}
_SPHERE = tuple((cos(k * 2.39996323) * sqrt(1 - y * y), y, sin(k * 2.39996323) * sqrt(1 - y * y))
                for k in range(172) for y in (1 - 2 * (k + 0.5) / 172,))
_rng = Random(45)
_STARS = tuple((_rng.random(), _rng.random(), _rng.random()) for _ in range(106))


def _rgb(value, fallback):
    if isinstance(value, str):
        text = value.strip().lstrip("#")
        if len(text) == 6:
            try:
                return tuple(int(text[index:index + 2], 16) for index in (0, 2, 4))
            except ValueError:
                pass
    return fallback


@lru_cache(maxsize=24)
def _underlay(size, palette, backdrop):
    mask = ImageOps.invert(Image.radial_gradient("L")).point(lambda value: round(46 * (value / 255) ** 2))
    mask = mask.resize(size, Image.Resampling.BILINEAR)
    return Image.composite(Image.new("RGB", size, palette), Image.new("RGB", size, backdrop), mask)


def render(style, size, time, level, colors=None):
    """Crea un frame antialias con rotación y respuesta de amplitud independientes.

    ``colors`` permite que el indicador use la paleta activa (FIGURA, FIGURA_ACCENT
    y FIGURA_BACKDROP); sin él se conservan los colores propios de cada estilo.
    """
    style = style if style in STYLES else DEFAULT_STYLE
    level = min(1.0, max(0.0, level))
    width, height = size
    supersampled = (width * 2, height * 2)
    if colors:
        main = _rgb(colors.get("FIGURE"), _rgb(colors.get("ACCENT"), _PALETTES[style][0]))
        accent = _rgb(colors.get("FIGURE_ACCENT"), _rgb(colors.get("SIGNAL"), _PALETTES[style][1]))
        backdrop = colors.get("FIGURE_BACKDROP") or colors.get("PANEL") or BACKDROP
    else:
        main, accent = _PALETTES[style]
        backdrop = BACKDROP
    highlight = tuple(round(channel + (255 - channel) * 0.72) for channel in main)
    frame = _underlay(supersampled, accent, backdrop).copy()
    draw = ImageDraw.Draw(frame, "RGBA")
    scale = min(width / 136, height / 100) * 2
    cx, cy = width + 3 * scale * sin(time * 0.83), height + 2 * scale * cos(time * 1.08)
    radius = 26 + level * 8 + 1.2 * sin(time * 1.6)
    yaw = time * (0.62 if style == "sphere" else 0.58) + 0.6
    pitch = 0.4 + 0.25 * sin(time * 0.83)
    sy, cyaw = sin(yaw), cos(yaw)
    sp, cp = sin(pitch), cos(pitch)

    def to_screen(point):
        return cx + point[0] * scale, cy + point[1] * scale

    def wire(points, color, strength, weight=1):
        draw.line([to_screen(p) for p in points], fill=(*color, strength),
                  width=max(1, round(weight * scale)), joint="curve")

    def bead(point, color, strength, width, flare=False):
        x, y = to_screen(point)
        r = width * scale
        if flare:
            for spread, opacity in ((3.3, 16), (2.2, 41)):
                halo = r * spread
                draw.ellipse((x - halo, y - halo, x + halo, y + halo),
                             fill=(*color, round(opacity * min(1.0, flare))))
        draw.ellipse((x - r, y - r, x + r, y + r), fill=(*color, strength))

    def project(x, y, z, extent):
        xx, zz = x * cyaw - z * sy, x * sy + z * cyaw
        yy, depth = y * cp - zz * sp, y * sp + zz * cp
        magnify = extent / (1.0 - depth * 0.14)
        return xx * magnify, yy * magnify, depth

    if style == "sphere":
        for ring, strength in ((1.34, 18), (1.14, 25)):
            arc_radius = radius * ring
            orbit = [(arc_radius * cos(angle), arc_radius * 0.39 * sin(angle))
                     for angle in (k * tau / 100 for k in range(101))]
            tilt = 0.38 + 0.12 * sin(time * 0.6)
            orbit = [(x * cos(tilt) - y * sin(tilt), x * sin(tilt) + y * cos(tilt))
                     for x, y in orbit]
            wire(orbit, accent, strength, 0.6)
        points = []
        for k, (x, y, z) in enumerate(_SPHERE):
            strain = radius * (1 + 0.16 * level * sin(k * 0.26 - time * 4.5))
            points.append(project(x, y, z, strain))
        for x, y, depth in sorted(points, key=lambda point: point[2]):
            strength = max(0, min(255, round(60 + 83 * (depth + 1))))
            bead((x, y), main if depth > 0 else accent, strength,
                 0.65 + (depth + 1) * (0.49 + 0.18 * level), max(0.0, (depth - 0.2) / 0.8))

    elif style in _MESHES:
        points = [project(*point, radius * 0.59) for point in _MESHES[style]]
        edges = sorted(_EDGES[style], key=lambda edge: points[edge[0]][2] + points[edge[1]][2])
        for index, (a, b) in enumerate(edges):
            start, end = points[a], points[b]
            front = (start[2] + end[2]) * 0.5 > 0
            color = main if front else accent
            wire((start, end), color, 45 if front else 22, 4)
            wire((start, end), color, 225 if front else 83, 1.3 if front else 0.7)
            if front:
                travel = (time * (0.54 + level * 0.32) + index * 0.19) % 1
                bead(tuple(x + (y - x) * travel for x, y in zip(start[:2], end[:2])),
                     highlight, 231, 1.2, True)
        for x, y, depth in points:
            bead((x, y), main, 198 if depth > 0 else 98, 1.4, depth > 0)

    elif style == "crystal":
        middle = [project(cos(k * tau / 5), 0.15, sin(k * tau / 5), radius * 0.74) for k in range(5)]
        tip = project(0, -1.42, 0, radius * 0.84)
        base = project(0, 1.17, 0, radius * 0.78)
        faces = [(tip, middle[k], middle[(k + 1) % 5], base) for k in range(5)]
        for k, face in enumerate(sorted(faces, key=lambda face: sum(p[2] for p in face))):
            color = main if k % 2 else accent
            draw.polygon([to_screen(p) for p in face], fill=(*color, 28 + k * 31))
            wire((*face, face[0]), color, 100 + k * 30, 1.1)
        bead(tip, highlight, 244, 1.6, True)

    elif style == "comet":
        def orbit(moment):
            a = moment * 2.27
            return (39 + 6 * level) * cos(a) + 9 * cos(a * 0.48), (20 + 8 * level) * sin(a) + 6 * sin(a * 1.43)
        for trail in range(5):
            points = []
            for k in range(32, -1, -1):
                age = k * (0.035 + 0.013 * level)
                x, y = orbit(time - age)
                sway = sin(age * 5 + time * 3) * age * (trail - 2)
                points.append((x + sway * 1.4, y + sway * 3))
            wire(points, accent if trail % 2 else main, 32 + 22 * (4 - abs(trail - 2)), 1.4)
        for k in range(21, 0, -1):
            fade = 1 - k / 23
            bead(orbit(time - k * 0.037), main, round(132 * fade), fade * (2.9 + 1.3 * level))
        bead(orbit(time), highlight, 255, 2.8 + level * 1.7, True)

    elif style == "swarm":
        for angle, phase, size_hint in _STARS:
            direction = angle * tau + time * (0.24 + phase * 0.76)
            distance = radius * (0.35 + size_hint) * (0.88 + 0.21 * sin(time * 2 + phase * tau))
            twist = direction + 0.85 * phase + 0.4 * sin(time * 1.1)
            x = cos(twist) * distance * 1.22
            y = sin(twist) * distance * 0.77 + 6 * sin(direction * 2 + time)
            shine = 0.5 + 0.5 * cos(time * (2 + phase) + size_hint * tau)
            bead((x, y), main if phase > 0.35 else accent, round(75 + 170 * shine),
                 0.65 + shine * (0.85 + level * 0.42), shine > 0.83)

    elif style == "pulse":
        for ring in range(6):
            phase = (time * 0.55 + ring / 6) % 1
            reach = radius * (0.3 + 1.05 * phase)
            alpha = round(max(20, 210 * (1 - phase)) * (0.55 + level * 0.5))
            points = [(reach * cos(angle), reach * 0.68 * sin(angle))
                      for angle in (k * tau / 72 for k in range(73))]
            wire(points, main if ring % 2 else accent, min(255, alpha), 1.3 if ring % 2 else 0.9)
        bead((0, 0), highlight, round(200 + 55 * level), 2.2 + level * 2.4, True)
        for k in range(9):
            angle = time * 1.5 + k * tau / 9
            bead((cos(angle) * radius * 0.34, sin(angle) * radius * 0.24),
                 accent, round(170 + 60 * level), 0.8 + level * 0.9)

    elif style == "helix":
        steps = 110
        for strand in (0, pi):
            points = []
            for k in range(steps + 1):
                u = k / steps
                angle = u * tau * 2.4 + time * 1.7 + strand
                spread = 0.6 * (1 + 0.16 * level * sin(u * tau + time))
                points.append(project(cos(angle) * spread, (u - 0.5) * 2.2,
                                      sin(angle) * spread, radius * 0.72))
            wire([(point[0], point[1]) for point in points],
                 main if strand == 0 else accent, 170, 1.3)
            for k in range(0, steps + 1, 11):
                x, y, depth = points[k]
                bead((x, y), main if strand == 0 else accent, 190,
                     max(0.4, 1.0 + 0.5 * (depth + 1) + 0.4 * level), depth > 0.35)

    elif style == "torus":
        for tube in range(3):
            points = []
            for k in range(81):
                u = k * tau / 80
                v = tube * tau / 3 - time * 1.2
                ring = 0.6 + 0.16 * cos(v) * (1 + 0.06 * level)
                points.append(project(cos(u) * ring, sin(v) * 0.32,
                                      sin(u) * ring, radius * 0.9))
            wire([(point[0], point[1]) for point in points],
                 main if tube % 2 else accent, 140, 1.0)
        for k in range(24):
            u = k * tau / 24 + time * 0.8
            v = time * 1.3 + (k % 6) * tau / 6
            ring = 0.6 + 0.16 * cos(v)
            x, y, depth = project(cos(u) * ring, sin(v) * 0.21,
                                  sin(u) * ring, radius * 0.9)
            bead((x, y), main if depth > 0 else accent, 185,
                 1.0 + max(0.0, depth) * 0.8, depth > 0.45)

    elif style == "vortex":
        for arm in range(4):
            points = []
            for k in range(36):
                u = k / 35
                angle = arm * tau / 4 + u * 3.6 + time * (1.2 + level * 0.9)
                distance = radius * (0.1 + u * (0.98 + level * 0.12))
                points.append((cos(angle) * distance, sin(angle) * distance * 0.66))
            wire(points, main if arm % 2 else accent, 150, 1.1)
            for k in range(2, 36, 5):
                x, y = points[k]
                bead((x, y), main if arm % 2 else accent, 175, 0.8 + (k / 35) * 1.1)
        bead((0, 0), highlight, round(210 + 45 * level), 2.0 + level * 2.2, True)

    elif style == "grid":
        def point(x, z):
            wave = sin(hypot(x, z) * 0.73 - time * 4.5)
            return project(x * 0.23, wave * (0.16 + level * 0.55), z * 0.23, radius * 1.08)
        board = [[point(x, z) for x in range(-5, 6)] for z in range(-5, 6)]
        for row in board:
            wire(row, accent, 80, 0.72)
        for column in zip(*board):
            wire(column, main, 111, 0.72)
        for x, y, depth in sorted((point for row in board for point in row), key=lambda p: p[2]):
            bead((x, y), main, 181 if depth > 0 else 100, 1.05 + max(0, depth) * 0.3, depth > 0.65)

    else:  # Membrana acústica
        for rim in range(12):
            u = (rim + 1) / 13
            points = []
            for k in range(79):
                angle = k * tau / 78
                ripple = sin(5 * angle - time * 4.9 + u * 6.4) + 0.46 * cos(3 * angle + time * 2.4)
                r = (11 + radius * u) * (1 + ripple * (0.045 + level * 0.14))
                x = r * cos(angle)
                y = r * sin(angle) * (0.66 + 0.11 * cos(time * 0.69))
                points.append((x + sin(time * 1.14) * y * 0.31, y + cos(time * 0.8) * x * 0.21))
            wire(points, main if rim % 3 else accent, 54 + round(175 * u), 0.65 + u * 0.79)
        bead((0, 0), main, 245, 2.2 + level * 2.7, True)

    return frame.resize(size, Image.Resampling.LANCZOS)
