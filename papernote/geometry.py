"""窗口几何：主屏物理分辨率 + 系统 DPI → pywebview 需要的「逻辑」像素尺寸和位置。

pywebview 的 winforms 后端在开窗前就调 SetProcessDPIAware()，之后 .NET 的
Screen.Bounds 是物理像素，而它把我们传的 width/height 又乘一次 DPI 缩放
（_scale = GetDpiForWindow/96）。所以不能直接拿它的 screens() 结果算比例：
150% 缩放的机器上会把窗口算大 1.5 倍。这里统一自己拿物理分辨率和 DPI，
先按比例算物理窗口尺寸，再除回缩放得到逻辑值。
"""
from __future__ import annotations


def fit_window(phys_w: int, phys_h: int, dpi: int = 96) -> tuple[int, int, int, int]:
    """宽 = 主屏 1/2，高 = 主屏 2/3，位置让窗口中心与屏幕中心重合。

    返回 (width, height, x, y)，均为逻辑像素，可直接喂 create_window。
    """
    if phys_w <= 0 or phys_h <= 0:
        raise ValueError(f"屏幕尺寸无效：{phys_w}×{phys_h}")

    scale = max(dpi / 96.0, 1.0)
    w_phys = phys_w // 2
    h_phys = phys_h * 2 // 3
    return (
        round(w_phys / scale),
        round(h_phys / scale),
        round((phys_w - w_phys) / 2 / scale),
        round((phys_h - h_phys) / 2 / scale),
    )
