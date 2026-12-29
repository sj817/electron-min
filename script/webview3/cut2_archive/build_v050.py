#!/usr/bin/env python3
"""WebView3 v0.5.0 full pipeline under script/webview3/lock.py build:
Step A: gn gen out/WebView3Release
Step B: siso ninja ... third_party/blink/renderer/bindings:web_idl_database
Step C: regen_v050_blink_idls.py --out out/WebView3Release --verify-core
Step D: gn gen out/WebView3Release
Step E: siso ninja ... electron:electron_dist_zip
Step F: extract out/WebView3Release/dist.zip -> Release-x64-v38/runtime
"""
import argparse
import os
import shutil
import subprocess as sp
import sys
import time
import zipfile
from pathlib import Path

REPO = Path(r"D:/Github/electron")
SRC = REPO / "dist/cr161/src"
OUT = SRC / "out/WebView3Release"
LOCK = REPO / "script/webview3/lock.py"
GN_BAT = r"D:\Github\depot_tools\gn.bat"
SISO_EXE = str(SRC / "third_party/siso/cipd/siso.exe")
REGEN_SCRIPT = str(REPO / "dist/webview3/cut2/regen_v050_blink_idls.py")
RUNTIME_DIR = REPO / "dist/webview3/Release-x64-v38/runtime"
CREATE_NO_WINDOW = getattr(sp, "CREATE_NO_WINDOW", 0x08000000)

def run_step(name: str, cmd: list[str], cwd: Path, env: dict, use_lock: bool = False):
    full_cmd = [sys.executable, str(LOCK), "build", "--"] + cmd if use_lock else cmd
    t0 = time.time()
    print(f"\n[{time.strftime('%H:%M:%S')}] === {name} ===", flush=True)
    print(f"CMD: {' '.join(full_cmd)}", flush=True)
    r = sp.run(full_cmd, cwd=str(cwd), env=env, creationflags=CREATE_NO_WINDOW)
    elapsed = time.time() - t0
    print(f"[{time.strftime('%H:%M:%S')}] {name} finished: exit_code={r.returncode} in {elapsed:.1f}s ({elapsed/60:.2f} min)", flush=True)
    return r.returncode, elapsed

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-idl", action="store_true", help="Skip Steps A-D and run only Step E & F")
    ap.add_argument("--from-step", choices=["A", "B", "C", "D", "E", "F"], default="A")
    ap.add_argument("--keep-going", type=int, default=50)
    args = ap.parse_args()

    order = ["A", "B", "C", "D", "E", "F"]
    start_idx = order.index("E") if args.skip_idl else order.index(args.from_step)

    env = dict(os.environ, PYTHONUTF8="1", DEPOT_TOOLS_UPDATE="0", DEPOT_TOOLS_WIN_TOOLCHAIN="0")
    env["PATH"] = r"D:\Github\depot_tools;" + str(SRC / "buildtools/win") + ";" + env.get("PATH", "")

    timings = {}

    if start_idx <= 0:
        rc, dt = run_step("Step A: gn gen (pre-IDL)", [GN_BAT, "gen", "out/WebView3Release"], SRC, env, use_lock=True)
        timings["A"] = (rc, dt)
        if rc != 0:
            sys.exit(rc)

    if start_idx <= 1:
        rc, dt = run_step(
            "Step B: siso web_idl_database",
            [SISO_EXE, "ninja", "-C", "out/WebView3Release", "-offline", "-local_jobs=12",
             "third_party/blink/renderer/bindings:web_idl_database"],
            SRC, env, use_lock=True
        )
        timings["B"] = (rc, dt)
        if rc != 0:
            sys.exit(rc)

    if start_idx <= 2:
        rc, dt = run_step(
            "Step C: regen_v050_blink_idls.py",
            [sys.executable, REGEN_SCRIPT, "--out", "out/WebView3Release", "--verify-core"],
            SRC, env, use_lock=False
        )
        timings["C"] = (rc, dt)
        if rc != 0:
            sys.exit(rc)

    if start_idx <= 3:
        rc, dt = run_step("Step D: gn gen (post-IDL)", [GN_BAT, "gen", "out/WebView3Release"], SRC, env, use_lock=True)
        timings["D"] = (rc, dt)
        if rc != 0:
            sys.exit(rc)

    if start_idx <= 4:
        rc, dt = run_step(
            "Step E: siso electron:electron_dist_zip",
            [SISO_EXE, "ninja", "-C", "out/WebView3Release", "-offline", "-local_jobs=12",
             "-k", str(args.keep_going), "electron:electron_dist_zip"],
            SRC, env, use_lock=True
        )
        timings["E"] = (rc, dt)
        if rc != 0:
            sys.exit(rc)

    if start_idx <= 5:
        t0 = time.time()
        print(f"\n[{time.strftime('%H:%M:%S')}] === Step F: extract dist.zip -> Release-x64-v38/runtime ===", flush=True)
        dist_zip = OUT / "dist.zip"
        if not dist_zip.exists():
            print(f"ERROR: Missing {dist_zip}", flush=True)
            sys.exit(2)
        if RUNTIME_DIR.exists():
            shutil.rmtree(RUNTIME_DIR)
        RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(dist_zip, "r") as zf:
            zf.extractall(RUNTIME_DIR)
        ro_heap = OUT / "v8_read_only_heap.bin"
        print(f"dist.zip: {dist_zip.stat().st_size:,} bytes", flush=True)
        print(f"v8_read_only_heap.bin exists: {ro_heap.exists()}" + (f" ({ro_heap.stat().st_size:,} bytes)" if ro_heap.exists() else ""), flush=True)
        print(f"ffmpeg.dll in runtime: {(RUNTIME_DIR / 'ffmpeg.dll').exists()}", flush=True)
        print(f"electron.exe in runtime: {(RUNTIME_DIR / 'electron.exe').exists()}", flush=True)
        dt = time.time() - t0
        timings["F"] = (0, dt)
        print(f"[{time.strftime('%H:%M:%S')}] Step F finished: exit_code=0 in {dt:.1f}s", flush=True)

    print("\n=== SUMMARY ===", flush=True)
    for k, (rc, dt) in timings.items():
        print(f"  Step {k}: exit_code={rc}, elapsed={dt:.1f}s", flush=True)

if __name__ == "__main__":
    main()
