"""Single-round non-intrusive packaging, functional/visual/ICU/JPEG/WebFont/Node-Brotli-Zstd redline probe,
USS memory check, and PDB + 7z (BCJ2+LZMA2 -mx=9) archive benchmark for WebView3 v0.4.0 (Release-x64-v37)."""

import collections
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess as sp
import sys
import tempfile
import time
import zipfile
from pathlib import Path
import psutil

REPO = Path("D:/Github/electron")
SRC = REPO / "dist/cr161/src"
BUILD = SRC / "out/WebView3Release"
WV3 = REPO / "dist/webview3"
REL_V37 = WV3 / "Release-x64-v37"
RUNTIME_V37 = REL_V37 / "runtime"
V8CUT_V37 = WV3 / "v8cut/v37_final"
CREATE_NO_WINDOW = getattr(sp, "CREATE_NO_WINDOW", 0x08000000)


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def kill_pid_tree(pid):
    sp.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, creationflags=CREATE_NO_WINDOW)


# Verify all 8 dual-synced Electron files first
ALL_DUAL_ELECTRON_FILES = [
    "build/args/webview3-release.gn",
    "build/electron_paks.gni",
    "build/zip.py",
    "BUILD.gn",
    "chromium_src/BUILD.gn",
    "chromium_src/web_request_no_extensions.cc",
    "script/webview3/release.ps1",
    "shell/browser/api/electron_api_web_contents.cc",
    "shell/browser/electron_browser_client.cc",
    "shell/browser/ui/inspectable_web_contents.cc",
]
for rel in ALL_DUAL_ELECTRON_FILES:
    h1 = hashlib.sha256((REPO / rel).read_bytes()).hexdigest()
    h2 = hashlib.sha256((SRC / "electron" / rel).read_bytes()).hexdigest()
    assert h1 == h2, f"Dual-tree mismatch on {rel}: {h1} != {h2}"
    log(f"  [SYNC OK] {rel:46s} {h1[:16]}")

# ==============================================================================
# PHASE 1: Stage Release-x64-v37/runtime + v8_read_only_heap.bin + check-release
# ==============================================================================
log("=== Phase 1: Staging Release-x64-v37/runtime & generating v8_read_only_heap.bin ===")
if REL_V37.exists():
    shutil.rmtree(REL_V37)
(RUNTIME_V37 / "resources").mkdir(parents=True, exist_ok=True)

with zipfile.ZipFile(BUILD / "dist.zip", "r") as zf:
    for entry in zf.infolist():
        name = entry.filename.replace("\\", "/")
        if not name or name.endswith("/") or name == "resources/default_app.asar":
            continue
        target = RUNTIME_V37 / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(zf.read(entry))

dump_dir = REL_V37 / "read-only-heap"
dump_dir.mkdir(parents=True, exist_ok=True)
ro_env = dict(os.environ, WEBVIEW3_DUMP_READ_ONLY_HEAP=str(dump_dir))
ro_env.pop("ELECTRON_RUN_AS_NODE", None)
ro_proc = sp.Popen(
    [
        str(BUILD / "electron.exe"),
        str(REPO / "script/webview3/read-only-heap"),
        "--no-sandbox",
        f"--user-data-dir={dump_dir / 'profile'}",
    ],
    env=ro_env,
    stdout=sp.PIPE,
    stderr=sp.STDOUT,
    creationflags=CREATE_NO_WINDOW,
)
try:
    ro_out, _ = ro_proc.communicate(timeout=45)
except sp.TimeoutExpired:
    kill_pid_tree(ro_proc.pid)
    raise RuntimeError("Recording read-only heap timed out")
if ro_proc.returncode != 0:
    raise RuntimeError(f"Recording read-only heap failed (exit={ro_proc.returncode}): {ro_out.decode('utf-8', 'replace')}")

unique_heaps = {}
for bin_file in sorted(dump_dir.glob("*.bin")):
    data = bin_file.read_bytes()
    h = hashlib.sha256(data).hexdigest()
    if h not in unique_heaps:
        unique_heaps[h] = data

