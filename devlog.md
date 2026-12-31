# devlog — Papernote

## v20261231.018 — 能打印图片了（0.2.18）

- 需求：知无涯 App 能打印图片，paper-notes 只能打文字。底层其实一直会打（`cli.py image`），缺的是界面入口
- 主页面加「文字 / 图片」切换：图片模式三种入口 —— 点选文件、把文件拖进虚线框、截完图直接 **Ctrl+V 粘贴**
- 预览显示的就是最终要打的那份 **1-bit 图**（抖动网点、阈值切边都看得见），旁边标「约 X 行 · Y mm」
- 设置弹窗新增「图片」组：**图片宽度 mm**（1–48，48 = 384 点满幅）、**照片抖动**（照片开；二维码/线条图关掉才不糊）、**黑白阈值**、**反色**（黑底白字图）
- 新端点 `POST /api/image`：`{image: dataURL}` → PNG，行数 / 毫米放在响应头 `X-Rows` / `X-Mm`，省得把同一张大图传两遍；`POST /api/print` 认 `image` 字段，没有就当文字打
- CLI 同步补齐：`cli.py image 图.png --width-mm 40 --no-dither --threshold 150 --invert`
- 装载图片两个坑提前填了：手机照片的 **EXIF 方向**（不转置会打歪）、PNG **透明像素**（先铺白底，否则透明处打脏点）
- 缩放换 LANCZOS，指定宽度时允许放大（选「宽度 30 mm」就是要它打那么宽），不满幅居中
- 上传上限 40 MB（`MAX_CONTENT_LENGTH`）；单张仍限 1200 行，图片超了提示「把设置 → 图片宽度调小」
- 验证：9 项测试全过（新增 `test_image_pipeline`：透明底、缩放尺寸、居中留白、反色、binarize 两条路）；起 Flask 实测 `/api/image` 返回 PNG + `X-Rows=189 X-Mm=24.0`、坏 base64 返 400「读不出这张图片」、`/api/print {image}` 正常建任务
- ⚠️ **CSS 作者写的 `display` 会盖掉 `[hidden]`**：`.imgbox{display:flex}` 让 `el.hidden = true` 完全失效，切回文字模式时图片面板还赖着。补了 `.imgbox[hidden]{display:none}`。以后凡是要用 `hidden` 切换的元素，别在 CSS 里给它 display
- ⚠️ 图片参数（宽度 / 抖动 / 阈值 / 反色）只在设置弹窗里给，`/api/image` 与 `/api/print` 都从设置读 —— 预览和打印因此永远一致，主页面保持没有开关
- ⚠️ `app.py` 里的 `VERSION` 之前落后于 tag（tag 已到 .017 而 VERSION 还写 0.2.15）。以后每次发版必须同时改 `VERSION` 与打 tag，二者一起看才算数

## v20261231.017 — 内容多了输入区被挤出窗口

- 现象：输很多行之后预览变长，把下面的输入区挤出窗口（用户报「预览区会把输入区往下挤，导致页面显示不了输入区」）
- 原因：布局是「预览 `flex:none` + 输入 `flex:1`」——预览高度按内容长，输入区虽有 `flex:1` 但 textarea 有 `min-height:120px` 兜底，长文本时总高度超出窗口，被 `main{overflow:hidden}` 裁掉
- 修法：**让会长的预览去滚，不该动的输入区给死高度**：`.card.preview{flex:1 1 auto;min-height:0;overflow:auto}`（预览内部滚动）+ `.card.input{flex:none}` + `textarea{height:110px;flex:none;overflow:auto}`
- 验证：起 Flask 用共享浏览器灌 30 行文本 → `pageHeight == viewport`（整页不滚）、`inView` 里 `#printBtn` 仍在 → 输入区和打印按钮不会被挤掉

## v20261231.016 — 严重误伤：把同名的 Explorer 文件夹窗口当成自己程序改了

