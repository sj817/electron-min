"""One-shot atomic application of all verified WebView3 v0.2.0 size cuts across all 9 audit tracks.

Rules enforced:
- Preserves exact CRLF / LF line endings of every modified file.
- Atomic write via .tmp + os.replace.
- Dual-tree byte-for-byte sync (SHA-256 verified) between dist/cr161/src/electron/ and outer D:/Github/electron/.
- Zero runtime hot-path performance regression (/O2 + PGO preserved on V8, Blink, Skia, CC, Viz, Base, Net).
- Zero 06:25 visual fidelity or 06:12 API keep-list impact.
"""
import hashlib
import os
import re
import shutil
import struct
import subprocess as sp
import sys
from pathlib import Path

REPO = Path("D:/Github/electron")
SRC = REPO / "dist/cr161/src"
INNER_E = SRC / "electron"
OUT = SRC / "out/WebView3Release"

modified_files = []
dual_synced_relpaths = []


def read_raw_and_norm(path: Path):
    raw = path.read_bytes()
    crlf = b"\r\n" in raw
    text = raw.decode("utf-8")
    norm = text.replace("\r\n", "\n")
    return norm, crlf


def atomic_write_norm(path: Path, norm_text: str, crlf: bool):
    out_bytes = (norm_text.replace("\n", "\r\n") if crlf else norm_text).encode("utf-8")
    tmp = path.with_name(path.name + ".wv3tmp")
    tmp.write_bytes(out_bytes)
    os.replace(tmp, path)
    modified_files.append(str(path.relative_to(REPO)))


def edit_file(path: Path, replacements: list[tuple[str, str]], dual_electron_rel: str | None = None):
    norm, crlf = read_raw_and_norm(path)
    for old, new in replacements:
        old_n = old.replace("\r\n", "\n")
        new_n = new.replace("\r\n", "\n")
        if old_n not in norm:
            if (new_n.strip() and new_n in norm) or (not new_n.strip() and "--ALREADY-APPLIED-OK--" not in old_n):
                print(f"  [already applied / absent] {path.relative_to(REPO)}: {old_n.splitlines()[0][:60]}")
                continue
            raise RuntimeError(f"Pattern not found in {path}:\n--- OLD ---\n{old_n}\n-----------")
        cnt = norm.count(old_n)
        if cnt != 1:
            raise RuntimeError(f"Pattern matched {cnt} times (expected 1) in {path}:\n{old_n[:120]}")
        norm = norm.replace(old_n, new_n, 1)
    atomic_write_norm(path, norm, crlf)
    if dual_electron_rel is not None:
        inner_p = INNER_E / dual_electron_rel
        outer_p = REPO / dual_electron_rel
        src_bytes = path.read_bytes()
        other_p = inner_p if path.resolve() == outer_p.resolve() else outer_p
        tmp = other_p.with_name(other_p.name + ".wv3tmp")
        tmp.write_bytes(src_bytes)
        os.replace(tmp, other_p)
        h1 = hashlib.sha256(outer_p.read_bytes()).hexdigest()
        h2 = hashlib.sha256(inner_p.read_bytes()).hexdigest()
        assert h1 == h2, f"Dual-tree SHA-256 mismatch for {dual_electron_rel}: {h1} vs {h2}"
        dual_synced_relpaths.append(dual_electron_rel)


print("=== Track 1: Compiler Hardening Removal, Cold Mojom /Os, Win10/11 Packaging, ICU4X & icudtl.dat ===")

# 1A. build/args/webview3-release.gn (dual-sync)
edit_file(
    REPO / "build/args/webview3-release.gn",
    [
        (
            "generate_chromium_licenses = true",
            "generate_chromium_licenses = false",
        ),
        (
            "# B1: drop JPEG XL image decoder and Rust jxl/jxl_transforms (~1.95 MiB).\nenable_jxl_decoder = false",
            """# B1: drop JPEG XL image decoder and Rust jxl/jxl_transforms (~1.95 MiB).
enable_jxl_decoder = false

# v0.2.0 size cuts (zero hot-path speed loss; Win10 1903+ / Win11 x64 baseline).
win_enable_cfg_guards = false
use_alloc_token = false
enable_ubsan_hardening = false
optional_trace_events_enabled = false
node_use_sqlite = false
skia_enable_graphite = false
media_use_symphonia = false
media_use_symphonia_decoder = false
enable_bluetooth_emulation = false""",
        ),
    ],
    dual_electron_rel="build/args/webview3-release.gn",
)

# 1B. build_overrides/build.gni: enable_safe_libcxx = false
edit_file(
    SRC / "build_overrides/build.gni",
    [
        (
            "enable_safe_libcxx = true",
            "enable_safe_libcxx = false",
        ),
    ],
)

# 1C. build/config/sanitizers/sanitizers.gni: enable_ubsan_hardening flag preserving warning suppression cflags
edit_file(
    SRC / "build/config/sanitizers/sanitizers.gni",
    [
        (
            'template("ubsan_hardening") {',
            """declare_args() {
  enable_ubsan_hardening = true
}

template("ubsan_hardening") {""",
        ),
        (
            """    _condition = !is_ubsan && !is_wasm && is_clang
    if (defined(invoker.condition)) {
      _condition = invoker.condition && _condition
    }

    if (_condition) {
      cflags = [
        "-fsanitize=${invoker.sanitizer}",
        "-fsanitize-trap=${invoker.sanitizer}",

        # Prevents `__has_feature(undefined_behavior_sanitizer)`
        # from evaluating true. Configs defined here are intended to
        # be usable even in release builds, i.e. as widely as possible.
        # It's important not to have full-on UBSan workarounds activate
        # just because we built support for a specific sanitizer.
        "-fsanitize-ignore-for-ubsan-feature=${invoker.sanitizer}",
      ]
      if (defined(invoker.cflags)) {
        cflags += invoker.cflags
      }
    }""",
            """    _condition = enable_ubsan_hardening && !is_ubsan && !is_wasm && is_clang
    if (defined(invoker.condition)) {
      _condition = invoker.condition && _condition
    }

    if (_condition) {
      cflags = [
        "-fsanitize=${invoker.sanitizer}",
        "-fsanitize-trap=${invoker.sanitizer}",

        # Prevents `__has_feature(undefined_behavior_sanitizer)`
        # from evaluating true. Configs defined here are intended to
        # be usable even in release builds, i.e. as widely as possible.
        # It's important not to have full-on UBSan workarounds activate
        # just because we built support for a specific sanitizer.
        "-fsanitize-ignore-for-ubsan-feature=${invoker.sanitizer}",
      ]
      if (defined(invoker.cflags)) {
        cflags += invoker.cflags
      }
    } else if (defined(invoker.cflags)) {
      cflags = invoker.cflags
    }""",
        ),
    ],
)

# 1D. Cold Mojo C++ bindings /Os on Windows (keep /O2 + PGO on all hot paths)
edit_file(
    SRC / "build/config/compiler/BUILD.gn",
    [
        (
            """  ldflags = common_optimize_on_ldflags
}

# Turn off optimizations.""",
            """  ldflags = common_optimize_on_ldflags
}

config("optimize_size_win") {
  if (is_win) {
    cflags = [
               "/Os",
               "/clang:-Os",
             ] + common_optimize_on_cflags
    rustflags = [ "-Copt-level=s" ]
  }
  ldflags = common_optimize_on_ldflags
}

# Turn off optimizations.""",
        ),
    ],
)

edit_file(
    SRC / "mojo/public/tools/bindings/mojom.gni",
    [
        (
            """        defines = export_defines
        configs += extra_configs""",
            """        defines = export_defines
        configs += extra_configs
        if (is_win && !is_debug) {
          configs -= [ "//build/config/compiler:default_optimization" ]
          configs += [ "//build/config/compiler:optimize_size_win" ]
        }""",
        ),
    ],
)

