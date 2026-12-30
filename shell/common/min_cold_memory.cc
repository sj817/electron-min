// Copyright (c) 2026 Anthropic, PBC.
// Use of this source code is governed by the MIT license that can be
// found in the LICENSE file.

#include "shell/common/min_cold_memory.h"

#include "build/build_config.h"

#if BUILDFLAG(IS_LINUX)

#include <unistd.h>

#include <string>
#include <utility>

#include "base/command_line.h"
#include "base/files/file.h"
#include "base/files/file_path.h"
#include "base/functional/bind.h"
#include "base/location.h"
#include "base/task/sequenced_task_runner.h"
#include "base/task/thread_pool.h"
#include "base/time/time.h"
#include "content/public/common/content_switches.h"
#include "shell/common/cold_memory_posix.h"

namespace electron {

const char kElectronMinPackColdMemorySwitch[] = "min-pack-cold-memory";
const char kElectronMinPackSandboxedMemorySwitch[] =
    "min-pack-sandboxed-memory";
const char kElectronMinTraceColdMemorySwitch[] = "min-trace-cold-memory";

namespace {

bool g_is_initialized = false;

void RunTickPosix(scoped_refptr<base::SequencedTaskRunner> task_runner) {
  const uint32_t delay = cold_memory::Tick();
  base::SequencedTaskRunner* const runner = task_runner.get();
  runner->PostDelayedTask(
      FROM_HERE,
      base::BindOnce(&RunTickPosix, std::move(task_runner)),
      base::Milliseconds(delay));
}

}  // namespace

void MaybeInitializeColdMemoryPacking(const base::CommandLine& command_line) {
  if (command_line.HasSwitch("no-min-pack-cold-memory"))
    return;
  const std::string process_type =
      command_line.GetSwitchValueASCII(::switches::kProcessType);
  if (process_type == "zygote")
    return;
  const bool is_browser_process = process_type.empty();
  g_is_initialized = cold_memory::Initialize(is_browser_process);
}

void MaybeStartColdMemoryPacking() {
  if (!g_is_initialized)
    return;
  scoped_refptr<base::SequencedTaskRunner> task_runner =
      base::ThreadPool::CreateSequencedTaskRunner(
          {base::MayBlock(), base::TaskPriority::USER_VISIBLE,
           base::TaskShutdownBehavior::CONTINUE_ON_SHUTDOWN});
  base::SequencedTaskRunner* const runner = task_runner.get();
  runner->PostDelayedTask(
      FROM_HERE,
      base::BindOnce(&RunTickPosix, std::move(task_runner)),
      base::Seconds(10));
}

}  // namespace electron

#elif BUILDFLAG(IS_WIN)

#include <windows.h>

#include <algorithm>
#include <array>
#include <iterator>
#include <string>
#include <utility>

#include "base/allocator/partition_alloc_support.h"
#include "base/command_line.h"
#include "base/compiler_specific.h"
#include "base/files/file.h"
#include "base/files/file_path.h"
#include "base/functional/bind.h"
#include "base/location.h"
#include "base/no_destructor.h"
#include "base/strings/span_printf.h"
#include "base/task/sequenced_task_runner.h"
#include "base/task/thread_pool.h"
#include "base/time/time.h"
#include "content/public/common/content_switches.h"
#include "partition_alloc/internal/compressed_pages.h"
#include "partition_alloc/internal/partition_address_space_internal.h"
#include "sandbox/policy/switches.h"
#include "sandbox/win/src/interceptors.h"
#include "sandbox/win/src/sandbox_types.h"
#include "shell/common/cold_memory_win.h"
#include "third_party/blink/public/common/switches.h"
#include "v8/include/cppgc/internal/caged-heap.h"
#include "v8/include/v8-heap-packing.h"

namespace sandbox {

SANDBOX_INTERCEPT OriginalFunctions g_originals;

}  // namespace sandbox

