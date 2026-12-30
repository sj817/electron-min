# electron-min

`Up to 14.2x Lower Memory · 3.45x Smaller Runtime · 31.5 MiB .7z` · **`v0.0.1-beta.1`** · Windows x64 · Linux x64

English · [简体中文](README.zh-CN.md)

> [!WARNING]
> **Under active development** · Built and tested on Windows 10/11 x64 and Linux x64 (WSLg), CLI flags and patch stack may change

Minimalist full-speed Electron 47 runtime on Chromium 161, Node.js 26 and V8 16.1

- Cuts steady-state USS up to **14.2x** on Windows (`191.8 → 13.5 MiB` massCode) and **8.34x** on Linux (`279.5 → 33.5 MiB` massCode)
- Shrinks unpacked runtime **3.45x** on Windows (`376.4 → 109.3 MiB`) and **2.28x** on Linux (`293.8 → 129.0 MiB`, `32.8 MiB` `.7z`)
- Launches **32.9%** faster with full 4-tier V8 JIT, Wasm SIMD, modern CSS and native renderer sandbox
- Runs **VS Code**, **Min Browser**, **massCode** and N-API 10 (`ABI 154`) `.node` addons unpatched

## Benchmarks

> Windows 11 x64 & Linux x64 (WSLg D3D12) vs stock Electron 47 (`47.0.0-nightly.20261211`), GPU on, zero extra CLI flags

### Real-World Desktop Apps (Windows 11 x64, Win32 USS)

| App | Version | Unpacked | 30s USS | 60s USS | Memory Cut |
| --- | --- | ---: | ---: | ---: | ---: |
| `massCode` | 4.7.1 | 418 → **151 MiB** | 229.5 → **55.4 MiB** | 191.8 → **13.5 MiB** | **14.2x** (-93.0%) |
| `Min Browser` | 1.35.8 | 403 → **136 MiB** | 254.0 → **68.1 MiB** | 224.7 → **30.9 MiB** | **7.3x** (-86.3%) |
| `VS Code` (19 procs) | 1.148.0 | Runtime -71.0% | 1277 → **682 MiB** | 927.9 → **569.4 MiB** | **1.6x** (-38.6%) |
| `VS Code` (14 core) | 1.148.0 | Engine procs | - | 838.4 → **477.8 MiB** | **1.8x** (-43.0%) |
| Blank Window | - | 376 → **109 MiB** | 70.9 → **50.5 MiB** | - | **1.4x** (-28.8%) |

### Real-World Desktop Apps (Linux x64, `smaps_rollup` USS)

| App (Procs Off/Min) | Version | 10s USS | 30s USS | 60s USS | Memory Cut |
| --- | --- | ---: | ---: | ---: | ---: |
| `massCode` (7/7) | 4.7.1 | 325.0 → **172.5 MiB** | 321.3 → **66.0 MiB** | 279.5 → **33.5 MiB** | **8.34x** (-88.0%) |
| `Min Browser` (9/8) | 1.35.8 | 436.0 → **240.9 MiB** | 379.7 → **90.1 MiB** | 271.3 → **88.9 MiB** | **3.05x** (-67.2%) |
| `VS Code` (13/13) | 1.148.0 | 1020.4 → **722.2 MiB** | 1015.6 → **375.4 MiB** | 772.9 → **385.5 MiB** | **2.01x** (-50.1%) |

### Runtime Footprint (Identical Exclusions & 7-Zip Flags)

| Target | Format | Stock Electron 47 | `electron-min` | Size Cut |
| --- | --- | ---: | ---: | ---: |
| Windows Runtime (`72 → 12` files) | Unpacked | 376.40 MiB | **109.25 MiB** | **3.45x** (-71.0%) |
| Windows Runtime (`72 → 12` files) | `.zip` (Deflate `-mx=9`) | 155.22 MiB | **48.07 MiB** | **3.23x** (-69.0%) |
| Windows Runtime (`72 → 12` files) | `.7z` (`BCJ2 + LZMA2`) | 102.05 MiB | **31.46 MiB** | **3.24x** (-69.2%) |
| Windows Binary (`electron.exe`) | Raw PE | 258.78 MiB | **105.36 MiB** | **2.46x** (-59.3%) |
| Windows Binary (`electron.exe`) | `.7z` (`BCJ2 + LZMA2`) | 68.89 MiB | **30.38 MiB** | **2.27x** (-55.9%) |
| Linux Runtime (13 files) | Unpacked | 293.76 MiB | **129.02 MiB** | **2.28x** (-56.1%) |
| Linux Runtime (13 files) | `.zip` (Deflate `-mx=9`) | - | **50.90 MiB** | - |
| Linux Runtime (13 files) | `.7z` (`BCJ2 + LZMA2`) | - | **32.78 MiB** | - |
| Linux Binary (`electron`) | Raw ELF | 245.88 MiB | **124.85 MiB** | **1.97x** (-49.2%) |
| Linux Binary (`electron`) | `.7z` (`BCJ2 + LZMA2`) | - | **31.44 MiB** | - |

