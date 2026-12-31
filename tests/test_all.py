"""Pure-byte tests: no printer, no network. Ground truth = frames captured off the vendor app.

    python tests/test_all.py        # 直接跑
    python -m pytest tests/         # 装了 pytest 也行
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from papernote import raster                                        # noqa: E402
from papernote.geometry import fit_rect                             # noqa: E402
from papernote.protocol import (ROW_BYTES, build_stream, chunked,  # noqa: E402
                               crc8, frame, parse_notify)

CAPTURED_HANDSHAKE_REQ = "5178a80001000000ff"
CAPTURED_STATUS_REQ = "5178a30001000000ff"
CAPTURED_DENSITY_REQ = "5178a40001003399ff"
CAPTURED_ENERGY_REQ = "5178af0002004c1df4ff"
CAPTURED_VERSION_RESP = "5178a8010a00450003312e332e33000035ff"
CAPTURED_STATUS_RESP = "5178a3010300000126e7ff"


def test_frames_match_capture():
    assert frame(0xA8, b"\x00").hex() == CAPTURED_HANDSHAKE_REQ
    assert frame(0xA3, b"\x00").hex() == CAPTURED_STATUS_REQ
    assert frame(0xA4, b"\x33").hex() == CAPTURED_DENSITY_REQ
    assert frame(0xAF, b"\x4c\x1d").hex() == CAPTURED_ENERGY_REQ


def test_crc8_known_vectors():
    """校验值与真实抓包帧一致（poly 0x07, init 0x00, MSB-first）。"""
    assert crc8(b"\x00") == 0x00
    assert crc8(bytes.fromhex(CAPTURED_DENSITY_REQ[12:-4])) == 0x99
    assert crc8(bytes.fromhex(CAPTURED_ENERGY_REQ[12:-4])) == 0xF4
    assert crc8(b"123456789") == 0xF4


def test_parse_notify():
    v = parse_notify(bytes.fromhex(CAPTURED_VERSION_RESP))
    assert v["valid"] and v["cmd"] == 0xA8 and v["is_response"]
    assert v["version"] == "1.3.3"
    s = parse_notify(bytes.fromhex(CAPTURED_STATUS_RESP))
    assert s["valid"] and s["cmd"] == 0xA3 and s["payload"].hex() == "000126"
    assert not parse_notify(b"\x00\x01\x02")["valid"]


def test_build_stream_shape():
    """帧常量全部来自实测：BD 1e=开始 / BD 19=结束 / A1 3000=走纸 48 点。"""
    rows = b"\x00" * ROW_BYTES * 3
    stream = build_stream(rows, density=0x33, feed_steps=48)
    assert stream.startswith(bytes.fromhex(CAPTURED_DENSITY_REQ))
    assert CAPTURED_ENERGY_REQ in stream.hex()
    assert "5178be0001000309ff" in stream.hex()      # mode
    assert "5178bd0001001e5aff" in stream.hex()      # start
    assert "5178bd000100194fff" in stream.hex()      # end
    assert "5178a10002003000f9ff" in stream.hex()    # feed 48 dots
    assert stream.count(bytes.fromhex("5178a2003000")) == 3   # 3 raster rows
    # 每帧自己的 CRC 都要对
    i = 0
    while i < len(stream):
        ln = stream[i + 4] | (stream[i + 5] << 8)
        body = stream[i + 6:i + 6 + ln]
        assert stream[i + 6 + ln] == crc8(body), f"bad crc at {i}"
        assert stream[i + 7 + ln] == 0xFF
        i += 8 + ln
    try:
        build_stream(b"\x00" * 10)
        raise AssertionError("应当拒绝非整行长度")
    except ValueError:
        pass


def test_chunking_preserves_bytes():
    rows = bytes(range(256)) * 6
    stream = build_stream(rows)
    assert b"".join(chunked(stream, 120)) == stream


def test_raster_bit_order():
    """打印实测：bit0 = 最左，1 = 黑。"""
    img = raster.Image.new("L", (384, 1), 255)
    img.putpixel((0, 0), 0)                          # 最左一个黑点
    rows = raster.to_raster(img, dither=False)
    assert rows[0] & 0x01 == 1 and rows.count(0xFF) == 0

    img = raster.Image.new("L", (384, 1), 255)
    img.putpixel((7, 0), 0)                          # 第一字节最右
    assert raster.to_raster(img, dither=False)[0] == 0x80

    img = raster.Image.new("L", (384, 1), 255)
    img.putpixel((8, 0), 0)                          # 进第二字节的 bit0
    assert raster.to_raster(img, dither=False)[1] == 0x01

    img = raster.Image.new("L", (384, 1), 255)
    img.putpixel((383, 0), 0)                        # 最右一个黑点
    assert raster.to_raster(img, dither=False)[ROW_BYTES - 1] == 0x80

    solid = raster.Image.new("L", (384, 2), 0)
    assert raster.to_raster(solid, dither=False) == b"\xff" * ROW_BYTES * 2

    blank = raster.Image.new("L", (384, 2), 255)
    assert raster.to_raster(blank, dither=False) == b"\x00" * ROW_BYTES * 2


def test_text_render_bounds():
    img = raster.render_text("书包郎错题打印机 X5 电脑打印测试 " * 4, size=30, margin=8)
    assert img.width == 384
    assert img.height > 30
    rows = raster.to_raster(img, dither=False)
    assert len(rows) == ROW_BYTES * img.height
    assert any(rows), "文本应当产生墨点"
    lines, _ = raster.wrap_text("一二三四五六七八九十" * 10, 30, 8)
    assert all(len(ln) > 0 for ln in lines)


def test_image_pipeline():
    """图片：字节装载（透明 PNG 铺白底、EXIF 不炸）→ 缩放到 384 点宽 → 栅格字节数对。"""
    import io as _io
    from PIL import Image as _I
    from PIL import ImageDraw as _D

    def _bytes(img):
        buf = _io.BytesIO()
        img.save(buf, "PNG")
        return buf.getvalue()

    # 透明底 PNG：透明处应该变成白（255），不是黑
    t = _I.new("RGBA", (20, 20), (0, 0, 0, 0))
    gray = raster.load_image_bytes(_bytes(t))
    assert gray.mode == "L" and gray.getpixel((10, 10)) == 255

    # 200x100 线框图 -> 满幅 384x192
    src = _I.new("RGBA", (200, 100), (255, 255, 255, 255))
    d = _D.Draw(src)
    d.rectangle((0, 0, 199, 99), outline=(0, 0, 0, 255), width=8)
    img = raster.load_image_bytes(_bytes(src))
    assert img.size == (200, 100)
    fit = raster.fit_image(img, 384)
    assert fit.size == (384, 192)
    rows = raster.to_raster(fit, dither=False, threshold=128)
    assert len(rows) == ROW_BYTES * 192
    assert any(rows)

    # 反色：0 -> 255
    inv = raster.invert_image(img)
    assert inv.getpixel((0, 0)) == 255 - img.getpixel((0, 0))

    # 指定宽度：120 点宽 -> 居中铺在 384 画布上（左右各留 132 点白边）
    narrow = raster.fit_image(img, 120)
    assert narrow.size == (384, 60)
    assert narrow.getpixel((0, 30)) == 255 and narrow.getpixel((383, 30)) == 255
    assert min(narrow.getpixel((x, 30)) for x in range(240, 260)) < 128   # 右边框在中间段

    # binarize：抖动路径与硬阈值路径都是 1 bit
    assert raster.binarize(img, dither=True).mode == "1"
    assert raster.binarize(img, dither=False, threshold=200).mode == "1"


def test_window_geometry():
    """窗口 = 所在显示器 1/2 宽 × 2/3 高，且窗口中心与屏幕中心重合。

    全区在调用方给的同一坐标系里算（不掺 DPI），读屏和摆窗口都用这套值，
    多屏混合缩放才对得上。曾经按 GetDpiForSystem 换算，1920×1080@125% 上
    给成了 768×576（小 20%），用户一眼看出偏小。
    """
    assert fit_rect(0, 0, 1920, 1080) == (960, 720, 480, 180)
    assert fit_rect(0, 0, 2160, 1440) == (1080, 960, 540, 240)
    # 副屏在主屏右边 / 左边（负坐标）：尺寸按该屏算，位置跟着屏走
    assert fit_rect(1920, 0, 1920, 1080) == (960, 720, 2400, 180)
    assert fit_rect(-1920, 0, 1920, 1080) == (960, 720, -1440, 180)
    # 上下排列、分辨率不同
    assert fit_rect(0, 1080, 2560, 1440) == (1280, 960, 640, 1320)

    for (mx, my, mw, mh) in [(0, 0, 1920, 1080), (0, 0, 2160, 1440),
                             (1920, 0, 1920, 1080), (-1920, 0, 1920, 1080),
                             (0, 1080, 2560, 1440)]:
        w, h, x, y = fit_rect(mx, my, mw, mh)
        assert w == mw // 2 and h == mh * 2 // 3
        assert 2 * x + w == 2 * mx + mw, (mx, my, mw, mh, x, w)      # 中心横坐标相等
        assert abs(2 * y + h - (2 * my + mh)) <= 2, (mx, my, mw, mh, y, h)

    try:
        fit_rect(0, 0, 0, 1080)
        raise AssertionError("应当拒绝无效显示器尺寸")
    except ValueError:
        pass


def run():
    try:                        # Windows 控制台默认 cp1252，直接打印中文会 UnicodeEncodeError
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for fn in fns:
        fn()
        print(f"  ok  {fn.__name__}")
    print(f"\n{len(fns)} 项测试全部通过")


if __name__ == "__main__":
    run()