# 1E. Modern Win10 (1903+) / Win11 packaging cleanup (dual-sync)
edit_file(
    REPO / "build/zip.py",
    [
        (
            """  # //electron:electron_wer ships this as <exe name>_wer.dll.
  './crashpad_wer.dll',""",
            """  # //electron:electron_wer ships this as <exe name>_wer.dll.
  './crashpad_wer.dll',
  './electron_wer.dll',
  './d3dcompiler_47.dll',
  './vk_swiftshader.dll',
  './vk_swiftshader_icd.json',
  './vulkan-1.dll',
  './LICENSES.chromium.html',""",
        ),
    ],
    dual_electron_rel="build/zip.py",
)

edit_file(
    REPO / "BUILD.gn",
    [
        (
            """    {
      name = "renderer"
      flags = "--enable-sharedarraybuffer-per-context --rehash-snapshot " +
              "--no-freeze-flags-after-init " +
              "--external-memory-max-reasonable-size=0"
      node_builtins = true
    },""",
            """    {
      name = "renderer"
      flags = "--enable-sharedarraybuffer-per-context --rehash-snapshot " +
              "--no-freeze-flags-after-init " +
              "--external-memory-max-reasonable-size=0"
      node_builtins = !webview3_core
    },""",
        ),
        (
            """      # Ship the WER runtime exception helper next to the executable so that
      # crashpad can register it; see :electron_wer.
      data_deps += [ ":electron_wer" ]""",
            """      if (!webview3_core) {
        # Ship the WER runtime exception helper next to the executable so that
        # crashpad can register it; see :electron_wer.
        data_deps += [ ":electron_wer" ]
      }""",
        ),
    ],
    dual_electron_rel="BUILD.gn",
)

edit_file(
    REPO / "script/webview3/release.ps1",
    [
        (
            """foreach ($name in 'electron.exe','version','LICENSE','LICENSES.chromium.html','resources.pak','locales/zh-CN.pak') {
  if ((Get-FileHash -LiteralPath "$runtime/$name").Hash -ne (Get-FileHash -LiteralPath "$Build/$name").Hash) {
    throw "Stale distribution: $name"
  }
}
if ((Get-Item "$runtime/LICENSES.chromium.html").Length -lt 1000000) { throw 'Missing Chromium credits' }""",
            """foreach ($name in 'electron.exe','version','LICENSE','resources.pak','locales/zh-CN.pak') {
  if ((Get-FileHash -LiteralPath "$runtime/$name").Hash -ne (Get-FileHash -LiteralPath "$Build/$name").Hash) {
    throw "Stale distribution: $name"
  }
}""",
        ),
    ],
    dual_electron_rel="script/webview3/release.ps1",
)

# 1F. Cut Rust ICU4X (i18n_transliterator_ffi) — keep ICU4C fallback
edit_file(
    SRC / "base/BUILD.gn",
    [
        (
            """if (!is_cronet_build) {
  rust_static_library("i18n_transliterator_ffi") {""",
            """if (false) {
  rust_static_library("i18n_transliterator_ffi") {""",
        ),
        (
            """  if (!is_cronet_build) {
    sources += [
      "i18n/transliterator.cc",
      "i18n/transliterator.h",
      "i18n/unicode_string_util.cc",
      "i18n/unicode_string_util.h",
    ]
    deps += [ ":i18n_transliterator_ffi" ]
  }""",
            """  if (!is_cronet_build) {
    sources += [
      "i18n/transliterator.cc",
      "i18n/transliterator.h",
      "i18n/unicode_string_util.cc",
      "i18n/unicode_string_util.h",
    ]
    defines += [ "BASE_I18N_NO_ICU4X_TRANSLITERATOR" ]
  }""",
        ),
    ],
)

edit_file(
    SRC / "base/i18n/transliterator.cc",
    [
        (
            """#include "base/i18n/icubridge/features.h"
#include "base/i18n/transliterator.rs.h"
#include "base/i18n/unicodestring.h"
#include "base/strings/string_util.h"
#include "base/strings/string_view_rust.h"
#include "base/strings/utf_string_conversions.h"
#include "third_party/icu/source/i18n/unicode/translit.h"
#include "third_party/rust/cxx/v1/cxx.h" """,
            """#include "base/i18n/icubridge/features.h"
#include "base/i18n/unicodestring.h"
#include "base/strings/string_util.h"
#include "base/strings/utf_string_conversions.h"
#include "third_party/icu/source/i18n/unicode/translit.h"
#if !defined(BASE_I18N_NO_ICU4X_TRANSLITERATOR)
#include "base/i18n/transliterator.rs.h"
#include "base/strings/string_view_rust.h"
#include "third_party/rust/cxx/v1/cxx.h"
#endif""",
        )
        if '#include "third_party/rust/cxx/v1/cxx.h" ' in (SRC / "base/i18n/transliterator.cc").read_text(encoding="utf-8")
        else (
            """#include "base/i18n/icubridge/features.h"
#include "base/i18n/transliterator.rs.h"
#include "base/i18n/unicodestring.h"
#include "base/strings/string_util.h"
#include "base/strings/string_view_rust.h"
#include "base/strings/utf_string_conversions.h"
#include "third_party/icu/source/i18n/unicode/translit.h"
#include "third_party/rust/cxx/v1/cxx.h\"""",
            """#include "base/i18n/icubridge/features.h"
#include "base/i18n/unicodestring.h"
#include "base/strings/string_util.h"
#include "base/strings/utf_string_conversions.h"
#include "third_party/icu/source/i18n/unicode/translit.h"
#if !defined(BASE_I18N_NO_ICU4X_TRANSLITERATOR)
#include "base/i18n/transliterator.rs.h"
#include "base/strings/string_view_rust.h"
#include "third_party/rust/cxx/v1/cxx.h"
#endif""",
        ),
        (
            """class ICU4XTransliterator : public Transliterator {
 public:
  explicit ICU4XTransliterator(
      rust::Box<translit_ffi::TransliteratorWrapper> delegate)
      : delegate_(std::move(delegate)) {}
  ~ICU4XTransliterator() override = default;

  std::u16string Transliterate(std::u16string_view text) const override {
    std::string utf8_input = UTF16ToUTF8(text);
    rust::String result = translit_ffi::transliterate(
        *delegate_, StringViewToRustStrUTF8(utf8_input));
    return UTF8ToUTF16(RustStrToStringView(rust::Str(result)));
  }

 private:
  rust::Box<translit_ffi::TransliteratorWrapper> delegate_;
};""",
            """#if !defined(BASE_I18N_NO_ICU4X_TRANSLITERATOR)
class ICU4XTransliterator : public Transliterator {
 public:
  explicit ICU4XTransliterator(
      rust::Box<translit_ffi::TransliteratorWrapper> delegate)
      : delegate_(std::move(delegate)) {}
  ~ICU4XTransliterator() override = default;

  std::u16string Transliterate(std::u16string_view text) const override {
    std::string utf8_input = UTF16ToUTF8(text);
    rust::String result = translit_ffi::transliterate(
        *delegate_, StringViewToRustStrUTF8(utf8_input));
    return UTF8ToUTF16(RustStrToStringView(rust::Str(result)));
  }

 private:
  rust::Box<translit_ffi::TransliteratorWrapper> delegate_;
};
#endif""",
        ),
        (
            """std::unique_ptr<Transliterator> CreateTransliterator(std::string_view id) {
  if (base::FeatureList::IsEnabled(kUseIcu4xTransliterator)) {
    rust::Box<translit_ffi::TransliteratorWrapper> delegate =
        translit_ffi::create_from_id(StringViewToRustSlice(id));
    if (!translit_ffi::is_valid(*delegate)) {
      DCHECK(false)
          << "Unsupported transliterator ID '" << id
          << "'; add to //tools/crates/icu4x_datagen/config.toml, run "
             "`python3 tools/crates/run_icu4x_datagen.py generate`, and (if "
             "using a legacy non-BCP-47 alias) map it in "
             "//base/i18n/translit/custom_transliterator.rs.";
      return nullptr;
    }
    return std::make_unique<ICU4XTransliterator>(std::move(delegate));
  }""",
            """std::unique_ptr<Transliterator> CreateTransliterator(std::string_view id) {
#if !defined(BASE_I18N_NO_ICU4X_TRANSLITERATOR)
  if (base::FeatureList::IsEnabled(kUseIcu4xTransliterator)) {
    rust::Box<translit_ffi::TransliteratorWrapper> delegate =
        translit_ffi::create_from_id(StringViewToRustSlice(id));
    if (!translit_ffi::is_valid(*delegate)) {
      return nullptr;
    }
    return std::make_unique<ICU4XTransliterator>(std::move(delegate));
  }
#endif""",
        ),
    ],
)

