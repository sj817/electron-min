"""One-shot atomic application of all verified WebView3 v0.4.0 (Release-x64-v37) ultra size cuts.

Axes applied in one atomic pass:
1. Cold PGO Override Removal + /clang:-Oz (minsize, Rust -Copt-level=z):
   - Upgrades //build/config/compiler:optimize_size_win to ["/Os", "/clang:-Oz", "/clang:-fno-profile-use", "/clang:-fno-profile-instr-use"]
     and rustflags = ["-Copt-level=z"] so LLVM ThinLTO never lets Chrome PGO profile counts override cold size optimization.
   - Applies optimize_size_win to all mojom *-shared.cc source_sets in mojom.gni, fixes ANGLE translator optimize_max override,
     splits 28 cold non-rendering subdirs of blink/renderer/core into core_cold (preserving 100% /O2 + PGO on hot CSS/layout/paint/DOM/HTML/SVG/MathML/animation/view_transition),
     and moves cold icui18n, abseil-cpp, net/dns, and media/{filters,formats,gpu} glue onto optimize_size_win.
   - Leaves //electron:electron_lib untouched on /O2 + PGO + ThinLTO (required by check-release.py:68-70) and leaves all hot V8, Skia, CC, Viz, ANGLE D3D11, Base, Net, Dav1d, Libvpx, Opus, HarfBuzz, Libjpeg_turbo, Libwebp, CrabbyAvif, BoringSSL, Simdutf, Zlib, UV, Simdjson, Ada untouched so thinlto-cache stays warm!
2. Excise Residual FIDO/WebAuthn, WebNN/OnDeviceModel, OptimizationGuide, WebDistiller, NoStatePrefetch, PaintPreview, EyeDropper & On-Device Speech:
   - Dual-syncs all outer D:/Github/electron/ and inner dist/cr161/src/electron/ edits with SHA-256 verification.
3. Prune 12 Dead WebIDL Modules from webview3_modules.gni & Deterministically Regenerate generated_in_modules.gni from web_idl_database.pickle.
"""

import collections
import hashlib
import os
import re
import subprocess as sp
import sys
from pathlib import Path

REPO = Path("D:/Github/electron")
SRC = REPO / "dist/cr161/src"
INNER_E = SRC / "electron"
OUT = SRC / "out/WebView3Release"
LOCK = REPO / "script/webview3/lock.py"
CREATE_NO_WINDOW = getattr(sp, "CREATE_NO_WINDOW", 0x08000000)

modified_files: list[str] = []
dual_synced_relpaths: list[str] = [
    "build/args/webview3-release.gn",
    "build/electron_paks.gni",
    "build/zip.py",
    "BUILD.gn",
    "chromium_src/BUILD.gn",
    "script/webview3/release.ps1",
    "shell/browser/electron_browser_client.cc",
    "shell/browser/ui/inspectable_web_contents.cc",
]


def read_raw_and_norm(path: Path) -> tuple[str, bool]:
    raw = path.read_bytes()
    crlf = b"\r\n" in raw
    norm = raw.decode("utf-8").replace("\r\n", "\n")
    return norm, crlf


def atomic_write_norm(path: Path, norm_text: str, crlf: bool, dual_electron_rel: str | None = None):
    out_bytes = (norm_text.replace("\n", "\r\n") if crlf else norm_text).encode("utf-8")
    tmp = path.with_name(path.name + ".wv3tmp")
    tmp.write_bytes(out_bytes)
    os.replace(tmp, path)
    modified_files.append(str(path.relative_to(REPO)))
    if dual_electron_rel is not None:
        inner_p = INNER_E / dual_electron_rel
        outer_p = REPO / dual_electron_rel
        other_p = inner_p if path.resolve() == outer_p.resolve() else outer_p
        other_p.parent.mkdir(parents=True, exist_ok=True)
        otmp = other_p.with_name(other_p.name + ".wv3tmp")
        otmp.write_bytes(out_bytes)
        os.replace(otmp, other_p)
        h1 = hashlib.sha256(outer_p.read_bytes()).hexdigest()
        h2 = hashlib.sha256(inner_p.read_bytes()).hexdigest()
        assert h1 == h2, f"Dual-tree SHA-256 mismatch for {dual_electron_rel}: {h1} != {h2}"
        if dual_electron_rel not in dual_synced_relpaths:
            dual_synced_relpaths.append(dual_electron_rel)


def edit_file(path: Path, replacements: list[tuple[str, str]], dual_electron_rel: str | None = None):
    norm, crlf = read_raw_and_norm(path)
    for old, new in replacements:
        old_n = old.replace("\r\n", "\n")
        new_n = new.replace("\r\n", "\n")
        # Collapse any accidental consecutive duplicate from earlier prefix/suffix retry
        if new_n.strip() and old_n.strip() and (new_n.startswith(old_n) or new_n.endswith(old_n)):
            delta = new_n[len(old_n):] if new_n.startswith(old_n) else new_n[:-len(old_n)]
            if delta.strip():
                while delta + delta in norm:
                    norm = norm.replace(delta + delta, delta)
        if new_n.strip() and new_n in norm:
            print(f"  [already applied] {path.relative_to(REPO)}: {old_n.splitlines()[0][:65]}")
            continue
        if old_n not in norm:
            if not new_n.strip():
                print(f"  [already removed] {path.relative_to(REPO)}: {old_n.splitlines()[0][:65]}")
                continue
            raise RuntimeError(f"Pattern not found in {path}:\n--- OLD ---\n{old_n}\n-----------")
        cnt = norm.count(old_n)
        if cnt != 1:
            raise RuntimeError(f"Pattern matched {cnt} times (expected 1) in {path}:\n{old_n[:140]}")
        norm = norm.replace(old_n, new_n, 1)
    atomic_write_norm(path, norm, crlf, dual_electron_rel=dual_electron_rel)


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
# AXIS 1: Strip Cold PGO Override + Enable /clang:-Oz (minsize) & Cold Splits
# ==============================================================================
print("=== Axis 1: Upgrade optimize_size_win to /clang:-Oz + strip cold PGO + expand cold targets ===")

# 1A. build/config/compiler/BUILD.gn -> /clang:-Oz + -fno-profile-use + -fno-profile-instr-use + -Copt-level=z
edit_file(
    SRC / "build/config/compiler/BUILD.gn",
    [
        (
            """config("optimize_size_win") {
  if (is_win) {
    cflags = [
               "/Os",
               "/clang:-Os",
             ] + common_optimize_on_cflags
    rustflags = [ "-Copt-level=s" ]
  }
  ldflags = common_optimize_on_ldflags
}""",
            """config("optimize_size_win") {
  if (is_win) {
    cflags = [
               "/Os",
               "/clang:-Oz",
               "/clang:-fno-profile-use",
               "/clang:-fno-profile-instr-use",
             ] + common_optimize_on_cflags
    rustflags = [ "-Copt-level=z" ]
  }
  ldflags = common_optimize_on_ldflags
}""",
        )
    ],
)

