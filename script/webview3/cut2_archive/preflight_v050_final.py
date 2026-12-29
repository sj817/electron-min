import os
import re

ROOT = "D:/Github/electron"
SRC = "D:/Github/electron/dist/cr161/src"

files_to_read = [
    # 1. Dual-synced / Electron config & scripts
    f"{ROOT}/build/args/webview3-release.gn",
    f"{ROOT}/build/zip.py",
    f"{ROOT}/BUILD.gn",
    f"{ROOT}/filenames.gni",
    f"{ROOT}/script/webview3/check-release.py",
    f"{ROOT}/lib/node/asar-fs-wrapper.ts",
    f"{ROOT}/lib/browser/api/desktop-capturer.ts",
    f"{ROOT}/lib/browser/api/service-worker-main.ts",
    f"{ROOT}/lib/browser/api/auto-updater/msix-update-win.ts",
    f"{ROOT}/lib/browser/init.ts",
    f"{ROOT}/lib/renderer/init.ts",
    # 2. Blink modules & exported & serialization
    f"{SRC}/third_party/blink/renderer/webview3_modules.gni",
    f"{SRC}/third_party/blink/renderer/modules/modules_initializer.cc",
    f"{SRC}/third_party/blink/renderer/modules/modules_initializer.h",
    f"{SRC}/third_party/blink/renderer/modules/exported/BUILD.gn",
    f"{SRC}/third_party/blink/renderer/modules/exported/web_ax_context.cc",
    f"{SRC}/third_party/blink/renderer/modules/exported/web_ax_object.cc",
    f"{SRC}/third_party/blink/renderer/modules/exported/web_dom_file_system.cc",
    f"{SRC}/third_party/blink/renderer/modules/exported/web_dom_media_stream_track.cc",
    f"{SRC}/third_party/blink/renderer/modules/exported/web_embedded_worker_impl.cc",
    f"{SRC}/third_party/blink/renderer/modules/exported/web_embedded_worker_impl.h",
    f"{SRC}/third_party/blink/renderer/modules/notifications/BUILD.gn",
    f"{SRC}/third_party/blink/renderer/modules/notifications/idls.gni",
    f"{SRC}/third_party/blink/renderer/modules/media/BUILD.gn",
    f"{SRC}/third_party/blink/renderer/modules/media/idls.gni",
    f"{SRC}/third_party/blink/renderer/bindings/modules/v8/serialization/BUILD.gn",
    f"{SRC}/third_party/blink/renderer/bindings/modules/v8/serialization/v8_script_value_serializer_for_modules.cc",
    f"{SRC}/third_party/blink/renderer/bindings/modules/v8/serialization/v8_script_value_deserializer_for_modules.cc",
    # 3. Perfetto & Media & Node
    f"{SRC}/third_party/perfetto/include/perfetto/tracing/internal/track_event_macros.h",
    f"{SRC}/media/filters/BUILD.gn",
    f"{SRC}/media/renderers/default_decoder_factory.cc",
    f"{SRC}/third_party/electron_node/unofficial.gni",
    f"{SRC}/third_party/electron_node/tools/js2c.cc",
    f"{SRC}/third_party/electron_node/src/node_binding.cc",
    f"{SRC}/third_party/electron_node/src/node_zlib.cc",
    f"{SRC}/third_party/electron_node/lib/internal/bootstrap/web/exposed-window-or-worker.js",
]

out_path = f"{ROOT}/dist/webview3/cut2/preflight_v050_dump.txt"
with open(out_path, "w", encoding="utf-8") as out:
    for p in files_to_read:
        out.write("=" * 80 + "\n")
        out.write(f"FILE: {p} (exists={os.path.exists(p)})\n")
        out.write("=" * 80 + "\n")
        if os.path.exists(p):
            txt = open(p, "r", encoding="utf-8", errors="replace").read()
            lines = txt.splitlines()
            out.write(f"TOTAL LINES: {len(lines)}\n")
            if len(lines) <= 320:
                for i, l in enumerate(lines, 1):
                    out.write(f"{i:4d}: {l}\n")
            else:
                out.write(f"--- TRUNCATED (>320 lines), printing first 160 and last 120 ---\n")
                for i, l in enumerate(lines[:160], 1):
                    out.write(f"{i:4d}: {l}\n")
                out.write("...\n")
                start = len(lines) - 120
                for i, l in enumerate(lines[start:], start + 1):
                    out.write(f"{i:4d}: {l}\n")
        out.write("\n")

    # Also check outer vs inner electron sync status
    out.write("=" * 80 + "\n")
    out.write("DUAL SYNC CHECK (ROOT vs SRC/electron)\n")
    out.write("=" * 80 + "\n")
    check_rel = [
        "build/args/webview3-release.gn",
        "build/electron_paks.gni",
        "build/zip.py",
        "BUILD.gn",
        "filenames.gni",
        "chromium_src/BUILD.gn",
        "chromium_src/web_request_no_extensions.cc",
        "script/webview3/release.ps1",
        "script/webview3/check-release.py",
        "shell/browser/api/electron_api_web_contents.cc",
        "shell/browser/electron_browser_client.cc",
        "shell/browser/ui/inspectable_web_contents.cc",
    ]
    import hashlib
    for rel in check_rel:
        p1 = f"{ROOT}/{rel}"
        p2 = f"{SRC}/electron/{rel}"
        h1 = hashlib.sha256(open(p1, "rb").read()).hexdigest()[:16] if os.path.exists(p1) else "MISSING"
        h2 = hashlib.sha256(open(p2, "rb").read()).hexdigest()[:16] if os.path.exists(p2) else "MISSING"
        out.write(f"{rel:50s} outer={h1} inner={h2} eq={h1==h2}\n")

    # Check Blink modules BUILD.gn references to the 12 cut modules
    cut_mods = [
        "accessibility", "cache_storage", "filesystem", "image_downloader",
        "imagecapture", "media_controls", "mediasource", "mediastream",
        "screen_details", "screen_orientation", "service_worker", "srcobject",
    ]
    out.write("\n" + "=" * 80 + "\n")
    out.write("BLINK KEPT MODULES REFERENCES TO CUT MODULES\n")
    out.write("=" * 80 + "\n")
    mod_root = f"{SRC}/third_party/blink/renderer/modules"
    for dirpath, dirnames, filenames in os.walk(mod_root):
        rel_dir = os.path.relpath(dirpath, mod_root).replace("\\", "/")
        top_mod = rel_dir.split("/")[0]
        if top_mod in cut_mods:
            continue
        for fn in filenames:
            if not (fn.endswith(".gn") or fn.endswith(".gni") or fn.endswith(".cc") or fn.endswith(".h") or fn.endswith(".idl")):
                continue
            fp = os.path.join(dirpath, fn)
            txt = open(fp, "r", encoding="utf-8", errors="replace").read()
            for cm in cut_mods:
                if f"modules/{cm}" in txt:
                    for idx, line in enumerate(txt.splitlines(), 1):
                        if f"modules/{cm}" in line:
                            out.write(f"{rel_dir}/{fn}:{idx}: {line.strip()}\n")

print("Wrote", out_path, "size=", os.path.getsize(out_path))
