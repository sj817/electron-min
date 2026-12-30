// Copyright (c) 2013 GitHub, Inc.
// Use of this source code is governed by the MIT license that can be
// found in the LICENSE file.

#include "shell/common/api/electron_bindings.h"

#include <algorithm>
#include <memory>
#include <optional>
#include <utility>

#include "base/files/file.h"
#include "base/no_destructor.h"
#include "base/process/process.h"
#include "base/process/process_handle.h"
#include "base/process/process_metrics.h"
#include "base/synchronization/lock.h"
#include "base/system/sys_info.h"
#include "electron/mas.h"
#if BUILDFLAG(IS_WIN)
#include <windows.h>

#include <psapi.h>
#undef GetProcessMemoryInfo
#elif BUILDFLAG(IS_LINUX)
#include <cstdio>
#include <sstream>
#include <string>

#include "base/files/file_path.h"
#include "base/files/file_util.h"
#include "base/strings/string_number_conversions.h"
#endif
#include "shell/browser/browser.h"
#include "shell/common/application_info.h"
#include "shell/common/gin_converters/file_path_converter.h"
#include "shell/common/gin_helper/dictionary.h"
#include "shell/common/gin_helper/error_thrower.h"
#include "shell/common/gin_helper/locker.h"
#include "shell/common/gin_helper/promise.h"
#include "shell/common/heap_snapshot.h"
#include "shell/common/node_includes.h"
#include "shell/common/process_util.h"
#include "shell/common/thread_restrictions.h"
#include "third_party/blink/renderer/platform/heap/process_heap.h"  // nogncheck