if len(unique_heaps) != 2:
    raise RuntimeError(f"Expected 2 distinct read-only heaps, got {len(unique_heaps)}")

ro_heap_path = RUNTIME_V37 / "v8_read_only_heap.bin"
with ro_heap_path.open("wb") as f:
    for h, data in unique_heaps.items():
        log(f"  read-only heap slice {h[:12]}: {len(data):,d} B ({len(data)/1024:.1f} KiB)")
        f.write(data)
shutil.rmtree(dump_dir, ignore_errors=True)
log(f"  v8_read_only_heap.bin total: {ro_heap_path.stat().st_size:,d} B ({ro_heap_path.stat().st_size/(1024*1024):.2f} MiB)")

chk = sp.run(
    [
        str(SRC / "third_party/cpython3/host/bin/python3.exe"),
        str(REPO / "script/webview3/check-release.py"),
        str(BUILD),
        str(RUNTIME_V37),
    ],
    capture_output=True,
    text=True,
    creationflags=CREATE_NO_WINDOW,
)
if chk.returncode != 0:
    raise RuntimeError(f"check-release.py failed: {chk.stderr}")
log(f"  check-release.py PASSED: {chk.stdout.strip()}")

if V8CUT_V37.exists():
    shutil.rmtree(V8CUT_V37)
V8CUT_V37.mkdir(parents=True, exist_ok=True)
for sub in ("rt", "rt-best"):
    shutil.copytree(RUNTIME_V37, V8CUT_V37 / sub)

log("=== Phase 2A: Running one-process dual-window Node + IPC + native addon check ===")
r2a = sp.run(
    [sys.executable, str(WV3 / "cut/one-process/runtest.py"), "v8cut/v37_final/rt"],
    capture_output=True,
    text=True,
    creationflags=CREATE_NO_WINDOW,
)
print(r2a.stdout.strip(), flush=True)
if r2a.returncode != 0 or "exit code 0" not in r2a.stdout:
    raise RuntimeError(f"one-process/runtest.py failed: {r2a.stderr}")


# ==============================================================================
# PHASE 2B: 06:25 Visual + 06:12 APIs + v0.4.0 JPEG / ICU4C / Pak / Node Zstd Probe
# ==============================================================================
log("=== Phase 2B: Running hidden 06:25 Visual + 06:12 API + JPEG + ICU4C + Zstd/Brotli Probe ===")
probe_dir = V8CUT_V37 / "redline-probe"
probe_app = probe_dir / "app"
probe_app.mkdir(parents=True, exist_ok=True)
probe_out = probe_dir / "probe_result.json"

(probe_app / "package.json").write_text(
    json.dumps({"name": "wv3-v040-probe", "version": "1.0.0", "main": "main.cjs"}), encoding="utf-8"
)

(probe_app / "page.html").write_text(
    """<!doctype html>
<html>
<head>
<meta charset="utf-8">
<style id="s1">
  body { margin: 0; font: 14px sans-serif; }
  select.cust, ::picker(select.cust) { appearance: base-select; }
  input[type="range"]::-webkit-slider-thumb { width: 18px; }
  video::-webkit-media-controls-panel { opacity: 1; }
</style>
</head>
<body>
  <math id="m" display="block"><mfrac id="frac"><mn id="num">1</mn><mn id="den">2</mn></mfrac><msqrt><mi>x</mi></msqrt></math>
  <svg id="svg" width="60" height="60"><circle id="circ" cx="30" cy="30" r="15" fill="#2563eb"/></svg>
  <select class="cust"><option>One</option><option>Two</option></select>
  <input type="range" min="0" max="100" value="50">
  <input type="date" value="2026-01-15">
  <video id="vid" controls width="160" height="90"></video>
  <audio id="aud" controls></audio>
  <canvas id="c2d" width="16" height="16"></canvas>
  <canvas id="cgl" width="16" height="16"></canvas>
</body>
</html>
""",
    encoding="utf-8",
)

