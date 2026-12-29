import os
import re
import subprocess as sp
import sys

src = "D:/Github/electron/dist/cr161/src"


def rep(rel, fn):
    p = os.path.join(src, rel)
    raw = open(p, "rb").read()
    nl = b"\r\n" if b"\r\n" in raw else b"\n"
    old_t = raw.decode("utf-8").replace("\r\n", "\n")
    new_t = fn(old_t)
    assert new_t != old_t, f"No change in {rel}"
    open(p + ".tmp_p6", "wb").write(new_t.encode("utf-8").replace(b"\n", nl))
    os.replace(p + ".tmp_p6", p)
    print("Fixed:", rel, flush=True)


def write_whole(rel, text):
    p = os.path.join(src, rel)
    raw = open(p, "rb").read()
    nl = b"\r\n" if b"\r\n" in raw else b"\n"
    open(p + ".tmp_p6", "wb").write(text.replace("\r\n", "\n").encode("utf-8").replace(b"\n", nl))
    os.replace(p + ".tmp_p6", p)
    print("Rewrote:", rel, flush=True)


# 1. [Block 1] svg_graphics_element.cc: remove unused HasValidBoundingBoxForContainer
rep(
    "third_party/blink/renderer/core/svg/svg_graphics_element.cc",
    lambda t: re.sub(
        r"\nnamespace \{\n\nbool HasValidBoundingBoxForContainer\([\s\S]*?\}  // namespace\n",
        "\n",
        t,
        count=1,
    ),
)

# 2. [Block 2] performance_timing_for_reporting.cc: include paint_timing.h
rep(
    "third_party/blink/renderer/core/timing/performance_timing_for_reporting.cc",
    lambda t: t.replace(
        '#include "third_party/blink/renderer/core/timing/performance.h"\n',
        '#include "third_party/blink/renderer/core/paint/timing/paint_timing.h"\n'
        '#include "third_party/blink/renderer/core/timing/performance.h"\n',
        1,
    ),
)

# 3. [Block 3] mojo_interface_interceptor.cc: include std_lib_extras.h for DEFINE_STATIC_LOCAL
rep(
    "third_party/blink/renderer/core/mojo/test/mojo_interface_interceptor.cc",
    lambda t: t.replace(
        '#include "third_party/blink/renderer/platform/wtf/text/string_utf8_adaptor.h"\n',
        '#include "third_party/blink/renderer/platform/wtf/std_lib_extras.h"\n'
        '#include "third_party/blink/renderer/platform/wtf/text/string_utf8_adaptor.h"\n',
        1,
    ),
)

# 4. [Block 4] css_selector_parser.cc: restore full 2,659-line file from cut2-wave5-868k,
#    restore full WebKit custom pseudo-element allowlist (06:25 visual fidelity),
#    and replace ONLY the definition of RecordUsageAndDeprecationsOneSelector (:visited walk).
orig_css_sel = sp.check_output(
    [
        "git",
        "-C",
        src,
        "show",
        "refs/webview3/cut2-wave5-868k:third_party/blink/renderer/core/css/parser/css_selector_parser.cc",
    ]
).decode("utf-8").replace("\r\n", "\n")

