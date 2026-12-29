"""Rebuild slimmed icudtl.dat preserving metadata.res, langInfo.res, pluralRanges.res, units.res (and tiny brkitr/ja,jaml,ko.res), sync to src/out/dist.zip/Release-x64-v35, and verify Intl.Segmenter + Intl.NumberFormat unit!"""
import os, shutil, struct, subprocess as sp, zipfile
from pathlib import Path

REPO = Path("D:/Github/electron")
SRC = REPO / "dist/cr161/src"
OUT = SRC / "out/WebView3Release"
RT35 = REPO / "dist/webview3/Release-x64-v35/runtime"

raw_icu = (REPO / "dist/webview3/cut2/icudtl.dat.v010.bak").read_bytes()
hdr_sz = struct.unpack_from("<H", raw_icu, 0)[0]
count = struct.unpack_from("<I", raw_icu, hdr_sz)[0]
entries = []
for i in range(count):
    n_off, d_off = struct.unpack_from("<II", raw_icu, hdr_sz + 4 + i * 8)
    end = raw_icu.index(b"\x00", hdr_sz + n_off)
    entries.append((raw_icu[hdr_sz + n_off : end].decode("ascii"), d_off))

KEEP_SUPPLEMENTAL_STEMS = {
    "root", "pool", "res_index", "supplementalData", "supplementalGrades",
    "metadata", "langInfo", "pluralRanges", "units",
    "plurals", "ordinals", "numberingSystems", "keyTypeData", "keyInfo",
    "genderList", "dayPeriods", "grammaticalFeatures", "likelySubtags",
    "metaZones", "timezoneTypes", "windowsZones", "zoneinfo64",
    "currencyNumericCodes", "languageInfo", "icustd", "icuver", "uts46",
    "rfc3491", "rfc3530cs", "rfc3530csci", "rfc3530mixp", "rfc3722",
    "rfc3920node", "rfc3920res", "rfc4011", "rfc4013", "rfc4505", "rfc4518", "rfc4518ci",
}

def keep_icu_entry(name: str) -> bool:
    rel = name.split("/", 1)[1]
    ext = rel.rsplit(".", 1)[-1] if "." in rel else ""
    base = rel.split("/")[-1].rsplit(".", 1)[0]
    tree = rel.split("/")[0] if "/" in rel else ""
    if ext in ("nrm", "cfu", "icu", "spp"):
        return True
    if tree == "translit":
        return True
    if tree == "brkitr":
        if ext == "dict":
            return base == "cjdict"
        if ext == "brk":
            return True
        if base in ("ja", "jaml", "ko"):
            return True
        return base in KEEP_SUPPLEMENTAL_STEMS or base == "en" or base.startswith("en_") or base == "zh" or base.startswith("zh_")
    if ext == "cnv":
        low = base.lower()
        if any(k in low for k in ("ebcdic", "ibm-", "iscii", "lmb", "hz-", "x11-", "imap-", "gsm", "cesu", "bocu", "scsu")):
            return False
        return True
    if ext == "res":
        if base in KEEP_SUPPLEMENTAL_STEMS:
            return True
        if base == "en" or base.startswith("en_") or base == "zh" or base.startswith("zh_"):
            return True
        return False
    return True

kept_items = []
for i, (name, off) in enumerate(entries):
    next_off = entries[i + 1][1] if i + 1 < len(entries) else (len(raw_icu) - hdr_sz)
    blob = raw_icu[hdr_sz + off : hdr_sz + next_off]
    if keep_icu_entry(name):
        kept_items.append((name, blob))

names_buf = bytearray()
name_rel_offs = []
for name, _ in kept_items:
    name_rel_offs.append(len(names_buf))
    names_buf.extend(name.encode("ascii") + b"\x00")

toc_entries_len = 4 + 8 * len(kept_items)
data_start_rel = (toc_entries_len + len(names_buf) + 15) & ~15
pad_after_names = data_start_rel - (toc_entries_len + len(names_buf))

data_buf = bytearray()
data_rel_offs = []
for name, blob in kept_items:
    if len(data_buf) % 16 != 0:
        data_buf.extend(b"\x00" * (16 - (len(data_buf) % 16)))
    data_rel_offs.append(data_start_rel + len(data_buf))
    data_buf.extend(blob)

toc_buf = bytearray(struct.pack("<I", len(kept_items)))
for no, do in zip(name_rel_offs, data_rel_offs):
    toc_buf.extend(struct.pack("<II", toc_entries_len + no, do))
toc_buf.extend(names_buf)
toc_buf.extend(b"\x00" * pad_after_names)

slim_icu = raw_icu[:hdr_sz] + bytes(toc_buf) + bytes(data_buf)
for dst in (SRC / "third_party/icu/common/icudtl.dat", OUT / "icudtl.dat", RT35 / "icudtl.dat"):
    tmp = dst.with_name("icudtl.dat.tmp")
    tmp.write_bytes(slim_icu)
    os.replace(tmp, dst)

# Also update dist.zip in-place so dist.zip has the exact updated icudtl.dat
zpath = OUT / "dist.zip"
ztmp = OUT / "dist.zip.tmp"
with zipfile.ZipFile(zpath, "r") as zin, zipfile.ZipFile(ztmp, "w", compression=zipfile.ZIP_DEFLATED) as zout:
    for item in zin.infolist():
        if item.filename == "icudtl.dat":
            zout.writestr(item, slim_icu)
        else:
            zout.writestr(item, zin.read(item.filename))
os.replace(ztmp, zpath)

print(f"Updated icudtl.dat: {len(raw_icu):,d} -> {len(slim_icu):,d} B ({len(slim_icu)/1048576:.2f} MiB, {len(kept_items)}/{len(entries)} entries)")

r = sp.run(
    [str(RT35 / "electron.exe"), "-e", "console.log(JSON.stringify({seg:[...new Intl.Segmenter('zh-CN',{granularity:'word'}).segment('测试中文分词能力')].map(x=>x.segment), unit:new Intl.NumberFormat('zh-CN',{style:'unit',unit:'megabyte'}).format(12)}))"],
    env={**os.environ, "ELECTRON_RUN_AS_NODE": "1"},
    capture_output=True, text=True, creationflags=0x08000000
)
print("Verify:", r.returncode, r.stdout.strip(), r.stderr.strip())
