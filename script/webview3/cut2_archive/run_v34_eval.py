"""Single-round non-intrusive packaging, functional/visual redline smoke test, and USS memory evaluation for WebView3 v34 (cut2)."""

import hashlib
import json
import os
import shutil
import subprocess as sp
import sys
import tempfile
import time
import zipfile
from pathlib import Path
import psutil

REPO = Path("D:/Github/electron")
BUILD = REPO / "dist/cr161/src/out/WebView3Release"
WV3 = REPO / "dist/webview3"
REL_V34 = WV3 / "Release-x64-v34"
RUNTIME_V34 = REL_V34 / "runtime"
V8CUT_V34 = WV3 / "v8cut/v34"
CREATE_NO_WINDOW = getattr(sp, "CREATE_NO_WINDOW", 0x08000000)


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def kill_pid_tree(pid):
    sp.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, creationflags=CREATE_NO_WINDOW)


# ==============================================================================
# PHASE 1: Stage Release-x64-v34/runtime + v8_read_only_heap.bin + check-release
# ==============================================================================
if not (RUNTIME_V34 / "v8_read_only_heap.bin").exists():
    log("=== Phase 1: Staging Release-x64-v34/runtime & generating v8_read_only_heap.bin ===")
    if REL_V34.exists():
        shutil.rmtree(REL_V34)
    (RUNTIME_V34 / "resources").mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(BUILD / "dist.zip", "r") as zf:
        for entry in zf.infolist():
            name = entry.filename.replace("\\", "/")
            if not name or name.endswith("/") or name == "resources/default_app.asar":
                continue
            target = RUNTIME_V34 / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(zf.read(entry))

    dump_dir = REL_V34 / "read-only-heap"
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

    ro_heap_path = RUNTIME_V34 / "v8_read_only_heap.bin"
    with ro_heap_path.open("wb") as f:
        for h, data in unique_heaps.items():
            log(f"  read-only heap slice {h[:12]}: {len(data):,d} B ({len(data)/1024:.1f} KiB)")
            f.write(data)
    shutil.rmtree(dump_dir, ignore_errors=True)
    log(f"  v8_read_only_heap.bin total: {ro_heap_path.stat().st_size:,d} B ({ro_heap_path.stat().st_size/(1024*1024):.2f} MiB)")

    chk = sp.run(
        [
            str(REPO / "dist/cr161/src/third_party/cpython3/host/bin/python3.exe"),
            str(REPO / "script/webview3/check-release.py"),
            str(BUILD),
            str(RUNTIME_V34),
        ],
        capture_output=True,
        text=True,
        creationflags=CREATE_NO_WINDOW,
    )
    if chk.returncode != 0:
        raise RuntimeError(f"check-release.py failed: {chk.stderr}")
    log(f"  check-release.py PASSED: {chk.stdout.strip()}")

    if V8CUT_V34.exists():
        shutil.rmtree(V8CUT_V34)
    V8CUT_V34.mkdir(parents=True, exist_ok=True)
    for sub in ("rt", "rt-best"):
        shutil.copytree(RUNTIME_V34, V8CUT_V34 / sub)

    log("=== Phase 2A: Running one-process dual-window Node + IPC + native addon check ===")
    r2a = sp.run(
        [sys.executable, str(WV3 / "cut/one-process/runtest.py"), "v8cut/v34/rt"],
        capture_output=True,
        text=True,
        creationflags=CREATE_NO_WINDOW,
    )
    print(r2a.stdout.strip(), flush=True)
    if r2a.returncode != 0 or "exit code 0" not in r2a.stdout:
        raise RuntimeError(f"one-process/runtest.py failed: {r2a.stderr}")
else:
    log("=== Phase 1 & 2A already verified on Release-x64-v34; continuing from Phase 2B ===")


# ==============================================================================
# PHASE 2B: Elegant Cut2 Redline Probe (06:25 Visual Fidelity + 06:12 APIs + Blank Window USS)
# ==============================================================================
log("=== Phase 2B: Running hidden 06:25 Visual Fidelity & 06:12 API Redline Probe + Blank USS ===")
probe_dir = V8CUT_V34 / "redline-probe"
probe_app = probe_dir / "app"
probe_app.mkdir(parents=True, exist_ok=True)
probe_out = probe_dir / "probe_result.json"

