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

import ctypes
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
from papernote.geometry import fit_rect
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


def _log(msg: str) -> None:
    """同时打到 stdout 和 data/launcher.log。

    exe 是 --noconsole 打包的，print 的内容**没人看得见**——窗口尺寸这类问题
    必须留个文件才能事后查。
    """
    print(msg)
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(os.path.join(DATA_DIR, "launcher.log"), "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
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
    geo = _primary_rect()         # 浏览器 app 模式：同一套尺寸/位置（Chrome 的参数也是逻辑像素）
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


def _primary_rect() -> tuple[int, int, int, int] | None:
    """主屏 1/2 宽、2/3 高、居中 —— 浏览器 app 模式用。

    这条路径进程没声明 DPI 感知，GetSystemMetrics 给的本来就是逻辑像素，
    和 Chrome 的 --window-size/--window-position 同一套单位。
    """
    if os.name != "nt":
        return None
    try:
        import ctypes

        user32 = ctypes.windll.user32
        w = user32.GetSystemMetrics(0)      # SM_CXSCREEN
        h = user32.GetSystemMetrics(1)
        vw = user32.GetSystemMetrics(7)     # SM_CXVIRTUALSCREEN：整个桌面
        vh = user32.GetSystemMetrics(8)
        if vw < 640 or vh < 480:
            # 没有交互桌面（SSH/服务会话里实测虚拟屏幕是 3×3）→ 数值不可信
            print(f"桌面不可用（虚拟屏幕 {vw}×{vh}），不给浏览器窗口传尺寸")
            return None
        return fit_rect(0, 0, w, h)
    except Exception as exc:
        print(f"读不到屏幕分辨率：{exc}")
        return None


def _window_handle(win) -> int:
    """窗口句柄：winforms 的 native 就是 Form；拿不到就按标题找。"""
    import ctypes

    try:
        return int(win.native.Handle.ToInt64())
    except Exception:
        return ctypes.windll.user32.FindWindowW(None, WINDOW_TITLE) if os.name == "nt" else 0


def _wait_handle(win, timeout: float = 5.0) -> int:
    """等窗口真的建好再取句柄。

    webview.start(func) 的 func 跑在另一个线程里，可能比 winforms 的建窗线程更早
    执行——那时 win.native 还是 None、窗口也还不存在。之前靠运气（v008 赢、v011 输）。
    """
    t0 = time.time()
    while True:
        hwnd = _window_handle(win)
        if hwnd:
            return hwnd
        if time.time() - t0 > timeout:
            _log(f"等了 {timeout}s 仍拿不到窗口句柄")
            return 0
        time.sleep(0.05)


def _strip_frame(hwnd: int) -> None:
    """真去掉最大化按钮 + 可缩放边框。

    resizable=False 只是 MaximizeBox=False：按钮还在，画成灰色。要没有这个按钮
    得清窗口样式位。注意 Form.show() 之后 WinForms 会按自己的属性把样式写回去，
    所以 show 之后得再清一次。
    """
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    GWL_STYLE = -16
    WS_MAXIMIZEBOX = 0x00010000
    WS_THICKFRAME = 0x00040000
    style = user32.GetWindowLongW(wintypes.HWND(hwnd), GWL_STYLE)
    user32.SetWindowLongW(wintypes.HWND(hwnd), GWL_STYLE,
                          style & ~(WS_MAXIMIZEBOX | WS_THICKFRAME))
    # SWP_NOSIZE|SWP_NOMOVE|SWP_NOZORDER|SWP_NOACTIVATE|SWP_FRAMECHANGED：让新样式生效
    user32.SetWindowPos(wintypes.HWND(hwnd), 0, 0, 0, 0, 0,
                        0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020)
    after = user32.GetWindowLongW(wintypes.HWND(hwnd), GWL_STYLE)
    # 样式位改了，标题栏不一定会自己重画（SWP_FRAMECHANGED 只管客户区缓存）→ 强制重绘非客户区
    user32.RedrawWindow(wintypes.HWND(hwnd), None, None,
                        0x0001 | 0x0080 | 0x0100 | 0x0400)   # INVALIDATE|ALLCHILDREN|UPDATENOW|FRAME
    _log(f"清样式位后：0x{after & 0xFFFFFFFF:08X} 最大化位={bool(after & WS_MAXIMIZEBOX)}")


def _probe_frame(hwnd: int) -> None:
    """把窗口样式位和标题栏按钮状态记进日志——查「样式清了按钮还在」用。"""
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    GWL_STYLE = -16
    WS_MAXIMIZEBOX = 0x00010000
    style = user32.GetWindowLongW(wintypes.HWND(hwnd), GWL_STYLE)

    class TITLEBARINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD),
                    ("rcTitleBar", wintypes.RECT),
                    ("rgstate", wintypes.DWORD * 6)]   # 0=titlebar 1=reserved 2=min 3=max 4=close 5=help

    ti = TITLEBARINFO()
    ti.cbSize = ctypes.sizeof(TITLEBARINFO)
    ok = user32.GetTitleBarInfo(wintypes.HWND(hwnd), ctypes.byref(ti))
    st = list(ti.rgstate) if ok else []
    _log(f"探针：样式=0x{style & 0xFFFFFFFF:08X} 最大化位={bool(style & WS_MAXIMIZEBOX)} "
         f"titlebar_state={[hex(x) for x in st]}（0x8000=INVISIBLE 0x1=UNAVAILABLE）")


