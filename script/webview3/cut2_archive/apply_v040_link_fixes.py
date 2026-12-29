"""Atomic application of all 6 clean link-symbol resolutions for WebView3 v0.4.0 (Release-x64-v37).
Touches ONLY leaf .cc files and leaf BUILD.gn targets (0 widely-included headers touched -> ~10 .obj recompiles!)."""

import hashlib
import os
import subprocess as sp
import sys
from pathlib import Path

REPO = Path("D:/Github/electron")
SRC = REPO / "dist/cr161/src"
INNER_E = SRC / "electron"
OUT = SRC / "out/WebView3Release"
LOCK = REPO / "script/webview3/lock.py"
CREATE_NO_WINDOW = getattr(sp, "CREATE_NO_WINDOW", 0x08000000)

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


def edit_file(path: Path, replacements: list[tuple[str, str]], dual_electron_rel: str | None = None):
    norm, crlf = read_raw_and_norm(path)
    for old, new in replacements:
        old_n = old.replace("\r\n", "\n")
        new_n = new.replace("\r\n", "\n")
        if new_n.strip() and new_n in norm:
            print(f"  [already applied] {path.relative_to(REPO)}: {old_n.splitlines()[0][:60]}")
            continue
        if old_n not in norm:
            if not new_n.strip():
                print(f"  [already removed] {path.relative_to(REPO)}: {old_n.splitlines()[0][:60]}")
                continue
            raise RuntimeError(f"Pattern not found in {path}:\n--- OLD ---\n{old_n}\n-----------")
        cnt = norm.count(old_n)
        if cnt != 1:
            raise RuntimeError(f"Pattern matched {cnt} times (expected 1) in {path}:\n{old_n[:140]}")
        norm = norm.replace(old_n, new_n, 1)
    atomic_write_norm(path, norm, crlf, dual_electron_rel=dual_electron_rel)


# 1. electron/shell/browser/electron_browser_client.cc (complete ElectronWebAuthenticationDelegate + guard GetWebAuthenticationDelegate)
edit_file(
    REPO / "shell/browser/electron_browser_client.cc",
    [
        (
            "namespace electron {\n\nnamespace {",
            "namespace electron {\n\n#if BUILDFLAG(WEBVIEW3_CORE)\nclass ElectronWebAuthenticationDelegate {};\n#endif\n\nnamespace {",
        ),
        (
            """content::WebAuthenticationDelegate*
ElectronBrowserClient::GetWebAuthenticationDelegate() {
#if BUILDFLAG(IS_MIN_ELECTRON)
  return nullptr;
#else
  if (!web_authentication_delegate_) {
    web_authentication_delegate_ =
        std::make_unique<ElectronWebAuthenticationDelegate>();
  }
  return web_authentication_delegate_.get();
#endif
}""",
            """content::WebAuthenticationDelegate*
ElectronBrowserClient::GetWebAuthenticationDelegate() {
#if BUILDFLAG(IS_MIN_ELECTRON) || BUILDFLAG(WEBVIEW3_CORE)
  return nullptr;
#else
  if (!web_authentication_delegate_) {
    web_authentication_delegate_ =
        std::make_unique<ElectronWebAuthenticationDelegate>();
  }
  return web_authentication_delegate_.get();
#endif
}""",
        ),
    ],
    dual_electron_rel="shell/browser/electron_browser_client.cc",
)

# 2. electron/shell/browser/api/electron_api_web_contents.cc (guard ShowEyeDropper)
edit_file(
    REPO / "shell/browser/api/electron_api_web_contents.cc",
    [
        (
            """std::unique_ptr<content::EyeDropper> WebContents::OpenEyeDropper(
    content::RenderFrameHost* frame,
    content::EyeDropperListener* listener) {
  return ShowEyeDropper(frame, listener);
}""",
            """std::unique_ptr<content::EyeDropper> WebContents::OpenEyeDropper(
    content::RenderFrameHost* frame,
    content::EyeDropperListener* listener) {
#if BUILDFLAG(WEBVIEW3_CORE)
  return nullptr;
#else
  return ShowEyeDropper(frame, listener);
#endif
}""",
        )
    ],
    dual_electron_rel="shell/browser/api/electron_api_web_contents.cc",
)

