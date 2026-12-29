// Copyright (c) 2026 Anthropic, PBC.
// Use of this source code is governed by the MIT license that can be
// found in the LICENSE file.

#ifndef ELECTRON_SHELL_APP_ELECTRON_MIN_MEMORY_PRESET_H_
#define ELECTRON_SHELL_APP_ELECTRON_MIN_MEMORY_PRESET_H_

namespace base {
class CommandLine;
}

namespace electron {

// electron-min memory presets, chosen (first match wins) by
//   --min-memory-preset=<name>
//   ELECTRON_MIN_MEMORY_PRESET=<name>
//   "minMemoryPreset": "<name>" in the app's package.json
//   the build default (GN arg electron_min_memory_preset)
// Names: off, default, balanced, lean. Each level adds to the previous one:
//   default   V8 flags for idle memory, fewer threads, compressed strings
//   balanced  --enable-features=NetworkServiceInProcess2
//   lean      --disable-gpu --in-process-gpu
// Explicit switches given by the app or user always win. Must run in the
// browser process before V8, the feature list and any child process start.
void ApplyElectronMinMemoryPreset(base::CommandLine* command_line);

}  // namespace electron

#endif  // ELECTRON_SHELL_APP_ELECTRON_MIN_MEMORY_PRESET_H_