def _place_window(win) -> tuple[int, int, int, int] | None:
    """把窗口摆到它所在显示器的正中，尺寸取该屏 1/2 宽、2/3 高（Win32 直摆）。

    读 MonitorFromWindow/GetMonitorInfoW 的 rcMonitor、写 SetWindowPos，两边在同一个
    坐标空间里，所以混合缩放的多屏也对得上。之前用 GetDpiForSystem 换算 width/height
    再交给 pywebview，它会按 GetDpiForWindow/96 再乘一次——两者不一致时窗口就偏小
    （1920×1080@125% 上实测给成了 768×576）。
    """
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        hwnd = _wait_handle(win)
        if not hwnd:
            _log("拿不到窗口句柄，跳过尺寸设置")
            return None

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD),
                        ("rcMonitor", wintypes.RECT),
                        ("rcWork", wintypes.RECT),
                        ("dwFlags", wintypes.DWORD)]

        hmon = user32.MonitorFromWindow(wintypes.HWND(hwnd), 2)      # MONITOR_DEFAULTTONEAREST
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        if not user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            _log("GetMonitorInfoW 失败，跳过尺寸设置")
            return None
        rc = mi.rcMonitor
        mon_w, mon_h = rc.right - rc.left, rc.bottom - rc.top
        w, h, x, y = fit_rect(rc.left, rc.top, mon_w, mon_h)

        # resizable=False 只是把最大化按钮禁用成灰色；要真去掉得清窗口样式位
        _strip_frame(hwnd)

        user32.SetWindowPos(wintypes.HWND(hwnd), 0, x, y, w, h,
                            0x0004 | 0x0010 | 0x0020)   # SWP_NOZORDER|SWP_NOACTIVATE|SWP_FRAMECHANGED
        backend.WINDOW_INFO = {"monitor": f"{mon_w}x{mon_h}", "window": f"{w}x{h}"}
        _log(f"显示器 {mon_w}×{mon_h} → 窗口 {w}×{h} @ ({x}, {y})")
        return w, h, x, y
    except Exception as exc:
        _log(f"窗口定位失败：{exc!r}")
        return None


def _open_pywebview(url: str) -> bool:
    """pywebview 原生窗口；没装或起不来就返回 False。"""
    try:
        import webview
    except Exception:
        return False

    def _window_up():
        _hide_console()
        # 先按窗口实际所在显示器摆尺寸/位置，再显示，避免先闪一个 800×600 再跳
        geo = _place_window(win)
        if win is not None:
            win.show()
            if os.name == "nt":
                # show() 之后 WinForms 会按 MaximizeBox 之类的属性把窗口样式写回去，
                # 而且 show() 是异步的 —— 立刻清一次，再延迟清一次
                def _restrip():
                    hwnd = _window_handle(win)
                    if hwnd:
                        _strip_frame(hwnd)

                _restrip()
                threading.Timer(0.8, _restrip).start()

                def _late():
                    hwnd = _window_handle(win)
                    if hwnd:
                        _strip_frame(hwnd)
                        _probe_frame(hwnd)   # 2.5s 后再读一次：看样式位有没有被 WinForms 写回去

                threading.Timer(2.5, _late).start()
        _log(f"独立窗口已打开（pywebview）：{url}"
             + (f"  窗口 {geo[0]}×{geo[1]} @ ({geo[2]}, {geo[3]})" if geo else "  （尺寸未设置）"))

    icon = _icon_path()
    win = None
    try:
        win = webview.create_window(
            WINDOW_TITLE, url,
            min_size=(360, 400),
            resizable=False,          # → winforms: FormBorderStyle.FixedSingle + MaximizeBox=False
            hidden=True,              # 尺寸由 _place_window 摆，摆好再 show
            text_select=True,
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