# 3. electron/chromium_src/BUILD.gn + web_request_no_extensions.cc (URLPattern + Command + kApiRuntimeGetDocumentId without chrome/common!)
edit_file(
    REPO / "chromium_src/BUILD.gn",
    [
        (
            """      "//extensions/browser/guest_view/web_view/web_view_renderer_state.cc",
      "//extensions/browser/guest_view/web_view/web_view_renderer_state.h",
      "web_request_no_extensions.cc",
    ]

    public_deps += [
      "//extensions/browser/api/declarative_net_request/flat:extension_ruleset",
    ]""",
            """      "//extensions/browser/guest_view/web_view/web_view_renderer_state.cc",
      "//extensions/browser/guest_view/web_view/web_view_renderer_state.h",
      "//extensions/common/url_pattern.cc",
      "//extensions/common/url_pattern.h",
      "web_request_no_extensions.cc",
    ]

    public_deps += [
      "//extensions/browser/api/declarative_net_request/flat:extension_ruleset",
      "//extensions/common:common_constants",
      "//extensions/common:extension_features",
    ]""",
        )
    ],
    dual_electron_rel="chromium_src/BUILD.gn",
)

edit_file(
    REPO / "chromium_src/web_request_no_extensions.cc",
    [
        (
            """#include "extensions/browser/extension_navigation_ui_data.h"
#include "extensions/browser/extensions_browser_client.h"

namespace extensions {""",
            """#include "base/functional/callback_helpers.h"
#include "extensions/browser/extension_navigation_ui_data.h"
#include "extensions/browser/extensions_browser_client.h"
#include "extensions/common/command.h"
#include "ui/base/accelerators/command_constants.h"

namespace extensions {

Command::Command(std::string_view command_name,
                 std::u16string_view description,
                 std::string_view accelerator,
                 bool global)
    : ui::Command(command_name, description, global) {
  if (!accelerator.empty()) {
    set_accelerator(ParseImpl(accelerator, ui::kKeybindingPlatformWin, true,
                              base::DoNothing()));
  }
}""",
        )
    ],
    dual_electron_rel="chromium_src/web_request_no_extensions.cc",
)

# 4. content/public/browser/BUILD.gn (remove uninstantiated authenticator_request_client_delegate.cc that pulled device::Fido*)
edit_file(
    SRC / "content/public/browser/BUILD.gn",
    [
        ('      "authenticator_request_client_delegate.cc",\n', ""),
    ],
)

# 5. chrome/services/util_win/util_win_impl.cc (remove unused Chrome taskbar pinning helper that pulled chrome/installer/util)
uw_norm, uw_crlf = read_raw_and_norm(SRC / "chrome/services/util_win/util_win_impl.cc")
if "IsPinnedToTaskbarHelper" in uw_norm:
    uw_norm = uw_norm.replace('#include "chrome/installer/util/registry_util.h"\n', "")
    uw_norm = uw_norm.replace('#include "chrome/installer/util/taskbar_util.h"\n', "")
    ns_start = uw_norm.index("namespace {\n")
    ns_end = uw_norm.index("}  // namespace\n") + len("}  // namespace\n")
    uw_norm = uw_norm[:ns_start] + uw_norm[ns_end:]
    uw_norm = uw_norm.replace(
        """void UtilWinImpl::IsPinnedToTaskbar(IsPinnedToTaskbarCallback callback) {
  IsPinnedToTaskbarHelper helper;
  bool is_pinned_to_taskbar = helper.GetResult();
  std::move(callback).Run(!helper.error_occured(), is_pinned_to_taskbar);
}

void UtilWinImpl::UnpinShortcuts(
    const std::vector<base::FilePath>& shortcut_paths,
    UnpinShortcutsCallback callback) {
  base::win::AssertComApartmentType(base::win::ComApartmentType::STA);

  for (const auto& shortcut_path : shortcut_paths)
    UnpinShortcutFromTaskbar(shortcut_path);

  std::move(callback).Run();
}""",
        """void UtilWinImpl::IsPinnedToTaskbar(IsPinnedToTaskbarCallback callback) {
  std::move(callback).Run(false, false);
}

void UtilWinImpl::UnpinShortcuts(
    const std::vector<base::FilePath>& shortcut_paths,
    UnpinShortcutsCallback callback) {
  std::move(callback).Run();
}""",
    )
    atomic_write_norm(SRC / "chrome/services/util_win/util_win_impl.cc", uw_norm, uw_crlf)