- 用户报「打开 v015 之后其他文件夹也不能改尺寸、最小化、最大化了」→ 取证：`capture app=explorer.exe mode=som` 里那个标题为 **papernote** 的文件夹窗口标题栏只剩 `Button '关闭'`，而且它被摆成了 960×720
- 根因：`_window_handle()` 在 `win.native` 还没好时回退 `FindWindowW(None, "Papernote")`。**FindWindow 不区分大小写、且窗口标题就是程序名**，用户正好开着一个叫 `papernote` 的 Explorer 窗口 → 拿到的是 Explorer 的句柄 → 清了它的样式位 + `SetWindowPos` 改了它的位置尺寸（`WS_THICKFRAME` 被清 ⇒ 拖不动）
- 修法：**删掉 FindWindow 兜底**，只认 `win.native`（拿不到就 `_wait_handle` 等）；另加 `_window_pid(hwnd) != os.getpid()` 自检，`_strip_frame` 和 `_place_window` 都挡一道，句柄不属于自己进程就直接不动并写日志
- ⚠️ 教训：**绝不用「窗口标题」当身份**。程序自己的窗口标题=程序名，而用户机器上出现同名窗口的概率很高（打开本程序的文件夹、别的同名程序）。要身份就查 `GetWindowThreadProcessId` 的 pid
- 已经改坏的那个 Explorer 窗口要关掉重开才会恢复（样式是按窗口存的，新窗口不受影响）

## v20261231.015 — 标题栏只留 ✕（连最小化一起清）

- v014 探针结果：`GetTitleBarInfo` 里最大化按钮状态 = `0x1`（UNAVAILABLE），样式位 `0x16CA0000` 里确实没有 `WS_MAXIMIZEBOX` —— 说明 Windows 对「没有 `WS_MAXIMIZEBOX` 但还有 `WS_MINIMIZEBOX`」的窗口**就是画一个灰色禁用方块**，清样式位清不掉它
- 用户选定方案：**去掉最小化按钮，标题栏只留 ✕**。`_strip_frame` 的掩码加上 `WS_MINIMIZEBOX (0x00020000)`，日志同时打最大/最小化位
- 顺手删掉 `_probe_frame`（诊断用完了），只保留 0.8s / 2.5s 两次补清样式位
- 现状（v014 起)：窗口 960×720 @ (480,180)，页面 flex 撑满不滚动，边框拖不动

## v20261231.014 — 加探针：2.5 秒后再读样式位 + 标题栏按钮状态

- v013 加了 `RedrawWindow` 重画标题栏，UIA 里 `Button '最大化'` 仍在 → 要么样式位被 WinForms 又写回去，要么 Windows 对「无 `WS_MAXIMIZEBOX`」的窗口就是画一个禁用按钮
- 加 `_probe_frame(hwnd)`：`GetWindowLongW(GWL_STYLE)` + `GetTitleBarInfo`（`rgstate[3]` = 最大化按钮，`0x8000=INVISIBLE` / `0x1=UNAVAILABLE`），2.5s 后重新清一次并打日志 → 一次就能分清是哪种
- 结论出来再决定：写回去就持续抑制；Windows 画禁用按钮就只能自绘标题栏（或放弃「去掉」只保留「禁用」）

## v20261231.013 — 样式位清了但标题栏没重画

- v012 日志证实：`0x16CA0000`（`WS_SYSMENU|WS_MINIMIZEBOX`，无 `WS_MAXIMIZEBOX`/`WS_THICKFRAME`），可 UIA 树里 `Button '最大化'` 还在、截图里还是个灰方块
- 原因：`SetWindowPos(SWP_FRAMECHANGED)` 只让系统重算客户区缓存，**不会重画标题栏** → 加 `RedrawWindow(hwnd, None, None, RDW_FRAME|RDW_INVALIDATE|RDW_UPDATENOW|RDW_ALLCHILDREN)`
- 备注：`resizable=False` 时按钮本来就点不动（只是画成灰色），所以这是纯观感问题，但用户明确要求「去掉」

