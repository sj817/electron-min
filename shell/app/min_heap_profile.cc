// Copyright (c) 2026 Anthropic, PBC.
// Use of this source code is governed by the MIT license that can be
// found in the LICENSE file.

#include "shell/app/min_heap_profile.h"

#include <cinttypes>
#include <cstdio>
#include <optional>
#include <string>
#include <vector>

#include "base/byte_size.h"
#include "base/environment.h"
#include "base/files/file_path.h"
#include "base/process/process_handle.h"
#include "base/sampling_heap_profiler/sampling_heap_profiler.h"
#include "base/strings/string_number_conversions.h"
#include "base/strings/utf_string_conversions.h"
#include "base/threading/platform_thread.h"
#include "base/time/time.h"

#if BUILDFLAG(IS_WIN)
#include <windows.h>
#endif

namespace electron {

namespace {

constexpr char kDirVar[] = "ELECTRON_MIN_HEAP_PROFILE";
constexpr char kDelayVar[] = "ELECTRON_MIN_HEAP_PROFILE_DELAY";

class Dumper : public base::PlatformThread::Delegate {
 public:
  Dumper(std::string dir, int delay_seconds)
      : dir_(std::move(dir)), delay_seconds_(delay_seconds) {}

  void ThreadMain() override {
    base::PlatformThread::Sleep(base::Seconds(delay_seconds_));
    std::vector<base::SamplingHeapProfiler::Sample> samples =
        base::SamplingHeapProfiler::Get()->GetSamples(std::nullopt);
    const std::string path = dir_ + "/heap-" +
                             base::NumberToString(base::GetCurrentProcId()) +
                             ".txt";
    FILE* f = fopen(path.c_str(), "w");
    if (!f) {
      delete this;
      return;
    }
    uintptr_t exe = 0;
#if BUILDFLAG(IS_WIN)
    exe = reinterpret_cast<uintptr_t>(::GetModuleHandleW(nullptr));
#endif
    std::fprintf(f, "exe %" PRIxPTR "\n", exe);
    // One line per sample: total bytes it stands for, allocation size,
    // allocator, then return addresses (innermost first).
    for (const auto& s : samples) {
      std::fprintf(f, "%zu %zu %d", s.total, s.size,
                   static_cast<int>(s.allocator));
      for (const void* pc : s.stack)
        std::fprintf(f, " %" PRIxPTR, reinterpret_cast<uintptr_t>(pc));
      std::fputc('\n', f);
    }
    std::fclose(f);
    delete this;
  }

 private:
  const std::string dir_;
  const int delay_seconds_;
};

}  // namespace

bool ElectronMinHeapProfileRequested() {
  return base::Environment::Create()->HasVar(kDirVar);
}

void MaybeStartElectronMinHeapProfile() {
  auto env = base::Environment::Create();
  std::optional<std::string> dir = env->GetVar(kDirVar);
  if (!dir)
    return;
  int delay = 60;
  if (std::optional<std::string> d = env->GetVar(kDelayVar))
    base::StringToInt(*d, &delay);
  base::SamplingHeapProfiler::Init();
  base::SamplingHeapProfiler::Get()->Start(
      base::ByteSize(16 * 1024),
      base::SamplingHeapProfiler::Priority::kInteractive);
  base::PlatformThread::CreateNonJoinable(0, new Dumper(*dir, delay));
}

}  // namespace electron
