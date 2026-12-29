"""Full acceptance, bidirectional redline probe, USS memory baseline, PE section delta (vs v0.4.0),
and symmetric 4-tier 7z (BCJ2+LZMA2:d=128m:fb=273 -mx=9) benchmark for WebView3 v0.5.0 (Release-x64-v38).

Recommended invocation (under machine-wide measure lock, matching eval_v040.py):
  python script/webview3/lock.py measure -- python dist/webview3/cut2/eval_v050.py

Optional flags:
  --lock          Acquire script/webview3/lock.py measure internally (do NOT combine with lock.py wrapper)
  --restage       Force re-extracting Release-x64-v38/runtime from out/WebView3Release/dist.zip
  --skip-masscode Skip the 1-round massCode (pack-work/f3) idle-compression check
  --skip-pdb      Skip llvm-pdbutil section attribution
"""

import argparse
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
REL_V38 = WV3 / "Release-x64-v38"
RUNTIME_V38 = REL_V38 / "runtime"
V8CUT_V38 = WV3 / "v8cut/v38_final"
OUT_JSON = WV3 / "cut2/eval_v050_results.json"
LOCK_SCRIPT = REPO / "script/webview3/lock.py"
CREATE_NO_WINDOW = getattr(sp, "CREATE_NO_WINDOW", 0x08000000)

FORBIDDEN_RUNTIME_NAMES = {
    "ffmpeg.dll",
    "d3dcompiler_47.dll",
    "dxcompiler.dll",
    "vk_swiftshader.dll",
    "LICENSES.chromium.html",
    "default_app.asar",
}

PRECODED_PAYLOAD_STR = "WebView3-v0.5.0-Brotli-And-Zstd-Cold-Builtins-Check-" * 4
PRECODED_BROTLI_B64 = "G88AAES3eV4TIeLPniPoDDsEKSgrNxlJsby4U5vj/agSPlMmhpwdbihL0W8o6naFPPOwdVF0Cw4="
PRECODED_ZSTD_B64 = "KLUv/SDQ7QEARANXZWJWaWV3My12MC41LjAtQnJvdGxpLUFuZC1ac3RkLUNvbGQtQnVpbHRpbnMtQ2hlY2stAQCUuZSCAg=="


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def kill_pid_tree(pid):
    sp.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, creationflags=CREATE_NO_WINDOW)


def parse_pe_sections(exe_path: Path):
    data = exe_path.read_bytes()
    sha256 = hashlib.sha256(data).hexdigest()
    pe_off = struct.unpack_from("<I", data, 0x3C)[0]
    num_secs = struct.unpack_from("<H", data, pe_off + 6)[0]
    opt_hdr_sz = struct.unpack_from("<H", data, pe_off + 20)[0]
    sec_table_off = pe_off + 24 + opt_hdr_sz
    sections = {}
    for i in range(num_secs):
        off = sec_table_off + i * 40
        sname = data[off : off + 8].rstrip(b"\x00").decode("ascii", "replace")
        vsz, _, rawsz, _ = struct.unpack_from("<IIII", data, off + 8)
        sections[sname] = {"raw_bytes": rawsz, "virt_bytes": vsz}
    return {"path": str(exe_path), "size_bytes": len(data), "sha256": sha256, "sections": sections}


