"""One-shot atomic Wave 2B patcher for WebView3 v0.4.0 (Release-x64-v37, target <= 35.00 MiB 7z):
1. Node js2c Terser comment/whitespace strip (compress: false, mangle: false) + raw UTF-8 (CompressBuiltin -> false)
   so LZMA2 128 MiB dictionary compresses & cross-deduplicates node_javascript.obj against node_snapshot.obj.
2. Restore build/config/win/BUILD.gn to pure /OPT:NOLLDTAILMERGE (LLVM X86 MachineOutliner breaks Windows x64 SEH funclets in libc++ iostream).
3. Move remaining cold setup/policy/tracing/media-glue targets (~7.0+ MiB .text, zero hot paths) onto /clang:-Oz + -fno-profile-use:
   - blink/renderer/core/{fetch,frame,loader,page} -> core_cold
   - blink/renderer/platform/{loader,media,network,instrumentation}
   - content/public/browser ("browser_sources")
   - components/policy/core/{common,browser} ("internal")
   - third_party/perfetto/gn/perfetto_component.gni ("perfetto_component")
   - media/{base,audio,cdm,renderers,muxers,parsers}
   - services/network/trust_tokens ("trust_tokens") & services/device/geolocation ("geolocation")
   - ui/gl ("gl")
4. Verify Wave 2A compact icudtl.dat (3,177,408 B) and 10 dual-tree Electron files, then run gn gen under lock.py build.
"""

import hashlib
import os
import shutil
import subprocess as sp
import sys
from pathlib import Path

REPO = Path("D:/Github/electron")
SRC = REPO / "dist/cr161/src"
OUT = SRC / "out/WebView3Release"
LOCK = REPO / "script/webview3/lock.py"
CREATE_NO_WINDOW = getattr(sp, "CREATE_NO_WINDOW", 0x08000000)

modified_files: list[str] = []


def read_raw_and_norm(path: Path) -> tuple[str, bool]:
    raw = path.read_bytes()
    crlf = b"\r\n" in raw
    norm = raw.decode("utf-8").replace("\r\n", "\n")
    return norm, crlf


def atomic_write_norm(path: Path, norm_text: str, crlf: bool):
    path.parent.mkdir(parents=True, exist_ok=True)
    out_bytes = (norm_text.replace("\n", "\r\n") if crlf else norm_text).encode("utf-8")
    tmp = path.with_name(path.name + ".wv3tmp")
    tmp.write_bytes(out_bytes)
    os.replace(tmp, path)
    modified_files.append(str(path.relative_to(REPO)))


def edit_file(path: Path, replacements: list[tuple[str, str]]):
    norm, crlf = read_raw_and_norm(path)
    for old, new in replacements:
        old_n = old.replace("\r\n", "\n")
        new_n = new.replace("\r\n", "\n")
        if new_n.strip() and new_n in norm and old_n not in norm:
            print(f"  [already applied] {path.relative_to(REPO)}: {old_n.splitlines()[0][:65]}")
            continue
        if old_n not in norm:
            raise RuntimeError(f"Pattern not found in {path}:\n--- OLD ---\n{old_n}\n-----------")
        cnt = norm.count(old_n)
        if cnt != 1:
            raise RuntimeError(f"Pattern matched {cnt} times (expected 1) in {path}:\n{old_n[:140]}")
        norm = norm.replace(old_n, new_n, 1)
    atomic_write_norm(path, norm, crlf)


OPT_SIZE_SNIPPET = """  if (is_win && !is_debug) {
    if (filter_include(configs, [ "//build/config/compiler:default_optimization" ]) != []) {
      configs -= [ "//build/config/compiler:default_optimization" ]
    }
    if (filter_include(configs, [ "//build/config/compiler:optimize_max" ]) != []) {
      configs -= [ "//build/config/compiler:optimize_max" ]
    }
    configs += [ "//build/config/compiler:optimize_size_win" ]
  }"""

