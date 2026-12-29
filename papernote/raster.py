"""Text / image -> X5 raster bytes (48 bytes per row, bit0 = leftmost, 1 = black)."""
from __future__ import annotations

import io
from PIL import Image, ImageDraw, ImageFont

from .protocol import PRINT_WIDTH, ROW_BYTES

# Common fonts: Linux (dioserver) then Windows (a local run).
FONTS = {
    "regular": ["/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
                "C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf"],
    "bold": ["/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
             "C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf"],
}

# PIL mode "1" is MSB-first with 1 = white; the printer wants LSB-first with 1 = black.
_CONV = bytes(int(f"{b:08b}"[::-1], 2) ^ 0xFF for b in range(256))


def _font_path(kind: str) -> str:
    for p in FONTS[kind]:
        try:
            ImageFont.truetype(p, 12)
            return p
        except Exception:
            continue
    raise RuntimeError(f"no usable CJK font found; tried {FONTS[kind]}")


def _to_bytes(img: Image.Image) -> bytes:
    if img.width != PRINT_WIDTH:
        img = img.resize((PRINT_WIDTH, max(1, round(img.height * PRINT_WIDTH / img.width))))
    return img.convert("1").tobytes().translate(_CONV)


def wrap_text(text: str, size: int, margin: int):
    """Wrap by measured pixel width so CJK text fills the 384-dot line."""
    font = ImageFont.truetype(_font_path("bold" if size >= 40 else "regular"), size)
    max_w = PRINT_WIDTH - margin * 2
    lines, cur = [], ""
    for ch in text.replace("\r", ""):
        if ch == "\n":
            lines.append(cur)
            cur = ""
            continue
        if cur and font.getlength(cur + ch) > max_w:
            lines.append(cur)
            cur = ch
        else:
            cur += ch
    if cur or not lines:
        lines.append(cur)
    return lines, font


def render_text(text: str, size: int = 28, bold: bool = False,
                margin: int = 8, line_gap: int | None = None) -> Image.Image:
    font = ImageFont.truetype(_font_path("bold" if bold else "regular"), size)
    gap = line_gap if line_gap is not None else max(4, size // 5)
    lines, _ = wrap_text(text, size, margin)
    lh = size + gap
    height = margin * 2 + lh * len(lines)
    img = Image.new("L", (PRINT_WIDTH, height), 255)
    d = ImageDraw.Draw(img)
    for i, ln in enumerate(lines):
        d.text((margin, margin + i * lh), ln, font=font, fill=0)
    return img


def load_image(path: str) -> Image.Image:
    img = Image.open(path)
    img = img.convert("L")
    if img.width > PRINT_WIDTH:
        img = img.resize((PRINT_WIDTH, max(1, round(img.height * PRINT_WIDTH / img.width))))
    canvas = Image.new("L", (PRINT_WIDTH, img.height), 255)
    canvas.paste(img, ((PRINT_WIDTH - img.width) // 2, 0))
    return canvas


def to_raster(img: Image.Image, dither: bool = True, threshold: int = 128) -> bytes:
    """Grayscale -> 1-bit -> printer row bytes.

    dither=True  : photos (Floyd-Steinberg)
    dither=False : text, hard threshold (no speckle on stroke edges)
    """
    if img.mode == "1":
        return _to_bytes(img)
    if dither:
        return _to_bytes(img.convert("1", dither=Image.Dither.FLOYDSTEINBERG))
    return _to_bytes(img.convert("L").point(lambda v: 255 if v > threshold else 0).convert("1"))


def preview_png(img: Image.Image, scale: int = 1) -> bytes:
    """PNG of what will actually be printed (1 px = 1 dot)."""
    out = img.convert("L")
    if scale != 1:
        out = out.resize((out.width * scale, out.height * scale), Image.NEAREST)
    buf = io.BytesIO()
    out.save(buf, "PNG")
    return buf.getvalue()
