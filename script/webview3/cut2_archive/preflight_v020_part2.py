"""Fast read-only preflight part 2B: Sections C, D, E."""
import os
import struct
import subprocess as sp
import sys
from pathlib import Path

REPO = Path("D:/Github/electron")
SRC = REPO / "dist/cr161/src"
OUT = SRC / "out/WebView3Release"
q_py = REPO / "dist/webview3/cut2/q.py"

DROP_MODS = [
    "credentialmanagement",
    "imagecapture",
    "mediasession",
    "device_orientation",
    "document_picture_in_picture",
    "picture_in_picture",
]

print("=== C. Inspect DebugInfo & exact IDL -> generated_in_{core,modules}.gni mapping ===")
sys.path.insert(0, str(SRC / "third_party/blink/renderer/bindings/scripts"))
sys.path.insert(0, str(SRC / "third_party"))
import bind_gen
import web_idl
from bind_gen.path_manager import PathManager

bind_gen.init(
    web_idl_database_path=str(OUT / "gen/third_party/blink/renderer/bindings/web_idl_database.pickle"),
    root_src_dir=str(SRC),
    root_gen_dir=str(OUT / "gen"),
    component_reldirs={
        web_idl.Component("core"): "third_party/blink/renderer/bindings/core/v8",
        web_idl.Component("modules"): "third_party/blink/renderer/bindings/modules/v8",
    },
)
db = bind_gen.package_initializer.package_initializer().web_idl_database()
sample_iface = db.interfaces[0]
print("  DebugInfo dir:", [a for a in dir(sample_iface.debug_info) if not a.startswith("_")])
print("  Location sample:", sample_iface.debug_info.all_locations[0].filepath)

kinds = {
    "async_iterator": [i.async_iterator for i in db.interfaces if i.async_iterator],
    "callback_function": db.callback_functions,
    "callback_interface": db.callback_interfaces,
    "dictionary": db.dictionaries,
    "enumeration": db.enumerations,
    "interface": db.interfaces,
    "namespace": db.namespaces,
    "observable_array": db.observable_arrays,
    "sync_iterator": [i.sync_iterator for i in db.interfaces if i.sync_iterator],
    "union": db.union_types,
}

drop_prefixes = tuple(f"third_party/blink/renderer/modules/{m}/" for m in DROP_MODS) + (
    "third_party/blink/renderer/core/mojo/test/",
)

to_drop_gni = set()
for kind, defs in kinds.items():
    for d in defs:
        if kind == "callback_function" and d.identifier in ("OnErrorEventHandlerNonNull", "OnBeforeUnloadEventHandlerNonNull"):
            continue
        fps = [loc.filepath.replace("\\", "/").lstrip("/") for loc in d.debug_info.all_locations if loc.filepath]
        pm = PathManager(d)
        paths = [pm.api_path(ext="cc"), pm.api_path(ext="h")]
        if pm.is_cross_components:
            paths += [pm.impl_path(ext="cc"), pm.impl_path(ext="h")]
        if fps and all(fp.startswith(drop_prefixes) for fp in fps):
            for p in paths:
                to_drop_gni.add(p)
        elif any(fp.startswith(drop_prefixes) for fp in fps):
            non_dropped = [fp for fp in fps if not fp.startswith(drop_prefixes)]
            still_has_modules = any(fp.startswith("third_party/blink/renderer/modules/") for fp in non_dropped)
            print(f"  PARTIAL {kind} {d.identifier}: cross={pm.is_cross_components}, still_has_modules={still_has_modules}, drop_fps={[fp for fp in fps if fp.startswith(drop_prefixes)]}")
            if pm.is_cross_components and not still_has_modules:
                to_drop_gni.add(pm.impl_path(ext="cc"))
                to_drop_gni.add(pm.impl_path(ext="h"))

print(f"  Total generated v8_*.{{cc,h}} files to remove: {len(to_drop_gni)}")

print("\n=== D. Check webauth & bluetooth exact lines in content/browser ===")
for sym in ["WebBluetoothService", "BluetoothAllowedDevicesMap", "AuthenticatorImpl", "WebAuthRequestSecurityChecker", "AuthenticatorCommonImpl"]:
    r = sp.run(["python", str(q_py), sym, "content/browser"], capture_output=True, text=True)
    for line in r.stdout.splitlines():
        if line.startswith("-- "):
            continue
        if "/webauth/" not in line and "/bluetooth/" not in line and "_unittest" not in line and "_browsertest" not in line:
            print(f"  [{sym}] {line}")

print("\n=== E. Test icudtl.dat slimming & measure exact raw + 7z size ===")
icu_path = SRC / "third_party/icu/common/icudtl.dat"
raw = icu_path.read_bytes()
hdr_sz = struct.unpack_from("<H", raw, 0)[0]
cnt = struct.unpack_from("<I", raw, hdr_sz)[0]
entries = []
for i in range(cnt):
    n_off, d_off = struct.unpack_from("<II", raw, hdr_sz + 4 + i * 8)
    end = raw.index(b"\x00", hdr_sz + n_off)
    entries.append((raw[hdr_sz + n_off : end].decode("ascii"), d_off))

KEEP_SUPPLEMENTAL_STEMS = {
    "root", "pool", "res_index", "supplementalData", "supplementalGrades",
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
dropped_by_cat = {}
for i, (name, off) in enumerate(entries):
    next_off = entries[i + 1][1] if i + 1 < len(entries) else (len(raw) - hdr_sz)
    blob = raw[hdr_sz + off : hdr_sz + next_off]
    if keep_icu_entry(name):
        kept_items.append((name, blob))
    else:
        cat = name.split("/")[1] if len(name.split("/")) > 2 else name.split(".")[-1]
        dropped_by_cat[cat] = dropped_by_cat.get(cat, 0) + len(blob)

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

slim_icu = raw[:hdr_sz] + bytes(toc_buf) + bytes(data_buf)
print(f"  Kept {len(kept_items)} / {len(entries)} entries")
print(f"  Original icudtl.dat : {len(raw):,d} B ({len(raw)/(1024*1024):.2f} MiB)")
print(f"  Slimmed  icudtl.dat : {len(slim_icu):,d} B ({len(slim_icu)/(1024*1024):.2f} MiB)  [saved {len(raw)-len(slim_icu):,d} B = {(len(raw)-len(slim_icu))/(1024*1024):.2f} MiB]")
print(f"  Dropped breakdown   : {dropped_by_cat}")

r_git = sp.run(["git", "-C", str(SRC / "third_party/icu"), "status", "-s"], capture_output=True, text=True)
print(f"  third_party/icu git status: '{r_git.stdout.strip()}' (rc={r_git.returncode})")
