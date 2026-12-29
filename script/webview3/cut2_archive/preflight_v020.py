"""Fast 2-second read-only preflight for Sections 3, 4, 5."""
import struct
import subprocess as sp
from pathlib import Path

REPO = Path("D:/Github/electron")
SRC = REPO / "dist/cr161/src"
OUT = SRC / "out/WebView3Release"
q_py = REPO / "dist/webview3/cut2/q.py"

print("=== 3. Check callers of webauth & bluetooth in content & electron ===")
syms = [
    "AuthenticatorCommonImpl", "AuthenticatorImpl", "WebAuthRequestSecurityChecker",
    "VirtualAuthenticatorManagerImpl", "WebAuthenticationDelegate", "AuthenticatorEnvironment",
    "WebBluetoothServiceImpl", "BluetoothAdapterFactoryWrapper", "BluetoothAllowedDevicesMap",
    "BluetoothBlocklist", "BluetoothDeviceChooserController", "BluetoothMetrics",
]
r = sp.run(["python", str(q_py), "-m", *syms, "--", "content", "electron"], capture_output=True, text=True)
print(r.stdout.strip())

print("\n=== 4. Test ICU icudtl.dat CmnD header & TOC structure (read-only) ===")
icu_path = SRC / "third_party/icu/common/icudtl.dat"
data = icu_path.read_bytes()
print(f"  icudtl.dat raw bytes: {len(data):,d} ({len(data)/(1024*1024):.2f} MiB)")
header_size, magic1, magic2 = struct.unpack_from("<HBB", data, 0)
info_size, zero0, is_big, charset_family, sizeof_uchar, zero1 = struct.unpack_from("<HHBBBB", data, 4)
data_format = data[12:16]
format_ver = data[16:20]
data_ver = data[20:24]
toc_base = header_size
entry_count = struct.unpack_from("<I", data, toc_base)[0]
print(f"  header_size={header_size}, magic=({magic1:#x},{magic2:#x}), format={data_format}, entry_count={entry_count}")

entries = []
for i in range(entry_count):
    name_off, data_off = struct.unpack_from("<II", data, toc_base + 4 + i * 8)
    end = data.index(b"\x00", toc_base + name_off)
    name = data[toc_base + name_off : end].decode("ascii")
    entries.append((name, data_off))

sized = []
for i, (name, off) in enumerate(entries):
    next_off = entries[i + 1][1] if i + 1 < len(entries) else (len(data) - toc_base)
    sized.append((name, toc_base + off, next_off - off))

cats = {}
for name, abs_off, sz in sized:
    parts = name.split("/")
    cat = parts[1] if len(parts) > 2 else ("root:" + name.split(".")[-1])
    cats[cat] = cats.get(cat, 0) + sz
for k, v in sorted(cats.items(), key=lambda x: -x[1]):
    print(f"    {k:20s}: {v:10,d} B ({v/1024:7.1f} KiB)")

print("  Top 25 largest entries in icudtl.dat:")
for name, abs_off, sz in sorted(sized, key=lambda x: -x[2])[:25]:
    print(f"    {sz:10,d} B : {name}")

print("\n=== 5. Check GEN / OBJ sizes in electron_node and electron ===")
for p in sorted((OUT / "gen/third_party/electron_node").glob("*.cc")) + sorted((OUT / "gen/electron").glob("electron_natives_code_cache_*.cc")):
    print(f"  GEN {p.relative_to(OUT)}: {p.stat().st_size:,d} B ({p.stat().st_size/(1024*1024):.2f} MiB)")
