#!/usr/bin/env python3
"""Cross-platform post-build unpack, strip (Linux), ICU slimming, inventory & smoke test."""
import argparse
import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

IS_WIN = os.name == "nt"
ARCH = "arm64" if platform.machine().lower() in ("arm64", "aarch64") else "x64"
REPO = Path(__file__).resolve().parents[2]
SRC = Path(r"D:/Github/electron/dist/cr161/src") if IS_WIN else REPO.parent
DEFAULT_OUT = SRC / "out/electron-minRelease"
DEFAULT_RUNTIME = REPO / (
    "dist/electron-min/Release-x64/runtime" if IS_WIN
    else f"dist/electron-min/Release-linux-{ARCH}/runtime"
)
SLIM_ICU = REPO / "script/min/slim-icudtl.py"
LLVM_STRIP = SRC / "third_party/llvm-build/Release+Asserts/bin/llvm-strip"
WEBGL_LIB = "min_webgl.dll" if IS_WIN else "libmin_webgl.so"
MAIN_EXE = "electron.exe" if IS_WIN else "electron"


def sha256(p: Path) -> str:
  h = hashlib.sha256()
  with p.open("rb") as f:
    for chunk in iter(lambda: f.read(1 << 20), b""):
      h.update(chunk)
  return h.hexdigest()


def strip_linux_runtime(runtime: Path):
  strip_bin = str(LLVM_STRIP) if LLVM_STRIP.exists() else shutil.which("strip")
  if not strip_bin:
    print("WARNING: llvm-strip/strip not found; skipping strip")
    return
  targets = [runtime / MAIN_EXE] + list(runtime.glob("*.so*"))
  for helper in ("chrome_crashpad_handler", "chrome-sandbox"):
    hp = runtime / helper
    if hp.exists():
      targets.append(hp)
  for t in targets:
    if t.is_file():
      t.chmod(t.stat().st_mode | 0o111)
      subprocess.run([strip_bin, "--strip-unneeded", str(t)], check=False)
      print(f"Stripped {t.name}")


def main():
  ap = argparse.ArgumentParser()
  ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
  ap.add_argument("--runtime", type=Path, default=DEFAULT_RUNTIME)
  ap.add_argument("--skip-smoke", action="store_true")
  args = ap.parse_args()

  out, runtime = args.out, args.runtime
  dist_zip = out / "dist.zip"
  assert dist_zip.exists(), f"Missing {dist_zip}"
  if runtime.exists():
    shutil.rmtree(runtime)
  runtime.mkdir(parents=True, exist_ok=True)
  with zipfile.ZipFile(dist_zip, "r") as zf:
    zf.extractall(runtime)

  wgl_out, wgl_rt = out / WEBGL_LIB, runtime / WEBGL_LIB
  if not wgl_rt.exists() and wgl_out.exists():
    shutil.copy2(wgl_out, wgl_rt)
    print(f"Copied {WEBGL_LIB} -> {wgl_rt}")

  # Remove default_app.asar and debug symbol files
  default_app = runtime / "resources/default_app.asar"
  if default_app.exists():
    default_app.unlink()
  res_dir = runtime / "resources"
  if res_dir.exists() and not any(res_dir.iterdir()):
    res_dir.rmdir()
  for sym in list(runtime.rglob("*.debug")) + list(runtime.rglob("*.dwo")) + list(runtime.rglob("*.pdb")):
    sym.unlink()

  if not IS_WIN:
    for unused in (
        "libvk_swiftshader.so",
        "vk_swiftshader_icd.json",
        "libvulkan.so.1",
        "chrome_crashpad_handler",
        "libEGL.so",
        "libGLESv2.so",
    ):
      up = runtime / unused
      if up.exists():
        up.unlink()
    strip_linux_runtime(runtime)

  icu = runtime / "icudtl.dat"
  if icu.exists():
    before = icu.stat().st_size
    subprocess.run([sys.executable, str(SLIM_ICU), str(icu), str(icu)], check=True)
    after = icu.stat().st_size
    print(f"icudtl.dat: {before:,} B -> {after:,} B (delta={after - before:+,} B)")

  print(f"\n=== {runtime} INVENTORY ===")
  total = 0
  for p in sorted(runtime.rglob("*")):
    if p.is_file():
      sz = p.stat().st_size
      total += sz
      print(f"  {p.relative_to(runtime).as_posix():45s} {sz:>12,} B")
  print(f"  {'TOTAL':45s} {total:>12,} B")

  for name in (MAIN_EXE, WEBGL_LIB):
    fp = runtime / name
    if fp.exists():
      print(f"\n{name}: {fp.stat().st_size:,} B | SHA-256: {sha256(fp)}")
    else:
      print(f"\n{name}: MISSING!")

  if args.skip_smoke:
    return
  exe = runtime / MAIN_EXE
  with tempfile.TemporaryDirectory() as td:
    app_js = Path(td) / "main.js"
    app_js.write_text(
        "const { app, BrowserWindow } = require('electron');\n"
        "app.whenReady().then(async () => {\n"
        "  console.log('SMOKE_OK:', process.version, process.platform, process.arch);\n"
        "  app.quit();\n"
        "}).catch(err => { console.error(err); process.exit(1); });\n",
        encoding="utf-8",
    )
    r = subprocess.run([str(exe), "--disable-gpu-sandbox", str(app_js)],
                       capture_output=True, text=True, timeout=25)
    print("smoke rc=", r.returncode, "stdout=", r.stdout.strip())


if __name__ == "__main__":
  main()