## v20261231.012 — 取窗口句柄是个竞态：`start(func)` 的线程可能跑在建窗之前

- v011 日志（`data/launcher.log`，就在 exe 旁边）写的是「拿不到窗口句柄，跳过尺寸设置」→ 窗口又退回默认 800×600（`/api/state` 里 `window:{}` 可以确认）
- 根因：`webview.start(func)` 里 `func` 是**另起线程**执行的（`webview/__init__.py` 里 `threading.Thread(target=func).start()`），它可能比 winforms 的建窗线程更早跑 → 那时 `win.native` 还是 None、`FindWindowW` 也找不到窗口。v008 赢了这个竞态，v011 输了
- 改法：`_wait_handle(win, 5s)` —— 每 50ms 轮询 `win.native.Handle` / `FindWindowW`，拿到句柄再摆尺寸，然后再 `show()`
- 另外把 `_strip_frame` 的结果打进日志（`清样式位后：0x… 最大化位=False`），这样窗口样式是否真改掉在日志里能直接看到，不用靠截图猜
- ⚠️ 教训：`window.native` 和 `FindWindowW` 都要当「可能还没好」处理，别假设 `start(func)` 时窗口已建好

## v20261231.011 — 摆窗口那次重构漏了 `import ctypes`，被 except 吞掉 + 日志看不见

- v010 实测 `/api/state` 里 `window:{}`：`_place_window()` 抛 `NameError`（局部 `from ctypes import wintypes` 但没 `import ctypes`）→ 被 `except Exception` 兜住 → 只 `print` 一句 → exe 是 `--noconsole`，**print 的内容没人看得见** → 窗口悄悄退回默认 800×600
- 修法 1：`ctypes` 提到 launcher 模块顶层 import（这类「只在调用时才炸」的 NameError 根上断掉）
- 修法 2：新增 `_log()` —— 同时写 `data/launcher.log`，窗口尺寸/失败原因都能事后查（`%APPDATA%` 下那个 `_internal/data/`）
- 修法 3：`show()` 是异步的，样式位要在显示后立刻清一次、再延迟 0.8s 清一次（`threading.Timer`）
- ⚠️ 教训：noconsole 打包的程序，诊断信息必须落文件；`except Exception` 只 print 等于把问题吞了

## v20261231.010 — 最大化按钮：show() 之后要再清一次样式位

- v009 只在窗口隐藏时清了 `WS_MAXIMIZEBOX | WS_THICKFRAME`，结果**用户截图里灰方块还在**：WinForms 的 `Form.show()` 会按它自己的 `MaximizeBox` 属性把样式位写回去
- 改法：抽 `_strip_frame(hwnd)`；`_place_window()` 里清一次（摆好尺寸），`win.show()` 之后再清一次（`_window_handle(win)` 重新取句柄）。两次都带 `SWP_FRAMECHANGED` 让新样式立即生效
- ⚠️ 教训：WinForms 的 `MaximizeBox=False` 只是**禁用**（灰色按钮仍在），要它消失只能直接改 `GWL_STYLE`

## v20261231.009 — 真去掉最大化按钮；页面撑满窗口不滚动

- **`resizable=False` 并不「去掉」最大化按钮**：winforms 只是把 `MaximizeBox=False`，按钮还在、画成灰色（用户截图里能看到）。要真没有，得清窗口样式位：`GetWindowLongW(hwnd, GWL_STYLE) & ~(WS_MAXIMIZEBOX | WS_THICKFRAME)` → `SetWindowLongW` → `SetWindowPos(..., SWP_FRAMECHANGED)`。`WS_THICKFRAME` 一起清掉，缩放边框也没了
- **页面不再滚动**：窗口固定 960×720 后，原来 textarea 固定 200 高 + 预览卡片撑出滚动条。改成 flex：`main{overflow:hidden}` → `.wrap` 纵向 flex → `.card.preview{flex:none}` / `.card.input{flex:1}` → `textarea{flex:1;resize:none}`。页面正好填满 2/3 屏高
- 验证：CI run 52895825178（v008）成功；在用户机器上跑 v008 后 `curl 127.0.0.1:8911/api/state` → `{"window":{"monitor":"1920x1080","window":"960x720"}}`，尺寸已对

