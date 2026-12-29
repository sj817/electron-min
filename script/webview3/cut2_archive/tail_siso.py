from pathlib import Path
p = Path("D:/Github/electron/dist/cr161/src/out/WebView3Release/siso_output")
with open(p, "rb") as f:
    f.seek(max(0, f.seek(0, 2) - 8500))
    print(f.read().decode("utf-8", "replace"))