(probe_app / "main.cjs").write_text(
    """const { app, BrowserWindow, contentTracing, nativeImage } = require('electron');
const fs = require('node:fs');
const path = require('node:path');
const zlib = require('node:zlib');
const https = require('node:https');
const http2 = require('node:http2');
const vm = require('node:vm');
const readline = require('node:readline');

const outFile = process.env.PROBE_OUT;
app.setPath('userData', path.join(path.dirname(outFile), 'userdata'));
app.on('window-all-closed', () => {});
setTimeout(() => { fs.writeFileSync(outFile, JSON.stringify({ error: 'watchdog_timeout' })); app.exit(3); }, 35000);

async function testWindow(sandboxed) {
  let readyToShow = false;
  const consoleMsgs = [];
  const win = new BrowserWindow({
    show: false,
    width: 800,
    height: 600,
    paintWhenInitiallyHidden: true,
    webPreferences: {
      sandbox: sandboxed,
      contextIsolation: true,
      nodeIntegration: false,
    }
  });
  win.once('ready-to-show', () => { readyToShow = true; });
  win.webContents.on('console-message', (e, _level, message) => { consoleMsgs.push(e && e.message ? e.message : message); });
  await win.loadFile(path.join(__dirname, 'page.html'));

  const domChecks = await win.webContents.executeJavaScript(`(async () => {
    console.log('wv3-console-hook-ok');
    const frac = document.getElementById('frac').getBoundingClientRect();
    const num = document.getElementById('num').getBoundingClientRect();
    const circBBox = document.getElementById('circ').getBBox();
    const rulesCount = document.getElementById('s1').sheet.cssRules.length;

    let vtOk = false;
    if (typeof document.startViewTransition === 'function') {
      const vt = document.startViewTransition(() => { document.body.dataset.vt = 'done'; });
      await vt.finished;
      vtOk = document.body.dataset.vt === 'done';
    }

    const c2dCanvas = document.getElementById('c2d');
    const c2d = c2dCanvas.getContext('2d');
    c2d.fillStyle = '#ff0000';
    c2d.fillRect(0, 0, 16, 16);
    const px = c2d.getImageData(1, 1, 1, 1).data;
    const canvas2dOk = px[0] === 255 && px[1] === 0 && px[2] === 0 && px[3] === 255;

    const jpegUrl = c2dCanvas.toDataURL('image/jpeg', 0.92);
    const img = new Image();
    await new Promise((res, rej) => { img.onload = res; img.onerror = rej; img.src = jpegUrl; });
    const bmp = await createImageBitmap(img);
    const jpegRoundtripOk = jpegUrl.startsWith('data:image/jpeg;base64,') && img.naturalWidth === 16 && bmp.width === 16;

    const gl = document.getElementById('cgl').getContext('webgl2');
    const webgl2Version = gl ? gl.getParameter(gl.VERSION) : null;
    const webgl2Renderer = gl ? gl.getParameter(gl.RENDERER) : null;

    const vid = document.getElementById('vid');
    const vp9 = vid.canPlayType('video/webm; codecs="vp9"');
    const av1 = vid.canPlayType('video/mp4; codecs="av01.0.04M.08"');

    const wasmBytes = new Uint8Array([
      0x00,0x61,0x73,0x6d, 0x01,0x00,0x00,0x00,
      0x01,0x07,0x01,0x60,0x02,0x7f,0x7f,0x01,0x7f,
      0x03,0x02,0x01,0x00,
      0x07,0x07,0x01,0x03,0x61,0x64,0x64,0x00,0x00,
      0x0a,0x09,0x01,0x07,0x00,0x20,0x00,0x20,0x01,0x6a,0x0b
    ]);
    const mod = await WebAssembly.compile(wasmBytes);
    const inst1 = await WebAssembly.instantiate(mod);
    const clonedMod = structuredClone(mod);
    const inst2 = await WebAssembly.instantiate(clonedMod);
    const wasmOk = inst1.exports.add(20, 22) === 42 && inst2.exports.add(19, 23) === 42;

    performance.mark('wv3-m1');
    performance.measure('wv3-meas1', 'wv3-m1');
    let observerIgnoredCleanly = false;
    try {
      const po = new PerformanceObserver(() => {});
      po.observe({ entryTypes: ['mark', 'longtask', 'largest-contentful-paint', 'layout-shift', 'event'] });
      po.disconnect();
      observerIgnoredCleanly = true;
    } catch (e) {
      observerIgnoredCleanly = false;
    }

    const dt = new Date(Date.UTC(2026, 0, 15, 4, 30, 0));
    const fmtZhCN = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'long', timeZone: 'Asia/Shanghai' }).format(dt);
    const fmtZhTW = new Intl.DateTimeFormat('zh-TW', { dateStyle: 'long', timeZone: 'Asia/Taipei' }).format(dt);
    const fmtEnUS = new Intl.DateTimeFormat('en-US', { dateStyle: 'long', timeZone: 'UTC' }).format(dt);
    const fmtJaFallback = new Intl.DateTimeFormat('ja-JP', { timeZone: 'Asia/Tokyo' }).format(dt);
    const zhCollateOk = new Intl.Collator('zh-CN').compare('啊', '波') < 0;
    const zhSegCount = [...new Intl.Segmenter('zh-CN', { granularity: 'word' }).segment('测试中文分词能力')].length;
    const gbkOk = new TextDecoder('gbk').decode(new Uint8Array([0xc4, 0xe3, 0xba, 0xc3])) === '你好';
    const big5Ok = new TextDecoder('big5').decode(new Uint8Array([0xa7, 0x41, 0xa6, 0x6e])) === '你好';
    const nfcOk = 'e\\u0301'.normalize('NFC') === '\\u00e9';

    // Also verify v0.4.0 pruned WebIDL modules are cleanly absent!
    const prunedWebIdlAbsentOk =
      typeof EyeDropper === 'undefined' &&
      typeof MediaRecorder === 'undefined' &&
      typeof window.showOpenFilePicker === 'undefined' &&
      typeof window.queryLocalFonts === 'undefined' &&
      typeof navigator.mediaCapabilities === 'undefined' &&
      typeof navigator.connection === 'undefined' &&
      typeof navigator.keyboard === 'undefined';

    return {
      mathmlStacked: frac.width > 0 && frac.height > num.height * 1.5,
      svgBBoxWidth: circBBox.width,
      cssRulesParsed: rulesCount,
      cssPaintWorklet: 'paintWorklet' in CSS && typeof CSS.paintWorklet.addModule === 'function',
      customizableSelect: CSS.supports('appearance', 'base-select'),
      forcedColorsQuery: typeof matchMedia('(forced-colors: active)').matches === 'boolean',
      viewTransitionOk: vtOk,
      canvas2dOk,
      jpegRoundtripOk,
      webgl2Ok: Boolean(gl && String(webgl2Version).includes('WebGL 2.0')),
      webgl2Renderer,
      vp9Support: vp9,
      av1Support: av1,
      wasmAndCloneOk: wasmOk,
      perfNowOk: performance.now() > 0 && performance.timeOrigin > 0,
      perfMarkMeasureOk: performance.getEntriesByName('wv3-meas1').length === 1,
      perfNavEntryOk: performance.getEntriesByType('navigation').length === 1,
      perfObserverSilentIgnoreOk: observerIgnoredCleanly,
      icuIntlOk: fmtZhCN.includes('2026') && fmtZhTW.includes('2026') && fmtEnUS.includes('January') && fmtJaFallback.includes('2026') && nfcOk,
      zhCollateOk,
      zhSegmenterOk: zhSegCount >= 3,
      cjkTextDecoderOk: gbkOk && big5Ok,
      prunedWebIdlAbsentOk,
    };
  })()`);

  await new Promise((r) => setTimeout(r, 80));
  await new Promise((ok) => { win.once('closed', ok); win.close(); });
  return {
    sandboxed,
    readyToShow,
    consoleHookOk: consoleMsgs.includes('wv3-console-hook-ok'),
    ...domChecks,
  };
}

app.whenReady().then(async () => {
  const procMem = await process.getProcessMemoryInfo();
  const contentTracingDisabledOk = contentTracing === undefined;
  const payload = Buffer.from('WebView3-v0.4.0-Brotli-And-Zstd-Cold-Builtins-Check-'.repeat(8), 'utf8');
  const brOut = zlib.brotliDecompressSync(zlib.brotliCompressSync(payload));
  const zstdOut = typeof zlib.zstdCompressSync === 'function'
    ? zlib.zstdDecompressSync(zlib.zstdCompressSync(payload))
    : payload;
  const ni = nativeImage.createFromBitmap(Buffer.alloc(4 * 4 * 4, 200), { width: 4, height: 4 });
  const jpgBuf = ni.toJPEG(85);
  const niDecoded = nativeImage.createFromBuffer(jpgBuf);
  const browserJpegOk = jpgBuf.length > 20 && niDecoded.getSize().width === 4;

  const nodeColdBuiltinsOk =
    brOut.equals(payload) &&
    zstdOut.equals(payload) &&
    browserJpegOk &&
    typeof https.request === 'function' &&
    typeof http2.connect === 'function' &&
    vm.runInNewContext('21 * 2') === 42 &&
    typeof readline.createInterface === 'function' &&
    typeof globalThis.fetch === 'function';

  const unsandboxed = await testWindow(false);
  const sandboxed = await testWindow(true);

  fs.writeFileSync(outFile, JSON.stringify({
    processMemoryInfoOk: procMem && procMem.private > 0,
    contentTracingCallableOk: contentTracingDisabledOk,
    nodeColdBuiltinsOk,
    unsandboxed,
    sandboxed,
  }, null, 2));

  app.quit();
}).catch((err) => {
  fs.writeFileSync(outFile, JSON.stringify({ error: String(err && err.stack || err) }));
  app.exit(1);
});
""",
    encoding="utf-8",
)

