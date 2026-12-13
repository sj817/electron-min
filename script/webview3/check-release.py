"""Check the actual Windows build graph and the resources entering the ZIP."""

import json
import re
import sys
from pathlib import Path


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def check(build, runtime):
    sys.path.insert(0, str(build.parents[1] / "tools/grit"))
    from grit.format.data_pack import ReadDataPack

    graph = (build / "obj/electron/electron_lib.ninja").read_text(encoding="utf-8")
    for flag in ("-DOFFICIAL_BUILD", "-DNDEBUG", "-DHAVE_INSPECTOR=0",
                 "-flto=thin", "-fprofile-use=", "/O2"):
        require(flag in graph, f"Missing compiler option {flag}")
    for token in ("-DDCHECK_ALWAYS_ON", "-D_DEBUG ", "electron_api_testing.cc",
                  "-DV8_ENABLE_CHECKS", "/Z7 ", "/Zi "):
        require(token not in graph, f"Unexpected development option {token}")
    header = build / "gen/electron/buildflags/buildflags.h"
    flags = header.read_text(encoding="utf-8")
    for name in ("ENABLE_ELECTRON_DEVTOOLS", "ENABLE_ELECTRON_EXTENSIONS",
                 "ENABLE_PDF_VIEWER", "IS_MIN_ELECTRON"):
        require(re.search(rf"BUILDFLAG_INTERNAL_{name}\(\) \(0\)", flags),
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
                  "obj/components/printing/", "/print_to_pdf.obj"):
        require(token not in link, f"Unexpected browser component {token}")
    resources = ReadDataPack(str(runtime / "resources.pak")).resources
    with (build / "toolchain.ninja").open(encoding="utf-8") as stream:
        repack = next(line for line in stream if line.startswith("build resources.pak "))
    excluded = {}
    for pack in ("content/browser/devtools/devtools_resources.pak",
                 "third_party/blink/public/resources/inspector_overlay_resources.pak",
                 "components/signin_internals_resources.pak",
                 "chrome/pdf_resources.pak", "chrome/print_preview_resources.pak",
                 "extensions/extensions_resources.pak"):
        require(pack not in repack, f"Unexpected package input: {pack}")
        path = build / "gen" / pack
        if path.exists():
            ids = ReadDataPack(str(path)).resources.keys()
            require(ids and not resources.keys() & ids, f"Unexpected resources: {pack}")
            excluded[path.name] = len(ids)
    for file in runtime.rglob("*"):
        if file.is_file():
            require(file.suffix.lower() in {
                ".exe", ".dll", ".pak", ".bin", ".dat", ".json", ".html", ""
            }, f"Unexpected runtime file {file.name}")
    print(json.dumps({"official": True, "inspector": False, "extensionLoader": False,
                      "bundledPdfViewer": False, "pdfium": False, "printing": False,
                      "boundSessionCredentials": False,
                      "resources": len(resources), "excludedResourceIds": excluded}))


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