namespace electron {

ElectronBindings::ElectronBindings(uv_loop_t* loop) {
  uv_async_init(loop, call_next_tick_async_.get(), OnCallNextTick);
  call_next_tick_async_.get()->data = this;
}

ElectronBindings::~ElectronBindings() = default;

// static
void ElectronBindings::BindProcess(v8::Isolate* isolate,
                                   gin_helper::Dictionary* process) {
  // These bindings are shared between sandboxed & unsandboxed renderers
  process->SetMethod("crash", &Crash);
  process->SetMethod("hang", &Hang);
  process->SetMethod("getCreationTime", &GetCreationTime);
  process->SetMethod("getHeapStatistics", &GetHeapStatistics);
  process->SetMethod("getBlinkMemoryInfo", &GetBlinkMemoryInfo);
  if (electron::IsBrowserProcess()) {
    process->SetMethod("getProcessMemoryInfo", &GetProcessMemoryInfo);
  }
  process->SetMethod("getSystemMemoryInfo", &GetSystemMemoryInfo);
  process->SetMethod("getSystemVersion",
                     &base::SysInfo::OperatingSystemVersion);
  process->SetMethod("getCPUUsage", &GetCPUUsage);

#if IS_MAS_BUILD()
  process->SetReadOnly("mas", true);
#endif

#if BUILDFLAG(IS_WIN)
  if (IsRunningInDesktopBridge())
    process->SetReadOnly("windowsStore", true);
#endif
}

void ElectronBindings::BindTo(v8::Isolate* isolate,
                              v8::Local<v8::Object> process) {
  gin_helper::Dictionary dict(isolate, process);
  BindProcess(isolate, &dict);

  dict.SetMethod<&TakeHeapSnapshot>("takeHeapSnapshot");
#if BUILDFLAG(IS_POSIX)
  dict.SetMethod<&base::IncreaseFdLimitTo>("setFdLimit");
#endif
  dict.SetMethod("activateUvLoop",
                 base::BindRepeating(&ElectronBindings::ActivateUVLoop,
                                     weak_factory_.GetWeakPtr()));
}

void ElectronBindings::EnvironmentDestroyed(node::Environment* env) {
  std::erase(pending_next_ticks_, env);
}

void ElectronBindings::ActivateUVLoop(v8::Isolate* isolate) {
  node::Environment* env = node::Environment::GetCurrent(isolate);
  // A function held past its frame's teardown runs in a context whose
  // environment is already freed, or about to be.
  if (!env || !env->can_call_into_js())
    return;
  if (std::ranges::contains(pending_next_ticks_, env))
    return;

  pending_next_ticks_.push_back(env);
  uv_async_send(call_next_tick_async_.get());
}

// static
void ElectronBindings::OnCallNextTick(uv_async_t* handle) {
  auto* self = static_cast<ElectronBindings*>(handle->data);
  for (node::Environment* env : self->pending_next_ticks_) {
    gin_helper::Locker locker(env->isolate());
    v8::Context::Scope context_scope(env->context());
    v8::HandleScope handle_scope(env->isolate());
    node::CallbackScope scope(env->isolate(), v8::Object::New(env->isolate()),
                              {0, 0});
  }

  self->pending_next_ticks_.clear();
}

// static
void ElectronBindings::Crash() {
  volatile int* zero = nullptr;
  *zero = 0;  // NOLINT(clang-analyzer-core.NullDereference)
}

// static
void ElectronBindings::Hang() {
  for (;;)
    base::PlatformThread::Sleep(base::Seconds(1));
}

// static
v8::Local<v8::Value> ElectronBindings::GetHeapStatistics(v8::Isolate* isolate) {
  v8::HeapStatistics v8_heap_stats;
  isolate->GetHeapStatistics(&v8_heap_stats);

  auto dict = gin_helper::Dictionary::CreateEmpty(isolate);
  dict.Set("totalHeapSize",
           static_cast<double>(v8_heap_stats.total_heap_size() >> 10));
  dict.Set(
      "totalHeapSizeExecutable",
      static_cast<double>(v8_heap_stats.total_heap_size_executable() >> 10));
  dict.Set("totalPhysicalSize",
           static_cast<double>(v8_heap_stats.total_physical_size() >> 10));
  dict.Set("totalAvailableSize",
           static_cast<double>(v8_heap_stats.total_available_size() >> 10));
  dict.Set("usedHeapSize",
           static_cast<double>(v8_heap_stats.used_heap_size() >> 10));
  dict.Set("heapSizeLimit",
           static_cast<double>(v8_heap_stats.heap_size_limit() >> 10));
  dict.Set("mallocedMemory",
           static_cast<double>(v8_heap_stats.malloced_memory() >> 10));
  dict.Set("peakMallocedMemory",
           static_cast<double>(v8_heap_stats.peak_malloced_memory() >> 10));
  dict.Set("doesZapGarbage",
           static_cast<bool>(v8_heap_stats.does_zap_garbage()));

  return dict.GetHandle();
}

// static
v8::Local<v8::Value> ElectronBindings::GetCreationTime(v8::Isolate* isolate) {
  auto timeValue = base::Process::Current().CreationTime();
  if (timeValue.is_null()) {
    return v8::Null(isolate);
  }
  double jsTime = timeValue.InMillisecondsFSinceUnixEpoch();
  return v8::Number::New(isolate, jsTime);
}

// static
v8::Local<v8::Value> ElectronBindings::GetSystemMemoryInfo(
    v8::Isolate* const isolate) {
  base::SystemMemoryInfo mem_info;
  if (!base::GetSystemMemoryInfo(&mem_info)) {
    gin_helper::ErrorThrower{isolate}.ThrowError(
        "Unable to retrieve system memory information");
    return v8::Undefined(isolate);
  }

  auto dict = gin_helper::Dictionary::CreateEmpty(isolate);
  dict.Set("total", mem_info.total.InKiB());

  // See Chromium's "base/process/process_metrics.h" for an explanation.
  base::ByteSize free =
#if BUILDFLAG(IS_WIN)
      mem_info.avail_phys;
#else
      mem_info.free;
#endif
  dict.Set("free", free.InKiB());

#if BUILDFLAG(IS_LINUX)
  dict.Set("available", mem_info.available.InKiB());
#endif

#if BUILDFLAG(IS_MAC)
  dict.Set("fileBacked", mem_info.file_backed.InKiB());
  dict.Set("purgeable", mem_info.purgeable.InKiB());
#else
  // NB: These return bogus values on macOS
  dict.Set("swapTotal", mem_info.swap_total.InKiB());
  dict.Set("swapFree", mem_info.swap_free.InKiB());
#endif

  return dict.GetHandle();
}

// static
v8::Local<v8::Promise> ElectronBindings::GetProcessMemoryInfo(
    v8::Isolate* isolate) {
  CHECK(electron::IsBrowserProcess());
  gin_helper::Promise<gin_helper::Dictionary> promise(isolate);
  v8::Local<v8::Promise> handle = promise.GetHandle();

  if (!Browser::Get()->is_ready()) {
    promise.RejectWithErrorMessage(
        "Memory Info is available only after app ready");
    return handle;
  }

  ResolveProcessMemoryInfo(std::move(promise), base::GetCurrentProcId());
  return handle;
}

// static
v8::Local<v8::Value> ElectronBindings::GetBlinkMemoryInfo(
    v8::Isolate* isolate) {
  auto allocated = blink::ProcessHeap::TotalAllocatedObjectSize();
  auto total = blink::ProcessHeap::TotalAllocatedSpace();

  auto dict = gin_helper::Dictionary::CreateEmpty(isolate);
  dict.Set("allocated", static_cast<double>(allocated >> 10));
  dict.Set("total", static_cast<double>(total >> 10));
  return dict.GetHandle();
}

// static
void ElectronBindings::ResolveProcessMemoryInfo(
    gin_helper::Promise<gin_helper::Dictionary> promise,
    base::ProcessId target_pid) {
  DCHECK(electron::IsBrowserProcess());
  v8::Isolate* isolate = promise.isolate();
  v8::HandleScope handle_scope(isolate);
  v8::Local<v8::Context> local_context = promise.GetContext();
  v8::Context::Scope context_scope(local_context);

#if BUILDFLAG(IS_WIN)
  HANDLE handle = target_pid == ::GetCurrentProcessId()
                      ? ::GetCurrentProcess()
                      : ::OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION |
                                          PROCESS_VM_READ,
                                      FALSE, target_pid);
  if (!handle) {
    promise.RejectWithErrorMessage("Failed to create memory dump");
    return;
  }
  PROCESS_MEMORY_COUNTERS_EX pmc = {};
  pmc.cb = sizeof(pmc);
  const BOOL ok = ::K32GetProcessMemoryInfo(
      handle, reinterpret_cast<PROCESS_MEMORY_COUNTERS*>(&pmc), sizeof(pmc));
  if (handle != ::GetCurrentProcess()) {
    ::CloseHandle(handle);
  }
  if (!ok) {
    promise.RejectWithErrorMessage("Failed to create memory dump");
    return;
  }
  auto dict = gin_helper::Dictionary::CreateEmpty(isolate);
  // Match os_metrics_win.cc: WorkingSetSize/1024, PrivateUsage/1024.
  dict.Set("residentSet", static_cast<uint32_t>(pmc.WorkingSetSize / 1024));
  dict.Set("private", static_cast<uint32_t>(pmc.PrivateUsage / 1024));
  dict.Set("shared", static_cast<uint32_t>(0));
  promise.Resolve(dict);
#elif BUILDFLAG(IS_LINUX)
  const std::string path =
      target_pid == base::GetCurrentProcId()
          ? "/proc/self/smaps_rollup"
          : "/proc/" + base::NumberToString(target_pid) + "/smaps_rollup";
  std::string content;
  if (!base::ReadFileToString(base::FilePath(path), &content)) {
    promise.RejectWithErrorMessage("Failed to read smaps_rollup");
    return;
  }
  uint64_t rss_kb = 0, private_clean_kb = 0, private_dirty_kb = 0, shared_kb = 0;
  std::istringstream iss(content);
  std::string line;
  while (std::getline(iss, line)) {
    auto parse_kb = [&](std::string_view prefix, uint64_t* out) {
      if (!line.starts_with(prefix))
        return false;
      size_t pos = prefix.size();
      while (pos < line.size() && (line[pos] == ' ' || line[pos] == '	'))
        ++pos;
      uint64_t val = 0;
      bool any = false;
      while (pos < line.size() && line[pos] >= '0' && line[pos] <= '9') {
        val = val * 10 + static_cast<uint64_t>(line[pos] - '0');
        any = true;
        ++pos;
      }
      if (any)
        *out = val;
      return any;
    };
    uint64_t tmp = 0;
    if (parse_kb("Rss:", &rss_kb)) {}
    else if (parse_kb("Private_Clean:", &private_clean_kb)) {}
    else if (parse_kb("Private_Dirty:", &private_dirty_kb)) {}
    else if (parse_kb("Shared_Clean:", &tmp)) shared_kb += tmp;
    else if (parse_kb("Shared_Dirty:", &tmp)) shared_kb += tmp;
  }
  auto dict = gin_helper::Dictionary::CreateEmpty(isolate);
  dict.Set("residentSet", static_cast<uint32_t>(rss_kb));
  dict.Set("private", static_cast<uint32_t>(private_clean_kb + private_dirty_kb));
  dict.Set("shared", static_cast<uint32_t>(shared_kb));
  promise.Resolve(dict);
#else
  promise.RejectWithErrorMessage("Memory Info is not supported");
#endif
}