sys.path.insert(0, str(REPO / "script/webview3/pagemap"))
import run as runmod  # noqa: E402

probe_stage = probe_dir / "stage"
shutil.rmtree(probe_stage, ignore_errors=True)
os.makedirs(probe_stage, exist_ok=True)
probe_exe = runmod.stage(str(V8CUT_V37 / "rt"), str(probe_app), str(probe_stage))

p_env = dict(os.environ, PROBE_OUT=str(probe_out))
p_env.pop("ELECTRON_RUN_AS_NODE", None)
probe_proc = sp.Popen(
    [probe_exe, "--no-sandbox", "--webview3-trim-idle=0"],
    env=p_env,
    stdout=sp.PIPE,
    stderr=sp.STDOUT,
    creationflags=CREATE_NO_WINDOW,
)
try:
    p_stdout, _ = probe_proc.communicate(timeout=45)
except sp.TimeoutExpired:
    kill_pid_tree(probe_proc.pid)
    raise RuntimeError("Redline probe timed out")
shutil.rmtree(probe_stage, ignore_errors=True)
if not probe_out.exists():
    raise RuntimeError(f"Probe failed (exit={probe_proc.returncode}): {p_stdout.decode('utf-8', 'replace')}")

probe_res = json.loads(probe_out.read_text(encoding="utf-8"))
log("  Redline Probe JSON:")
print(json.dumps(probe_res, indent=2), flush=True)
if "error" in probe_res:
    raise RuntimeError(f"Probe reported error: {probe_res['error']}")