## v20261231.008 — 修窗口偏小：不再推算 DPI，改用 Win32 在同一坐标系里摆

- **上一版为什么偏小**：我按 `GetDpiForSystem()` 把「物理像素 ÷ 缩放」换算后交给 `create_window`，而 pywebview 的 winforms 后端又按 `GetDpiForWindow(hwnd)/96` 乘一次。用户机器是笔记本 2160×1440 + 外接 1920×1080 多屏，两个 DPI 不一致（系统 120、窗口落到的屏 96）→ 实际摆出 **768×576**，比应有的 960×720 小 20%，用户一眼看出不对
- **改法（彻底不碰 DPI）**：`create_window(hidden=True, resizable=False)` 建窗 → 在 start 回调里 `MonitorFromWindow` + `GetMonitorInfoW` 取窗口所在屏的 `rcMonitor` → `fit_rect` 算 1/2 宽、2/3 高、居中 → `SetWindowPos` 直接用这套值 → `window.show()`。读屏和摆窗口在**同一个坐标空间**，多屏混合缩放都对得上；hidden 建窗也避免了先闪一个 800×600
- `papernote/geometry.py` 从 `fit_window(phys, dpi)` 改成 **`fit_rect(mon_x, mon_y, mon_w, mon_h)`**：纯矩形运算，支持副屏负坐标；单测覆盖 1920×1080 / 2160×1440 / 右接屏 / 左接屏(负坐标) / 上下排列，并断言窗口中心 == 屏幕中心
- Edge/Chrome app 模式走 `_primary_rect()`：这条路径进程不声明 DPI 感知，`GetSystemMetrics` 给的本来就是逻辑像素，和 Chrome 的 `--window-size` 同单位
- **可自检**：`/api/state` 新增 `window: {monitor, window}`（launcher 摆好后写 `app.WINDOW_INFO`），设置弹窗底部直接显示「显示器 1920×1080 · 窗口 960×720（本屏 1/2 宽、2/3 高，居中）」——以后窗口尺寸不对，看这行就能定位
- ⚠️ 上一版那条「`SetProcessDPIAware` 后 GetSystemMetrics 才是物理像素、要除回 scale」的思路本身是脆的：**不要自己去凑 pywebview 的缩放系数**，让它算不了的部分（摆窗口）就别经它手

## v20261231.007 — 窗口尺寸/位置：半屏宽、2/3 屏高、居中、锁死不可缩放

