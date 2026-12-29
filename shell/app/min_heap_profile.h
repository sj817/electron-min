// Copyright (c) 2026 Anthropic, PBC.
// Use of this source code is governed by the MIT license that can be
// found in the LICENSE file.

#ifndef ELECTRON_SHELL_APP_MIN_HEAP_PROFILE_H_
#define ELECTRON_SHELL_APP_MIN_HEAP_PROFILE_H_

namespace electron {

// Diagnostic only. With ELECTRON_MIN_HEAP_PROFILE=<directory> set, every process
// samples live allocations (one per 16 KiB on average, with call stacks) and,
// ELECTRON_MIN_HEAP_PROFILE_DELAY seconds (default 60) after start, writes them
// to <directory>/heap-<pid>.txt for offline symbolization.
bool ElectronMinHeapProfileRequested();
void MaybeStartElectronMinHeapProfile();

}  // namespace electron

#endif  // ELECTRON_SHELL_APP_MIN_HEAP_PROFILE_H_
