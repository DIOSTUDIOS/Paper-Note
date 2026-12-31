#!/usr/bin/env python3
"""桌面入口（双击 / exe 用）。

起本地 Flask（默认 127.0.0.1:8911），再开独立窗口，三层退回（与 opti 项目同一方案）：
  1) pywebview 原生窗口
  2) Edge / Chrome 的 --app 模式独立窗口
  3) 普通浏览器（页面带 ?nowindow=1 提示怎么停）

环境变量：
  PAPERNOTE_PORT      默认 8911；被占时顺次往后试，全占就用系统分配端口
  PAPERNOTE_NO_OPEN=1 只起服务、不开窗口（CI 冒烟测试用）；等价于 --no-window
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

import app as backend
from papernote.geometry import fit_window
from papernote.settings import BASE, DATA_DIR, load_settings

VERSION = backend.VERSION
WINDOW_TITLE = "Papernote"
PORT = int(os.environ.get("PAPERNOTE_PORT", "8911"))
PORT_TRIES = 12                          # 8911 被占时最多往后试多少个端口
HEADLESS = os.environ.get("PAPERNOTE_NO_OPEN") == "1" or "--no-window" in sys.argv


def _hide_console():
    """独立窗口起来后把控制台藏掉，看着就是个应用（Windows）。"""
    if os.name != "nt":
        return
    try:
        import ctypes

        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 0)  # SW_HIDE
    except Exception:
        pass


def _app_browsers() -> list[Path]:
    """找本机 Edge / Chrome 可执行文件。"""
    out: list[Path] = []
    for env in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        base = os.environ.get(env)
        if not base:
            continue
        for rel in (
            os.path.join("Microsoft", "Edge", "Application", "msedge.exe"),
            os.path.join("Google", "Chrome", "Application", "chrome.exe"),
        ):
            p = Path(base) / rel
            if p.exists():
                out.append(p)
    return out


def _open_app_window(url: str) -> bool:
    """Edge/Chrome 的 app 模式：没有地址栏和标签页的独立窗口。

    --user-data-dir 指到自己的目录，强制起一个专属进程（不复用用户正在用的
    浏览器），进程阻塞到窗口关闭，关窗口即退出，不留孤儿服务。
    """
    cands = _app_browsers()
    if not cands:
        return False
    profile = Path(DATA_DIR) / "webprofile"
    profile.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(cands[0]),
        f"--app={url}",
        f"--user-data-dir={profile}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-extensions",
    ]
    geo = _window_geometry()      # 退回浏览器窗口时也用同一套尺寸和位置（Chrome 的这两个参数也是逻辑像素）
    if geo:
        cmd += [f"--window-size={geo[0]},{geo[1]}", f"--window-position={geo[2]},{geo[3]}"]
    print(f"独立窗口：{cands[0].name}（app 模式）")
    try:
        subprocess.run(cmd)
        return True
    except Exception as exc:
        print(f"app 窗口失败：{exc}")
        return False


def _icon_path() -> str | None:
    """图标文件：settings.BASE 已兼顾打包（_MEIPASS）与源码（项目目录）。"""
    cand = os.path.join(BASE, "assets", "app.ico")
    return cand if os.path.isfile(cand) else None


def _window_geometry() -> tuple[int, int, int, int] | None:
    """主屏分辨率 → 窗口 (宽, 高, x, y)，逻辑像素；读不到就返回 None 交给后端默认。

    先 SetProcessDPIAware() 再 GetSystemMetrics，拿到的才是物理像素；比例在物理
    像素上算，再除回 DPI 缩放（papernote.geometry.fit_window 里有完整说明）。
    """
    if os.name != "nt":
        return None
    try:
        import ctypes

        user32 = ctypes.windll.user32
        user32.SetProcessDPIAware()
        phys_w = user32.GetSystemMetrics(0)      # SM_CXSCREEN：主屏宽度
        phys_h = user32.GetSystemMetrics(1)
        vir_w = user32.GetSystemMetrics(7)       # SM_CXVIRTUALSCREEN：整个桌面
        vir_h = user32.GetSystemMetrics(8)
        if vir_w < 640 or vir_h < 480:
            # 没有交互桌面时会拿到假数值（实测 SSH 会话里是 1024×768 且虚拟屏幕 3×3），
            # 这种尺寸算出来的窗口没意义 → 交给 pywebview 自己默认居中
            print(f"桌面不可用（虚拟屏幕 {vir_w}×{vir_h}），用默认窗口尺寸")
            return None
        try:
            dpi = user32.GetDpiForSystem()       # Win 8.1+
        except AttributeError:
            hdc = user32.GetDC(0)
            dpi = ctypes.windll.gdi32.GetDeviceCaps(hdc, 88)   # LOGPIXELSX
            user32.ReleaseDC(0, hdc)
        geo = fit_window(phys_w, phys_h, dpi)
        print(f"主屏 {phys_w}×{phys_h} @ {dpi}dpi → 窗口 {geo[0]}×{geo[1]} @ ({geo[2]}, {geo[3]})")
        return geo
    except Exception as exc:
        print(f"读不到屏幕分辨率，用默认窗口尺寸：{exc}")
        return None


def _open_pywebview(url: str) -> bool:
    """pywebview 原生窗口；没装或起不来就返回 False。"""
    try:
        import webview
    except Exception:
        return False

    def _window_up():
        _hide_console()
        print(f"独立窗口已打开（pywebview）：{url}")

    icon = _icon_path()
    geo = _window_geometry()
    size = {} if geo is None else {"width": geo[0], "height": geo[1], "x": geo[2], "y": geo[3]}
    try:
        webview.create_window(
            WINDOW_TITLE, url,
            min_size=(360, 400),
            resizable=False,          # → winforms: FormBorderStyle.FixedSingle + MaximizeBox=False
            text_select=True,
            **size,
        )
        print("独立窗口：pywebview")
        # 文档只写 GTK/QT 支持 icon，但 winforms 后端同样读这个值；
        # 不传时它从 exe 抽第一个图标，容易撞上 Windows 的图标缓存。
        webview.start(_window_up, icon=icon)  # 阻塞到窗口关闭
        return True
    except Exception as exc:
        print(f"pywebview 窗口失败：{exc}")
        return False


def open_window(url: str) -> bool:
    """优先原生窗口，退回浏览器 app 模式。返回 True 表示窗口已经关闭。"""
    return _open_pywebview(url) or _open_app_window(url)


def _probe_existing(port: int) -> bool:
    """这个端口上跑的是不是我们自己的界面（别的程序占着 8911 不算）。"""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/state", timeout=5) as r:
            if r.status != 200:
                return False
            data = json.loads(r.read().decode("utf-8", "replace"))
        return data.get("app") == backend.APP_MARK
    except Exception:
        return False


def _start_flask(port: int) -> None:
    threading.Thread(
        target=lambda p=port: backend.app.run(
            host="127.0.0.1", port=p, debug=False,
            threaded=True, use_reloader=False),
        daemon=True).start()


def _wait_server(url: str, timeout: float = 25.0) -> bool:
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with urllib.request.urlopen(url + "/api/estimate?text=x", timeout=2) as r:
                if r.status == 200:
                    return True
        except Exception:
            time.sleep(0.4)
    return False


def bind_server():
    """起 Flask。返回 (running, url, reuse)。

    reuse=True：端口上已经有本程序在跑，这个进程只负责再开一个窗口；
    running=False 且 reuse=False：彻底起不动。exe 是 --noconsole 打包的，
    起失败没有任何弹窗提示，所以端口占用必须自己兜住。
    """
    for port in [PORT] + [PORT + i for i in range(1, PORT_TRIES)]:
        try:
            probe = socket.socket()               # 先试绑，成功才认为该端口可用
            probe.bind(("127.0.0.1", port))
            probe.close()
        except OSError as exc:
            if port == PORT and _probe_existing(port):
                print(f"端口 {port} 上已经有本程序在跑 → 复用那个实例，不再起第二个服务")
                return False, f"http://127.0.0.1:{port}", True
            print(f"端口 {port} 被别的程序占用：{exc}")
            continue

        url = f"http://127.0.0.1:{port}"
        _start_flask(port)
        if not _wait_server(url):
            print(f"端口 {port} 上服务没能就绪")
            continue
        if port != PORT:
            print(f"端口 {PORT} 不可用 → 改用 {port}")
        return True, url, False

    # 常规端口全被占（极少）：让系统挑一个空闲端口，保证窗口一定打得开
    try:
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        free_port = probe.getsockname()[1]
        probe.close()
    except OSError as exc:
        print(f"没有任何可用端口：{exc}")
        return False, f"http://127.0.0.1:{PORT}", False
    print(f"{PORT_TRIES} 个常规端口全被占 → 用系统分配的空闲端口 {free_port}")
    _start_flask(free_port)
    url = f"http://127.0.0.1:{free_port}"
    return _wait_server(url), url, False


def main() -> int:
    s = load_settings()
    print(f"Papernote {VERSION} · 打印机 {s['printer_name'] or '未设置'}")

    running, url, reuse = bind_server()

    if reuse:
        # 已有实例在服务：本进程只管再开一个窗口，关窗口就退出，绝不动别人的服务
        if HEADLESS:
            print("已有实例在服务，无窗口模式下本进程直接退出")
            return 0
        open_window(url)
        print("窗口已关闭（服务由之前那个实例继续提供）")
        return 0

    if not running:
        print("启动失败：端口起不动", file=sys.stderr)
        return 1

    if HEADLESS:
        print(f"界面：{url}   （无窗口模式）")
        while True:
            time.sleep(3600)

    if open_window(url):
        print("窗口已关闭 → 服务停止")
        return 0

    # 走到第三层说明没有任何独立窗口；exe 是 --noconsole 的，没有控制台可 Ctrl+C，
    # 所以给页面带个标记，让页面自己告诉用户怎么停
    print(f"没有可用的独立窗口，改用系统浏览器：{url}")
    webbrowser.open(url + "?nowindow=1")
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    sys.exit(main())
