"""窗口几何：在一块显示器矩形里取 1/2 宽、2/3 高，并让两个中心重合。

为什么不在这里做 DPI 换算：Windows 上多屏混合缩放很常见（笔记本 150% + 外接
100%）。pywebview 的 winforms 后端会把传给 create_window 的 width/height 按
GetDpiForWindow/96 再乘一次，而这个值取决于窗口最终落在哪块屏上——create_window
之前根本不知道。曾经按 GetDpiForSystem 换算，在 1920×1080@125% 的屏上把窗口摆成
了 768×576（正好小 20%），用户一眼就看出偏小。

所以这里只做纯矩形运算，坐标系由调用方决定：
  - pywebview 路径：launcher 用 MonitorFromWindow + GetMonitorInfoW 取窗口所在屏的
    rcMonitor，算完直接 SetWindowPos 摆好——读和写在同一个坐标系里，缩放多少都对得上；
  - 浏览器 app 模式：进程没声明 DPI 感知，GetSystemMetrics 给的本来就是逻辑像素，
    与 Chrome 的 --window-size 一致。
"""
from __future__ import annotations


def fit_rect(mon_x: int, mon_y: int, mon_w: int, mon_h: int) -> tuple[int, int, int, int]:
    """在矩形 (mon_x, mon_y, mon_w, mon_h) 里放一个 1/2 宽、2/3 高、居中的窗口。

    返回 (width, height, x, y)，与传入矩形同一坐标系。
    """
    if mon_w <= 0 or mon_h <= 0:
        raise ValueError(f"显示器尺寸无效：{mon_w}×{mon_h}")
    w = mon_w // 2
    h = mon_h * 2 // 3
    return w, h, mon_x + (mon_w - w) // 2, mon_y + (mon_h - h) // 2
