// Copyright (c) 2026 Anthropic, PBC.
// Use of this source code is governed by the MIT license that can be
// found in the LICENSE file.

#include "shell/browser/webview3_working_set_trimmer.h"

#include <windows.h>

#include <utility>

#include "base/command_line.h"
#include "base/functional/bind.h"
#include "base/functional/callback_helpers.h"
#include "base/process/process.h"
#include "base/process/process_metrics.h"
#include "base/strings/string_number_conversions.h"
#include "content/public/browser/browser_child_process_host_iterator.h"
#include "content/public/browser/child_process_data.h"
#include "content/public/browser/render_process_host.h"
#include "shell/common/node_includes.h"

namespace electron {

namespace {

constexpr char kTrimIdleSwitch[] = "webview3-trim-idle";
constexpr base::TimeDelta kSampleInterval = base::Seconds(5);
// Below this share of one core over a sample interval a process counts idle.
constexpr double kIdleCpuFraction = 0.01;

}  // namespace

WorkingSetTrimmer::Tracked::Tracked() = default;
WorkingSetTrimmer::Tracked::~Tracked() = default;

// static
std::unique_ptr<WorkingSetTrimmer> WorkingSetTrimmer::MaybeCreate() {
  const auto* command_line = base::CommandLine::ForCurrentProcess();
  int seconds = 0;
  if (!base::StringToInt(command_line->GetSwitchValueASCII(kTrimIdleSwitch),
                         &seconds) ||
      seconds < 0) {
    return nullptr;
  }
  return std::make_unique<WorkingSetTrimmer>(base::Seconds(seconds));
}

WorkingSetTrimmer::WorkingSetTrimmer(base::TimeDelta idle_time)
    : idle_time_(idle_time) {
  timer_.Start(FROM_HERE, kSampleInterval,
               base::BindRepeating(&WorkingSetTrimmer::Sample,
                                   base::Unretained(this)));
}

WorkingSetTrimmer::~WorkingSetTrimmer() = default;

void WorkingSetTrimmer::Sample() {
  for (auto& [pid, tracked] : tracked_)
    tracked.seen = false;

  Visit(base::GetCurrentProcessHandle());
  for (auto it = content::RenderProcessHost::AllHostsIterator(); !it.IsAtEnd();
       it.Advance()) {
    content::RenderProcessHost* host = it.GetCurrentValue();
    if (host->IsReady())
      Visit(host->GetProcess().Handle());
  }
  for (content::BrowserChildProcessHostIterator it; !it.Done(); ++it) {
    const base::Process& process = it.GetProcess();
    if (process.IsValid())
      Visit(process.Handle());
  }

  std::erase_if(tracked_, [](const auto& entry) { return !entry.second.seen; });
}

void WorkingSetTrimmer::Visit(base::ProcessHandle handle) {
  const base::ProcessId pid = base::GetProcId(handle);
  if (pid == base::kNullProcessId)
    return;
  Tracked& tracked = tracked_[pid];
  tracked.seen = true;
  if (!tracked.metrics) {
    tracked.metrics = base::ProcessMetrics::CreateProcessMetrics(handle);
    tracked.last_cpu = tracked.metrics->GetCumulativeCPUUsage().value_or(
        base::TimeDelta());
    return;
  }
  const base::TimeDelta cpu =
      tracked.metrics->GetCumulativeCPUUsage().value_or(tracked.last_cpu);
  const base::TimeDelta used = cpu - tracked.last_cpu;
  tracked.last_cpu = cpu;

  if (used > kSampleInterval * kIdleCpuFraction) {
    // Active again: re-arm, so the next idle stretch trims once more.
    tracked.idle_for = base::TimeDelta();
    tracked.trimmed = false;
    return;
  }
  tracked.idle_for += kSampleInterval;
  if (handle == base::GetCurrentProcessHandle())
    node::EvictUnpackedBuiltinSources();
  if (idle_time_.is_zero() || tracked.trimmed || tracked.idle_for < idle_time_)
    return;
  // Moves the process's private pages to the standby/modified lists; they
  // come back on first touch. (SIZE_T)-1 for both limits empties the set.
  ::SetProcessWorkingSetSize(handle, static_cast<SIZE_T>(-1),
                             static_cast<SIZE_T>(-1));
  tracked.trimmed = true;
}

}  // namespace electron
