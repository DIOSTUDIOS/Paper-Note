"""设置存取（Flask / CLI / launcher 共用，不放 app.py 里，CLI 路径不碰 Flask）。"""
from __future__ import annotations

import json
import os
import sys

__version__ = "0.2.0"

# PyInstaller 打包后（exe 运行）资源在 sys._MEIPASS 里；源码运行时在项目目录。
FROZEN = getattr(sys, "frozen", False)
BASE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
APP_DIR = os.path.dirname(sys.executable) if FROZEN else BASE
DATA_DIR = os.path.join(APP_DIR, "data")
SETTINGS_PATH = os.path.join(DATA_DIR, "settings.json")

DEFAULTS = {
    "printer_name": "X5",
    "printer_address": "",
    "font_size": 30,
    "bold": False,
    "margin": 8,
    "density": 0x33,
    "feed_steps": 48,
    # 图片打印：宽度按毫米（48 mm = 384 点满幅），照片抖动、线条图硬阈值
    "image_width_mm": 48,
    "image_dither": True,
    "image_threshold": 128,
    "image_invert": False,
}


def load_settings() -> dict:
    s = dict(DEFAULTS)
    try:
        with open(SETTINGS_PATH, encoding="utf-8") as fh:
            s.update(json.load(fh))
    except (FileNotFoundError, json.JSONDecodeError):
        pass
    return s


def save_settings(s: dict) -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(SETTINGS_PATH, "w", encoding="utf-8") as fh:
        json.dump(s, fh, ensure_ascii=False, indent=2)
