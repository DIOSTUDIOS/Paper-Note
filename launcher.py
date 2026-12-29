#!/usr/bin/env python3
"""桌面入口（双击 / exe 用）。

起本地 Flask（127.0.0.1:8899），再用 pywebview 开一个独立窗口；
pywebview 不可用时退回系统浏览器。

环境变量：
  PAPERNOTE_PORT      默认 8899
  PAPERNOTE_NO_OPEN=1 只起服务、不开窗口（CI 冒烟测试用）
"""
from __future__ import annotations

import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser

import app as backend


def _port_busy(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.6)
        return s.connect_ex(("127.0.0.1", port)) == 0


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


def main() -> int:
    port = int(os.environ.get("PAPERNOTE_PORT", "8899"))
    no_open = os.environ.get("PAPERNOTE_NO_OPEN") == "1"
    url = f"http://127.0.0.1:{port}"

    if _port_busy(port):                      # 已有实例：直接开页面，不起第二个服务
        if not no_open:
            webbrowser.open(url)
        return 0

    threading.Thread(
        target=lambda: backend.app.run(host="127.0.0.1", port=port, debug=False,
                                       threaded=True, use_reloader=False),
        daemon=True).start()

    if not _wait_server(url):
        print("服务没能起来", file=sys.stderr)
        return 1

    if no_open:
        while True:
            time.sleep(3600)

    try:
        import webview
        webview.create_window("Papernote", url, width=470, height=800,
                              min_size=(420, 560))
        webview.start()                       # 窗口关闭即退出
    except Exception as exc:
        print(f"pywebview 不可用（{exc}），改用系统浏览器", file=sys.stderr)
        webbrowser.open(url)
        while True:
            time.sleep(3600)
    return 0


if __name__ == "__main__":
    sys.exit(main())
