"""Marco y bordes pasivos para el panel de voz."""

from __future__ import annotations

import math
import os
import tkinter as tk
from functools import lru_cache
from itertools import islice

from PIL import Image, ImageDraw, ImageFont, ImageTk

from core.hud_settings import DISPLAY_PREFIX, PANEL_HEIGHT, PANEL_WIDTH, panel_height
from core.ui_layout import mark_tool_window
from core.ui_theme import hud_color


TRANSPARENT = "#ff00ff"
TEXT_QUALITY = 3
PLAYBACK_BAR_COUNT = 15


def visible_color(color):
    # Conserva la paleta incluso si un color personalizado coincide con la clave de transparencia.
    return "#ff01ff" if color.casefold() == TRANSPARENT else color


def blend(base, accent, amount):
    return "#" + "".join(
        f"{round(int(base[i:i + 2], 16) * (1 - amount) + int(accent[i:i + 2], 16) * amount):02x}"
        for i in (1, 3, 5)
    )


def passive_window(window):
    if os.name != "nt":
        return None
    import win32con
    import win32gui

    window.attributes("-transparentcolor", TRANSPARENT)
    window.update_idletasks()
    handle = win32gui.GetAncestor(window.winfo_id(), win32con.GA_ROOT)
    style = win32gui.GetWindowLong(handle, win32con.GWL_EXSTYLE)
    win32gui.SetWindowLong(
        handle, win32con.GWL_EXSTYLE,
        style | win32con.WS_EX_LAYERED | win32con.WS_EX_TRANSPARENT | win32con.WS_EX_NOACTIVATE,
    )
    return handle


def _foreground_monitor_info():
    if os.name != "nt":
        return None
    import pywintypes
    import win32api
    import win32con
    import win32gui

    try:
        active = win32gui.GetForegroundWindow()
        if active:
            monitor = win32api.MonitorFromWindow(active, win32con.MONITOR_DEFAULTTONEAREST)
            return win32api.GetMonitorInfo(monitor)
    except pywintypes.error:
        pass
    return None


def wake_allowed_on_monitor(target):
    if target == "any":
        return True
    monitor = _foreground_monitor_info()
    return bool(monitor and (monitor["Flags"] & 1 if target == "primary" else monitor["Device"] == target))


def monitor_bounds(window, target="active"):
    if os.name == "nt":
        import pywintypes
        import win32api
        import win32con

        try:
            if target not in {"active", "primary"}:
                for monitor, _, bounds in win32api.EnumDisplayMonitors():
                    if win32api.GetMonitorInfo(monitor)["Device"] == target:
                        return bounds
            if target == "primary":
                monitor = win32api.MonitorFromPoint((0, 0), win32con.MONITOR_DEFAULTTOPRIMARY)
                return win32api.GetMonitorInfo(monitor)["Monitor"]
            active = _foreground_monitor_info()
            if active is not None:
                return active["Monitor"]
            monitor = win32api.MonitorFromPoint((0, 0), win32con.MONITOR_DEFAULTTOPRIMARY)
            return win32api.GetMonitorInfo(monitor)["Monitor"]
        except pywintypes.error:
            pass
    return 0, 0, window.winfo_screenwidth(), window.winfo_screenheight()


def monitor_choices():
    choices = {"active": "Monitor activo", "primary": "Monitor principal"}
    if os.name == "nt":
        import pywintypes
        import win32api

        try:
            for monitor, _, (left, top, right, bottom) in win32api.EnumDisplayMonitors():
                name = win32api.GetMonitorInfo(monitor)["Device"]
                number = name.removeprefix(DISPLAY_PREFIX)
                choices[name] = f"Pantalla {number} · {right - left} × {bottom - top}"
        except pywintypes.error:
            pass
    return choices


def place_window(window, handle, x, y, size=None):
    if handle is not None:
        import win32con
        import win32gui

        width, height = size or (0, 0)
        flags = win32con.SWP_NOACTIVATE | win32con.SWP_NOZORDER
        if size is None:
            flags |= win32con.SWP_NOSIZE
        win32gui.SetWindowPos(handle, 0, round(x), y, width, height, flags)
    else:
        dimensions = f"{size[0]}x{size[1]}" if size else ""
        window.geometry(f"{dimensions}{round(x):+d}{y:+d}")