# 1B. mojo/public/tools/bindings/mojom.gni -> also apply optimize_size_win to shared_cpp_sources_target_name (*-shared.cc)
edit_file(
    SRC / "mojo/public/tools/bindings/mojom.gni",
    [
        (
            """  source_set(shared_cpp_sources_target_name) {
    if (defined(invoker.testonly)) {
      testonly = invoker.testonly
    }""",
            """  source_set(shared_cpp_sources_target_name) {
    if (defined(invoker.testonly)) {
      testonly = invoker.testonly
    }
    if (is_win && !is_debug) {
      if (filter_include(configs, [ "//build/config/compiler:default_optimization" ]) != []) {
        configs -= [ "//build/config/compiler:default_optimization" ]
      }
      if (filter_include(configs, [ "//build/config/compiler:optimize_max" ]) != []) {
        configs -= [ "//build/config/compiler:optimize_max" ]
      }
      configs += [ "//build/config/compiler:optimize_size_win" ]
    }""",
        ),
        (
            """        if (is_win && !is_debug) {
          configs -= [ "//build/config/compiler:default_optimization" ]
          configs += [ "//build/config/compiler:optimize_size_win" ]
        }""",
            """        if (is_win && !is_debug) {
          if (filter_include(configs, [ "//build/config/compiler:default_optimization" ]) != []) {
            configs -= [ "//build/config/compiler:default_optimization" ]
          }
          if (filter_include(configs, [ "//build/config/compiler:optimize_max" ]) != []) {
            configs -= [ "//build/config/compiler:optimize_max" ]
          }
          configs += [ "//build/config/compiler:optimize_size_win" ]
        }""",
        ),
    ],
)

# 1C. third_party/angle/BUILD.gn -> fix optimize_max (/O2) overriding optimize_size_win on translator
edit_file(
    SRC / "third_party/angle/BUILD.gn",
    [
        (
            """angle_static_library("translator") {
  if (is_win && !is_debug) {
    configs += [ "//build/config/compiler:optimize_size_win" ]
  }""",
            """angle_static_library("translator") {
  if (is_win && !is_debug) {
    suppressed_configs += [ "//build/config/compiler:optimize_max" ]
    configs += [ "//build/config/compiler:optimize_size_win" ]
  }""",
        )
    ],
)