webkit_pseudo_helper = """
bool IsKnownWebKitCustomPseudoElement(const AtomicString& name) {
  static constexpr const char* kKnownPseudos[] = {
      "cue",
      "-internal-media-controls-overlay-cast-button",
      "-webkit-calendar-picker-indicator",
      "-webkit-color-swatch",
      "-webkit-color-swatch-wrapper",
      "-webkit-date-and-time-value",
      "-webkit-datetime-edit",
      "-webkit-datetime-edit-ampm-field",
      "-webkit-datetime-edit-day-field",
      "-webkit-datetime-edit-fields-wrapper",
      "-webkit-datetime-edit-hour-field",
      "-webkit-datetime-edit-millisecond-field",
      "-webkit-datetime-edit-minute-field",
      "-webkit-datetime-edit-month-field",
      "-webkit-datetime-edit-second-field",
      "-webkit-datetime-edit-text",
      "-webkit-datetime-edit-week-field",
      "-webkit-datetime-edit-year-field",
      "-webkit-file-upload-button",
      "-webkit-inner-spin-button",
      "-webkit-input-placeholder",
      "-webkit-media-controls",
      "-webkit-media-controls-current-time-display",
      "-webkit-media-controls-enclosure",
      "-webkit-media-controls-fullscreen-button",
      "-webkit-media-controls-mute-button",
      "-webkit-media-controls-overlay-enclosure",
      "-webkit-media-controls-overlay-play-button",
      "-webkit-media-controls-panel",
      "-webkit-media-controls-play-button",
      "-webkit-media-controls-timeline",
      "-webkit-media-controls-timeline-container",
      "-webkit-media-controls-time-remaining-display",
      "-webkit-media-controls-toggle-closed-captions-button",
      "-webkit-media-controls-volume-slider",
      "-webkit-media-slider-container",
      "-webkit-media-slider-thumb",
      "-webkit-media-text-track-container",
      "-webkit-media-text-track-display",
      "-webkit-media-text-track-region",
      "-webkit-media-text-track-region-container",
      "-webkit-meter-bar",
      "-webkit-meter-even-less-good-value",
      "-webkit-meter-inner-element",
      "-webkit-meter-optimum-value",
      "-webkit-meter-suboptimum-value",
      "-webkit-progress-bar",
      "-webkit-progress-inner-element",
      "-webkit-progress-value",
      "-webkit-search-cancel-button",
      "-webkit-slider-container",
      "-webkit-slider-runnable-track",
      "-webkit-slider-thumb",
      "-webkit-textfield-decoration-container",
  };
  for (const char* known : kKnownPseudos) {
    if (name == known) {
      return true;
    }
  }
  return false;
}
"""

def build_fixed_css_sel(t):
    # Match ONLY the definition (with `{`) at line ~2548, never forward decls
    defn_anchor = (
        "}  // namespace\n\n"
        "static void RecordUsageAndDeprecationsOneSelector(\n"
        "    const CSSSelector* selector,\n"
        "    const CSSParserContext* context,\n"
        "    CSSNestingType nesting_type,\n"
        "    bool* has_visited_pseudo) {"
    )
    assert defn_anchor in t, "Missing defn_anchor in css_selector_parser.cc"
    end_anchor = "bool CSSSelectorParser::ContainsUnknownWebkitPseudoElements("
    i1 = t.index(defn_anchor)
    i2 = t.index(end_anchor, i1)
    replacement = (
        webkit_pseudo_helper
        + "\n}  // namespace\n\n"
        "static void RecordUsageAndDeprecationsOneSelector(\n"
        "    const CSSSelector* selector,\n"
        "    const CSSParserContext* context,\n"
        "    CSSNestingType nesting_type,\n"
        "    bool* has_visited_pseudo) {\n"
        "  if (selector->GetPseudoType() == CSSSelector::kPseudoVisited &&\n"
        "      has_visited_pseudo) {\n"
        "    *has_visited_pseudo = true;\n"
        "  }\n"
        "  if (selector->SelectorList()) {\n"
        "    for (const CSSSelector* current = selector->SelectorList()->First();\n"
        "         current; current = current->NextSimpleSelector()) {\n"
        "      RecordUsageAndDeprecationsOneSelector(current, context, nesting_type,\n"
        "                                            has_visited_pseudo);\n"
        "    }\n"
        "  }\n"
        "}\n\n"
        "void CSSSelectorParser::RecordUsageAndDeprecations(\n"
        "    const base::span<CSSSelector> selector_vector,\n"
        "    CSSNestingType nesting_type,\n"
        "    bool* has_visited_pseudo) {\n"
        "  if (!has_visited_pseudo || context_->Mode() == kUASheetMode) {\n"
        "    return;\n"
        "  }\n"
        "  for (const CSSSelector& current : selector_vector) {\n"
        "    RecordUsageAndDeprecationsOneSelector(&current, context_, nesting_type,\n"
        "                                          has_visited_pseudo);\n"
        "  }\n"
        "}\n\n"
    )
    t = t[:i1] + replacement + t[i2:]
    old_check = (
        "    WebFeature feature = FeatureForWebKitCustomPseudoElement(current.Value());\n"
        "    if (feature == WebFeature::kCSSSelectorWebkitUnknownPseudo) {\n"
        "      return true;\n"
        "    }"
    )
    assert old_check in t, "Missing old_check in css_selector_parser.cc"
    t = t.replace(
        old_check,
        "    if (!IsKnownWebKitCustomPseudoElement(current.Value())) {\n"
        "      return true;\n"
        "    }",
        1,
    )
    assert len(t.splitlines()) > 2500, f"Unexpected short css_selector_parser.cc: {len(t.splitlines())}"
    return t