namespace electron {

const char kElectronMinPackColdMemorySwitch[] = "min-pack-cold-memory";
const char kElectronMinPackSandboxedMemorySwitch[] =
    "min-pack-sandboxed-memory";
const char kElectronMinTraceColdMemorySwitch[] = "min-trace-cold-memory";

namespace {

bool g_is_initialized = false;

// Adds the whole reservation that contains `address`.
void AddReservation(uintptr_t address) {
  MEMORY_BASIC_INFORMATION info;
  if (address == 0 ||
      !::VirtualQuery(reinterpret_cast<void*>(address), &info, sizeof(info))) {
    return;
  }
  void* const base = info.AllocationBase;
  if (!base)
    return;
  uintptr_t end = reinterpret_cast<uintptr_t>(base);
  while (::VirtualQuery(reinterpret_cast<void*>(end), &info, sizeof(info)) &&
         info.AllocationBase == base) {
    end += info.RegionSize;
  }
  cold_memory::AddRange(reinterpret_cast<uintptr_t>(base),
                        end - reinterpret_cast<uintptr_t>(base));
}

// V8 can pack Blink's heap itself. Only one of us may.
bool IsCppHeapPackedByV8() {
  std::string flags =
      base::CommandLine::ForCurrentProcess()->GetSwitchValueASCII(
          blink::switches::kJavaScriptFlags);
  std::ranges::replace(flags, '_', '-');
  return flags.contains("--idle-cppheap-packing");
}

// Two of these only exist once V8 is initialized, or Blink.
void AddReservations() {
  using AddressSpace = partition_alloc::internal::PartitionAddressSpace;
  static std::array<uintptr_t, 3> known = {};
  const std::array<uintptr_t, 3> current = {
      AddressSpace::RegularPoolBase(),
      // Array buffers.
      AddressSpace::IsConfigurablePoolInitialized()
          ? AddressSpace::ConfigurablePoolBase()
          : 0,
#if defined(CPPGC_CAGED_HEAP)
      IsCppHeapPackedByV8() ? 0 : cppgc::internal::CagedHeapBase::GetBase(),
#else
      0,
#endif
  };
  for (size_t i = 0; i < current.size(); ++i) {
    if (current[i] != known[i])
      AddReservation(current[i]);
    known[i] = current[i];
  }
}

// Without malloc, which could bring packed memory back: that would be traced
// the next time, and so on.
class Line {
 public:
  explicit Line(HANDLE file) : file_(file) {}

  template <typename... Args>
  void Add(const char* format, Args... args) {
    const auto rest = base::span(text_).subspan(size_);
    // SAFETY: only used below, with literals that fit the arguments.
    const int added = UNSAFE_BUFFERS(base::SpanPrintf(rest, format, args...));
    if (added > 0)
      size_ = std::min(size_ + static_cast<size_t>(added), text_.size() - 1);
  }
  void Write() {
    DWORD written;
    ::WriteFile(file_, text_.data(), static_cast<DWORD>(size_), &written,
                nullptr);
    size_ = 0;
  }

