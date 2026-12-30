"""Check the actual Windows build graph and the resources entering the ZIP."""

import json
import re
import sys
from pathlib import Path


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def check_node_slice(build):
    graph = (build / "obj/third_party/electron_node/libnode.ninja").read_text(encoding="utf-8")
    for flag in ("-DNODE_ELECTRON_MIN_RUNTIME", "-DHAVE_AMARO=0", "-DHAVE_INSPECTOR=0"):
        require(flag in graph.split(), f"Missing Node build flag {flag}")
    js = build / "gen/third_party/electron_node/node_javascript.cc"
    with js.open(encoding="utf-8") as stream:
        ids = {line.split('BuiltinSource{ "', 1)[1].split('"', 1)[0]
               for line in stream if 'BuiltinSource{ "' in line}
    require({"fs", "module", "internal/modules/esm/loader"} <= ids,
            "Missing Node runtime modules")
    for removed in ("internal/deps/undici/undici", "repl"):
        require(removed not in ids, f"Unexpected excised Node module {removed}")
    for name in ids:
        require(name not in {"bench", "test", "internal/v8_prof_polyfill",
                             "internal/main/inspect", "internal/main/prof_process",
                             "internal/main/test_runner", "internal/main/bench_runner",
                             "internal/inspector_async_hook", "internal/inspector_network_tracking"}
                and not name.startswith(("bench/", "test/", "internal/deps/amaro/",
                                         "internal/deps/v8/tools/", "internal/test/",
                                         "internal/test_runner/", "internal/bench_runner/",
                                         "internal/debugger/", "internal/inspector/",
                                         "internal/http2/")),
                f"Unexpected development module {name}")


def check_video_slice(build):
    net_flags = (build / "gen/services/network/public/cpp/network_service_buildflags.h").read_text()
    require("BUILDFLAG_INTERNAL_IS_P2P_ENABLED() (1)" not in net_flags,
            "Unexpected media build flag IS_P2P_ENABLED")
    for header, flags in (
        ("media/media_buildflags.h",
         {"ENABLE_LIBAOM": 0, "ENABLE_OPENH264": 0, "ENABLE_RUST_OPENH264": 0,
          "ENABLE_LIBVPX": 0, "ENABLE_DAV1D_DECODER": 0, "ENABLE_AV1_DECODER": 0}),
    ):
        generated = (build / "gen" / header).read_text()
        for name, value in flags.items():
            require(f"BUILDFLAG_INTERNAL_{name}() ({value})" in generated,
                    f"Unexpected media build flag {name}")
    link = (build / "obj/electron/electron_app.ninja").read_text(encoding="utf-8")
    is_win = (build / "electron.exe").exists()
    blocked = ("obj/third_party/openh264",) if not is_win else ("obj/third_party/libaom/", "obj/third_party/openh264")
    if not is_win and "obj/third_party/libaom/" in link:
        import subprocess
        syms = subprocess.run(["nm", "-C", str(build / "electron")], capture_output=True, text=True)
        require("aom_codec" not in syms.stdout, "Unexpected linked libaom symbol in electron")
    for token in blocked + (
                  "/create_modular_peer_connection_factory.lib",
                  "/rtc_internal_video_codecs.lib",
                  "/rtc_audio_video.lib", "/rtc_pc.lib",
                  "/vpx_video_encoder.obj", "/d3d12_video_encode_accelerator.obj",
                  "/media_foundation_video_encode_accelerator_win.obj",
                  "/dav1d_video_decoder.obj", "/libvpx.lib"):
        require(token not in link, f"Unexpected media dependency {token}")


