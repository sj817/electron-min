#!/usr/bin/env python3
"""Post-build unpack, ICU slimming, inventory & smoke test for WebView3 v0.6.0 (Release-x64-v39)."""
import hashlib, os, shutil, subprocess, sys, tempfile, zipfile
from pathlib import Path

REPO = Path(r"D:/Github/electron")
OUT = REPO / "dist/cr161/src/out/WebView3Release"
RUNTIME = REPO / "dist/webview3/Release-x64-v39/runtime"
SLIM_ICU = REPO / "dist/webview3/cut2/slim_icudtl_v060.py"

def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

def main():
    dist_zip = OUT / "dist.zip"
    assert dist_zip.exists(), f"Missing {dist_zip}"
    if RUNTIME.exists():
        shutil.rmtree(RUNTIME)
    RUNTIME.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dist_zip, "r") as zf:
        zf.extractall(RUNTIME)

    wgl_out = OUT / "webview3_webgl.dll"
    wgl_rt = RUNTIME / "webview3_webgl.dll"
    if not wgl_rt.exists() and wgl_out.exists():
        shutil.copy2(wgl_out, wgl_rt)
        print(f"Copied webview3_webgl.dll -> {wgl_rt}")

    default_app = RUNTIME / "resources/default_app.asar"
    if default_app.exists():
        default_app.unlink()
        print(f"Removed {default_app}")
    res_dir = RUNTIME / "resources"
    if res_dir.exists() and not any(res_dir.iterdir()):
        res_dir.rmdir()
        print(f"Removed empty {res_dir}")

    # Run slim_icudtl_v060.py in place
    icu = RUNTIME / "icudtl.dat"
    icu_before = icu.stat().st_size
    print(f"\n=== slim_icudtl_v060.py (before={icu_before:,} B) ===")
    subprocess.run([sys.executable, str(SLIM_ICU), str(icu), str(icu)], check=True)
    icu_after = icu.stat().st_size
    print(f"icudtl.dat after={icu_after:,} B (delta={icu_after - icu_before:+,} B)")

    # Check v8_read_only_heap.bin
    ro_heap = OUT / "v8_read_only_heap.bin"
    print(f"\nv8_read_only_heap.bin in out/: {ro_heap.exists()}" + (f" ({ro_heap.stat().st_size:,} B)" if ro_heap.exists() else ""))

    # Inventory
    print(f"\n=== {RUNTIME} INVENTORY ===")
    total = 0
    for p in sorted(RUNTIME.rglob("*")):
        if p.is_file():
            sz = p.stat().st_size
            total += sz
            rel = p.relative_to(RUNTIME).as_posix()
            print(f"  {rel:45s} {sz:>12,} B")
    print(f"  {'TOTAL':45s} {total:>12,} B")

    for name in ["electron.exe", "webview3_webgl.dll"]:
        fp = RUNTIME / name
        if fp.exists():
            print(f"\n{name}: {fp.stat().st_size:,} B | SHA-256: {sha256(fp)}")
        else:
            print(f"\n{name}: MISSING!")

    # Smoke tests
    exe = RUNTIME / "electron.exe"
    print("\n=== SMOKE TEST 1: Main + Renderer (with webview3_webgl.dll) ===")
    with tempfile.TemporaryDirectory() as td:
        app_js = Path(td) / "main.js"
        app_js.write_text(r"""
const { app, BrowserWindow } = require('electron');
const tls = require('tls');

app.whenReady().then(async () => {
  const ctx = tls.createSecureContext();
  const res = {
    tlsOk: !!ctx,
    nodeVersion: process.version,
  };
  const win = new BrowserWindow({ show: false, webPreferences: { offscreen: true, contextIsolation: true } });
  await win.loadURL('data:text/html,<canvas id=c></canvas><audio id=a src="invalid://x"></audio>');
  const r = await win.webContents.executeJavaScript(`(async () => {
    const seg = [...new Intl.Segmenter('zh-TW', { granularity: 'word' }).segment('繁體中文測試')].length;
    const col = new Intl.Collator('zh-CN').compare('北京', '上海');
    const dec = new TextDecoder('gbk').decode(new Uint8Array([0xD6, 0xD0, 0xCE, 0xC4]));
    let audioErr = null;
    try { await document.getElementById('a').play(); } catch (e) { audioErr = e.name; }
    const c1 = document.createElement('canvas');
    const gl1 = !!c1.getContext('webgl');
    const c2 = document.createElement('canvas');
    const gl2 = !!c2.getContext('webgl2');
    return { seg, col, dec, audioErr, gl1, gl2 };
  })()`);
  console.log('SMOKE_OK:', JSON.stringify({ ...res, ...r }));
  app.quit();
}).catch(err => {
  console.error('SMOKE_FAIL:', err);
  process.exit(1);
});
""", encoding="utf-8")
        r = subprocess.run([str(exe), "--disable-gpu-sandbox", str(app_js)],
                           capture_output=True, text=True, timeout=25)
        print("rc=", r.returncode)
        print("stdout:", r.stdout.strip())
        if r.stderr.strip():
            print("stderr:", r.stderr.strip()[:500])

    print("\n=== SMOKE TEST 2: Missing webview3_webgl.dll ===")
    bak = RUNTIME / "webview3_webgl.dll.bak"
    if wgl_rt.exists():
        wgl_rt.rename(bak)
        try:
            with tempfile.TemporaryDirectory() as td:
                app_js = Path(td) / "main2.js"
                app_js.write_text(r"""
const { app, BrowserWindow } = require('electron');
app.whenReady().then(async () => {
  const win = new BrowserWindow({ show: false, webPreferences: { offscreen: true, contextIsolation: true } });
  await win.loadURL('data:text/html,<canvas id=c></canvas>');
  const r = await win.webContents.executeJavaScript(`(() => {
    const c1 = document.createElement('canvas');
    return { gl1: c1.getContext('webgl') === null };
  })()`);
  console.log('SMOKE_NO_DLL:', JSON.stringify(r));
  app.quit();
}).catch(err => {
  console.error('SMOKE_NO_DLL_FAIL:', err);
  process.exit(1);
});
""", encoding="utf-8")
                r = subprocess.run([str(exe), "--disable-gpu-sandbox", str(app_js)],
                                   capture_output=True, text=True, timeout=25)
                print("rc=", r.returncode)
                print("stdout:", r.stdout.strip())
                if r.stderr.strip():
                    print("stderr:", r.stderr.strip()[:500])
        finally:
            if bak.exists():
                bak.rename(wgl_rt)
                print("Restored webview3_webgl.dll")

if __name__ == "__main__":
    main()
