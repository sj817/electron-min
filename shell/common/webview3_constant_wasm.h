// Copyright (c) 2026 Anthropic, PBC.
// Use of this source code is governed by the MIT license that can be
// found in the LICENSE file.

#ifndef ELECTRON_SHELL_COMMON_WEBVIEW3_CONSTANT_WASM_H_
#define ELECTRON_SHELL_COMMON_WEBVIEW3_CONSTANT_WASM_H_

namespace electron {

// Lets V8 use the bytes of WebAssembly modules from asar archives in place, in
// the archive that this process has mapped, instead of keeping a copy
// (v8/include/v8-wasm-constant-bytes.h). Must run before a script does.
void SetUpWebView3ConstantWasm();

}  // namespace electron

#endif  // ELECTRON_SHELL_COMMON_WEBVIEW3_CONSTANT_WASM_H_
