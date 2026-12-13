// Copyright (c) Electron contributors
// Use of this source code is governed by the MIT license that can be
// found in the LICENSE file.

#include "extensions/browser/extension_navigation_ui_data.h"
#include "extensions/browser/extensions_browser_client.h"

namespace extensions {

// Electron's URL loader uses an empty navigation record for browser-initiated
// requests and copies the record for each redirect. The Chromium constructors
// for tabs and extension guests require the full extensions subsystem.
ExtensionNavigationUIData::ExtensionNavigationUIData() = default;
ExtensionNavigationUIData::ExtensionNavigationUIData(
    const ExtensionNavigationUIData&) = default;
ExtensionNavigationUIData& ExtensionNavigationUIData::operator=(
    const ExtensionNavigationUIData&) = default;
ExtensionNavigationUIData::ExtensionNavigationUIData(
    ExtensionNavigationUIData&&) noexcept = default;
ExtensionNavigationUIData& ExtensionNavigationUIData::operator=(
    ExtensionNavigationUIData&&) noexcept = default;
ExtensionNavigationUIData::~ExtensionNavigationUIData() = default;

// ExtensionApiFrameIdMap permits a missing browser client. This build never
// registers one, so it cannot supply Chrome tab or window IDs.
ExtensionsBrowserClient* ExtensionsBrowserClient::Get() {
  return nullptr;
}

}  // namespace extensions
