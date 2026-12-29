# electron-min

`Up to 14.2x Lower Memory · 3.45x Smaller Runtime · 31.5 MiB .7z` · **`v0.0.1-beta.1`** · Windows x64

English · [简体中文](README.zh-CN.md)

> [!WARNING]
> **Under active development** · Windows 10/11 x64 only, CLI flags and patch stack may change

Minimalist full-speed Electron 47 runtime on Chromium 161, Node.js 26 and V8 16.1

- Cuts steady-state USS up to **14.2x** (`191.8 → 13.5 MiB` massCode, `224.7 → 30.9 MiB` Min Browser)
- Shrinks unpacked runtime **3.45x** (`376.4 → 109.3 MiB`) and `.7z` archive to **31.5 MiB** (`-69.2%`)
- Launches **32.9%** faster with full 4-tier V8 JIT, Wasm SIMD, modern CSS and Win32 sandbox
- Runs **VS Code**, **Min Browser**, **massCode** and N-API 10 (`ABI 154`) `.node` addons unpatched

## Benchmarks

> Windows 11 x64 vs stock Electron 47 (`47.0.0-nightly.20261211`), GPU on, Win32 USS

### Real-World Desktop Apps (Zero App Patches)

| App | Version | Unpacked | 30s USS | 60s USS | Memory Cut |
| --- | --- | ---: | ---: | ---: | ---: |
| `massCode` | 4.7.1 | 418 → **151 MiB** | 229.5 → **55.4 MiB** | 191.8 → **13.5 MiB** | **14.2x** (-93.0%) |
| `Min Browser` | 1.35.8 | 403 → **136 MiB** | 254.0 → **68.1 MiB** | 224.7 → **30.9 MiB** | **7.3x** (-86.3%) |
| `VS Code` (19 procs) | 1.148.0 | Runtime -71.0% | 1277 → **682 MiB** | 927.9 → **569.4 MiB** | **1.6x** (-38.6%) |
| `VS Code` (14 core) | 1.148.0 | Engine procs | - | 838.4 → **477.8 MiB** | **1.8x** (-43.0%) |
| Blank Window | - | 376 → **109 MiB** | 70.9 → **50.5 MiB** | - | **1.4x** (-28.8%) |

### Runtime Footprint (Identical Exclusions & 7-Zip Flags)

| Target | Format | Stock Electron 47 | `electron-min` | Size Cut |
| --- | --- | ---: | ---: | ---: |
| Full Runtime (`72 → 12` files) | Unpacked | 376.40 MiB | **109.25 MiB** | **3.45x** (-71.0%) |
| Full Runtime (`72 → 12` files) | `.zip` (Deflate `-mx=9`) | 155.22 MiB | **48.07 MiB** | **3.23x** (-69.0%) |
| Full Runtime (`72 → 12` files) | `.7z` (`BCJ2 + LZMA2`) | 102.05 MiB | **31.46 MiB** | **3.24x** (-69.2%) |
| Single Binary (`electron.exe`) | Raw PE | 258.78 MiB | **105.36 MiB** | **2.46x** (-59.3%) |
| Single Binary (`electron.exe`) | `.zip` (Deflate `-mx=9`) | 110.32 MiB | **46.53 MiB** | **2.37x** (-57.8%) |
| Single Binary (`electron.exe`) | `.7z` (`BCJ2 + LZMA2`) | 68.89 MiB | **30.38 MiB** | **2.27x** (-55.9%) |

### Execution & Rendering Speed (3-Run Median After Warmup)

| Workload | Stock Electron 47 | `electron-min` | Result |
| --- | ---: | ---: | ---: |
| Cold start to DOM ready | 694.1 ms | **465.7 ms** | **32.9% faster** |
| V8 JIT numeric hot loop | 46.2 ms | **38.4 ms** | **16.9% faster** |
| WebAssembly 80M ops | 29.3 ms | **29.0 ms** | Parity |
| 5,000-node modern CSS layout | 41.8 ms | **46.3 ms** | Parity |
| Canvas 2D + WebGL 2 shader draw | 68.2 ms | **72.4 ms** | Parity |

