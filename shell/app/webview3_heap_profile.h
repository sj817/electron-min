// Copyright (c) 2026 Anthropic, PBC.
// Use of this source code is governed by the MIT license that can be
// found in the LICENSE file.

#ifndef ELECTRON_SHELL_APP_WEBVIEW3_HEAP_PROFILE_H_
#define ELECTRON_SHELL_APP_WEBVIEW3_HEAP_PROFILE_H_

namespace electron {

// Diagnostic only. With WEBVIEW3_HEAP_PROFILE=<directory> set, every process
// samples live allocations (one per 16 KiB on average, with call stacks) and,
// WEBVIEW3_HEAP_PROFILE_DELAY seconds (default 60) after start, writes them
// to <directory>/heap-<pid>.txt for offline symbolization.
bool WebView3HeapProfileRequested();
void MaybeStartWebView3HeapProfile();

}  // namespace electron

#endif  // ELECTRON_SHELL_APP_WEBVIEW3_HEAP_PROFILE_H_
