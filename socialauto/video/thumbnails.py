"""Thumbnails: 1280x720 for YouTube and a 1080x1920 Reels cover for Instagram.

Both are drawn with Pillow from the video's strongest scene image plus a short headline. Each maker returns where
the text went and what was behind it, so the quality gate can measure readability (contrast ratio of the text
against the real background under it, text size, Instagram's centre crop safe zone).
"""

from __future__ import annotations

import textwrap
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

YT_SIZE = (1280, 720)
IG_SIZE = (1080, 1920)
YT_MAX_BYTES = 2_000_000        # YouTube custom thumbnail limit
IG_MAX_BYTES = 8_000_000        # Instagram cover limit
TEXT = (255, 255, 255)
ACCENT = (255, 214, 51)


@dataclass
class Thumb:
    path: Path
    size: tuple[int, int]
    font_px: int
    text_boxes: list[tuple[int, int, int, int]] = field(default_factory=list)
    background: Path | None = None             # the same image without text (for the contrast check)
    text_color: tuple[int, int, int] = TEXT

    def as_dict(self) -> dict:
        return {"path": str(self.path), "size": list(self.size), "font_px": self.font_px,
                "text_boxes": [list(b) for b in self.text_boxes], "background": str(self.background or "")}


def cover(img: Image.Image, size: tuple[int, int], focus_y: float = 0.4) -> Image.Image:
    w, h = size
    scale = max(w / img.width, h / img.height)
    img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    left = (img.width - w) // 2
    top = int(max(0, img.height - h) * focus_y)
    return img.crop((left, top, left + w, top + h))


def _font(path: str, size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.load_default(size)


def fit_lines(text: str, font_path: str, max_width: int, max_lines: int, start: int, minimum: int
              ) -> tuple[list[str], ImageFont.FreeTypeFont]:
    words = text.upper().split()
    for size in range(start, minimum - 1, -4):
        font = _font(font_path, size)
        for width_chars in range(max(4, len(text)), 3, -1):
            lines = textwrap.wrap(" ".join(words), width_chars)
            if len(lines) <= max_lines and all(font.getlength(line) <= max_width for line in lines):
                return lines, font
    font = _font(font_path, minimum)
    return textwrap.wrap(" ".join(words), 12)[:max_lines], font


def _save_jpeg(img: Image.Image, out: Path, max_bytes: int) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    quality = 92
    while True:
        img.save(out, "JPEG", quality=quality, optimize=True, progressive=True)
        if out.stat().st_size < max_bytes or quality <= 50:
            return out
        quality -= 8


def _draw_lines(draw: ImageDraw.ImageDraw, lines: list[str], font, x: int | None, y: int, width: int,
                spacing: float, accent_last: bool) -> list[tuple[int, int, int, int]]:
    boxes = []
    stroke = max(4, font.size // 14)
    for i, line in enumerate(lines):
        lw = font.getlength(line)
        lx = int((width - lw) / 2) if x is None else x
        fill = ACCENT if accent_last and i == len(lines) - 1 and len(lines) > 1 else TEXT
        draw.text((lx, y), line, font=font, fill=fill, stroke_width=stroke, stroke_fill=(0, 0, 0))
        bbox = draw.textbbox((lx, y), line, font=font, stroke_width=stroke)
        boxes.append(tuple(int(v) for v in bbox))
        y += int(font.size * spacing)
    return boxes


def youtube_thumbnail(image: Path, out: Path, headline: str, label: str, font_path: str) -> Thumb:
    """Blurred full-bleed background, the sharp vertical scene as a framed card on the right, headline left."""
    w, h = YT_SIZE
    with Image.open(image) as src:
        img = src.convert("RGB")
    bg = cover(img, (w, h), 0.35).filter(ImageFilter.GaussianBlur(18))
    bg = ImageEnhance.Brightness(bg).enhance(0.55)
    shade = Image.linear_gradient("L").rotate(90).resize((w, h))            # dark on the left for the text
    bg.paste((8, 8, 16), mask=ImageOps.invert(shade).point(lambda v: int(v * 0.75)))
    card_h = h - 80
    card_w = int(card_h * 9 / 16)
    card = cover(img, (card_w, card_h), 0.35)
    card = ImageEnhance.Contrast(card).enhance(1.12)
    mask = Image.new("L", (card_w, card_h), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, card_w, card_h], radius=28, fill=255)
    cx, cy = w - card_w - 56, 40
    border = Image.new("L", (card_w + 12, card_h + 12), 0)
    ImageDraw.Draw(border).rounded_rectangle([0, 0, card_w + 11, card_h + 11], radius=32, fill=255)
    bg.paste((255, 255, 255), (cx - 6, cy - 6), border)
    bg.paste(card, (cx, cy), mask)
    background = out.with_name(out.stem + "_bg.jpg")
    bg.save(background, "JPEG", quality=88)
    draw = ImageDraw.Draw(bg)
    text_w = cx - 60 - 56
    lines, font = fit_lines(headline, font_path, text_w, 3, 120, 60)
    total_h = int(font.size * 1.08 * len(lines))
    y = max(90, (h - total_h) // 2 + 10)
    boxes = _draw_lines(draw, lines, font, 56, y, w, 1.08, accent_last=True)
    small = _font(font_path, 34)
    pill_w = int(small.getlength(label)) + 40
    py = max(24, y - 74)
    draw.rounded_rectangle([56, py, 56 + pill_w, py + 52], radius=26, fill=ACCENT)
    draw.text((76, py + 8), label, font=small, fill=(20, 20, 20))
    return Thumb(_save_jpeg(bg, out, YT_MAX_BYTES), YT_SIZE, font.size, boxes, background)


def instagram_cover(image: Path, out: Path, headline: str, label: str, font_path: str) -> Thumb:
    """Full-bleed scene, a soft dark band in the middle, headline inside the centre square (the feed's 1:1 crop)."""
    w, h = IG_SIZE
    with Image.open(image) as src:
        img = cover(src.convert("RGB"), (w, h), 0.4)
    img = ImageEnhance.Contrast(img).enhance(1.1)
    band = Image.new("L", (w, h), 0)
    bd = ImageDraw.Draw(band)
    top, bottom = int(h * 0.30), int(h * 0.70)
    for y in range(top, bottom):
        d = min(y - top, bottom - y) / ((bottom - top) / 2)
        bd.line([(0, y), (w, y)], fill=int(200 * min(1.0, d * 1.6)))
    img.paste((6, 6, 14), mask=band)
    background = out.with_name(out.stem + "_bg.jpg")
    img.save(background, "JPEG", quality=88)
    draw = ImageDraw.Draw(img)
    lines, font = fit_lines(headline, font_path, w - 140, 4, 150, 84)
    total_h = int(font.size * 1.1 * len(lines))
    y = (h - total_h) // 2 + 30
    boxes = _draw_lines(draw, lines, font, None, y, w, 1.1, accent_last=True)
    small = _font(font_path, 44)
    lw = int(small.getlength(label)) + 48
    py = y - 96
    draw.rounded_rectangle([(w - lw) // 2, py, (w + lw) // 2, py + 64], radius=32, fill=ACCENT)
    draw.text(((w - lw) // 2 + 24, py + 9), label, font=small, fill=(20, 20, 20))
    return Thumb(_save_jpeg(img, out, IG_MAX_BYTES), IG_SIZE, font.size, boxes, background)