 private:
  const HANDLE file_;
  size_t size_ = 0;
  std::array<char, 1024> text_;
};

void Trace(const base::File& file) {
  static uint32_t seen_events = 0;
  static uint32_t last_rounds = 0;
  const cold_memory::Statistics s = cold_memory::GetStatistics();
  Line line(file.GetPlatformFile());
  std::array<cold_memory::Event, 64> events;
  const size_t count = cold_memory::GetEvents(events.data(), events.size());
  const uint32_t new_events =
      std::min<uint32_t>(s.events - seen_events, static_cast<uint32_t>(count));
  if (new_events == 0 && s.rounds == last_rounds)
    return;
  static constexpr std::array<const char*, 6> kKinds = {
      "read", "write", "system call", "I/O", "request", "busy"};
  const uintptr_t module =
      reinterpret_cast<uintptr_t>(::GetModuleHandleW(nullptr));
  for (size_t i = count - new_events; i < count; ++i) {
    const cold_memory::Event& event = events[i];
    line.Add("[%lu] %.1f s ago, thread %u: %s %llx at %llx%s",
             ::GetCurrentProcessId(),
             (::GetTickCount64() - event.time_ms) / 1e3, event.thread,
             kKinds[event.kind], event.address, event.instruction - module,
             event.all ? ", restored everything" : "");
    const char* separator = "; stack ";
    for (uint64_t address : event.stack) {
      if (event.kind == cold_memory::Event::kSystemCall && address != 0) {
        line.Add("%s%llx", separator, address - module);
        separator = " ";
      }
    }
    line.Add("%s", "\n");
    line.Write();
  }
  line.Add(
      "[%lu] packed %u pages -> %u KB; hot %u, pinned %u, changed %u, dense "
      "%u; rounds %u, busy %u; restored %u units, %u times everything (last "
      "%u us); suspended for %u us\n",
      ::GetCurrentProcessId(), s.packed_pages, s.compressed_bytes / 1024,
      s.hot_pages, s.pinned_pages, s.changed_pages, s.dense_pages, s.rounds,
      s.busy, s.single_restores, s.full_restores, s.restore_us, s.suspended_us);
  seen_events = s.events;
  last_rounds = s.rounds;
  line.Write();
}

void RunTick(scoped_refptr<base::SequencedTaskRunner> task_runner,
             base::File trace_file) {
  AddReservations();
  const uint32_t delay = cold_memory::Tick();
  if (trace_file.IsValid())
    Trace(trace_file);
  base::SequencedTaskRunner* const runner = task_runner.get();
  runner->PostDelayedTask(
      FROM_HERE,
      base::BindOnce(&RunTick, std::move(task_runner), std::move(trace_file)),
      base::Milliseconds(delay));
}

}  // namespace

void MaybeInitializeColdMemoryPacking(const base::CommandLine& command_line) {
  // One lock for everybody who suspends other threads, whatever is enabled.
  v8::SetHeapPackingLock(cold_memory::GetSuspensionLock());
  base::allocator::SetThreadSuspensionLock(cold_memory::GetSuspensionLock());
  if (!command_line.HasSwitch(kElectronMinPackColdMemorySwitch))
    return;
  // Drivers may keep pointers to memory of a GPU process.
  const std::string type =
      command_line.GetSwitchValueASCII(::switches::kProcessType);
  if (!type.empty() && type != ::switches::kRendererProcess &&
      type != ::switches::kUtilityProcess) {
    return;
  }
  // So that asynchronous I/O, which refers to malloc memory, is recognized.
  AddReservations();
  cold_memory::SetThreadList(&v8::GetHeapPackingThreads);
  // The browser process has filled them in before a process in the sandbox
  // starts.
  const auto& originals = sandbox::g_originals.functions;
  if (std::ranges::any_of(originals, [](void* copy) { return copy; })) {
    if (!command_line.HasSwitch(kElectronMinPackSandboxedMemorySwitch))
      return;
    cold_memory::UseInSandbox(originals, std::size(originals));
  }
  g_is_initialized = cold_memory::Initialize();
  if (g_is_initialized) {
    partition_alloc::g_compressed_pages_query.store(
        &cold_memory::HasPackedPages, std::memory_order_relaxed);
  }
}

void MaybeStartColdMemoryPacking() {
  if (!g_is_initialized)
    return;
  base::File trace_file;
  const base::FilePath path =
      base::CommandLine::ForCurrentProcess()->GetSwitchValuePath(
          kElectronMinTraceColdMemorySwitch);
  scoped_refptr<base::SequencedTaskRunner> task_runner =
      base::ThreadPool::CreateSequencedTaskRunner(
          {base::MayBlock(), base::TaskPriority::USER_VISIBLE,
           base::TaskShutdownBehavior::CONTINUE_ON_SHUTDOWN});
  if (!path.empty()) {
    // The renderer may not open files later.
    trace_file.Initialize(
        path, base::File::FLAG_OPEN_ALWAYS | base::File::FLAG_APPEND);
    cold_memory::TraceStacks();
  }
  base::SequencedTaskRunner* const runner = task_runner.get();
  runner->PostDelayedTask(
      FROM_HERE,
      base::BindOnce(&RunTick, std::move(task_runner), std::move(trace_file)),
      base::Seconds(10));
}

}  // namespace electron

#endif  // BUILDFLAG(IS_WIN)