# 6. components/permissions/BUILD.gn + permission_ui_selector.cc (Decision struct + 2 tiny UKM bucket math helpers without tflite/optimization_guide)
edit_file(
    SRC / "components/permissions/BUILD.gn",
    [
        (
            """    "pref_names.cc",
    "pref_names.h",""",
            """    "prediction_service/permission_ui_selector.cc",
    "prediction_service/permission_ui_selector.h",
    "pref_names.cc",
    "pref_names.h",""",
        )
    ],
)

edit_file(
    SRC / "components/permissions/prediction_service/permission_ui_selector.cc",
    [
        (
            "#include <optional>\n",
            "#include <cmath>\n#include <optional>\n",
        ),
        (
            """std::optional<bool> PermissionUiSelector::WasSelectorDecisionHeldback() {
  return std::nullopt;
}

}  // namespace permissions""",
            """std::optional<bool> PermissionUiSelector::WasSelectorDecisionHeldback() {
  return std::nullopt;
}

int GetRoundedRatioForUkm(int numerator, int denominator) {
  if (denominator == 0) {
    return 0;
  }
  constexpr float kRoundToMultiplesOf = 0.1f;
  return static_cast<int>(
      roundf(numerator / kRoundToMultiplesOf / denominator) *
      kRoundToMultiplesOf * 100);
}

int BucketizeValue(int count) {
  constexpr int kCountBuckets[] = {20, 15, 12, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1, 0};
  for (const int bucket : kCountBuckets) {
    if (count >= bucket) {
      return bucket;
    }
  }
  return 0;
}

}  // namespace permissions""",
        ),
    ],
)

# 7. Blink serialization (FileSystemFileHandle / FileSystemDirectoryHandle / CanvasCaptureMediaStreamTrack)
edit_file(
    SRC / "third_party/blink/renderer/bindings/modules/v8/serialization/v8_script_value_serializer_for_modules.cc",
    [
        ('#include "third_party/blink/renderer/bindings/modules/v8/v8_file_system_directory_handle.h"\n', ""),
        ('#include "third_party/blink/renderer/bindings/modules/v8/v8_file_system_file_handle.h"\n', ""),
        ('#include "third_party/blink/renderer/modules/file_system_access/file_system_directory_handle.h"\n', ""),
        ('#include "third_party/blink/renderer/modules/file_system_access/file_system_file_handle.h"\n', ""),
        ('#include "third_party/blink/renderer/modules/file_system_access/file_system_handle.h"\n', ""),
        (
            """  if (auto* file_handle = dispatcher.ToMostDerived<FileSystemFileHandle>()) {
    if (!RuntimeEnabledFeatures::FileSystemAccessEnabled(
            ExecutionContext::From(GetScriptState()))) {
      return false;
    }
    return WriteFileSystemHandle(kFileSystemFileHandleTag, file_handle);
  }
  if (auto* dir_handle =
          dispatcher.ToMostDerived<FileSystemDirectoryHandle>()) {
    if (!RuntimeEnabledFeatures::FileSystemAccessEnabled(
            ExecutionContext::From(GetScriptState()))) {
      return false;
    }
    return WriteFileSystemHandle(kFileSystemDirectoryHandleTag, dir_handle);
  }""",
            "",
        ),
        (
            """bool V8ScriptValueSerializerForModules::WriteFileSystemHandle(
    SerializationTag tag,
    FileSystemHandle* file_system_handle) {
  mojo::PendingRemote<mojom::blink::FileSystemAccessTransferToken> token =
      file_system_handle->Transfer();

  SerializedScriptValue::FileSystemAccessTokensArray& tokens_array =
      GetSerializedScriptValue()->FileSystemAccessTokens();

  tokens_array.push_back(std::move(token));
  const uint32_t token_index = static_cast<uint32_t>(tokens_array.size() - 1);

  WriteAndRequireInterfaceTag(tag);
  WriteUTF8String(file_system_handle->name());
  WriteUint32(token_index);
  return true;
}""",
            """bool V8ScriptValueSerializerForModules::WriteFileSystemHandle(
    SerializationTag tag,
    FileSystemHandle* file_system_handle) {
  return false;
}""",
        ),
    ],
)

