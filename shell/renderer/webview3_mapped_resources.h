// Copyright (c) 2026 Anthropic, PBC.
// Use of this source code is governed by the MIT license that can be
// found in the LICENSE file.

#ifndef ELECTRON_SHELL_RENDERER_WEBVIEW3_MAPPED_RESOURCES_H_
#define ELECTRON_SHELL_RENDERER_WEBVIEW3_MAPPED_RESOURCES_H_

namespace electron {

// Lets Blink use the scripts that a page loads from an asar archive in place,
// in the archive that this process has mapped, instead of keeping their text.
// The same for what a page fetches into array buffers.
void UseMappedAsarResources();

}  // namespace electron

#endif  // ELECTRON_SHELL_RENDERER_WEBVIEW3_MAPPED_RESOURCES_H_