write_whole(
    "third_party/blink/renderer/core/css/parser/css_selector_parser.cc",
    build_fixed_css_sel(orig_css_sel),
)

# 5. [Block 5] animation_frame_timing_monitor.cc: include chrome_client.h
rep(
    "third_party/blink/renderer/core/frame/animation_frame_timing_monitor.cc",
    lambda t: t.replace(
        '#include "third_party/blink/renderer/core/frame/local_frame.h"\n',
        '#include "third_party/blink/renderer/core/frame/local_frame.h"\n'
        '#include "third_party/blink/renderer/core/page/chrome_client.h"\n',
        1,
    ),
)

# 6. [Block 6] media_source.cc: remove unreachable code after WebCodecs SourceBufferConfig throw
rep(
    "third_party/blink/renderer/modules/mediasource/media_source.cc",
    lambda t: re.sub(
        r"  std::unique_ptr<media::AudioDecoderConfig> audio_config;\n"
        r"  std::unique_ptr<media::VideoDecoderConfig> video_config;\n"
        r"  String console_message;\n\n"
        r"  // WebView3: WebCodecs AudioDecoder/VideoDecoder cut\.[\s\S]*?  return source_buffer;\n\}",
        '  // WebView3: WebCodecs AudioDecoder/VideoDecoder cut.\n'
        '  LogAndThrowDOMException(exception_state,\n'
        '                          DOMExceptionCode::kNotSupportedError,\n'
        '                          "WebCodecs SourceBufferConfig is not supported.");\n'
        '  return nullptr;\n}',
        t,
        count=1,
    ),
)

# 7. [Block 7] navigation_entry_impl.cc: 22-arg CommonNavigationParams::New
rep(
    "content/browser/renderer_host/navigation_entry_impl.cc",
    lambda t: t.replace(
        "      network::mojom::CSPDisposition::CHECK, std::vector<int>(), std::string(),",
        "      network::mojom::CSPDisposition::CHECK, std::string(),",
        1,
    ),
)

# 8. [Block 8] devtools_preload_storage.{h,cc}: drop deleted prefetch_status.h & preload_handler.h
rep(
    "content/browser/devtools/devtools_preload_storage.h",
    lambda t: t.replace(
        '#include "content/browser/preloading/prefetch/prefetch_status.h"\n',
        "",
        1,
    ).replace(
        "namespace content {\n",
        "namespace content {\n\n"
        "enum class PrefetchStatus {\n"
        "  kPrefetchEvictedAfterCandidateRemoved,\n"
        "};\n",
        1,
    ),
)

rep(
    "content/browser/devtools/devtools_preload_storage.cc",
    lambda t: t.replace(
        '#include "content/browser/devtools/protocol/preload_handler.h"\n',
        "",
        1,
    ),
)

# 9. [Block 9] navigation_controller_impl.cc: 22-arg CommonNavigationParams::New
rep(
    "content/browser/renderer_host/navigation_controller_impl.cc",
    lambda t: t.replace(
        "          std::vector<int>(), params.href_translate,",
        "          params.href_translate,",
        1,
    ),
)

