// Copyright (c) 2020 GitHub, Inc.
// Use of this source code is governed by the MIT license that can be
// found in the LICENSE file.

#include "shell/common/language_util.h"

#include <roapi.h>
#include <windows.system.userprofile.h>
#include <wrl.h>

#include <string>
#include <utility>
#include <vector>

#include "base/i18n/win/preferred_languages.h"
#include "base/strings/sys_string_conversions.h"
#include "base/win/core_winrt_util.h"
#include "base/win/registry.h"

namespace electron {

namespace {

// The list that GlobalizationPreferences reads, from where the settings keep it.
// Asking the WinRT class loads Windows.Globalization.dll and bcp47langs.dll.
bool GetPreferredLanguagesFromRegistry(std::vector<std::wstring>* languages) {
  base::win::RegKey key;
  std::vector<std::wstring> values;
  if (key.Open(HKEY_CURRENT_USER,
               L"Control Panel\\International\\User Profile",
               KEY_QUERY_VALUE) != ERROR_SUCCESS ||
      key.ReadValues(L"Languages", &values) != ERROR_SUCCESS ||
      values.empty()) {
    return false;
  }
  for (const std::wstring& value : values) {
    // Anything but a plain tag, such as one with a sort order, is left to the
    // system.
    if (value.empty() || value.size() >= LOCALE_NAME_MAX_LENGTH ||
        !::IsValidLocaleName(value.c_str()) ||
        value.find_first_of(L"_,;") != std::wstring::npos) {
      return false;
    }
  }
  *languages = std::move(values);
  return true;
}

}  // namespace

bool GetPreferredLanguagesUsingGlobalization(
    std::vector<std::wstring>* languages) {
  base::win::ScopedHString guid = base::win::ScopedHString::Create(
      RuntimeClass_Windows_System_UserProfile_GlobalizationPreferences);
  Microsoft::WRL::ComPtr<
      ABI::Windows::System::UserProfile::IGlobalizationPreferencesStatics>
      prefs;

  HRESULT hr =
      base::win::RoGetActivationFactory(guid.get(), IID_PPV_ARGS(&prefs));
  if (FAILED(hr))
    return false;

  Microsoft::WRL::ComPtr<
      ABI::Windows::Foundation::Collections::IVectorView<HSTRING>>
      langs;
  hr = prefs->get_Languages(&langs);
  if (FAILED(hr))
    return false;

  unsigned size;
  hr = langs->get_Size(&size);
  if (FAILED(hr))
    return false;

  for (unsigned i = 0; i < size; ++i) {
    base::win::ScopedHString str(nullptr);
    hr = langs->GetAt(i, base::win::ScopedHString::Receiver(str).get());
    if (SUCCEEDED(hr))
      languages->emplace_back(str.Get());
  }

  return true;
}

std::vector<std::string> GetPreferredLanguages() {
  std::vector<std::string> languages;
  std::vector<std::wstring> languages16;

  // Attempt to use API available on Windows 10 or later, which
  // returns the full list of language preferences.
  if (GetPreferredLanguagesFromRegistry(&languages16) ||
      GetPreferredLanguagesUsingGlobalization(&languages16)) {
    for (const auto& language : languages16) {
      languages.push_back(base::SysWideToUTF8(language));
    }
  } else {
    for (const auto& tag : base::i18n::GetThreadPreferredUILanguageList()) {
      languages.emplace_back(tag.tag_string());
    }
  }

  return languages;
}

}  // namespace electron
