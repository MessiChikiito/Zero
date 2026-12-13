"""Efectos 2D del mini reproductor: partículas y figuras moviéndose.

Cada escena se construye una vez (posiciones, tamaños, colores) y devuelve un
fotograma por fase. Todo lo que se mueve es periódico en la fase, así que el
bucle cierra sin saltos.
"""

from __future__ import annotations

import math
import random

from PIL import Image, ImageDraw

from core import album_backdrop

TAU = math.tau


def _light(color, factor=1.0, alpha=255):
    """Color aclarado/oscurecido con transparencia, listo para ImageDraw."""
    return tuple(min(255, max(0, round(channel * factor))) for channel in color) + (alpha,)


def _pick(colors, index):
    return colors[index % len(colors)] if colors else (200, 200, 200)


class _Scene:
    """Fondo con los colores del álbum y formas animadas encima."""

    seed = 0
    edge_fade = 12

    def __init__(self, colors, size):
        self.colors = list(colors)
        self.size = size
        self.width, self.height = size
        self.random = random.Random(self.seed)
        self.background = album_backdrop.frame_image(colors, size, 0.0, "fijo", (26, 26, 26))
        self._mask = None
        self.setup()

    def setup(self):
        pass

    def edge_mask(self):
        """Desvanece las formas junto a los bordes (el fundido las estiraría)."""
        fade = max(2, min(self.edge_fade, self.width // 4))
        mask = Image.new("L", self.size, 255)
        draw = ImageDraw.Draw(mask)
        for offset in range(fade):
            value = int(255 * offset / fade)
            draw.line([offset, 0, offset, self.height], fill=value)
            draw.line([self.width - 1 - offset, 0, self.width - 1 - offset, self.height],
                      fill=value)
        return mask

    def frame(self, phase):
        image = self.background.copy()
        self.draw(ImageDraw.Draw(image, "RGBA"), phase % 1.0)
        if self._mask is None:
            self._mask = self.edge_mask()
        # Las columnas de los extremos se quedan limpias: el degradado lateral
        # las copia y una partícula pegada al borde se vería como una raya.
        return Image.composite(image, self.background, self._mask)

    def draw(self, draw, phase):
        raise NotImplementedError


class Particulas(_Scene):
    """Motes de luz que flotan y parpadean."""

    seed = 11

    def setup(self):
        self.dots = [(self.random.random(), self.random.random(),
                      self.random.uniform(1.0, 2.8), self.random.uniform(0.2, 0.9),
                      self.random.random(), self.random.random()) for _ in range(30)]

    def draw(self, draw, phase):
        width, height = self.size
        for x0, y0, radius, speed, offset, wobble in self.dots:
            # Vaivén sinusoidal con la fase: el bucle cierra sin saltos.
            x = (x0 + 0.06 * speed * math.sin(TAU * (phase + offset))) * width
            y = (y0 + 0.05 * math.sin(TAU * (phase * 2 + wobble))) * height
            pulse = 0.5 + 0.5 * math.sin(TAU * (phase * 3 + offset))
            alpha = int(70 + 150 * pulse)
            colour = _pick(self.colors, int(offset * 3))
            draw.ellipse([x - radius * 2.6, y - radius * 2.6, x + radius * 2.6, y + radius * 2.6],
                         fill=_light(colour, 0.85, alpha // 3))
            draw.ellipse([x - radius, y - radius, x + radius, y + radius],
                         fill=_light(colour, 1.75, alpha))


class Burbujas(_Scene):
    """Aros que suben meciéndose."""

    seed = 23

    def setup(self):
        self.bubbles = [(self.random.random(), self.random.random(),
                         self.random.uniform(3.0, 8.0), self.random.choice((1.0, 2.0)),
                         self.random.random()) for _ in range(16)]

    def draw(self, draw, phase):
        width, height = self.size
        for x0, y0, radius, speed, offset in self.bubbles:
            y = ((y0 - phase * speed) % 1.0) * height
            x = (x0 + 0.04 * math.sin(TAU * (phase + offset))) * width
            fade = max(0.0, math.sin(math.pi * (y / max(1.0, height)))) ** 1.2
            colour = _pick(self.colors, int(offset * 3))
            draw.ellipse([x - radius, y - radius, x + radius, y + radius],
                         outline=_light(colour, 1.5, int(220 * fade)), width=2)
            draw.ellipse([x - radius / 2.2, y - radius / 2.2, x + radius / 2.2, y + radius / 2.2],
                         fill=_light(colour, 1.2, int(80 * fade)))


class Constelacion(_Scene):
    """Red de puntos unidos por hilos que respiran."""

    seed = 37

    def setup(self):
        self.points = []
        for _ in range(16):
            self.points.append((self.random.uniform(0.04, 0.96), self.random.uniform(0.1, 0.9),
                                self.random.random(), self.random.uniform(1.2, 2.4)))
        self.links = []
        for first in range(len(self.points)):
            for second in range(first + 1, len(self.points)):
                ax, ay = self.points[first][:2]
                bx, by = self.points[second][:2]
                if math.hypot(ax - bx, ay - by) < 0.34:
                    self.links.append((first, second))

    def draw(self, draw, phase):
        width, height = self.size
        spots = []
        for x0, y0, offset, radius in self.points:
            x = (x0 + 0.05 * math.sin(TAU * (phase + offset))) * width
            y = (y0 + 0.08 * math.cos(TAU * (phase + offset * 2))) * height
            spots.append((x, y, offset, radius))
        for first, second in self.links:
            ax, ay, offset_a, _ = spots[first]
            bx, by, offset_b, _ = spots[second]
            glow = int(40 + 90 * (0.5 + 0.5 * math.sin(TAU * (phase * 2 + offset_a + offset_b))))
            draw.line([ax, ay, bx, by], fill=_light(self.colors[1], 1.4, glow), width=1)
        for x, y, offset, radius in spots:
            colour = _pick(self.colors, int(offset * 3))
            draw.ellipse([x - radius * 2.4, y - radius * 2.4, x + radius * 2.4, y + radius * 2.4],
                         fill=_light(colour, 0.9, 60))
            draw.ellipse([x - radius, y - radius, x + radius, y + radius],
                         fill=_light(colour, 1.9))


class Meteoros(_Scene):
    """Rayas diagonales con cola que cruzan la barra."""

    seed = 51

    def setup(self):
        self.streaks = [(self.random.random(), self.random.random(),
                         self.random.choice((1.0, 2.0)), self.random.uniform(10, 26),
                         self.random.random()) for _ in range(9)]

    def draw(self, draw, phase):
        width, height = self.size
        for x0, y0, speed, length, offset in self.streaks:
            travel = (phase * speed + x0) % 1.3
            x = (travel - 0.15) * width
            y = (y0 + 0.2 * travel) % 1.0 * height
            colour = _pick(self.colors, int(offset * 3))
            for step in range(5):
                ratio = step / 4.0
                draw.line([x, y, x - length * ratio, y + length * 0.55 * ratio],
                          fill=_light(colour, 1.6, int(180 * (1 - ratio))), width=2)
            draw.ellipse([x - 2, y - 2, x + 2, y + 2], fill=_light(colour, 2.0))


class Orbitas(_Scene):
    """Lunas girando alrededor de tres centros."""

    seed = 67

    def setup(self):
        self.centers = [(0.22, 0.5, 0.16), (0.5, 0.5, 0.22), (0.78, 0.5, 0.14)]
        self.moons = []
        for index, (cx, cy, radius) in enumerate(self.centers):
            for moon in range(3):
                self.moons.append((cx, cy, radius * (0.55 + 0.45 * moon),
                                   1.0 + float(moon), 0.3 * moon + index * 0.12,
                                   (index + moon) % 3))

    def draw(self, draw, phase):
        width, height = self.size
        for cx, cy, radius in self.centers:
            draw.ellipse([cx * width - radius * width, cy * height - radius * height * 0.9,
                          cx * width + radius * width, cy * height + radius * height * 0.9],
                         outline=_light(self.colors[2], 0.9, 45), width=1)
        for cx, cy, radius, speed, offset, colour_index in self.moons:
            angle = TAU * (phase * speed + offset)
            x = (cx + math.cos(angle) * radius) * width
            y = (cy + math.sin(angle) * radius * 0.9) * height
            colour = _pick(self.colors, colour_index)
            draw.ellipse([x - 5, y - 5, x + 5, y + 5], fill=_light(colour, 1.0, 70))
            draw.ellipse([x - 2, y - 2, x + 2, y + 2], fill=_light(colour, 1.9))


class Confeti(_Scene):
    """Papelitos que caen girando."""

    seed = 83

    def setup(self):
        self.pieces = [(self.random.random(), self.random.random(),
                        self.random.choice((1.0, 2.0)), self.random.uniform(2.0, 5.0),
                        self.random.choice((1.0, 2.0)), self.random.random()) for _ in range(26)]

    def draw(self, draw, phase):
        width, height = self.size
        for x0, y0, speed, size, spin, offset in self.pieces:
            y = ((y0 + phase * speed) % 1.0) * height
            x = (x0 + 0.05 * math.sin(TAU * (phase + offset))) * width
            angle = spin + TAU * phase * 2
            corners = []
            for dx, dy in ((-size, 0), (0, -size * 0.6), (size, 0), (0, size * 0.6)):
                corners.append((x + dx * math.cos(angle) - dy * math.sin(angle),
                                y + dx * math.sin(angle) + dy * math.cos(angle)))
            colour = _pick(self.colors, int(offset * 3))
            draw.polygon(corners, fill=_light(colour, 1.5, 220))
            draw.line(corners + [corners[0]], fill=_light(colour, 2.0, 255), width=1)


class Bokeh(_Scene):
    """Círculos grandes y difusos que se cruzan despacio."""

    seed = 97

    def setup(self):
        self.circles = [(self.random.random(), self.random.random(),
                         self.random.uniform(10, 22), self.random.uniform(0.05, 0.12),
                         self.random.random()) for _ in range(11)]

    def draw(self, draw, phase):
        width, height = self.size
        for x0, y0, radius, speed, offset in self.circles:
            x = (x0 + speed * math.sin(TAU * (phase + offset))) * width
            y = (y0 + 0.06 * math.cos(TAU * (phase * 2 + offset))) * height
            colour = _pick(self.colors, int(offset * 3))
            draw.ellipse([x - radius, y - radius, x + radius, y + radius],
                         fill=_light(colour, 0.8, 26))
            draw.ellipse([x - radius, y - radius, x + radius, y + radius],
                         outline=_light(colour, 1.2, 55), width=2)


class Malla(_Scene):
    """Rejilla que ondula como una tela."""

    seed = 113

    def setup(self):
        self.columns = 17
        self.rows = 7

    def draw(self, draw, phase):
        width, height = self.size
        points = []
        for column in range(self.columns):
            u = column / (self.columns - 1)
            line = []
            for row in range(self.rows):
                v = row / (self.rows - 1)
                x = u * width
                y = v * height + math.sin(TAU * (u * 1.6 + phase)) * height * 0.30
                line.append((x, y))
            points.append(line)
        for line in points:
            draw.line(line, fill=_light(self.colors[1], 1.5, 150), width=1)
        for row in range(self.rows):
            draw.line([points[column][row] for column in range(self.columns)],
                      fill=_light(self.colors[0], 1.4, 120), width=1)
        for column in range(self.columns):
            for row in range(self.rows):
                x, y = points[column][row]
                draw.ellipse([x - 1.6, y - 1.6, x + 1.6, y + 1.6],
                             fill=_light(self.colors[2], 2.0, 210))


class TunelLuz(_Scene):
    """Rayos que salen del centro y se abren y cierran."""

    seed = 127

    def setup(self):
        self.rays = 18

    def draw(self, draw, phase):
        width, height = self.size
        centre_x, centre_y = width * 0.5, height * 0.5
        spread = 0.55 + 0.45 * math.sin(TAU * phase)
        for index in range(self.rays):
            angle = TAU * (index / self.rays + phase)
            length = width * (0.45 + 0.35 * spread)
            x = centre_x + math.cos(angle) * length
            y = centre_y + math.sin(angle) * length
            colour = _pick(self.colors, index)
            glow = int(60 + 120 * spread)
            draw.line([centre_x, centre_y, x, y], fill=_light(colour, 1.4, glow), width=2)
        for ring in range(3):
            radius = width * (0.12 + 0.16 * ((ring / 3 + phase) % 1.0))
            draw.ellipse([centre_x - radius, centre_y - radius * 0.22,
                          centre_x + radius, centre_y + radius * 0.22],
                         outline=_light(self.colors[2], 1.3, 60), width=1)


class Anillos(_Scene):
    """Ondas que nacen en varios puntos y se expanden."""

    seed = 139

    def setup(self):
        self.sources = [(0.2, 0.5, 0.0), (0.55, 0.35, 0.35), (0.82, 0.65, 0.7)]

    def draw(self, draw, phase):
        width, height = self.size
        for cx, cy, delay in self.sources:
            for ring in range(3):
                ratio = (phase + delay + ring / 3.0) % 1.0
                radius = ratio * width * 0.22
                alpha = int(210 * (1 - ratio))
                if alpha <= 4:
                    continue
                draw.ellipse([cx * width - radius, cy * height - radius * 0.35,
                              cx * width + radius, cy * height + radius * 0.35],
                             outline=_light(self.colors[ring % 3], 1.5, alpha), width=2)


class Olas2D(_Scene):
    """Tres olas gruesas que se cruzan en altura."""

    seed = 151

    def setup(self):
        self.waves = [(0.0, 1.0, 1.0), (1.7, 0.7, -1.0), (3.1, 1.3, 2.0)]

    def draw(self, draw, phase):
        width, height = self.size
        steps = 42
        for index, (offset, amplitude, speed) in enumerate(self.waves):
            points = []
            for step in range(steps + 1):
                u = step / steps
                y = (0.5 + 0.3 * amplitude *
                     math.sin(TAU * (u * 1.6 + phase * speed) + offset)) * height
                points.append((u * width, y))
            colour = _pick(self.colors, index)
            draw.line(points, fill=_light(colour, 1.0, 60), width=5, joint="curve")
            draw.line(points, fill=_light(colour, 1.7, 190), width=2, joint="curve")


class Cuadros(_Scene):
    """Cuadrados girando en distintas profundidades."""

    seed = 167

    def setup(self):
        self.squares = [(self.random.random(), self.random.random(),
                         self.random.uniform(4, 11), self.random.uniform(-1.6, 1.6),
                         self.random.random()) for _ in range(14)]

    def draw(self, draw, phase):
        width, height = self.size
        for x0, y0, size, spin, offset in self.squares:
            x = (0.03 + x0 * 0.94 + 0.05 * math.sin(TAU * (phase + offset))) * width
            y = (y0 + 0.05 * math.sin(TAU * (phase * 2 + offset))) * height
            angle = spin * TAU * phase + offset * TAU
            corners = []
            for dx, dy in ((-size, -size), (size, -size), (size, size), (-size, size)):
                corners.append((x + dx * math.cos(angle) - dy * math.sin(angle),
                                y + dx * math.sin(angle) + dy * math.cos(angle)))
            colour = _pick(self.colors, int(offset * 3))
            draw.polygon(corners, outline=_light(colour, 1.6, 200))
            draw.line(corners + [corners[0]], fill=_light(colour, 2.0, 220), width=1)


class Torbellino(_Scene):
    """Espiral de puntos girando alrededor del centro."""

    seed = 179

    def setup(self):
        self.count = 40

    def draw(self, draw, phase):
        width, height = self.size
        centre_x, centre_y = width * 0.72, height * 0.5
        for index in range(self.count):
            ratio = index / self.count
            angle = TAU * (ratio * 2.2 - phase)
            radius = ratio * width * 0.30
            x = centre_x - (1 - ratio) * width * 0.42 + math.cos(angle) * radius
            y = centre_y + math.sin(angle) * radius * 0.75
            size = 1.2 + 2.2 * (1 - ratio)
            colour = _pick(self.colors, index)
            draw.ellipse([x - size * 2, y - size * 2, x + size * 2, y + size * 2],
                         fill=_light(colour, 1.5, int(40 + 120 * (1 - ratio))))


class Lluvia(_Scene):
    """Gotas verticales con estela."""

    seed = 191

    def setup(self):
        self.drops = [(self.random.random(), self.random.random(),
                       self.random.choice((1.0, 2.0)), self.random.uniform(6, 18),
                       self.random.random()) for _ in range(24)]

    def draw(self, draw, phase):
        width, height = self.size
        for x0, y0, speed, length, offset in self.drops:
            y = ((y0 + phase * speed) % 1.0) * (height + length) - length
            colour = _pick(self.colors, int(offset * 3))
            draw.line([x0 * width, y, x0 * width, y + length],
                      fill=_light(colour, 1.5, int(90 + 90 * offset)), width=1)
            draw.line([x0 * width, y + length * 0.7, x0 * width, y + length],
                      fill=_light(colour, 2.0, 220), width=2)


class Estrellas(_Scene):
    """Campo de estrellas que se desplaza en horizontal."""

    seed = 211

    def setup(self):
        self.stars = [(self.random.random(), self.random.random(),
                       self.random.choice((1.0, 2.0)), self.random.uniform(1.5, 3.4),
                       self.random.random()) for _ in range(26)]

    def draw(self, draw, phase):
        width, height = self.size
        for x0, y0, speed, size, offset in self.stars:
            x = ((x0 - phase * speed) % 1.0) * width
            twinkle = 0.5 + 0.5 * math.sin(TAU * (phase * 2 + offset))
            colour = _pick(self.colors, int(offset * 3))
            y = y0 * height
            draw.ellipse([x - size, y - size, x + size, y + size],
                         fill=_light(colour, 1.8, int(90 + 150 * twinkle)))


class OndasSonoras(_Scene):
    """Arcos concéntricos que salen del altavoz, como un vúmetro."""

    seed = 223

    def setup(self):
        self.arcs = [(self.random.random(), self.random.choice((1.0, 2.0)),
                      self.random.random()) for _ in range(7)]

    def draw(self, draw, phase):
        width, height = self.size
        centre_x, centre_y = width * 0.14, height / 2
        for offset, speed, hue in self.arcs:
            step = (phase * speed + offset) % 1.0
            radius = step * width * 0.95 + width * 0.05
            if radius < height * 0.12:
                continue
            fade = (1.0 - step) ** 1.4
            colour = _pick(self.colors, int(hue * 3))
            box = [centre_x - radius, centre_y - radius * 0.85,
                   centre_x + radius, centre_y + radius * 0.85]
            draw.arc(box, start=-62, end=62, fill=_light(colour, 1.6, int(210 * fade)),
                     width=max(1, int(1 + 2 * fade)))


class Rejilla(_Scene):
    """Rejilla vertical que se comprime y se abre."""

    seed = 229

    columns = 18

    def draw(self, draw, phase):
        width, height = self.size
        squeeze = 0.5 + 0.5 * math.cos(TAU * phase)
        for index in range(self.columns):
            base = index / max(1, self.columns - 1)
            x = base * width
            wave = 0.5 + 0.5 * math.sin(TAU * (phase * 2 + base))
            alpha = int(25 + 150 * wave * (0.45 + 0.55 * squeeze))
            colour = _pick(self.colors, index)
            draw.line([x, 0, x, height], fill=_light(colour, 1.6, alpha), width=1)


class ChispasViajeras(_Scene):
    """Chispas que cruzan la barra dejando rastro."""

    seed = 233

    def setup(self):
        self.sparks = [(self.random.random(), self.random.random(),
                        self.random.choice((1.0, 2.0)), self.random.uniform(9, 26),
                        self.random.random()) for _ in range(10)]

    def draw(self, draw, phase):
        width, height = self.size
        for x0, y0, speed, length, offset in self.sparks:
            x = ((x0 + phase * speed) % 1.0) * (width + length) - length
            y = y0 * height
            colour = _pick(self.colors, int(offset * 3))
            draw.line([x, y, x + length, y], fill=_light(colour, 1.5, 80), width=2)
            draw.line([x + length * 0.6, y, x + length, y],
                      fill=_light(colour, 2.0, 225), width=2)


class Petalos(_Scene):
    """Pétalos que caen girando sobre sí mismos."""

    seed = 239

    def setup(self):
        self.petals = [(self.random.random(), self.random.random(),
                        self.random.uniform(2.0, 4.2), self.random.choice((1.0, 2.0)),
                        self.random.random()) for _ in range(14)]

    def draw(self, draw, phase):
        width, height = self.size
        for x0, y0, size, speed, offset in self.petals:
            y = ((y0 + phase * speed) % 1.0) * (height + size * 2) - size
            x = (x0 + 0.05 * math.sin(TAU * (phase + offset))) * width
            tilt = 0.25 + 0.75 * abs(math.cos(TAU * (phase * 2 + offset)))
            colour = _pick(self.colors, int(offset * 3))
            draw.ellipse([x - size * tilt, y - size * 0.5, x + size * tilt, y + size * 0.5],
                         fill=_light(colour, 1.5, 140), outline=_light(colour, 2.0, 210))


class Hexagonos(_Scene):
    """Panal de hexágonos que late."""

    seed = 241

    def draw(self, draw, phase):
        width, height = self.size
        radius = max(3.0, height * 0.34)
        step = radius * 1.72
        for index in range(int(width / step) + 2):
            x = (index + 0.5) * step
            pulse = 0.5 + 0.5 * math.sin(TAU * (phase + index * 0.18))
            colour = _pick(self.colors, index)
            points = []
            for corner in range(6):
                angle = TAU * corner / 6 + TAU * 0.06 * pulse
                reach = radius * (0.68 + 0.32 * pulse)
                points.append((x + math.cos(angle) * reach,
                               height / 2 + math.sin(angle) * reach))
            draw.polygon(points, outline=_light(colour, 1.8, int(90 + 140 * pulse)))


class Plasma(_Scene):
    """Bandas de interferencia que se cruzan."""

    seed = 251

    def draw(self, draw, phase):
        width, height = self.size
        rows = max(2, int(height / 4))
        for row in range(rows):
            u = row / max(1, rows - 1)
            colour = _pick(self.colors, row)
            points = []
            for x in range(0, int(width) + 1, 5):
                frac = x / max(1.0, width)
                wobble = math.sin(TAU * (frac * 2 + phase + u)) * height * 0.14
                drift = math.sin(TAU * (phase * 2 + u * 1.5)) * height * 0.10
                points.append((x, u * height + wobble + drift))
            if len(points) > 1:
                draw.line(points, fill=_light(colour, 1.7, 165), width=2, joint="curve")


class Destellos(_Scene):
    """Estrellas de cuatro puntas que se encienden y se apagan."""

    seed = 257

    def setup(self):
        self.sparks = [(self.random.uniform(0.06, 0.94), self.random.uniform(0.12, 0.88),
                        self.random.choice((1.0, 2.0, 3.0)), self.random.random(),
                        self.random.uniform(3, 6)) for _ in range(10)]

    def draw(self, draw, phase):
        width, height = self.size
        for x0, y0, speed, offset, size in self.sparks:
            pulse = (0.5 + 0.5 * math.sin(TAU * (phase * speed + offset))) ** 6
            if pulse < 0.06:
                continue
            x, y = x0 * width, y0 * height
            reach = size * (0.4 + pulse)
            colour = _light(_pick(self.colors, int(offset * 3)), 2.0, int(235 * pulse))
            draw.line([x - reach, y, x + reach, y], fill=colour, width=1)
            draw.line([x, y - reach * 0.6, x, y + reach * 0.6], fill=colour, width=1)


class Cintas(_Scene):
    """Dos cintas onduladas que se cruzan."""

    seed = 263

    def draw(self, draw, phase):
        width, height = self.size
        for band in range(2):
            colour = _pick(self.colors, band * 2)
            spine = []
            for x in range(0, int(width) + 1, 6):
                frac = x / max(1.0, width)
                y = height * (0.34 + band * 0.30) + math.sin(
                    TAU * (frac + phase * (1 + band))) * height * 0.24
                spine.append((x, y))
            if len(spine) > 1:
                draw.line(spine, fill=_light(colour, 1.7, 205), width=2, joint="curve")
                draw.line([(x, y + height * 0.13) for x, y in spine],
                          fill=_light(colour, 1.2, 95), width=1)


class Rayos(_Scene):
    """Relámpagos que parpadean dentro de la barra."""

    seed = 269

    def setup(self):
        self.bolts = []
        for _ in range(3):
            x = self.random.uniform(0.15, 0.85)
            steps = [(x, 0.0)]
            for step in range(1, 5):
                x += self.random.uniform(-0.05, 0.05)
                steps.append((x, step / 4))
            self.bolts.append((steps, self.random.random(),
                               self.random.choice((1.0, 2.0, 3.0))))

    def draw(self, draw, phase):
        width, height = self.size
        for steps, offset, speed in self.bolts:
            pulse = (0.5 + 0.5 * math.sin(TAU * (phase * speed + offset))) ** 8
            if pulse < 0.09:
                continue
            points = [(x * width, u * height) for x, u in steps]
            colour = _light(_pick(self.colors, int(offset * 3)), 2.0, int(240 * pulse))
            draw.line(points, fill=colour, width=2)


class Cubos(_Scene):
    """Cubos que giran en fila sobre su eje."""

    seed = 271

    count = 8

    def draw(self, draw, phase):
        width, height = self.size
        size = max(3.0, height * 0.30)
        for index in range(self.count):
            base = (index + 0.5) / self.count
            x = base * width
            squash = 0.22 + 0.78 * abs(math.cos(TAU * (phase + base)))
            colour = _pick(self.colors, index)
            draw.rectangle([x - size * squash, height / 2 - size,
                            x + size * squash, height / 2 + size],
                           outline=_light(colour, 1.8, 200), width=1)
            draw.line([x, height / 2 - size, x, height / 2 + size],
                      fill=_light(colour, 1.2, 120), width=1)


class Espectro(_Scene):
    """Barras tipo ecualizador que suben y bajan."""

    seed = 277

    bars = 20

    def setup(self):
        self.phases = [self.random.random() for _ in range(self.bars)]

    def draw(self, draw, phase):
        width, height = self.size
        bar = width / self.bars
        for index in range(self.bars):
            level = 0.25 + 0.75 * (0.5 + 0.5 * math.sin(TAU * (phase * 2 + self.phases[index])))
            top = height - level * height * 0.92
            colour = _pick(self.colors, index)
            draw.rectangle([index * bar + 1, top, (index + 1) * bar - 1, height],
                           fill=_light(colour, 1.6, int(70 + 140 * level)))


class TunelCuadros(_Scene):
    """Cuadrados concéntricos que se acercan."""

    seed = 281

    rings = 6

    def draw(self, draw, phase):
        width, height = self.size
        centre_x, centre_y = width * 0.5, height * 0.5
        for index in range(self.rings):
            step = (index / self.rings + phase) % 1.0
            scale = 0.12 + step * 0.95
            colour = _pick(self.colors, index)
            half_w, half_h = width * 0.5 * scale, height * 0.5 * scale
            draw.rectangle([centre_x - half_w, centre_y - half_h,
                            centre_x + half_w, centre_y + half_h],
                           outline=_light(colour, 1.7, int(60 + 170 * (1 - step))), width=1)


class Nodos(_Scene):
    """Cadena de nodos que recorre una onda."""

    seed = 283

    count = 12

    def draw(self, draw, phase):
        width, height = self.size
        points = []
        for index in range(self.count):
            frac = index / max(1, self.count - 1)
            y = height * (0.5 + 0.28 * math.sin(TAU * (frac * 1.5 - phase)))
            points.append((frac * width, y))
        colour = _pick(self.colors, 0)
        if len(points) > 1:
            draw.line(points, fill=_light(colour, 1.4, 150), width=1, joint="curve")
        for index, (x, y) in enumerate(points):
            pulse = 0.5 + 0.5 * math.sin(TAU * (phase * 2 + index / self.count))
            radius = 1.4 + 1.0 * pulse
            draw.ellipse([x - radius, y - radius, x + radius, y + radius],
                         fill=_light(colour, 2.0, 235))


SCENES = {
    "particulas": Particulas,
    "burbujas": Burbujas,
    "constelacion": Constelacion,
    "meteoros": Meteoros,
    "orbitas": Orbitas,
    "confeti": Confeti,
    "bokeh": Bokeh,
    "malla": Malla,
    "tunel_luz": TunelLuz,
    "anillos": Anillos,
    "olas_2d": Olas2D,
    "cuadros": Cuadros,
    "torbellino": Torbellino,
    "lluvia": Lluvia,
    "estrellas": Estrellas,
    "ondas_sonoras": OndasSonoras,
    "rejilla": Rejilla,
    "chispas_viajeras": ChispasViajeras,
    "petalos": Petalos,
    "hexagonos": Hexagonos,
    "plasma": Plasma,
    "destellos": Destellos,
    "cintas": Cintas,
    "rayos": Rayos,
    "cubos": Cubos,
    "espectro": Espectro,
    "tunel_cuadros": TunelCuadros,
    "nodos": Nodos,
}


def frames(colors, size, pattern, count):
    """Fotogramas del efecto 2D, o None si el patrón no es una escena."""
    scene_class = SCENES.get(pattern)
    if scene_class is None:
        return None
    scene = scene_class(colors, size)
    return [scene.frame(index / count) for index in range(count)]
