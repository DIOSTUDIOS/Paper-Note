#!/usr/bin/env python3
"""Papernote — 浏览器里写便签，dioserver 用蓝牙打到书包郎 X5 迷你打印机。

    python app.py [--port 8911] [--debug]

页面： /          便签编辑 + 预览 + 打印
      /config    打印机与打印参数（管理入口只在这里）
"""
from __future__ import annotations

import argparse
import base64
import os
import threading
import time
import uuid

from flask import Flask, Response, jsonify, redirect, render_template, request, send_file

from papernote import printer, raster
from papernote.protocol import DOTS_PER_MM, PRINT_WIDTH, ROW_BYTES
from papernote.settings import BASE, DEFAULTS, load_settings, save_settings

APP_MARK = "papernote"   # /api/state 里的身份标记，launcher 用它认出「已经是本程序在跑」
VERSION = "0.2.18"
WINDOW_INFO: dict = {}   # launcher 摆好窗口后填 {monitor, window}，/api/state 透给页面看
MAX_CHARS = 3000
MAX_ROWS = 1200          # ~15 cm of paper per job
MAX_UPLOAD = 40 * 1024 * 1024   # 图片走 base64 JSON，给手机原图留够空间

app = Flask(__name__, template_folder=os.path.join(BASE, "templates"))
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD
_print_lock = threading.Lock()
_jobs: dict[str, dict] = {}


# ------------------------------------------------------------------- helpers

def _int(value, lo: int, hi: int, default: int) -> int:
    try:
        return max(lo, min(hi, int(value)))
    except (TypeError, ValueError):
        return default


def _bool(value, default: bool) -> bool:
    """请求里没带这个参数就用设置里的值（主页已经没有开关了）。"""
    if value is None:
        return default
    return str(value).lower() in ("1", "true", "on")


def _float(value, lo: float, hi: float, default: float) -> float:
    try:
        return max(lo, min(hi, float(value)))
    except (TypeError, ValueError):
        return default


# ------------------------------------------------------------------- helpers

def _image(text: str, size: int, bold: bool, margin: int):
    return raster.render_text(text, size=size, bold=bold, margin=margin)


def _decode_image_field(value) -> bytes | None:
    """前端传来的是 data URL（`data:image/png;base64,...`）或裸 base64 -> 原始字节。"""
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    if raw.startswith("data:"):
        _, _, raw = raw.partition(",")
    try:
        data = base64.b64decode(raw, validate=False)
    except Exception:
        return None
    return data or None


def _image_from_payload(data: dict, s: dict):
    """请求里的图片 -> 可直接栅格化的 384 点宽图。返回 (img, error)。

    宽度 / 反色 不在主页面给开关，一律读设置（预览和打印因此永远一致）。
    """
    blob = _decode_image_field(data.get("image"))
    if not blob:
        return None, "没有收到图片"
    if len(blob) > MAX_UPLOAD:
        return None, "图片太大"
    try:
        img = raster.load_image_bytes(blob)
    except Exception as exc:
        return None, f"读不出这张图片（{exc}）"
    if img.width < 8 or img.height < 8:
        return None, f"图片太小（{img.width}×{img.height}）"
    width_mm = _float(data.get("width_mm"), 1.0, PRINT_WIDTH / DOTS_PER_MM, s["image_width_mm"])
    img = raster.fit_image(img, round(width_mm * DOTS_PER_MM))
    if _bool(data.get("invert"), s["image_invert"]):
        img = raster.invert_image(img)
    return img, None


def _trim_jobs() -> None:
    if len(_jobs) <= 20:
        return
    for key in sorted(_jobs, key=lambda k: _jobs[k]["created"])[:len(_jobs) - 20]:
        _jobs.pop(key, None)


def _run_job(job_id: str, rows: bytes, density: int, feed_steps: int,
             name: str, address: str) -> None:
    job = _jobs[job_id]
    try:
        if not _print_lock.acquire(timeout=25):
            raise printer.PrinterBusy("另一份打印还在进行，请稍候再试")
        try:
            job["state"] = "connecting"
            with printer.Connection(name=name, address=address) as p:
                job["state"] = "printing"
                res = p.print_rows(rows, density=density, feed_steps=feed_steps,
                                   progress=lambda d, t: job.update(done=d, total=t))
            job.update(state="done", done=res["rows"], total=res["rows"],
                       sent_bytes=res["bytes"], mm=round(res["rows"] / DOTS_PER_MM, 1))
        finally:
            _print_lock.release()
    except Exception as exc:                                  # PrinterBusy etc.
        job.update(state="error", message=str(exc))


# --------------------------------------------------------------------- pages

@app.get("/")
def index():
    s = load_settings()
    return render_template("index.html", s=s, width=PRINT_WIDTH)


@app.get("/config")
def config_page():
    """设置已经搬进主页弹窗；旧书签跳回主页。"""
    return redirect("/")


def _apply_form(f, s: dict) -> dict:
    s.update({
        "printer_name": (f.get("printer_name") or "X5").strip()[:32],
        "printer_address": (f.get("printer_address") or "").strip().upper()[:17],
        "font_size": _int(f.get("font_size"), 12, 72, DEFAULTS["font_size"]),
        "bold": f.get("bold") == "on",
        "margin": _int(f.get("margin"), 0, 40, DEFAULTS["margin"]),
        "density": _int(f.get("density"), 0, 255, DEFAULTS["density"]),
        "feed_steps": _int(f.get("feed_steps"), 0, 400, DEFAULTS["feed_steps"]),
        "image_width_mm": _int(f.get("image_width_mm"), 1, 48, DEFAULTS["image_width_mm"]),
        "image_dither": f.get("image_dither") == "on",
        "image_threshold": _int(f.get("image_threshold"), 0, 255, DEFAULTS["image_threshold"]),
        "image_invert": f.get("image_invert") == "on",
    })
    save_settings(s)
    return s