- **窗口尺寸来自真实显示器**：`launcher._window_geometry()` 用 ctypes 取主屏分辨率（`SM_CXSCREEN/CYSCREEN`）和系统 DPI，窗口 = **主屏 1/2 宽 × 2/3 高**，位置让窗口中心与屏幕中心重合（`x=(屏宽-窗宽)/2`）。`resizable=False` → winforms 后端自动给 `FormBorderStyle.FixedSingle`（边框拖不动）+ `MaximizeBox=False`（右上角没有最大化按钮）
- 新增 `papernote/geometry.py::fit_window()` 把纯数学抽出来，方便单测；退回 Edge/Chrome app 模式时用同一套值（`--window-size` / 新增 `--window-position`）
- **设置弹窗居中**：CSS 明确写 `position:fixed; inset:0; margin:auto`（不再依赖 UA 默认），弹窗对角线交点与窗口视口交点重合
- ⚠️ **DPI 是真坑**：pywebview 的 winforms 后端在开窗前就调 `SetProcessDPIAware()`，之后 .NET 的 `Screen.Bounds` 是**物理**像素，而它把我们传给 `create_window` 的 width/height 又按 `_scale = GetDpiForWindow/96` 乘一次。所以不能拿 `webview.screens()` 的返回值直接算比例——150% 缩放的机器上窗口会大 1.5 倍（2160 屏给成 1620）。正确做法：`SetProcessDPIAware()` 后取物理分辨率 → 在物理像素上按比例算 → **除回 scale** 得到逻辑值
- ⚠️ **没有交互桌面时 GetSystemMetrics 会给假数值**：实测在 SSH 会话里跑是 `1024×768 @96dpi` 且 `SM_CXVIRTUALSCREEN = 3×3`。已加护栏：虚拟屏幕 < 640×480 就当读不到，退回 pywebview 默认居中尺寸，不开一个莫名其妙的窗口
- 多屏说明：按**主屏**居中（`SM_CXSCREEN` 只反映主屏）
- 验证：新增 `test_window_geometry` —— 2160×1440@150% → `720×640 @ (360,160)`；1920×1080@100% → `960×720 @ (480,180)`；1366×768@125% → `546×410 @ (273,102)`；并断言物理上确实居中（窗宽×scale + 两侧空 = 屏宽）。8 项测试全通过

## v20261231.006 — 设置改成弹窗，删掉页脚与快捷键提示

- **设置不再是独立页面**：`templates/index.html` 里加 `<dialog id="cfg">`（原生 dialog，::backdrop 遮罩），页首「设置」按钮 `showModal()`；字段分三组（打印内容 / 出纸 / 打印机），初始值仍由服务端 `{{ s.* }}` 填。保存走 `fetch POST /config`（JSON），存完关弹窗 + 页面提示「设置已保存，预览按新字号 / 粗体重算」并立刻重新取预览
- **删掉 `templates/config.html`** 与 `POST /config/save`（只有那个页面用它）。`GET /config` 保留但只 `redirect("/")`，旧书签不会报错
- **删掉页脚**（`Papernote · 打印走 dioserver 的蓝牙，纸张 57 × 26 mm`）和输入区的 `Ctrl+P 直接打印 · 字号与粗体在「设置」里调` 提示。快捷键本身留着，另外加了保护：**弹窗开着时 Ctrl+P 不触发打印**
- CI 冒烟断言换成弹窗版：`POST /config` 必须回 `"font_size": 36` 与 `"bold": true`；主页必须含 `id="cfg"`、`value="36"`、粗体 `checked`，且**不得**出现 `<footer>` 与 `<kbd>`（这两条直接把「删掉的文案又长回来」挡住）
- ⚠️ 弹窗保存依赖 JSON 接口，别再把它改回 HTML 表单跳转：表单里要 `e.preventDefault()`，否则 dialog 内的 `<form method="post">` 会让整页跳转、弹窗状态全丢
- 验证：`GET /` 200 且 `footer?=0 kbd?=0 dialog?=1`；`POST /config` 返回 `{"ok":true,"settings":{...36, bold true, margin 12, density 85, feed_steps 64}}`；再 `GET /` 弹窗里 `value="36"`、`id="bold" checked`；`GET /config` → 302 → `/`；7 项单测通过

## v20261231.005 — 修 v20261231.004 的两个问题：设置页保存报错、图标看着没换

