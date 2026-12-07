"""Contenido multimedia que se despliega dentro del lienzo del panel de voz."""

from PIL import Image, ImageDraw, ImageOps, ImageTk

from core.hud_settings import PANEL_WIDTH
from core.voice_hud import TEXT_QUALITY, _hud_font, _visible_lines, blend


HEIGHT = 152


def render_media_card(title, details, cover, panel, stroke, accent, text, size):
    q = TEXT_QUALITY
    inset, muted = blend(panel, text, 0.09), blend("#a4bbca", text, 0.25)
    image = Image.new("RGBA", (PANEL_WIDTH * q, HEIGHT * q))
    draw = ImageDraw.Draw(image)

    def line(points, fill, width=1):
        draw.line([round(value * q) for value in points], fill=fill, width=width * q)

    left, top, side = 22, 20, 112
    box = (left * q, top * q, (left + side) * q, (top + side) * q)
    draw.rectangle(box, fill=inset)
    if cover is not None:
        art = ImageOps.contain(cover.convert("RGBA"), (side * q, side * q), Image.Resampling.LANCZOS)
        image.alpha_composite(art, (box[0] + (side * q - art.width) // 2,
                                    box[1] + (side * q - art.height) // 2))
    else:
        line((38, 70, 50, 70, 58, 56, 69, 85, 79, 48, 89, 70, 101, 70),
             blend(inset, accent, 0.7), 2)
    draw.rectangle(box, outline=blend(inset, accent, 0.47), width=q)
    line((152, 26, 152, 126), blend(panel, accent, 0.33))

    x, max_width = 170 * q, (PANEL_WIDTH - 192) * q
    title_font, details_font = _hud_font("title", 26), _hud_font("message", 16)
    title_lines = _visible_lines(title, title_font, max_width, 2)
    detail_lines = _visible_lines(details, details_font, max_width, 2)
    leading_title, leading_details = 30 * q, 21 * q
    gap = 7 * q if detail_lines else 0
    content_height = leading_title * len(title_lines) + gap + leading_details * len(detail_lines)
    y = (image.height - content_height) // 2
    for lines, color, font, leading, spacing in (
        (title_lines, text, title_font, leading_title, gap),
        (detail_lines, muted, details_font, leading_details, 0),
    ):
        for value in lines:
            draw.text((x, y), value, fill=color, font=font, anchor="lt")
            y += leading
        y += spacing
    width, height = size
    corner = min(round(10 * width / PANEL_WIDTH), (width - 1) // 2, (height - 1) // 2)
    sides = (0, 0, 0, height - 1 - corner, corner, height - 1,
             width - 1 - corner, height - 1, width - 1, height - 1 - corner, width - 1, 0)
    frame = Image.new("RGBA", size)
    edge = ImageDraw.Draw(frame)
    edge.polygon(sides, fill=panel)
    frame.alpha_composite(image.resize(size, Image.Resampling.LANCZOS))
    edge.line(sides, fill=stroke, width=1)
    return frame


class MediaCard:
    def __init__(self, canvas):
        self.canvas = canvas
        self.item = canvas.create_image(0, 0, anchor="nw", state="hidden")
        self.visible = 0

    def prepare(self, title, details, cover, accent, text, size, *, view):
        self.hide()
        self.size = size
        self.image = render_media_card(title, details, cover, view.frame_fill, view.frame_stroke, accent, text, size)
        left, seam, _ = view.media_join
        self.canvas.coords(self.item, left, seam)
        self.canvas.tag_lower(self.item, view.frame)

    def reveal(self, visible):
        if visible == self.visible:
            return
        if visible <= 0:
            self.hide()
            return
        width, height = self.size
        self.photo = ImageTk.PhotoImage(self.image.crop((0, height - visible, width, height)), master=self.canvas)
        self.canvas.itemconfigure(self.item, image=self.photo, state="normal")
        self.visible = visible

    def hide(self):
        self.canvas.itemconfigure(self.item, state="hidden")
        self.visible = 0
