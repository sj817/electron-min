from pathlib import Path
out = Path("D:/Github/electron/dist/cr161/src/out/WebView3Release")
text = (out / "siso_output").read_bytes().decode("utf-8", "replace")
blocks = text.split("FAILED: ")
print("=== BLOCK 1 ===")
print(blocks[1][:3000])
print("=== BLOCK 2 ===")
print(blocks[2][:3000])
