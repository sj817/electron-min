# electron-min

`内存最高直降 14.2x · 体积缩减 3.45x · 31.5 MiB .7z` · **`v0.0.1-beta.1`** · Windows x64 · Linux x64

[English](README.md) · 简体中文

> [!WARNING]
> **项目仍在开发中** · 已构建并实测 Windows 10/11 x64 与 Linux x64（WSLg），启动参数与内核补丁栈仍可能调整

基于 Chromium 161、Node.js 26 与 V8 16.1 的极简满血 Electron 47 桌面运行时

- 独占内存最高直降 **14.2x**（Windows massCode `191.8 → 13.5 MiB`），Linux 下达 **8.34x**（`279.5 → 33.5 MiB`）
- 解压体积缩减 **3.45x**（Windows `376.4 → 109.3 MiB`），Linux 为 **2.28x**（`293.8 → 129.0 MiB`，`.7z` **32.8 MiB**）
- 冷启动提速 **32.9%**，完整保留 V8 四级 JIT、Wasm SIMD、现代 CSS 与真实渲染沙箱
- 零代码修改直跑 **VS Code**、**Min Browser**、**massCode** 与 N-API 10 原生 `.node` 模块

## 实测基准

> Windows 11 x64 与 Linux x64（WSLg D3D12）对标官方原版 Electron 47，默认开启 GPU 加速，零额外启动参数

### 真实桌面应用（Windows 11 x64，Win32 USS）

| 应用 | 版本 | 解压体积 | 30s USS | 60s USS | 内存缩减 |
| --- | --- | ---: | ---: | ---: | ---: |
| `massCode` | 4.7.1 | 418 → **151 MiB** | 229.5 → **55.4 MiB** | 191.8 → **13.5 MiB** | **14.2x** (-93.0%) |
| `Min Browser` | 1.35.8 | 403 → **136 MiB** | 254.0 → **68.1 MiB** | 224.7 → **30.9 MiB** | **7.3x** (-86.3%) |
| `VS Code`（19 进程） | 1.148.0 | 仅换内核 -71.0% | 1277 → **682 MiB** | 927.9 → **569.4 MiB** | **1.6x** (-38.6%) |
| `VS Code`（14 引擎） | 1.148.0 | 纯引擎进程组 | - | 838.4 → **477.8 MiB** | **1.8x** (-43.0%) |
| 空白桌面窗口 | - | 376 → **109 MiB** | 70.9 → **50.5 MiB** | - | **1.4x** (-28.8%) |

### 真实桌面应用（Linux x64，`smaps_rollup` USS）

| 应用（进程数 官方/Min） | 版本 | 10s USS | 30s USS | 60s USS | 内存缩减 |
| --- | --- | ---: | ---: | ---: | ---: |
| `massCode`（7/7） | 4.7.1 | 325.0 → **172.5 MiB** | 321.3 → **66.0 MiB** | 279.5 → **33.5 MiB** | **8.34x** (-88.0%) |
| `Min Browser`（9/8） | 1.35.8 | 436.0 → **240.9 MiB** | 379.7 → **90.1 MiB** | 271.3 → **88.9 MiB** | **3.05x** (-67.2%) |
| `VS Code`（13/13） | 1.148.0 | 1020.4 → **722.2 MiB** | 1015.6 → **375.4 MiB** | 772.9 → **385.5 MiB** | **2.01x** (-50.1%) |

### 运行时体积（同剔除规则与 7-Zip 参数）

| 产物范围 | 格式 | 官方 Electron 47 | `electron-min` | 体积缩减 |
| --- | --- | ---: | ---: | ---: |
| Windows 运行时（`72 → 12` 文件） | 解压原始大小 | 376.40 MiB | **109.25 MiB** | **3.45x** (-71.0%) |
| Windows 运行时（`72 → 12` 文件） | `.zip`（Deflate `-mx=9`） | 155.22 MiB | **48.07 MiB** | **3.23x** (-69.0%) |
| Windows 运行时（`72 → 12` 文件） | `.7z`（`BCJ2 + LZMA2`） | 102.05 MiB | **31.46 MiB** | **3.24x** (-69.2%) |
| Windows 单文件 `electron.exe` | 原始 PE 大小 | 258.78 MiB | **105.36 MiB** | **2.46x** (-59.3%) |
| Windows 单文件 `electron.exe` | `.7z`（`BCJ2 + LZMA2`） | 68.89 MiB | **30.38 MiB** | **2.27x** (-55.9%) |
| Linux 运行时（13 文件） | 解压原始大小 | 293.76 MiB | **129.02 MiB** | **2.28x** (-56.1%) |
| Linux 运行时（13 文件） | `.zip`（Deflate `-mx=9`） | - | **50.90 MiB** | - |
| Linux 运行时（13 文件） | `.7z`（`BCJ2 + LZMA2`） | - | **32.78 MiB** | - |
| Linux 单文件 `electron` | 原始 ELF 大小 | 245.88 MiB | **124.85 MiB** | **1.97x** (-49.2%) |
| Linux 单文件 `electron` | `.7z`（`BCJ2 + LZMA2`） | - | **31.44 MiB** | - |

