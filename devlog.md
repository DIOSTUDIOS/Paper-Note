# devlog — Papernote

## v20261229.001 — 浏览器 → dioserver → X5 打印打通

- 分层：`protocol.py`（5178 帧/CRC8/命令集）↔ `raster.py`（文本/图片→48 B 行）↔ `printer.py`（simplepyble 连接与发送）↔ `app.py`（Flask）+ `cli.py`
- ⚠️ 帧/CRC 的基准来自真机抓包，测试里直接用抓到的字节断言（`5178a80001000000ff`、`5178a40001003399ff`、`5178af0002004c1df4ff`），不要从文档抄常量——之前抄错过 `BD`/`A1` 的 CRC
- ⚠️ `crc8(b"123456789") == 0xF4`（poly 0x07 / init 0x00 / MSB-first）
- ⚠️ 必须先发 `A8` 握手再 `A3`，否则打印机静默丢弃所有后续帧
- ⚠️ 光栅位序：`bit0 = 最左，1 = 黑`；PIL 的 "1" 模式是 MSB-first 且 1=白，所以要「反位序 + 取反」
- ⚠️ 文本转 1bit 用硬阈值（`dither=False`），用 Floyd-Steinberg 会在笔画边缘起麻点；照片才用 dither
- 服务：`app.py --port 8899`，`sudo ufw allow 8899/tcp`
- CLI 自检页实测出纸（黑条 + 文字都对）；浏览器页面输入/预览正常
- 状态接口返回固件版本 1.3.3、MTU 245、状态 `000126`
- 下一步：开机自启（systemd --user）、手机/平板也能用同一页面、可选 `BF` 矢量帧逆向