- **设置页保存报错（根因是我上一版引入的）**：页面表单我改成 `action="/config/save"`，但后端只有 `@app.post("/config")`（返回 JSON，旧页面是用 JS `fetch` 提交的）→ 提交打到不存在的路由。修法：新增 `@app.post("/config/save")`，存完 `302` 回 `/config?saved=1` 并显示「已保存」；`/config` 的 JSON 接口保留给脚本用；两边共用 `_apply_form()`。`config_page()` 补 `saved` 变量
- **图标「未更换」的核实方法**：解析 `assets/app.ico` 的 7 个条目（16/24/32/48/64/128/256），逐个在 `papernote.exe` 里做字节搜索 → **7/7 命中**（偏移 305160–317216），说明 `--icon` 确实生效、新图标已经嵌进 exe。剩下看不到新图标只有两种情况：① Explorer 图标缓存（同名同路径覆盖解压最容易撞）→ `ie4uinit.exe -show` 或换个新目录解压；② 窗口/任务栏图标。后者已加固：`launcher._icon_path()` 显式传给 `webview.start(icon=...)`（winforms 后端读 `_state['icon']`；不传时它走 `ExtractIconW(sys.executable, 0)`，撞上缓存就没辙）
- CI 冒烟加了一条防回归：`POST /config/save` 后断言返回页面里 `value="36"` 且粗体 `checked`，「页面和接口对不上」这类问题以后 CI 直接红
- ⚠️ `curl -X POST -L` 会把 **POST 重放到跳转后的地址**，测 302 流程要拆成两步（先只看 `%{redirect_url}`，再单独 GET）。我第一遍就是这么误判成「保存没生效」的
- ⚠️ YAML 折叠块（`run: >`）里不要用 PowerShell 反引号续行：折叠成一行的时候反引号变成转义空格，命令会碎。要续行就用 `run: |` 字面块
- 验证：dioServer 临时 venv 上 `POST /config/save` → 302 → `/config?saved=1`，页面出现「已保存，刷新便签页即生效」，`data/settings.json` 写入 `font_size 36 / bold true / margin 12 / density 85 / feed_steps 64`；粗体回落再测一遍（设置开：不传参 == `bold=1`；设置关：不传参 == `bold=0`），7 项单测通过

## v20261231.004 — 图标重做、配色对齐 opti、主页改上下布局

- **图标**：原来那个既丑又和功能无关。新增 `assets/make_icon.py`（Pillow 画的扁平图标，4x 超采样再缩放），形象是「深色打印机机身 + 出纸口 + 往下伸出的白色小票（撕口锯齿 + 几行字）」，底色直接用 opti 的紫 `#705dcf`。产物 `assets/app.ico`（16/24/32/48/64/128/256 多尺寸）+ `assets/app.png`。以后要改图标改脚本重跑，不要手 P 图
- **配色统一**：两个页面都换成 opti 页面里那套 Obsidian light 变量（`--interactive-accent:#705dcf`、`--background-modifier-border:#dddddd`、`--radius:6px`、14px 字号、`-apple-system,"Segoe UI","Microsoft YaHei"`）。页首也照 opti 的结构：左侧状态 chip + 右侧 `.btn` 按钮、`padding:10px 20px` sticky、底边框 1px；主页和设置页 `max-width:760px` 一致、页脚文案一致
- **主页布局**：预览区在上、输入区在下（原来左右两栏）。去掉输入区的字号、粗体开关 —— 设置页里已有，主页只留一行提示「字号与粗体在「设置」里调」
- ⚠️ **删开关之前先补接口回落**：`/api/preview`、`/api/estimate` 原来写的是 `request.args.get("bold") in ("1","true","on")`，**不传 = False**，并不会用设置里的值。直接删开关会让「粗体」设置静默失效。已加 `_bool(value, default)`：参数缺省才回落到 `load_settings()`。`/api/print` 本来就有 `data.get("bold", s["bold"])` 回落
- 新增 `/favicon.ico` 路由（读 `assets/app.ico`），CI 打包加 `--add-data=assets:assets`，冒烟里加 favicon 检查，否则 exe 里没 assets 会 404
- ⚠️ `<img>` 没有 src 时浏览器会显示破图图标：空内容时要 `display:none` 藏掉图片、只留空状态文案
- 验证：dioServer 上临时 venv 跑 Flask，`/api/estimate` rows 52 / 6.6 mm、`/api/preview` 384×52 灰度 PNG、`/config` 200、`/favicon.ico` 21318 B；共享预览浏览器里确认主页「预览在上输入在下」、设置页与主页同配色同页首

