// Copyright (c) 2026 Anthropic, PBC.
// Use of this source code is governed by the MIT license that can be
// found in the LICENSE file.

#ifndef ELECTRON_SHELL_APP_WEBVIEW3_READ_ONLY_HEAP_H_
#define ELECTRON_SHELL_APP_WEBVIEW3_READ_ONLY_HEAP_H_

namespace electron {

// Lets V8 map its read-only heap from v8_read_only_heap.bin, next to the
// executable, instead of building it in private memory in every process
// (v8/include/v8-read-only-heap-image.h). Does nothing without that file. Must
// run before V8 starts and, in child processes, before the sandbox is locked
// down.
//
// script/webview3/release.ps1 makes the file: with
// WEBVIEW3_DUMP_READ_ONLY_HEAP=<directory> set, every process that is not
// sandboxed writes its read-only heap to <directory>/<pid>.bin.
void SetUpWebView3ReadOnlyHeap();

}  // namespace electron

#endif  // ELECTRON_SHELL_APP_WEBVIEW3_READ_ONLY_HEAP_H_
