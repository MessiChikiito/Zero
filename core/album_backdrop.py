"""Fondo animado del mini reproductor con los colores de la carátula."""

from __future__ import annotations

import ctypes
import math

from PIL import Image

TAU = math.tau
PATTERNS = (
    "particulas", "burbujas", "estrellas", "constelacion", "meteoros", "orbitas",
    "confeti", "bokeh", "malla", "tunel_luz", "anillos", "olas_2d", "cuadros",
    "torbellino", "lluvia", "ondas_sonoras", "rejilla", "chispas_viajeras", "petalos",
    "hexagonos", "plasma", "destellos", "cintas", "rayos", "cubos", "espectro",
    "tunel_cuadros", "nodos",
    "aurora", "onda", "barrido", "pulso", "diagonal", "latido", "marea", "cometa",
    "destello", "espiral", "rebote", "olas", "chispas", "neon", "cortina", "tunel",
    "vapor", "pendulo", "cascada", "giro", "eco", "velo", "parpadeo", "serpiente",
    "orbita", "triangulos", "rombos", "hexagonos_huecos", "estrellas_forma", "cruces",
    "engranajes", "arcos", "espirales", "cuadrados_huecos", "pentagonos", "octogonos",
    "flechas", "zigzag", "corazones", "hojas", "ondas_cuadradas", "ladrillos",
    "mosaico", "piramides", "orbes", "fijo",
)
DEFAULT_PATTERN = "aurora"
_VREFRESH = 116
EDGE_MIX = 0.2


def refresh_rate(handle=0):
    """Frecuencia real del monitor de esa ventana, en Hz (60 si no la informa)."""
    try:
        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        screen = user32.GetDC(handle or 0)
        if not screen:
            return 60
        try:
            value = gdi32.GetDeviceCaps(screen, _VREFRESH)
        finally:
            user32.ReleaseDC(handle or 0, screen)
        return value if 24 <= value <= 360 else 60
    except (AttributeError, OSError):
        return 60


def taskbar_color(rect):
    """Color medio de la barra de tareas, para fundir la tarjeta con ella."""
    try:
        from PIL import ImageGrab

        with ImageGrab.grab(bbox=rect, all_screens=True) as shot:
            with shot.convert("RGB").resize((1, 1), Image.Resampling.BOX) as flat:
                return flat.getpixel((0, 0))
    except Exception:
        return (32, 32, 32)


def _clamp(value):
    return 0 if value < 0 else 255 if value > 255 else int(value)


def _prepare(color):
    """Conserva el tono del álbum con más saturación y brillo bajo (texto claro)."""
    import colorsys

    red, green, blue = (channel / 255 for channel in color)
    hue, saturation, value = colorsys.rgb_to_hsv(red, green, blue)
    saturation = min(1.0, saturation * 1.45)
    value = min(0.46, max(0.18, value))
    return tuple(_clamp(round(channel * 255))
                 for channel in colorsys.hsv_to_rgb(hue, saturation, value))


def _mix(a, b, t):
    return tuple(_clamp(x + (y - x) * t) for x, y in zip(a, b))


def _tint(color, factor):
    return tuple(_clamp(channel * factor) for channel in color)


def dominant_colors(image, count=3):
    """Dos o tres colores representativos de la carátula, oscurecidos para texto claro."""
    try:
        with image.convert("RGB") as rgb:
            small = rgb.resize((32, 32), Image.Resampling.BOX)
            quantized = small.quantize(colors=max(2, count), method=Image.Quantize.MEDIANCUT)
            palette = quantized.getpalette() or []
            ranked = sorted(quantized.getcolors() or [], key=lambda item: item[0], reverse=True)
            colors = []
            for _, index in ranked[:count]:
                rgb_tuple = tuple(palette[index * 3:index * 3 + 3])
                if len(rgb_tuple) == 3:
                    colors.append(rgb_tuple)
    except (ValueError, OSError, AttributeError):
        colors = []
    if not colors:
        colors = [(32, 62, 66), (17, 24, 24)]
    while len(colors) < 2:
        colors.append(colors[0])
    colors = [_prepare(color) for color in colors[:3]]
    # Una carátula de un solo tono daría un fondo plano: se añaden variantes.
    if len({tuple(color) for color in colors}) < 2:
        base = colors[0]
        lighter = tuple(_clamp(channel * 1.9 + 18) for channel in base)
        darker = tuple(_clamp(channel * 0.45) for channel in base)
        colors = [base, lighter, darker]
    return colors


