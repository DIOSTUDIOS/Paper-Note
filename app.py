#!/usr/bin/env python3
"""Papernote — 浏览器里写便签，dioserver 用蓝牙打到书包郎 X5 迷你打印机。

    python app.py [--port 8911] [--debug]

页面： /          便签编辑 + 预览 + 打印
      /config    打印机与打印参数（管理入口只在这里）
"""
from __future__ import annotations

import argparse
import os
import threading
import time
import uuid

from flask import Flask, Response, jsonify, redirect, render_template, request, send_file

from papernote import printer, raster
from papernote.protocol import DOTS_PER_MM, PRINT_WIDTH, ROW_BYTES
from papernote.settings import BASE, DEFAULTS, load_settings, save_settings

APP_MARK = "papernote"   # /api/state 里的身份标记，launcher 用它认出「已经是本程序在跑」
VERSION = "0.2.3"
MAX_CHARS = 3000
MAX_ROWS = 1200          # ~15 cm of paper per job

app = Flask(__name__, template_folder=os.path.join(BASE, "templates"))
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


# ------------------------------------------------------------------- helpers

def _image(text: str, size: int, bold: bool, margin: int):
    return raster.render_text(text, size=size, bold=bold, margin=margin)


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
    s = load_settings()
    return render_template("config.html", s=s, defaults=DEFAULTS,
                           saved=request.args.get("saved") == "1")


def _apply_form(f, s: dict) -> dict:
    s.update({
        "printer_name": (f.get("printer_name") or "X5").strip()[:32],
        "printer_address": (f.get("printer_address") or "").strip().upper()[:17],
        "font_size": _int(f.get("font_size"), 12, 72, DEFAULTS["font_size"]),
        "bold": f.get("bold") == "on",
        "margin": _int(f.get("margin"), 0, 40, DEFAULTS["margin"]),
        "density": _int(f.get("density"), 0, 255, DEFAULTS["density"]),
        "feed_steps": _int(f.get("feed_steps"), 0, 400, DEFAULTS["feed_steps"]),
    })
    save_settings(s)
    return s


@app.post("/config")
def config_save():
    """JSON 接口（脚本/外部调用用）。页面表单走 /config/save。"""
    s = _apply_form(request.form, load_settings())
    return jsonify({"ok": True, "settings": s})


@app.post("/config/save")
def config_save_form():
    """设置页的 HTML 表单：存完跳回页面，带 ?saved=1 显示「已保存」。"""
    _apply_form(request.form, load_settings())
    return redirect("/config?saved=1")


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


@app.post("/api/print")
def api_print():
    s = load_settings()
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "")[:MAX_CHARS]
    if not text.strip():
        return jsonify({"error": "内容是空的"}), 400
    size = _int(data.get("size"), 12, 72, s["font_size"])
    bold = bool(data.get("bold", s["bold"]))
    margin = _int(data.get("margin"), 0, 40, s["margin"])

    img = _image(text, size, bold, margin)
    rows = raster.to_raster(img, dither=False)
    if img.height > MAX_ROWS:
        return jsonify({"error": f"内容太长（{img.height} 行，上限 {MAX_ROWS} 行），请分次打印"}), 400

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
                    "printer_name": s["printer_name"]})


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
