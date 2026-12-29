"""Incremental siso ninja build & ThinLTO link for WebView3 v0.4.0 under lock.py build (-offline -local_jobs=12)."""
import os
import re
import subprocess as sp
import sys
import time
from pathlib import Path

REPO = Path("D:/Github/electron")
SRC = REPO / "dist/cr161/src"
OUT = SRC / "out/WebView3Release"
LOCK = REPO / "script/webview3/lock.py"
CREATE_NO_WINDOW = getattr(sp, "CREATE_NO_WINDOW", 0x08000000)

ea = (OUT / "obj/electron/electron_app.ninja").read_text(errors="ignore")
cb = (OUT / "obj/content/browser/browser.ninja").read_text(errors="ignore")
tokens = re.findall(r"obj/[^\s]+\.(?:obj|lib|rlib)", ea)
print(f"Preflight electron_app.ninja link inputs: {len(tokens)} (down from 11,220 in v0.3.0!)", flush=True)
print(f"  content/browser has /clang:-Oz + -fno-profile-use : {('/clang$:-Oz' in cb or '/clang:-Oz' in cb) and '-fno-profile-use' in cb}", flush=True)

env = dict(os.environ, PYTHONUTF8="1", DEPOT_TOOLS_UPDATE="0", DEPOT_TOOLS_WIN_TOOLCHAIN="0")
env["PATH"] = r"D:\Github\depot_tools;" + str(SRC / "buildtools/win") + ";" + env.get("PATH", "")

t0 = time.time()
print(f"[{time.strftime('%H:%M:%S')}] Running siso ninja (-offline -local_jobs=12) electron electron:electron_dist_zip ...", flush=True)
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
        "50",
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
