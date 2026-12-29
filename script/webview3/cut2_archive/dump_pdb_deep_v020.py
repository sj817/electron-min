"""Dump granular 2-level, 3-level, and 4-level PDB component attribution + Top 150 .obj files + icudtl.dat tree breakdown + .pak & ffmpeg.dll breakdown for WebView3 v0.2.0 -> v0.3.0 deep surgery."""
import collections, re, struct, subprocess as sp
from pathlib import Path

REPO = Path("D:/Github/electron")
SRC = REPO / "dist/cr161/src"
OUT = SRC / "out/WebView3Release"
RT35 = REPO / "dist/webview3/Release-x64-v35/runtime"
REPORT = REPO / "dist/webview3/cut2/pdb_v020_deep.txt"
CNW = 0x08000000

pdbutil = SRC / "third_party/llvm-build/Release+Asserts/bin/llvm-pdbutil.exe"
p = sp.Popen(
    [str(pdbutil), "dump", "-modules", "-section-contribs", str(OUT / "electron.exe.pdb")],
    stdout=sp.PIPE, text=True, encoding="utf-8", errors="replace", creationflags=CNW,
)

modules = {}
obj_sizes = collections.Counter()
obj_sec = collections.defaultdict(lambda: collections.Counter())
SEC_NAMES = {1: ".text", 2: ".rdata", 3: ".data", 4: ".pdata"}

in_c = False
for line in p.stdout:
    if not in_c:
        if "Section Contributions" in line:
            in_c = True
            continue
        m = re.match(r"\s*Mod (\d+) \| `([^`]+)", line)
        if m:
            mp = m.group(2).replace("\\", "/")
            if "/obj/" in mp:
                mp = mp.split("/obj/", 1)[-1]
            elif "local_rustc_sysroot/" in mp:
                mp = "rust_std/" + mp.split("local_rustc_sysroot/", 1)[-1]
            modules[int(m.group(1))] = mp
    elif "mod =" in line:
        m = re.search(r"SC\[.*?\]\s+\|\s+mod = (\d+),\s+(\d+):\d+,\s+size = (\d+)", line)
        if m:
            mid, sidx, sz = int(m.group(1)), int(m.group(2)), int(m.group(3))
            mp = modules.get(mid, "?")
            obj_sizes[mp] += sz
            obj_sec[mp][SEC_NAMES.get(sidx, "other")] += sz
p.wait()

out_lines = []
w = out_lines.append

w(f"=== TOTAL PDB ATTRIBUTED: {sum(obj_sizes.values()):,d} B ({sum(obj_sizes.values())/1048576:.2f} MiB) across {len(modules)} modules ===\n")

def bucket_report(title, prefix_filter, depth):
    agg = collections.Counter()
    sec = collections.defaultdict(lambda: collections.Counter())
    for mp, sz in obj_sizes.items():
        if prefix_filter and not mp.startswith(prefix_filter):
            continue
        parts = mp.split("/")
        if parts[0] in ("o:", "?", "* Linker *") or ":" in parts[0]:
            k = "Linker/CRT/WinSDK"
        else:
            k = "/".join(parts[:min(depth, len(parts))])
        agg[k] += sz
        for sn, sv in obj_sec[mp].items():
            sec[k][sn] += sv
    w(f"=== {title} (total={sum(agg.values())/1048576:.2f} MiB) ===")
    for k, sz in agg.most_common(80):
        if sz < 20 * 1024:
            continue
        sc = sec[k]
        w(f"  {k:62s}: {sz/1048576:6.2f} MiB ({sz/1024:7.1f} KiB) [.text={sc['.text']/1048576:5.2f}, .rdata={sc['.rdata']/1048576:5.2f}, .data={sc['.data']/1048576:4.2f}, .pdata={sc['.pdata']/1048576:4.2f}]")
    w("")