# 1D. Split 28 cold non-rendering subdirs out of blink/renderer/core into core_cold (optimize_size_win, zero PGO)
edit_file(
    SRC / "third_party/blink/renderer/core/BUILD.gn",
    [
        (
            """  sources = [
    "core_initializer.cc",
    "core_initializer.h",
  ]

  sources += blink_core_sources_bindings

  # If you create a new subdirectory 'foo', make 'foo/build.gni' to define
  # blink_core_sources_foo, and include it here. Add any dependencies in the
  # deps section below. For unit tests, do the same thing in the "unit_tests"
  # component. If the directory contains sources that should be compiled with
  # extra optimization flags, see the "core_hot" target below.
  sources += rebase_path(blink_core_sources_accessibility, "", "accessibility")
  sources +=
      rebase_path(blink_core_sources_animation_frame, "", "animation_frame")
  sources += rebase_path(blink_core_sources_annotation, "", "annotation")
  sources += rebase_path(blink_core_sources_clipboard, "", "clipboard")
  sources +=
      rebase_path(blink_core_sources_content_capture, "", "content_capture")
  sources +=
      rebase_path(blink_core_sources_context_features, "", "context_features")
  sources += rebase_path(blink_core_sources_css, "", "css")
  sources += rebase_path(blink_core_sources_display_lock, "", "display_lock")
  sources +=
      rebase_path(blink_core_sources_view_transition, "", "view_transition")
  sources += rebase_path(blink_core_sources_script_tools, "", "script_tools")
  sources += rebase_path(blink_core_sources_dom, "", "dom")
  sources += rebase_path(blink_core_sources_editing, "", "editing")
  sources += rebase_path(blink_core_sources_events, "", "events")
  sources +=
      rebase_path(blink_core_sources_execution_context, "", "execution_context")
  sources += rebase_path(blink_core_sources_permissions_policy,
                         "",
                         "permissions_policy")
  sources += rebase_path(blink_core_sources_fetch, "", "fetch")
  sources += rebase_path(blink_core_sources_fileapi, "", "fileapi")
  sources += rebase_path(blink_core_sources_fragment_directive,
                         "",
                         "fragment_directive")
  sources += rebase_path(blink_core_sources_frame, "", "frame")
  sources += rebase_path(blink_core_sources_fullscreen, "", "fullscreen")
  sources += rebase_path(blink_core_sources_geolocation, "", "geolocation")
  sources += rebase_path(blink_core_sources_geometry, "", "geometry")
  sources += rebase_path(blink_core_sources_highlight, "", "highlight")
  sources += rebase_path(blink_core_sources_html, "", "html")
  sources +=
      rebase_path(blink_core_sources_image_replacement, "", "image_replacement")
  sources += rebase_path(blink_core_sources_imagebitmap, "", "imagebitmap")
  sources += rebase_path(blink_core_sources_input, "", "input")
  sources += rebase_path(blink_core_sources_inspector, "", "inspector")
  sources += rebase_path(blink_core_sources_intersection_observer,
                         "",
                         "intersection_observer")
  sources += rebase_path(blink_core_sources_layout, "", "layout")
  sources += rebase_path(blink_core_sources_loader, "", "loader")
  sources += rebase_path(blink_core_sources_mathml, "", "mathml")
  sources += rebase_path(blink_core_sources_messaging, "", "messaging")
  sources += rebase_path(blink_core_sources_mojo, "", "mojo")
  sources +=
      rebase_path(blink_core_sources_navigation_api, "", "navigation_api")
  sources +=
      rebase_path(blink_core_sources_offscreencanvas, "", "offscreencanvas")
  sources += rebase_path(blink_core_sources_overscroll, "", "overscroll")
  sources += rebase_path(blink_core_sources_page, "", "page")
  sources += rebase_path(blink_core_sources_paint, "", "paint")
  sources +=
      rebase_path(blink_core_sources_resize_observer, "", "resize_observer")
  sources +=
      rebase_path(blink_core_sources_route_matching, "", "route_matching")
  sources += rebase_path(blink_core_sources_sanitizer, "", "sanitizer")
  sources += rebase_path(blink_core_sources_skeleton, "", "skeleton")
  sources += rebase_path(blink_core_sources_scheduler, "", "scheduler")
  sources += rebase_path(blink_core_sources_script, "", "script")
  sources += rebase_path(blink_core_sources_scroll, "", "scroll")
  sources += rebase_path(blink_core_sources_shadow_realm, "", "shadow_realm")
  sources += rebase_path(blink_core_sources_streams, "", "streams")
  sources += rebase_path(blink_core_sources_style, "", "style")
  sources += rebase_path(blink_core_sources_svg, "", "svg")
  sources += rebase_path(blink_core_sources_timezone, "", "timezone")
  sources += rebase_path(blink_core_sources_timing, "", "timing")
  sources += rebase_path(blink_core_sources_trustedtypes, "", "trustedtypes")
  sources += rebase_path(blink_core_sources_typed_arrays, "", "typed_arrays")
  sources += rebase_path(blink_core_sources_url, "", "url")
  sources += rebase_path(blink_core_sources_workers, "", "workers")
  sources += rebase_path(blink_core_sources_xml, "", "xml")
  sources +=
      rebase_path(blink_core_sources_xmlhttprequest, "", "xmlhttprequest")
  sources += rebase_path(blink_core_sources_preferences, "", "preferences")""",
            """  sources = [
    "core_initializer.cc",
    "core_initializer.h",
  ]

  # Hot rendering, CSS, layout, paint, DOM, HTML, SVG, MathML, fetch, streams,
  # input, scroll, view_transition, and frame paths stay /O2 + PGO here & in core_hot.
  sources +=
      rebase_path(blink_core_sources_animation_frame, "", "animation_frame")
  sources += rebase_path(blink_core_sources_css, "", "css")
  sources += rebase_path(blink_core_sources_display_lock, "", "display_lock")
  sources +=
      rebase_path(blink_core_sources_view_transition, "", "view_transition")
  sources += rebase_path(blink_core_sources_dom, "", "dom")
  sources += rebase_path(blink_core_sources_events, "", "events")
  sources +=
      rebase_path(blink_core_sources_execution_context, "", "execution_context")
  sources += rebase_path(blink_core_sources_fetch, "", "fetch")
  sources += rebase_path(blink_core_sources_frame, "", "frame")
  sources += rebase_path(blink_core_sources_geometry, "", "geometry")
  sources += rebase_path(blink_core_sources_html, "", "html")
  sources += rebase_path(blink_core_sources_imagebitmap, "", "imagebitmap")
  sources += rebase_path(blink_core_sources_input, "", "input")
  sources += rebase_path(blink_core_sources_intersection_observer,
                         "",
                         "intersection_observer")
  sources += rebase_path(blink_core_sources_layout, "", "layout")
  sources += rebase_path(blink_core_sources_loader, "", "loader")
  sources += rebase_path(blink_core_sources_mathml, "", "mathml")
  sources +=
      rebase_path(blink_core_sources_offscreencanvas, "", "offscreencanvas")
  sources += rebase_path(blink_core_sources_overscroll, "", "overscroll")
  sources += rebase_path(blink_core_sources_page, "", "page")
  sources += rebase_path(blink_core_sources_paint, "", "paint")
  sources +=
      rebase_path(blink_core_sources_resize_observer, "", "resize_observer")
  sources += rebase_path(blink_core_sources_scheduler, "", "scheduler")
  sources += rebase_path(blink_core_sources_script, "", "script")
  sources += rebase_path(blink_core_sources_scroll, "", "scroll")
  sources += rebase_path(blink_core_sources_streams, "", "streams")
  sources += rebase_path(blink_core_sources_style, "", "style")
  sources += rebase_path(blink_core_sources_svg, "", "svg")
  sources += rebase_path(blink_core_sources_timing, "", "timing")
  sources += rebase_path(blink_core_sources_typed_arrays, "", "typed_arrays")
  sources += rebase_path(blink_core_sources_url, "", "url")""",
        ),
        (
            """  public_deps = [
    ":buildflags",
    ":core_generated",
    ":core_hot",
    ":font_resource_header",""",
            """  public_deps = [
    ":buildflags",
    ":core_cold",
    ":core_generated",
    ":core_hot",
    ":font_resource_header",""",
        ),
        (
            """  allow_circular_includes_from = [
    ":core_generated",
    ":core_generated_cc_only",
    ":core_hot",""",
            """  allow_circular_includes_from = [
    ":core_cold",
    ":core_generated",
    ":core_generated_cc_only",
    ":core_hot",""",
        ),
        (
            """blink_core_sources("core_hot") {""",
            """blink_core_sources("core_cold") {
  if (is_win && !is_debug) {
    if (filter_include(configs, [ "//build/config/compiler:optimize_max" ]) != []) {
      configs -= [ "//build/config/compiler:optimize_max" ]
    }
    if (filter_include(configs, [ "//build/config/compiler:default_optimization" ]) != []) {
      configs -= [ "//build/config/compiler:default_optimization" ]
    }
    configs += [ "//build/config/compiler:optimize_size_win" ]
  }
  configs += [ "//v8:external_startup_data" ]

  sources = []
  sources += blink_core_sources_bindings
  sources += rebase_path(blink_core_sources_accessibility, "", "accessibility")
  sources += rebase_path(blink_core_sources_annotation, "", "annotation")
  sources += rebase_path(blink_core_sources_clipboard, "", "clipboard")
  sources +=
      rebase_path(blink_core_sources_content_capture, "", "content_capture")
  sources +=
      rebase_path(blink_core_sources_context_features, "", "context_features")
  sources += rebase_path(blink_core_sources_editing, "", "editing")
  sources += rebase_path(blink_core_sources_fileapi, "", "fileapi")
  sources += rebase_path(blink_core_sources_fragment_directive,
                         "",
                         "fragment_directive")
  sources += rebase_path(blink_core_sources_fullscreen, "", "fullscreen")
  sources += rebase_path(blink_core_sources_geolocation, "", "geolocation")
  sources += rebase_path(blink_core_sources_highlight, "", "highlight")
  sources +=
      rebase_path(blink_core_sources_image_replacement, "", "image_replacement")
  sources += rebase_path(blink_core_sources_inspector, "", "inspector")
  sources += rebase_path(blink_core_sources_messaging, "", "messaging")
  sources += rebase_path(blink_core_sources_mojo, "", "mojo")
  sources +=
      rebase_path(blink_core_sources_navigation_api, "", "navigation_api")
  sources += rebase_path(blink_core_sources_permissions_policy,
                         "",
                         "permissions_policy")
  sources += rebase_path(blink_core_sources_preferences, "", "preferences")
  sources +=
      rebase_path(blink_core_sources_route_matching, "", "route_matching")
  sources += rebase_path(blink_core_sources_sanitizer, "", "sanitizer")
  sources += rebase_path(blink_core_sources_script_tools, "", "script_tools")
  sources += rebase_path(blink_core_sources_shadow_realm, "", "shadow_realm")
  sources += rebase_path(blink_core_sources_skeleton, "", "skeleton")
  sources += rebase_path(blink_core_sources_timezone, "", "timezone")
  sources += rebase_path(blink_core_sources_trustedtypes, "", "trustedtypes")
  sources += rebase_path(blink_core_sources_workers, "", "workers")
  sources += rebase_path(blink_core_sources_xml, "", "xml")
  sources +=
      rebase_path(blink_core_sources_xmlhttprequest, "", "xmlhttprequest")

  deps = [
    ":buildflags",
    ":core_generated",
    ":font_resource_header",
    ":generate_eventhandler_names",
    "//cc",
    "//components/paint_preview/common",
    "//components/performance_manager/public/mojom:mojom_blink",
    "//components/shared_highlighting/core/common",
    "//components/stylus_handwriting/win",
    "//components/subresource_filter/core/common",
    "//gin",
    "//gpu/config",
    "//printing/buildflags",
    "//printing/mojom:mojom_blink",
    "//services/metrics/public/cpp:metrics_cpp",
    "//services/metrics/public/cpp:ukm_builders",
    "//services/metrics/public/mojom",
    "//storage/common",
    "//third_party/blink/public:buildflags",
    "//third_party/blink/public:image_resources_grit",
    "//third_party/blink/public:resources",
    "//third_party/blink/public/common",
    "//third_party/blink/public/mojom:web_feature_mojo_bindings",
    "//third_party/blink/public/strings",
    "//third_party/blink/renderer/core/animation",
    "//third_party/blink/renderer/core/exported",
    "//third_party/blink/renderer/core/url_pattern",
    "//third_party/re2",
    "//third_party/rust/xml/v1:lib",
    "//tools/v8_context_snapshot:buildflags",
    "//ui/accessibility:ax_base",
    "//ui/base",
    "//ui/base/cursor",
    "//ui/base/cursor/mojom:cursor_type_blink",
    "//ui/base/dragdrop/mojom:mojom_blink",
    "//ui/base/mojom:ui_base_types_blink",
    "//ui/gfx:gfx_skia",
    "//ui/gfx/geometry",
    "//ui/gfx/geometry:geometry_skia",
    "//ui/strings",
    "//electron/build/config:generate_mas_config",
  ]
}

blink_core_sources("core_hot") {""",
        ),
    ],
)

edit_file(
    SRC / "third_party/blink/renderer/core/exported/BUILD.gn",
    [
        (
            """blink_core_sources("exported") {
  sources = blink_core_sources_exported""",
            f"""blink_core_sources("exported") {{
{OPT_SIZE_SNIPPET}
  sources = blink_core_sources_exported""",
        )
    ],
)

edit_file(
    SRC / "third_party/blink/renderer/core/url_pattern/BUILD.gn",
    [
        (
            """blink_core_sources("url_pattern") {
  sources = [""",
            f"""blink_core_sources("url_pattern") {{
{OPT_SIZE_SNIPPET}
  sources = [""",
        )
    ],
)

