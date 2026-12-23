// Copyright (c) 2026 Anthropic, PBC.
// Use of this source code is governed by the MIT license that can be
// found in the LICENSE file.

#include "shell/common/loop_wakeup_win.h"

#include "base/no_destructor.h"
#include "base/power_monitor/power_monitor.h"
#include "base/power_monitor/power_observer.h"

// In libuv's src/win/internal.h and detect-wakeup.c.
extern "C" {
void uv__wake_all_loops(void);
extern int uv__embedder_detects_wakeup;
}

namespace electron {

namespace {

class LoopWaker final : public base::PowerSuspendObserver {
 public:
  LoopWaker() {
    base::PowerMonitor::GetInstance()->AddPowerSuspendObserver(this);
  }
  ~LoopWaker() override = default;

  // disable copy
  LoopWaker(const LoopWaker&) = delete;
  LoopWaker& operator=(const LoopWaker&) = delete;

  // base::PowerSuspendObserver:
  void OnResume() override { uv__wake_all_loops(); }
};

}  // namespace

void KeepLoopsFromDetectingWakeup() {
  uv__embedder_detects_wakeup = 1;
}

void WakeLoopsAfterResume() {
  static base::NoDestructor<LoopWaker> waker;
}

}  // namespace electron
