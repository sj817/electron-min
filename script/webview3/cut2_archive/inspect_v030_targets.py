import pathlib, re, struct

REPO = pathlib.Path("D:/Github/electron")
SRC = REPO / "dist/cr161/src"
OUT = SRC / "out/WebView3Release"
RT = REPO / "dist/webview3/Release-x64-v35/runtime"

# 1. Check all ninja files referencing icu_capi
icu_ninjas = []
for p in (OUT / "obj").rglob("*.ninja"):
    txt = p.read_text(errors="ignore")
    if "icu_capi" in txt:
        icu_ninjas.append(str(p.relative_to(OUT)))
print("=== Ninja files referencing icu_capi ===")
for x in sorted(icu_ninjas):
    print(" ", x)

# 2. Check electron/BUILD.gn repack targets for resources.pak and locales/*.pak
eb = (REPO / "BUILD.gn").read_text(encoding="utf-8")
for i, line in enumerate(eb.splitlines(), 1):
    if "repack(" in line or "repack_locales(" in line:
        block = "\n".join(eb.splitlines()[i-1:i+45])
        print(f"\n=== electron/BUILD.gn:{i} ===")
        print(block)

# 3. Map resources.pak IDs to symbol names via gen/**/*.h
id_to_name = {}
str_id_to_file = {}
for h in (OUT / "gen").rglob("*.h"):
    rel = str(h.relative_to(OUT / "gen")).replace("\\", "/")
    if "grit/" not in rel and "resources" not in rel and "strings" not in rel:
        continue
    txt = h.read_text(errors="ignore")
    for m in re.finditer(r"#define\s+((?:IDR|IDS)_[A-Z0-9_]+)\s+(\d+)", txt):
        sym, val = m.group(1), int(m.group(2))
        if sym.startswith("IDR_"):
            id_to_name[val] = f"{sym} ({rel})"
        else:
            str_id_to_file[val] = (sym, rel)

def parse_pak(p):
    b = p.read_bytes()
    ver, enc = struct.unpack_from("<IB", b, 0)
    res_cnt, alias_cnt = struct.unpack_from("<HH", b, 8)
    pos = 12
    items = [struct.unpack_from("<HI", b, pos + i * 6) for i in range(res_cnt + 1)]
    apos = pos + (res_cnt + 1) * 6
    aliases = [struct.unpack_from("<HH", b, apos + i * 4) for i in range(alias_cnt)]
    res = {items[i][0]: b[items[i][1]:items[i+1][1]] for i in range(res_cnt)}
    return ver, enc, res, aliases

_, _, rpak, _ = parse_pak(RT / "resources.pak")
print("\n=== Top 30 resources.pak entries with names ===")
for rid, blob in sorted(rpak.items(), key=lambda x: -len(x[1]))[:30]:
    print(f"  {rid:5d}: {len(blob):8d} B ({len(blob)/1024:6.1f} KiB) -> {id_to_name.get(rid, 'UNKNOWN')}")

_, _, epak, ealias = parse_pak(RT / "locales/en-US.pak")
by_hdr = {}
for rid, blob in epak.items():
    for aid, idx in []:
        pass
    _, hdr = str_id_to_file.get(rid, ("?", "UNMAPPED"))
    by_hdr[hdr] = by_hdr.get(hdr, [0, 0])
    by_hdr[hdr][0] += 1
    by_hdr[hdr][1] += len(blob) + 6
print("\n=== locales/en-US.pak breakdown by grit header ===")
for hdr, (cnt, sz) in sorted(by_hdr.items(), key=lambda x: -x[1][1]):
    print(f"  {hdr:65s}: {cnt:5d} entries, {sz/1024:6.1f} KiB")
