import pathlib, re

REPO = pathlib.Path("D:/Github/electron")
SRC = REPO / "dist/cr161/src"
OUT = SRC / "out/WebView3Release"

def show_lines(p, pat, ctx=10):
    txt = p.read_text(encoding="utf-8", errors="ignore")
    lines = txt.splitlines()
    print(f"\n=== {p.relative_to(REPO)} ===")
    for i, line in enumerate(lines):
        if re.search(pat, line):
            lo = max(0, i - 3)
            hi = min(len(lines), i + ctx)
            for j in range(lo, hi):
                print(f"  {j+1:4d}: {lines[j]}")
            print("  ----")

# 1. electron/BUILD.gn around group("electron") and dist_zip("electron_dist_zip")
show_lines(REPO / "BUILD.gn", r'dist_zip\("electron_dist_zip"\)|group\("electron"\)', ctx=22)

# 2. usb_ids.cc bottom public API
txt = (SRC / "services/device/public/cpp/usb/usb_ids.cc").read_text(encoding="utf-8")
print("\n=== usb_ids.cc tail ===")
for idx, l in enumerate(txt.splitlines()[-45:], len(txt.splitlines())-44):
    print(f"  {idx:4d}: {l}")

# 3. idn_spoof_checker.cc public methods & size
show_lines(SRC / "components/url_formatter/BUILD.gn", r'idn_spoof_checker_impl', ctx=20)

# 4. Check exact optimization config blocks in key cold BUILD.gn files
COLD_BGS = [
    "content/browser/BUILD.gn",
    "content/browser/indexed_db/BUILD.gn",
    "content/renderer/BUILD.gn",
    "content/common/BUILD.gn",
    "content/child/BUILD.gn",
    "content/utility/BUILD.gn",
    "content/gpu/BUILD.gn",
    "third_party/blink/common/BUILD.gn",
    "third_party/blink/renderer/controller/BUILD.gn",
    "ui/views/BUILD.gn",
    "ui/accessibility/BUILD.gn",
    "ui/accessibility/platform/BUILD.gn",
    "ui/aura/BUILD.gn",
    "ui/base/BUILD.gn",
    "ui/color/BUILD.gn",
    "ui/native_theme/BUILD.gn",
    "ui/shell_dialogs/BUILD.gn",
    "ui/wm/BUILD.gn",
    "services/network/BUILD.gn",
    "services/network/public/cpp/BUILD.gn",
    "services/tracing/public/cpp/BUILD.gn",
    "services/device/BUILD.gn",
    "services/device/usb/BUILD.gn",
    "services/video_capture/BUILD.gn",
    "services/media_session/BUILD.gn",
    "services/cert_verifier/BUILD.gn",
    "services/audio/BUILD.gn",
    "components/services/storage/BUILD.gn",
    "storage/browser/BUILD.gn",
    "components/download/internal/common/BUILD.gn",
    "components/permissions/BUILD.gn",
    "components/webcrypto/BUILD.gn",
    "components/content_settings/core/browser/BUILD.gn",
    "components/content_settings/core/common/BUILD.gn",
    "components/prefs/BUILD.gn",
    "sql/BUILD.gn",
    "media/mojo/services/BUILD.gn",
    "media/mojo/clients/BUILD.gn",
    "media/mojo/common/BUILD.gn",
    "media/capture/BUILD.gn",
    "third_party/angle/BUILD.gn",
    "third_party/sqlite/BUILD.gn",
    "third_party/leveldatabase/BUILD.gn",
    "third_party/perfetto/gn/BUILD.gn",
    "third_party/libxml/BUILD.gn",
    "third_party/ots/BUILD.gn",
    "third_party/re2/BUILD.gn",
    "third_party/brotli/BUILD.gn",
    "third_party/crashpad/crashpad/client/BUILD.gn",
    "third_party/crashpad/crashpad/util/BUILD.gn",
    "third_party/crashpad/crashpad/handler/BUILD.gn",
    "third_party/inspector_protocol/BUILD.gn",
]

print("\n=== Optimization mentions in COLD_BGS ===")
for rel in COLD_BGS:
    p = SRC / rel
    if not p.exists():
        print(f"  [NO FILE] {rel}")
        continue
    t = p.read_text(encoding="utf-8", errors="ignore")
    hits = [f"L{i+1}:{l.strip()}" for i, l in enumerate(t.splitlines()) if "optimize" in l or "default_optimization" in l]
    first_targets = [f"L{i+1}:{l.strip()}" for i, l in enumerate(t.splitlines()) if re.match(r'^(?:component|source_set|static_library|target|angle_source_set)\(', l.strip())][:5]
    print(f"  {rel:52s} | opt_hits={hits[:4]} | targets={first_targets}")
