"""Single-pass X-ray audit of v0.4.0 (37.19 MiB 7z -> <= 35.00 MiB target, need -2.20 MiB 7z):
1. electron_node 4.14 MiB .rdata & .text per-module breakdown
2. icudtl.dat (5.53 MiB) internal DataHeader toc breakdown + standalone 7z size
3. ffmpeg.dll (2.02 MiB) PDB / config breakdown + standalone 7z size
4. electron_app.ninja ldflags (/OPT:ICF, /OPT:NOLLDTAILMERGE, machine-outliner, etc.)
5. Top 50 3-level sub-components in electron.exe.pdb (.text + .rdata) and remaining /O2 cold targets!
"""
import collections
import re
import struct
import subprocess as sp
import tempfile
from pathlib import Path

REPO = Path("D:/Github/electron")
SRC = REPO / "dist/cr161/src"
OUT = SRC / "out/WebView3Release"
CREATE_NO_WINDOW = getattr(sp, "CREATE_NO_WINDOW", 0x08000000)

# 1. Standalone 7z sizes of icudtl.dat & ffmpeg.dll & v8_context_snapshot.bin
sevenz = SRC / "third_party/lzma_sdk/bin/win64/7za.exe"
print("=== 1. NON-EXE RUNTIME FILE STANDALONE 7z SIZES ===")
with tempfile.TemporaryDirectory() as td:
    td_p = Path(td)
    for fn in ["icudtl.dat", "ffmpeg.dll", "v8_context_snapshot.bin", "resources.pak", "chrome_100_percent.pak", "chrome_200_percent.pak"]:
        fp = OUT / fn
        arc = td_p / (fn + ".7z")
        sp.run([str(sevenz), "a", "-t7z", "-m0=BCJ2", "-m1=LZMA2:d=128m:fb=273", "-m2=LZMA2:d=24", "-m3=LZMA2:d=24",
                "-mb0:1", "-mb0s1:2", "-mb0s2:3", "-mx=9", str(arc), str(fp)],
               capture_output=True, creationflags=CREATE_NO_WINDOW)
        rsz = fp.stat().st_size
        csz = arc.stat().st_size
        print(f"  {fn:26s}: raw={rsz:10,d} B ({rsz/1048576:5.2f} MiB) -> 7z={csz:9,d} B ({csz/1048576:5.2f} MiB)")

# 2. icudtl.dat internal TOC parser (ICU UDataInfo + ToC!)
print("\n=== 2. icudtl.dat INTERNAL TOC BREAKDOWN ===")
icu_bytes = (OUT / "icudtl.dat").read_bytes()
hdr_size, m1, m2 = struct.unpack_from("<HBB", icu_bytes, 0)
# Find ToC count right after aligned header: in ICU common data format (CmnData),
# offset hdr_size has uint32_t count, followed by count * (uint32 nameOff, uint32 dataOff)
toc_off = hdr_size
toc_count = struct.unpack_from("<I", icu_bytes, toc_off)[0]
entries = []
for i in range(toc_count):
    noff, doff = struct.unpack_from("<II", icu_bytes, toc_off + 4 + i * 8)
    end_n = icu_bytes.index(b"\x00", toc_off + noff)
    ename = icu_bytes[toc_off + noff : end_n].decode("ascii", "replace")
    entries.append((ename, toc_off + doff))
entries_sorted = sorted(entries, key=lambda x: x[1])
icu_by_cat = collections.Counter()
icu_items = []
for i, (ename, doff) in enumerate(entries_sorted):
    nxt = entries_sorted[i + 1][1] if i + 1 < len(entries_sorted) else len(icu_bytes)
    sz = nxt - doff
    icu_items.append((sz, ename))
    parts = ename.split("/", 1)
    cat = parts[1].split("/")[0] if "/" in parts[1] else ("root." + ename.split(".")[-1])
    if "/" not in ename:
        cat = "top:" + ename.split(".")[-1]
    else:
        sub = ename.split("/", 1)[1]
        cat = sub.split("/")[0] if "/" in sub else ("locales." + sub.split(".")[-1])
    icu_by_cat[cat] += sz
print(f"  icudtl.dat: hdr_size={hdr_size}, toc_count={toc_count}, total={len(icu_bytes):,d} B")
for cat, sz in icu_by_cat.most_common(20):
    print(f"    cat {cat:24s}: {sz:10,d} B ({sz/1024:7.1f} KiB)")
print("  Top 25 largest single entries in icudtl.dat:")
for sz, ename in sorted(icu_items, reverse=True)[:25]:
    print(f"    {ename:44s}: {sz:10,d} B ({sz/1024:7.1f} KiB)")

# 3. electron_app.ninja ldflags
print("\n=== 3. electron_app.ninja LDFLAGS ===")
ea = (OUT / "obj/electron/electron_app.ninja").read_text(encoding="utf-8", errors="ignore")
for l in ea.splitlines():
    if l.strip().startswith("ldflags ="):
        print(" ", l.strip())