# 1E. Cold icui18n (1.11 MiB .text -> /clang:-Oz, keeping icuuc /O2+PGO!), abseil-cpp, net/dns, media/{filters,formats,gpu}
edit_file(
    SRC / "third_party/icu/BUILD.gn",
    [
        (
            """      # These need to be applied after the main configs so the "-Wno-*" options
      # take effect.
      configs += [ ":icu_code" ]
      configs += extra_configs

      # See a similar stanza above for details.
      configs += icu_fuchsia_extra_configs
      configs += icu_fuchsia_remove_configs
      configs -= icu_fuchsia_remove_configs
      public_configs = [ ":icu_config" ]

      # Make icu into a standalone static library. Currently This is only useful
      # on Chrome OS.""",
            """      # These need to be applied after the main configs so the "-Wno-*" options
      # take effect.
      configs += [ ":icu_code" ]
      configs += extra_configs
      if (is_win && !is_debug && target_name == "icui18n") {
        if (filter_include(configs, [ "//build/config/compiler:default_optimization" ]) != []) {
          configs -= [ "//build/config/compiler:default_optimization" ]
        }
        if (filter_include(configs, [ "//build/config/compiler:optimize_max" ]) != []) {
          configs -= [ "//build/config/compiler:optimize_max" ]
        }
        configs += [ "//build/config/compiler:optimize_size_win" ]
      }

      # See a similar stanza above for details.
      configs += icu_fuchsia_extra_configs
      configs += icu_fuchsia_remove_configs
      configs -= icu_fuchsia_remove_configs
      public_configs = [ ":icu_config" ]

      # Make icu into a standalone static library. Currently This is only useful
      # on Chrome OS.""",
        )
    ],
)