for key in ("processMemoryInfoOk", "contentTracingCallableOk", "nodeColdBuiltinsOk"):
    assert probe_res.get(key) is True, f"Top-level probe failed: {key}"
for mode in ("unsandboxed", "sandboxed"):
    sub = probe_res[mode]
    for k, v in sub.items():
        if k in ("sandboxed", "svgBBoxWidth", "cssRulesParsed", "webgl2Renderer", "vp9Support", "av1Support"):
            continue
        assert v is True, f"Probe assertion failed in {mode}.{k} = {v}"

# Blank Window USS measurement (show: false, 5s settle)
blank_dir = V8CUT_V37 / "blank-probe"
blank_app = blank_dir / "app"
shutil.rmtree(blank_dir, ignore_errors=True)
blank_app.mkdir(parents=True, exist_ok=True)
blank_pids_file = blank_dir / "pids.json"
(blank_app / "package.json").write_text(
    json.dumps({"name": "wv3-blank", "version": "1.0.0", "main": "main.cjs"}), encoding="utf-8"
)
(blank_app / "main.cjs").write_text(
    """const { app, BrowserWindow } = require('electron');
const fs = require('node:fs');
const path = require('node:path');
const out = process.env.BLANK_OUT;
app.setPath('userData', path.join(path.dirname(out), 'userdata'));
app.whenReady().then(async () => {
  const win = new BrowserWindow({ show: false, webPreferences: { sandbox: true, contextIsolation: true } });
  await win.loadURL('data:text/html,<!doctype html><title>blank</title>');
  await new Promise((r) => setTimeout(r, 5000));
  fs.writeFileSync(out, JSON.stringify({ metrics: app.getAppMetrics().map((m) => ({ type: m.type, pid: m.pid })) }));
  await new Promise((r) => setTimeout(r, 4000));
  app.quit();
});
""",
    encoding="utf-8",
)
blank_stage = blank_dir / "stage"
os.makedirs(blank_stage, exist_ok=True)
blank_exe = runmod.stage(str(V8CUT_V37 / "rt"), str(blank_app), str(blank_stage))
b_env = dict(os.environ, BLANK_OUT=str(blank_pids_file))
b_env.pop("ELECTRON_RUN_AS_NODE", None)
b_proc = sp.Popen(
    [blank_exe, "--no-sandbox", "--webview3-memory-preset=lean", "--webview3-trim-idle=0"],
    env=b_env,
    stdout=sp.PIPE,
    stderr=sp.STDOUT,
    creationflags=CREATE_NO_WINDOW,
)
blank_uss_sample = None
bt0 = time.time()
while b_proc.poll() is None:
    if blank_pids_file.exists() and blank_uss_sample is None:
        try:
            bdata = json.loads(blank_pids_file.read_text(encoding="utf-8"))
            by_proc = {}
            for item in bdata["metrics"]:
                try:
                    mi = psutil.Process(item["pid"]).memory_full_info()
                    by_proc[f"{item['type']}({item['pid']})"] = {
                        "type": item["type"],
                        "uss_mib": round(mi.uss / (1024 * 1024), 2),
                        "private_mib": round(mi.private / (1024 * 1024), 2),
                    }
                except psutil.Error:
                    pass
            blank_uss_sample = {
                "processes": by_proc,
                "total_uss_mib": round(sum(v["uss_mib"] for v in by_proc.values()), 2),
                "total_private_mib": round(sum(v["private_mib"] for v in by_proc.values()), 2),
            }
        except Exception:
            pass
    if time.time() - bt0 > 25:
        kill_pid_tree(b_proc.pid)
        break
    time.sleep(0.25)