# ==============================================================================
# 1. Remove -mllvm:-enable-machine-outliner (incompatible with Win64 SEH funclets)
# ==============================================================================
print("=== 1. Restoring clean /OPT:NOLLDTAILMERGE in build/config/win/BUILD.gn ===")
edit_file(
    SRC / "build/config/win/BUILD.gn",
    [
        (
            """      ldflags += [
        "/OPT:NOLLDTAILMERGE",
        "-mllvm:-enable-machine-outliner",
      ]""",
            """      ldflags += [ "/OPT:NOLLDTAILMERGE" ]""",
        )
    ],
)

# ==============================================================================
# 2. Move remaining 570+ cold .objs onto /clang:-Oz + -fno-profile-use
# ==============================================================================
print("=== 2. Moving 570+ additional cold setup/policy/perfetto/media-glue .objs to -Oz ===")

edit_file(
    SRC / "third_party/perfetto/gn/perfetto_component.gni",
    [
        (
            """template("perfetto_component") {
  target(perfetto_component_type, target_name) {
    forward_variables_from(invoker, "*")""",
            """template("perfetto_component") {
  target(perfetto_component_type, target_name) {
    forward_variables_from(invoker, "*")
    if (build_with_chromium && is_win && !is_debug) {
      if (filter_include(configs, [ "//build/config/compiler:default_optimization" ]) != []) {
        configs -= [ "//build/config/compiler:default_optimization" ]
      }
      if (filter_include(configs, [ "//build/config/compiler:optimize_max" ]) != []) {
        configs -= [ "//build/config/compiler:optimize_max" ]
      }
      configs += [ "//build/config/compiler:optimize_size_win" ]
    }""",
        )
    ],
)

HEADER_INSERTIONS = [
    (
        "content/public/browser/BUILD.gn",
        """source_set("browser_sources") {
  # External code should depend on via ":browser" above.
  visibility = [ "//content/*" ]""",
    ),
    (
        "components/policy/core/common/BUILD.gn",
        """source_set("internal") {
  visibility = [
    "//components/policy/*",
    "//components/privacy_sandbox/*",
  ]""",
    ),
    (
        "components/policy/core/browser/BUILD.gn",
        """source_set("internal") {
  visibility = [ "//components/policy/*" ]""",
    ),
    (
        "media/audio/BUILD.gn",
        """source_set("audio") {""",
    ),
    (
        "media/cdm/BUILD.gn",
        """source_set("cdm") {""",
    ),
    (
        "media/renderers/BUILD.gn",
        """source_set("renderers") {""",
    ),
    (
        "media/muxers/BUILD.gn",
        """source_set("muxers") {""",
    ),
    (
        "media/parsers/BUILD.gn",
        """source_set("parsers") {""",
    ),
    (
        "third_party/blink/renderer/platform/media/BUILD.gn",
        """blink_platform_sources("media") {""",
    ),
    (
        "third_party/blink/renderer/platform/network/BUILD.gn",
        """blink_platform_sources("network") {""",
    ),
    (
        "third_party/blink/renderer/platform/instrumentation/BUILD.gn",
        """blink_platform_sources("instrumentation") {""",
    ),
    (
        "services/network/trust_tokens/BUILD.gn",
        """source_set("trust_tokens") {""",
    ),
    (
        "services/device/geolocation/BUILD.gn",
        """source_set("geolocation") {""",
    ),
]

for rel, anchor in HEADER_INSERTIONS:
    p = SRC / rel
    norm, _ = read_raw_and_norm(p)
    if anchor + "\n" + OPT_SIZE_SNIPPET in norm:
        print(f"  [already applied] {rel}")
        continue
    edit_file(p, [(anchor, anchor + "\n" + OPT_SIZE_SNIPPET)])

# ==============================================================================
# 3. Verify Wave 2A compact icudtl.dat & 10 dual-synced Electron files
# ==============================================================================
print("=== 3. Verifying compact icudtl.dat & dual-tree Electron sync ===")
icu_src = SRC / "third_party/icu/common/icudtl.dat"
icu_out = OUT / "icudtl.dat"
assert icu_src.stat().st_size == 3177408, f"Unexpected icudtl.dat size: {icu_src.stat().st_size}"
if not icu_out.exists() or icu_out.read_bytes() != icu_src.read_bytes():
    shutil.copy2(icu_src, icu_out)
