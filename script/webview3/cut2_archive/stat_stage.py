from pathlib import Path
import time
out = Path("D:/Github/electron/dist/cr161/src/out/WebView3Release")
for fn in ("siso_output", "siso_metrics.json", "gen/third_party/electron_node/node_javascript.cc",
           "gen/third_party/electron_node/node_snapshot.cc", "v8_context_snapshot.bin", "electron.exe", "dist.zip"):
    p = out / fn
    if p.exists():
        st = p.stat()
        print(f"{fn:52s}: {st.st_size:12,d} B  age={time.time()-st.st_mtime:6.0f}s")
with open(out / "siso_metrics.json", "rb") as f:
    f.seek(max(0, f.seek(0, 2) - 512))
    print("metrics_tail:", f.read().decode("utf-8", "replace").splitlines()[-3:])
