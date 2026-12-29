import os

ROOT = "D:/Github/electron"
SRC = "D:/Github/electron/dist/cr161/src"

out_path = f"{ROOT}/dist/webview3/cut2/preflight_v050_part2.txt"
with open(out_path, "w", encoding="utf-8") as out:
    def dump(path, start=1, end=9999):
        out.write("=" * 80 + f"\nFILE: {path} [{start}:{end}]\n" + "=" * 80 + "\n")
        if not os.path.exists(path):
            out.write("MISSING\n")
            return
        lines = open(path, "r", encoding="utf-8", errors="replace").read().splitlines()
        for i in range(max(1, start), min(len(lines), end) + 1):
            out.write(f"{i:4d}: {lines[i-1]}\n")
        out.write("\n")

    # Public headers of stubbed exported classes
    dump(f"{SRC}/third_party/blink/public/web/web_ax_context.h")
    dump(f"{SRC}/third_party/blink/public/web/web_ax_object.h")
    dump(f"{SRC}/third_party/blink/public/web/web_dom_file_system.h")
    dump(f"{SRC}/third_party/blink/public/web/web_dom_media_stream_track.h")
    dump(f"{SRC}/third_party/blink/public/web/web_embedded_worker.h")

    # Full modules_initializer.cc
    dump(f"{SRC}/third_party/blink/renderer/modules/modules_initializer.cc", 1, 390)

    # Middle of unofficial.gni (lines 160-690)
    dump(f"{SRC}/third_party/electron_node/unofficial.gni", 160, 690)

    # Middle of js2c.cc (lines 720-950) + node_builtins.cc / node_packed_builtin.h
    dump(f"{SRC}/third_party/electron_node/tools/js2c.cc", 720, 950)
    dump(f"{SRC}/third_party/electron_node/src/node_packed_builtin.h", 1, 200)
    dump(f"{SRC}/third_party/electron_node/src/node_builtins.cc", 1, 220)
    dump(f"{SRC}/third_party/electron_node/src/node_binding.cc", 35, 160)
    dump(f"{SRC}/third_party/electron_node/src/node_zlib.cc", 1, 220)
    dump(f"{SRC}/third_party/electron_node/src/node_zlib.cc", 1000, 1450)

    # Check http2 / undici / repl in electron/lib and third_party/electron_node/lib
    out.write("=" * 80 + "\nGREP http2 / undici / repl / desktop_capturer / msix / service_worker in electron/lib & shell\n" + "=" * 80 + "\n")
    for base_dir in [f"{ROOT}/lib", f"{ROOT}/shell"]:
        for dp, _, fns in os.walk(base_dir):
            for fn in fns:
                if not fn.endswith((".ts", ".js", ".cc", ".h")):
                    continue
                fp = os.path.join(dp, fn)
                txt = open(fp, "r", encoding="utf-8", errors="replace").read()
                for kw in ["http2", "undici", "desktop_capturer", "msix_updater", "service_worker_main", "file_system_access"]:
                    if kw in txt:
                        rel = os.path.relpath(fp, ROOT).replace("\\", "/")
                        for idx, l in enumerate(txt.splitlines(), 1):
                            if kw in l:
                                out.write(f"[{kw}] {rel}:{idx}: {l.strip()}\n")

    # Also check inner check-release.py diff vs outer check-release.py
    dump(f"{SRC}/electron/script/webview3/check-release.py", 1, 200)

    # Check media/filters/BUILD.gn lines 155-350
    dump(f"{SRC}/media/filters/BUILD.gn", 155, 350)

print("Wrote", out_path, "size=", os.path.getsize(out_path))
