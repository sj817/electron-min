"""Aggressive all-in-one v0.3.0 -> v0.4.0 PDB granular attribution & removable subsystem audit."""
import collections
import pathlib
import re
import subprocess as sp

REPO = pathlib.Path("D:/Github/electron")
SRC = REPO / "dist/cr161/src"
OUT = SRC / "out/WebView3Release"
PDB = OUT / "electron.exe.pdb"
PDBUTIL = SRC / "third_party/llvm-build/Release+Asserts/bin/llvm-pdbutil.exe"

proc = sp.Popen(
    [str(PDBUTIL), "dump", "-modules", "-section-contribs", str(PDB)],
    stdout=sp.PIPE,
    text=True,
    encoding="utf-8",
    errors="replace",
    creationflags=0x08000000,
)

modules = {}
mod_sec = collections.defaultdict(lambda: collections.Counter())
SEC = {1: ".text", 2: ".rdata", 3: ".data", 4: ".pdata"}
in_sc = False
for line in proc.stdout:
    if not in_sc:
        if "Section Contributions" in line:
            in_sc = True
            continue
        m = re.match(r"\s*Mod (\d+) \| `([^`]+)", line)
        if m:
            mp = m.group(2).replace("\\", "/")
            if "/obj/" in mp:
                mp = mp.split("/obj/", 1)[-1]
            elif "local_rustc_sysroot/" in mp:
                mp = "rust_std/" + mp.split("local_rustc_sysroot/", 1)[-1]
            modules[int(m.group(1))] = mp
    else:
        if "mod =" in line:
            m = re.search(r"SC\[.*?\]\s+\|\s+mod = (\d+),\s+(\d+):\d+,\s+size = (\d+)", line)
            if m:
                mid, sidx, sz = int(m.group(1)), int(m.group(2)), int(m.group(3))
                mp = modules.get(mid, "?")
                mod_sec[mp][SEC.get(sidx, "other")] += sz
                mod_sec[mp]["total"] += sz
proc.wait()

def dump_prefix(title, prefix, depth, top_n=60):
    agg = collections.defaultdict(lambda: collections.Counter())
    for mp, sc in mod_sec.items():
        if prefix and not mp.startswith(prefix):
            continue
        rel = mp[len(prefix):].lstrip("/") if prefix else mp
        key = "/".join(rel.split("/")[:depth])
        for k, v in sc.items():
            agg[key][k] += v
    tot = sum(v["total"] for v in agg.values())
    print(f"\n=== {title} (total={tot/1048576:.2f} MiB / {tot/1024:.1f} KiB) ===")
    for k, sc in sorted(agg.items(), key=lambda x: -x[1]["total"])[:top_n]:
        print(f"  {k:56s}: {sc['total']/1024:8.1f} KiB ({sc['total']/1048576:5.2f} MiB) [.text={sc['.text']/1024:7.1f}, .rdata={sc['.rdata']/1024:6.1f}]")

dump_prefix("1. BLINK TOP-LEVEL (third_party/blink)", "third_party/blink/", 3, 45)
dump_prefix("2. BLINK MODULES (third_party/blink/renderer/modules)", "third_party/blink/renderer/modules/", 1, 90)
dump_prefix("3. BLINK CORE SUBTARGETS (third_party/blink/renderer/core)", "third_party/blink/renderer/core/", 1, 45)
dump_prefix("4. CONTENT SUBTARGETS (content/)", "content/", 2, 45)
dump_prefix("5. COMPONENTS (components/)", "components/", 2, 55)
dump_prefix("6. SERVICES & DEVICE & CHROME", "", 2, 70)

# 7. Also dump top 60 single .obj files inbindings/modules/v8 & content/browser & blink/core
print("\n=== 7. TOP 50 LARGEST INDIVIDUAL MODULES IN v0.3.0 ===")
for mp, sc in sorted(mod_sec.items(), key=lambda x: -x[1]["total"])[:50]:
    print(f"  {mp:85s}: {sc['total']/1024:7.1f} KiB [.text={sc['.text']/1024:6.1f}, .rdata={sc['.rdata']/1024:6.1f}]")

# 8. Sum all mojom*.obj across the entire binary!
mojom_tot = sum(sc["total"] for mp, sc in mod_sec.items() if "mojom" in mp)
mojom_txt = sum(sc[".text"] for mp, sc in mod_sec.items() if "mojom" in mp)
print(f"\n=== 8. ALL MOJOM OBJECTS ACROSS BINARY: total={mojom_tot/1048576:.2f} MiB (.text={mojom_txt/1048576:.2f} MiB) ===")
