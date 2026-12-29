"""Incremental gn gen + siso ninja finish & ThinLTO link for WebView3 v0.2.0 under lock.py build (-offline -local_jobs=12)."""
import os
import subprocess as sp
import sys
import time
from pathlib import Path

REPO = Path("D:/Github/electron")
SRC = REPO / "dist/cr161/src"
LOCK = REPO / "script/webview3/lock.py"
CREATE_NO_WINDOW = getattr(sp, "CREATE_NO_WINDOW", 0x08000000)

env = dict(os.environ, PYTHONUTF8="1", DEPOT_TOOLS_UPDATE="0", DEPOT_TOOLS_WIN_TOOLCHAIN="0")
env["PATH"] = r"D:\Github\depot_tools;" + str(SRC / "buildtools/win") + ";" + env.get("PATH", "")

t0 = time.time()
print(f"[{time.strftime('%H:%M:%S')}] Step 1/2: Running gn gen out/WebView3Release ...", flush=True)
r_gn = sp.run(
    [sys.executable, str(LOCK), "build", "--", str(SRC / "buildtools/win/gn.exe"), "gen", "out/WebView3Release"],
    cwd=str(SRC),
    env=env,
    creationflags=CREATE_NO_WINDOW,
)
if r_gn.returncode != 0:
    sys.exit(r_gn.returncode)

print(f"[{time.strftime('%H:%M:%S')}] Step 2/2: Running siso ninja (-offline -local_jobs=12) electron electron:electron_dist_zip ...", flush=True)
r_ninja = sp.run(
    [
        sys.executable,
        str(LOCK),
        "build",
        "--",
        str(SRC / "third_party/siso/cipd/siso.exe"),
        "ninja",
        "-C",
        "out/WebView3Release",
        "-offline",
        "-local_jobs=12",
        "-k",
        "100",
        "electron",
        "electron:electron_dist_zip",
    ],
    cwd=str(SRC),
    env=env,
    creationflags=CREATE_NO_WINDOW,
)
elapsed = time.time() - t0
print(f"[{time.strftime('%H:%M:%S')}] Build finished with exit_code={r_ninja.returncode} in {elapsed:.1f}s ({elapsed/60:.1f} min).", flush=True)
sys.exit(r_ninja.returncode)
