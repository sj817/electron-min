// Copyright (c) 2026 Anthropic, PBC.
// Use of this source code is governed by the MIT license that can be
// found in the LICENSE file.

#ifndef ELECTRON_SHELL_COMMON_WEBVIEW3_COLD_MEMORY_H_
#define ELECTRON_SHELL_COMMON_WEBVIEW3_COLD_MEMORY_H_

namespace base {
class CommandLine;
}

namespace electron {

// --webview3-pack-cold-memory: compresses the malloc memory, Blink's heap and
// the array buffers that an idle process does not use (cold_memory_win.h).
// Child processes inherit the switch. With --webview3-trace-cold-memory=FILE,
// every process appends what it did to a file, if it can open it.
extern const char kWebView3PackColdMemorySwitch[];
// --webview3-pack-sandboxed-memory: in addition, the same for renderers in the
// sandbox.
extern const char kWebView3PackSandboxedMemorySwitch[];
extern const char kWebView3TraceColdMemorySwitch[];

// Early during startup, before V8 is initialized and most threads are started.
void MaybeInitializeColdMemoryPacking(const base::CommandLine& command_line);

// Once the thread pool runs tasks. Does nothing without the switch.
void MaybeStartColdMemoryPacking();

}  // namespace electron

#endif  // ELECTRON_SHELL_COMMON_WEBVIEW3_COLD_MEMORY_H_