### Execution & Rendering Speed (Windows x64, 3-Run Median After Warmup)

| Workload | Stock Electron 47 | `electron-min` | Result |
| --- | ---: | ---: | ---: |
| Cold start to DOM ready | 694.1 ms | **465.7 ms** | **32.9% faster** |
| V8 JIT numeric hot loop | 46.2 ms | **38.4 ms** | **16.9% faster** |
| WebAssembly 80M ops | 29.3 ms | **29.0 ms** | Parity |
| 5,000-node modern CSS layout | 41.8 ms | **46.3 ms** | Parity |
| Canvas 2D + WebGL 2 shader draw | 68.2 ms | **72.4 ms** | Parity |

## Quick Start

Requirements: Windows 10/11 x64 (VS 2022 C++, Windows 11 SDK) or Linux x64 (Ubuntu 24.04, Clang), `depot_tools`, Python 3.11+

```bash
python script/apply_all_patches.py patches/config.json
python script/min/build.py
python script/min/post-build.py
python script/min/check-release.py
```

| Command / Flag | Purpose |
| --- | --- |
| `python script/min/build.py` | Cross-platform GN gen, slim Blink IDLs, Ninja/Siso build and unpack |
| `python script/min/build.py --skip-idl` | Incremental rebuild without IDL regen |
| `python script/min/check-release.py` | Verify binary imports, `min_webgl` library and `.pak` layout |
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
| Graphics | ANGLE D3D11 / D3D12 (WSLg), hot-pluggable `min_webgl.{dll,so}` (WebGL 1/2), native sandbox |
| Node & ABI | Node.js v26.15.0, N-API 10 (`ABI 154`) `.node` addons, `UtilityProcess`, ASAR |
| Memory | Idle V8/Wasm/PA compaction, sandboxed Linux `MADV_PAGEOUT` + `r-xp` `MADV_DONTNEED`, `3.0 MiB` ICU |
| Binary | Windows PE imports only `KERNELBASE.dll`, `KERNEL32.dll` and `ntdll.dll` |

## Compatibility

| Feature / Subsystem | Status | Notes |
| --- | :---: | --- |
| `BrowserWindow`, `WebContentsView`, IPC, `contextBridge`, ASAR | ✅ | |
| `session`, `protocol`, `webRequest` (Worker), `net`, `Menu`, `Tray` | ✅ | |
| Node 26 core, `UtilityProcess`, N-API 10 (`.node` addons) | ✅ | |
| Modern CSS, HTML5, SVG, Canvas 2D, `fetch`, `WebSocket`, IDB | ✅ | |
| `WebGL` / `WebGL2` | 🟡 | On-demand via external `min_webgl.dll` / `libmin_webgl.so` |
| `Intl` & `TextDecoder` | 🟡 | `en-US`, `zh-CN`, `zh-TW` and CJK encodings |
| `node:zlib` & `node:inspector` | 🟡 | Brotli decode kept, JS inspector stub |
| DevTools, CDP debugger, extensions | ❌ | Stripped for production desktop builds |
| PDFium, `print` / `printToPDF`, spellcheck | ❌ | PDF and print subsystems removed |
| Audio/video, WebAudio, WebRTC, WebGPU | ❌ | Media, P2P and Dawn removed |
| `ServiceWorker`, `CacheStorage`, OPFS, Push | ❌ | Background PWA storage removed |
| `node:http2`, `repl`, `test`, bundled `undici` | ❌ | Dev runners and HTTP/2 binding removed |

## Docs

[Build & Scripts](script/min/README.md) · [GN Release Args](build/args/min-release.gn) · [Patch Config](patches/config.json) · [WebPreferences](docs/api/structures/web-preferences.md) · [License](LICENSE)