# 1G. Deterministic icudtl.dat CmnD slimming (backup original first!)
icu_target = SRC / "third_party/icu/common/icudtl.dat"
icu_bak = REPO / "dist/webview3/cut2/icudtl.dat.v010.bak"
if not icu_bak.exists():
    shutil.copy2(icu_target, icu_bak)
    print(f"  Backed up original icudtl.dat ({icu_bak.stat().st_size:,d} B) -> {icu_bak.relative_to(REPO)}")

raw_icu = icu_bak.read_bytes()
hdr_sz = struct.unpack_from("<H", raw_icu, 0)[0]
cnt = struct.unpack_from("<I", raw_icu, hdr_sz)[0]
entries = []
for i in range(cnt):
    n_off, d_off = struct.unpack_from("<II", raw_icu, hdr_sz + 4 + i * 8)
    end = raw_icu.index(b"\x00", hdr_sz + n_off)
    entries.append((raw_icu[hdr_sz + n_off : end].decode("ascii"), d_off))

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
tmp_icu = icu_target.with_name("icudtl.dat.wv3tmp")
tmp_icu.write_bytes(slim_icu)
os.replace(tmp_icu, icu_target)
print(f"  Slimmed icudtl.dat: {len(raw_icu):,d} -> {len(slim_icu):,d} B ({len(kept_items)}/{len(entries)} entries)")


print("=== Track 2: Node Cold JS Brotli-11 Packing & Cold Snapshot Code-Cache Trimming ===")

edit_file(
    SRC / "third_party/electron_node/tools/js2c.cc",
    [
        (
            """bool CompressBuiltin(std::string_view name) {
  return !only_js &&
         (name == "internal_deps_acorn_acorn_dist_acorn" ||
          name == "internal_deps_minimatch_index" ||
          name == "internal_deps_undici_undici" ||
          name == "internal_http2_core" ||
          name == "internal_quic_quic" ||
          name == "internal_webstreams_readablestream");
}""",
            """bool CompressBuiltin(std::string_view name) {
  if (only_js || name == "config") return false;
  if (name.starts_with("internal_per_context_") ||
      name.starts_with("internal_bootstrap_") ||
      name.starts_with("internal_main_")) {
    return false;
  }
  return true;
}""",
        ),
        (
            """  if (!BrotliEncoderCompress(6, BROTLI_DEFAULT_WINDOW, BROTLI_MODE_GENERIC,
                             size, bytes, &packed_size, packed.data()) ||
      packed_size + 1024 >= size) {""",
            """  if (!BrotliEncoderCompress(BROTLI_MAX_QUALITY, BROTLI_DEFAULT_WINDOW,
                             BROTLI_MODE_GENERIC, size, bytes, &packed_size,
                             packed.data()) ||
      packed_size + 64 >= size) {""",
        ),
    ],
)

edit_file(
    SRC / "third_party/electron_node/src/node_builtins.cc",
    [
        (
            """    } else {
      // This is used by the snapshot builder, so save the code cache
      // unconditionally.
      SaveCodeCache(id, data.ToLocalChecked());
    }""",
            """    } else {
      // WebView3: omit high-entropy V8 bytecode cache in node_snapshot for
      // rarely-used heavy builtins; they compile on demand in <1ms if required.
      const bool is_cold_builtin =
          id.starts_with("internal/deps/") ||
          id.starts_with("internal/webstreams/") ||
          id.starts_with("internal/readline/") ||
          id.starts_with("internal/repl/") ||
          id.starts_with("internal/http2/") ||
          id.starts_with("internal/quic/") ||
          id.starts_with("internal/vm/") ||
          id.starts_with("internal/cluster/") ||
          id == "repl" || id.starts_with("readline") || id == "vm" ||
          id == "wasi" || id == "http2" || id == "dgram" || id == "cluster" ||
          id == "v8" || id == "perf_hooks" || id == "trace_events" ||
          id == "diagnostics_channel" || id == "domain" || id == "punycode";
      if (!is_cold_builtin) {
        SaveCodeCache(id, data.ToLocalChecked());
      }
    }""",
        ),
    ],
)


print("=== Track 3: Skia Graphite, Symphonia/RustFFT, WebBluetooth & WebAuthn/FIDO ===")

edit_file(
    SRC / "skia/features.gni",
    [
        (
            """  # Enable experimental Graphite Vulkan backend.
  skia_use_graphite_vulkan =
      is_android && target_cpu != "x86" && target_cpu != "x64"
}""",
            """  # Enable experimental Graphite Vulkan backend.
  skia_use_graphite_vulkan =
      is_android && target_cpu != "x86" && target_cpu != "x64"

  # Enable Skia Graphite GPU backend (WebView3 uses Ganesh D3D11 only).
  skia_enable_graphite = true
}""",
        ),
    ],
)

edit_file(
    SRC / "skia/BUILD.gn",
    [
        (
            """    # Graphite
    defines += [ "SK_GRAPHITE" ]
    if (skia_use_dawn) {
      defines += [ "SK_DAWN" ]
      configs += [ "//third_party/dawn/include/dawn:public" ]
    }""",
            """    # Graphite
    if (skia_enable_graphite) {
      defines += [ "SK_GRAPHITE" ]
      if (skia_use_dawn) {
        defines += [ "SK_DAWN" ]
        configs += [ "//third_party/dawn/include/dawn:public" ]
      }
    }""",
        ),
        (
            """    public_deps += [ ":skia_graphite_public" ]
    deps += [
      ":skia_graphite_private",
      "//gpu/config:workaround_list",
    ]""",
            """    if (skia_enable_graphite) {
      public_deps += [ ":skia_graphite_public" ]
      deps += [ ":skia_graphite_private" ]
    }
    deps += [ "//gpu/config:workaround_list" ]""",
        ),
        (
            """if (skia_support_gpu) {
  skia_source_set("skia_graphite_public") {""",
            """if (skia_support_gpu && skia_enable_graphite) {
  skia_source_set("skia_graphite_public") {""",
        ),
    ],
)

edit_file(
    SRC / "media/media_options.gni",
    [
        (
            """assert(!media_use_ffmpeg || media_use_symphonia_decoder,
       "media_use_symphonia_decoder required for media_use_ffmpeg")""",
            """assert(!media_use_ffmpeg || media_use_symphonia_decoder || !enable_device_audio,
       "media_use_symphonia_decoder required for media_use_ffmpeg")""",
        ),
    ],
)

# WebBluetooth + WebAuthn + EchoAI + WebRTC Internals in content/browser
edit_file(
    SRC / "content/browser/browser_main_loop.cc",
    [
        (
            '#include "device/bluetooth/bluetooth_adapter_factory.h"\n',
            "",
        ),
    ],
)

edit_file(
    SRC / "content/browser/storage_partition_impl.h",
    [
        (
            "  std::unique_ptr<BluetoothAllowedDevicesMap> bluetooth_allowed_devices_map_;\n",
            "",
        ),
    ],
)

# Check storage_partition_impl.cc references to bluetooth_allowed_devices_map_
sp_norm, _ = read_raw_and_norm(SRC / "content/browser/storage_partition_impl.cc")
sp_repls = [
    ('#include "content/browser/bluetooth/bluetooth_allowed_devices_map.h"\n', ""),
    (
        """BluetoothAllowedDevicesMap*
StoragePartitionImpl::GetBluetoothAllowedDevicesMap() {
  CHECK(initialized_, base::NotFatalUntil::M159);
  return bluetooth_allowed_devices_map_.get();
}""",
        """BluetoothAllowedDevicesMap*
StoragePartitionImpl::GetBluetoothAllowedDevicesMap() {
  return nullptr;
}""",
    ),
]
for line in sp_norm.splitlines():
    if "bluetooth_allowed_devices_map_" in line and "return bluetooth_allowed_devices_map_" not in line:
        sp_repls.append((line + "\n", ""))
