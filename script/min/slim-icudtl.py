#!/usr/bin/env python3
"""Lossless ICU LE Data (0xDA 0x27, FormatVersion 2 TOC + 16-byte align) slimmer."""
import argparse, os, re, struct, subprocess, tempfile
from pathlib import Path

CORE = {"root","pool","supplementalData","res_index","en","en_US","en_US_POSIX",
        "zh","zh_CN","zh_Hans","zh_Hans_CN","zh_Hant","zh_Hant_TW","zh_TW"}
KEEP_EXT = {".cnv",".nrm",".icu",".dict"}
ROOT_SYS = {"zoneinfo64.res","metaZones.res","supplementalData.res","plurals.res",
    "root.res","pool.res","langInfo.res","metadata.res","numberingSystems.res",
    "windowsZones.res","timezoneTypes.res","keyTypeData.res","ordinals.res",
    "pluralRanges.res","res_index.res"}
ASCII_RE = re.compile(rb"[A-Za-z][A-Za-z0-9_]{1,31}")
SEVEN_ZIP = r"C:\Program Files\7-Zip\7z.exe"

def parse_dat(data):
    hdr_sz, m1, m2 = struct.unpack_from("<HBB", data, 0)
    assert (m1, m2) == (0xDA, 0x27), f"bad magic {m1:#x} {m2:#x}"
    assert struct.unpack_from("<B", data, 8)[0] == 0, "not LE"
    cnt = struct.unpack_from("<I", data, hdr_sz)[0]
    toc = []
    for i in range(cnt):
        no, do = struct.unpack_from("<II", data, hdr_sz + 4 + i * 8)
        en = data[hdr_sz + no : data.index(b"\x00", hdr_sz + no)].decode("ascii")
        toc.append((en, hdr_sz + do))
    by_off = sorted(toc, key=lambda x: x[1])
    blobs = {en: data[off : (by_off[i+1][1] if i+1 < len(by_off) else len(data))]
             for i, (en, off) in enumerate(by_off)}
    toc_names = [en for en, _ in toc]
    return data[:hdr_sz], blobs, next(iter(blobs)).split("/", 1)[0] + "/", toc_names

def keep_init(rel):
    parts = rel.split("/")
    fn = parts[-1]
    stem, ext = os.path.splitext(fn)
    if ext in KEEP_EXT: return True
    if len(parts) >= 2 and parts[0] == "coll": return True
    if len(parts) == 1:
        return fn in ROOT_SYS or stem in CORE or ext != ".res"
    if parts[0] == "brkitr": return True
    return (stem in CORE) if ext == ".res" else True

def alias_targets(blob, rel, all_rel):
    if not rel.endswith(".res"): return set()
    if os.path.basename(rel) in {"res_index.res", "supplementalData.res", "pool.res", "root.res"}: return set()
    if not (b"%%ALIAS" in blob or b"%%Parent" in blob or b"alias" in blob.lower()): return set()
    tp = (rel.split("/")[0] + "/") if "/" in rel else ""
    out = set()
    for m in ASCII_RE.finditer(blob):
        c = f"{tp}{m.group(0).decode('ascii')}.res"
        if c in all_rel: out.add(c)
    for tok in re.findall(r"[A-Za-z]{2,3}(?:_[A-Za-z0-9]{2,4}){0,2}", blob.decode("utf-16-le", "ignore")):
        c = f"{tp}{tok}.res"
        if c in all_rel: out.add(c)
    return out

def pack_dat(header, kept, toc_names):
    names = [n for n in toc_names if n in kept]
    dir_sz = 4 + 8 * len(names)
    npool, noffs = bytearray(), []
    for n in names:
        noffs.append(dir_sz + len(npool))
        npool.extend(n.encode("ascii") + b"\x00")
    dstart = dir_sz + len(npool)
    pad = (16 - ((len(header) + dstart) % 16)) % 16
    npool.extend(b"\x00" * pad); dstart += pad
    payload, doffs = bytearray(), []
    for n in names:
        cur = dstart + len(payload)
        p = (16 - ((len(header) + cur) % 16)) % 16
        if p: payload.extend(b"\x00" * p); cur += p
        doffs.append(cur); payload.extend(kept[n])
    thdr = bytearray(struct.pack("<I", len(names)))
    for no, do in zip(noffs, doffs): thdr.extend(struct.pack("<II", no, do))
    out = bytes(header) + bytes(thdr) + bytes(npool) + bytes(payload)
    parse_dat(out)
    return out

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src", type=Path); ap.add_argument("dst", type=Path)
    a = ap.parse_args()
    raw = a.src.read_bytes()
    hdr, blobs, pfx, toc_names = parse_dat(raw)
    all_rel = {k[len(pfx):] for k in blobs}
    kept = {r for r in all_rel if keep_init(r)}
    q, extra = list(kept), set()
    while q:
        cur = q.pop()
        for t in alias_targets(blobs[pfx + cur], cur, all_rel):
            if t not in kept: kept.add(t); extra.add(t); q.append(t)
    rem = sorted(all_rel - kept)
    out = pack_dat(hdr, {pfx + r: blobs[pfx + r] for r in kept}, toc_names)
    a.dst.parent.mkdir(parents=True, exist_ok=True); a.dst.write_bytes(out)
    print(f"IN : {len(raw):,d} B ({len(blobs)} entries)")
    print(f"OUT: {len(out):,d} B ({len(kept)} entries)")
    print(f"SAVED: {len(raw)-len(out):,d} B ({100*(len(raw)-len(out))/len(raw):.2f}%)")
    print(f"ALIAS_KEPT ({len(extra)}): {sorted(extra)}")
    print(f"REMOVED ({len(rem)} entries, {sum(len(blobs[pfx+r]) for r in rem):,d} B payload)")
    if os.path.exists(SEVEN_ZIP):
        for label, fp in [("IN ", a.src), ("OUT", a.dst)]:
            with tempfile.TemporaryDirectory() as td:
                zp, sp = Path(td)/"a.zip", Path(td)/"a.7z"
                subprocess.run([SEVEN_ZIP,"a","-tzip","-mx=9",str(zp),str(fp)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                subprocess.run([SEVEN_ZIP,"a","-t7z","-mx=9","-m0=lzma2:d=128m:fb=273",str(sp),str(fp)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                print(f"  {label}: zip(-mx=9)={zp.stat().st_size:,d} B | 7z(-mx=9)={sp.stat().st_size:,d} B")

if __name__ == "__main__": main()