# 10. [Block 10] service_worker_{hid,usb}_delegate_observer.h: implement pure virtual RegistrationAdded/Removed
for rel in [
    "content/browser/service_worker/service_worker_hid_delegate_observer.h",
    "content/browser/service_worker/service_worker_usb_delegate_observer.h",
]:
    rep(
        rel,
        lambda t: t.replace(
            "  ~ServiceWorker",
            " private:\n"
            "  void RegistrationAdded(int64_t) override {}\n"
            "  void RegistrationRemoved(int64_t) override {}\n"
            " public:\n"
            "  ~ServiceWorker",
            1,
        ),
    )

# 11. [Block 11] navigation_url_loader_impl.cc: remove unused IsSameOriginRedirect
rep(
    "content/browser/loader/navigation_url_loader_impl.cc",
    lambda t: re.sub(
        r"\nbool IsSameOriginRedirect\(const std::vector<GURL>& url_chain\) \{[\s\S]*?\n\}\n",
        "\n",
        t,
        count=1,
    ),
)

# 12. [Block 12] browser_child_process_host_impl.cc: remove unused GetCoordinatorClientProcessType
rep(
    "content/browser/browser_child_process_host_impl.cc",
    lambda t: re.sub(
        r"\nmemory_instrumentation::mojom::ProcessType GetCoordinatorClientProcessType\([\s\S]*?\n\}\n",
        "\n",
        t,
        count=1,
    ),
)

# 13. [Block 13] ui/webui/mojo_web_ui_controller.cc: remove kWebUiHistograms
rep(
    "ui/webui/mojo_web_ui_controller.cc",
    lambda t: t.replace(
        "  if (enable_chrome_histograms) {\n"
        "    bindings.Put(content::BindingsPolicyValue::kWebUiHistograms);\n"
        "  }",
        "  (void)enable_chrome_histograms;",
        1,
    ),
)

# 14. [Block 14] platform_notification_context_impl.cc: fix 16 `) {{` double-brace typos
rep(
    "content/browser/notifications/platform_notification_context_impl.cc",
    lambda t: t.replace(") {{\n", ") {\n"),
)

# 15. [Block 15] navigation_request.cc: remove unused ready_to_commit_time
rep(
    "content/browser/renderer_host/navigation_request.cc",
    lambda t: t.replace(
        "  base::TimeTicks ready_to_commit_time = base::TimeTicks::Now();\n",
        "",
        1,
    ),
)

# 16. [Block 16] render_frame_host_manager.cc: include runtime_feature_state_document_data.h
rep(
    "content/browser/renderer_host/render_frame_host_manager.cc",
    lambda t: t.replace(
        '#include "content/browser/agent_cluster_key.h"\n',
        '#include "content/browser/agent_cluster_key.h"\n'
        '#include "content/public/browser/runtime_feature_state/runtime_feature_state_document_data.h"\n',
        1,
    ),
)

# 17. [Block 17] browser_child_process_host_impl_receiver_bindings.cc: include content_client.h
rep(
    "content/browser/browser_child_process_host_impl_receiver_bindings.cc",
    lambda t: t.replace(
        '#include "content/public/common/content_features.h"\n',
        '#include "content/public/common/content_client.h"\n'
        '#include "content/public/common/content_features.h"\n',
        1,
    ),
)

# 18. [Block 18] media_internals_cdm_helper.cc: keep only SerializeUpdate in anonymous namespace
write_whole(
    "content/browser/media/media_internals_cdm_helper.cc",
    """// Copyright 2021 The Chromium Authors
// Use of this source code is governed by a BSD-style license that can be
// found in the LICENSE file.

#include "content/browser/media/media_internals_cdm_helper.h"

#include <string_view>

#include "base/values.h"
#include "content/browser/media/media_internals.h"
#include "content/public/browser/web_ui.h"

namespace content {

namespace {

std::u16string SerializeUpdate(std::string_view function,
                               const base::ListValue& value) {
  base::ValueView args[] = {value};
  return content::WebUI::GetJavascriptCall(function, args);
}

}  // namespace

MediaInternalsCdmHelper::MediaInternalsCdmHelper() = default;

MediaInternalsCdmHelper::~MediaInternalsCdmHelper() = default;

void MediaInternalsCdmHelper::GetRegisteredCdms() {
  // WebView3: EME / CdmRegistry cut.
  base::ListValue cdm_list;
  return MediaInternals::GetInstance()->SendUpdate(
      SerializeUpdate("media.updateRegisteredCdms", cdm_list));
}

}  // namespace content
""",
)