def record_read_only_heap(source_exe: Path, runtime_dir: Path, work_dir: Path):
    dump_dir = work_dir / "read-only-heap"
    shutil.rmtree(dump_dir, ignore_errors=True)
    dump_dir.mkdir(parents=True, exist_ok=True)
    ro_env = dict(os.environ, WEBVIEW3_DUMP_READ_ONLY_HEAP=str(dump_dir))
    ro_env.pop("ELECTRON_RUN_AS_NODE", None)
    ro_proc = sp.Popen(
        [str(source_exe), str(REPO / "script/webview3/read-only-heap"), "--no-sandbox", f"--user-data-dir={dump_dir / 'profile'}"],
        env=ro_env, stdout=sp.PIPE, stderr=sp.STDOUT, creationflags=CREATE_NO_WINDOW,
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
    ro_heap_path = runtime_dir / "v8_read_only_heap.bin"
    slices = []
    with ro_heap_path.open("wb") as out_f:
        for h, data in unique_heaps.items():
            log(f"  read-only heap slice {h[:12]}: {len(data):,d} B ({len(data)/1024:.1f} KiB)")
            slices.append({"sha256_prefix": h[:12], "bytes": len(data)})
            out_f.write(data)
    shutil.rmtree(dump_dir, ignore_errors=True)
    total = ro_heap_path.stat().st_size
    log(f"  v8_read_only_heap.bin total: {total:,d} B ({total/(1024*1024):.2f} MiB)")
    return {"total_bytes": total, "slices": slices}


def run_eval(args):
    t_start = time.time()
    results = {
        "version": "v0.5.0",
        "release_dir": str(REL_V38),
        "runtime_dir": str(RUNTIME_V38),
        "build_dir": str(BUILD),
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "passed": False,
        "phase1_static_audit": {},
        "phase2a_one_process": {},
        "phase2b_redline_probe": {},
        "phase3_memory": {},
        "phase4_archives_and_pe": {},
        "phase4_pdb_attribution": {},
    }

    log("=== Phase 1: Static Audit, Staging Check & check-release.py ===")
    dist_zip_path = BUILD / "dist.zip"
    dist_zip_has_default_app = False
    dist_zip_size = None
    if dist_zip_path.exists():
        dist_zip_size = dist_zip_path.stat().st_size
        with zipfile.ZipFile(dist_zip_path, "r") as zf:
            names = [e.filename.replace("\\", "/") for e in zf.infolist()]
            dist_zip_has_default_app = any(n == "resources/default_app.asar" or n.endswith("/default_app.asar") for n in names)
    log(f"  dist.zip exists={dist_zip_path.exists()}, size={dist_zip_size}, has_default_app_asar={dist_zip_has_default_app}")

    if args.restage or not (RUNTIME_V38 / "electron.exe").exists():
        log("  Staging Release-x64-v38/runtime from out/WebView3Release/dist.zip (excluding resources/default_app.asar)...")
        if not dist_zip_path.exists():
            raise FileNotFoundError(f"Missing {dist_zip_path}")
        if REL_V38.exists():
            shutil.rmtree(REL_V38)
        (RUNTIME_V38 / "resources").mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(dist_zip_path, "r") as zf:
            for entry in zf.infolist():
                name = entry.filename.replace("\\", "/")
                if not name or name.endswith("/") or name == "resources/default_app.asar":
                    continue
                target = RUNTIME_V38 / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(zf.read(entry))
        ro_info = record_read_only_heap(BUILD / "electron.exe", RUNTIME_V38, REL_V38)
    else:
        log("  Using already-staged Release-x64-v38/runtime.")
        ro_heap_path = RUNTIME_V38 / "v8_read_only_heap.bin"
        if not ro_heap_path.exists():
            ro_info = record_read_only_heap(BUILD / "electron.exe", RUNTIME_V38, REL_V38)
        else:
            ro_info = {"total_bytes": ro_heap_path.stat().st_size, "preexisting": True}
            log(f"  Found existing v8_read_only_heap.bin: {ro_info['total_bytes']:,d} B")

    found_forbidden = []
    for fpath in sorted(RUNTIME_V38.rglob("*")):
        if fpath.is_file() and fpath.name in FORBIDDEN_RUNTIME_NAMES:
            found_forbidden.append(str(fpath.relative_to(RUNTIME_V38)).replace("\\", "/"))
    if found_forbidden:
        raise RuntimeError(f"Forbidden files present in Release-x64-v38/runtime: {found_forbidden}")
    log(f"  Forbidden file check PASSED (all {len(FORBIDDEN_RUNTIME_NAMES)} forbidden names absent).")

    cpython = SRC / "third_party/cpython3/host/bin/python3.exe"
    chk_py = str(cpython) if cpython.exists() else sys.executable
    chk = sp.run(
        [chk_py, str(REPO / "script/webview3/check-release.py"), str(BUILD), str(RUNTIME_V38)],
        capture_output=True, text=True, creationflags=CREATE_NO_WINDOW,
    )
    if chk.returncode != 0:
        raise RuntimeError(f"check-release.py failed (exit={chk.returncode}):\nSTDOUT: {chk.stdout}\nSTDERR: {chk.stderr}")
    chk_json = json.loads(chk.stdout.strip())
    log(f"  check-release.py PASSED: {chk.stdout.strip()}")

    results["phase1_static_audit"] = {
        "dist_zip_size_bytes": dist_zip_size,
        "dist_zip_has_default_app_asar": dist_zip_has_default_app,
        "forbidden_names_checked": sorted(FORBIDDEN_RUNTIME_NAMES),
        "forbidden_found": found_forbidden,
        "read_only_heap": ro_info,
        "check_release": chk_json,
    }

    if V8CUT_V38.exists():
        shutil.rmtree(V8CUT_V38)
    V8CUT_V38.mkdir(parents=True, exist_ok=True)
    for sub in ("rt", "rt-best"):
        shutil.copytree(RUNTIME_V38, V8CUT_V38 / sub)

    log("=== Phase 2A: Running one-process dual-window Node + IPC + native addon check ===")
    r2a = sp.run(
        [sys.executable, str(WV3 / "cut/one-process/runtest.py"), "v8cut/v38_final/rt"],
        capture_output=True, text=True, creationflags=CREATE_NO_WINDOW,
    )
    print(r2a.stdout.strip(), flush=True)
    r2a_ok = (r2a.returncode == 0 and "exit code 0" in r2a.stdout)
    results["phase2a_one_process"] = {
        "passed": r2a_ok, "returncode": r2a.returncode,
        "stdout": r2a.stdout.strip(), "stderr": r2a.stderr.strip(),
    }
    if not r2a_ok:
        raise RuntimeError(f"one-process/runtest.py failed: {r2a.stderr}")

    log("=== Phase 2B: Running v0.5.0 Bidirectional Redline Live Probe ===")
    probe_dir = V8CUT_V38 / "redline-probe"
    probe_app = probe_dir / "app"
    probe_app.mkdir(parents=True, exist_ok=True)
    probe_out = probe_dir / "probe_result.json"

    (probe_app / "package.json").write_text(
        json.dumps({"name": "wv3-v050-probe", "version": "1.0.0", "main": "main.cjs"}), encoding="utf-8"
    )
    (probe_app / "page.html").write_text(
        """<!doctype html>
<html>
<head>
<meta charset="utf-8">
<style id="s1">
  body { margin: 0; font: 14px sans-serif; }
  .grid { display: grid; grid-template-columns: 1fr 1fr; }
  .flex { display: flex; }
  .cq { container-type: inline-size; }
  .parent:has(.child) { color: #111; }
</style>
</head>
<body>
  <div class="grid parent"><div class="flex cq child">v0.5.0</div></div>
  <math id="m" display="block"><mfrac id="frac"><mn id="num">1</mn><mn id="den">2</mn></mfrac><msqrt><mi>x</mi></msqrt></math>
  <svg id="svg" width="60" height="60"><circle id="circ" cx="30" cy="30" r="15" fill="#2563eb"/></svg>
  <canvas id="c2d" width="16" height="16"></canvas>
  <canvas id="cgl1" width="16" height="16"></canvas>
  <canvas id="cgl2" width="16" height="16"></canvas>
</body>
</html>
""",
        encoding="utf-8",
    )

    main_cjs = f"""const {{ app, BrowserWindow }} = require('electron');
const fs = require('node:fs');
const origFs = require('original-fs');
const path = require('node:path');
const https = require('node:https');
const crypto = require('node:crypto');
const vm = require('node:vm');
const readline = require('node:readline');
const zlib = require('node:zlib');

const PRECODED_PAYLOAD = Buffer.from({json.dumps(PRECODED_PAYLOAD_STR)}, 'utf8');
const PRECODED_BROTLI = Buffer.from({json.dumps(PRECODED_BROTLI_B64)}, 'base64');
const PRECODED_ZSTD = Buffer.from({json.dumps(PRECODED_ZSTD_B64)}, 'base64');

const outFile = process.env.PROBE_OUT;
app.setPath('userData', path.join(path.dirname(outFile), 'userdata'));
app.on('window-all-closed', () => {{}});
setTimeout(() => {{ fs.writeFileSync(outFile, JSON.stringify({{ error: 'watchdog_timeout' }})); app.exit(3); }}, 35000);

function checkRemovedModule(name) {{
  try {{
    require(name);
    return {{ removed: false, errorCode: null, errorMessage: null }};
  }} catch (err) {{
    const code = err && err.code ? String(err.code) : '';
    const msg = err && err.message ? String(err.message) : String(err);
    const ok = code === 'ERR_UNKNOWN_BUILTIN_MODULE' || code === 'MODULE_NOT_FOUND' || /Cannot find module|No such built-in module|Unknown built-in module/i.test(msg);
    return {{ removed: ok, errorCode: code, errorMessage: msg }};
  }}
}}

async function testWindow(sandboxed) {{
  let readyToShow = false;
  let rendererCrashed = false;
  const consoleMsgs = [];
  const win = new BrowserWindow({{
    show: false, width: 800, height: 600, paintWhenInitiallyHidden: true,
    webPreferences: {{ sandbox: sandboxed, contextIsolation: true, nodeIntegration: false }},
  }});
  win.once('ready-to-show', () => {{ readyToShow = true; }});
  win.webContents.on('render-process-gone', () => {{ rendererCrashed = true; }});
  win.webContents.on('console-message', (e, _level, message) => {{ consoleMsgs.push(e && e.message ? e.message : message); }});
  await win.loadFile(path.join(__dirname, 'page.html'));

  const domChecks = await win.webContents.executeJavaScript(`(async () => {{
    console.log('wv3-v050-console-ok');
    const cssGridOk = CSS.supports('display', 'grid');
    const cssFlexOk = CSS.supports('display', 'flex');
    const cssContainerOk = CSS.supports('container-type', 'inline-size');
    const cssHasOk = CSS.supports('selector(:has(*))');
    let viewTransitionOk = false;
    if (typeof document.startViewTransition === 'function') {{
      const vt = document.startViewTransition(() => {{ document.body.dataset.vt = 'done'; }});
      await vt.finished;
      viewTransitionOk = document.body.dataset.vt === 'done';
    }}
    const webAnimationsOk = typeof Element.prototype.animate === 'function';
    const circBBox = document.getElementById('circ').getBBox();
    const svgBBoxOk = circBBox.width > 0 && circBBox.height > 0;
    const frac = document.getElementById('frac').getBoundingClientRect();
    const num = document.getElementById('num').getBoundingClientRect();
    const mathmlOk = frac.width > 0 && frac.height > num.height * 1.5;

    const c2d = document.getElementById('c2d').getContext('2d');
    c2d.fillStyle = '#00ff80';
    c2d.fillRect(0, 0, 16, 16);
    const px2d = c2d.getImageData(2, 2, 1, 1).data;
    const canvas2dOk = px2d[0] === 0 && px2d[1] === 255 && px2d[2] === 128 && px2d[3] === 255;

    const wasmBytes = new Uint8Array([
      0x00,0x61,0x73,0x6d, 0x01,0x00,0x00,0x00,
      0x01,0x07,0x01,0x60,0x02,0x7f,0x7f,0x01,0x7f,
      0x03,0x02,0x01,0x00,
      0x07,0x07,0x01,0x03,0x61,0x64,0x64,0x00,0x00,
      0x0a,0x09,0x01,0x07,0x00,0x20,0x00,0x20,0x01,0x6a,0x0b
    ]);
    const wasmMod = new WebAssembly.Module(wasmBytes);
    const wasmInst = new WebAssembly.Instance(wasmMod);
    const wasmOk = wasmInst.exports.add(19, 23) === 42;

    const gl1 = document.getElementById('cgl1').getContext('webgl');
    const webgl1Ok = gl1 !== null;
    const gl2 = document.getElementById('cgl2').getContext('webgl2');
    let webgl2Ok = false, webgl2PixelOk = false, webgl2Version = null, webgl2Renderer = null;
    if (gl2) {{
      webgl2Version = String(gl2.getParameter(gl2.VERSION));
      webgl2Renderer = String(gl2.getParameter(gl2.RENDERER));
      gl2.clearColor(1.0, 0.0, 0.5, 1.0);
      gl2.clear(gl2.COLOR_BUFFER_BIT);
      const pxgl = new Uint8Array(4);
      gl2.readPixels(1, 1, 1, 1, gl2.RGBA, gl2.UNSIGNED_BYTE, pxgl);
      webgl2PixelOk = pxgl[0] >= 250 && pxgl[1] <= 5 && Math.abs(pxgl[2] - 128) <= 5 && pxgl[3] === 255;
      webgl2Ok = webgl2Version.includes('WebGL 2.0') && webgl2PixelOk;
    }}

    const indexedDbOk = await new Promise((resolve) => {{
      try {{
        const req = indexedDB.open('wv3_v050_test', 1);
        req.onupgradeneeded = () => {{ req.result.createObjectStore('kv'); }};
        req.onerror = () => resolve(false);
        req.onsuccess = () => {{
          const db = req.result;
          const tx = db.transaction('kv', 'readwrite');
          tx.objectStore('kv').put('hello-v050', 'k1');
          tx.oncomplete = () => {{
            const tx2 = db.transaction('kv', 'readonly');
            const getReq = tx2.objectStore('kv').get('k1');
            getReq.onsuccess = () => {{ const ok = getReq.result === 'hello-v050'; db.close(); resolve(ok); }};
            getReq.onerror = () => {{ db.close(); resolve(false); }};
          }};
          tx.onerror = () => {{ db.close(); resolve(false); }};
        }};
      }} catch (_e) {{ resolve(false); }}
    }});

    localStorage.setItem('wv3_ls', 'ok');
    const localStorageOk = localStorage.getItem('wv3_ls') === 'ok';
    sessionStorage.setItem('wv3_ss', 'ok');
    const sessionStorageOk = sessionStorage.getItem('wv3_ss') === 'ok';
    const rendererFetchOk = typeof window.fetch === 'function';
    const webSocketOk = typeof WebSocket === 'function';
    const eventSourceOk = typeof EventSource === 'function';

    const workerOk = await new Promise((resolve) => {{
      try {{
        const blob = new Blob(['onmessage = (e) => postMessage("echo:" + e.data);'], {{ type: 'application/javascript' }});
        const url = URL.createObjectURL(blob);
        const w = new Worker(url);
        const t = setTimeout(() => {{ w.terminate(); URL.revokeObjectURL(url); resolve(false); }}, 4000);
        w.onmessage = (e) => {{ clearTimeout(t); const ok = e.data === 'echo:wv3-v050'; w.terminate(); URL.revokeObjectURL(url); resolve(ok); }};
        w.onerror = () => {{ clearTimeout(t); w.terminate(); URL.revokeObjectURL(url); resolve(false); }};
        w.postMessage('wv3-v050');
      }} catch (_e) {{ resolve(false); }}
    }});

    const segZhTw = [...new Intl.Segmenter('zh-TW', {{ granularity: 'word' }}).segment('測試繁體中文分詞能力')];
    const intlSegmenterZhTwOk = segZhTw.length >= 3;
    const intlCollatorZhCnOk = new Intl.Collator('zh-CN').compare('啊', '波') < 0;
    const gbkOk = new TextDecoder('gbk').decode(new Uint8Array([0xc4, 0xe3, 0xba, 0xc3])) === '你好';
    const big5Ok = new TextDecoder('big5').decode(new Uint8Array([0xa7, 0x41, 0xa6, 0x6e])) === '你好';

    let compressionStreamGzipOk = false;
    try {{
      const srcStr = 'WebView3-v0.5.0-CompressionStream-gzip-check-'.repeat(4);
      const cs = new Blob([srcStr]).stream().pipeThrough(new CompressionStream('gzip'));
      const ds = cs.pipeThrough(new DecompressionStream('gzip'));
      compressionStreamGzipOk = (await new Response(ds).text()) === srcStr;
    }} catch (_e) {{ compressionStreamGzipOk = false; }}

    const audio = new Audio('data:audio/ogg;base64,T2dnUwACAAAAAAAAAAA=');
    const video = document.createElement('video');
    const videoMp4Empty = video.canPlayType('video/mp4') === '';
    const videoVp9Empty = video.canPlayType('video/webm; codecs="vp9"') === '';
    const videoAv1Empty = video.canPlayType('video/mp4; codecs="av01.0.05M.08"') === '';
    const audioMp3Empty = audio.canPlayType('audio/mp3') === '';
    const audioOpusEmpty = audio.canPlayType('audio/ogg; codecs="opus"') === '';
    let audioPlayRejectedSafely = false;
    let audioPlayStatus = 'no_promise';
    try {{
      const p = audio.play();
      if (p && typeof p.then === 'function') {{
        audioPlayStatus = await Promise.race([
          p.then(() => 'resolved', (e) => 'rejected:' + (e && e.name ? e.name : 'error')),
          new Promise((res) => setTimeout(() => res('pending_no_crash_1500ms'), 1500)),
        ]);
        audioPlayRejectedSafely = audioPlayStatus.startsWith('rejected:NotSupportedError');
      }}
    }} catch (e) {{
      audioPlayStatus = 'sync_throw:' + (e && e.name ? e.name : 'error');
      audioPlayRejectedSafely = true;
    }}
    const mediaTagsStubOk = videoMp4Empty && videoVp9Empty && videoAv1Empty && audioMp3Empty && audioOpusEmpty && audioPlayRejectedSafely;

    const pwaCaptureOpfsRemoved = {{
      noServiceWorker: !('serviceWorker' in navigator),
      noCaches: !('caches' in window),
      noMediaSource: typeof MediaSource === 'undefined',
      noMediaStream: typeof MediaStream === 'undefined',
      noMediaDevices: !('mediaDevices' in navigator),
      noImageCapture: typeof ImageCapture === 'undefined',
      noGetScreenDetails: !('getScreenDetails' in window),
      noWebkitRequestFileSystem: !('webkitRequestFileSystem' in window),
      noShowOpenFilePicker: !('showOpenFilePicker' in window),
    }};
    const pwaCaptureOpfsRemovedOk = Object.values(pwaCaptureOpfsRemoved).every(Boolean);

    return {{
      preserved: {{
        cssGridOk, cssFlexOk, cssContainerOk, cssHasOk, viewTransitionOk, webAnimationsOk,
        svgBBoxOk, mathmlOk, canvas2dOk, wasmOk, webgl1Ok, webgl2Ok, webgl2PixelOk,
        indexedDbOk, localStorageOk, sessionStorageOk, rendererFetchOk, webSocketOk,
        eventSourceOk, workerOk, intlSegmenterZhTwOk, intlCollatorZhCnOk, gbkOk, big5Ok,
        compressionStreamGzipOk,
      }},
      removed: {{
        mediaTagsStubOk, videoMp4Empty, videoVp9Empty, videoAv1Empty, audioMp3Empty, audioOpusEmpty, audioPlayRejectedSafely,
        pwaCaptureOpfsRemovedOk, ...pwaCaptureOpfsRemoved,
      }},
      meta: {{
        svgBBoxWidth: circBBox.width, mathmlFracWidth: frac.width,
        mathmlFracHeight: frac.height, mathmlNumHeight: num.height,
        webgl2Version, webgl2Renderer, zhTwSegmentCount: segZhTw.length, audioPlayStatus,
      }},
    }};
  }})()`);

  await new Promise((r) => setTimeout(r, 80));
  await new Promise((ok) => {{ win.once('closed', ok); win.close(); }});
  return {{
    sandboxed, readyToShow, rendererAliveNoCrash: !rendererCrashed,
    consoleHookOk: consoleMsgs.includes('wv3-v050-console-ok'), ...domChecks,
  }};
}}

app.whenReady().then(async () => {{
  const procMem = await process.getProcessMemoryInfo();
  const gzipOut = zlib.gunzipSync(zlib.gzipSync(PRECODED_PAYLOAD));
  const brOut = zlib.brotliDecompressSync(PRECODED_BROTLI);
  const zstdOut = typeof zlib.zstdDecompressSync === 'function' ? zlib.zstdDecompressSync(PRECODED_ZSTD) : Buffer.alloc(0);

  const nodeCore = {{
    fsOk: typeof fs.readFileSync === 'function',
    originalFsOk: typeof origFs.readFileSync === 'function',
    httpsOk: typeof https.request === 'function',
    cryptoOk: crypto.createHash('sha256').update('wv3').digest('hex').length === 64,
    vmOk: vm.runInNewContext('21 * 2') === 42,
    readlineOk: typeof readline.createInterface === 'function',
    zlibGzipOk: gzipOut.equals(PRECODED_PAYLOAD),
    zlibBrotliDecompressOk: brOut.equals(PRECODED_PAYLOAD),
    zlibZstdDecompressOk: zstdOut.equals(PRECODED_PAYLOAD),
    brotliCompressRemovedOk: (() => {{
      try {{ zlib.brotliCompressSync(Buffer.from('x')); return false; }}
      catch (e) {{ return true; }}
    }})(),
  }};

  const http2Check = (() => {{
    let mod = null;
    let cjsImportOk = false;
    let esmImportOk = false;
    let nativeBindingAbsent = false;
    let connectDisabledOk = false;
    let createServerDisabledOk = false;
    let error = null;
    try {{
      mod = require('node:http2');
      cjsImportOk = Boolean(mod && mod.constants && typeof mod.connect === 'function' && typeof mod.createServer === 'function');
    }} catch (e) {{
      error = 'cjs:' + String(e && e.code || e);
    }}
    try {{
      process._linkedBinding('http2');
      nativeBindingAbsent = false;
    }} catch (_e) {{
      nativeBindingAbsent = true;
    }}
    try {{
      if (mod) mod.connect('https://example.com');
    }} catch (e) {{
      connectDisabledOk = Boolean(e && e.code === 'ERR_HTTP2_DISABLED');
    }}
    try {{
      if (mod) mod.createServer();
    }} catch (e) {{
      createServerDisabledOk = Boolean(e && e.code === 'ERR_HTTP2_DISABLED');
    }}
    return {{
      removed: cjsImportOk && nativeBindingAbsent && connectDisabledOk && createServerDisabledOk,
      cjsImportOk,
      esmImportOk: 'checked_below',
      nativeBindingAbsent,
      connectDisabledOk,
      createServerDisabledOk,
      error,
    }};
  }})();
  try {{
    const esmHttp2 = await import('node:http2');
    http2Check.esmImportOk = Boolean(esmHttp2 && esmHttp2.constants && typeof esmHttp2.connect === 'function');
    http2Check.removed = http2Check.removed && http2Check.esmImportOk;
  }} catch (e) {{
    http2Check.esmImportOk = false;
    http2Check.removed = false;
    http2Check.error = (http2Check.error ? http2Check.error + ';' : '') + 'esm:' + String(e && e.code || e);
  }}
  const replCheck = checkRemovedModule('repl');
  const undiciCheck = checkRemovedModule('internal/deps/undici/undici');
  const nodeRemoved = {{
    http2RemovedOk: http2Check.removed,
    replRemovedOk: replCheck.removed,
    undiciRemovedOk: undiciCheck.removed,
    mainHeadersShimOk: (() => {{
      try {{ return new globalThis.Headers({{ 'X-Wv3': '1' }}).get('x-wv3') === '1' && typeof globalThis.fetch === 'function'; }}
      catch (_e) {{ return false; }}
    }})(),
    details: {{ http2Check, replCheck, undiciCheck }},
  }};

  const unsandboxed = await testWindow(false);
  const sandboxed = await testWindow(true);
  fs.writeFileSync(outFile, JSON.stringify({{
    processMemoryInfoOk: Boolean(procMem && procMem.private > 0),
    nodeCore, nodeRemoved, unsandboxed, sandboxed,
  }}, null, 2));
  app.quit();
}}).catch((err) => {{
  fs.writeFileSync(outFile, JSON.stringify({{ error: String((err && err.stack) || err) }}));
  app.exit(1);
}});
"""
    (probe_app / "main.cjs").write_text(main_cjs, encoding="utf-8")

    sys.path.insert(0, str(REPO / "script/webview3/pagemap"))
    import run as runmod  # noqa: E402

    probe_stage = probe_dir / "stage"
    shutil.rmtree(probe_stage, ignore_errors=True)
    os.makedirs(probe_stage, exist_ok=True)
    probe_exe = runmod.stage(str(V8CUT_V38 / "rt"), str(probe_app), str(probe_stage))
    p_env = dict(os.environ, PROBE_OUT=str(probe_out))
    p_env.pop("ELECTRON_RUN_AS_NODE", None)
    probe_proc = sp.Popen(
        [probe_exe, "--no-sandbox", "--webview3-trim-idle=0"],
        env=p_env, stdout=sp.PIPE, stderr=sp.STDOUT, creationflags=CREATE_NO_WINDOW,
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
    results["phase2b_redline_probe"] = probe_res
    if "error" in probe_res:
        raise RuntimeError(f"Probe reported error: {probe_res['error']}")

    failures = []
    if probe_res.get("processMemoryInfoOk") is not True:
        failures.append("processMemoryInfoOk")
    for k, v in probe_res["nodeCore"].items():
        # all nodeCore fields including brotliCompressRemovedOk are asserted
        if v is not True:
            failures.append(f"nodeCore.{k}={v}")
    for k, v in probe_res["nodeRemoved"].items():
        if k == "details":
            continue
        if v is not True:
            failures.append(f"nodeRemoved.{k}={v}")
    for mode in ("unsandboxed", "sandboxed"):
        sub = probe_res[mode]
        for k in ("readyToShow", "rendererAliveNoCrash", "consoleHookOk"):
            if sub.get(k) is not True:
                failures.append(f"{mode}.{k}={sub.get(k)}")
        for k, v in sub["preserved"].items():
            if v is not True:
                failures.append(f"{mode}.preserved.{k}={v}")
        for k, v in sub["removed"].items():
            if v is not True:
                failures.append(f"{mode}.removed.{k}={v}")
    results["phase2b_redline_failures"] = failures
    if failures:
        log(f"  WARNING: Redline probe assertions failed (continuing to collect Phase 3/4 metrics): {failures}")
    else:
        log("  ALL v0.5.0 bidirectional redline assertions PASSED!")

    log("=== Phase 3: Measuring Blank Window USS (lean, 5s settle) ===")
    blank_dir = V8CUT_V38 / "blank-probe"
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
    blank_exe = runmod.stage(str(V8CUT_V38 / "rt"), str(blank_app), str(blank_stage))
    b_env = dict(os.environ, BLANK_OUT=str(blank_pids_file))
    b_env.pop("ELECTRON_RUN_AS_NODE", None)
    b_proc = sp.Popen(
        [blank_exe, "--no-sandbox", "--webview3-memory-preset=lean", "--webview3-trim-idle=0"],
        env=b_env, stdout=sp.PIPE, stderr=sp.STDOUT, creationflags=CREATE_NO_WINDOW,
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
                            "uss_kib": round(mi.uss / 1024, 1),
                            "uss_mib": round(mi.uss / (1024 * 1024), 2),
                            "private_kib": round(mi.private / 1024, 1),
                            "private_mib": round(mi.private / (1024 * 1024), 2),
                        }
                    except psutil.Error:
                        pass
                browser_uss_kib = sum(v["uss_kib"] for v in by_proc.values() if v["type"] == "Browser")
                tab_uss_kib = sum(v["uss_kib"] for v in by_proc.values() if v["type"] == "Tab")
                total_uss_kib = sum(v["uss_kib"] for v in by_proc.values())
                total_priv_kib = sum(v["private_kib"] for v in by_proc.values())
                blank_uss_sample = {
                    "processes": by_proc,
                    "browser_uss_kib": round(browser_uss_kib, 1),
                    "browser_uss_mib": round(browser_uss_kib / 1024, 2),
                    "tab_uss_kib": round(tab_uss_kib, 1),
                    "tab_uss_mib": round(tab_uss_kib / 1024, 2),
                    "total_uss_kib": round(total_uss_kib, 1),
                    "total_uss_mib": round(total_uss_kib / 1024, 2),
                    "total_private_kib": round(total_priv_kib, 1),
                    "total_private_mib": round(total_priv_kib / 1024, 2),
                }
            except Exception:
                pass
        if time.time() - bt0 > 25:
            kill_pid_tree(b_proc.pid)
            break
        time.sleep(0.25)
    shutil.rmtree(blank_stage, ignore_errors=True)
    log(f"  Blank Window USS Sample (lean, uncompressed, 5s settle): {json.dumps(blank_uss_sample)}")
    results["phase3_memory"]["blank_window_uss"] = blank_uss_sample

    masscode_dir = WV3 / "pack-work/f3"
    if args.skip_masscode or not masscode_dir.exists():
        reason = "--skip-masscode passed" if args.skip_masscode else f"{masscode_dir} not found"
        log(f"  Skipping massCode verification ({reason}).")
        results["phase3_memory"]["masscode"] = {"skipped": True, "reason": reason}
    else:
        str_best = V8CUT_V38 / "str-best"
        str_best.mkdir(parents=True, exist_ok=True)
        log("=== Phase 3B: Recording constant_strings & running 1-round massCode (pack-work/f3) verification ===")
        rec_env = dict(os.environ, WEBVIEW3_RECORD_CONSTANT_STRINGS=str(str_best), APP="pack-work/f3", NOTRACE="1")
        r_rec = sp.run(
            [sys.executable, str(WV3 / "v8cut/aftersoak.py"), "v8cut/v38_final/rt", "0", "45", "--js-flags=--no-idle-heap-reduction"],
            env=rec_env, capture_output=True, text=True, creationflags=CREATE_NO_WINDOW,
        )
        recorded_bins = []
        for bf in sorted(str_best.glob("*.bin")):
            shutil.copy2(bf, V8CUT_V38 / "rt-best" / bf.name)
            recorded_bins.append({"name": bf.name, "bytes": bf.stat().st_size})
            log(f"  Recorded {bf.name}: {bf.stat().st_size:,d} B")
        idl_env = dict(os.environ, APP="pack-work/f3", NOTRACE="1")
        r_idl = sp.run(
            [
                sys.executable, str(WV3 / "v8cut/aftersoak.py"), "v8cut/v38_final/rt-best", "0", "100",
                "--js-flags=--idle-cppheap-packing", "--webview3-pack-cold-memory",
            ],
            env=idl_env, capture_output=True, text=True, creationflags=CREATE_NO_WINDOW,
        )
        print(r_idl.stdout.strip(), flush=True)
        results["phase3_memory"]["masscode"] = {
            "skipped": False, "record_returncode": r_rec.returncode, "recorded_bins": recorded_bins,
            "idle_returncode": r_idl.returncode, "idle_stdout": r_idl.stdout.strip(), "idle_stderr": r_idl.stderr.strip(),
        }

    log("=== Phase 4: PE Section Delta (vs v0.4.0), Runtime Files & 4-Tier 7z (BCJ2+LZMA2:d=128m:fb=273 -mx=9) ===")
    pe_v050 = parse_pe_sections(RUNTIME_V38 / "electron.exe")
    pe_v040 = parse_pe_sections(RUNTIME_V37 / "electron.exe") if (RUNTIME_V37 / "electron.exe").exists() else None
    pe_delta = None
    if pe_v040 is not None:
        all_secs = sorted(set(pe_v050["sections"]) | set(pe_v040["sections"]))
        sec_deltas = {}
        for s in all_secs:
            r50 = pe_v050["sections"].get(s, {"raw_bytes": 0, "virt_bytes": 0})
            r40 = pe_v040["sections"].get(s, {"raw_bytes": 0, "virt_bytes": 0})
            sec_deltas[s] = {
                "v040_raw_bytes": r40["raw_bytes"], "v050_raw_bytes": r50["raw_bytes"],
                "delta_raw_bytes": r50["raw_bytes"] - r40["raw_bytes"],
                "v040_virt_bytes": r40["virt_bytes"], "v050_virt_bytes": r50["virt_bytes"],
                "delta_virt_bytes": r50["virt_bytes"] - r40["virt_bytes"],
            }
        pe_delta = {
            "total_size_v040_bytes": pe_v040["size_bytes"],
            "total_size_v050_bytes": pe_v050["size_bytes"],
            "total_size_delta_bytes": pe_v050["size_bytes"] - pe_v040["size_bytes"],
            "sections": sec_deltas,
        }

    print(
        f"\n  v0.5.0 electron.exe: {pe_v050['size_bytes']:,d} B ({pe_v050['size_bytes']/1048576:.2f} MiB / {pe_v050['size_bytes']/1000000:.2f} MB), SHA-256={pe_v050['sha256']}"
    )
    for sname, sinfo in pe_v050["sections"].items():
        delta_str = ""
        if pe_delta and sname in pe_delta["sections"]:
            d = pe_delta["sections"][sname]["delta_raw_bytes"]
            delta_str = f"  [delta vs v0.4.0: {d:+,d} B ({d/1048576:+.2f} MiB)]"
        print(f"    PE section {sname:8s}: raw={sinfo['raw_bytes']:11,d} B ({sinfo['raw_bytes']/1048576:6.2f} MiB), virt={sinfo['virt_bytes']:11,d} B ({sinfo['virt_bytes']/1048576:6.2f} MiB){delta_str}")

    if dist_zip_size is not None:
        print(f"  dist.zip (Deflate): {dist_zip_size:,d} B ({dist_zip_size/1048576:.2f} MiB / {dist_zip_size/1000000:.2f} MB)")

    runtime_files = []
    print("\n  Runtime directory files (Release-x64-v38/runtime):")
    for fpath in sorted(RUNTIME_V38.rglob("*")):
        if fpath.is_file():
            rel = str(fpath.relative_to(RUNTIME_V38)).replace("\\", "/")
            sz = fpath.stat().st_size
            runtime_files.append({"path": rel, "bytes": sz})
            print(f"    {rel:36s}: {sz:11,d} B ({sz/1048576:6.2f} MiB)")

    unpacked_total_with_roheap = sum(x["bytes"] for x in runtime_files)
    unpacked_total_dist = sum(x["bytes"] for x in runtime_files if Path(x["path"]).name not in {"v8_read_only_heap.bin", "default_app.asar"})

    sevenz = SRC / "third_party/lzma_sdk/bin/win64/7za.exe"
    archives = {}
    tmp_root = Path(tempfile.mkdtemp(prefix="wv3_v050_7z_"))
    try:
        def run7z(name, files):
            arc = tmp_root / f"{name}.7z"
            stage = tmp_root / name
            stage.mkdir(parents=True, exist_ok=True)
            raw_total = 0
            for fpath in files:
                rel = fpath.relative_to(RUNTIME_V38)
                dst = stage / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                try:
                    os.link(fpath, dst)
                except OSError:
                    shutil.copy2(fpath, dst)
                raw_total += fpath.stat().st_size
            zr = sp.run(
                [str(sevenz), "a", "-t7z", "-m0=BCJ2", "-m1=LZMA2:d=128m:fb=273", "-m2=LZMA2:d=24", "-m3=LZMA2:d=24", "-mb0:1", "-mb0s1:2", "-mb0s2:3", "-mx=9", "-mmt=12", str(arc), "."],
                cwd=stage, capture_output=True, creationflags=CREATE_NO_WINDOW,
            )
            if zr.returncode != 0:
                raise RuntimeError(f"7za.exe failed for {name}: {zr.stderr.decode('utf-8', 'replace')}")
            csz = arc.stat().st_size
            print(f"  [{name:34s}] Raw={raw_total:11,d} B ({raw_total/1048576:6.2f} MiB) -> 7z(BCJ2+LZMA2)={csz:10,d} B ({csz/1048576:5.2f} MiB / {csz/1000000:5.2f} MB)", flush=True)
            archives[name] = {
                "raw_bytes": raw_total, "compressed_7z_bytes": csz,
                "raw_mib": round(raw_total / 1048576, 4),
                "compressed_7z_mib": round(csz / 1048576, 4),
                "compressed_7z_mb": round(csz / 1000000, 4),
                "file_count": len(files),
            }

        print("\n=== REAL 7z (BCJ2 + LZMA2:d=128m:fb=273 -mx=9) COMPRESSED ARCHIVE BENCHMARKS (v0.5.0) ===", flush=True)
        all_files = [f for f in RUNTIME_V38.rglob("*") if f.is_file() and f.name != "default_app.asar"]
        dist_files = [f for f in all_files if f.name != "v8_read_only_heap.bin"]
        core_files = [f for f in dist_files if f.name not in {"icudtl.dat", "ffmpeg.dll"}]
        run7z("v0.5.0_full_runtime_dist", dist_files)
        run7z("v0.5.0_runtime_with_roheap", all_files)
        run7z("v0.5.0_core_exe_paks_only", core_files)
        run7z("v0.5.0_electron_exe_only", [RUNTIME_V38 / "electron.exe"])
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)

    results["phase4_archives_and_pe"] = {
        "pe_v050": pe_v050, "pe_v040": pe_v040, "pe_delta_vs_v040": pe_delta,
        "dist_zip_bytes": dist_zip_size,
        "unpacked_total_dist_bytes": unpacked_total_dist,
        "unpacked_total_with_roheap_bytes": unpacked_total_with_roheap,
        "runtime_files": runtime_files,
        "archives_7z": archives,
        "sevenz_params": "-t7z -m0=BCJ2 -m1=LZMA2:d=128m:fb=273 -m2=LZMA2:d=24 -m3=LZMA2:d=24 -mb0:1 -mb0s1:2 -mb0s2:3 -mx=9 -mmt=12",
    }

    pdbutil = SRC / "third_party/llvm-build/Release+Asserts/bin/llvm-pdbutil.exe"
    pdb = BUILD / "electron.exe.pdb"
    if args.skip_pdb or not pdbutil.exists() or not pdb.exists():
        results["phase4_pdb_attribution"] = {"skipped": True}
    else:
        proc = sp.Popen(
            [str(pdbutil), "dump", "-modules", "-section-contribs", str(pdb)],
            stdout=sp.PIPE, text=True, encoding="utf-8", errors="replace", creationflags=CREATE_NO_WINDOW,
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
            elif "mod =" in line:
                m = re.search(r"SC\[.*?\]\s+\|\s+mod = (\d+),\s+(\d+):\d+,\s+size = (\d+)", line)
                if m:
                    mid, sec_idx, sz = int(m.group(1)), int(m.group(2)), int(m.group(3))
                    mp = modules.get(mid, "?")
                    tot_sizes[mp] += sz
                    sec_by_comp[grp(mp)][SEC_NAMES.get(sec_idx, f"sec{sec_idx}")] += sz
        proc.wait()
        total_attr = sum(tot_sizes.values())
        comp = collections.Counter()
        for p, sz in tot_sizes.items():
            comp[grp(p)] += sz
        top25 = []
        print(f"\n=== PDB ATTRIBUTION (v0.5.0): {len(modules)} modules, {total_attr:,d} B ({total_attr/1048576:.2f} MiB) ===", flush=True)
        for c, sz in comp.most_common(25):
            sc = sec_by_comp[c]
            print(f"  {c:36s}: {sz/1048576:6.2f} MiB [.text={sc['.text']/1048576:5.2f}, .rdata={sc['.rdata']/1048576:5.2f}, .data={sc['.data']/1048576:4.2f}]")
            top25.append({"component": c, "total_bytes": sz, "text_bytes": sc[".text"], "rdata_bytes": sc[".rdata"], "data_bytes": sc[".data"], "pdata_bytes": sc[".pdata"]})
        results["phase4_pdb_attribution"] = {"skipped": False, "module_count": len(modules), "total_attributed_bytes": total_attr, "top_25": top25}

    results["passed"] = (len(results.get("phase2b_redline_failures", [])) == 0)
    results["elapsed_seconds"] = round(time.time() - t_start, 2)
    OUT_JSON.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    log(f"=== All WebView3 v0.5.0 evaluations completed (passed={results['passed']})! Results saved to {OUT_JSON} ===")


def main():
    parser = argparse.ArgumentParser(description="WebView3 v0.5.0 full acceptance & benchmark suite")
    parser.add_argument("--lock", action="store_true", help="Acquire script/webview3/lock.py measure internally")
    parser.add_argument("--restage", action="store_true", help="Force re-extracting Release-x64-v38/runtime from dist.zip")
    parser.add_argument("--skip-masscode", action="store_true", help="Skip massCode (pack-work/f3) idle-compression check")
    parser.add_argument("--skip-pdb", action="store_true", help="Skip llvm-pdbutil section attribution")
    args = parser.parse_args()

    if args.lock and os.environ.get("WV3_MEASURE_LOCK_HELD") != "1":
        child_args = [a for a in sys.argv[1:] if a != "--lock"]
        env = dict(os.environ, WV3_MEASURE_LOCK_HELD="1")
        rc = sp.call([sys.executable, str(LOCK_SCRIPT), "measure", "--", sys.executable, __file__, *child_args], env=env)
        sys.exit(rc)

    try:
        run_eval(args)
    except Exception as exc:
        try:
            OUT_JSON.write_text(json.dumps({"version": "v0.5.0", "passed": False, "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "error": str(exc)}, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
        raise


if __name__ == "__main__":
    main()

