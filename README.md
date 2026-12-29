# electron-min

`Chromium 161 + Node 26 → Minimal Desktop Runtime` · **`v47.0.0-min.1`** · Windows x64

面向现代桌面应用的深度精简 Electron 47 运行时

- 基于 Chromium 161.0.8214.0 + Node.js v26.15.0 + V8 16.1（N-API 10 / `ABI 154`），100% 保留四级 JIT、Wasm、现代 CSS 与真实渲染沙箱
- 物理剥离非桌面浏览器冗余与全量统计遥测，外置 `2.50 KiB` 热插拔 `min_webgl.dll`，主程序仅导入 `KERNELBASE`、`KERNEL32`、`ntdll` 3 个系统底层 DLL
- 内置空闲 V8 堆 / Wasm / PartitionAlloc Zstd 内存压缩与冷内置模块 Brotli 打包，零修改直跑 Microsoft VS Code、Min Browser 与 massCode

## 快速开始

环境要求：Windows 10/11 x64、Visual Studio 2022 C++ 工具链、Windows 11 SDK、`depot_tools` 与 Python 3.11+

```bash
python script/apply_all_patches.py patches/config.json
python script/min/build.py
python script/min/post-build.py
python script/min/check-release.py
```

| 命令 / 运行参数 | 用途 |
| --- | --- |
| `python script/min/build.py` | 执行 GN 生成、精简 Blink IDL 生成、Siso 编译链接并解包运行时 |
| `python script/min/build.py --skip-idl` | 跳过 IDL 重新生成，仅执行增量编译重链与解包 |
| `python script/min/post-build.py` | 解包 `dist.zip`、套用精简 `icudtl.dat` 并执行启动冒烟校验 |
| `python script/min/slim-icudtl.py` | 生成仅保留中英核心语言与完整断词表的 `3.10 MB` `icudtl.dat` |
| `python script/min/check-release.py` | 校验编译宏、PE 导出导入契约、`min_webgl.dll` 与冗余 `.pak` 零残留 |
| `python script/min/verify-vscode.py` | 运行零补丁 Microsoft VS Code 隔离进程全链路实机 E2E 验收 |
| `python script/min/bench-archive.py` | 执行与官方 Electron 同剔除规则、同 7-Zip 参数的公平压缩基准测试 |
| `--min-memory-preset=<0\|1\|2>` | 内存档位：`0` 关闭空闲压缩，`1` 默认均衡档，`2` 激进低内存档 |
| `--min-lean-threads` | 启用精简线程池上限并折叠非必要后台工作线程组 |
| `--min-trim-idle=<0\|1>` | 控制进程进入长空闲态后的工作集物理页主动回收 |
| `--min-discard-hidden` | 窗口隐藏后自动冻结并回收后台渲染器资源，恢复显示时按需重载 |

运行时目录（共 12 个文件）：`electron.exe`、`min_webgl.dll`、`icudtl.dat`、`v8_context_snapshot.bin`、`resources.pak`、`chrome_100_percent.pak`、`chrome_200_percent.pak`、`locales/{en-US,zh-CN,zh-TW}.pak`、`LICENSE`、`version`

## 内核与内存

| 子系统 | 范围 |
| --- | --- |
| 执行引擎 | V8 16.1 四级 JIT（`Sparkplug` / `Maglev` / `TurboFan` / `Turboshaft`）、WebAssembly `Liftoff` + SIMD、`/O2` + PGO + ThinLTO |
| 渲染与排版 | 完整 Blink HTML5 / DOM、现代 CSS（Grid、Subgrid、`@container`、`:has()`、`@layer`、`oklch`、View Transitions）、SVG、MathML、Canvas 2D |
| 图形与沙箱 | ANGLE D3D11 硬件加速、热插拔 `min_webgl.dll`（WebGL 1 / 2，移除后自动退化为纯 2D 运行时）、真实 Windows 渲染器沙箱与 `contextIsolation` |
| Node 与原生扩展 | Node.js v26.15.0、N-API 10（`ABI 154`）原生 `.node` 插件、`UtilityProcess`、`ELECTRON_RUN_AS_NODE`、无 Winsock `GetComputerNameExW` 主机名与 Win32 系统根证书 |
| 内存与快照 | 空闲 V8 JS 堆与 Wasm 线性内存 Zstd 压缩、PartitionAlloc 冷页压缩与空闲回收、Brotli 压缩冷内置模块与 `node_snapshot`、`2.96 MiB` 精简 `icudtl.dat` |