# 19. [Block 19] oak_ct_verifier.cc: fail closed without removed NetworkContext::VerifyCert
write_whole(
    "components/private_ai/attestation/oak_ct_verifier.cc",
    """// Copyright 2026 The Chromium Authors
// Use of this source code is governed by a BSD-style license that can be
// found in the LICENSE file.

#include "components/private_ai/attestation/oak_ct_verifier.h"

#include <array>
#include <string>
#include <string_view>
#include <utility>

#include "base/containers/span.h"
#include "base/functional/callback.h"
#include "base/strings/strcat.h"
#include "base/strings/string_util.h"
#include "components/base32/base32.h"
#include "crypto/hash.h"

namespace private_ai {

// static
std::optional<std::string> OakCtVerifier::ComputeContentId(
    base::span<const uint8_t> content) {
  if (content.empty()) {
    return std::nullopt;
  }

  std::array<uint8_t, crypto::hash::kSha256Size> hash =
      crypto::hash::Sha256(content);

  std::string base32_encoded =
      base32::Base32Encode(hash, base32::Base32EncodePolicy::OMIT_PADDING);
  std::string content_id = base::ToLowerASCII(base32_encoded);

  if (content_id.length() != kContentIdLength) {
    return std::nullopt;
  }

  return content_id;
}

// static
std::optional<std::string> OakCtVerifier::BuildOakCtHostname(
    base::span<const uint8_t> tca_root_pem,
    std::string_view namespace_str,
    std::string_view base_domain) {
  std::optional<std::string> content_id = ComputeContentId(tca_root_pem);
  if (!content_id.has_value() || namespace_str.empty() || base_domain.empty()) {
    return std::nullopt;
  }
  return base::StrCat({*content_id, ".", namespace_str, ".", base_domain});
}

// static
void OakCtVerifier::Verify(network::mojom::NetworkContext* network_context,
                           base::span<const uint8_t> tca_root_pem,
                           base::span<const uint8_t> oakct_chain_pem,
                           std::string_view namespace_str,
                           std::string_view base_domain,
                           VerifyCallback callback) {
  (void)oakct_chain_pem;
  if (!BuildOakCtHostname(tca_root_pem, namespace_str, base_domain).has_value()) {
    std::move(callback).Run(Result::kInvalidTcaRoot);
    return;
  }
  if (!network_context) {
    std::move(callback).Run(Result::kNoNetworkContext);
    return;
  }
  std::move(callback).Run(Result::kCertVerifyFailed);
}

}  // namespace private_ai
""",
)

print("All 19 Pass-6 fixes applied cleanly!", flush=True)

env = dict(os.environ, PYTHONUTF8="1", DEPOT_TOOLS_UPDATE="0", DEPOT_TOOLS_WIN_TOOLCHAIN="0")
env["PATH"] = r"D:\Github\depot_tools;" + env.get("PATH", "")
siso = os.path.join(src, "third_party/siso/cipd/siso.exe")
lock = "D:/Github/electron/script/webview3/lock.py"

cmd = [
    sys.executable,
    lock,
    "build",
    "--",
    siso,
    "ninja",
    "-C",
    "out/WebView3Release",
    "-offline",
    "-local_jobs=12",
    "-k",
    "100",
    "electron",
    "electron:electron_dist_zip",
]
print("Running:", " ".join(cmd), flush=True)
r1 = sp.run(cmd, cwd=src, env=env)
sys.exit(r1.returncode)