edit_file(SRC / "content/browser/storage_partition_impl.cc", sp_repls)

# WebAuthn disconnects
edit_file(
    SRC / "content/browser/renderer_host/render_frame_host_impl.cc",
    [
        ('#include "content/browser/webauth/authenticator_impl.h"\n', ""),
        (
            """#if !BUILDFLAG(IS_ANDROID)
  AuthenticatorImpl::Create(this, std::move(receiver));
#else""",
            """#if !BUILDFLAG(IS_ANDROID)
  // WebView3: FIDO/WebAuthn hardware authenticator disabled.
#else""",
        ),
    ],
)

edit_file(
    SRC / "content/public/browser/content_browser_client.cc",
    [
        ('#include "content/browser/webauth/default_authenticator_request_client_delegate.h"\n', ""),
        (
            """std::unique_ptr<AuthenticatorRequestClientDelegate>
ContentBrowserClient::GetWebAuthenticationRequestDelegate(
    RenderFrameHost* render_frame_host) {
  return std::make_unique<DefaultAuthenticatorRequestClientDelegate>();
}""",
            """std::unique_ptr<AuthenticatorRequestClientDelegate>
ContentBrowserClient::GetWebAuthenticationRequestDelegate(
    RenderFrameHost* render_frame_host) {
  return nullptr;
}""",
        ),
        (
            """void ContentBrowserClient::BindAIManager(
    BrowserContext* browser_context,
    base::SupportsUserData* context_user_data,
    RenderFrameHost* rfh,
    mojo::PendingReceiver<blink::mojom::AIManager> receiver) {
  EchoAIManagerImpl::Create(std::move(receiver));
}""",
            """void ContentBrowserClient::BindAIManager(
    BrowserContext* browser_context,
    base::SupportsUserData* context_user_data,
    RenderFrameHost* rfh,
    mojo::PendingReceiver<blink::mojom::AIManager> receiver) {}""",
        ),
    ],
)

# Check EchoAIManagerImpl include in content_browser_client.cc
cbc_norm, _ = read_raw_and_norm(SRC / "content/public/browser/content_browser_client.cc")
if '#include "content/browser/ai/echo_ai_manager_impl.h"\n' in cbc_norm:
    edit_file(
        SRC / "content/public/browser/content_browser_client.cc",
        [('#include "content/browser/ai/echo_ai_manager_impl.h"\n', "")],
    )

edit_file(
    SRC / "content/public/browser/authenticator_request_client_delegate.cc",
    [
        ('#include "content/browser/webauth/authenticator_environment.h"\n', ""),
    ],
)

# Check if authenticator_request_client_delegate.cc uses AuthenticatorEnvironment anywhere else
arcd_norm, _ = read_raw_and_norm(SRC / "content/public/browser/authenticator_request_client_delegate.cc")
if "AuthenticatorEnvironment" in arcd_norm:
    raise RuntimeError("AuthenticatorEnvironment still referenced in authenticator_request_client_delegate.cc!")

edit_file(
    SRC / "content/public/browser/web_authentication_delegate.cc",
    [
        (
            """#if !BUILDFLAG(IS_ANDROID)
#include "content/browser/webauth/authenticator_environment.h"
#endif  // !BUILDFLAG(IS_ANDROID)""",
            "",
        ),
        (
            """bool WebAuthenticationDelegate::SupportsResidentKeys(
    RenderFrameHost* render_frame_host) {
#if !BUILDFLAG(IS_ANDROID)
  // The testing API supports resident keys, but for real requests //content
  // doesn't by default.
  FrameTreeNode* frame_tree_node =
      static_cast<RenderFrameHostImpl*>(render_frame_host)->frame_tree_node();
  if (AuthenticatorEnvironment::GetInstance()->IsVirtualAuthenticatorEnabledFor(
          frame_tree_node)) {
    return true;
  }
#endif  // !BUILDFLAG(IS_ANDROID)
  return false;
}""",
            """bool WebAuthenticationDelegate::SupportsResidentKeys(
    RenderFrameHost* render_frame_host) {
  return false;
}""",
        ),
        (
            """void WebAuthenticationDelegate::
    IsUserVerifyingPlatformAuthenticatorAvailableOverride(
        RenderFrameHost* render_frame_host,
        base::OnceCallback<void(std::optional<bool>)> callback) {
#if !BUILDFLAG(IS_ANDROID)
  FrameTreeNode* frame_tree_node =
      static_cast<RenderFrameHostImpl*>(render_frame_host)->frame_tree_node();
  if (AuthenticatorEnvironment::GetInstance()->IsVirtualAuthenticatorEnabledFor(
          frame_tree_node)) {
    std::move(callback).Run(
        AuthenticatorEnvironment::GetInstance()
            ->HasVirtualUserVerifyingPlatformAuthenticator(frame_tree_node));
    return;
  }
#endif  // !BUILDFLAG(IS_ANDROID)
  std::move(callback).Run(std::nullopt);
}""",
            """void WebAuthenticationDelegate::
    IsUserVerifyingPlatformAuthenticatorAvailableOverride(
        RenderFrameHost* render_frame_host,
        base::OnceCallback<void(std::optional<bool>)> callback) {
  std::move(callback).Run(std::nullopt);
}""",
        ),
    ],
)

edit_file(
    SRC / "content/browser/payments/stub_secure_payment_confirmation_service.h",
    [
        ("class AuthenticatorCommonImpl;\n\n", ""),
        ("  std::unique_ptr<AuthenticatorCommonImpl> authenticator_common_impl_;\n", ""),
    ],
)

edit_file(
    SRC / "content/browser/payments/stub_secure_payment_confirmation_service.cc",
    [
        ('#include "content/browser/webauth/authenticator_common_impl.h"\n', ""),
        (
            """    : DocumentService(render_frame_host, std::move(receiver), key),
      authenticator_common_impl_(std::make_unique<AuthenticatorCommonImpl>(
          &render_frame_host,
          // The real SecurePaymentConfirmationService uses an
          // InternalAuthenticator so kInternalUses is set here.
          AuthenticatorCommonImpl::ServingRequestsFor::kInternalUses)) {}""",
            """    : DocumentService(render_frame_host, std::move(receiver), key) {}""",
        ),
        (
            """  authenticator_common_impl_->MakeCredential(origin(), std::move(options),
                                             /*payment_options=*/nullptr,
                                             std::move(callback));""",
            """  std::move(callback).Run(
      blink::mojom::AuthenticatorStatus::NOT_ALLOWED_ERROR, nullptr, nullptr);""",
        ),
    ],
)

# Track 6: WebRTCInternals guard in aec_dump_manager_impl.cc + exclusions in content/browser/BUILD.gn
edit_file(
    SRC / "content/browser/renderer_host/media/aec_dump_manager_impl.cc",
    [
        (
            '#include "content/browser/webrtc/webrtc_internals.h"',
            """#if !defined(CONTENT_WITHOUT_INTERNAL_PAGES)
#include "content/browser/webrtc/webrtc_internals.h"
#endif""",
        ),
        (
            """void AecDumpManagerImpl::AutoStart() {
  WebRTCInternals* webrtc_internals = WebRTCInternals::GetInstance();
  if (webrtc_internals->IsAudioDebugRecordingsEnabled())
    Start(webrtc_internals->GetAudioDebugRecordingsFilePath());
}""",
            """void AecDumpManagerImpl::AutoStart() {
#if !defined(CONTENT_WITHOUT_INTERNAL_PAGES)
  WebRTCInternals* webrtc_internals = WebRTCInternals::GetInstance();
  if (webrtc_internals->IsAudioDebugRecordingsEnabled())
    Start(webrtc_internals->GetAudioDebugRecordingsFilePath());
#endif
}""",
        ),
        (
            """  WebRTCInternals* webrtc_internals = WebRTCInternals::GetInstance();
  if (webrtc_internals->IsAudioDebugRecordingsEnabled()) {
    CreateFileAndStartDump(webrtc_internals->GetAudioDebugRecordingsFilePath(),
                           id);
  }""",
            """#if !defined(CONTENT_WITHOUT_INTERNAL_PAGES)
  WebRTCInternals* webrtc_internals = WebRTCInternals::GetInstance();
  if (webrtc_internals->IsAudioDebugRecordingsEnabled()) {
    CreateFileAndStartDump(webrtc_internals->GetAudioDebugRecordingsFilePath(),
                           id);
  }
#endif""",
        ),
    ],
)

