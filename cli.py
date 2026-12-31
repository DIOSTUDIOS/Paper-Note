#!/usr/bin/env python3
"""命令行入口（调试 / 脚本调用）。

    .venv/bin/python cli.py scan
    .venv/bin/python cli.py status
    .venv/bin/python cli.py text "今天要交的作业" --size 30
    .venv/bin/python cli.py image 错题.png
    .venv/bin/python cli.py test
"""
from __future__ import annotations

import argparse

from papernote import printer, raster
from papernote.protocol import DOTS_PER_MM, ROW_BYTES
from papernote.settings import load_settings


def main():
    ap = argparse.ArgumentParser(prog="papernote-cli")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("scan")
    sub.add_parser("status")

    p_text = sub.add_parser("text")
    p_text.add_argument("text")
    p_text.add_argument("--size", type=int, default=0)
    p_text.add_argument("--bold", action="store_true")

    p_img = sub.add_parser("image")
    p_img.add_argument("path")
    p_img.add_argument("--width-mm", type=float, default=0)   # 0 = 用设置里的值
    p_img.add_argument("--no-dither", action="store_true")    # 线条/二维码用硬阈值
    p_img.add_argument("--threshold", type=int, default=0)    # 硬阈值 0-255（默认用设置）
    p_img.add_argument("--invert", action="store_true")       # 反色（黑底白字图）

    p_test = sub.add_parser("test")
    p_test.add_argument("--rows", type=int, default=24)

    a = ap.parse_args()
    s = load_settings()
    name, addr = s["printer_name"], s["printer_address"]

    if a.cmd == "scan":
        for d in printer.scan(name, timeout=8.0):
            print(f"{d['name']}  {d['address']}")
        return

    if a.cmd == "status":
        with printer.Connection(name=name, address=addr) as p:
            info = p.info()
        print(f"{p.address}  MTU {info['mtu']}  固件 {info['version']}  状态 {info['status']}")
        return

    if a.cmd == "text":
        img = raster.render_text(a.text, size=a.size or s["font_size"],
                                 bold=a.bold or s["bold"], margin=s["margin"])
        dither, threshold = False, s["image_threshold"]
    elif a.cmd == "image":
        img = raster.load_image(a.path)
        img = raster.fit_image(img, round((a.width_mm or s["image_width_mm"]) * DOTS_PER_MM))
        if a.invert:
            img = raster.invert_image(img)
        dither = not a.no_dither and s["image_dither"]
        threshold = a.threshold or s["image_threshold"]
    elif a.cmd == "test":
        from PIL import Image
        img = Image.new("L", (384, max(8, a.rows)), 255)
        from PIL import ImageDraw
        d = ImageDraw.Draw(img)
        d.rectangle((0, 0, 383, img.height // 2), fill=0)
        d.text((8, img.height // 2 + 4), "Papernote 自检 OK", fill=0)
        dither, threshold = False, s["image_threshold"]
    else:
        img, dither, threshold = None, False, s["image_threshold"]

    rows = raster.to_raster(img, dither=dither, threshold=threshold)
    print(f"栅格 384x{img.height}（{img.height / DOTS_PER_MM:.1f} mm）-> {len(rows)} B")
    with printer.Connection(name=name, address=addr) as p:
        info = p.info()
        print(f"已连接 {p.address}  MTU {info['mtu']}  固件 {info['version']}  状态 {info['status']}")
        res = p.print_rows(rows, density=s["density"], feed_steps=s["feed_steps"],
                           progress=lambda d, t: print(f"  {d}/{t} 行", end="\r", flush=True))
        print(f"\n打印完成：{res['rows']} 行 / {res['bytes']} B，打印机回包 {len(res['replies'])} 条")
        for r in res["replies"]:
            print("  <=", r)


if __name__ == "__main__":
    main()