# 4. ffmpeg.dll PDB breakdown
pdbutil = SRC / "third_party/llvm-build/Release+Asserts/bin/llvm-pdbutil.exe"
ff_pdb = OUT / "ffmpeg.dll.pdb"
if ff_pdb.exists():
    print("\n=== 4. ffmpeg.dll.pdb TOP 25 MODULES ===")
    p_ff = sp.Popen([str(pdbutil), "dump", "-modules", "-section-contribs", str(ff_pdb)],
                    stdout=sp.PIPE, text=True, encoding="utf-8", errors="replace", creationflags=CREATE_NO_WINDOW)
    ff_mods = {}
    ff_sz = collections.Counter()
    in_c = False
    for line in p_ff.stdout:
        if not in_c:
            if "Section Contributions" in line:
                in_c = True; continue
            m = re.match(r"\s*Mod (\d+) \| `([^`]+)", line)
            if m:
                mp = m.group(2).replace("\\", "/")
                if "/obj/" in mp: mp = mp.split("/obj/", 1)[-1]
                ff_mods[int(m.group(1))] = mp
        elif "mod =" in line:
            m = re.search(r"mod = (\d+),\s+(\d+):\d+,\s+size = (\d+)", line)
            if m:
                ff_sz[ff_mods.get(int(m.group(1)), "?")] += int(m.group(3))
    p_ff.wait()
    for mp, sz in ff_sz.most_common(25):
        print(f"    {mp:62s}: {sz/1024:7.1f} KiB")

# 5. Deep PDB breakdown of electron.exe.pdb (electron_node .rdata, brotli .rdata, blink modules, core subdirs, etc.)
print("\n=== 5. electron.exe.pdb DEEP SUBSYSTEM & MODULE X-RAY ===")
p_el = sp.Popen([str(pdbutil), "dump", "-modules", "-section-contribs", str(OUT / "electron.exe.pdb")],
                stdout=sp.PIPE, text=True, encoding="utf-8", errors="replace", creationflags=CREATE_NO_WINDOW)
mods = {}
mod_sec = collections.defaultdict(lambda: collections.Counter())
SEC_NAMES = {1: ".text", 2: ".rdata", 3: ".data", 4: ".pdata"}
in_c = False
for line in p_el.stdout:
    if not in_c:
        if "Section Contributions" in line:
            in_c = True; continue
        m = re.match(r"\s*Mod (\d+) \| `([^`]+)", line)
        if m:
            mp = m.group(2).replace("\\", "/")
            if "/obj/" in mp: mp = mp.split("/obj/", 1)[-1]
            elif "local_rustc_sysroot/" in mp: mp = "rust_std/" + mp.split("local_rustc_sysroot/", 1)[-1]
            mods[int(m.group(1))] = mp
    elif "mod =" in line:
        m = re.search(r"mod = (\d+),\s+(\d+):\d+,\s+size = (\d+)", line)
        if m:
            mid, sidx, sz = int(m.group(1)), int(m.group(2)), int(m.group(3))
            mp = mods.get(mid, "?")
            mod_sec[mp][SEC_NAMES.get(sidx, "other")] += sz
            mod_sec[mp]["total"] += sz
p_el.wait()

print("  [5A] Top 25 single .obj/module boulders in electron_node:")
node_mods = [(sc["total"], sc[".text"], sc[".rdata"], mp) for mp, sc in mod_sec.items() if "electron_node" in mp]
for tot, tx, rd, mp in sorted(node_mods, reverse=True)[:25]:
    print(f"    {mp:72s}: tot={tot/1024:7.1f} KiB [.text={tx/1024:6.1f}, .rdata={rd/1024:6.1f}]")

print("\n  [5B] Top 25 single .rdata boulders across ALL of electron.exe:")
for rd, tot, tx, mp in sorted(((sc[".rdata"], sc["total"], sc[".text"], mp) for mp, sc in mod_sec.items()), reverse=True)[:25]:
    print(f"    {mp:72s}: .rdata={rd/1024:7.1f} KiB [.text={tx/1024:6.1f}, tot={tot/1024:7.1f}]")

def subgrp(mp):
    if mp.startswith(("o:", "?", "*")) or ":" in mp.split("/")[0]:
        return "Linker/CRT/WinSDK"
    parts = mp.split("/")
    if parts[0] == "third_party" and len(parts) >= 4 and parts[1] == "blink":
        return "/".join(parts[:5])
    if parts[0] == "third_party":
        return "/".join(parts[:3])
    return "/".join(parts[:2])

sg = collections.defaultdict(lambda: collections.Counter())
for mp, sc in mod_sec.items():
    g = subgrp(mp)
    for k, v in sc.items():
        sg[g][k] += v

print("\n  [5C] Top 45 deep sub-groups in electron.exe:")
for tot, g in sorted(((sc["total"], g) for g, sc in sg.items()), reverse=True)[:45]:
    sc = sg[g]
    print(f"    {g:56s}: {tot/1048576:6.2f} MiB [.text={sc['.text']/1048576:5.2f}, .rdata={sc['.rdata']/1048576:5.2f}]")