def check(build, runtime):
    sys.path.insert(0, str(build.parents[1] / "tools/grit"))
    from grit.format.data_pack import ReadDataPack

    check_video_slice(build)
    check_node_slice(build)
    graph = (build / "obj/electron/electron_lib.ninja").read_text(encoding="utf-8")
    is_win = (build / "electron.exe").exists() or (runtime / "electron.exe").exists()
    req_flags = ("-DOFFICIAL_BUILD", "-DNDEBUG", "-DHAVE_INSPECTOR=0", "-flto=thin")
    if is_win:
        req_flags += ("-fprofile-use=", "/O2")
    for flag in req_flags:
        require(flag in graph, f"Missing compiler option {flag}")
    for token in ("-DDCHECK_ALWAYS_ON", "-D_DEBUG ", "electron_api_testing.cc",
                  "-DV8_ENABLE_CHECKS", "/Z7 ", "/Zi "):
        require(token not in graph, f"Unexpected development option {token}")
    header = build / "gen/electron/buildflags/buildflags.h"
    flags = header.read_text(encoding="utf-8")
    for name in ("ENABLE_ELECTRON_DEVTOOLS", "ENABLE_ELECTRON_EXTENSIONS",
                 "ENABLE_PDF_VIEWER", "IS_MIN_ELECTRON",
                 "ENABLE_BUILTIN_SPELLCHECKER", "ENABLE_PROMPT_API"):
        require(re.search(rf"BUILDFLAG_INTERNAL_{name}\(\) \(0\)", flags),
                f"Unexpected build flag {name}")
    require("ELECTRON_MIN_CORE() (1)" in flags, "Expected electron-min core")
    require({p.stem for p in (runtime / "locales").glob("*.pak")} ==
            {"en-US", "zh-CN", "zh-TW"}, "Unexpected runtime locales")
    for unit in ("electron_api_debugger", "electron_api_content_tracing",
                 "electron_api_local_ai_handler", "electron_metrics_service_client",
                 "electron_web_ui_controller_factory", "devtools_manager_delegate"):
        require(f"/{unit}.cc" not in graph, f"Unexpected Electron source {unit}")
    for header, settings in (
        ("components/supervised_user/core/common/buildflags.h",
         {"ENABLE_SUPERVISED_USERS": 0}),
        ("net/net_buildflags.h",
         {"NET_SYSTEM_DNS_ONLY": 1, "ENABLE_MDNS": 0} if is_win else {"ENABLE_MDNS": 0}),
        ("media/media_buildflags.h", {"ENABLE_DEVICE_AUDIO": 0, "ENABLE_LIBRARY_CDMS": 0}),
    ):
        generated = (build / "gen" / header).read_text()
        for name, value in settings.items():
            require(f"BUILDFLAG_INTERNAL_{name}() ({value})" in generated,
                    f"Unexpected build flag {name}")
    signin = build / "gen/components/signin/public/base/signin_buildflags.h"
    printing = (build / "gen/printing/buildflags/buildflags.h").read_text()
    for flag in ("ENABLE_PRINTING", "ENABLE_BASIC_PRINT_DIALOG",
                 "ENABLE_PRINT_PREVIEW", "ENABLE_OOP_PRINTING"):
        require(f"{flag}() (0)" in printing, f"Unexpected printing flag {flag}")
    require("ENABLE_PDF() (0)" in (build / "gen/pdf/buildflags.h").read_text(),
            "PDF is enabled")
    require("ENABLE_BOUND_SESSION_CREDENTIALS() (0)" in signin.read_text(),
            "Browser session binding enabled")
    keys = (build / "obj/google_apis/google_apis.ninja").read_text(encoding="utf-8")
    for token in ("USE_OFFICIAL_GOOGLE_API_KEYS", "GOOGLE_API_KEY",
                  "GOOGLE_DEFAULT_CLIENT_ID", "GOOGLE_DEFAULT_CLIENT_SECRET"):
        require(f"-D{token}=" not in keys, "Unexpected Google service credentials")
    link = (build / "obj/electron/electron_app.ninja").read_text(encoding="utf-8")
    for token in ("obj/extensions/browser/", "obj/electron/shell/browser/extensions/",
                  "obj/chrome/browser/signin/", "obj/chrome/browser/sync/",
                  "/electron_api_extensions.obj", "/electron_api_printing.obj",
                  "obj/third_party/pdfium/", "obj/pdf/", "obj/chrome/services/printing/",
                  "obj/components/printing/", "/print_to_pdf.obj",
                  "/device_parental_controls.obj"):
        require(token not in link, f"Unexpected browser component {token}")
    resources = ReadDataPack(str(runtime / "resources.pak")).resources
    with (build / "toolchain.ninja").open(encoding="utf-8") as stream:
        repack = next(line for line in stream if line.startswith("build resources.pak "))
    excluded = {}
    for pack in ("content/browser/devtools/devtools_resources.pak",
                 "third_party/blink/public/resources/inspector_overlay_resources.pak",
                 "components/signin_internals_resources.pak",
                 "chrome/accessibility_resources.pak",
                 "content/gpu_resources.pak",
                 "content/browser/resources/media/media_internals_resources.pak",
                 "content/browser/webrtc/resources/webrtc_internals_resources.pak",
                 "ui/webui/resources/webui_resources.pak",
                 "chrome/pdf_resources.pak", "chrome/print_preview_resources.pak",
                 "extensions/extensions_resources.pak"):
        require(pack not in repack, f"Unexpected package input: {pack}")
        path = build / "gen" / pack
        if path.exists():
            ids = ReadDataPack(str(path)).resources.keys()
            require(ids and not resources.keys() & ids, f"Unexpected resources: {pack}")
            excluded[path.name] = len(ids)
    ffmpeg_name = "ffmpeg.dll" if is_win else "libffmpeg.so"
    webgl_name = "min_webgl.dll" if is_win else "libmin_webgl.so"
    require(not (runtime / ffmpeg_name).exists(), f"Unexpected runtime file {ffmpeg_name}")
    require((runtime / webgl_name).exists(), f"Missing external WebGL library {webgl_name}")
    for file in runtime.rglob("*"):
        if file.is_file():
            require(file.suffix.lower() in {
                ".exe", ".dll", ".so", ".pak", ".bin", ".dat", ".json", ".html", ""
            } or ".so." in file.name, f"Unexpected runtime file {file.name}")
    print(json.dumps({"official": True, "inspector": False, "extensionLoader": False,
                      "bundledPdfViewer": False, "pdfium": False, "printing": False,
                      "boundSessionCredentials": False,
                      "resources": len(resources), "excludedResourceIds": excluded}))


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