def _mix3(colors, t):
    """Recorre los colores del álbum con un valor entre 0 y 1."""
    t = 0.0 if t < 0 else 1.0 if t > 1 else t
    first = colors[0] if colors else (32, 62, 66)
    second = colors[1] if len(colors) > 1 else first
    third = colors[2] if len(colors) > 2 else second
    if t <= 0.5:
        return _mix(first, second, t * 2)
    return _mix(second, third, (t - 0.5) * 2)


def _palette(colors):
    """Los motivos mezclan tres tonos: un álbum de uno o dos colores necesita más."""
    palette = [tuple(color) for color in colors] if colors else []
    if not palette:
        return [(32, 62, 66), (17, 24, 24), (24, 43, 45)]
    if len(palette) == 1:
        palette = [palette[0], _tint(palette[0], 1.6), _tint(palette[0], 0.5)]
    while len(palette) < 3:
        palette.append(_mix(palette[0], palette[1], 0.5))
    return palette[:3]


def _glow(u, center, width):
    return math.exp(-(((u - center) / max(0.02, width)) ** 2))


def _glints(u, phase, count=5, width=0.035):
    return max(_glow(u, (index / count + phase) % 1.0, width) for index in range(count))


def _tri(value):
    """Onda triangular 0..1..0, continua y con esquinas."""
    pos = value % 1.0
    return 1.0 - abs(1.0 - 2.0 * pos)


# Motivos de movimiento: devuelven (recorrido de color 0..1, brillo).
# La fase entra siempre en múltiplos enteros para que el bucle cierre igual.
_MOTIFS = {
    "latido": lambda u, p: (0.5, 0.62 + 0.85 * (0.5 + 0.5 * math.sin(TAU * p)) ** 5),
    "marea": lambda u, p: (0.5 + 0.48 * math.sin(TAU * (u * 0.75 + p)), 0.98),
    "cometa": lambda u, p: (0.5 + 0.5 * _glow(u, (0.5 - 0.5 * math.cos(TAU * p)) % 1.0, 0.2), 1.12),
    "destello": lambda u, p: (0.5 + 0.45 * math.sin(TAU * (u * 1.5 + p)),
                              0.7 + 1.15 * _glow(u, 0.5 + 0.5 * math.cos(TAU * p), 0.1)),
    "espiral": lambda u, p: (0.5 + 0.5 * math.sin(TAU * (u * 2.0 + p)),
                             0.9 + 0.22 * math.sin(TAU * (u + p * 2))),
    "rebote": lambda u, p: (_tri(u * 1.5 + p), 0.78 + 0.5 * _tri(u * 3 - p)),
    "olas": lambda u, p: (0.5 + 0.26 * math.sin(TAU * (u * 3 + p))
                          + 0.26 * math.sin(TAU * (u * 1.5 - p)), 1.0),
    "chispas": lambda u, p: (0.42, 0.72 + 1.0 * _glints(u, p)),
    "neon": lambda u, p: (0.5 + 0.5 * math.sin(TAU * (u * 0.5 + p)),
                          1.0 + 0.45 * math.sin(TAU * p)),
    "cortina": lambda u, p: (0.5 + 0.5 * math.sin(TAU * (u * 7 + p)), 0.95),
    "tunel": lambda u, p: (0.5 + 0.5 * math.sin(TAU * (u * u * 2 + u + p)), 1.0),
    "vapor": lambda u, p: (0.5 + 0.3 * math.sin(TAU * (u * 2 + p))
                           * math.sin(TAU * (u * 5 - p * 2)), 0.95),
    "pendulo": lambda u, p: (0.5 + 0.3 * math.sin(TAU * p),
                             0.62 + 0.75 * (1.0 - abs(u - (0.5 + 0.45 * math.sin(TAU * p))))),
    "cascada": lambda u, p: (0.5 + 0.5 * math.sin(TAU * (u * 1.3 + p)),
                             0.9 + 0.25 * math.sin(TAU * (u * 3 + p))),
    "giro": lambda u, p: ((0.5 + 0.5 * math.sin(TAU * (p + u * 0.25))) * 0.6 + 0.2, 1.0),
    "eco": lambda u, p: (0.6, 0.78 + 0.85 * _glow(u, 0.5 - 0.4 * math.cos(TAU * p), 0.08)
                         + 0.45 * _glow(u, 0.5 - 0.4 * math.cos(TAU * p) + 0.13, 0.08)),
    "velo": lambda u, p: (0.5 + 0.5 * math.sin(TAU * (u * 4 - p)),
                          0.8 + 0.35 * math.sin(TAU * (u + p))),
    "parpadeo": lambda u, p: (0.35, 0.55 + 0.6 * (0.5 + 0.5 * math.sin(TAU * p * 2))),
    "serpiente": lambda u, p: (0.5 + 0.5 * math.sin(TAU * (u * 2 + p)),
                               0.75 + 1.05 * _glow(u, 0.5 + 0.45 * math.sin(TAU * p), 0.26)),
    "orbita": lambda u, p: (0.5 + 0.22 * math.cos(TAU * p),
                            0.7 + 1.05 * _glow(u, 0.5 + 0.5 * math.sin(TAU * p),
                                               0.12 + 0.08 * math.cos(TAU * p))),
}