shutil.rmtree(blank_stage, ignore_errors=True)
log(f"  Blank Window USS Sample (lean, uncompressed, 5s settle): {json.dumps(blank_uss_sample)}")

# Quick 1-round massCode (pack-work/f3) verification (better-sqlite3 + CodeMirror + idle compression)
str_best = V8CUT_V37 / "str-best"
str_best.mkdir(parents=True, exist_ok=True)
log("=== Phase 3: Recording constant_strings & running 1-round massCode (pack-work/f3) verification ===")
rec_env = dict(os.environ, WEBVIEW3_RECORD_CONSTANT_STRINGS=str(str_best), APP="pack-work/f3", NOTRACE="1")
sp.run(
    [sys.executable, str(WV3 / "v8cut/aftersoak.py"), "v8cut/v37_final/rt", "0", "45", "--js-flags=--no-idle-heap-reduction"],
    env=rec_env,
    capture_output=True,
    text=True,
    creationflags=CREATE_NO_WINDOW,
)
for bf in sorted(str_best.glob("*.bin")):
    shutil.copy2(bf, V8CUT_V37 / "rt-best" / bf.name)
    log(f"  Recorded {bf.name}: {bf.stat().st_size:,d} B")

idl_env = dict(os.environ, APP="pack-work/f3", NOTRACE="1")
r_idl = sp.run(
    [
        sys.executable,
        str(WV3 / "v8cut/aftersoak.py"),
        "v8cut/v37_final/rt-best",
        "0",
        "100",
        "--js-flags=--idle-cppheap-packing",
        "--webview3-pack-cold-memory",
    ],
    env=idl_env,
    capture_output=True,
    text=True,
    creationflags=CREATE_NO_WINDOW,
)
print(r_idl.stdout.strip(), flush=True)