## Quick Start

Requirements: Windows 10/11 x64, VS 2022 C++, Windows 11 SDK, `depot_tools`, Python 3.11+

```bash
python script/apply_all_patches.py patches/config.json
python script/min/build.py
python script/min/post-build.py
python script/min/check-release.py
```

| Command / Flag | Purpose |
| --- | --- |
| `python script/min/build.py` | GN gen, slim Blink IDLs, Siso build and unpack |
| `python script/min/build.py --skip-idl` | Incremental Siso rebuild without IDL regen |
| `python script/min/check-release.py` | Verify PE imports, `min_webgl.dll` and `.pak` layout |
| `python script/min/verify-vscode.py` | Run isolated zero-patch VS Code E2E suite |
| `--min-memory-preset=<0\|1\|2>` | `0` off, `1` balanced idle compaction, `2` aggressive |
| `--min-lean-threads` | Cap thread pools and fold background worker groups |
| `--min-trim-idle=<0\|1>` | Reclaim physical working-set pages on long idle |
| `--min-discard-hidden` | Freeze and discard hidden window renderers |

## Architecture

| Subsystem | Scope |
| --- | --- |
| Engine | V8 16.1 4-tier JIT, WebAssembly Liftoff + SIMD, ThinLTO + PGO |
| Rendering | Blink HTML5, modern CSS (Grid, Subgrid, `@container`, `:has()`), SVG, Canvas 2D |
| Graphics | ANGLE D3D11, hot-pluggable `2.5 KiB` `min_webgl.dll` (WebGL 1/2), Win32 sandbox |
| Node & ABI | Node.js v26.15.0, N-API 10 (`ABI 154`) `.node` addons, `UtilityProcess`, ASAR |
| Memory | Idle Zstd V8/Wasm/PartitionAlloc compaction, Brotli cold builtins, `3.0 MiB` ICU |
| Binary | `electron.exe` imports only `KERNELBASE.dll`, `KERNEL32.dll` and `ntdll.dll` |

## Compatibility

| Feature / Subsystem | Status | Notes |
| --- | :---: | --- |
| `BrowserWindow`, `WebContentsView`, IPC, `contextBridge`, ASAR | ✅ | |
| `session`, `protocol`, `webRequest` (Worker), `net`, `Menu`, `Tray` | ✅ | |
| Node 26 core, `UtilityProcess`, N-API 10 (`.node` addons) | ✅ | |
| Modern CSS, HTML5, SVG, Canvas 2D, `fetch`, `WebSocket`, IDB | ✅ | |
| `WebGL` / `WebGL2` | 🟡 | On-demand via `2.5 KiB` `min_webgl.dll` |
| `Intl` & `TextDecoder` | 🟡 | `en-US`, `zh-CN`, `zh-TW` and CJK encodings |
| `node:zlib` & `node:inspector` | 🟡 | Brotli decode kept, JS inspector stub |
| DevTools, CDP debugger, extensions | ❌ | Stripped for production desktop builds |
| PDFium, `print` / `printToPDF`, spellcheck | ❌ | PDF and print subsystems removed |
| Audio/video, WebAudio, WebRTC, WebGPU | ❌ | Media, P2P and Dawn removed |
| `ServiceWorker`, `CacheStorage`, OPFS, Push | ❌ | Background PWA storage removed |
| `node:http2`, `repl`, `test`, bundled `undici` | ❌ | Dev runners and HTTP/2 binding removed |

## Docs

[Build & Scripts](script/min/README.md) · [GN Release Args](build/args/min-release.gn) · [Patch Config](patches/config.json) · [WebPreferences](docs/api/structures/web-preferences.md) · [License](LICENSE)