def _color_at(colors, u, phase, pattern):
    first = colors[0]
    second = colors[1] if len(colors) > 1 else colors[0]
    third = colors[2] if len(colors) > 2 else second
    if pattern == "onda":
        wave = 0.5 + 0.5 * math.sin(TAU * (u * 3.2 + phase))
        return _mix(first, second, wave)
    if pattern == "barrido":
        base = _mix(first, third, 0.35)
        # Ida y vuelta: al cerrar el bucle el brillo está donde empezó.
        center = 0.5 - 0.5 * math.cos(TAU * phase)
        glow = math.exp(-(((u - center) / 0.16) ** 2))
        return _mix(base, _tint(second, 1.35), min(1.0, glow))
    if pattern == "pulso":
        breath = 0.5 + 0.5 * math.sin(TAU * phase)
        base = _mix(first, second, 0.5 + 0.25 * math.sin(TAU * u))
        return _tint(base, 0.72 + 0.55 * breath)
    if pattern == "diagonal":
        band = 0.5 + 0.5 * math.sin(TAU * ((u * 2.4 + phase) % 1.0))
        glow = band ** 6
        return _mix(_mix(first, third, 0.3), _tint(second, 1.5), glow)
    if pattern == "fijo":
        return _mix(first, second, u)
    motif = _MOTIFS.get(pattern)
    if motif is not None:
        travel, gain = motif(u, phase)
        return _tint(_mix3(colors, travel), gain)
    left = 0.5 + 0.5 * math.sin(TAU * (u * 1.15 - phase))
    # La fase entra en múltiplos enteros: si no, el bucle da un salto al cerrar.
    right = 0.5 + 0.5 * math.sin(TAU * (u * 0.7 - phase * 2.0) + 1.7)
    return _mix(_mix(first, second, left), third, right * 0.55)


def _edge_weight(u):
    """0 en el centro y 1 en los extremos: ahí el fondo se funde con la barra."""
    if u < 0.30:
        return (0.30 - u) / 0.30
    if u > 0.78:
        return (u - 0.78) / 0.22
    return 0.0


def palette_colors(colors):
    """Colores de interfaz (carril, avance) derivados del álbum."""
    first = colors[0] if colors else (32, 62, 66)
    second = colors[1] if len(colors) > 1 else first
    track = _mix(first, (10, 12, 14), 0.55)
    progress = _tint(second, 1.5)
    return track, progress


def _wing_ends(frame, left, right, strength):
    """Columnas de los extremos estiradas y con el alfa cayendo hacia fuera."""
    rgb = frame.convert("RGB")
    width, height = rgb.size
    ends = []
    for amount, box, side in ((left, (0, 0, 1, height), "left"),
                              (right, (width - 1, 0, width, height), "right")):
        if amount < 2:
            ends.append(None)
            continue
        wing = rgb.crop(box).resize((amount, height), Image.Resampling.NEAREST)
        wing.putalpha(feather_alpha(amount, height, strength, side, ramp="smooth"))
        ends.append(wing)
    return ends


def wings(frame, feather, strength=1.0, strip_width=None, *, feather_right=None):
    """Franja única: degradado izquierdo + hueco transparente + degradado derecho.

    El hueco queda con alfa 0, así que la tarjeta se ve a través y los clics
    también pasan: solo se pinta el fundido de los extremos. Los dos lados se
    pueden medir por separado para no salirse del monitor.
    """
    left = max(0, int(feather))
    right = left if feather_right is None else max(0, int(feather_right))
    width, height = frame.size
    strip_width = width if strip_width is None else int(strip_width)
    image = Image.new("RGBA", (left + strip_width + right, height), (0, 0, 0, 0))
    for wing, offset in zip(_wing_ends(frame, left, right, strength),
                            (0, left + strip_width)):
        if wing is not None:
            image.paste(wing, (offset, 0))
    return image