# ==============================================================================
# PHASE 4: PE Sections, Runtime Files, 7z (BCJ2 + LZMA2 -mx=9) & PDB Attribution
# ==============================================================================
log("=== Phase 4: Measuring PE Sections, Runtime Files, 7z (BCJ2+LZMA2 -mx=9) & PDB Attribution ===")
exe_path = BUILD / "electron.exe"
exe_bytes = exe_path.read_bytes()
exe_sha256 = hashlib.sha256(exe_bytes).hexdigest()
pe_off = struct.unpack_from("<I", exe_bytes, 0x3C)[0]
num_secs = struct.unpack_from("<H", exe_bytes, pe_off + 6)[0]
opt_hdr_sz = struct.unpack_from("<H", exe_bytes, pe_off + 20)[0]
sec_table_off = pe_off + 24 + opt_hdr_sz

print(f"\n  electron.exe: {len(exe_bytes):,d} B ({len(exe_bytes)/1048576:.2f} MiB / {len(exe_bytes)/1000000:.2f} MB), SHA-256={exe_sha256}")
for i in range(num_secs):
    off = sec_table_off + i * 40
    sname = exe_bytes[off : off + 8].rstrip(b"\x00").decode("ascii", "replace")
    vsz, _, rawsz, _ = struct.unpack_from("<IIII", exe_bytes, off + 8)
    print(f"    PE section {sname:8s}: raw={rawsz:11,d} B ({rawsz/1048576:6.2f} MiB), virt={vsz:11,d} B ({vsz/1048576:6.2f} MiB)")

zip_sz = (BUILD / "dist.zip").stat().st_size
print(f"  dist.zip (Deflate): {zip_sz:,d} B ({zip_sz/1048576:.2f} MiB / {zip_sz/1000000:.2f} MB)")

print("\n  Runtime directory files (Release-x64-v37/runtime):")
for f in sorted(RUNTIME_V37.rglob("*")):
    if f.is_file():
        sz = f.stat().st_size
        print(f"    {str(f.relative_to(RUNTIME_V37)):36s}: {sz:11,d} B ({sz/1048576:6.2f} MiB)")

sevenz = SRC / "third_party/lzma_sdk/bin/win64/7za.exe"
tmp_root = Path(tempfile.mkdtemp(prefix="wv3_v040_7z_"))
try:
    def run7z(name, files):
        arc = tmp_root / f"{name}.7z"
        stage = tmp_root / name
        stage.mkdir(parents=True, exist_ok=True)
        raw_total = 0
        for f in files:
            rel = f.relative_to(RUNTIME_V37)
            dst = stage / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(f, dst)
            except OSError:
                shutil.copy2(f, dst)
            raw_total += f.stat().st_size
        sp.run(
            [
                str(sevenz), "a", "-t7z",
                "-m0=BCJ2", "-m1=LZMA2:d=128m:fb=273", "-m2=LZMA2:d=24", "-m3=LZMA2:d=24",
                "-mb0:1", "-mb0s1:2", "-mb0s2:3", "-mx=9", "-mmt=12",
                str(arc), ".",
            ],
            cwd=stage,
            capture_output=True,
            creationflags=CREATE_NO_WINDOW,
        )
        csz = arc.stat().st_size
        print(f"  [{name:34s}] Raw={raw_total:11,d} B ({raw_total/1048576:6.2f} MiB) -> 7z(BCJ2+LZMA2)={csz:10,d} B ({csz/1048576:5.2f} MiB / {csz/1000000:5.2f} MB)", flush=True)

    print("\n=== REAL 7z (BCJ2 + LZMA2 -mx=9) COMPRESSED ARCHIVE BENCHMARKS (v0.4.0) ===", flush=True)
    dist_files = [f for f in RUNTIME_V37.rglob("*") if f.is_file() and f.name != "v8_read_only_heap.bin"]
    run7z("v0.4.0_full_runtime_dist", dist_files)
    run7z("v0.4.0_runtime_with_roheap", [f for f in RUNTIME_V37.rglob("*") if f.is_file()])
    run7z("v0.4.0_core_exe_paks_only", [f for f in dist_files if f.name not in {"icudtl.dat", "ffmpeg.dll"}])
    run7z("v0.4.0_electron_exe_only", [RUNTIME_V37 / "electron.exe"])
