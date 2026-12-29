import os

ROOT = "D:/Github/electron"
SRC = "D:/Github/electron/dist/cr161/src"

out_path = f"{ROOT}/dist/webview3/cut2/preflight_v050_part3.txt"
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

    dump(f"{SRC}/third_party/electron_node/unofficial.gni", 170, 290)
    dump(f"{SRC}/third_party/electron_node/tools/js2c.cc", 560, 725)
    dump(f"{SRC}/third_party/electron_node/lib/zlib.js", 1, 220)

    # All occurrences of BrotliEncoder or BROTLI_ENCODE in node_zlib.cc
    out.write("=" * 80 + "\nnode_zlib.cc BrotliEncoder sections\n" + "=" * 80 + "\n")
    zlines = open(f"{SRC}/third_party/electron_node/src/node_zlib.cc", "r", encoding="utf-8").read().splitlines()
    for idx, l in enumerate(zlines, 1):
        if any(k in l for k in ["BrotliEncoder", "BROTLI_ENCODE", "BrotliCompress", "brotli/encode", "BROTLI_MODE", "BROTLI_PARAM"]):
            out.write(f"{idx:4d}: {l}\n")
    dump(f"{SRC}/third_party/electron_node/src/node_zlib.cc", 580, 910)
    dump(f"{SRC}/third_party/electron_node/src/node_zlib.cc", 2140, 2320)

    # Blink serializer / deserializer / bindings BUILD.gn / idl_in_modules.gni
    dump(f"{SRC}/third_party/blink/renderer/bindings/modules/v8/BUILD.gn", 1, 220)
    dump(f"{SRC}/third_party/blink/renderer/bindings/modules/v8/serialization/v8_script_value_serializer_for_modules.h", 1, 150)
    dump(f"{SRC}/third_party/blink/renderer/bindings/modules/v8/serialization/v8_script_value_serializer_for_modules.cc", 155, 310)
    dump(f"{SRC}/third_party/blink/renderer/bindings/modules/v8/serialization/v8_script_value_deserializer_for_modules.h", 1, 150)
    dump(f"{SRC}/third_party/blink/renderer/bindings/modules/v8/serialization/v8_script_value_deserializer_for_modules.cc", 450, 545)
    dump(f"{SRC}/third_party/blink/renderer/bindings/idl_in_modules.gni", 1, 260)

    # Electron browser_context / web_contents / node_bindings / filenames.auto.gni / BUILD.gn around desktop_capturer & msix & file_system_access
    dump(f"{ROOT}/filenames.auto.gni", 1, 260)
    dump(f"{ROOT}/shell/common/node_bindings.cc", 55, 130)
    out.write("=" * 80 + "\nElectron BUILD.gn lines matching desktop_capturer / msix / service_worker / file_system_access / ffmpeg\n" + "=" * 80 + "\n")
    eblines = open(f"{ROOT}/BUILD.gn", "r", encoding="utf-8").read().splitlines()
    for idx, l in enumerate(eblines, 1):
        if any(k in l for k in ["desktop_capturer", "msix", "service_worker", "file_system_access", "ffmpeg"]):
            start = max(1, idx - 3)
            end = min(len(eblines), idx + 5)
            out.write(f"--- BUILD.gn around {idx} ---\n")
            for j in range(start, end + 1):
                out.write(f"{j:4d}: {eblines[j-1]}\n")

    # eval_v040.py & apply_v040_wave2.py
    dump(f"{ROOT}/dist/webview3/cut2/eval_v040.py", 1, 350)
    dump(f"{ROOT}/dist/webview3/cut2/apply_v040_wave2.py", 1, 220)

print("Wrote", out_path, "size=", os.path.getsize(out_path))
