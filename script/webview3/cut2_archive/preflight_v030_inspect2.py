import pathlib, re

REPO = pathlib.Path("D:/Github/electron")
SRC = REPO / "dist/cr161/src"
OUT = SRC / "out/WebView3Release"

# 1. Verify direct BUILD.gn references to icu_capi
print("=== Direct BUILD.gn deps on icu_capi ===")
for p in [
    SRC / "base/i18n/BUILD.gn",
    SRC / "base/i18n/icubridge/BUILD.gn",
    SRC / "url/BUILD.gn",
    SRC / "services/data_decoder/xml/BUILD.gn",
    SRC / "third_party/blink/renderer/core/BUILD.gn",
]:
    txt = p.read_text(encoding="utf-8", errors="ignore")
    hits = [f"L{i+1}:{l.strip()}" for i, l in enumerate(txt.splitlines()) if "icu_capi" in l]
    print(f"  {p.relative_to(SRC)}: {hits}")

# 2. Check node_sea.h, node_report.h, node.gyp sources, node_mksnapshot.cc
for rel in [
    "third_party/electron_node/src/node_sea.h",
    "third_party/electron_node/src/node_report.h",
    "third_party/electron_node/tools/snapshot/node_mksnapshot.cc",
]:
    p = SRC / rel
    print(f"\n=== {rel} ===")
    print(p.read_text(encoding="utf-8", errors="ignore")[:3200])

# 3. Check idn_spoof_checker.h full class & callers in components/url_formatter
print("\n=== idn_spoof_checker.h lines 105-187 ===")
isc_h = (SRC / "components/url_formatter/spoof_checks/idn_spoof_checker.h").read_text(encoding="utf-8")
for i, l in enumerate(isc_h.splitlines()[104:], 105):
    print(f"  {i:3d}: {l}")

# 4. Check exact target headers for angle:translator, brotli:enc, ui/base:base, crashpad
def show_match(rel, pat, after=18):
    p = SRC / rel
    lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
    print(f"\n=== {rel} ({pat}) ===")
    for i, l in enumerate(lines):
        if re.search(pat, l):
            for j in range(max(0, i-2), min(len(lines), i+after)):
                print(f"  {j+1:4d}: {lines[j]}")
            break

show_match("third_party/angle/BUILD.gn", r'angle_source_set\("translator"\)', 20)
show_match("third_party/brotli/BUILD.gn", r'static_library\("enc"\)', 20)
show_match("third_party/zstd/BUILD.gn", r'source_set\("compress"\)', 25)
show_match("ui/base/BUILD.gn", r'component\("base"\)', 20)
show_match("third_party/crashpad/crashpad/build/crashpad_buildconfig.gni", r'template\("crashpad_', 30)
show_match("third_party/blink/renderer/modules/canvas/BUILD.gn", r'blink_modules_sources\(', 12)
show_match("third_party/blink/renderer/modules/webgl/BUILD.gn", r'blink_modules_sources\(', 12)