def wings_bytes(frame, feather, strength=1.0, strip_width=None, *, feather_right=None):
    """Como wings() pero ya en BGRA premultiplicado: no hay que procesar el hueco.

    Ahorra el 80 % del trabajo por fotograma, que es lo que se nota a 100 Hz.
    """
    from core.layered_window import premultiplied

    left = max(0, int(feather))
    right = left if feather_right is None else max(0, int(feather_right))
    width, height = frame.size
    strip_width = width if strip_width is None else int(strip_width)
    total = left + strip_width + right
    stride = total * 4
    buffer = bytearray(total * height * 4)
    for wing, offset in zip(_wing_ends(frame, left, right, strength),
                            (0, left + strip_width)):
        if wing is None:
            continue
        raw = premultiplied(wing)
        width = wing.width * 4
        for row in range(height):
            start = row * stride + offset * 4
            buffer[start:start + width] = raw[row * width:(row + 1) * width]
    return bytes(buffer)


def feather_edges(frame, width):
    """Franjas que continúan el borde de la tarjeta hacia fuera, con el mismo color."""
    width = max(2, int(width))
    rgb = frame.convert("RGB")
    frame_width, height = rgb.size
    left = rgb.crop((0, 0, 1, height)).resize((width, height), Image.Resampling.NEAREST)
    right = rgb.crop((frame_width - 1, 0, frame_width, height)).resize(
        (width, height), Image.Resampling.NEAREST)
    return left, right


def feather_alpha(width, height, strength, side="left", exponent=1.8, ramp="pow"):
    """Degradado de alfa: opaco junto a la tarjeta y transparente hacia fuera."""
    width, height = max(2, int(width)), max(1, int(height))
    strength = min(1.0, max(0.0, float(strength)))
    values = []
    for index in range(width):
        t = index / (width - 1)
        if ramp == "smooth":
            t = t * t * (3.0 - 2.0 * t)
        else:
            t = t ** exponent
        values.append(int(round(255 * strength * t)))
    ramp_image = Image.new("L", (width, 1))
    ramp_image.putdata(values)
    if side == "right":
        ramp_image = ramp_image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    return ramp_image.resize((width, height), Image.Resampling.NEAREST)


def _scrim(u):
    """Oscurece suavemente la zona del texto para que siempre se lea."""
    distance = abs(u - 0.39) / 0.34
    if distance >= 1:
        return 1.0
    return 0.74 + 0.26 * distance * distance


def frame_image(colors, size, phase, pattern, edge=(32, 32, 32), mix=None):
    """Degradado del fondo para esa fase.

    `mix` es cuánto se funde el borde con el color de la barra de tareas; 0 deja
    el cuadro de un solo tono de lado a lado (sin la banda de los extremos).
    """
    width, height = size
    colors = _palette(colors)
    mix = 0.0 if mix is None else max(0.0, min(1.0, float(mix)))
    columns = max(32, width // 4)
    strip = Image.new("RGB", (columns, 3))
    pixels = strip.load()
    for x in range(columns):
        u = x / (columns - 1)
        base = _color_at(colors, u, phase, pattern)
        base = _tint(base, _scrim(u))
        # El borde conserva parte del color del álbum: el degradado de alfa que
        # pinta la tarjeta fuera de sí misma es el que se encarga del fundido.
        weight = _edge_weight(u) * mix
        top = _mix(_tint(base, 1.18), _tint(edge, 1.15), weight)
        middle = _mix(base, edge, weight)
        bottom = _mix(_tint(base, 0.78), _tint(edge, 0.9), weight)
        pixels[x, 0] = top
        pixels[x, 1] = middle
        pixels[x, 2] = bottom
    return strip.resize((width, height), Image.Resampling.BILINEAR)


def scene(colors, size, pattern, mix=0.0, feather=False):
    """Escena 2D del patrón para dibujar fotogramas al vuelo, o None."""
    from core import effects

    return effects.scene(colors, size, pattern, mix, feather)


def frames(colors, size, pattern=DEFAULT_PATTERN, count=60, edge=(32, 32, 32), mix=None,
           feather=True):
    """Fotogramas de un bucle perfecto; se reproducen a los fps del monitor."""
    pattern = pattern if pattern in PATTERNS else DEFAULT_PATTERN
    colors = _palette(colors)
    from core import effects

    scene = effects.frames(colors, size, pattern, count, mix, feather)
    if scene is not None:
        return scene
    return [frame_image(colors, size, index / count, pattern, edge, mix)
            for index in range(count)]
