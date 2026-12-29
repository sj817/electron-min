import pathlib, re

REPO = pathlib.Path("D:/Github/electron")
SRC = REPO / "dist/cr161/src"
OUT = SRC / "out/WebView3Release"

# Check exact optimization flags in .ninja files for all candidate cold targets
CANDIDATES = [
    # Cold orchestration & IPC & browser hosts
    "obj/content/browser/browser.ninja",
    "obj/content/browser/indexed_db/indexed_db.ninja",
    "obj/content/renderer/renderer.ninja",
    "obj/content/common/common.ninja",
    "obj/content/child/child.ninja",
    "obj/content/utility/utility.ninja",
    "obj/content/gpu/gpu_sources.ninja",
    # Cold Blink WebIDL bindings & modules (excluding canvas/webgl/core/platform!)
    "obj/third_party/blink/renderer/bindings/core/v8/v8.ninja",
    "obj/third_party/blink/renderer/bindings/modules/v8/v8.ninja",
    "obj/third_party/blink/common/common.ninja",
    "obj/third_party/blink/renderer/controller/controller.ninja",
    "obj/third_party/blink/renderer/modules/accessibility/accessibility.ninja",
    "obj/third_party/blink/renderer/modules/indexeddb/indexeddb.ninja",
    "obj/third_party/blink/renderer/modules/service_worker/service_worker.ninja",
    "obj/third_party/blink/renderer/modules/cache_storage/cache_storage.ninja",
    "obj/third_party/blink/renderer/modules/file_system_access/file_system_access.ninja",
    "obj/third_party/blink/renderer/modules/mediastream/mediastream.ninja",
    "obj/third_party/blink/renderer/modules/media_controls/media_controls.ninja",
    "obj/third_party/blink/renderer/modules/webcodecs/webcodecs.ninja",
    # Hot Blink modules we MUST KEEP on /O2
    "obj/third_party/blink/renderer/modules/canvas/canvas.ninja",
    "obj/third_party/blink/renderer/modules/webgl/webgl.ninja",
    "obj/third_party/blink/renderer/modules/csspaint/csspaint.ninja",
    "obj/third_party/blink/renderer/modules/webaudio/webaudio.ninja",
    # Cold Node orchestration (keeping uv/simdjson/ada/simdutf/zlib on /O2)
    "obj/third_party/electron_node/libnode.ninja",
    # Cold UI / Views / Accessibility
    "obj/ui/views/views.ninja",
    "obj/ui/accessibility/accessibility_internal.ninja",
    "obj/ui/accessibility/ax_base.ninja",
    "obj/ui/accessibility/platform/platform.ninja",
    "obj/ui/aura/aura.ninja",
    "obj/ui/base/base.ninja",
    "obj/ui/base/ime/win/win.ninja",
    "obj/ui/color/color.ninja",
    "obj/ui/color/mixers.ninja",
    "obj/ui/native_theme/native_theme.ninja",
    "obj/ui/shell_dialogs/shell_dialogs.ninja",
    "obj/ui/wm/wm.ninja",
    # Cold services & storage & components
    "obj/services/network/network_service.ninja",
    "obj/services/network/public/cpp/cpp.ninja",
    "obj/services/tracing/public/cpp/cpp.ninja",
    "obj/services/device/device_service.ninja",
    "obj/services/device/usb/usb.ninja",
    "obj/services/video_capture/video_capture.ninja",
    "obj/services/media_session/media_session.ninja",
    "obj/services/cert_verifier/lib.ninja",
    "obj/services/audio/audio.ninja",
    "obj/components/services/storage/storage.ninja",
    "obj/storage/browser/browser.ninja",
    "obj/components/download/internal/common/internal.ninja",
    "obj/components/permissions/permissions.ninja",
    "obj/components/webcrypto/webcrypto.ninja",
    "obj/components/content_settings/core/browser/browser.ninja",
    "obj/components/content_settings/core/common/common.ninja",
    "obj/components/prefs/prefs.ninja",
    "obj/sql/sql.ninja",
    # Cold media plumbing & one-time shader translator & cold third_party
    "obj/media/mojo/services/services.ninja",
    "obj/media/mojo/clients/clients.ninja",
    "obj/media/mojo/common/common.ninja",
    "obj/media/capture/capture_lib.ninja",
    "obj/third_party/ffmpeg/ffmpeg_internal.ninja",
    "obj/third_party/angle/translator.ninja",
    "obj/third_party/sqlite/chromium_sqlite3.ninja",
    "obj/third_party/leveldatabase/leveldatabase.ninja",
    "obj/third_party/perfetto/src/tracing/client_api_without_backends.ninja",
    "obj/third_party/perfetto/src/tracing/core/service.ninja",
    "obj/third_party/libxml/libxml.ninja",
    "obj/third_party/ots/ots.ninja",
    "obj/third_party/re2/re2.ninja",
    "obj/third_party/brotli/enc.ninja",
    "obj/third_party/zstd/compress.ninja",
    "obj/third_party/crashpad/crashpad/client/client.ninja",
    "obj/third_party/crashpad/crashpad/util/util.ninja",
    "obj/third_party/crashpad/crashpad/handler/handler.ninja",
    "obj/third_party/inspector_protocol/crdtp.ninja",
]

total_objs = 0
for rel in CANDIDATES:
    p = OUT / rel
    if not p.exists():
        print(f"  [MISSING] {rel}")
        continue
    txt = p.read_text(errors="ignore")
    cflags_m = re.search(r"^cflags\s*=\s*(.*)$", txt, re.M)
    cflags = cflags_m.group(1) if cflags_m else ""
    opts = [tok for tok in cflags.split() if tok in ("/O1", "/O2", "/Os", "/Od", "/clang:-O3", "/clang:-Os", "/clang:-Oz")]
    objs = len(re.findall(r"^build\s+\S+\.(?:obj|o):", txt, re.M))
    if "canvas" not in rel and "webgl" not in rel and "csspaint" not in rel and "webaudio" not in rel:
        total_objs += objs
    print(f"  {rel:68s} | objs={objs:4d} | opts={opts}")
print(f"\nTotal cold .obj files in listed targets: {total_objs}")
