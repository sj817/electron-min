// Copyright (c) 2026 Anthropic, PBC.
// Use of this source code is governed by the MIT license that can be
// found in the LICENSE file.

#ifndef ELECTRON_SHELL_COMMON_LOOP_WAKEUP_WIN_H_
#define ELECTRON_SHELL_COMMON_LOOP_WAKEUP_WIN_H_

namespace electron {

// While the system sleeps, the time that a libuv loop has left to wait does not
// pass, so its timers would be late afterwards. libuv can wake its loops, but
// loads powrprof.dll for that. These use Chromium's power monitor instead.

// To be called before there is a loop, and only if the second one follows.
void KeepLoopsFromDetectingWakeup();
// Has to be called on a sequence.
void WakeLoopsAfterResume();

}  // namespace electron

#endif  // ELECTRON_SHELL_COMMON_LOOP_WAKEUP_WIN_H_