## v20261231.003 — 默认端口 8899 → 8911，避开 opti 的端口段

- 现象：双击 `papernote.exe` 一切正常，再打开 `opti.exe`，opti 的窗口里显示的是 paper-notes 的页面
- 根因：**两个程序默认端口都是 8899**。`opti.exe`（2026-12-29 那版，装在 `C:\opti\`）的复用判断只看「端口通不通」、没有身份校验，于是把 papernote 的服务当成自己的实例，pywebview 窗口直接加载 `http://127.0.0.1:8899`
- 定位方法（笔记本 PowerShell）：`Get-NetTCPConnection -State Listen -LocalPort 8899` → `OwningProcess` 再用 `Get-Process -Id` 看名字（结果 `papernote`）；`Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match "app=|8899" }` 能看到 `opti.exe` 自己起了 WebView2 但没有任何自己的监听端口 = 复用了别人的
- 改法：paper-notes 默认端口 **8911**（探测段 8911–8922），opti 保持 8899（8899–8910），两段不重叠。`launcher.py` / `app.py --port` / CI 冒烟 URL 同步改
- 顺带修 README 里残留的旧目录名 `/storage/project/hardware/papernote` → `paper-notes`
- ⚠️ 端口是烧在 exe 里的：改完必须重新打包、换掉笔记本上 `C:\Users\amos\Downloads\papernote\` 那份，光改源码不生效
- ⚠️ 这类「窗口里显示成另一个程序」的问题，先查端口归属（`Get-NetTCPConnection`），不要先翻代码

## v20261231.002 — Actions 排队被取消，改在 DIOMateBook 本地打包成功

- GitHub Actions 的 Run 4 与 Run 5 都在 `queued` 约 25 分钟后被 **cancelled**（08:14），期间 githubstatus.com 的 Actions 组件一直是 Normal → 跨年夜 `windows-latest` 排队问题，不是本仓库的问题。本轮交付走本地打包
- 本地打包（DIOMateBook，`C:\Python314` 3.14.11 + PyInstaller 6.x）：137 秒完成，`papernote.exe` 7.6 MB，`dist\papernote` 44.8 MB / 247 文件，zip 23.2 MB → `C:\Users\amos\build\papernote-windows.zip`；PyInstaller 参数与 CI 完全一致（Windows 侧 `--add-data` 分隔符是 `;` 不是 `:`）
- 无头冒烟（SSH 起的进程在 Session 0，只能验服务层）：`/api/state` 正确返回 `app=papernote version=0.2.0`、`/` 8295 B、`/api/estimate` rows=52 mm=6.6、`/api/preview` PNG 817 B（`\x89PNG` 签名正确）、`/config` 4591 B → PASS。**pywebview 窗口层在 Session 0 里看不见，必须双击 exe 验**
- 笔记本上 WebView2 runtime `159.0.4402.78` 与 `msedge.exe` 都在 → 三层退回的前两层都有运行时可用
- CI 的 `pywebview[winforms]` 改成 `pywebview>=6.0`
- ⚠️ **pywebview 6.x 已经没有 `winforms` 这个 extra**，装了会警告 `does not provide the extra 'winforms'`；Windows 后端要的是 pythonnet/clr_loader，装 plain pywebview 会自动带上（dist 里能看到 `Python.Runtime`）
- ⚠️ Windows OpenSSH 默认 shell 是 PowerShell：命令里不能用 `&` 串命令，要么 `;` 要么 `cmd /c`；构建/冒烟都写成纯 stdlib 的 .py 脚本 scp 过去跑，别 inline `python -c`（引号必翻车），也别用 .ps1（UTF-8 无 BOM 会被 GBK 解析器吃掉中文）

## v20261231.001 — 桌面窗口对齐 opti 方案；settings 抽进包，CLI 与 Flask 解耦

- `launcher.py` 重写为三层退回（与 opti/obsidian-plugins-and-themes-installer 同一套）：pywebview 原生窗口 → Edge/Chrome `--app` 模式独立窗口（`--user-data-dir` 指到 `data/webprofile`，专属进程，关窗即退）→ 系统浏览器 + `?nowindow=1`（页面弹 toast 告诉用户怎么停）
- 端口兜底：8899 被占顺次往后试 12 个，全占用系统分配端口；新增 `/api/state` 身份接口（`APP_MARK=papernote`），复用检测只认自家实例——别的程序占着 8899 不会被误认为「已有实例」
- Windows 上独立窗口起来后 `_hide_console()` 隐藏控制台（从 opti 移植）
- `papernote/settings.py`：`load_settings/save_settings/DEFAULTS` 从 `app.py` 抽出进包；`cli.py` 改用包内 settings，**CLI 路径不再 import app.py、不碰 Flask**；exe 运行时数据目录仍跟着 exe 走（`sys._MEIPASS` / `sys.executable` 逻辑移进 settings.py）
- `requirements.txt` 加 `pywebview>=5.0`（CI 里的 `pywebview[winforms]` 安装行保留，winforms 是 Windows 后端 extra）
- 验证（dioserver，临时 venv）：7 项纯字节测试全过；`PAPERNOTE_NO_OPEN=1` 起 launcher，`/` 8295 B、`/api/estimate` rows=52、`/api/preview` PNG 834 B 全 200；第二次启动正确识别「已有实例」并直接退出；`/api/status` 超时是 dioserver 无蓝牙打印机的预期行为（CI 里给 90s）
- ⚠️ Flask 绑端口的探测不能只 `connect_ex`——launcher 先 `socket.bind` 试绑成功才起 Flask，避免把端口判给正在 TIME_WAIT 的旧实例

## v20261229.003 — 交付方式收敛到 Windows exe，dioserver 侧收尾

- 主交付形式确定为 GitHub Release 的 `papernote-windows.zip`（双击 `papernote.exe`，不依赖服务器）
- dioserver 侧 8899 常驻 Web 服务下线：停进程、撤 `ufw allow 8899/tcp`、删 `.venv`（664 KB 源码保留）
- 本仓库是唯一源码，Actions 的 `windows-latest` runner 从它 checkout 构建；不存在「Linux 版代码」可删
- 修掉 README 里指向已删除 `../x5-printer` 的死链（协议速查留在本文）
- ⚠️ `pkill -f "app.py --port 8899"` 在同一个 shell 命令里会匹配到外层 shell 自身、把整条命令一起杀掉；先 `pgrep` 找 PID 再 `kill PID`

## v20261229.002 — Windows 桌面版 + CI 打包

- `launcher.py`：起本地 Flask（127.0.0.1:8899）→ pywebview 独立窗口，不可用时退回系统浏览器；`PAPERNOTE_NO_OPEN=1` 只起服务（CI 冒烟测试用）
- `.github/workflows/build-windows.yml`：tag `v*` 或手动触发 → 装依赖 → 跑纯字节测试 → PyInstaller `--onedir --noconsole` 打包 → 冒烟测试（起 exe 打 `/`、`/api/estimate`、`/api/preview`、`/api/status`）→ zip 上传 Release
- ⚠️ Windows 控制台默认 cp1252，测试里 print 中文直接崩：测试输出强制 utf-8 + workflow 设 `PYTHONUTF8=1`
- ⚠️ PyInstaller 需要 `--collect-all simplepyble/webview/pythonnet/clr_loader` 与 `--hidden-import clr/proxy_tools/bottle`，否则 exe 起来才报缺模块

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