## 兼容性与裁剪边界

### Electron 与 Node.js

| 模块 / 能力 | 兼容情况 | 备注 |
| --- | :---: | --- |
| `app`、`BrowserWindow`、`WebContentsView`、`ipcMain` / `ipcRenderer`、`contextBridge` | ✅ | |
| `session`、`protocol`、`webRequest`（含 Dedicated Worker 请求路由）、`net`、`cookies` | ✅ | |
| `dialog`、`Menu`、`Tray`、`clipboard`、`shell`、`nativeImage`、`nativeTheme`、`screen`、`powerMonitor` | ✅ | |
| `UtilityProcess`、`child_process`、`worker_threads`、`ELECTRON_RUN_AS_NODE`、ASAR 归档 | ✅ | |
| N-API 10 / `ABI 154` 原生 `.node` 模块（`node-pty`、`better-sqlite3`、`spdlog`、`native-keymap` 等） | ✅ | |
| `node:fs`、`path`、`os`、`buffer`、`stream`、`crypto`、`tls`、`http`、`https`、`dns`、`vm`、`readline` | ✅ | |
| `node:zlib`（Gzip / Deflate / Brotli 解压 / Zstd） | 🟡 | 保留完整解压与 Gzip 压缩，剥离 Brotli 编码静态字典表 |
| `contentTracing`、`node:inspector` / `promises` | 🟡 | 提供纯 JS 零绑定兼容桩以保障生态运行，不含 V8 调试协议后端 |
| `webContents.debugger`、内嵌 DevTools 前端、Chrome 扩展加载器 | ❌ | 面向生产桌面分发，物理剥离 `devtools_resources` 与 CDP 代理 |
| 内置 PDF 查看器（PDFium）、`print` / `printToPDF`、内置拼写检查 | ❌ | 物理剥离 PDFium 渲染库与打印预览子系统 |
| `node:http2` 原生绑定、`node:repl`、`node:test`、内置 `undici` / `amaro` | ❌ | 移除开发期工具与冗余协议栈，应用需在构建期预编译 TypeScript |

### Web 平台与渲染特性

| API / 特性 | 兼容情况 | 备注 |
| --- | :---: | --- |
| 现代 CSS（Grid / Subgrid / Flex / `@container` / `:has()` / Nesting / `backdrop-filter` / View Transitions / Web Animations） | ✅ | |
| HTML5 DOM、SVG、MathML、Canvas 2D、`OffscreenCanvas`、Web Fonts、AVIF / WebP / PNG / JPEG | ✅ | |
| `fetch`、`WebSocket`、`EventSource`、Web Streams、`CompressionStream` | ✅ | |
| `IndexedDB`、`localStorage`、`sessionStorage`、Dedicated `Worker`、`BroadcastChannel`、`navigator.locks` | ✅ | |
| `WebGLRenderingContext` / `WebGL2RenderingContext` | 🟡 | 由外置 `2,560 B` `min_webgl.dll` 按需启用（含 GPU Canvas 纹理直传） |
| `Intl`（分词 / 排序 / 日期 / 数字）与 `TextDecoder`（UTF-8 / GBK / GB18030 / Big5） | 🟡 | 界面语言包与 ICU 数据表精简为 `en-US`、`zh-CN`、`zh-TW` |
| CSS Paint Worklet（Houdini `CSS.paintWorklet`） | ❌ | 渲染管线保留安全空指针回退，不启动 PaintWorklet 线程 |
| `<audio>` / `<video>` 音视频播放、Web Audio、WebCodecs、`MediaRecorder`、`getUserMedia` | ❌ | 物理剥离音频设备后端、音视频编解码与媒体采集管线 |
| `ServiceWorker`、`CacheStorage`、OPFS、Web Notifications、`navigator.sendBeacon` | ❌ | 物理剥离浏览器后台驻留与 PWA 离线缓存框架 |
| `WebRTC`、QUIC / HTTP3、`WebGPU`、`WebNN`、`WebUSB` / `WebBluetooth` / `WebSerial` | ❌ | 物理剥离 P2P 传输、Dawn、端侧推理与硬件外设直连子系统 |

## 实测基准

> 同机 Windows 11 x64 实测，对标同一上游基线的官方原版 Electron 47（`47.0.0-nightly.20261211`）；体积对标统一剔除 `default_app.asar` 并使用完全一致的 7-Zip 参数，内存采用 Win32 `psapi.dll!QueryWorkingSet`（`Shared == 0`）统计真实独占物理内存（USS）与 `PrivateUsage`（Private Commit）

