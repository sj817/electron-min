// Copyright (c) Electron contributors
// Use of this source code is governed by the MIT license that can be
// found in the LICENSE file.

#include "base/functional/callback_helpers.h"
#include "extensions/browser/extension_navigation_ui_data.h"
#include "extensions/browser/extensions_browser_client.h"
#include "extensions/common/command.h"
#include "ui/base/accelerators/command_constants.h"

namespace extensions {

Command::Command(std::string_view command_name,
                 std::u16string_view description,
                 std::string_view accelerator,
                 bool global)
    : ui::Command(command_name, description, global) {
  if (!accelerator.empty()) {
    set_accelerator(ParseImpl(accelerator, ui::kKeybindingPlatformWin, true,
                              base::DoNothing()));
  }
}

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
