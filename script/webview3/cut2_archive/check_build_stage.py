"""Read-only 0.1s build stage check for out/WebView3Release."""
from pathlib import Path
import psutil, time

out = Path("D:/Github/electron/dist/cr161/src/out/WebView3Release")
so = out / "siso_output"
if so.exists():
    raw = so.read_bytes()[-2048:]
    print("siso_output_tail:", raw.decode("utf-8", "replace").strip()[-600:])
procs = []
for p in psutil.process_iter(["pid", "name", "cpu_times"]):
    n = (p.info["name"] or "").lower()
    if any(k in n for k in ("siso", "clang", "lld", "rustc", "mksnapshot", "node_mksnapshot", "electron_natives")):
        procs.append(f"{p.info['name']}({p.info['pid']})")
print(f"active_build_procs({len(procs)}):", procs[:20])
for fn in ("electron.exe", "dist.zip", "v8_context_snapshot.bin", "icudtl.dat"):
    fp = out / fn
    if fp.exists():
        st = fp.stat()
        age = time.time() - st.st_mtime
        print(f"artifact {fn:26s}: {st.st_size:12,d} B, mtime_age={age:.0f}s")
