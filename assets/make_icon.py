#!/usr/bin/env python3
"""画 Papernote 的应用图标（扁平、配色对齐 opti 的 Obsidian 变量）。

    python3 assets/make_icon.py        # 生成 assets/app.png + assets/app.ico

设计：紫色圆角方块底 -> 深色打印机机身 + 出纸口 -> 白色小票往下伸出，
底部撕口锯齿，纸上是几行打印出来的字。
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent
S = 4                      # 4x 超采样再缩下去，边缘才干净
W = 256 * S

# 取自 opti 页面里的 Obsidian light 变量
ACCENT = (112, 93, 207)       # --interactive-accent #705dcf
INK = (30, 30, 30)            # --text-normal #1e1e1e
PAPER = (255, 255, 255)       # --background-primary #ffffff
LINE = (112, 93, 207)


def s(v: int) -> int:
    return v * S


def draw() -> Image.Image:
    img = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # 底：圆角方块
    d.rounded_rectangle([0, 0, W - 1, W - 1], radius=s(56), fill=ACCENT)

    # 小票（先画，让机身压住它的上边缘，看着像从出纸口伸出来）
    left, right, top = s(76), s(180), s(96)
    d.rounded_rectangle([left, top, right, s(194)], radius=s(6), fill=PAPER)
    teeth, depth = 8, s(12)
    step = (right - left) / teeth
    zig = [(left, s(188))]
    for i in range(teeth):
        zig.append((left + step * (i + 0.5), s(188) + depth))
        zig.append((left + step * (i + 1), s(188)))
    d.polygon(zig, fill=PAPER)

    # 纸上打印出来的几行字
    for i, wdt in enumerate((68, 56, 44)):
        y = s(122) + i * s(20)
        d.rounded_rectangle([s(92), y, s(92) + s(wdt), y + s(8)], radius=s(4), fill=LINE)

    # 打印机机身
    d.rounded_rectangle([s(40), s(44), s(216), s(104)], radius=s(16), fill=INK)
    # 出纸口
    d.rounded_rectangle([s(66), s(88), s(190), s(99)], radius=s(5), fill=ACCENT)
    # 机身上的一点细节：电源/状态小点
    d.ellipse([s(196), s(56), s(206), s(66)], fill=ACCENT)

    return img


def main() -> None:
    big = draw()
    png = big.resize((256, 256), Image.LANCZOS)
    png.save(OUT / "app.png")

    sizes = [16, 24, 32, 48, 64, 128, 256]
    ico = big.resize((256, 256), Image.LANCZOS)
    ico.save(OUT / "app.ico", sizes=[(n, n) for n in sizes])

    # Windows 任务栏有时吃 ico 里的最大尺寸，单独留一份 256 的 png 备查
    print("wrote", OUT / "app.png", "256x256")
    print("wrote", OUT / "app.ico", "sizes:", sizes,
          "bytes:", (OUT / "app.ico").stat().st_size)


if __name__ == "__main__":
    main()