edit_file(
    SRC / "third_party/blink/renderer/bindings/modules/v8/serialization/v8_script_value_deserializer_for_modules.cc",
    [
        ('#include "third_party/blink/public/mojom/file_system_access/file_system_access_manager.mojom-blink.h"\n', ""),
        ('#include "third_party/blink/public/mojom/file_system_access/file_system_access_transfer_token.mojom-blink.h"\n', ""),
        ('#include "third_party/blink/renderer/bindings/modules/v8/v8_file_system_directory_handle.h"\n', ""),
        ('#include "third_party/blink/renderer/bindings/modules/v8/v8_file_system_file_handle.h"\n', ""),
        ('#include "third_party/blink/renderer/modules/file_system_access/file_system_directory_handle.h"\n', ""),
        ('#include "third_party/blink/renderer/modules/file_system_access/file_system_file_handle.h"\n', ""),
        (
            """    case kFileSystemFileHandleTag:
    case kFileSystemDirectoryHandleTag:
      return ReadFileSystemHandle(tag);""",
            """    case kFileSystemFileHandleTag:
    case kFileSystemDirectoryHandleTag:""",
        ),
        (
            """FileSystemHandle* V8ScriptValueDeserializerForModules::ReadFileSystemHandle(
    SerializationTag tag) {
  if (!RuntimeEnabledFeatures::FileSystemAccessEnabled(
          ExecutionContext::From(GetScriptState()))) {
    return nullptr;
  }

  String name;
  uint32_t token_index;
  if (!ReadUTF8String(&name) || !ReadUint32(&token_index)) {
    return nullptr;
  }

  // Find the FileSystemHandle's token.
  SerializedScriptValue::FileSystemAccessTokensArray& tokens_array =
      GetSerializedScriptValue()->FileSystemAccessTokens();
  if (token_index >= tokens_array.size()) {
    return nullptr;
  }

  // IndexedDB code assumes that deserializing a SSV is non-destructive. So
  // rather than consuming the token here instead we clone it.
  mojo::Remote<mojom::blink::FileSystemAccessTransferToken> token(
      std::move(tokens_array[token_index]));
  if (!token) {
    return nullptr;
  }

  mojo::PendingRemote<mojom::blink::FileSystemAccessTransferToken> token_clone;
  token->Clone(token_clone.InitWithNewPipeAndPassReceiver());
  tokens_array[token_index] = std::move(token_clone);

  // Use the FileSystemAccessManager to redeem the token to clone the
  // FileSystemHandle.
  ExecutionContext* execution_context =
      ExecutionContext::From(GetScriptState());
  mojo::Remote<mojom::blink::FileSystemAccessManager>
      file_system_access_manager;
  execution_context->GetBrowserInterfaceBroker().GetInterface(
      file_system_access_manager.BindNewPipeAndPassReceiver());

  // Clone the FileSystemHandle object.
  switch (tag) {
    case kFileSystemFileHandleTag: {
      mojo::PendingRemote<mojom::blink::FileSystemAccessFileHandle> file_handle;

      file_system_access_manager->GetFileHandleFromToken(
          token.Unbind(), file_handle.InitWithNewPipeAndPassReceiver());

      return MakeGarbageCollected<FileSystemFileHandle>(execution_context, name,
                                                        std::move(file_handle));
    }
    case kFileSystemDirectoryHandleTag: {
      mojo::PendingRemote<mojom::blink::FileSystemAccessDirectoryHandle>
          directory_handle;

      file_system_access_manager->GetDirectoryHandleFromToken(
          token.Unbind(), directory_handle.InitWithNewPipeAndPassReceiver());

      return MakeGarbageCollected<FileSystemDirectoryHandle>(
          execution_context, name, std::move(directory_handle));
    }
    default: {
      NOTREACHED();
    }
  }
}""",
            """FileSystemHandle* V8ScriptValueDeserializerForModules::ReadFileSystemHandle(
    SerializationTag tag) {
  return nullptr;
}""",
        ),
        (
            """    case kFileSystemFileHandleTag:
      return V8FileSystemFileHandle::IsExposed(execution_context);
    case kFileSystemDirectoryHandleTag:
      return V8FileSystemDirectoryHandle::IsExposed(execution_context);""",
            """    case kFileSystemFileHandleTag:
    case kFileSystemDirectoryHandleTag:
      return false;""",
        ),
    ],
)