### 执行与渲染性能（Windows x64，预热后 3 轮中位数）

| 基准负载 | 官方 Electron 47 | `electron-min` | 对比 |
| --- | ---: | ---: | ---: |
| 冷启动至 DOM 就绪 | 694.1 ms | **465.7 ms** | **快 32.9%** |
| V8 JIT 热点数值计算 | 46.2 ms | **38.4 ms** | **快 16.9%** |
| WebAssembly 8,000 万次运算 | 29.3 ms | **29.0 ms** | 持平 |
| 5,000 节点现代 CSS 布局 | 41.8 ms | **46.3 ms** | 同量级 |
| Canvas 2D + WebGL 2 着色绘制 | 68.2 ms | **72.4 ms** | 同量级 |

## 快速开始

环境要求：Windows 10/11 x64（VS 2022 C++、Windows 11 SDK）或 Linux x64（Ubuntu 24.04、Clang）、`depot_tools`、Python 3.11+

```bash
python script/apply_all_patches.py patches/config.json
python script/min/build.py
python script/min/post-build.py
python script/min/check-release.py
```

| 命令 / 参数 | 用途 |
| --- | --- |
| `python script/min/build.py` | 跨平台 GN 生成、精简 Blink IDL、Ninja/Siso 编译并解包 |
| `python script/min/build.py --skip-idl` | 跳过 IDL 重生成的增量编译与解包 |
| `python script/min/check-release.py` | 校验导入表、`min_webgl` 动态库与 `.pak` 布局 |
| `python script/min/verify-vscode.py` | 运行隔离进程零补丁 VS Code E2E 验收 |
| `--min-memory-preset=<0\|1\|2>` | `0` 关闭压缩，`1` 默认均衡档，`2` 激进低内存档 |
| `--min-lean-threads` | 收敛线程池上限并折叠后台工作线程组 |
| `--min-trim-idle=<0\|1>` | 长空闲态主动回收物理工作集内存页 |
| `--min-discard-hidden` | 隐藏窗口自动冻结并回收后台渲染器 |

## 内核架构

| 子系统 | 范围 |
| --- | --- |
| 执行引擎 | V8 16.1 四级 JIT、WebAssembly Liftoff + SIMD、ThinLTO + PGO |
| 渲染排版 | Blink HTML5、现代 CSS（Grid / Subgrid / `@container` / `:has()`）、SVG、Canvas 2D |
| 图形沙箱 | ANGLE D3D11 / D3D12（WSLg）、热插拔 `min_webgl.{dll,so}`（WebGL 1/2）、原生沙箱 |
| Node 扩展 | Node.js v26.15.0、N-API 10（`ABI 154`）原生 `.node` 模块、`UtilityProcess`、ASAR |
| 内存压缩 | 空闲 V8 / Wasm / PA 压缩、Linux 沙箱 `MADV_PAGEOUT` + `r-xp` `MADV_DONTNEED`、`3.0 MiB` ICU |
| 极简依赖 | Windows `electron.exe` 仅导入 `KERNELBASE.dll`、`KERNEL32.dll` 与 `ntdll.dll` |

## 兼容性边界

| 模块 / 特性 | 状态 | 备注 |
| --- | :---: | --- |
| `BrowserWindow`、`WebContentsView`、IPC、`contextBridge`、ASAR | ✅ | |
| `session`、`protocol`、`webRequest`（含 Worker）、`net`、`Menu`、`Tray` | ✅ | |
| Node 26 核心、`UtilityProcess`、N-API 10 原生 `.node` 插件 | ✅ | |
| 现代 CSS、HTML5、SVG、Canvas 2D、`fetch`、`WebSocket`、IDB | ✅ | |
| `WebGL` / `WebGL2` | 🟡 | 由外置 `min_webgl.dll` / `libmin_webgl.so` 按需加载 |
| `Intl` 与 `TextDecoder` | 🟡 | 保留 `en-US`、`zh-CN`、`zh-TW` 与中日韩编码 |
| `node:zlib` 与 `node:inspector` | 🟡 | 保留 Brotli 解压，提供纯 JS 调试空桩 |
| 内嵌 DevTools、CDP 调试代理、Chrome 扩展 | ❌ | 面向生产桌面分发物理剥离 |
| PDFium 查看器、`print` / `printToPDF`、拼写检查 | ❌ | 物理剥离 PDF 与打印预览子系统 |
| 音视频播放、WebAudio、WebRTC、WebGPU | ❌ | 物理剥离媒体编解码、P2P 与 Dawn |
| `ServiceWorker`、`CacheStorage`、OPFS、Web 通知 | ❌ | 物理剥离浏览器后台驻留与离线缓存 |
| `node:http2`、`repl`、`test`、内置 `undici` | ❌ | 移除开发期运行器与 HTTP/2 绑定 |

## 文档

[构建与验收脚本](script/min/README.md) · [GN 构建参数](build/args/min-release.gn) · [内核补丁配置](patches/config.json) · [窗口与内存配置](docs/api/structures/web-preferences.md) · [许可证](LICENSE)
