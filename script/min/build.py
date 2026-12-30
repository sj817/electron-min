#!/usr/bin/env python3
"""Cross-platform electron-min 47.0.0-min.1 full build pipeline."""
import argparse
import os
import platform
import shutil
import subprocess as sp
import sys
import time
import zipfile
from pathlib import Path

IS_WIN = os.name == "nt"
ARCH = "arm64" if platform.machine().lower() in ("arm64", "aarch64") else "x64"
REPO = Path(__file__).resolve().parents[2]
SRC = Path(r"D:/Github/electron/dist/cr161/src") if IS_WIN else REPO.parent
OUT = SRC / "out/electron-minRelease"
LOCK = REPO / "script/min/lock.py"
GN_BIN = r"D:\Github\depot_tools\gn.bat" if IS_WIN else str(SRC / "buildtools/linux64/gn")
SISO_BIN = str(SRC / ("third_party/siso/cipd/siso.exe" if IS_WIN else "third_party/siso/cipd/siso"))
NINJA_BIN = str(SRC / ("third_party/ninja/ninja.exe" if IS_WIN else "third_party/ninja/ninja"))
USE_SISO = IS_WIN or (SRC / "build/config/siso/backend_config/backend.star").exists()


def ninja_cmd(out_dir: str, jobs: int, keep_going: int | None, targets: list[str]) -> list[str]:
  if USE_SISO:
    cmd = [SISO_BIN, "ninja", "-C", out_dir, "-offline", f"-local_jobs={jobs}"]
  else:
    cmd = [NINJA_BIN, "-C", out_dir, "-j", str(jobs)]
  if keep_going is not None:
    cmd.extend(["-k", str(keep_going)])
  cmd.extend(targets)
  return cmd
REGEN_SCRIPT = str(REPO / "script/min/regen-blink-idls.py")
RUNTIME_DIR = REPO / (
    "dist/electron-min/Release-x64/runtime" if IS_WIN
    else f"dist/electron-min/Release-linux-{ARCH}/runtime"
)
CREATE_NO_WINDOW = getattr(sp, "CREATE_NO_WINDOW", 0) if IS_WIN else 0
WEBGL_LIB = "min_webgl.dll" if IS_WIN else "libmin_webgl.so"
MAIN_EXE = "electron.exe" if IS_WIN else "electron"


def run_step(name: str, cmd: list[str], cwd: Path, env: dict, use_lock: bool = False):
  full_cmd = [sys.executable, str(LOCK), "build", "--"] + cmd if use_lock else cmd
  t0 = time.time()
  print(f"\n[{time.strftime('%H:%M:%S')}] === {name} ===", flush=True)
  print(f"CMD: {' '.join(full_cmd)}", flush=True)
  kwargs = {"cwd": str(cwd), "env": env}
  if IS_WIN:
    kwargs["creationflags"] = CREATE_NO_WINDOW
  r = sp.run(full_cmd, **kwargs)
  elapsed = time.time() - t0
  print(f"[{time.strftime('%H:%M:%S')}] {name} finished: exit_code={r.returncode} in {elapsed:.1f}s ({elapsed/60:.2f} min)", flush=True)
  return r.returncode, elapsed


def main():
  ap = argparse.ArgumentParser()
  ap.add_argument("--skip-idl", action="store_true")
  ap.add_argument("--from-step", choices=["A", "B", "C", "D", "E", "F"], default="A")
  ap.add_argument("--keep-going", type=int, default=50)
  ap.add_argument("--jobs", type=int, default=12)
  args = ap.parse_args()

  order = ["A", "B", "C", "D", "E", "F"]
  start_idx = order.index("E") if args.skip_idl else order.index(args.from_step)

  env = dict(os.environ, PYTHONUTF8="1", DEPOT_TOOLS_UPDATE="0")
  if IS_WIN:
    env["DEPOT_TOOLS_WIN_TOOLCHAIN"] = "0"
    env["PATH"] = r"D:\Github\depot_tools;" + str(SRC / "buildtools/win") + ";" + env.get("PATH", "")

  timings = {}
  if start_idx <= 0:
    rc, dt = run_step("Step A: gn gen (pre-IDL)", [GN_BIN, "gen", "out/electron-minRelease"], SRC, env, use_lock=True)
    timings["A"] = (rc, dt)
    if rc != 0:
      sys.exit(rc)
  if start_idx <= 1:
    rc, dt = run_step(
        "Step B: siso web_idl_database",
        ninja_cmd("out/electron-minRelease", args.jobs, None,
                  ["third_party/blink/renderer/bindings:web_idl_database"]),
        SRC, env, use_lock=True)
    timings["B"] = (rc, dt)
    if rc != 0:
      sys.exit(rc)
  if start_idx <= 2:
    rc, dt = run_step(
        "Step C: regen-blink-idls.py",
        [sys.executable, REGEN_SCRIPT, "--out", "out/electron-minRelease", "--verify-core"],
        SRC, env, use_lock=False)
    timings["C"] = (rc, dt)
    if rc != 0:
      sys.exit(rc)
  if start_idx <= 3:
    rc, dt = run_step("Step D: gn gen (post-IDL)", [GN_BIN, "gen", "out/electron-minRelease"], SRC, env, use_lock=True)
    timings["D"] = (rc, dt)
    if rc != 0:
      sys.exit(rc)
  if start_idx <= 4:
    rc, dt = run_step(
        "Step E: siso min_webgl + electron_dist_zip",
        ninja_cmd("out/electron-minRelease", args.jobs, args.keep_going,
                  ["gpu/min_webgl:min_webgl", "electron:electron_dist_zip"]),
        SRC, env, use_lock=True)
    timings["E"] = (rc, dt)
    if rc != 0:
      sys.exit(rc)
  if start_idx <= 5:
    t0 = time.time()
    print(f"\n[{time.strftime('%H:%M:%S')}] === Step F: extract dist.zip -> {RUNTIME_DIR} ===", flush=True)
    dist_zip = OUT / "dist.zip"
    if not dist_zip.exists():
      print(f"ERROR: Missing {dist_zip}", flush=True)
      sys.exit(2)
    if RUNTIME_DIR.exists():
      shutil.rmtree(RUNTIME_DIR)
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dist_zip, "r") as zf:
      zf.extractall(RUNTIME_DIR)
    wgl_out, wgl_rt = OUT / WEBGL_LIB, RUNTIME_DIR / WEBGL_LIB
    if not wgl_rt.exists() and wgl_out.exists():
      shutil.copy2(wgl_out, wgl_rt)
      print(f"Copied {WEBGL_LIB} -> {wgl_rt}", flush=True)
    default_app = RUNTIME_DIR / "resources/default_app.asar"
    if default_app.exists():
      default_app.unlink()
    res_dir = RUNTIME_DIR / "resources"
    if res_dir.exists() and not any(res_dir.iterdir()):
      res_dir.rmdir()
    exe_rt = RUNTIME_DIR / MAIN_EXE
    if not IS_WIN and exe_rt.exists():
      exe_rt.chmod(exe_rt.stat().st_mode | 0o111)
    dt = time.time() - t0
    timings["F"] = (0, dt)
    print(f"[{time.strftime('%H:%M:%S')}] Step F finished: exit_code=0 in {dt:.1f}s", flush=True)

  print("\n=== SUMMARY ===", flush=True)
  for k, (rc, dt) in timings.items():
    print(f"  Step {k}: exit_code={rc}, elapsed={dt:.1f}s", flush=True)


if __name__ == "__main__":
  main()