@app.post("/config")
def config_save():
    """保存设置：主页设置弹窗用 fetch 打这里，脚本也可以直接 POST。"""
    s = _apply_form(request.form, load_settings())
    return jsonify({"ok": True, "settings": s})


# ---------------------------------------------------------------------- api

@app.get("/api/preview")
def api_preview():
    s = load_settings()
    text = (request.args.get("text") or "")[:MAX_CHARS]
    size = _int(request.args.get("size"), 12, 72, s["font_size"])
    bold = _bool(request.args.get("bold"), s["bold"])
    margin = _int(request.args.get("margin"), 0, 40, s["margin"])
    img = _image(text, size, bold, margin)
    return Response(raster.preview_png(img), mimetype="image/png",
                    headers={"Cache-Control": "no-store"})


@app.get("/api/estimate")
def api_estimate():
    s = load_settings()
    text = (request.args.get("text") or "")[:MAX_CHARS]
    size = _int(request.args.get("size"), 12, 72, s["font_size"])
    bold = _bool(request.args.get("bold"), s["bold"])
    margin = _int(request.args.get("margin"), 0, 40, s["margin"])
    rows = _image(text, size, bold, margin).height
    return jsonify({"rows": rows, "mm": round(rows / DOTS_PER_MM, 1),
                    "too_long": rows > MAX_ROWS})


@app.post("/api/image")
def api_image():
    """图片预览：POST {image: dataURL} -> PNG（就是最终要打的那份 1 bit 结果）。

    行数 / 毫米 / 是否超上限放在响应头里，省得把同一张大图再传一遍。
    """
    s = load_settings()
    data = request.get_json(silent=True) or {}
    img, err = _image_from_payload(data, s)
    if err:
        return jsonify({"error": err}), 400
    out = raster.binarize(img, dither=_bool(data.get("dither"), s["image_dither"]),
                          threshold=_int(data.get("threshold"), 0, 255, s["image_threshold"]))
    return Response(raster.preview_png(out), mimetype="image/png",
                    headers={"Cache-Control": "no-store",
                             "X-Rows": str(out.height),
                             "X-Mm": str(round(out.height / DOTS_PER_MM, 1))})


@app.post("/api/print")
def api_print():
    s = load_settings()
    data = request.get_json(silent=True) or {}

    if data.get("image"):                                  # 图片打印
        img, err = _image_from_payload(data, s)
        if err:
            return jsonify({"error": err}), 400
        rows = raster.to_raster(img,
                                dither=_bool(data.get("dither"), s["image_dither"]),
                                threshold=_int(data.get("threshold"), 0, 255, s["image_threshold"]))
        kind = "图片"
    else:                                                  # 文字打印
        text = (data.get("text") or "")[:MAX_CHARS]
        if not text.strip():
            return jsonify({"error": "内容是空的"}), 400
        size = _int(data.get("size"), 12, 72, s["font_size"])
        bold = bool(data.get("bold", s["bold"]))
        margin = _int(data.get("margin"), 0, 40, s["margin"])
        img = _image(text, size, bold, margin)
        rows = raster.to_raster(img, dither=False)
        kind = "内容"

    if img.height > MAX_ROWS:
        hint = "，把「设置 → 图片宽度」调小一点" if kind == "图片" else "，请分次打印"
        return jsonify({"error": f"{kind}太长（{img.height} 行，上限 {MAX_ROWS} 行）{hint}"}), 400

    job_id = uuid.uuid4().hex[:12]
    _jobs[job_id] = {"id": job_id, "state": "queued", "done": 0, "total": img.height,
                     "message": "", "created": time.time()}
    _trim_jobs()
    threading.Thread(target=_run_job, daemon=True,
                     args=(job_id, rows, s["density"], s["feed_steps"],
                           s["printer_name"], s["printer_address"])).start()
    return jsonify({"job_id": job_id, "rows": img.height,
                    "mm": round(img.height / DOTS_PER_MM, 1)})


@app.get("/api/job/<job_id>")
def api_job(job_id: str):
    job = _jobs.get(job_id)
    if not job:
        return jsonify({"error": "no such job"}), 404
    return jsonify(job)


@app.get("/api/state")
def api_state():
    """身份接口：launcher 用它判断端口上跑的是不是自己（别的程序占 8911 不算）。"""
    s = load_settings()
    return jsonify({"app": APP_MARK, "version": VERSION,
                    "printer_name": s["printer_name"],
                    "window": WINDOW_INFO})


@app.get("/favicon.ico")
def favicon():
    icon = os.path.join(BASE, "assets", "app.ico")
    if os.path.exists(icon):
        return send_file(icon, mimetype="image/vnd.microsoft.icon")
    return "", 404


@app.get("/api/status")
def api_status():
    s = load_settings()
    try:
        with _print_lock:
            with printer.Connection(name=s["printer_name"], address=s["printer_address"],
                                    scan_timeout=5.0) as p:
                info = p.info()
        return jsonify({"online": True, **info})
    except Exception as exc:
        return jsonify({"online": False, "message": str(exc),
                        "printer_name": s["printer_name"]})


@app.get("/api/devices")
def api_devices():
    s = load_settings()
    try:
        return jsonify({"devices": printer.scan(s["printer_name"], timeout=6.0)})
    except Exception as exc:
        return jsonify({"devices": [], "error": str(exc)})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8911)
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--debug", action="store_true")
    a = ap.parse_args()
    print(f"Papernote  http://{a.host}:{a.port}   (打印机 {load_settings()['printer_name']})")
    app.run(host=a.host, port=a.port, debug=a.debug, threaded=True)


if __name__ == "__main__":
    main()