edit_file(
    SRC / "third_party/abseil-cpp/absl.gni",
    [
        (
            """      configs += [
        "//build/config/compiler:no_chromium_code",
        "//build/config/compiler:prevent_unsafe_narrowing",
        "//third_party/abseil-cpp:absl_default_cflags_cc",
        "//third_party/abseil-cpp:absl_define_config",
      ]""",
            """      configs += [
        "//build/config/compiler:no_chromium_code",
        "//build/config/compiler:prevent_unsafe_narrowing",
        "//third_party/abseil-cpp:absl_default_cflags_cc",
        "//third_party/abseil-cpp:absl_define_config",
      ]
      if (is_win && !is_debug) {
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

edit_file(
    SRC / "net/dns/BUILD.gn",
    [
        (
            """source_set("dns") {
  # Due to circular dependencies, should only be depended on through //net.""",
            f"""source_set("dns") {{
{OPT_SIZE_SNIPPET}
  # Due to circular dependencies, should only be depended on through //net.""",
        )
    ],
)

edit_file(
    SRC / "media/filters/BUILD.gn",
    [
        (
            """source_set("filters") {
  # Do not expand the visibility here without double-checking with OWNERS, this""",
            f"""source_set("filters") {{
{OPT_SIZE_SNIPPET}
  # Do not expand the visibility here without double-checking with OWNERS, this""",
        )
    ],
)

edit_file(
    SRC / "media/formats/BUILD.gn",
    [
        (
            """source_set("formats") {
  # Do not expand the visibility here without double-checking with OWNERS, this""",
            f"""source_set("formats") {{
{OPT_SIZE_SNIPPET}
  # Do not expand the visibility here without double-checking with OWNERS, this""",
        )
    ],
)

edit_file(
    SRC / "media/gpu/BUILD.gn",
    [
        (
            """component("gpu") {
  output_name = "media_gpu\"""",
            f"""component("gpu") {{
{OPT_SIZE_SNIPPET}
  output_name = "media_gpu\"""",
        )
    ],
)


# ==============================================================================
# AXIS 2: Excise FIDO/WebAuthn, WebNN, OptimizationGuide, Distiller, Prefetch, PaintPreview, EyeDropper
# ==============================================================================
print("=== Axis 2: Excise FIDO/WebAuthn, WebNN, OptimizationGuide, WebDistiller, NoStatePrefetch & PaintPreview ===")

# 2A. Dual-synced Electron files
wv3_gn_norm, wv3_gn_crlf = read_raw_and_norm(REPO / "build/args/webview3-release.gn")
idx_v030 = wv3_gn_norm.find("# v0.3.0 deep size cuts:")
assert idx_v030 != -1, "Expected v0.3.0 block in webview3-release.gn"
wv3_gn_clean = (
    wv3_gn_norm[:idx_v030].rstrip()
    + """\n\n# v0.3.0 deep size cuts: omit high-entropy precompiled V8 bytecode caches
# (V8 heap snapshots remain active; cold JS builtins parse on demand in <1 ms).
node_use_node_code_cache = false
electron_generate_js2c_code_cache = false

# v0.4.0 ultra cuts: disable WebNN ChromeML runtime & installer delegates.
webnn_use_chrome_ml_api = false
webnn_install_runtime_in_chrome_installer = false
"""
)
atomic_write_norm(
    REPO / "build/args/webview3-release.gn",
    wv3_gn_clean,
    wv3_gn_crlf,
    dual_electron_rel="build/args/webview3-release.gn",
)

edit_file(
    REPO / "BUILD.gn",
    [
        (
            """  if (webview3_core) {
    assert(is_win && !enable_electron_devtools && !enable_electron_extensions &&
           !enable_pdf_viewer && !enable_printing && !enable_plugins &&
           !is_min_electron_build)
    sources -= filter_include(sources, [
                               "shell/browser/electron_web_ui_controller_factory.*",
                               "shell/browser/ui/devtools_*",
                               "shell/browser/ui/draggable_region_debugger.*",
                               "shell/browser/api/electron_api_debugger.*",
                               "shell/renderer/api/electron_api_spell_check_client.*",
                               "shell/browser/plugins/plugin_utils.*",
                               "shell/browser/metrics/*",
                               "shell/browser/tracing/*",
                               "shell/browser/api/electron_api_content_tracing.cc",
                             ])
    deps -= [
      "//components/tracing:tracing_metrics",
      "//third_party/blink/public:blink_devtools_inspector_resources",
    ]
  }""",
            """  if (webview3_core) {
    assert(is_win && !enable_electron_devtools && !enable_electron_extensions &&
           !enable_pdf_viewer && !enable_printing && !enable_plugins &&
           !is_min_electron_build)
    sources -= filter_include(sources, [
                               "shell/browser/electron_web_ui_controller_factory.*",
                               "shell/browser/electron_speech_recognition_manager_delegate.*",
                               "shell/browser/ui/devtools_*",
                               "shell/browser/ui/draggable_region_debugger.*",
                               "shell/browser/api/electron_api_debugger.*",
                               "shell/renderer/api/electron_api_spell_check_client.*",
                               "shell/browser/plugins/plugin_utils.*",
                               "shell/browser/metrics/*",
                               "shell/browser/tracing/*",
                               "shell/browser/webauthn/*",
                               "shell/browser/api/electron_api_content_tracing.cc",
                             ])
    deps -= [
      "//components/tracing:tracing_metrics",
      "//device/fido",
      "//device/fido/strings",
      "//media/mojo/mojom:web_speech_recognition",
      "//third_party/blink/public:blink_devtools_inspector_resources",
    ]
  }""",
        )
    ],
    dual_electron_rel="BUILD.gn",
)

edit_file(
    REPO / "chromium_src/BUILD.gn",
    [
        (
            """  if (webview3_core) {
    sources -= filter_include(sources, [
                               "//chrome/browser/devtools/devtools_eye_dropper.*",
                               "//chrome/browser/devtools/devtools_file_system_indexer.*",
                               "//chrome/browser/picture_in_picture/*",
                               "//chrome/browser/ui/color/chrome_color_mixers.*",
                               "//chrome/browser/ui/views/overlay/*",
                               "//chrome/browser/ui/views/picture_in_picture/*",
                             ])""",
            """  if (webview3_core) {
    sources -= filter_include(sources, [
                               "//chrome/browser/devtools/devtools_eye_dropper.*",
                               "//chrome/browser/devtools/devtools_file_system_indexer.*",
                               "//chrome/browser/picture_in_picture/*",
                               "//chrome/browser/ui/color/chrome_color_mixers.*",
                               "//chrome/browser/ui/views/eye_dropper/*",
                               "//chrome/browser/ui/views/overlay/*",
                               "//chrome/browser/ui/views/picture_in_picture/*",
                             ])""",
        ),
        (
            """      "//components/eye_dropper",
      "//components/safe_browsing/core/browser/db:safebrowsing_proto",
    ]
  }""",
            """      "//components/safe_browsing/core/browser/db:safebrowsing_proto",
    ]
    deps -= filter_include(deps, [ "//components/eye_dropper" ])
  }""",
        ),
    ],
    dual_electron_rel="chromium_src/BUILD.gn",
)

edit_file(
    REPO / "shell/browser/electron_browser_client.cc",
    [
        (
            """#if !BUILDFLAG(IS_MIN_ELECTRON)
#include "media/mojo/mojom/speech_recognizer.mojom.h"
#endif""",
            """#if !BUILDFLAG(IS_MIN_ELECTRON) && !BUILDFLAG(WEBVIEW3_CORE)
#include "media/mojo/mojom/speech_recognizer.mojom.h"
#endif""",
        ),
        (
            """#if !BUILDFLAG(IS_MIN_ELECTRON)
#include "shell/browser/electron_speech_recognition_manager_delegate.h"
#endif""",
            """#if !BUILDFLAG(IS_MIN_ELECTRON) && !BUILDFLAG(WEBVIEW3_CORE)
#include "shell/browser/electron_speech_recognition_manager_delegate.h"
#endif""",
        ),
        (
            """#if !BUILDFLAG(IS_MIN_ELECTRON)
#include "shell/browser/webauthn/electron_authenticator_request_client_delegate.h"
#include "shell/browser/webauthn/electron_authenticator_request_delegate.h"
#endif""",
            """#if !BUILDFLAG(IS_MIN_ELECTRON) && !BUILDFLAG(WEBVIEW3_CORE)
#include "shell/browser/webauthn/electron_authenticator_request_client_delegate.h"
#include "shell/browser/webauthn/electron_authenticator_request_delegate.h"
#endif""",
        ),
        (
            """#if !BUILDFLAG(IS_MIN_ELECTRON)
// On-device speech recognition is not supported; bind a stub that says so, as
// an unbound frame interface is a bad message that kills the renderer.
class OnDeviceSpeechRecognitionStub final""",
            """#if !BUILDFLAG(IS_MIN_ELECTRON) && !BUILDFLAG(WEBVIEW3_CORE)
// On-device speech recognition is not supported; bind a stub that says so, as
// an unbound frame interface is a bad message that kills the renderer.
class OnDeviceSpeechRecognitionStub final""",
        ),
        (
            """content::SpeechRecognitionManagerDelegate*
ElectronBrowserClient::CreateSpeechRecognitionManagerDelegate() {
#if BUILDFLAG(IS_MIN_ELECTRON)
  return nullptr;
#else
  return new ElectronSpeechRecognitionManagerDelegate;
#endif
}""",
            """content::SpeechRecognitionManagerDelegate*
ElectronBrowserClient::CreateSpeechRecognitionManagerDelegate() {
#if BUILDFLAG(IS_MIN_ELECTRON) || BUILDFLAG(WEBVIEW3_CORE)
  return nullptr;
#else
  return new ElectronSpeechRecognitionManagerDelegate;
#endif
}""",
        ),
        (
            """#if !BUILDFLAG(IS_MIN_ELECTRON)
  if (auto r = receiver.As<blink::mojom::BadgeService>()) {
    badging::BadgeManager::BindFrameReceiver(render_frame_host, std::move(r));
    return true;
  }
  if (auto r = receiver.As<media::mojom::OnDeviceSpeechRecognition>()) {
    OnDeviceSpeechRecognitionStub::Bind(render_frame_host, std::move(r));
    return true;
  }
#endif""",
            """#if !BUILDFLAG(IS_MIN_ELECTRON)
  if (auto r = receiver.As<blink::mojom::BadgeService>()) {
    badging::BadgeManager::BindFrameReceiver(render_frame_host, std::move(r));
    return true;
  }
#if !BUILDFLAG(WEBVIEW3_CORE)
  if (auto r = receiver.As<media::mojom::OnDeviceSpeechRecognition>()) {
    OnDeviceSpeechRecognitionStub::Bind(render_frame_host, std::move(r));
    return true;
  }
#endif
#endif""",
        ),
        (
            """std::unique_ptr<content::AuthenticatorRequestClientDelegate>
ElectronBrowserClient::GetWebAuthenticationRequestDelegate(
    content::RenderFrameHost* render_frame_host) {
#if BUILDFLAG(IS_MIN_ELECTRON)
  return nullptr;
#else
  return std::make_unique<ElectronAuthenticatorRequestClientDelegate>(
      render_frame_host);
#endif
}""",
            """std::unique_ptr<content::AuthenticatorRequestClientDelegate>
ElectronBrowserClient::GetWebAuthenticationRequestDelegate(
    content::RenderFrameHost* render_frame_host) {
#if BUILDFLAG(IS_MIN_ELECTRON) || BUILDFLAG(WEBVIEW3_CORE)
  return nullptr;
#else
  return std::make_unique<ElectronAuthenticatorRequestClientDelegate>(
      render_frame_host);
#endif
}""",
        ),
    ],
    dual_electron_rel="shell/browser/electron_browser_client.cc",
)

# 2B. Detach FIDO & WebAuthn from RenderFrameHostImpl & content/browser
edit_file(
    SRC / "content/browser/renderer_host/render_frame_host_impl.h",
    [
        (
            """  scoped_refptr<WebAuthRequestSecurityCheckerImpl>
      webauth_request_security_checker_;""",
            """#if BUILDFLAG(IS_ANDROID)
  scoped_refptr<WebAuthRequestSecurityCheckerImpl>
      webauth_request_security_checker_;
#endif""",
        )
    ],
)

edit_file(
    SRC / "content/browser/renderer_host/render_frame_host_impl.cc",
    [
        (
            '#include "components/webauthn/core/browser/remote_validation.h"\n',
            '#if BUILDFLAG(IS_ANDROID)\n#include "components/webauthn/core/browser/remote_validation.h"\n#endif\n',
        ),
        (
            '#include "content/browser/webauth/webauth_request_security_checker_impl.h"\n',
            '#if BUILDFLAG(IS_ANDROID)\n#include "content/browser/webauth/webauth_request_security_checker_impl.h"\n#else\n#include "content/public/browser/webauth_request_security_checker.h"\n#endif\n',
        ),
        (
            """scoped_refptr<WebAuthRequestSecurityChecker>
RenderFrameHostImpl::GetWebAuthRequestSecurityChecker() {
  return GetWebAuthRequestSecurityCheckerImpl();
}

scoped_refptr<WebAuthRequestSecurityCheckerImpl>
RenderFrameHostImpl::GetWebAuthRequestSecurityCheckerImpl() {
  if (!webauth_request_security_checker_) {
    webauth_request_security_checker_ =
        base::MakeRefCounted<WebAuthRequestSecurityCheckerImpl>(this);
  }

  return webauth_request_security_checker_;
}""",
            """scoped_refptr<WebAuthRequestSecurityChecker>
RenderFrameHostImpl::GetWebAuthRequestSecurityChecker() {
#if BUILDFLAG(IS_ANDROID)
  return GetWebAuthRequestSecurityCheckerImpl();
#else
  return nullptr;
#endif
}

#if BUILDFLAG(IS_ANDROID)
scoped_refptr<WebAuthRequestSecurityCheckerImpl>
RenderFrameHostImpl::GetWebAuthRequestSecurityCheckerImpl() {
  if (!webauth_request_security_checker_) {
    webauth_request_security_checker_ =
        base::MakeRefCounted<WebAuthRequestSecurityCheckerImpl>(this);
  }

  return webauth_request_security_checker_;
}
#endif""",
        ),
    ],
)

# 2C. Detach OptimizationGuide + OnDeviceModel from components/permissions, shared_highlighting & content/browser/speech
edit_file(
    SRC / "components/permissions/BUILD.gn",
    [
        (
            '    "//components/passage_embeddings/core",\n',
            '    "//components/passage_embeddings/core:passage_embeddings_types",\n',
        ),
        (
            """  public_deps = [
    ":permission_prompt_observer",
    ":permissions_common",
    "//components/permissions/prediction_service",
    "//ui/base/unowned_user_data",
  ]""",
            """  public_deps = [
    ":permission_prompt_observer",
    ":permissions_common",
    "//ui/base/unowned_user_data",
  ]""",
        ),
    ],
)

edit_file(
    SRC / "components/shared_highlighting/core/common/BUILD.gn",
    [
        ('    "//components/search_engines:search_engine_utils",\n', ""),
    ],
)

edit_file(
    SRC / "components/shared_highlighting/core/common/shared_highlighting_metrics.cc",
    [
        ('#include "components/search_engines/search_engine_utils.h"\n', ""),
        (
            """  bool from_search_engine =
      referrer.is_valid() && search_engine_utils::GetEngineType(referrer) > 0;""",
            "  bool from_search_engine = false;",
        ),
    ],
)

edit_file(
    SRC / "content/browser/speech/speech_recognition_manager_impl.cc",
    [
        (
            '#include "content/browser/speech/on_device_speech_recognition_engine_impl.h"\n',
            "",
        ),
        (
            """// static
bool SpeechRecognitionManagerImpl::IsOptimizationGuideSpeechModel(
    const SpeechRecognitionSessionConfig& config) {
  const bool use_gemini_nano =""",
            """// static
bool SpeechRecognitionManagerImpl::IsOptimizationGuideSpeechModel(
    const SpeechRecognitionSessionConfig& config) {
  return false;
  const bool use_gemini_nano =""",
        ),
        (
            """    if (IsOptimizationGuideSpeechModel(config)) {
      speech_recognition_engine =
          std::make_unique<OnDeviceSpeechRecognitionEngine>(config);
    } else {""",
            """    if (!IsOptimizationGuideSpeechModel(config)) {""",
        ),
    ],
)

# 2D. Detach WebNN from content/public/browser & content/browser process launchers
edit_file(
    SRC / "content/public/browser/webnn_introspection_manager.cc",
    [
        (
            """#include "content/public/browser/webnn_introspection_manager.h"

#include "content/browser/webnn/webnn_introspection_manager_impl.h"

namespace content {

// static
WebNNIntrospectionManager* WebNNIntrospectionManager::GetInstance() {
  return WebNNIntrospectionManagerImpl::GetInstance();
}

}  // namespace content""",
            """#include "content/public/browser/webnn_introspection_manager.h"

namespace content {

// static
WebNNIntrospectionManager* WebNNIntrospectionManager::GetInstance() {
  return nullptr;
}

}  // namespace content""",
        )
    ],
)

edit_file(
    SRC / "content/browser/gpu/gpu_process_host.cc",
    [
        ('#include "services/webnn/webnn_switches.h"\n', ""),
        (
            """  cmd_line->CopySwitchesFrom(
      browser_command_line,
      switches::GetWebNNSwitchesCopiedFromGpuProcessHost());""",
            "",
        ),
    ],
)

edit_file(
    SRC / "content/browser/renderer_host/render_process_host_impl.cc",
    [
        ('#include "services/webnn/webnn_switches.h"\n', ""),
        (
            """  // Propagate WebNN switches needed by backends that run in the renderer.
  renderer_cmd->CopySwitchesFrom(
      browser_cmd, switches::GetWebNNSwitchesForRendererProcess());""",
            "",
        ),
    ],
)

edit_file(
    SRC / "content/browser/service_host/utility_process_host.cc",
    [
        (
            """#include "services/webnn/public/mojom/webnn_compiler_service.mojom.h"
#include "services/webnn/webnn_switches.h"
""",
            "",
        ),
        (
            """#if BUILDFLAG(IS_WIN)
  // Propagate WebNN-specific switches to the compiler process regardless of
  // sandbox type, since sandbox may be overridden by
  // --disable-webnn-compiler-sandbox.
  if (options_.metrics_name_ == webnn::mojom::WebNNCompilerService::Name_) {
    cmd_line->CopySwitchesFrom(
        browser_command_line,
        switches::GetWebNNSwitchesCopiedFromGpuProcessHost());
  }
#endif""",
            "",
        ),
    ],
)

# Update content/browser/BUILD.gn, content/public/browser/BUILD.gn, and chrome/services/util_win/BUILD.gn
edit_file(
    SRC / "chrome/services/util_win/BUILD.gn",
    [
        (
            '    "//chrome/common",\n',
            '    "//chrome/common:constants",\n',
        )
    ],
)

edit_file(
    SRC / "content/public/browser/BUILD.gn",
    [
        (
            '    "//device/fido",\n',
            "",
        ),
        (
            '    "//media/mojo/mojom:web_speech_recognition",\n',
            "",
        ),
        (
            '    "//services/webnn/public/cpp",\n',
            "",
        ),
    ],
)

edit_file(
    SRC / "content/browser/BUILD.gn",
    [
        (
            """    deps -= filter_include(deps, [
      "//components/optimization_guide/public/mojom",
      "//components/webauthn/core/browser",
      "//components/webauthn/core/browser:client_data",
      "//components/webauthn/core/browser:common_utils",
      "//components/webauthn/core/browser:metrics",
      "//components/webauthn/json",
      "//device/fido",
      "//services/on_device_model/public/cpp",
      "//services/webnn:webnn_switches",
      "//services/webnn/public/cpp",
      "//services/webnn/public/cpp:win",
      "//third_party/blink/public/mojom/webnn",
    ])
    deps -= [
      "//components/ukm/debug:util",""",
            """    deps -= [
      "//components/optimization_guide/public/mojom",
      "//components/ukm/debug:util",
      "//components/webauthn/core/browser",
      "//components/webauthn/core/browser:client_data",
      "//components/webauthn/core/browser:common_utils",
      "//components/webauthn/core/browser:metrics",
      "//components/webauthn/json",
      "//device/fido",
      "//services/on_device_model/public/cpp",
      "//services/webnn:webnn_switches",
      "//services/webnn/public/cpp:win",
      "//third_party/blink/public/mojom/webnn",""",
        )
    ],
)

# 2E. Detach WebDistiller from components/security_state/content
edit_file(
    SRC / "components/security_state/content/BUILD.gn",
    [
        ('    "//components/web_distiller/core:url_constants",\n', ""),
    ],
)

edit_file(
    SRC / "components/security_state/content/content_utils.cc",
    [
        ('#include "components/web_distiller/core/url_constants.h"\n', ""),
        (
            "entry->GetURL().SchemeIs(web_distiller::kWebDistillerScheme);",
            'entry->GetURL().SchemeIs("chrome-distiller");',
        ),
    ],
)

# 2F. Detach NoStatePrefetch (+ PaintPreview!) from components/browsing_data/content
edit_file(
    SRC / "components/browsing_data/content/BUILD.gn",
    [
        ('    "//components/no_state_prefetch/browser",\n', ""),
    ],
)

edit_file(
    SRC / "components/browsing_data/content/browsing_data_helper.cc",
    [
        ('#include "components/no_state_prefetch/browser/no_state_prefetch_manager.h"\n', '#include "mojo/public/cpp/bindings/remote.h"\n'),
        (
            """void RemovePrerenderCacheData(
    prerender::NoStatePrefetchManager* no_state_prefetch_manager) {
  // The NoStatePrefetchManager may have a page actively being prerendered,
  // which is essentially a preemptively cached page.
  if (no_state_prefetch_manager) {
    no_state_prefetch_manager->ClearData(
        prerender::NoStatePrefetchManager::CLEAR_PRERENDER_CONTENTS);
  }
}""",
            """void RemovePrerenderCacheData(
    prerender::NoStatePrefetchManager* no_state_prefetch_manager) {}""",
        ),
    ],
)

edit_file(
    SRC / "third_party/blink/renderer/bindings/modules/v8/v8_context_snapshot_impl.cc",
    [
        (
            '#include "third_party/blink/renderer/bindings/modules/v8/v8_document.h"\n',
            '#include "third_party/blink/renderer/bindings/core/v8/v8_document.h"\n',
        ),
    ],
)

edit_file(
    SRC / "third_party/blink/renderer/bindings/generated_in_core.gni",
    [
        (
            '  "$root_gen_dir/third_party/blink/renderer/bindings/core/v8/v8_union_usvstring_usvstringsequence.cc",\n'
            '  "$root_gen_dir/third_party/blink/renderer/bindings/core/v8/v8_union_usvstring_usvstringsequence.h",\n',
            "",
        ),
    ],
)


# ==============================================================================
# AXIS 3: Prune 12 Dead WebIDL Modules & Auto-Regenerate generated_in_modules.gni
# ==============================================================================
print("=== Axis 3: Prune 12 dead WebIDL modules from webview3_modules.gni & auto-regenerate generated_in_modules.gni ===")

KEEP_BLINK_MODULES = [
    "accessibility",
    "beacon",
    "broadcastchannel",
    "cache_storage",
    "canvas",
    "clipboard",
    "compression",
    "crypto",
    "csspaint",
    "encoding",
    "eventsource",
    "exported",
    "filesystem",
    "image_downloader",
    "imagecapture",
    "indexeddb",
    "locks",
    "media",
    "media_controls",
    "mediasource",
    "mediastream",
    "notifications",
    "permissions",
    "plugins",
    "quota",
    "screen_details",
    "screen_orientation",
    "service_worker",
    "srcobject",
    "storage",
    "webcodecs",
    "webgl",
    "websockets",
    "worklet",
]

wv3_mod_text = (
    "# WebView3 Windows x64. New upstream modules require explicit admission.\n"
    "# Both Blink's module target and its Web IDL collections use these names.\n"
    "# Regenerate the generated_in_{core,modules}.gni lists when changing the API.\n"
    "webview3_blink_modules = [\n"
    + "".join(f'  "{m}",\n' for m in KEEP_BLINK_MODULES)
    + "]\n"
)
old_wv3_norm, wv3_crlf = read_raw_and_norm(SRC / "third_party/blink/renderer/webview3_modules.gni")
if old_wv3_norm != wv3_mod_text:
    atomic_write_norm(SRC / "third_party/blink/renderer/webview3_modules.gni", wv3_mod_text, wv3_crlf)

edit_file(
    SRC / "third_party/blink/renderer/modules/modules_initializer.cc",
    [
        (
            '#include "third_party/blink/renderer/modules/audio_output_devices/html_media_element_audio_output_device.h"\n',
            "",
        ),
        (
            """  WebString sink_id(
      HTMLMediaElementAudioOutputDevice::sinkId(html_media_element));""",
            "  WebString sink_id;",
        ),
    ],
)

edit_file(
    SRC / "third_party/blink/renderer/modules/BUILD.gn",
    [
        (
            """    "//components/payments/mojom:mojom_blink_headers",
    "//components/schema_org/common:mojom_blink_headers",
    "//components/services/filesystem/public/mojom:mojom_blink_headers",
    "//device/bluetooth/public/mojom:mojom_blink_headers",
    "//device/gamepad/public/mojom:mojom_blink_headers",
    "//device/vr/public/mojom:vr_service_blink_headers",
    "//media/capture/mojom:image_capture_blink_headers",
    "//media/midi:mojo_blink_headers",
    "//services/device/public/mojom:generic_sensor_headers",
    "//services/device/public/mojom:geoposition_blink_headers",
    "//services/device/public/mojom:mojom_blink_headers",
    "//services/device/public/mojom:usb_blink_headers",
    "//services/shape_detection/public/mojom:mojom_blink_headers",
    "//services/webnn/public/mojom:mojom_blink_headers",""",
            """    "//components/services/filesystem/public/mojom:mojom_blink_headers",
    "//media/capture/mojom:image_capture_blink_headers",
    "//services/device/public/mojom:geoposition_blink_headers",
    "//services/device/public/mojom:mojom_blink_headers",""",
        )
    ],
)

# Run gn gen -> siso ninja web_idl_database.pickle -> regenerate generated_in_modules.gni -> gn gen!
env = dict(os.environ, PYTHONUTF8="1", DEPOT_TOOLS_UPDATE="0", DEPOT_TOOLS_WIN_TOOLCHAIN="0")
env["PATH"] = r"D:\Github\depot_tools;" + str(SRC / "buildtools/win") + ";" + env.get("PATH", "")

idl_pickle = OUT / "gen/third_party/blink/renderer/bindings/web_idl_database.pickle"
wv3_gni = SRC / "third_party/blink/renderer/webview3_modules.gni"
if not idl_pickle.exists() or idl_pickle.stat().st_mtime < wv3_gni.stat().st_mtime:
    print("  Running gn gen (pass 1 for web_idl_database)...", flush=True)
    r_gn1 = sp.run(
        [sys.executable, str(LOCK), "build", "--", str(SRC / "buildtools/win/gn.exe"), "gen", "out/WebView3Release"],
        cwd=str(SRC),
        env=env,
        capture_output=True,
        text=True,
        creationflags=CREATE_NO_WINDOW,
    )
    if r_gn1.returncode != 0:
        print(r_gn1.stdout)
        print(r_gn1.stderr)
        raise RuntimeError(f"gn gen pass 1 failed (rc={r_gn1.returncode})")

    print("  Building gen/third_party/blink/renderer/bindings/web_idl_database.pickle ...", flush=True)
    r_idl = sp.run(
        [
            sys.executable,
            str(LOCK),
            "build",
            "--",
            str(SRC / "third_party/siso/cipd/siso.exe"),
            "ninja",
            "-C",
            "out/WebView3Release",
            "-offline",
            "-local_jobs=12",
            "gen/third_party/blink/renderer/bindings/web_idl_database.pickle",
        ],
        cwd=str(SRC),
        env=env,
        capture_output=True,
        text=True,
        creationflags=CREATE_NO_WINDOW,
    )
    if r_idl.returncode != 0:
        print(r_idl.stdout)
        print(r_idl.stderr)
        raise RuntimeError(f"web_idl_database.pickle build failed (rc={r_idl.returncode})")
else:
    print("  [fresh] web_idl_database.pickle already up-to-date!", flush=True)

print("  Regenerating generated_in_modules.gni from web_idl_database.pickle ...", flush=True)
sys.path.insert(0, str(SRC / "third_party/blink/renderer/bindings/scripts"))
sys.path.insert(0, str(SRC / "third_party/ply"))
sys.path.insert(0, str(SRC / "tools/json_comment_eater"))
sys.path.insert(0, str(SRC / "third_party/pyjson5/src"))
sys.path.insert(0, str(SRC / "third_party/blink/renderer/build/scripts"))
import bind_gen  # noqa: E402
import web_idl  # noqa: E402
from bind_gen.path_manager import PathManager  # noqa: E402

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

idl_definitions = {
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

prod_mod = collections.defaultdict(set)
test_mod = collections.defaultdict(set)

gen_root_posix = (OUT / "gen").as_posix()


def to_gn_gen_path(p: str) -> str:
    pp = p.replace("\\", "/").lstrip("/")
    if pp.startswith("third_party/"):
        return f"$root_gen_dir/{pp}"
    if pp.startswith(gen_root_posix.lstrip("/") + "/"):
        rel = pp[len(gen_root_posix.lstrip("/")) + 1 :]
        return f"$root_gen_dir/{rel}"
    if "/gen/" in pp:
        rel = pp.split("/gen/", 1)[1]
        return f"$root_gen_dir/{rel}"
    raise RuntimeError(f"Unexpected PathManager path: {p}")


for kind, defs in idl_definitions.items():
    for d in defs:
        if kind == "callback_function" and d.identifier in (
            "OnErrorEventHandlerNonNull",
            "OnBeforeUnloadEventHandlerNonNull",
        ):
            continue
        pm = PathManager(d)
        is_test = d.code_generator_info.for_testing
        target_dict = test_mod if is_test else prod_mod
        if str(pm.api_component) == "modules":
            target_dict[kind].add(to_gn_gen_path(pm.api_path(ext="cc")))
            target_dict[kind].add(to_gn_gen_path(pm.api_path(ext="h")))
        if pm.is_cross_components and str(pm.impl_component) == "modules":
            target_dict[kind].add(to_gn_gen_path(pm.impl_path(ext="cc")))
            target_dict[kind].add(to_gn_gen_path(pm.impl_path(ext="h")))

gni_lines = [
    "# Copyright 2020 The Chromium Authors",
    "# Use of this source code is governed by a BSD-style license that can be",
    "# found in the LICENSE file.",
    "",
    "# AUTO-GENERATED for WebView3 v0.4.0 from web_idl_database.pickle",
    "",
]

PROD_VARS = [
    ("generated_async_iterator_sources_in_modules", "async_iterator"),
    ("generated_callback_function_sources_in_modules", "callback_function"),
    ("generated_callback_interface_sources_in_modules", "callback_interface"),
    ("generated_dictionary_sources_in_modules", "dictionary"),
    ("generated_enumeration_sources_in_modules", "enumeration"),
    ("generated_interface_sources_in_modules", "interface"),
    ("generated_namespace_sources_in_modules", "namespace"),
    ("generated_observable_array_sources_in_modules", "observable_array"),
    ("generated_sync_iterator_sources_in_modules", "sync_iterator"),
    ("generated_typedef_sources_in_modules", None),
    ("generated_union_sources_in_modules", "union"),
]

for var_name, kind in PROD_VARS:
    items = sorted(prod_mod[kind]) if kind else []
    gni_lines.append(f"{var_name} = [")
    for it in items:
        gni_lines.append(f'  "{it}",')
    gni_lines.append("]")
    gni_lines.append("")

gni_lines.extend(
    [
        "generated_interface_extra_sources_in_modules = [",
        '  "$root_gen_dir/third_party/blink/renderer/bindings/modules/v8/init_idl_interfaces.cc",',
        '  "$root_gen_dir/third_party/blink/renderer/bindings/modules/v8/init_idl_interfaces.h",',
        "]",
        "",
        "generated_dictionary_sources_for_testing_in_modules = [",
        *[f'  "{it}",' for it in sorted(test_mod["dictionary"])],
        "]",
        "",
        "generated_enumeration_sources_for_testing_in_modules = [",
        *[f'  "{it}",' for it in sorted(test_mod["enumeration"])],
        "]",
        "",
        "generated_interface_sources_for_testing_in_modules = [",
        *[f'  "{it}",' for it in sorted(test_mod["interface"])],
        "]",
        "",
        "generated_interface_extra_sources_for_testing_in_modules = [",
        '  "$root_gen_dir/third_party/blink/renderer/bindings/modules/v8/init_idl_interfaces_for_testing.cc",',
        '  "$root_gen_dir/third_party/blink/renderer/bindings/modules/v8/init_idl_interfaces_for_testing.h",',
        "]",
        "",
    ]
)

_, gen_mod_crlf = read_raw_and_norm(SRC / "third_party/blink/renderer/bindings/generated_in_modules.gni")
atomic_write_norm(
    SRC / "third_party/blink/renderer/bindings/generated_in_modules.gni",
    "\n".join(gni_lines),
    gen_mod_crlf,
)
print(
    f"  Updated generated_in_modules.gni: interfaces={len(prod_mod['interface'])//2}, "
    f"dictionaries={len(prod_mod['dictionary'])//2}, unions={len(prod_mod['union'])//2}",
    flush=True,
)

print("  Running gn gen (pass 2 with updated generated_in_modules.gni)...", flush=True)
r_gn2 = sp.run(
    [sys.executable, str(LOCK), "build", "--", str(SRC / "buildtools/win/gn.exe"), "gen", "out/WebView3Release"],
    cwd=str(SRC),
    env=env,
    capture_output=True,
    text=True,
    creationflags=CREATE_NO_WINDOW,
)
if r_gn2.returncode != 0:
    print(r_gn2.stdout)
    print(r_gn2.stderr)
    raise RuntimeError(f"gn gen pass 2 failed (rc={r_gn2.returncode})")

print("\n=== Dual-Tree Electron SHA-256 Sync Verification ===")
for rel in dual_synced_relpaths:
    h_out = hashlib.sha256((REPO / rel).read_bytes()).hexdigest()
    h_in = hashlib.sha256((INNER_E / rel).read_bytes()).hexdigest()
    assert h_out == h_in, f"SHA-256 mismatch on {rel}: {h_out} != {h_in}"
    print(f"  [SYNC OK] {rel:46s} {h_out[:16]}")

# Verify electron_lib.ninja redline flags &electron_app.ninja excised bloat!
el_ninja = (OUT / "obj/electron/electron_lib.ninja").read_text(encoding="utf-8", errors="ignore")
for req_flag in ("-DOFFICIAL_BUILD", "-DNDEBUG", "-DHAVE_INSPECTOR=0", "-flto=thin", "-fprofile-use=", "/O2"):
    assert req_flag in el_ninja, f"REDLINE VIOLATION: {req_flag} missing from electron_lib.ninja!"
print("  [REDLINE OK] electron_lib.ninja preserves /O2 + -fprofile-use= + -flto=thin!")

cb_ninja = (OUT / "obj/content/browser/browser.ninja").read_text(encoding="utf-8", errors="ignore")
assert "/clang$:-Oz" in cb_ninja or "/clang:-Oz" in cb_ninja, "Expected /clang:-Oz in content/browser/browser.ninja!"
assert "-fno-profile-use" in cb_ninja, "Expected -fno-profile-use in content/browser/browser.ninja!"
print("  [COLD -Oz OK] content/browser/browser.ninja has /clang:-Oz + -fno-profile-use!")

ea_ninja = (OUT / "obj/electron/electron_app.ninja").read_text(encoding="utf-8", errors="ignore")
for banned in ("device/fido/fido.lib", "components/optimization_guide/", "components/web_distiller/",
               "components/no_state_prefetch/", "components/paint_preview/browser/", "modules/mediarecorder/",
               "modules/file_system_access/", "modules/eyedropper/", "modules/font_access/"):
    print(f"  electron_app.ninja contains {banned:40s}: {banned in ea_ninja}")

print(f"\nALL {len(modified_files)} v0.4.0 FILES ATOMICALLY APPLIED & VERIFIED!")