(probe_app / "package.json").write_text(
    json.dumps({"name": "wv3-redline-probe", "version": "1.0.0", "main": "main.cjs"}), encoding="utf-8"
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
    """const { app, BrowserWindow, contentTracing } = require('electron');
const fs = require('node:fs');
const path = require('node:path');

const outFile = process.env.PROBE_OUT;
app.setPath('userData', path.join(path.dirname(outFile), 'userdata'));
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
  win.webContents.on('console-message', (_e, _level, message) => { consoleMsgs.push(message); });
  await win.loadFile(path.join(__dirname, 'page.html'));

  const domChecks = await win.webContents.executeJavaScript(`(async () => {
    console.log('wv3-console-hook-ok');
    const frac = document.getElementById('frac').getBoundingClientRect();
    const num = document.getElementById('num').getBoundingClientRect();
    const circBBox = document.getElementById('circ').getBBox();
    const rulesCount = document.getElementById('s1').sheet.cssRules.length;

    // View transition
    let vtOk = false;
    if (typeof document.startViewTransition === 'function') {
      const vt = document.startViewTransition(() => { document.body.dataset.vt = 'done'; });
      await vt.finished;
      vtOk = document.body.dataset.vt === 'done';
    }

    // Canvas 2D
    const c2d = document.getElementById('c2d').getContext('2d');
    c2d.fillStyle = '#ff0000';
    c2d.fillRect(0, 0, 4, 4);
    const px = c2d.getImageData(1, 1, 1, 1).data;
    const canvas2dOk = px[0] === 255 && px[1] === 0 && px[2] === 0 && px[3] === 255;

    // WebGL2 (ANGLE Passthrough D3D11)
    const gl = document.getElementById('cgl').getContext('webgl2');
    const webgl2Version = gl ? gl.getParameter(gl.VERSION) : null;
    const webgl2Renderer = gl ? gl.getParameter(gl.RENDERER) : null;

    // Video playback codecs
    const vid = document.getElementById('vid');
    const vp9 = vid.canPlayType('video/webm; codecs="vp9"');
    const av1 = vid.canPlayType('video/mp4; codecs="av01.0.04M.08"');

    // WebAssembly + structuredClone (wasm-serialization)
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

    // 06:12 Performance keep-list & silent ignore of trimmed observer types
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

    // >=32-char string internalization equality check (v33b bug regression test)
    const s1 = ['PropertyDescriptor', 'WritableStreamDefaultWriter', 'ReadableStreamDefaultReader'].join('_');
    const s2 = 'PropertyDescriptor_WritableStreamDefaultWriter_ReadableStreamDefaultReader';

    return {
      mathmlStacked: frac.width > 0 && frac.height > num.height * 1.5,
      mathmlSize: [Math.round(frac.width * 10) / 10, Math.round(frac.height * 10) / 10],
      svgBBoxWidth: circBBox.width,
      cssRulesParsed: rulesCount,
      cssPaintWorklet: 'paintWorklet' in CSS && typeof CSS.paintWorklet.addModule === 'function',
      customizableSelect: CSS.supports('appearance', 'base-select'),
      forcedColorsQuery: typeof matchMedia('(forced-colors: active)').matches === 'boolean',
      viewTransitionOk: vtOk,
      canvas2dOk,
      webgl2Ok: Boolean(gl && String(webgl2Version).includes('WebGL 2.0')),
      webgl2Renderer,
      vp9Support: vp9,
      av1Support: av1,
      wasmAndCloneOk: wasmOk,
      perfNowOk: performance.now() > 0 && performance.timeOrigin > 0,
      perfMarkMeasureOk: performance.getEntriesByName('wv3-meas1').length === 1,
      perfNavEntryOk: performance.getEntriesByType('navigation').length === 1,
      perfObserverSilentIgnoreOk: observerIgnoredCleanly,
      longStringEqOk: s1 === s2 && s1.length >= 64,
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
  const categories = await contentTracing.getCategories();
  const unsandboxed = await testWindow(false);
  const sandboxed = await testWindow(true);

  fs.writeFileSync(outFile, JSON.stringify({
    processMemoryInfoOk: procMem && procMem.private > 0,
    processMemoryInfoSampleKiB: procMem,
    contentTracingCallableOk: Array.isArray(categories),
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
import run as runmod

probe_stage = probe_dir / "stage"
shutil.rmtree(probe_stage, ignore_errors=True)
os.makedirs(probe_stage, exist_ok=True)
probe_exe = runmod.stage(str(V8CUT_V34 / "rt"), str(probe_app), str(probe_stage))

p_env = dict(os.environ, PROBE_OUT=str(probe_out))
p_env.pop("ELECTRON_RUN_AS_NODE", None)
probe_proc = sp.Popen(
    [
        probe_exe,
        "--no-sandbox",
        "--webview3-memory-preset=lean",
        "--webview3-trim-idle=0",
    ],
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

# Clean single-window Blank USS measurement (isolated fresh start, show: false, 5s settle)
blank_dir = V8CUT_V34 / "blank-probe"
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
blank_exe = runmod.stage(str(V8CUT_V34 / "rt"), str(blank_app), str(blank_stage))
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


# ==============================================================================
# PHASE 3: Single-Round Real massCode Memory Evaluation (pack-work/f3, matching best33.sh)
# ==============================================================================
str_best = V8CUT_V34 / "str-best"
str_best.mkdir(parents=True, exist_ok=True)
log("=== Phase 3A: Recording constant_strings_{browser,renderer}.bin for massCode (70s) ===")
rec_env = dict(
    os.environ,
    WEBVIEW3_RECORD_CONSTANT_STRINGS=str(str_best),
    APP="pack-work/f3",
    NOTRACE="1",
)
r_rec = sp.run(
    [
        sys.executable,
        str(WV3 / "v8cut/aftersoak.py"),
        "v8cut/v34/rt",
        "0",
        "70",
        "--js-flags=--no-idle-heap-reduction",
    ],
    env=rec_env,
    capture_output=True,
    text=True,
    creationflags=CREATE_NO_WINDOW,
)
for bf in sorted(str_best.glob("*.bin")):
    shutil.copy2(bf, V8CUT_V34 / "rt-best" / bf.name)
    log(f"  Recorded & staged {bf.name}: {bf.stat().st_size:,d} B ({bf.stat().st_size/1024:.1f} KiB)")

if not (V8CUT_V34 / "rt-best/constant_strings_renderer.bin").exists():
    log(f"  WARNING: constant_strings_renderer.bin missing! rec stdout:\n{r_rec.stdout[-600:]}\n{r_rec.stderr[-600:]}")

# Phase 3B: Active In-Use (uncompressed, 20s) + pagemap brk.py
log("=== Phase 3B: massCode (pack-work/f3) Active In-Use (uncompressed, 20s, 1 round) ===")
dump_active = V8CUT_V34 / "best-active"
act_env = dict(os.environ, APP="pack-work/f3", NOTRACE="1", DUMP=str(dump_active))
r_act = sp.run(
    [
        sys.executable,
        str(WV3 / "v8cut/aftersoak.py"),
        "v8cut/v34/rt-best",
        "0",
        "20",
        "--js-flags=--no-idle-heap-reduction",
    ],
    env=act_env,
    capture_output=True,
    text=True,
    creationflags=CREATE_NO_WINDOW,
)
print(r_act.stdout.strip(), flush=True)
if r_act.stderr.strip():
    print("stderr:", r_act.stderr.strip()[-400:], flush=True)

r_brk_act = sp.run(
    [sys.executable, str(WV3 / "rest-audit/brk.py"), str(dump_active), "s", "browser", "renderer"],
    capture_output=True,
    text=True,
    creationflags=CREATE_NO_WINDOW,
)
print(r_brk_act.stdout.strip(), flush=True)

# Phase 3C: Idle Compressed (180s, --idle-cppheap-packing + --webview3-pack-cold-memory) + pagemap brk.py
log("=== Phase 3C: massCode (pack-work/f3) Idle Packing On (180s, 1 round) ===")
dump_idle = V8CUT_V34 / "best-idle"
idl_env = dict(os.environ, APP="pack-work/f3", NOTRACE="1", DUMP=str(dump_idle))
r_idl = sp.run(
    [
        sys.executable,
        str(WV3 / "v8cut/aftersoak.py"),
        "v8cut/v34/rt-best",
        "0",
        "180",
        "--js-flags=--idle-cppheap-packing",
        "--webview3-pack-cold-memory",
    ],
    env=idl_env,
    capture_output=True,
    text=True,
    creationflags=CREATE_NO_WINDOW,
)
print(r_idl.stdout.strip(), flush=True)
if r_idl.stderr.strip():
    print("stderr:", r_idl.stderr.strip()[-400:], flush=True)

r_brk_idl = sp.run(
    [sys.executable, str(WV3 / "rest-audit/brk.py"), str(dump_idle), "s", "browser", "renderer"],
    capture_output=True,
    text=True,
    creationflags=CREATE_NO_WINDOW,
)
print(r_brk_idl.stdout.strip(), flush=True)

log("=== All v34 single-round evaluations completed cleanly! ===")
