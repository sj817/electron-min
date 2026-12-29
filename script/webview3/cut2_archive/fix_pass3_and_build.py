import os, subprocess as sp, sys

src = "D:/Github/electron/dist/cr161/src"

def rep(rel, fn):
    p = os.path.join(src, rel)
    raw = open(p, "rb").read()
    nl = b"\r\n" if b"\r\n" in raw else b"\n"
    old_t = raw.decode("utf-8").replace("\r\n", "\n")
    new_t = fn(old_t)
    assert new_t != old_t, f"No change in {rel}"
    open(p + ".tmp_p3", "wb").write(new_t.encode("utf-8").replace(b"\n", nl))
    os.replace(p + ".tmp_p3", p)
    print("Fixed:", rel, flush=True)

rep(
    "base/trace_event/memory_dump_manager.cc",
    lambda t: t.replace(
        "BASE_FEATURE(kMemoryDumpsInThreadPool, base::FEATURE_ENABLED_BY_DEFAULT);\n\n",
        "",
        1,
    ),
)

env = dict(os.environ, PYTHONUTF8="1", DEPOT_TOOLS_UPDATE="0", DEPOT_TOOLS_WIN_TOOLCHAIN="0")
env["PATH"] = r"D:\Github\depot_tools;" + env.get("PATH", "")
siso = os.path.join(src, "third_party/siso/cipd/siso.exe")
lock = "D:/Github/electron/script/webview3/lock.py"

cmd = [
    sys.executable,
    lock,
    "build",
    "--",
    siso,
    "ninja",
    "-C",
    "out/WebView3Release",
    "-offline",
    "-local_jobs=12",
    "-k",
    "100",
    "electron",
    "electron:electron_dist_zip",
]
print("Running:", " ".join(cmd), flush=True)
r1 = sp.run(cmd, cwd=src, env=env)
sys.exit(r1.returncode)