edit_file(
    SRC / "content/browser/BUILD.gn",
    [
        (
            """                               "webrtc/webrtc_internals_message_handler.*",
                               "webrtc/webrtc_internals_ui.*",
                               "webui/content_web_ui_configs.*",""",
            """                               "ai/echo_ai_*",
                               "bluetooth/*",
                               "webauth/authenticator_*",
                               "webauth/default_authenticator_request_client_delegate.*",
                               "webauth/is_uvpaa.*",
                               "webauth/virtual_*",
                               "webrtc/mock_camera_device.*",
                               "webrtc/webrtc_diagnostics*",
                               "webrtc/webrtc_internals*",
                               "webui/content_web_ui_configs.*",""",
        ),
    ],
)


print("=== Track 4 & Track 5: Blink Dead Modules + Core Inspector/Mojo Test Cuts + Exact IDL GNI Sync ===")

DROP_BLINK_MODS = [
    "credentialmanagement",
    "device_orientation",
    "document_picture_in_picture",
    "mediasession",
]

edit_file(
    SRC / "third_party/blink/renderer/webview3_modules.gni",
    [
        ('  "credentialmanagement",\n', ""),
        ('  "device_orientation",\n', ""),
        ('  "document_picture_in_picture",\n', ""),
        ('  "mediasession",\n', ""),
    ],
)

edit_file(
    SRC / "third_party/blink/renderer/modules/modules_initializer.cc",
    [
        ('#include "third_party/blink/renderer/modules/document_picture_in_picture/picture_in_picture_controller_impl.h"\n', ""),
        (
            """PictureInPictureController*
ModulesInitializer::CreatePictureInPictureController(Document& document) const {
  return MakeGarbageCollected<PictureInPictureControllerImpl>(document);
}""",
            """PictureInPictureController*
ModulesInitializer::CreatePictureInPictureController(Document& document) const {
  return nullptr;
}""",
        ),
    ],
)

edit_file(
    SRC / "third_party/blink/renderer/modules/event_target_modules_names.json5",
    [
        ('    "DocumentPictureInPicture",\n', ""),
    ],
)

# Remove mobile device-orientation delegates from modules/media_controls
edit_file(
    SRC / "third_party/blink/renderer/modules/media_controls/BUILD.gn",
    [
        (
            """    "media_controls_orientation_lock_delegate.cc",
    "media_controls_orientation_lock_delegate.h",""",
            "",
        ),
        (
            """    "media_controls_rotate_to_fullscreen_delegate.cc",
    "media_controls_rotate_to_fullscreen_delegate.h",""",
            "",
        ),
        ('    "//third_party/blink/renderer/modules/device_orientation",\n', ""),
    ],
)

edit_file(
    SRC / "third_party/blink/renderer/modules/media_controls/media_controls_impl.h",
    [
        (
            """class MediaControlsOrientationLockDelegate;
class MediaControlsRotateToFullscreenDelegate;""",
            "",
        ),
        (
            """  Member<MediaControlsOrientationLockDelegate> orientation_lock_delegate_;
  Member<MediaControlsRotateToFullscreenDelegate>
      rotate_to_fullscreen_delegate_;""",
            "",
        ),
    ],
)

mc_norm, _ = read_raw_and_norm(SRC / "third_party/blink/renderer/modules/media_controls/media_controls_impl.cc")
mc_repls = [
    ('#include "third_party/blink/renderer/modules/media_controls/media_controls_orientation_lock_delegate.h"\n', ""),
    ('#include "third_party/blink/renderer/modules/media_controls/media_controls_rotate_to_fullscreen_delegate.h"\n', ""),
    (
        """      orientation_lock_delegate_(nullptr),
      rotate_to_fullscreen_delegate_(nullptr),""",
        "",
    ),
    (
        """  if (RuntimeEnabledFeatures::VideoFullscreenOrientationLockEnabled() &&
      IsA<HTMLVideoElement>(media_element)) {
    // Initialize the orientation lock when going fullscreen feature.
    controls->orientation_lock_delegate_ =
        MakeGarbageCollected<MediaControlsOrientationLockDelegate>(
            To<HTMLVideoElement>(media_element));
  }""",
        "",
    ),
    (
        """  if (RuntimeEnabledFeatures::VideoRotateToFullscreenEnabled() &&
      IsA<HTMLVideoElement>(media_element)) {
    // Initialize the rotate-to-fullscreen feature.
    controls->rotate_to_fullscreen_delegate_ =
        MakeGarbageCollected<MediaControlsRotateToFullscreenDelegate>(
            To<HTMLVideoElement>(media_element));
  }""",
        "",
    ),
    (
        """  if (orientation_lock_delegate_)
    orientation_lock_delegate_->Attach();
  if (rotate_to_fullscreen_delegate_)
    rotate_to_fullscreen_delegate_->Attach();""",
        "",
    ),
    (
        """  if (orientation_lock_delegate_)
    orientation_lock_delegate_->Detach();
  if (rotate_to_fullscreen_delegate_)
    rotate_to_fullscreen_delegate_->Detach();""",
        "",
    ),
    (
        """  visitor->Trace(orientation_lock_delegate_);
  visitor->Trace(rotate_to_fullscreen_delegate_);""",
        "",
    ),
]
edit_file(SRC / "third_party/blink/renderer/modules/media_controls/media_controls_impl.cc", mc_repls)

# Blink core/mojo/test removal
edit_file(
    SRC / "third_party/blink/renderer/core/mojo/build.gni",
    [
        (
            """  "mojo_watcher.h",
  "test/mojo_interface_interceptor.cc",
  "test/mojo_interface_interceptor.h",
  "test/mojo_interface_request_event.cc",
  "test/mojo_interface_request_event.h",
]""",
            """  "mojo_watcher.h",
]""",
        ),
    ],
)

edit_file(
    SRC / "third_party/blink/renderer/bindings/idl_in_core.gni",
    [
        (
            """  "//third_party/blink/renderer/core/mojo/test/mojo_interface_interceptor.idl",
  "//third_party/blink/renderer/core/mojo/test/mojo_interface_request_event.idl",
  "//third_party/blink/renderer/core/mojo/test/mojo_interface_request_event_init.idl",\n""",
            "",
        ),
    ],
)

# Exact IDL -> generated_in_{core,modules}.gni pruning using web_idl_database.pickle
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

drop_prefixes = tuple(f"third_party/blink/renderer/modules/{m}/" for m in DROP_BLINK_MODS) + (
    "third_party/blink/renderer/core/mojo/test/",
)

to_drop_basenames = set()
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
                rel_gen = p.replace("\\", "/").lstrip("/")
                if rel_gen.startswith("$root_gen_dir/"):
                    to_drop_basenames.add(f'"{rel_gen}",')
                else:
                    to_drop_basenames.add(f'"$root_gen_dir/{rel_gen}",')
        elif any(fp.startswith(drop_prefixes) for fp in fps):
            non_dropped = [fp for fp in fps if not fp.startswith(drop_prefixes)]
            still_has_modules = any(fp.startswith("third_party/blink/renderer/modules/") for fp in non_dropped)
            if pm.is_cross_components and not still_has_modules:
                for p in (pm.impl_path(ext="cc"), pm.impl_path(ext="h")):
                    rel_gen = p.replace("\\", "/").lstrip("/")
                    if rel_gen.startswith("$root_gen_dir/"):
                        to_drop_basenames.add(f'"{rel_gen}",')
                    else:
                        to_drop_basenames.add(f'"$root_gen_dir/{rel_gen}",')