// static
v8::Local<v8::Value> ElectronBindings::GetCPUUsage(v8::Isolate* isolate) {
  // One measurement interval for the whole process, shared by every caller on
  // every thread, and never freed underneath a function that outlives a frame.
  struct LockedMetrics {
    base::Lock lock;
    std::unique_ptr<base::ProcessMetrics> metrics =
        base::ProcessMetrics::CreateCurrentProcessMetrics();
  };
  static base::NoDestructor<LockedMetrics> state;

  std::optional<double> cumulative_cpu_usage;
  // Default usage percentage to 0 for compatibility
  double usage_percent = 0;
  int idle_wakeups = 0;
  {
    base::AutoLock auto_lock(state->lock);
    if (auto usage = state->metrics->GetCumulativeCPUUsage();
        usage.has_value()) {
      cumulative_cpu_usage = usage->InSecondsF();
      usage_percent = state->metrics->GetPlatformIndependentCPUUsage(*usage);
    }
    // NB: This will throw NOTIMPLEMENTED() on Windows
    // For backwards compatibility, we'll return 0
#if !BUILDFLAG(IS_WIN)
    idle_wakeups = state->metrics->GetIdleWakeupsPerSecond();
#endif
  }

  auto dict = gin_helper::Dictionary::CreateEmpty(isolate);
  if (cumulative_cpu_usage.has_value())
    dict.Set("cumulativeCPUUsage", *cumulative_cpu_usage);
  dict.Set("percentCPUUsage",
           usage_percent / base::SysInfo::NumberOfProcessors());
  dict.Set("idleWakeupsPerSecond", idle_wakeups);
  return dict.GetHandle();
}

// static
bool ElectronBindings::TakeHeapSnapshot(v8::Isolate* isolate,
                                        const base::FilePath& file_path) {
  ScopedAllowBlockingForElectron allow_blocking;

  base::File file(file_path,
                  base::File::FLAG_CREATE_ALWAYS | base::File::FLAG_WRITE);

  return electron::TakeHeapSnapshot(isolate, &file);
}

}  // namespace electron
