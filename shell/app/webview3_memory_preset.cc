// Copyright (c) 2026 Anthropic, PBC.
// Use of this source code is governed by the MIT license that can be
// found in the LICENSE file.

#include "shell/app/webview3_memory_preset.h"

#include <optional>
#include <string>
#include <string_view>

#include "base/base_switches.h"
#include "base/command_line.h"
#include "base/environment.h"
#include "base/files/file_path.h"
#include "base/json/json_reader.h"
#include "base/strings/string_split.h"
#include "base/strings/string_util.h"
#include "base/values.h"
#include "content/public/common/content_switches.h"
#include "electron/buildflags/buildflags.h"
#include "shell/common/asar/asar_util.h"
#include "shell/common/node_bindings.h"
#include "shell/common/thread_restrictions.h"
#include "third_party/blink/public/common/switches.h"

namespace electron {

namespace {

constexpr char kPresetSwitch[] = "webview3-memory-preset";
constexpr char kPresetEnv[] = "WEBVIEW3_MEMORY_PRESET";
constexpr char kPresetPackageKey[] = "webview3MemoryPreset";

// Measured on massCode (script/webview3/memory-report.md): 4 MiB keeps the
// memory win of smaller limits with fewer, shorter young-generation GCs.
constexpr char kSemiSpaceFlag[] = "--max-semi-space-size=4";
// Commits the pages of large WebAssembly memories when they are first used
// (v8/src/trap-handler/trap-handler.h); modules often declare far more.
constexpr char kWasmLazyCommitFlag[] = "--wasm-lazy-commit";
// Drops compiled code that has not run recently and compacts the heap once an
// isolate has been quiet for ten seconds (v8/src/heap/idle-heap-reducer.h).
constexpr char kIdleHeapReductionFlag[] = "--idle-heap-reduction";
// Lets those reductions shrink the string table, too.
constexpr char kShrinkStringTableFlag[] = "--shrink-string-table";
// Gives the free pages inside of Oilpan (Blink's GC heap) blocks back during
// those reductions. Off upstream on Windows, where V8 does not discard memory.
constexpr char kOilpanDecommitFlag[] = "--cppgc-decommit-free-memory";
// Compresses those memories while their isolate is idle.
constexpr char kWasmIdlePackingFlag[] = "--wasm-idle-packing";
// Does the same with the parts of the JavaScript heap that are not used while
// the isolate is idle (v8/src/heap/idle-heap-packer.h).
constexpr char kIdleHeapPackingFlag[] = "--idle-heap-packing";
constexpr char kNetworkInProcessFeature[] = "NetworkServiceInProcess2";
constexpr char kCompressParkableStringsFeature[] = "CompressParkableStrings";
constexpr char kLessAggressiveParkableStringFeature[] =
    "LessAggressiveParkableString";
// Backs PartitionAlloc's periodic reclaim off while there is nothing to
// reclaim, so it stops faulting trimmed pages back into idle processes.
constexpr char kAdaptiveReclaimFeature[] =
    "PartitionAllocAdaptiveMemoryReclaimInterval";
// Asks for the frequency of the processors once per second, for as long as the
// app runs. Only powerMonitor's 'speed-limit-change' event needs it.
constexpr char kPollSpeedLimitFeature[] = "PollSpeedLimit";
// Periodic jobs that only feed Chrome's statistics. They wake an idle app, and
// one makes the main process use everything it had compressed again.
constexpr char kGpuMetricsFeature[] = "CollectGpuMetrics";
constexpr char kCookieMetricsFeature[] = "RestrictedCookieManagerMetrics";
constexpr char kStringMetricsFeature[] = "ParkableStringMetrics";
// Caps every thread pool group and Node's V8 workers, and folds the audio and
// presentation groups into the foreground group (patched base thread pool).
constexpr char kLeanThreadsSwitch[] = "webview3-lean-threads";
// Seconds of idleness after which every process's working set is emptied
// (shell/browser/webview3_working_set_trimmer.h).
constexpr char kTrimIdleSwitch[] = "webview3-trim-idle";
// Keeps WebGL available in the lean preset, which otherwise does without the
// software renderer it needs there: a second WARP device in every app.
constexpr char kWebGLSwitch[] = "webview3-webgl";

enum class Preset { kOff = 0, kDefault = 1, kBalanced = 2, kLean = 3 };

std::optional<Preset> Parse(std::string_view name) {
  const std::string lower = base::ToLowerASCII(name);
  if (lower == "off")
    return Preset::kOff;
  if (lower == "default")
    return Preset::kDefault;
  if (lower == "balanced")
    return Preset::kBalanced;
  if (lower == "lean")
    return Preset::kLean;
  return std::nullopt;
}

// Same lookup order as LoadAppPackage(); only reads one string field.
std::optional<Preset> FromAppPackage() {
  ScopedAllowBlockingForElectron allow_blocking;
  const base::FilePath resources = GetResourcesPath();
  for (const auto* candidate :
       {FILE_PATH_LITERAL("app.asar"), FILE_PATH_LITERAL("app")}) {
    std::string json;
    if (!asar::ReadFileToString(
            resources.Append(candidate).Append(FILE_PATH_LITERAL("package.json")),
            &json)) {
      continue;
    }
    std::string_view view(json);
    if (view.starts_with("\xEF\xBB\xBF"))
      view.remove_prefix(3);
    std::optional<base::Value> manifest =
        base::JSONReader::Read(view, base::JSON_REPLACE_INVALID_CHARACTERS);
    if (!manifest || !manifest->is_dict())
      return std::nullopt;
    const std::string* value = manifest->GetDict().FindString(kPresetPackageKey);
    return value ? Parse(*value) : std::nullopt;
  }
  return std::nullopt;
}

Preset Choose(const base::CommandLine& command_line) {
  if (command_line.HasSwitch(kPresetSwitch)) {
    if (auto p = Parse(command_line.GetSwitchValueASCII(kPresetSwitch)))
      return *p;
  }
  if (std::optional<std::string> env =
          base::Environment::Create()->GetVar(kPresetEnv)) {
    if (auto p = Parse(*env))
      return *p;
  }
  if (auto p = FromAppPackage())
    return *p;
  return static_cast<Preset>(BUILDFLAG(WEBVIEW3_MEMORY_PRESET));
}

bool ListHas(const std::string& list, std::string_view feature) {
  for (std::string_view item : base::SplitStringPiece(
           list, ",", base::TRIM_WHITESPACE, base::SPLIT_WANT_NONEMPTY)) {
    // Entries may carry a field trial suffix ("Feature<Trial") or "*" prefix.
    if (item.starts_with('*'))
      item.remove_prefix(1);
    if (item.substr(0, item.find('<')) == feature)
      return true;
  }
  return false;
}

// Adds |feature| to --enable-features (|enable|) or --disable-features,
// unless the app already named it in either list.
void SetFeature(base::CommandLine* command_line,
                std::string_view feature,
                bool enable) {
  const std::string disabled =
      command_line->GetSwitchValueASCII(::switches::kDisableFeatures);
  const std::string enabled =
      command_line->GetSwitchValueASCII(::switches::kEnableFeatures);
  if (ListHas(disabled, feature) || ListHas(enabled, feature))
    return;
  std::string list = enable ? enabled : disabled;
  if (!list.empty())
    list += ',';
  list += feature;
  command_line->AppendSwitchASCII(
      enable ? ::switches::kEnableFeatures : ::switches::kDisableFeatures,
      list);
}

// Whether |js_flags| sets the V8 flag |name|, either way.
bool HasJsFlag(std::string_view js_flags, std::string_view name) {
  for (std::string_view flag :
       base::SplitStringPiece(js_flags, " ,", base::TRIM_WHITESPACE,
                              base::SPLIT_WANT_NONEMPTY)) {
    std::string normalized;
    base::ReplaceChars(flag.substr(0, flag.find('=')), "_", "-", &normalized);
    std::string_view given = base::TrimString(normalized, "-", base::TRIM_LEADING);
    if (given == name)
      return true;
    if (given.starts_with("no")) {
      given.remove_prefix(2);
      if (given.starts_with('-'))
        given.remove_prefix(1);
      if (given == name)
        return true;
    }
  }
  return false;
}

}  // namespace

void ApplyWebView3MemoryPreset(base::CommandLine* command_line) {
  const Preset preset = Choose(*command_line);
  if (preset == Preset::kOff)
    return;

  // V8 flags, unless the app already set them either way.
  const std::string app_js_flags =
      command_line->GetSwitchValueASCII(blink::switches::kJavaScriptFlags);
  std::string js_flags = app_js_flags;
  const auto add_js_flag = [&](std::string_view name, std::string_view flag) {
    if (HasJsFlag(app_js_flags, name))
      return;
    if (!js_flags.empty())
      js_flags += ' ';
    js_flags += flag;
  };
  if (!HasJsFlag(app_js_flags, "min-semi-space-size"))
    add_js_flag("max-semi-space-size", kSemiSpaceFlag);
  add_js_flag("wasm-lazy-commit", kWasmLazyCommitFlag);
  add_js_flag("idle-heap-reduction", kIdleHeapReductionFlag);
  add_js_flag("shrink-string-table", kShrinkStringTableFlag);
  add_js_flag("cppgc-decommit-free-memory", kOilpanDecommitFlag);
  add_js_flag("wasm-idle-packing", kWasmIdlePackingFlag);
  add_js_flag("idle-heap-packing", kIdleHeapPackingFlag);
  if (js_flags != app_js_flags) {
    command_line->AppendSwitchASCII(blink::switches::kJavaScriptFlags,
                                    js_flags);
  }

  if (!command_line->HasSwitch(kTrimIdleSwitch)) {
    command_line->AppendSwitchASCII(kTrimIdleSwitch,
                                    preset >= Preset::kLean ? "10" : "30");
  }

  if (!command_line->HasSwitch(kLeanThreadsSwitch)) {
    command_line->AppendSwitchASCII(kLeanThreadsSwitch,
                                    preset >= Preset::kLean ? "2" : "4");
  }

  // Compress script sources Blink holds for V8 once they have been unused for
  // a while, in the foreground too (upstream compresses them only on Linux and
  // Android, and only for backgrounded renderers). massCode renderer -13.5
  // MiB with no measurable cost (script/webview3/memory-report.md).
  SetFeature(command_line, kCompressParkableStringsFeature, true);
  SetFeature(command_line, kLessAggressiveParkableStringFeature, false);
  SetFeature(command_line, kAdaptiveReclaimFeature, true);

  if (preset >= Preset::kBalanced)
    SetFeature(command_line, kNetworkInProcessFeature, true);

  if (preset >= Preset::kLean) {
    SetFeature(command_line, kPollSpeedLimitFeature, false);
    SetFeature(command_line, kGpuMetricsFeature, false);
    SetFeature(command_line, kCookieMetricsFeature, false);
    SetFeature(command_line, kStringMetricsFeature, false);
    command_line->AppendSwitch(::switches::kDisableGpu);
    command_line->AppendSwitch(::switches::kInProcessGPU);
    if (!command_line->HasSwitch(kWebGLSwitch))
      command_line->AppendSwitch(::switches::kDisableSoftwareRasterizer);
  }
}

}  // namespace electron
