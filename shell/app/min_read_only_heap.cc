// Copyright (c) 2026 Anthropic, PBC.
// Use of this source code is governed by the MIT license that can be
// found in the LICENSE file.

#include "shell/app/min_read_only_heap.h"

#include "build/build_config.h"

#if BUILDFLAG(IS_WIN)
#include <windows.h>

#include <optional>
#include <string>

#include "base/base_paths.h"
#include "base/environment.h"
#include "base/files/file.h"
#include "base/files/file_path.h"
#include "base/path_service.h"
#include "base/process/process.h"
#include "base/strings/string_number_conversions.h"
#include "v8/include/v8-read-only-heap-image.h"
#endif

namespace electron {

void SetUpElectronMinReadOnlyHeap() {
#if BUILDFLAG(IS_WIN)
  if (std::optional<std::string> directory =
          base::Environment::Create()->GetVar("ELECTRON_MIN_DUMP_READ_ONLY_HEAP")) {
    const std::string name =
        base::NumberToString(base::Process::Current().Pid()) + ".bin";
    v8::DumpReadOnlyHeapImage(base::FilePath::FromUTF8Unsafe(*directory)
                                  .AppendASCII(name)
                                  .value()
                                  .c_str());
    return;
  }

  // Not shared for writing: a mapped heap must not change.
  base::File file(base::PathService::CheckedGet(base::DIR_ASSETS)
                      .Append(FILE_PATH_LITERAL("v8_read_only_heap.bin")),
                  base::File::FLAG_OPEN | base::File::FLAG_READ |
                      base::File::FLAG_WIN_EXCLUSIVE_WRITE);
  if (!file.IsValid())
    return;
  const int64_t size = file.GetLength();
  if (size <= 0)
    return;
  // Stays open as long as the process runs, which keeps the file open, too.
  if (HANDLE section = ::CreateFileMapping(file.GetPlatformFile(), nullptr,
                                           PAGE_READONLY, 0, 0, nullptr)) {
    v8::SetReadOnlyHeapImage(section, static_cast<size_t>(size));
  }
#endif
}

}  // namespace electron