edit_file(
    SRC / "third_party/blink/renderer/bindings/modules/v8/serialization/serialized_track_params.cc",
    [
        ('#include "third_party/blink/renderer/modules/mediacapturefromelement/canvas_capture_media_stream_track.h"\n', ""),
        (
            """  } else if (dispatcher.ToMostDerived<CanvasCaptureMediaStreamTrack>()) {
    return SerializedTrackImplSubtype::kTrackImplSubtypeCanvasCapture;""",
            "",
        ),
        (
            """    case SerializedTrackImplSubtype::kTrackImplSubtypeCanvasCapture:
      return CanvasCaptureMediaStreamTrack::GetStaticWrapperTypeInfo();""",
            """    case SerializedTrackImplSubtype::kTrackImplSubtypeCanvasCapture:
      NOTREACHED();""",
        ),
    ],
)

# Purge any stale v8_file_system_* files in out/WebView3Release/gen/...
for stale_p in (OUT / "gen/third_party/blink/renderer/bindings/modules/v8").glob("v8_file_system_*"):
    stale_p.unlink()
    print("  Purged stale", stale_p.relative_to(OUT))

# Update ALL_DUAL_ELECTRON_FILES in eval_v040.py
edit_file(
    REPO / "dist/webview3/cut2/eval_v040.py",
    [
        (
            """ALL_DUAL_ELECTRON_FILES = [
    "build/args/webview3-release.gn",
    "build/electron_paks.gni",
    "build/zip.py",
    "BUILD.gn",
    "chromium_src/BUILD.gn",
    "script/webview3/release.ps1",
    "shell/browser/electron_browser_client.cc",
    "shell/browser/ui/inspectable_web_contents.cc",
]""",
            """ALL_DUAL_ELECTRON_FILES = [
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
]""",
        )
    ],
)

print("\n=== Verifying all 10 dual-synced Electron files ===")
for rel in ALL_DUAL_ELECTRON_FILES:
    h_out = hashlib.sha256((REPO / rel).read_bytes()).hexdigest()
    h_in = hashlib.sha256((INNER_E / rel).read_bytes()).hexdigest()
    assert h_out == h_in, f"Dual-tree mismatch on {rel}: {h_out} != {h_in}"
    print(f"  [SYNC OK] {rel:48s} {h_out[:16]}")

env = dict(os.environ, PYTHONUTF8="1", DEPOT_TOOLS_UPDATE="0", DEPOT_TOOLS_WIN_TOOLCHAIN="0")
env["PATH"] = r"D:\Github\depot_tools;" + str(SRC / "buildtools/win") + ";" + env.get("PATH", "")

print("\n=== Running gn gen out/WebView3Release under lock.py build ===", flush=True)
r_gn = sp.run(
    [sys.executable, str(LOCK), "build", "--", str(SRC / "buildtools/win/gn.exe"), "gen", "out/WebView3Release"],
    cwd=str(SRC),
    env=env,
    capture_output=True,
    text=True,
    creationflags=CREATE_NO_WINDOW,
)
print(r_gn.stdout)
if r_gn.returncode != 0:
    print(r_gn.stderr)
    raise RuntimeError(f"gn gen failed (rc={r_gn.returncode})")
print("ALL v0.4.0 LINK FIXES APPLIED & GN GEN SUCCEEDED!")