class VisorProjection:
    """Proyecta la superficie del panel con inclinación y cantos curvos."""

    def __init__(self, width=PANEL_WIDTH, height=PANEL_HEIGHT, *, scale=1.0, tilt=100, curve=100):
        self.width, self.height = width, height
        self.scale = scale
        self.tilt = tilt / 100
        self.curve = curve * 0.00055

    def _vertical_limits(self, x):
        position = x / self.width
        direction = position if self.tilt >= 0 else 1 - position
        top = abs(self.tilt) * 36 * (1 - direction)
        bottom = self.height - abs(self.tilt) * 13 * direction
        return top, bottom

    def point(self, x, y):
        u, v = 2 * x / self.width - 1, 2 * y / self.height - 1
        lens = (1 + self.curve) / (1 + self.curve * (u * u + v * v))
        x, y = (1 + u * lens) * self.width / 2, (1 + v * lens) * self.height / 2
        top, bottom = self._vertical_limits(x)
        return self.scale * x, self.scale * (top + (bottom - top) * y / self.height)

    def unproject(self, x, y):
        x, y = x / self.scale, y / self.scale
        top, bottom = self._vertical_limits(x)
        u, v = 2 * x / self.width - 1, 2 * (y - top) / (bottom - top) - 1
        # Inversa de la lente radial. El recorte rectangular puede incluir puntos fuera del visor.
        base = 1 + self.curve
        root = math.sqrt(max(0, base * base - 4 * self.curve * (u * u + v * v)))
        lens = 2 / (base + root)
        return (1 + u * lens) * self.width / 2, (1 + v * lens) * self.height / 2

    def path(self, coordinates, *, closed=False):
        points = list(zip(coordinates[::2], coordinates[1::2]))
        if closed:
            points.append(points[0])
        projected = []
        for (x1, y1), (x2, y2) in zip(points, points[1:]):
            parts = max(1, math.ceil(math.hypot(x2 - x1, y2 - y1) / 12))
            for step in range(parts):
                progress = step / parts
                projected.extend(self.point(x1 + (x2 - x1) * progress, y1 + (y2 - y1) * progress))
        return (*projected, *self.point(*points[-1]))

    def image_mesh(self, x, y, width, height, quality):
        border = self.path((x, y, x + width, y, x + width, y + height, x, y + height), closed=True)
        left, top = math.floor(min(border[::2])) - 1, math.floor(min(border[1::2])) - 1
        right, bottom = math.ceil(max(border[::2])) + 1, math.ceil(max(border[1::2])) + 1
        columns = [*range(left, right, 8), right]
        rows = [*range(top, bottom, 8), bottom]
        vertices = [[self.unproject(px, py) for px in columns] for py in rows]
        mesh = []
        for row, (y1, y2) in enumerate(zip(rows, rows[1:])):
            for col, (x1, x2) in enumerate(zip(columns, columns[1:])):
                destination = (x1 - left, y1 - top, x2 - left, y2 - top)
                corners = (vertices[row][col], vertices[row + 1][col],
                           vertices[row + 1][col + 1], vertices[row][col + 1])
                source = tuple(value * quality for px, py in corners for value in (px - x, py - y))
                mesh.append((tuple(value * quality for value in destination), source))
        return (left, top), (right - left, bottom - top), mesh


class ProjectedImage:
    def __init__(self, canvas, visor, bounds, tags, *, quality=1):
        _, _, width, height = bounds
        origin, self.size, self.mesh = visor.image_mesh(*bounds, quality)
        self.source_size = width * quality, height * quality
        self.warp_size = tuple(length * quality for length in self.size)
        self.photo = ImageTk.PhotoImage(Image.new("RGBA", self.size), master=canvas)
        self.item = canvas.create_image(*origin, image=self.photo, anchor="nw", tags=tags)

    def draw(self, image):
        warped = image.transform(self.warp_size, Image.Transform.MESH, self.mesh, Image.Resampling.BICUBIC)
        if warped.size != self.size:
            warped = warped.resize(self.size, Image.Resampling.LANCZOS)
        self.photo.paste(warped)


@lru_cache(maxsize=48)
def _hud_font(role, size):
    filenames = {
        "label": ("consolab.ttf", "DejaVuSansMono-Bold.ttf"),
        "title": ("bahnschrift.ttf", "DejaVuSans-Bold.ttf"),
        "message": ("segoeui.ttf", "DejaVuSans.ttf"),
        "symbol": ("seguisym.ttf", "DejaVuSans.ttf"),
    }
    for filename in filenames[role]:
        try:
            font = ImageFont.truetype(filename, round(size * TEXT_QUALITY))
        except OSError:
            continue
        if filename == "bahnschrift.ttf" and b"SemiBold" in font.get_variation_names():
            font.set_variation_by_name("SemiBold")
        return font
    return ImageFont.load_default(round(size * TEXT_QUALITY))