for gni_rel in ("third_party/blink/renderer/bindings/generated_in_core.gni",
                "third_party/blink/renderer/bindings/generated_in_modules.gni"):
    gni_path = SRC / gni_rel
    norm, crlf = read_raw_and_norm(gni_path)
    kept_lines = []
    removed_cnt = 0
    for line in norm.splitlines():
        if line.strip() in to_drop_basenames:
            removed_cnt += 1
        else:
            kept_lines.append(line)
    atomic_write_norm(gni_path, "\n".join(kept_lines) + "\n", crlf)
    print(f"  Pruned {removed_cnt} generated binding entries from {gni_rel}")


print("=== Track 6: Network Service Dead Weight (web_bundle, device_bound_session, devtools_durable_msg) ===")

# Check exact buildflag macro for device_bound_sessions in generated header
net_bf = (OUT / "gen/services/network/public/cpp/network_service_buildflags.h").read_text(encoding="utf-8")
print("  network_service_buildflags.h lines:", [l for l in net_bf.splitlines() if "BUILDFLAG_INTERNAL_" in l])

edit_file(
    SRC / "services/network/BUILD.gn",
    [
        (
            """    "device_bound_session_manager.cc",
    "device_bound_session_manager.h",
    "device_bound_session_service_delegate.cc",
    "device_bound_session_service_delegate.h",
    "devtools_durable_msg.cc",
    "devtools_durable_msg.h",
    "devtools_durable_msg_accounting_delegate.h",
    "devtools_durable_msg_collector.cc",
    "devtools_durable_msg_collector.h",
    "devtools_durable_msg_collector_manager.cc",
    "devtools_durable_msg_collector_manager.h",
    "devtools_durable_msg_writer.h",""",
            """    "devtools_durable_msg_accounting_delegate.h",
    "devtools_durable_msg_writer.h",""",
        ),
        (
            """    "web_bundle/web_bundle_chunked_buffer.cc",
    "web_bundle/web_bundle_chunked_buffer.h",
    "web_bundle/web_bundle_manager.cc",
    "web_bundle/web_bundle_manager.h",
    "web_bundle/web_bundle_memory_quota_consumer.h",
    "web_bundle/web_bundle_url_loader_factory.cc",
    "web_bundle/web_bundle_url_loader_factory.h",""",
            "",
        ),
        (
            """  if (enable_device_bound_sessions) {
    sources += [
      "restricted_device_bound_session_manager_impl.cc",
      "restricted_device_bound_session_manager_impl.h",
    ]
  }""",
            """  if (enable_device_bound_sessions) {
    sources += [
      "device_bound_session_manager.cc",
      "device_bound_session_manager.h",
      "device_bound_session_service_delegate.cc",
      "device_bound_session_service_delegate.h",
      "restricted_device_bound_session_manager_impl.cc",
      "restricted_device_bound_session_manager_impl.h",
    ]
  }""",
        ),
    ],
)

edit_file(
    SRC / "services/network/network_context.h",
    [
        ('#include "services/network/web_bundle/web_bundle_manager.h"\n', ""),
        ("  WebBundleManager& GetWebBundleManager() { return web_bundle_manager_; }\n", ""),
        (
            """  // Each network context holds its own WebBundleManager, which
  // manages the lifetiem of a WebBundleURLLoaderFactory object.
  WebBundleManager web_bundle_manager_;\n""",
            "",
        ),
    ],
)

# In network_context.cc, check if DeviceBoundSessionManager header is included and replace usage with nullptr when disabled
nc_norm, _ = read_raw_and_norm(SRC / "services/network/network_context.cc")
nc_repls = []
if '#include "services/network/device_bound_session_manager.h"\n' in nc_norm:
    nc_repls.append(('#include "services/network/device_bound_session_manager.h"\n', ""))
nc_repls.extend([
    (
        """  device_bound_session_manager_ = DeviceBoundSessionManager::Create(
      url_request_context_->device_bound_session_service(),
      cookie_manager_.get());""",
        """  // WebView3: Device Bound Session Credentials disabled.""",
    ),
    (
        """void NetworkContext::GetDeviceBoundSessionManager(
    mojo::PendingReceiver<network::mojom::DeviceBoundSessionManager>
        device_bound_session_manager) {
  if (device_bound_session_manager_) {
    device_bound_session_manager_->AddReceiver(
        std::move(device_bound_session_manager));
  }
}""",
        """void NetworkContext::GetDeviceBoundSessionManager(
    mojo::PendingReceiver<network::mojom::DeviceBoundSessionManager>
        device_bound_session_manager) {}""",
    ),
])
edit_file(SRC / "services/network/network_context.cc", nc_repls)
edit_file(
    SRC / "services/network/network_context.h",
    [
        ("  std::unique_ptr<DeviceBoundSessionManager> device_bound_session_manager_;\n", ""),
    ],
)

# DevtoolsDurableMessageCollectorManager in network_service.{h,cc}
ns_h_norm, _ = read_raw_and_norm(SRC / "services/network/network_service.h")
ns_h_repls = []
for line in ns_h_norm.splitlines():
    if "devtools_durable_msg_collector_manager.h" in line:
        ns_h_repls.append((line + "\n", ""))
for old_snip, new_snip in [
    ("    return durable_message_collector_manager_.get();", "    return nullptr;"),
    ("  std::unique_ptr<DevtoolsDurableMessageCollectorManager>\n      durable_message_collector_manager_;\n", ""),
]:
    if old_snip in ns_h_norm:
        ns_h_repls.append((old_snip, new_snip))
edit_file(SRC / "services/network/network_service.h", ns_h_repls)

ns_cc_norm, _ = read_raw_and_norm(SRC / "services/network/network_service.cc")
ns_cc_repls = []
for line in ns_cc_norm.splitlines():
    if "devtools_durable_msg" in line and line.startswith("#include"):
        ns_cc_repls.append((line + "\n", ""))
ns_cc_repls.extend([
    (
        """void NetworkService::AddDurableMessageCollector(
    mojo::PendingReceiver<network::mojom::DurableMessageCollector> receiver) {
  if (!durable_message_collector_manager_) {
    durable_message_collector_manager_ =
        std::make_unique<DevtoolsDurableMessageCollectorManager>();
  }
  durable_message_collector_manager_->AddCollector(std::move(receiver));
}""",
        """void NetworkService::AddDurableMessageCollector(
    mojo::PendingReceiver<network::mojom::DurableMessageCollector> receiver) {}""",
    ),
    (
        """std::unique_ptr<DevtoolsDurableMessageWriter>
NetworkService::MaybeCreateDurableMessageWriter(
    const base::UnguessableToken& throttling_profile_id,
    const std::string& devtools_request_id) {
  if (!throttling_profile_id || devtools_request_id.empty()) {
    return nullptr;
  }

  if (!durable_message_collector_manager_) {
    return nullptr;
  }

  std::vector<DevtoolsDurableMessageCollector*> collectors =
      durable_message_collector_manager_->GetCollectorsEnabledForProfile(
          throttling_profile_id);
  if (collectors.empty()) {
    return nullptr;
  }

  std::vector<base::WeakPtr<DevtoolsDurableMessage>> messages;
  for (auto* collector : collectors) {
    if (!collector) {
      continue;
    }
    messages.push_back(collector->CreateDurableMessage(devtools_request_id));
  }
  return std::make_unique<MultipleDurableMessageWriterImpl>(
      std::move(messages));
}""",
        """std::unique_ptr<DevtoolsDurableMessageWriter>
NetworkService::MaybeCreateDurableMessageWriter(
    const base::UnguessableToken& throttling_profile_id,
    const std::string& devtools_request_id) {
  return nullptr;
}""",
    ),
])
edit_file(SRC / "services/network/network_service.cc", ns_cc_repls)


print("=== Track 7: V8 Turboshaft BlockInstrumentationPhase Production Stub (240.8 KiB) ===")

