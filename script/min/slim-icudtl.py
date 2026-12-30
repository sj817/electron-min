#!/usr/bin/env python3
"""Deterministic ICU LE Data (0xDA 0x27, FormatVersion 2 TOC + 16-byte align) slimmer."""
import argparse, os, shutil, struct, subprocess, tempfile
from pathlib import Path

CORE = {"root","pool","supplementalData","res_index","en","en_US","en_US_POSIX",
        "zh","zh_CN","zh_Hans","zh_Hans_CN","zh_Hant","zh_Hant_TW","zh_TW"}
COLL_EXTRA = {"zh_HK","zh_MO","zh_SG","zh_Hans_SG","zh_Hant_HK","zh_Hant_MO"}
KEEP_CNV = {"gb18030","windows-936-2000","big5-html","windows-1252-html"}
ROOT_SYS = {"zoneinfo64.res","metaZones.res","supplementalData.res","plurals.res",
    "root.res","pool.res","langInfo.res","metadata.res","numberingSystems.res",
    "windowsZones.res","timezoneTypes.res","keyTypeData.res","ordinals.res",
    "pluralRanges.res","res_index.res","cnvalias.icu","uemoji.icu","ulayout.icu",
    "nfkc.nrm","nfkc_cf.nrm","uts46.nrm"}
BRKITR_KEEP = {"char.brk","cjdict.dict","ja.res","jaml.res","ko.res",
    "line.brk","line_loose.brk","line_loose_cj.brk","line_normal.brk",
    "line_normal_cj.brk","res_index.res","root.res","sent.brk","sent_el.brk",
    "word.brk","zh.res","zh_Hant.res"}
LOCALE_DIRS = {"curr","lang","region","unit","zone"}
SEVEN_ZIP = r"C:\Program Files\7-Zip\7z.exe" if os.name == "nt" else (shutil.which("7z") or "")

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
    if len(parts) == 1:
        if ext == ".cnv": return stem.lower() in KEEP_CNV
        return fn in ROOT_SYS or stem in CORE
    top = parts[0]
    if top == "coll":
        return fn == "ucadata.icu" or stem in CORE or stem in COLL_EXTRA
    if top == "brkitr":
        return fn in BRKITR_KEEP
    if top in LOCALE_DIRS:
        return ext == ".res" and stem in CORE
    return False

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
    ap.add_argument("--cjdict", type=Path, default=None, help="optional pre-slimmed brkitr/cjdict.dict")
    a = ap.parse_args()
    raw = a.src.read_bytes()
    hdr, blobs, pfx, toc_names = parse_dat(raw)
    all_rel = {k[len(pfx):] for k in blobs}
    kept = {r for r in all_rel if keep_init(r)}
    selected = {pfx + r: blobs[pfx + r] for r in kept}
    if a.cjdict and (pfx + "brkitr/cjdict.dict") in selected:
        selected[pfx + "brkitr/cjdict.dict"] = a.cjdict.read_bytes()
    rem = sorted(all_rel - kept)
    out = pack_dat(hdr, selected, toc_names)
    a.dst.parent.mkdir(parents=True, exist_ok=True); a.dst.write_bytes(out)
    print(f"IN : {len(raw):,d} B ({len(blobs)} entries)")
    print(f"OUT: {len(out):,d} B ({len(kept)} entries)")
    print(f"SAVED: {len(raw)-len(out):,d} B ({100*(len(raw)-len(out))/len(raw):.2f}%)")
    print(f"REMOVED ({len(rem)} entries, {sum(len(blobs[pfx+r]) for r in rem):,d} B payload)")
    if SEVEN_ZIP and os.path.exists(SEVEN_ZIP):
        for label, fp in [("IN ", a.src), ("OUT", a.dst)]:
            with tempfile.TemporaryDirectory() as td:
                zp, sp = Path(td)/"a.zip", Path(td)/"a.7z"
                subprocess.run([SEVEN_ZIP,"a","-tzip","-mx=9",str(zp),str(fp)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                subprocess.run([SEVEN_ZIP,"a","-t7z","-mx=9","-m0=lzma2:d=128m:fb=273",str(sp),str(fp)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                print(f"  {label}: zip(-mx=9)={zp.stat().st_size:,d} B | 7z(-mx=9)={sp.stat().st_size:,d} B")

if __name__ == "__main__": main()
