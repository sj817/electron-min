// Copyright (c) 2026 Anthropic, PBC.
// Use of this source code is governed by the MIT license that can be
// found in the LICENSE file.

#ifndef ELECTRON_SHELL_BROWSER_WEBVIEW3_WORKING_SET_TRIMMER_H_
#define ELECTRON_SHELL_BROWSER_WEBVIEW3_WORKING_SET_TRIMMER_H_

#include <map>
#include <memory>

#include "base/process/process_handle.h"
#include "base/time/time.h"
#include "base/timer/timer.h"

namespace base {
class ProcessMetrics;
}

namespace electron {

// Empties the working set of every process of the app once it has been idle
// (under 1% of a core) for a while: the browser, renderers, GPU and utility
// processes. Pages move to the system's standby/modified lists -- what Windows
// does anyway under memory pressure -- and come back on first touch. A process
// is trimmed once per idle stretch; it must be active again to be re-armed.
//
// --webview3-trim-idle=SECONDS sets the idle time; 0 leaves working sets alone.
// While this process is idle it also drops Node's unpacked builtin sources,
// which frees memory rather than moving it. Windows only.
class WorkingSetTrimmer {
 public:
  static std::unique_ptr<WorkingSetTrimmer> MaybeCreate();

  explicit WorkingSetTrimmer(base::TimeDelta idle_time);
  ~WorkingSetTrimmer();

  WorkingSetTrimmer(const WorkingSetTrimmer&) = delete;
  WorkingSetTrimmer& operator=(const WorkingSetTrimmer&) = delete;

 private:
  struct Tracked {
    Tracked();
    ~Tracked();
    std::unique_ptr<base::ProcessMetrics> metrics;
    base::TimeDelta last_cpu;
    base::TimeDelta idle_for;
    bool trimmed = false;
    bool seen = false;
  };

  void Sample();
  void Visit(base::ProcessHandle handle);

  const base::TimeDelta idle_time_;
  base::RepeatingTimer timer_;
  std::map<base::ProcessId, Tracked> tracked_;
};

}  // namespace electron

#endif  // ELECTRON_SHELL_BROWSER_WEBVIEW3_WORKING_SET_TRIMMER_H_
