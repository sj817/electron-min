from pathlib import Path
import time

out = Path("D:/Github/electron/dist/cr161/src/out/WebView3Release")
for fn in ("siso_output", "siso_metrics.json", "gen/third_party/electron_node/node_javascript.cc",
           "gen/third_party/electron_node/node_snapshot.cc", "v8_context_snapshot.bin", "electron.exe", "dist.zip"):
    p = out / fn
    if p.exists():
        st = p.stat()
        print(f"{fn:52s}: {st.st_size:12,d} B  age={time.time()-st.st_mtime:6.0f}s")

text = (out / "siso_output").read_bytes().decode("utf-8", "replace")
blocks = text.split("FAILED: ")
print(f"\nTotal FAILED blocks in siso_output: {len(blocks) - 1}")
for idx, b in enumerate(blocks[1:], 1):
    lines = b.splitlines()
    hdr = lines[0] if lines else ""
    errs = [l for l in lines if "error:" in l.lower() or "fatal error" in l.lower() or "Error:" in l]
    print(f"  [{idx}] {hdr}")
    for e in errs[:6]:
        print(f"       {e}")
