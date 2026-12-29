"""5178 protocol for the Shubaolang X5 mini thermal printer.

Frames and the command sequence were confirmed by capturing the vendor app's
BLE traffic (HCI snoop log), not guessed. See README / devlog.
"""
from __future__ import annotations

PRINT_WIDTH = 384                 # dots
ROW_BYTES = PRINT_WIDTH // 8      # 48 bytes per raster row
DOTS_PER_MM = 7.87                # 200 dpi


def crc8(data: bytes) -> int:
    """CRC-8, poly 0x07, init 0x00, MSB-first, no reflection."""
    crc = 0
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = ((crc << 1) ^ 0x07) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


def frame(cmd: int, payload: bytes = b"") -> bytes:
    """51 78 | cmd | 00 | len(2B LE) | payload | crc8(payload) | FF"""
    payload = bytes(payload)
    return (b"\x51\x78" + bytes([cmd & 0xFF, 0x00])
            + len(payload).to_bytes(2, "little")
            + payload + bytes([crc8(payload), 0xFF]))


def parse_notify(data: bytes) -> dict:
    """Decode a printer notification (3rd byte is 01 for responses)."""
    out = {"raw": data.hex(), "cmd": None, "payload": b"", "valid": False}
    if len(data) < 8 or data[:2] != b"\x51\x78":
        return out
    cmd, resp, ln = data[2], data[3], data[4] | (data[5] << 8)
    if len(data) < 6 + ln + 2:
        return out
    payload = data[6:6 + ln]
    out.update(cmd=cmd, payload=payload,
               valid=(data[6 + ln] == crc8(payload) and data[7 + ln] == 0xFF),
               is_response=resp == 0x01)
    if cmd == 0xA8:                       # version info
        ver = payload[3:].split(b"\x00", 1)[0]
        out["version"] = ver.decode("ascii", "replace")
    return out


# --- commands -----------------------------------------------------------------

CMD_HANDSHAKE = 0xA8     # must come first, else every later frame is dropped
CMD_STATUS = 0xA3
CMD_DENSITY = 0xA4       # 0x33 in the vendor app
CMD_ENERGY = 0xAF        # 4c 1d
CMD_MODE = 0xBE          # 0x03
CMD_START = 0xBD         # 0x1e begin / 0x19 end
CMD_RASTER = 0xA2        # 48 bytes = one row, bit0 = leftmost, 1 = black
CMD_FEED = 0xA1          # 2B LE steps (0x30 = 48 dots ~ 6 mm)

CHUNK = 120              # the vendor app chunks the stream at MTU-3 bytes


def build_stream(rows: bytes, density: int = 0x33, energy: bytes = b"\x4c\x1d",
                 mode: int = 0x03, feed_steps: int = 48) -> bytes:
    """Body of a print job: setup + raster rows + tail. Rows must be ROW_BYTES aligned."""
    if len(rows) % ROW_BYTES:
        raise ValueError(f"raster must be a multiple of {ROW_BYTES} bytes")
    parts = [frame(CMD_DENSITY, bytes([density & 0xFF])),
             frame(CMD_ENERGY, bytes(energy)),
             frame(CMD_MODE, bytes([mode & 0xFF])),
             frame(CMD_START, b"\x1e")]
    parts += [frame(CMD_RASTER, rows[i:i + ROW_BYTES])
              for i in range(0, len(rows), ROW_BYTES)]
    parts += [frame(CMD_START, b"\x19"),
              frame(CMD_FEED, bytes([feed_steps & 0xFF, (feed_steps >> 8) & 0xFF])),
              frame(CMD_STATUS, b"\x00")]
    return b"".join(parts)


def chunked(stream: bytes, size: int = CHUNK):
    for i in range(0, len(stream), size):
        yield stream[i:i + size]
