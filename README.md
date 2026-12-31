# Papernote

电脑端便签打印：**在窗口里写内容 → 电脑通过蓝牙打到书包郎 X5 迷你热敏打印机**。不需要厂商 App「知无涯」。

协议是从厂商 App 的真实 BLE 空口流量（HCI snoop 抓包）里解出来的，不是猜的。完整协议速查见本文末尾「协议速查」一节（早期的 `x5-printer/` 协议破解仓库已并入本项目，不再单独存在）。

## 交付方式（当前用法）

**Windows 桌面 exe** 是主交付形式：GitHub Releases 下载 `papernote-windows.zip`，解压后双击 `papernote.exe`（本地起窗口，不再依赖任何服务器）。exe 由 GitHub Actions 从本仓库构建（`.github/workflows/build-windows.yml`，打 `v*` tag 自动触发）。

本仓库是唯一源码；dioserver 上的目录是开发与验证环境，不是「Linux 版程序」。

## 用法（Windows 桌面版）

- 输入内容 → 上方 384 点宽的实时预览 + 行数/毫米估算
- 页首「文字 / 图片」切换：图片可以**点选文件、拖进虚线框、或 Ctrl+V 粘贴**（截完图直接贴）；预览显示的就是最终要打的那份 1-bit 图
- 字号 12–72、粗体、图片宽度(mm)/抖动/阈值/反色都在页首「设置」弹窗里；`Ctrl+P` 直接打印
- 顶部徽章显示打印机在线状态、MAC、固件版本
- 打印机参数（名称、浓度、走纸步数、默认字号）也在同一个「设置」弹窗；扫描/连接用的 MAC 走命令行 `papernote connect`
- 窗口大小自动取主显示器：**宽 1/2、高 2/3**，打开时屏幕正中；边框拖不动、右上角没有最大化按钮

命令行（调试/脚本）：

```bash
cd /storage/project/hardware/paper-notes
.venv/bin/python cli.py scan
.venv/bin/python cli.py status
.venv/bin/python cli.py text "今天要交的作业" --size 30
.venv/bin/python cli.py image 错题.png                                    # 满幅 48 mm，照片抖动
.venv/bin/python cli.py image 二维码.png --no-dither --threshold 150     # 线条图用硬阈值
.venv/bin/python cli.py image 印章.png --width-mm 30 --invert            # 打 30 mm 宽 + 反色
.venv/bin/python cli.py test
```

## 开发运行（dioserver，可选）

```bash
cd /storage/project/hardware/paper-notes
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python app.py --port 8911
```

> ⚠️ 2026-12-29：dioserver 上的常驻 8899 Web 服务已下线（进程已停、`ufw allow 8899/tcp` 已撤、`.venv` 已删）。上面的命令只在本地改代码/跑调试时临时用。

> 端口分配：opti 项目占 **8899–8910**，paper-notes 用 **8911–8922**，两边不越界（以前都用 8899，谁先启动另一个就只能复用，窗口里会显示成对方的界面）。

依赖：Flask、Pillow、simplepyble；系统需要中文字体（`fonts-noto-cjk`）。

前提：打印机开机，且**没有被手机知无涯连着**（BLE 一对一，手机占着时电脑扫不到 X5）。

## 结构

```
papernote/protocol.py   5178 帧、CRC8、命令集、打印序列构造
papernote/raster.py     文本/图片 -> 48 字节/行 光栅（384 点）
papernote/printer.py    BLE 连接与发送（simplepyble），握手、状态、进度回调
app.py                  Flask Web：文字/图片页（含设置弹窗）+ /api/preview + /api/image + /api/print + /api/status + POST /config
cli.py                  命令行入口
tests/test_all.py       纯字节测试，基准 = 抓到的真实帧
```

协议层与传输层分开：换 BLE 库（例如 Windows 上的 bleak）只需替换 `printer.py`。

## 协议速查

帧：`51 78 | cmd | 00 | len(2B LE) | payload | crc8(payload) | FF`
CRC8：poly 0x07、init 0x00、MSB-first，只算 payload。
写特征 AE01（`0000ae01-…`，handle 0x0006，write without response），应答在 AE02（0x0008 notify）。
服务 `0000ae30-0000-1000-8000-00805f9b34fb`。

一次打印：

```
A8 00 → A3 00 → A4 33 → AF 4c1d → BE 03 → BD 1e
      → A2 <48 B 行> × N      (384 点，bit0=最左，1=黑)
      → BD 19 → A1 3000 → A3 00
```

**`A8` 握手必须最先发**，否则打印机不进入可打印状态，后续帧全被静默丢弃 —— 这是本项目之前所有尝试失败的唯一原因。

| cmd | payload | 含义 |
|---|---|---|
| A8 | `00` | 握手，应答里带固件版本（X5 = `1.3.3`） |
| A3 | `00` | 状态查询，应答 `000126` = 就绪 |
| A4 | `33` | 浓度 |
| AF | `4c1d` | 能量/电压 |
| BE | `03` | 模式 |
| BD | `1e` / `19` | 打印开始 / 结束 |
| A2 | 48 B | 光栅行 |
| A1 | `30 00` | 走纸 48 点 ≈ 6 mm |

## 测试

```bash
.venv/bin/python tests/test_all.py     # 9 项，不需要打印机
```

覆盖：帧字节与抓包一致、CRC8 校验值、应答解析（版本 1.3.3）、打印流结构与每帧 CRC、分块无损、光栅位序（bit0=最左/1=黑）、文本换行边界、图片装载（透明 PNG 铺白底、缩放尺寸、居中留白、反色、抖动/硬阈值两条二值化路）、窗口几何。

## 已知边界

- 打印宽度固定 384 点（57 mm 纸、200 dpi）
- 单次上限 1200 行（≈15 cm），超出会拒绝并提示分次
- 未做鉴权：只适合局域网内使用
- 未解码 `BF` 矢量帧（厂商 App 打错题正文用它）；本项目走光栅路线，不需要它
