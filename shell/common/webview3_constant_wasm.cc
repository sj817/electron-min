// Copyright (c) 2026 Anthropic, PBC.
// Use of this source code is governed by the MIT license that can be
// found in the LICENSE file.

#include "shell/common/webview3_constant_wasm.h"

#include <cstddef>
#include <cstdint>

#include "base/compiler_specific.h"
#include "base/containers/span.h"
#include "shell/common/asar/asar_util.h"
#include "v8/include/v8-wasm-constant-bytes.h"

namespace electron {

namespace {

// Below this, looking for the module costs more than it saves.
constexpr size_t kMinSize = 16 * 1024;

const uint8_t* FindConstantWasm(const uint8_t* data, size_t size) {
  if (size < kMinSize)
    return nullptr;
  // SAFETY: V8 passes the bytes of a module.
  const auto bytes = UNSAFE_BUFFERS(base::span(data, size));
  const base::span<const uint8_t> constant =
      asar::FindMappedBytes(base::span_from_ref(bytes));
  return constant.empty() ? nullptr : constant.data();
}

}  // namespace

void SetUpWebView3ConstantWasm() {
  v8::SetFindConstantWasmBytes(&FindConstantWasm);
}

}  // namespace electron