bucket_report("1. TOP-LEVEL SUBSYSTEMS", None, 2)
bucket_report("2A. BLINK BREAKDOWN (depth=4)", "third_party/blink/", 4)
bucket_report("2B. BLINK RENDERER CORE SUBDIRS (depth=5)", "third_party/blink/renderer/core/", 5)
bucket_report("2C. BLINK RENDERER MODULES SUBDIRS (depth=5)", "third_party/blink/renderer/modules/", 5)
bucket_report("2D. BLINK RENDERER PLATFORM SUBDIRS (depth=5)", "third_party/blink/renderer/platform/", 5)
bucket_report("2E. BLINK BINDINGS SUBDIRS (depth=6)", "third_party/blink/renderer/bindings/", 6)
bucket_report("3. V8 SUBDIRS (depth=3)", "v8/", 3)
bucket_report("4. ELECTRON_NODE SUBDIRS (depth=4)", "third_party/electron_node/", 4)
bucket_report("5. CONTENT SUBDIRS (depth=3)", "content/", 3)
bucket_report("5B. CONTENT/BROWSER SUBDIRS (depth=4)", "content/browser/", 4)
bucket_report("6. SKIA & ANGLE SUBDIRS (depth=3)", "skia/", 3)
bucket_report("6B. ANGLE SUBDIRS (depth=4)", "third_party/angle/", 4)
bucket_report("7. UI, COMPONENTS, SERVICES, NET, MEDIA, GPU, CC (depth=3)", "ui/", 3)
bucket_report("7B. COMPONENTS SUBDIRS (depth=3)", "components/", 3)
bucket_report("7C. SERVICES SUBDIRS (depth=3)", "services/", 3)
bucket_report("7D. NET SUBDIRS (depth=3)", "net/", 3)
bucket_report("7E. MEDIA SUBDIRS (depth=3)", "media/", 3)
bucket_report("8. ELECTRON SUBDIRS (depth=3)", "electron/", 3)
bucket_report("9. RUST CRATES (depth=4)", "third_party/rust/", 4)

w("=== 10. TOP 150 LARGEST INDIVIDUAL .OBJ / .RLIB MODULES IN ELECTRON.EXE ===")
for mp, sz in obj_sizes.most_common(150):
    sc = obj_sec[mp]
    w(f"  {mp:78s}: {sz/1024:8.1f} KiB [.text={sc['.text']/1024:7.1f}, .rdata={sc['.rdata']/1024:7.1f}, .data={sc['.data']/1024:6.1f}]")
w("")

# icudtl.dat breakdown
raw_icu = (RT35 / "icudtl.dat").read_bytes()
h = struct.unpack_from("<H", raw_icu, 0)[0]
n = struct.unpack_from("<I", raw_icu, h)[0]
ents = []
for i in range(n):
    no, do = struct.unpack_from("<II", raw_icu, h + 4 + i * 8)
    end = raw_icu.index(b"\x00", h + no)
    ents.append((raw_icu[h + no : end].decode(), do))
icu_grp = collections.Counter()
icu_top = []
for i, (name, off) in enumerate(ents):
    nxt = ents[i + 1][1] if i + 1 < n else (len(raw_icu) - h)
    sz = nxt - off
    rel = name.split("/", 1)[1]
    ext = rel.rsplit(".", 1)[-1] if "." in rel else ""
    tree = rel.split("/")[0] if "/" in rel else f"TOP(.{ext})"
    icu_grp[tree] += sz
    icu_top.append((sz, name))
w(f"=== 11. ICUDTL.DAT BREAKDOWN ({len(raw_icu):,d} B / {len(raw_icu)/1048576:.2f} MiB, {n} entries) ===")
for k, sz in icu_grp.most_common():
    w(f"  {k:28s}: {sz:10,d} B ({sz/1024:7.1f} KiB)")
w("  Top 35 largest icudtl.dat entries:")
for sz, name in sorted(icu_top, reverse=True)[:35]:
    w(f"    {name:44s}: {sz:10,d} B ({sz/1024:7.1f} KiB)")
w("")

REPORT.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
print(f"Wrote {REPORT} ({REPORT.stat().st_size:,d} B, {len(out_lines)} lines)")
