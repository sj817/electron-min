// Copyright (c) 2026 Anthropic, PBC.
// Use of this source code is governed by the MIT license that can be
// found in the LICENSE file.

#ifndef ELECTRON_SHELL_COMMON_WEBVIEW3_CONSTANT_STRINGS_H_
#define ELECTRON_SHELL_COMMON_WEBVIEW3_CONSTANT_STRINGS_H_

#include <string_view>

namespace v8 {
class Isolate;
}

namespace electron {

// Lets V8 take the strings that the application creates every time it runs,
// among them the text of its scripts, from a mapped file instead of private
// memory (v8/include/v8-constant-strings.h). There is one file for the main
// process and one for pages:
//
// - constant_strings_browser.bin and constant_strings_renderer.bin next to the
//   executable, if the application was packaged with them, or else
// - files in the user's local application data, which the first process of its
//   kind records five minutes after it started. A new version of the
//   application gets new ones.
//
// To package the files, run the application once, with a new user, with
// WEBVIEW3_RECORD_CONSTANT_STRINGS=<directory> set: after a minute it writes
// the two files to that directory.

// Must run before V8 starts and, in child processes, before the sandbox is
// locked down.
void SetUpWebView3ConstantStrings(std::string_view process_type);

// Once the main isolate of the process exists, on its thread. Only the first
// call does something.
void MaybeRecordWebView3ConstantStrings(v8::Isolate* isolate);

}  // namespace electron

#endif  // ELECTRON_SHELL_COMMON_WEBVIEW3_CONSTANT_STRINGS_H_
