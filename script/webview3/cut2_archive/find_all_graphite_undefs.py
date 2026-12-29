"""Pure-Python LLVM bitcode/COFF symbol table extractor + llvm-undname for skgpu::graphite symbols."""
import re
import subprocess as sp
from pathlib import Path

SRC = Path("D:/Github/electron/dist/cr161/src")
OUT = SRC / "out/WebView3Release"
UND = SRC / "third_party/llvm-build/Release+Asserts/bin/llvm-undname.exe"

PAT = re.compile(rb"\?[A-Za-z0-9_@$?]*graphite@skgpu[A-Za-z0-9_@$?]*")

graphite_objs = list((OUT / "obj/skia").rglob("*graphite*/*.obj"))
skia_syms = set()
for p in graphite_objs:
    skia_syms.update(m.decode("ascii") for m in PAT.findall(p.read_bytes()))

caller_dirs = [
    OUT / "obj/gpu",
    OUT / "obj/cc",
    OUT / "obj/components/viz",
    OUT / "obj/ui",
    OUT / "obj/third_party/blink/renderer/platform",
    OUT / "obj/content",
    OUT / "obj/electron",
]
caller_syms = {}
for d in caller_dirs:
    if not d.exists():
        continue
    for p in d.rglob("*.obj"):
        if "graphite" in str(p).lower() and "skia" in str(p).lower():
            continue
        hits = PAT.findall(p.read_bytes())
        if hits:
            rel = str(p.relative_to(OUT / "obj")).replace("\\", "/")
            for h in hits:
                s = h.decode("ascii")
                caller_syms.setdefault(s, []).append(rel)

needed = sorted(s for s in caller_syms if s in skia_syms)
other = sorted(s for s in caller_syms if s not in skia_syms)

print(f"Found {len(skia_syms)} symbols in old skia_graphite_*.obj; {len(needed)} referenced by non-skia objs (+ {len(other)} non-skia graphite wrappers):")
if needed:
    r = sp.run([str(UND)], input="\n".join(needed), capture_output=True, text=True, errors="replace")
    for sym, dem in zip(needed, r.stdout.splitlines()):
        print(f"  NEEDED: {dem}")
        print(f"          mangled={sym}  refs={caller_syms[sym][:3]}")