def _wrap_lines(text, font, width):
    for paragraph in text.splitlines():
        line = ""
        for word in paragraph.split():
            candidate = f"{line} {word}" if line else word
            if font.getlength(candidate) <= width:
                line = candidate
                continue
            if line:
                yield line
                line = ""
            if font.getlength(word) <= width:
                line = word
                continue
            for character in word:
                if line and font.getlength(line + character) > width:
                    yield line
                    line = ""
                line += character
        yield line


def _visible_lines(text, font, width, limit):
    if limit <= 0:
        return []
    lines = list(islice(_wrap_lines(text, font, width), limit + 1))
    if len(lines) > limit:
        lines.pop()
        last = lines[-1]
        while last and font.getlength(last + "…") > width:
            last = last[:-1].rstrip()
        lines[-1] = last + "…"
    return lines


def frame_outline(projection):
    width, height = projection.width, projection.height
    outline = (3, 13, 13, 3, width - 13, 3, width - 3, 13,
               width - 3, height - 13, width - 13, height - 3, 13, height - 3, 3, height - 13)
    return projection.path(outline, closed=True)


class VoicePanelView:
    """Dibuja el mismo cuadro en el indicador de voz y en su editor."""

    TAG = "voice-panel"
    ART_SIZE = (122, 91)
    SYMBOLS = {"question": "?", "success": "✓", "error": "!", "result": "→"}

    def __init__(self, canvas):
        self.canvas = canvas
        self._design = None
        self._origin = (0, 0)
        self._palette = None
        self.art = None

    def configure(self, settings, palette, scale, *, backdrop=None, opacity=1.0):
        scale = max(0.05, scale)
        self._palette = palette
        panel = hud_color(palette, "HUD_PANEL")
        border = hud_color(palette, "HUD_BORDER")
        signal = hud_color(palette, "HUD_SIGNAL")
        text = hud_color(palette, "HUD_TEXT")
        muted = hud_color(palette, "HUD_MUTED")
        design = (scale, settings.tilt_pct, settings.curve_pct, settings.show_figure,
                  panel, border, signal, text, muted, backdrop, opacity)
        if design == self._design:
            return
        self._design = design
        self._origin = (0, 0)
        self.backdrop = backdrop
        self.opacity = opacity
        self._text_color = self.tint(text)
        self._muted_color = self.tint(muted)
        self._caption_text = None
        self._symbol = ""
        self._glyph_appearance = None
        canvas = self.canvas
        canvas.delete(self.TAG)
        visor = VisorProjection(height=panel_height(settings), scale=scale,
                                tilt=settings.tilt_pct, curve=settings.curve_pct)
        tags = self.TAG
        self.frame_fill = visible_color(self.tint(panel))
        self.frame_stroke = visible_color(self.tint(border))
        self._default_outline = frame_outline(visor)
        self.frame = canvas.create_polygon(*self._default_outline, fill=self.frame_fill,
                                           outline=self.frame_stroke, width=1, tags=tags)
        # Al desplegar multimedia, los laterales del visor llegan rectos hasta la unión.
        width, height = visor.width, visor.height
        shoulders = visor.path((3, height - 18, 3, 13, 13, 3, width - 13, 3,
                                width - 3, 13, width - 3, height - 18))
        left, right = round(shoulders[0]), round(shoulders[-2])
        seam = max(1, round(height * scale) - 1)
        self.media_join = left, seam, right - left + 1
        self._media_outline = (left, seam, *shoulders, right, seam)
        self._media_attached = False
        self.edge = canvas.create_polygon(*visor.path((29, 25, 32, 25, 32, 41, 29, 41), closed=True),
                                          fill=self.tint(signal), tags=tags)
        self._header = ProjectedImage(canvas, visor, (40, 21, 112, 24), tags, quality=TEXT_QUALITY)
        header = Image.new("RGBA", self._header.source_size)
        ImageDraw.Draw(header).text((TEXT_QUALITY, header.height / 2), "ZERO / VOZ", anchor="lm",
                                    font=_hud_font("label", 14), fill=self._text_color)
        self._header.draw(header)
        border = self.tint(border)
        canvas.create_line(*visor.path((29, 49, 443, 49)), fill=border, tags=tags)

        self.art = None
        self.glyph = None
        text_x = 169 if settings.show_figure else 33
        if settings.show_figure:
            art_width, art_height = self.ART_SIZE
            art_x = 30
            art_y = 57 + (visor.height - PANEL_HEIGHT) // 2
            art_right, art_bottom = art_x + art_width, art_y + art_height
            self.art = ProjectedImage(canvas, visor, (art_x, art_y, art_width, art_height), tags)
            canvas.create_polygon(*visor.path((art_x, art_y, art_right, art_y, art_right, art_bottom,
                                               art_x, art_bottom), closed=True), fill="", outline=border, tags=tags)
            symbol_box = (art_x + (art_width - 44) // 2, art_y + (art_height - 44) // 2, 44, 44)
            self.glyph = ProjectedImage(canvas, visor, symbol_box, tags, quality=TEXT_QUALITY)
            canvas.itemconfigure(self.glyph.item, state="hidden")
        self.caption = ProjectedImage(canvas, visor, (text_x, 55, 443 - text_x, visor.height - 79), tags,
                                      quality=TEXT_QUALITY)
        self._playback_geometry = visor, text_x + 2, 146 + (visor.height - PANEL_HEIGHT) // 2
        self._playback_panel = panel
        self.playback_bars = [
            canvas.create_polygon(0, 0, 0, 0, 0, 0, state="hidden", tags=tags)
            for _ in range(PLAYBACK_BAR_COUNT)
        ]

    def set_media_attached(self, attached):
        if attached != self._media_attached:
            outline = self._media_outline if attached else self._default_outline
            self.canvas.coords(self.frame, *outline)
            self._media_attached = attached

    def set_playback_peaks(self, peaks, accent=None):
        if peaks is None:
            for bar in self.playback_bars:
                self.canvas.itemconfigure(bar, state="hidden")
            return
        visor, x, baseline = self._playback_geometry
        offset_x, offset_y = self._origin
        idle = self.tint(blend(self._playback_panel, accent, 0.35))
        active = self.tint(accent)
        for bar, peak in zip(self.playback_bars, peaks):
            top = baseline - max(2, 22 * peak ** 0.43)
            points = visor.path((x, top, x + 6, top, x + 6, baseline, x, baseline), closed=True)
            self.canvas.coords(bar, *(value + (offset_y if index % 2 else offset_x)
                                      for index, value in enumerate(points)))
            self.canvas.itemconfigure(bar, state="normal", fill=active if peak else idle)
            x += 11

    def tint(self, color):
        return blend(self.backdrop, color, self.opacity) if self.backdrop else color

    def move(self, x, y):
        before_x, before_y = self._origin
        self.canvas.move(self.TAG, x - before_x, y - before_y)
        self._origin = x, y

    def set_state(self, status, message, mode):
        self._symbol = self.SYMBOLS.get(mode, "")
        if (status, message) != self._caption_text:
            self._draw_caption(status, message)
            self._caption_text = status, message

    def _draw_caption(self, status, message):
        image = Image.new("RGBA", self.caption.source_size)
        draw = ImageDraw.Draw(image)
        title_font, message_font = _hud_font("title", 23), _hud_font("message", 15)
        title_height, message_height = sum(title_font.getmetrics()), sum(message_font.getmetrics())
        gap = 5 * TEXT_QUALITY if status and message else 0
        side = 2 * TEXT_QUALITY
        width = image.width - 2 * side
        reserve = 2 * message_height if message else 0
        title_limit = min(3, (image.height - gap - reserve) // title_height)
        title_lines = _visible_lines(status, title_font, width, title_limit)
        title_space = len(title_lines) * title_height + gap
        message_lines = _visible_lines(message, message_font, width, (image.height - title_space) // message_height)
        content_height = title_space + len(message_lines) * message_height
        y = (image.height - content_height) * 0.45
        for lines, font, line_height, color, padding in (
            (title_lines, title_font, title_height, self._text_color, gap),
            (message_lines, message_font, message_height, self._muted_color, 0),
        ):
            ascent, _ = font.getmetrics()
            for line in lines:
                draw.text((side, y + ascent), line, font=font, fill=color, anchor="ls")
                y += line_height
            y += padding
        self.caption.draw(image)

    def paint_figure(self, style, phase, level, mix, glyph_color):
        if self.art is None:
            return
        from core.voice_animation import BACKDROP, render

        figure_backdrop = BACKDROP
        if self._palette:
            figure_backdrop = (self._palette.get("FIGURE_BACKDROP")
                               or hud_color(self._palette, "HUD_PANEL") or BACKDROP)
        canvas = self.canvas
        if mix < 1:
            frame = render(style, self.ART_SIZE, phase, level, self._palette)
            if mix > 0:
                width, height = self.ART_SIZE
                ratio = 1 - 0.76 * mix
                scaled = round(width * ratio), round(height * ratio)
                backdrop = Image.new("RGB", self.ART_SIZE, figure_backdrop)
                backdrop.paste(frame.resize(scaled, Image.Resampling.BICUBIC),
                               ((width - scaled[0]) // 2, (height - scaled[1]) // 2))
                frame = Image.blend(backdrop, Image.new("RGB", self.ART_SIZE, figure_backdrop), mix)
            if self.opacity < 1:
                frame = Image.blend(Image.new("RGB", self.ART_SIZE, self.backdrop), frame, self.opacity)
            self.art.draw(frame.convert("RGBA"))
        canvas.itemconfigure(self.art.item, state="hidden" if mix == 1 else "normal")
        visible = mix > 0 and bool(self._symbol)
        if visible:
            self._draw_symbol(round(10 + 19 * mix), self.tint(blend(figure_backdrop, glyph_color, mix)))
        canvas.itemconfigure(self.glyph.item, state="normal" if visible else "hidden")

    def _draw_symbol(self, size, color):
        appearance = self._symbol, size, color
        if appearance != self._glyph_appearance:
            image = Image.new("RGBA", self.glyph.source_size)
            ImageDraw.Draw(image).text((image.width / 2, image.height / 2), self._symbol, anchor="mm",
                                       font=_hud_font("symbol", size), fill=color)
            self.glyph.draw(image)
            self._glyph_appearance = appearance


def paint_voice_edge(canvas, edge, top, height, side, settings, color, *, scale=1.0, backdrop=None, tags=()):
    inset = settings.edge_inset * scale
    direction = 1 if side == 0 else -1
    margin, tip = edge + direction * inset, edge + direction * (inset + 27 * scale)
    gap = min(16 * scale, max(8 * scale, height / 80))
    bend = gap + 14 * scale
    path = (tip, top + gap, margin, top + bend, margin, top + height - bend, tip, top + height - gap)
    width, halo = settings.edge_width, settings.edge_glow
    strokes = [(width, color)]
    if halo:
        strokes[:0] = [(width + halo, blend("#040a0c", color, 0.24)),
                       (width + halo // 2, blend("#040a0c", color, 0.58))]
    for thickness, tint in strokes:
        if backdrop:
            tint = blend(backdrop, tint, settings.edge_opacity / 100)
        canvas.create_line(*path, fill=visible_color(tint), width=max(1, thickness * scale),
                           joinstyle="round", capstyle="round", tags=tags)


class VoiceEdges:
    """Dos ventanas estrechas. El centro de la pantalla queda libre."""

    def __init__(self, parent):
        self.windows = []
        self._appearance = None
        self._opacity = 0.78
        if os.name != "nt":
            return
        for _ in range(2):
            window = tk.Toplevel(parent)
            window.withdraw()
            window.overrideredirect(True)
            window.attributes("-topmost", True)
            mark_tool_window(window)
            window.attributes("-alpha", 0.0)
            canvas = tk.Canvas(window, bg=TRANSPARENT, bd=0, highlightthickness=0)
            canvas.pack(fill="both", expand=True)
            self.windows.append((window, canvas, passive_window(window)))

    def show(self, bounds, color, settings):
        if not settings.show_edges:
            self.hide()
            return
        color = visible_color(color)
        self._opacity = settings.edge_opacity / 100
        left, top, right, bottom = bounds
        width = settings.edge_inset + 30 + (settings.edge_width + settings.edge_glow) // 2
        height = bottom - top
        appearance = (bounds, color, width, settings.edge_width, settings.edge_glow)
        for side, (window, canvas, handle) in enumerate(self.windows):
            if appearance != self._appearance:
                canvas.configure(width=width, height=height)
                canvas.delete("all")
                paint_voice_edge(canvas, 0 if side == 0 else width - 1, 0, height, side, settings, color)
                window.geometry(f"{width}x{height}")
            window.deiconify()
            place_window(window, handle, left if side == 0 else right - width, top, (width, height))
        self._appearance = appearance

    def opacity(self, alpha):
        for window, _, _ in self.windows:
            window.attributes("-alpha", round(self._opacity * alpha, 3))

    def hide(self):
        for window, _, _ in self.windows:
            window.withdraw()
            window.attributes("-alpha", 0.0)