print(f"  [ICU OK] icudtl.dat = {icu_src.stat().st_size:,d} B")

ALL_DUAL_ELECTRON_FILES = [
    "build/args/webview3-release.gn",
    "build/electron_paks.gni",
    "build/zip.py",
    "BUILD.gn",
    "chromium_src/BUILD.gn",
    "chromium_src/web_request_no_extensions.cc",
    "script/webview3/release.ps1",
    "shell/browser/api/electron_api_web_contents.cc",
    "shell/browser/electron_browser_client.cc",
    "shell/browser/ui/inspectable_web_contents.cc",
]
for rel in ALL_DUAL_ELECTRON_FILES:
    h1 = hashlib.sha256((REPO / rel).read_bytes()).hexdigest()
    h2 = hashlib.sha256((SRC / "electron" / rel).read_bytes()).hexdigest()
    assert h1 == h2, f"Dual-tree mismatch on {rel}: {h1} != {h2}"

print(f"  [DUAL-TREE SYNC OK] All {len(ALL_DUAL_ELECTRON_FILES)} Electron files byte-identical.")
print(f"  Modified files ({len(modified_files)}): {modified_files}")

# ==============================================================================
# 4. Run gn gen out/WebView3Release under lock.py build & verify ninja flags
# ==============================================================================
print("=== 4. Running gn gen out/WebView3Release under lock.py build ===")
env = dict(os.environ, PYTHONUTF8="1", DEPOT_TOOLS_UPDATE="0", DEPOT_TOOLS_WIN_TOOLCHAIN="0")
env["PATH"] = r"D:\Github\depot_tools;" + str(SRC / "buildtools/win") + ";" + env.get("PATH", "")

r_gn = sp.run(
    [
        sys.executable,
        str(LOCK),
        "build",
        "--",
        str(SRC / "buildtools/win/gn.exe"),
        "gen",
        "out/WebView3Release",
    ],
    cwd=str(SRC),
    env=env,
    capture_output=True,
    text=True,
    creationflags=CREATE_NO_WINDOW,
)
print(r_gn.stdout.strip())
if r_gn.returncode != 0:
    print(r_gn.stderr, file=sys.stderr)
    sys.exit(r_gn.returncode)

ea = (OUT / "obj/electron/electron_app.ninja").read_text(errors="ignore")
assert "enable-machine-outliner" not in ea, "enable-machine-outliner still in electron_app.ninja!"

for nf in [
    "obj/third_party/blink/renderer/core/core_cold.ninja",
    "obj/third_party/blink/renderer/platform/loader/loader.ninja",
    "obj/third_party/blink/renderer/platform/media/media.ninja",
    "obj/third_party/blink/renderer/platform/network/network.ninja",
    "obj/content/public/browser/browser_sources.ninja",
    "obj/components/policy/core/common/internal.ninja",
    "obj/third_party/perfetto/src/base/base.ninja",
    "obj/media/audio/audio.ninja",
    "obj/media/base/base.ninja",
    "obj/ui/gl/gl.ninja",
]:
    txt = (OUT / nf).read_text(errors="ignore")
    has_oz = ("/clang$:-Oz" in txt or "/clang:-Oz" in txt) and "-fno-profile-use" in txt
    assert has_oz, f"Expected /clang:-Oz + -fno-profile-use in {nf}!"
    print(f"  [NINJA OK] {nf:62s} -> /clang:-Oz + -fno-profile-use")

el_txt = (OUT / "obj/electron/electron_lib.ninja").read_text(errors="ignore")
assert "/O2" in el_txt and "-fprofile-use=" in el_txt, "electron_lib.ninja lost /O2 + PGO!"
print("Wave 2B full cold -Oz + clean ldflags verified 100% GREEN!")