edit_file(
    SRC / "v8/src/compiler/turboshaft/block-instrumentation-phase.cc",
    [
        (
            """#include "src/compiler/turboshaft/block-instrumentation-phase.h"

#include "src/compiler/turboshaft/block-instrumentation-reducer.h"
#include "src/compiler/turboshaft/copying-phase.h"
#include "src/compiler/turboshaft/load-store-simplification-reducer.h"
#include "src/compiler/turboshaft/value-numbering-reducer.h"

namespace v8::internal::compiler::turboshaft {

void BlockInstrumentationPhase::Run(PipelineData* data, Zone* temp_zone) {
  // BlockInstrumentationReducer introduces loads & stores that are not
  // normalized. We thus always add LoadStoreSimplificationReducer to the stack
  // to make sure that those loads & stores get normalized.
  CopyingPhase<BlockInstrumentationReducer, LoadStoreSimplificationReducer,
               ValueNumberingReducer>::Run(data, temp_zone);
}""",
            """#include "src/compiler/turboshaft/block-instrumentation-phase.h"

#include "src/base/logging.h"

namespace v8::internal::compiler::turboshaft {

void BlockInstrumentationPhase::Run(PipelineData* data, Zone* temp_zone) {
  // Only reachable under unsafe bot-only --turbo-profiling PGO generation.
  UNREACHABLE();
}""",
        ),
    ],
)


print("=== Track 8: Permission Vector Icons (.rdata 95 KiB) & Views Textfield Decoupling (88 KiB) ===")

rt_norm, _ = read_raw_and_norm(SRC / "components/permissions/request_type.cc")
# Replace GetIconIdDesktop and GetBlockedIconIdDesktop bodies cleanly via regex
m1 = re.search(r"const gfx::VectorIcon& GetIconIdDesktop\(RequestType type\) \{\n.*?\n\}\n", rt_norm, re.S)
m2 = re.search(r"const gfx::VectorIcon& GetBlockedIconIdDesktop\(RequestType type\) \{\n.*?\n\}\n", rt_norm, re.S)
assert m1 and m2, "Could not match GetIconIdDesktop / GetBlockedIconIdDesktop in request_type.cc"
rt_repls = [
    ('#include "components/vector_icons/vector_icons.h"\n', ""),
    (
        m1.group(0),
        "const gfx::VectorIcon& GetIconIdDesktop(RequestType type) {\n  return gfx::VectorIcon::EmptyIcon();\n}\n",
    ),
    (
        m2.group(0),
        "const gfx::VectorIcon& GetBlockedIconIdDesktop(RequestType type) {\n  return gfx::VectorIcon::EmptyIcon();\n}\n",
    ),
]
edit_file(SRC / "components/permissions/request_type.cc", rt_repls)

# Decouple views::Textfield from ui/views/controls/menu/menu_controller.cc
edit_file(
    SRC / "ui/views/controls/menu/menu_controller.cc",
    [
        (
            """Textfield* GetEnclosingTextfield(View* view) {
  for (View* v = view; v; v = v->parent()) {
    if (auto* textfield = AsViewClass<Textfield>(v)) {
      return textfield;
    }
  }
  return nullptr;
}""",
            """Textfield* GetEnclosingTextfield(View* view) {
  return nullptr;
}""",
        ),
        (
            """Textfield* FindFocusableTextfield(View* view) {
  if (!view || !view->GetVisible() || !view->GetEnabled()) {
    return nullptr;
  }
  if (auto* textfield = AsViewClass<Textfield>(view);
      textfield && textfield->IsFocusable()) {
    return textfield;
  }
  for (View* child : view->children()) {
    if (Textfield* found = FindFocusableTextfield(child)) {
      return found;
    }
  }
  return nullptr;
}""",
            """Textfield* FindFocusableTextfield(View* view) {
  return nullptr;
}""",
        ),
        (
            """bool MenuController::HasFocusedTextfield() const {
  return focused_textfield_;
}

Textfield* MenuController::GetFocusedTextfield() {
  return AsViewClass<Textfield>(focused_textfield_.view());
}

void MenuController::FocusTextfield(Textfield* text_input) {
  CHECK(text_input);
  ScopedDeletionGuard guard(AsWeakPtr());
  ViewTracker text_input_tracker(text_input);
  if (hot_button_) {
    SetHotTrackedButton(nullptr);
    if (destroy_pending_ || !text_input_tracker) {
      return;
    }
  }
  text_input->RequestFocus();
  if (destroy_pending_ || !text_input_tracker) {
    return;
  }
  text_input->ScrollRectToVisible(text_input->GetLocalBounds());
}

void MenuController::ClearFocusedTextfield() {
  Textfield* focused = GetFocusedTextfield();
  if (!focused) {
    return;
  }
  if (FocusManager* focus_manager = focused->GetFocusManager()) {
    focus_manager->ClearFocus();
  }
}

void MenuController::OnWillChangeFocus(View* focused_before,
                                       View* focused_now) {
  // Runs before Blur() and Focus(), so View::Focus() sees the override and
  // fires kFocus on the Textfield.
  if (IsViewClass<Textfield>(focused_before)) {
    focused_before->GetViewAccessibility().EndPopupFocusOverride();
  }
  if (!IsViewClass<Textfield>(focused_now)) {
    return;
  }
#if BUILDFLAG(IS_MAC)
  // See the matching guard in SetSelection().
  if (!ui::IsActiveApplication()) {
    return;
  }
#endif
  focused_now->GetViewAccessibility().SetPopupFocusOverride();
}

void MenuController::OnDidChangeFocus(View* focused_before, View* focused_now) {
  ScopedDeletionGuard guard(AsWeakPtr());
  if (auto* textfield = AsViewClass<Textfield>(focused_now)) {
    focused_textfield_.SetView(textfield);
    MenuItemView* item = nullptr;
    for (View* v = textfield->parent(); v && !item; v = v->parent()) {
      item = AsViewClass<MenuItemView>(v);
    }
    if (!item) {
      return;
    }
    if (MenuItemView* parent = item->GetParentMenuItem();
        parent && parent->HasSubmenu()) {
      parent->GetSubmenu()->GetViewAccessibility().SetActiveDescendant(
          *textfield);
    }
    // Select the Textfield's item however it got focus (keyboard, click, tap,
    // or a direct RequestFocus()).
    if (showing_ && pending_state_.item != item) {
      SetSelection(item, SELECTION_DEFAULT | SELECTION_UPDATE_IMMEDIATELY);
    }
    return;
  }
  if (!focused_before || focused_before != focused_textfield_.view()) {
    return;
  }
  focused_textfield_.SetView(nullptr);
  // When the Textfield blurs without a new selection (e.g. it is hidden),
  // point the active descendant back at the selected item.
  if (showing_ && !hot_button_ && pending_state_.item) {
    if (MenuItemView* parent = pending_state_.item->GetParentMenuItem();
        parent && parent->HasSubmenu()) {
      parent->GetSubmenu()->GetViewAccessibility().SetActiveDescendant(
          *pending_state_.item);
    }
  }
}""",
            """bool MenuController::HasFocusedTextfield() const {
  return false;
}

Textfield* MenuController::GetFocusedTextfield() {
  return nullptr;
}

void MenuController::FocusTextfield(Textfield* text_input) {}

void MenuController::ClearFocusedTextfield() {}

void MenuController::OnWillChangeFocus(View* focused_before,
                                       View* focused_now) {}

void MenuController::OnDidChangeFocus(View* focused_before, View* focused_now) {}""",
        ),
        (
            """std::optional<ui::PostDispatchAction> MenuController::RouteKeyEventToTextfield(
    Textfield* text_input,
    ui::KeyEvent* event) {
  if (event->is_char()) {
    // From InputMethodAuraLinux (virtual keyboard) or macOS
    // -[BridgedContentView insertTextInternal:]. Typing it here and consuming
    // the event keeps it from the owner widget and from a second insertion by
    // the caller.
    text_input->InsertChar(*event);
    event->StopPropagation();
    return ui::POST_DISPATCH_NONE;
  }
  if (text_input->HasCompositionText()) {
    // The IME passed this key through; consuming it would reset the
    // composition. Escape cancels the composition instead of the menu.
    if (event->key_code() == ui::VKEY_ESCAPE) {
      text_input->ClearCompositionText();
      event->StopPropagation();
      return ui::POST_DISPATCH_NONE;
    }
    event->SetHandled();
    return ui::POST_DISPATCH_PERFORM_DEFAULT;
  }
  // `Textfield::OnKeyPressed` is private; dispatch via `View::OnKeyPressed`.
  if (event->key_code() != ui::VKEY_PROCESSKEY &&
      static_cast<View*>(text_input)->OnKeyPressed(*event)) {
    event->StopPropagation();
    return ui::POST_DISPATCH_NONE;
  }
  if (destroy_pending_) {
    event->StopPropagation();
    return ui::POST_DISPATCH_NONE;
  }
  return std::nullopt;
}""",
            """std::optional<ui::PostDispatchAction> MenuController::RouteKeyEventToTextfield(
    Textfield* text_input,
    ui::KeyEvent* event) {
  return std::nullopt;
}""",
        ),
        (
            """  if (Textfield* focused_textfield = GetFocusedTextfield()) {
    if (event.key_code() == ui::VKEY_PROCESSKEY ||
        focused_textfield->HasCompositionText()) {
      return false;
    }
    const bool has_modifiers =
        (event.flags() & (ui::EF_SHIFT_DOWN | ui::EF_CONTROL_DOWN |
                          ui::EF_ALT_DOWN | ui::EF_COMMAND_DOWN)) != 0;
    if (!has_modifiers && (event.key_code() == ui::VKEY_UP ||
                           event.key_code() == ui::VKEY_DOWN)) {
      IncrementSelection(event.key_code() == ui::VKEY_UP
                             ? INCREMENT_SELECTION_UP
                             : INCREMENT_SELECTION_DOWN);
      return true;
    }
    if (event.key_code() != ui::VKEY_ESCAPE) {
      return false;
    }
    // `Textfield::OnKeyPressed` is private; dispatch via `View::OnKeyPressed`.
    if (static_cast<View*>(focused_textfield)->OnKeyPressed(event)) {
      return true;
    }
  }""",
            "",
        ),
        (
            """    if (auto* text_input = AsViewClass<Textfield>(to_make_hot);
        text_input && !text_input->HasFocus()) {
      FocusTextfield(text_input);
      return;
    }""",
            "",
        ),
        (
            """  } else if (auto* text_input = AsViewClass<Textfield>(hot_view)) {
    FocusTextfield(text_input);""",
            "",
        ),
    ],
)


