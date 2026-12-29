from pathlib import Path
out = Path("D:/Github/electron/dist/cr161/src/out/WebView3Release")
text = (out / "siso_output").read_bytes().decode("utf-8", "replace")
b = text.split("FAILED: ")[-1]
print(b)
