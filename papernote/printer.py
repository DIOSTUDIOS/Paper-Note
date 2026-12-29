"""BLE transport for the X5 (simplepyble). Kept separate from the protocol layer."""
from __future__ import annotations

import time

import simplepyble

from .protocol import (CHUNK, CMD_HANDSHAKE, CMD_STATUS, ROW_BYTES, build_stream,
                       chunked, frame, parse_notify)

SVC = "0000ae30-0000-1000-8000-00805f9b34fb"
CH_WRITE = "0000ae01-0000-1000-8000-00805f9b34fb"   # handle 0x0006, write w/o response
CH_NOTIFY = "0000ae02-0000-1000-8000-00805f9b34fb"  # handle 0x0008
CH_NOTIFY2 = "0000ae04-0000-1000-8000-00805f9b34fb"


class PrinterBusy(RuntimeError):
    """Printer unavailable: not advertising, or held by the phone app."""


def _adapter():
    try:
        adapters = simplepyble.Adapter.get_adapters()
    except Exception as exc:                          # CI 机器/无蓝牙主机
        raise PrinterBusy(f"本机没有可用的蓝牙适配器（{exc}）") from None
    if not adapters:
        raise PrinterBusy("本机没有可用的蓝牙适配器")
    return adapters[0]


def scan(name: str = "X5", timeout: float = 8.0) -> list[dict]:
    """Advertising printers: [{'name', 'address'}]."""
    a = _adapter()
    a.scan_start()
    found: dict[str, dict] = {}
    t0 = time.time()
    try:
        while time.time() - t0 < timeout:
            for p in a.scan_get_results():
                if p.identifier() == name:
                    found[p.address()] = {"name": p.identifier(), "address": p.address()}
            if found:
                break
            time.sleep(0.3)
    finally:
        a.scan_stop()
    try:                                    # Windows: 已配对设备不出现在广告扫描里
        for p in a.get_paired_peripherals():
            if p.identifier() == name:
                found[p.address()] = {"name": p.identifier(), "address": p.address()}
    except Exception:
        pass
    return list(found.values())


def _peripheral(name: str, address: str, timeout: float):
    """simplepyble can only connect a Peripheral object produced by a scan."""
    a = _adapter()
    a.scan_start()
    t0 = time.time()
    try:
        while time.time() - t0 < timeout:
            for p in a.scan_get_results():
                if p.identifier() == name and (not address or p.address() == address):
                    return p
            time.sleep(0.3)
    finally:
        a.scan_stop()
    return None


def _paired(name: str, address: str):
    """Windows 把已配对的 BLE 设备从广告扫描里藏了起来，只能走这条路。"""
    a = _adapter()
    try:
        devices = a.get_paired_peripherals()
    except Exception:
        return None
    want = (address or "").lower()
    for p in devices:
        try:
            if p.identifier() == name or (want and p.address().lower() == want):
                return p
        except Exception:
            continue
    return None


class Connection:
    """Context manager: connect -> handshake -> print -> disconnect."""

    def __init__(self, name: str = "X5", address: str = "", scan_timeout: float = 10.0):
        self.name, self.address = name, address
        self.scan_timeout = scan_timeout
        self.dev = None
        self.via = ""
        self.notes: list[dict] = []

    def __enter__(self):
        self.dev = _peripheral(self.name, self.address, self.scan_timeout)
        self.via = "advertising"
        if self.dev is None:
            self.dev = _paired(self.name, self.address)
            self.via = "paired"
        if self.dev is None:
            raise PrinterBusy(
                f"没找到打印机 {self.name}（手机知无涯可能正连着它，或打印机没开机；"
                f"Windows 里配对过的设备会自动走配对通道）")
        self.dev.connect()
        time.sleep(0.4)
        if not self.dev.is_connected():
            raise PrinterBusy("连接失败（打印机可能正被其它设备占用）")
        self.address = self.dev.address()
        for ch in (CH_NOTIFY, CH_NOTIFY2):
            try:
                self.dev.notify(SVC, ch, self._on_notify)
            except Exception:
                pass
        return self

    def __exit__(self, *exc):
        try:
            if self.dev and self.dev.is_connected():
                self.dev.disconnect()
        except Exception:
            pass

    def _on_notify(self, data):
        self.notes.append(parse_notify(bytes(data)))

    def _handshake(self, wait: float = 0.25):
        self.dev.write_command(SVC, CH_WRITE, frame(CMD_HANDSHAKE, b"\x00"))
        time.sleep(wait)
        self.dev.write_command(SVC, CH_WRITE, frame(CMD_STATUS, b"\x00"))
        time.sleep(wait)

    def info(self) -> dict:
        """Version + raw status payload, for the UI status badge."""
        self.notes.clear()
        self._handshake(wait=0.5)
        version = next((n.get("version") for n in self.notes if n.get("version")), None)
        status = next((n for n in self.notes if n.get("cmd") == CMD_STATUS), None)
        return {"version": version, "status": status["payload"].hex() if status else None,
                "mtu": self.dev.mtu(), "address": self.address}

    def print_rows(self, rows: bytes, density: int = 0x33, feed_steps: int = 48,
                   progress=None) -> dict:
        if len(rows) % ROW_BYTES:
            raise ValueError(f"光栅长度必须是 {ROW_BYTES} 的整数倍")
        self.notes.clear()
        self._handshake()
        stream = build_stream(rows, density=density, feed_steps=feed_steps)
        blocks = list(chunked(stream, CHUNK))
        total_rows = len(rows) // ROW_BYTES
        for i, block in enumerate(blocks):
            self.dev.write_command(SVC, CH_WRITE, block)
            time.sleep(0.006)
            if progress:
                progress(int(total_rows * (i + 1) / len(blocks)), total_rows)
        time.sleep(1.2)
        return {"rows": total_rows, "bytes": len(stream),
                "replies": [n["raw"] for n in self.notes]}