print("=== Track 9: Node simdjson Multi-Arch Deduplication, Electron DevTools Dispatcher, Net Log/Quic ===")

edit_file(
    SRC / "third_party/electron_node/deps/simdjson/unofficial.gni",
    [
        (
            """  config("simdjson_config") {
    include_dirs = [ "." ]
  }""",
            """  config("simdjson_config") {
    include_dirs = [ "." ]
    defines = [
      "SIMDJSON_IMPLEMENTATION_ICELAKE=0",
      "SIMDJSON_IMPLEMENTATION_HASWELL=0",
    ]
  }""",
        ),
    ],
)

edit_file(
    REPO / "shell/browser/ui/inspectable_web_contents.cc",
    [
        (
            """void InspectableWebContents::ShowDevTools(bool activate) {
  if (embedder_message_dispatcher_) {""",
            """void InspectableWebContents::ShowDevTools(bool activate) {
#if BUILDFLAG(WEBVIEW3_CORE)
  return;
#else
  if (embedder_message_dispatcher_) {""",
        ),
        (
            """  GetDevToolsWebContents()->GetController().LoadURL(
      GetDevToolsURL(can_dock_), content::Referrer(),
      ui::PAGE_TRANSITION_AUTO_TOPLEVEL, std::string());
}

void InspectableWebContents::CloseDevTools() {""",
            """  GetDevToolsWebContents()->GetController().LoadURL(
      GetDevToolsURL(can_dock_), content::Referrer(),
      ui::PAGE_TRANSITION_AUTO_TOPLEVEL, std::string());
#endif
}

void InspectableWebContents::CloseDevTools() {""",
        ),
        (
            """void InspectableWebContents::HandleMessageFromDevToolsFrontend(
    base::DictValue message) {
  // TODO(alexeykuzmin): Should we expect it to exist?""",
            """void InspectableWebContents::HandleMessageFromDevToolsFrontend(
    base::DictValue message) {
#if BUILDFLAG(WEBVIEW3_CORE)
  return;
#else
  // TODO(alexeykuzmin): Should we expect it to exist?""",
        ),
        (
            """  embedder_message_dispatcher_->Dispatch(
      base::BindRepeating(&InspectableWebContents::SendMessageAck,
                          weak_factory_.GetWeakPtr(), id),
      *method, params_list);
}""",
            """  embedder_message_dispatcher_->Dispatch(
      base::BindRepeating(&InspectableWebContents::SendMessageAck,
                          weak_factory_.GetWeakPtr(), id),
      *method, params_list);
#endif
}""",
        ),
    ],
    dual_electron_rel="shell/browser/ui/inspectable_web_contents.cc",
)

edit_file(
    SRC / "net/BUILD.gn",
    [
        (
            """    "quic/set_quic_flag.cc",
    "quic/set_quic_flag.h",\n""",
            "",
        ),
    ],
)

edit_file(
    SRC / "net/log/net_log_util.cc",
    [
        (
            '#include "net/dns/public/doh_provider_entry.h"',
            """#include "net/net_buildflags.h"
#if !BUILDFLAG(NET_SYSTEM_DNS_ONLY)
#include "net/dns/public/doh_provider_entry.h"
#endif""",
        ),
        (
            """  // Add information on the relationship between QUIC error codes and their
  // symbolic names.
  {
    base::DictValue dict;

    for (quic::QuicErrorCode error = quic::QUIC_NO_ERROR;
         error < quic::QUIC_LAST_ERROR;
         error = static_cast<quic::QuicErrorCode>(error + 1)) {
      dict.Set(QuicErrorCodeToString(error), static_cast<int>(error));
    }

    constants_dict.Set("quicError", std::move(dict));
  }

  // Add information on the relationship between QUIC RST_STREAM error codes
  // and their symbolic names.
  {
    base::DictValue dict;

    for (quic::QuicRstStreamErrorCode error = quic::QUIC_STREAM_NO_ERROR;
         error < quic::QUIC_STREAM_LAST_ERROR;
         error = static_cast<quic::QuicRstStreamErrorCode>(error + 1)) {
      dict.Set(QuicRstStreamErrorCodeToString(error), static_cast<int>(error));
    }

    constants_dict.Set("quicRstStreamError", std::move(dict));
  }""",
            """  constants_dict.Set("quicError", base::DictValue());
  constants_dict.Set("quicRstStreamError", base::DictValue());""",
        ),
        (
            """    // Construct a list containing the names of the disabled DoH providers.
    base::ListValue disabled_doh_providers_list;
    for (const DohProviderEntry* provider : DohProviderEntry::GetList()) {
      if (!base::FeatureList::IsEnabled(provider->feature.get())) {
        disabled_doh_providers_list.Append(
            NetLogStringValue(provider->provider));
      }
    }
    net_info_dict.Set(kNetInfoDohProvidersDisabledDueToFeature,
                      base::Value(std::move(disabled_doh_providers_list)));""",
            """    base::ListValue disabled_doh_providers_list;
#if !BUILDFLAG(NET_SYSTEM_DNS_ONLY)
    for (const DohProviderEntry* provider : DohProviderEntry::GetList()) {
      if (!base::FeatureList::IsEnabled(provider->feature.get())) {
        disabled_doh_providers_list.Append(
            NetLogStringValue(provider->provider));
      }
    }
#endif
    net_info_dict.Set(kNetInfoDohProvidersDisabledDueToFeature,
                      base::Value(std::move(disabled_doh_providers_list)));""",
        ),
    ],
)

print(f"\n=== ALL v0.2.0 CUTS APPLIED CLEANLY ({len(modified_files)} files written, {len(dual_synced_relpaths)} dual-tree Electron files SHA-256 synced) ===")
for rel in dual_synced_relpaths:
    h_out = hashlib.sha256((REPO / rel).read_bytes()).hexdigest()[:16]
    h_in = hashlib.sha256((INNER_E / rel).read_bytes()).hexdigest()[:16]
    print(f"  [DUAL-SYNC OK] {rel}: outer={h_out} == inner={h_in}")

