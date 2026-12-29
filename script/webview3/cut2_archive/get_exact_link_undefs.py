"""Extract exact lld-link command from siso_output and run with /errorlimit:0 to get 100% of undefined graphite symbols."""
import re
import subprocess as sp
from pathlib import Path

SRC = Path("D:/Github/electron/dist/cr161/src")
OUT = SRC / "out/WebView3Release"
text = (OUT / "siso_output").read_bytes().decode("utf-8", "replace")
b = text.split("FAILED: ")[-1]
lines = b.splitlines()
cmd_line = next(l for l in lines if "lld-link.exe" in l)
print("CMD:", cmd_line[:240])
r = sp.run(cmd_line + " /errorlimit:0", cwd=str(OUT), shell=True, capture_output=True, text=True, errors="replace")
undefs = []
for line in (r.stdout + "\n" + r.stderr).splitlines():
    if "undefined symbol:" in line:
        sym = line.split("undefined symbol:", 1)[1].strip()
        if sym not in undefs:
            undefs.append(sym)
print(f"\nTotal unique undefined symbols ({len(undefs)}):")
for u in undefs:
    print(" ", u)
