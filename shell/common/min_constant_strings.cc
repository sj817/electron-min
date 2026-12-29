// Copyright (c) 2026 Anthropic, PBC.
// Use of this source code is governed by the MIT license that can be
// found in the LICENSE file.

#include "shell/common/min_constant_strings.h"

#include <windows.h>

#include <optional>
#include <string>
#include <utility>

#include "base/base_paths.h"
#include "base/environment.h"
#include "base/files/file.h"
#include "base/files/file_enumerator.h"
#include "base/files/file_path.h"
#include "base/files/file_util.h"
#include "base/functional/bind.h"
#include "base/hash/hash.h"
#include "base/no_destructor.h"
#include "base/path_service.h"
#include "base/strings/strcat.h"
#include "base/strings/string_number_conversions.h"
#include "base/strings/stringprintf.h"
#include "base/task/single_thread_task_runner.h"
#include "base/time/time.h"
#include "v8/include/v8-constant-strings.h"

namespace electron {

namespace {

// The strings are recorded after the application was used for some time, so
// that they include those of the parts that it does not load at first. Until
// then the process needs more memory than usual.
constexpr base::TimeDelta kRecordingDelay = base::Minutes(5);
constexpr base::TimeDelta kPackagingDelay = base::Minutes(1);
constexpr char kRecordingVariable[] = "ELECTRON_MIN_RECORD_CONSTANT_STRINGS";

// Files of applications that were not started for so long are deleted. Some
// applications are in another directory after every update.
constexpr base::TimeDelta kMaxUnusedTime = base::Days(30);

base::File& GetRecordingFile() {
  static base::NoDestructor<base::File> file;
  return *file;
}

// Returns whether there is a complete file. Not shared for writing, so this
// fails while it is being recorded. Later, Windows does not let anybody replace
// or truncate a file that is mapped.
bool MapFile(const base::FilePath& path) {
  base::File file(path, base::File::FLAG_OPEN | base::File::FLAG_READ |
                            base::File::FLAG_WIN_EXCLUSIVE_WRITE);
  // The beginning is written last.
  uint64_t magic = 0;
  if (!file.IsValid() ||
      !file.ReadAndCheck(0, base::byte_span_from_ref(magic)) || magic == 0) {
    return false;
  }
  const int64_t size = file.GetLength();
  // Stays open as long as the process runs.
  HANDLE section = ::CreateFileMapping(file.GetPlatformFile(), nullptr,
                                       PAGE_READONLY, 0, 0, nullptr);
  if (section)
    v8::SetConstantStrings(section, static_cast<size_t>(size));
  return section != nullptr;
}

// Opened now, because the sandbox does not allow it later.
void StartRecording(const base::FilePath& path) {
  GetRecordingFile() =
      base::File(path, base::File::FLAG_CREATE_ALWAYS | base::File::FLAG_WRITE |
                           base::File::FLAG_WIN_EXCLUSIVE_WRITE |
                           base::File::FLAG_WIN_EXCLUSIVE_READ);
  // Otherwise another process of this kind is recording.
  if (GetRecordingFile().IsValid())
    v8::RecordConstantStrings();
}

// Changes with every version of the application and of Electron.
std::string GetVersionKey(const base::FilePath& directory) {
  const base::FilePath executable =
      base::PathService::CheckedGet(base::FILE_EXE);
  const base::FilePath resources =
      directory.Append(FILE_PATH_LITERAL("resources"));
  std::string stamps;
  for (const base::FilePath& path :
       {executable, resources.Append(FILE_PATH_LITERAL("app.asar")),
        resources.Append(FILE_PATH_LITERAL("app"))
            .Append(FILE_PATH_LITERAL("package.json"))}) {
    base::File::Info info;
    if (base::GetFileInfo(path, &info)) {
      base::StrAppend(
          &stamps,
          {base::NumberToString(info.size), ",",
           base::NumberToString(
               info.last_modified.ToDeltaSinceWindowsEpoch().InMicroseconds()),
           ";"});
    }
  }
  return base::StringPrintf("%08x", base::PersistentHash(stamps));
}

void Record(v8::Isolate* isolate) {
  base::File file = std::move(GetRecordingFile());
  v8::WriteConstantStrings(isolate, file.GetPlatformFile());
}

}  // namespace

void SetUpElectronMinConstantStrings(std::string_view process_type) {
  const std::string suffix =
      base::StrCat({process_type.empty() ? "browser" : process_type, ".bin"});
  const std::string name = base::StrCat({"constant_strings_", suffix});
  if (std::optional<std::string> directory =
          base::Environment::Create()->GetVar(kRecordingVariable)) {
    StartRecording(
        base::FilePath::FromUTF8Unsafe(*directory).AppendASCII(name));
    return;
  }

  const base::FilePath assets = base::PathService::CheckedGet(base::DIR_ASSETS);
  if (MapFile(assets.AppendASCII(name)))
    return;

  base::FilePath directory;
  if (!base::PathService::Get(base::DIR_LOCAL_APP_DATA, &directory))
    return;
  directory = directory.Append(FILE_PATH_LITERAL("Electron"))
                  .Append(FILE_PATH_LITERAL("Constant Strings"));
  const std::string prefix = base::StringPrintf(
      "%08x-",
      base::PersistentHash(
          base::PathService::CheckedGet(base::FILE_EXE).AsUTF8Unsafe()));
  const base::FilePath path = directory.AppendASCII(
      base::StrCat({prefix, GetVersionKey(assets), "-", suffix}));
  const base::Time now = base::Time::Now();
  if (MapFile(path)) {
    base::TouchFile(path, now, now);
    return;
  }
  if (!base::CreateDirectory(directory))
    return;

  base::FileEnumerator files(directory, /*recursive=*/false,
                             base::FileEnumerator::FILES);
  for (base::FilePath file = files.Next(); !file.empty(); file = files.Next()) {
    const std::string file_name = file.BaseName().AsUTF8Unsafe();
    const bool is_older_version = file != path &&
                                  file_name.starts_with(prefix) &&
                                  file_name.ends_with(suffix);
    if (is_older_version ||
        now - files.GetInfo().GetLastModifiedTime() > kMaxUnusedTime) {
      base::DeleteFile(file);
    }
  }
  StartRecording(path);
}

void MaybeRecordElectronMinConstantStrings(v8::Isolate* isolate) {
  static bool started = false;
  if (std::exchange(started, true) || !GetRecordingFile().IsValid())
    return;
  // The isolate lives as long as its thread runs tasks.
  base::SingleThreadTaskRunner::GetCurrentDefault()->PostDelayedTask(
      FROM_HERE, base::BindOnce(&Record, base::Unretained(isolate)),
      base::Environment::Create()->HasVar(kRecordingVariable)
          ? kPackagingDelay
          : kRecordingDelay);
}

}  // namespace electron