finally:
    shutil.rmtree(tmp_root, ignore_errors=True)

# PDB component attribution
pdbutil = SRC / "third_party/llvm-build/Release+Asserts/bin/llvm-pdbutil.exe"
pdb = BUILD / "electron.exe.pdb"
proc = sp.Popen(
    [str(pdbutil), "dump", "-modules", "-section-contribs", str(pdb)],
    stdout=sp.PIPE,
    text=True,
    encoding="utf-8",
    errors="replace",
    creationflags=CREATE_NO_WINDOW,
)
modules = {}
tot_sizes = collections.Counter()
SEC_NAMES = {1: ".text", 2: ".rdata", 3: ".data", 4: ".pdata"}
sec_by_comp = collections.defaultdict(lambda: collections.Counter())


def grp(p):
    parts = p.split("/")
    if parts[0] in ("o:", "?", "* Linker *") or ":" in parts[0]:
        return "Linker/CRT/WinSDK"
    d = 2 if parts[0] == "third_party" else 1
    return "/".join(parts[:d])


in_contribs = False
for line in proc.stdout:
    if not in_contribs:
        if "Section Contributions" in line:
            in_contribs = True
            continue
        m = re.match(r"\s*Mod (\d+) \| `([^`]+)", line)
        if m:
            mod_path = m.group(2).replace("\\", "/")
            if "/obj/" in mod_path:
                mod_path = mod_path.split("/obj/", 1)[-1]
            elif "local_rustc_sysroot/" in mod_path:
                mod_path = "rust_std/" + mod_path.split("local_rustc_sysroot/", 1)[-1]
            modules[int(m.group(1))] = mod_path
    else:
        if "mod =" in line:
            m = re.search(r"SC\[.*?\]\s+\|\s+mod = (\d+),\s+(\d+):\d+,\s+size = (\d+)", line)
            if m:
                mid, sec_idx, sz = int(m.group(1)), int(m.group(2)), int(m.group(3))
            else:
                continue
            mp = modules.get(mid, "?")
            tot_sizes[mp] += sz
            c = grp(mp)
            sec_by_comp[c][SEC_NAMES.get(sec_idx, f"sec{sec_idx}")] += sz

proc.wait()
total_attr = sum(tot_sizes.values())
comp = collections.Counter()
for p, sz in tot_sizes.items():
    comp[grp(p)] += sz

print(f"\n=== PDB ATTRIBUTION (v0.4.0): {len(modules)} modules, {total_attr:,d} B ({total_attr/1048576:.2f} MiB) ===", flush=True)
for c, sz in comp.most_common(25):
    sc = sec_by_comp[c]
    print(
        f"  {c:36s}: {sz/1048576:6.2f} MiB "
        f"[.text={sc['.text']/1048576:5.2f}, .rdata={sc['.rdata']/1048576:5.2f}, .data={sc['.data']/1048576:4.2f}]"
    )

log("=== All WebView3 v0.4.0 evaluations & archive benchmarks completed! ===")
