# electron-min scripts

Minimal build, verification, and packaging scripts for `electron-min` (`47.0.0-min.1`).

- `build.py`: Run GN / Blink IDL regen / Siso ninja build and unpack runtime.
- `post-build.py`: Unpack `dist.zip`, slim `icudtl.dat`, inventory runtime, and run smoke tests.
- `regen-blink-idls.py`: Regenerate trimmed Blink WebIDL bindings for `electron_min_core`.
- `slim-icudtl.py`: Produce the trimmed desktop `icudtl.dat` (en-US, zh-CN, zh-TW).
- `check-release.py`: Verify GN/ninja flags, `ELECTRON_MIN_CORE`, `NODE_ELECTRON_MIN_RUNTIME`, `min_webgl.dll`, and excluded resources.
- `bench-archive.py`: Benchmark archive compression ratios.
- `verify-vscode.py`: Zero-external-patch VS Code E2E suite (`ElectronMin-VSCode-Test.exe`; supports `--runtime`).
- `lock.py`: Machine-wide build/measure/light lock wrapper.

Historical research and cut scripts are preserved on the archived `min-electron/core-cut` branch and release tag.
