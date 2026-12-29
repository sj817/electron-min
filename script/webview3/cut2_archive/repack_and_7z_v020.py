"""Verify 5 dual-synced Electron files, rebuild dist.zip in 5s, restage clean Release-x64-v35/runtime, run check-release.py, and measure final 7z (BCJ2+LZMA2 -mx=9) archive sizes."""
import hashlib, os, shutil, subprocess as sp, sys, tempfile, zipfile
from pathlib import Path

REPO = Path("D:/Github/electron")
SRC = REPO / "dist/cr161/src"
OUT = SRC / "out/WebView3Release"
RT35 = REPO / "dist/webview3/Release-x64-v35/runtime"
CNW = 0x08000000

# 1. Dual-tree SHA-256 check
ELECTRON_SYNC_FILES = [
    "build/args/webview3-release.gn",
    "build/zip.py",
    "BUILD.gn",
    "script/webview3/release.ps1",
    "shell/browser/ui/inspectable_web_contents.cc",
]
for rel in ELECTRON_SYNC_FILES:
    h1 = hashlib.sha256((REPO / rel).read_bytes()).hexdigest()
    h2 = hashlib.sha256((SRC / "electron" / rel).read_bytes()).hexdigest()
    assert h1 == h2, f"Dual-tree mismatch on {rel}: {h1} != {h2}"
    print(f"[SYNC OK] {rel:46s} {h1[:16]}")

# 2. Rebuild dist.zip
r_zip = sp.run(
    [
        sys.executable, str(REPO / "script/webview3/lock.py"), "build", "--",
        str(SRC / "third_party/siso/cipd/siso.exe"), "ninja", "-C", str(OUT),
        "-offline", "-local_jobs=12", "electron:electron_dist_zip",
    ],
    capture_output=True, text=True, creationflags=CNW,
)
assert r_zip.returncode == 0, r_zip.stdout + r_zip.stderr

# 3. Restage Release-x64-v35/runtime preserving v8_read_only_heap.bin
ro_bytes = (RT35 / "v8_read_only_heap.bin").read_bytes()
shutil.rmtree(RT35)
(RT35 / "resources").mkdir(parents=True, exist_ok=True)
with zipfile.ZipFile(OUT / "dist.zip", "r") as zf:
    for entry in zf.infolist():
        name = entry.filename.replace("\\", "/")
        if not name or name.endswith("/") or name == "resources/default_app.asar":
            continue
        target = RT35 / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(zf.read(entry))
(RT35 / "v8_read_only_heap.bin").write_bytes(ro_bytes)

chk = sp.run(
    [str(SRC / "third_party/cpython3/host/bin/python3.exe"), str(REPO / "script/webview3/check-release.py"), str(OUT), str(RT35)],
    capture_output=True, text=True, creationflags=CNW,
)
assert chk.returncode == 0, chk.stderr
print(f"[CHECK-RELEASE OK] {chk.stdout.strip()}")

zip_sz = (OUT / "dist.zip").stat().st_size
print(f"\ndist.zip (Deflate): {zip_sz:,d} B ({zip_sz/1048576:.2f} MiB / {zip_sz/1000000:.2f} MB)")
print("Runtime directory files (Release-x64-v35/runtime):")
for f in sorted(RT35.rglob("*")):
    if f.is_file():
        sz = f.stat().st_size
        print(f"  {str(f.relative_to(RT35)):34s}: {sz:11,d} B ({sz/1048576:6.2f} MiB)")

# 4. 7z (BCJ2 + LZMA2:d=128m:fb=273 -mx=9) archive measurements
sevenz = SRC / "third_party/lzma_sdk/bin/win64/7za.exe"
tmp_root = Path(tempfile.mkdtemp(prefix="wv3_v020_clean7z_"))
try:
    def run7z(name, files):
        arc = tmp_root / f"{name}.7z"
        stage = tmp_root / name
        stage.mkdir(parents=True, exist_ok=True)
        raw_total = 0
        for f in files:
            rel = f.relative_to(RT35)
            dst = stage / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            try: os.link(f, dst)
            except OSError: shutil.copy2(f, dst)
            raw_total += f.stat().st_size
        sp.run(
            [str(sevenz), "a", "-t7z", "-m0=BCJ2", "-m1=LZMA2:d=128m:fb=273", "-m2=LZMA2:d=24", "-m3=LZMA2:d=24", "-mb0:1", "-mb0s1:2", "-mb0s2:3", "-mx=9", "-mmt=12", str(arc), "."],
            cwd=stage, capture_output=True, creationflags=CNW,
        )
        csz = arc.stat().st_size
        print(f"  [{name:32s}] Raw={raw_total:11,d} B ({raw_total/1048576:6.2f} MiB) -> 7z(BCJ2+LZMA2)={csz:10,d} B ({csz/1048576:5.2f} MiB / {csz/1000000:5.2f} MB)", flush=True)

    print("\n=== CLEAN 7z (BCJ2 + LZMA2 -mx=9) ARCHIVE BENCHMARKS (v0.2.0 Win10/11) ===")
    dist_files = [f for f in RT35.rglob("*") if f.is_file() and f.name != "v8_read_only_heap.bin"]
    run7z("v0.2.0_full_runtime_dist", dist_files)
    run7z("v0.2.0_runtime_with_roheap", [f for f in RT35.rglob("*") if f.is_file()])
    run7z("v0.2.0_core_exe_paks_only", [f for f in dist_files if f.name not in {"icudtl.dat", "ffmpeg.dll"}])
    run7z("v0.2.0_electron_exe_only", [RT35 / "electron.exe"])
finally:
    shutil.rmtree(tmp_root, ignore_errors=True)