### 运行时体积（同压缩算法对标）

| 产物范围 | 算法 / 口径 | 官方 Electron 47 | `electron-min` | 缩减 | 倍率 |
| --- | --- | ---: | ---: | ---: | ---: |
| 完整运行时（72 → 12 文件） | 解压后原始大小 | 376.40 MiB | **109.25 MiB** | -71.0% | 3.45x |
| 完整运行时（72 → 12 文件） | `.zip`（Deflate `-mx=9 -mfb=258 -mpass=15`） | 155.22 MiB | **48.07 MiB** | -69.0% | 3.23x |
| 完整运行时（72 → 12 文件） | `.7z`（`BCJ2 + LZMA2:d=128m:fb=273`） | 102.05 MiB | **31.46 MiB** | -69.2% | 3.24x |
| 单文件 `electron.exe` | 原始 PE 大小 | 258.78 MiB | **105.36 MiB** | -59.3% | 2.46x |
| 单文件 `electron.exe` | `.zip`（同上参数） | 110.32 MiB | **46.53 MiB** | -57.8% | 2.37x |
| 单文件 `electron.exe` | `.7z`（同上参数） | 68.89 MiB | **30.38 MiB** | -55.9% | 2.27x |

### 真实桌面应用零修改实测（默认开启 GPU 硬件加速）

| 桌面应用 | 版本 | 整包解压体积（官方 → min） | `t=10s` 独占内存 USS | `t=30s` 独占内存 USS | `t=60s` 独占内存 USS | `t=60s` 私有提交 Commit |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `VS Code`（19 进程：Monaco + 扩展 + ConPTY + WebGL2 终端） | 1.148.0 | 仅换运行时（-71.0%） | 1339.3 → **1033.1 MiB**（-22.9%） | 1277.0 → **682.3 MiB**（-46.6%） | 927.9 → **569.4 MiB**（-38.6%） | 1683.4 → **999.9 MiB**（-40.6%） |
| `Min Browser`（多进程 `WebContentsView` 浏览器） | 1.35.8 | 402.8 → **135.5 MiB**（-66.4%） | 256.4 → **75.9 MiB**（-70.4%） | 254.0 → **68.1 MiB**（-73.2%） | 224.7 → **30.9 MiB**（-86.3%） | 538.8 → **133.1 MiB**（-75.3%） |
| `massCode`（代码片段管理 + 原生 `better_sqlite3.node`） | 4.7.1 | 418.3 → **151.0 MiB**（-63.9%） | 241.6 → **95.6 MiB**（-60.4%） | 229.5 → **55.4 MiB**（-75.9%） | 191.8 → **13.5 MiB**（-93.0%） | 513.4 → **167.4 MiB**（-67.4%） |
| 空白桌面窗口（4 进程含 GPU 与 Network，未开空闲页回收） | - | 376.4 → **109.3 MiB**（-71.0%） | - | 70.9 → **50.5 MiB**（-28.8%） | - | - |

注：`VS Code` 全树 19 个进程中包含约 `90 MiB` 外部独立工具进程（`copilot-runtime.exe`、`pwsh.exe`、`OpenConsole.exe`）；纯引擎 14 个进程在 `t=60s` 的独占内存 USS 从 `838.4 MiB` 降至 **`477.8 MiB`（-43.0%）**，其中主工作台渲染进程从 `273.5 MiB` 降至 **`85.1 MiB`（-68.9%）**，5 个 `UtilityProcess` 宿主下降 **`-51.2%`**。

### 核心执行与渲染性能（预热后 3 轮中位数）

| 基准负载 | 官方 Electron 47 | `electron-min` | 对比 |
| --- | ---: | ---: | ---: |
| 冷启动至 DOM 就绪 | 694.1 ms | **465.7 ms** | 快 32.9% |
| V8 JIT 热点数值计算 | 46.2 ms | **38.4 ms** | 快 16.9% |
| WebAssembly 8,000 万次运算 | 29.3 ms | **29.0 ms** | 持平 |
| 5,000 节点现代 CSS 布局 | 41.8 ms | **46.3 ms** | 同量级 |
| Canvas 2D + WebGL 2 着色器绘制 | 68.2 ms | **72.4 ms** | 同量级 |

## 文档

[构建与验收脚本](script/min/README.md) · [Release 构建参数](build/args/min-release.gn) · [内核补丁配置](patches/config.json) · [窗口与内存配置](docs/api/structures/web-preferences.md) · [许可证](LICENSE)
