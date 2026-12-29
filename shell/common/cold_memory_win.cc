// Copyright (c) 2026 Anthropic, PBC.
// Use of this source code is governed by the MIT license that can be
// found in the LICENSE file.

#ifdef UNSAFE_BUFFERS_BUILD
// It works on pages of memory, mostly while nothing that a check needs may run.
#pragma allow_unsafe_buffers
#endif

#include "shell/common/cold_memory_win.h"

#include <winsock2.h>  // Has to come before windows.h.

#include <windows.h>

#include <evntprov.h>
#include <psapi.h>
#include <string.h>
#include <winternl.h>

#include <algorithm>
#include <iterator>
#include <type_traits>
#include <utility>

#define ZSTD_STATIC_LINKING_ONLY  // For contexts without memory allocation.
#include "third_party/zstd/src/lib/zstd.h"

// Rules for everything below that runs while other threads are suspended, or in
// the exception handler: they may hold any lock, so only system calls and code
// without locks, allocations and thread-local variables may be used, and only
// memory that is never packed itself: static variables, stacks and what this
// file gets from VirtualAlloc().

namespace electron::cold_memory {

namespace {

constexpr size_t kPageSize = 4096;
constexpr size_t kPagesPerUnit = 16;
constexpr size_t kUnitSize = kPageSize * kPagesPerUnit;
constexpr size_t kMaxUnits = 1024;
constexpr size_t kUnitsPerStep = 16;
constexpr size_t kMaxCandidates = 16384;
constexpr size_t kArenaSize = 32 << 20;
constexpr size_t kArenaStep = 64 << 10;
constexpr size_t kMaxRanges = 32;
constexpr size_t kMaxThreads = 2048;
constexpr size_t kMaxPins = 2048;
constexpr size_t kMaxEvents = 64;
// Hitting the commit limit makes Windows extend the page file, if it may, which
// takes a moment.
constexpr int kMaxAttempts = 10;
constexpr DWORD kRetryDelayMs = 50;
// Bringing one unit back takes about as long as suspending all threads, twelve
// times less than everything.
constexpr int kMaxSingleRestores = 40;
constexpr uint64_t kBurstMs = 1000;
// How much of the stack of a waiting thread is searched for pointers that it
// may have given to the kernel.
constexpr size_t kPinnedStack = 1024;
constexpr NTSTATUS kStatusPending = 0x103;

// ---------------------------------------------------------------- Native API

using NtGetNextThread =
    NTSTATUS(NTAPI*)(HANDLE, HANDLE, ACCESS_MASK, ULONG, ULONG, HANDLE*);
using NtSuspendThread = NTSTATUS(NTAPI*)(HANDLE, ULONG*);
using NtContextThread = NTSTATUS(NTAPI*)(HANDLE, ::CONTEXT*);
using NtOpenToken = NTSTATUS(NTAPI*)(HANDLE, ACCESS_MASK, BOOLEAN, HANDLE*);
using NtQueryThread = NTSTATUS(NTAPI*)(HANDLE, int, void*, ULONG, ULONG*);
using NtAllocateMemory =
    NTSTATUS(NTAPI*)(HANDLE, void**, ULONG_PTR, SIZE_T*, ULONG, ULONG);
using NtFreeMemory = NTSTATUS(NTAPI*)(HANDLE, void**, SIZE_T*, ULONG);
using NtProtectMemory =
    NTSTATUS(NTAPI*)(HANDLE, void**, SIZE_T*, ULONG, ULONG*);
using NtReadMemory =
    NTSTATUS(NTAPI*)(HANDLE, const void*, void*, SIZE_T, SIZE_T*);
using NtQueryMemory =
    NTSTATUS(NTAPI*)(HANDLE, const void*, int, void*, SIZE_T, SIZE_T*);
using NtUnlockMemory = NTSTATUS(NTAPI*)(HANDLE, void**, SIZE_T*, ULONG);
using RtlShutdownInProgress = BOOLEAN(NTAPI*)();

struct NativeApi {
  NtGetNextThread get_next_thread;
  NtSuspendThread suspend_thread;
  NtSuspendThread resume_thread;
  NtContextThread get_context_thread;
  NtOpenToken open_thread_token;
  NtQueryThread query_information_thread;
  NtAllocateMemory allocate_virtual_memory;
  NtFreeMemory free_virtual_memory;
  NtProtectMemory protect_virtual_memory;
  NtReadMemory read_virtual_memory;
  NtQueryMemory query_virtual_memory;
  NtUnlockMemory unlock_virtual_memory;
  RtlShutdownInProgress dll_shutdown_in_progress;
};
NativeApi g_nt;

struct ThreadBasicInformation {
  NTSTATUS exit_status;
  void* teb;
  void* ids[2];
  ULONG_PTR affinity;
  LONG priority[2];
};

// Tick() runs on this thread and only gives memory of this file to the kernel.
std::atomic<DWORD> g_trusted_thread{0};

HANDLE Self() {
  return reinterpret_cast<HANDLE>(intptr_t{-1});
}

[[noreturn]] void Crash() {
  __fastfail(FAST_FAIL_FATAL_APP_EXIT);
}

bool Commit(uintptr_t address, size_t size) {
  void* base = reinterpret_cast<void*>(address);
  return g_nt.allocate_virtual_memory(Self(), &base, 0, &size, MEM_COMMIT,
                                      PAGE_READWRITE) >= 0;
}

bool Decommit(uintptr_t address, size_t size) {
  void* base = reinterpret_cast<void*>(address);
  return g_nt.free_virtual_memory(Self(), &base, &size, MEM_DECOMMIT) >= 0;
}

bool Query(uintptr_t address, MEMORY_BASIC_INFORMATION* info) {
  return g_nt.query_virtual_memory(Self(), reinterpret_cast<void*>(address), 0,
                                   info, sizeof(*info), nullptr) >= 0;
}

bool IsUsable(const MEMORY_BASIC_INFORMATION& info) {
  return info.State == MEM_COMMIT && info.Type == MEM_PRIVATE &&
         info.Protect == PAGE_READWRITE;
}

// Unlike an access, this fails if the memory is not there.
bool Read(const void* source, void* target, size_t size) {
  SIZE_T done = 0;
  return g_nt.read_virtual_memory(Self(), source, target, size, &done) >= 0 &&
         done == size;
}

// Finds out which of the pages are resident.
bool QueryResident(PSAPI_WORKING_SET_EX_INFORMATION* info, size_t count) {
  constexpr int kMemoryWorkingSetExInformation = 4;
  return g_nt.query_virtual_memory(Self(), nullptr,
                                   kMemoryWorkingSetExInformation, info,
                                   count * sizeof(*info), nullptr) >= 0;
}

// -------------------------------------------------------------------- State

struct Range {
  uintptr_t begin;
  uintptr_t end;
};

enum class State : uint8_t { kNone, kPacked, kRestored };

// Up to 16 pages that are compressed together, not necessarily adjacent ones.
struct Unit {
  uintptr_t first;                // Address of the first page.
  uint32_t offset;                // Of the compressed copy in the arena.
  uint32_t size;                  // Of the compressed copy.
  uint16_t delta[kPagesPerUnit];  // In pages, from the first one, ascending.
  uint16_t zero;                  // One bit for each page that is all zero.
  uint8_t count;
  State state;
};
static_assert(sizeof(Unit) == 56);

Range g_ranges[kMaxRanges];
std::atomic<size_t> g_range_count{0};

// Ascending offsets. Only changed while all other threads wait in the kernel,
// except for `state`, which changes while they are suspended anywhere.
Unit g_units[kMaxUnits];
size_t g_unit_count = 0;
std::atomic<size_t> g_packed_units{0};
uint8_t* g_arena = nullptr;
size_t g_arena_committed = 0;
size_t g_arena_used = 0;
// A decompression context and one unit.
uint8_t* g_restore_buffer = nullptr;
size_t g_restore_context_size = 0;
bool g_has_restore_buffer = false;  // Whether it is committed.
bool g_initialized = false;
bool g_has_process_heaps = false;
// The entry of OnException() in the list of ntdll.dll, which is in the default
// heap of the process.
const LIST_ENTRY* g_handler_entry = nullptr;

Statistics g_statistics;
Event g_events[kMaxEvents];
size_t g_event_count = 0;
bool g_has_stacks = false;
std::atomic<bool> g_restored_by_call{false};  // The last time everything was.

std::atomic<uint32_t> g_suspension_lock{0};
#if defined(COLD_MEMORY_PROTOTYPE)  // Uses the lock of a V8 that has no patch.
std::atomic<uint32_t>* g_lock = &g_suspension_lock;
#define g_suspension_lock (*g_lock)
#endif
bool g_inside = false;  // The holder of the lock is in this file.
// Threads that ran into packed memory and are not done with it. They wait for
// the lock in SwitchToThread(), which can look like an idle thread's Sleep().
std::atomic<uint32_t> g_restoring_threads{0};
uint64_t g_burst_start = 0;
int g_burst_count = 0;

HANDLE g_threads[kMaxThreads];
uint32_t g_thread_ids[kMaxThreads];  // Only of those in g_thread_list.
ThreadList g_thread_list = nullptr;
bool g_is_for_sandbox = false;  // UseInSandbox() was called.
// Whether to use the list always. Until the end of Initialize(), the sandbox is
// still open, and there may be threads of Windows that load DLLs, which are not
// in the list.
bool g_is_sandboxed = false;
::CONTEXT g_context;

uintptr_t g_pins[kMaxPins];  // Addresses of pages.
size_t g_pin_count = 0;

bool IsInRanges(uintptr_t address) {
  const size_t count = g_range_count.load(std::memory_order_acquire);
  for (size_t i = 0; i < count; ++i) {
    if (address >= g_ranges[i].begin && address < g_ranges[i].end)
      return true;
  }
  return false;
}

uintptr_t PageOf(const Unit& unit, size_t index) {
  return unit.first + unit.delta[index] * kPageSize;
}

// Without the lock, this must not run on a thread that is about to give the
// memory to the kernel unless the result is used before anything is packed.
// That is always so, since a thread that is not waiting prevents packing.
Unit* Find(uintptr_t address, size_t size, bool packed_only) {
  const uintptr_t begin = address & ~(kPageSize - 1);
  const uintptr_t end = address + std::max<size_t>(size, 1);
  for (size_t i = 0; i < g_unit_count; ++i) {
    Unit& unit = g_units[i];
    if (packed_only && unit.state != State::kPacked)
      continue;
    if (end <= unit.first || begin > PageOf(unit, unit.count - 1))
      continue;
    for (size_t k = 0; k < unit.count; ++k) {
      const uintptr_t page = PageOf(unit, k);
      if (page >= begin && page < end)
        return &unit;
    }
  }
  return nullptr;
}

bool IsPacked(const void* address, size_t size) {
  const uintptr_t value = reinterpret_cast<uintptr_t>(address);
  if (g_packed_units.load(std::memory_order_relaxed) == 0)
    return false;
  if (!IsInRanges(value) && !IsInRanges(value + size))
    return false;
  return Find(value, size, true) != nullptr;
}

// ----------------------------------------------------------- Other threads

// The lock for all of the state above. Works in the exception handler of any
// thread. V8 uses it, too, while it restores memory of its own. If it runs into
// memory that is packed here while doing so, for example its own bookkeeping,
// then this thread holds the lock already.
class ScopedLock {
 public:
  ScopedLock() {
    const uint32_t self = GetCurrentThreadId();
    if (g_suspension_lock.load(std::memory_order_relaxed) == self) {
      nested_ = true;
    } else {
      uint32_t expected = 0;
      while (!g_suspension_lock.compare_exchange_weak(
          expected, self, std::memory_order_acquire)) {
        // Exiting ends all other threads, whatever they were doing. It is safe
        // to start over: copies are kept until everything is done.
        if (expected != 0 && g_nt.dll_shutdown_in_progress &&
            g_nt.dll_shutdown_in_progress() &&
            g_suspension_lock.compare_exchange_strong(expected, self)) {
          break;
        }
        expected = 0;
        SwitchToThread();
      }
    }
    g_inside = true;
  }
  ~ScopedLock() {
    g_inside = false;
    if (!nested_)
      g_suspension_lock.store(0, std::memory_order_release);
  }
  ScopedLock(const ScopedLock&) = delete;
  ScopedLock& operator=(const ScopedLock&) = delete;

  static bool IsHeldHere() {
    return g_inside && g_suspension_lock.load(std::memory_order_relaxed) ==
                           GetCurrentThreadId();
  }

 private:
  bool nested_ = false;
};

class ScopedRestoring {
 public:
  ScopedRestoring() { g_restoring_threads.fetch_add(1); }
  ~ScopedRestoring() { g_restoring_threads.fetch_sub(1); }
  ScopedRestoring(const ScopedRestoring&) = delete;
  ScopedRestoring& operator=(const ScopedRestoring&) = delete;
};

// Whether `ids` are all threads that exist. Windows has a structure for each,
// the TEB, in reservations of 2 MB of their own. A thread that is missing in
// the list has just been created, or something unknown has started it.
bool AreAllThreads(const uint32_t* ids, size_t count) {
  constexpr uintptr_t kReservationSize = 2 << 20;
  constexpr uintptr_t kEnd = 0x7FFFFFFF0000;
  // The part of a TEB from 0x30 on.
  struct Teb {
    const void* self;
    uintptr_t unused[1];
    uintptr_t process_id;
    uintptr_t thread_id;
    uintptr_t unused_too[2];
    const void* peb;
  };
  constexpr size_t kTebOffset = 0x30;
  const auto* const own = reinterpret_cast<const Teb*>(
      reinterpret_cast<const char*>(NtCurrentTeb()) + kTebOffset);
  // As WIN32_MEMORY_REGION_INFORMATION.
  struct Reservation {
    void* base;
    ULONG protection;
    ULONG flags;
    SIZE_T size;
    SIZE_T committed;
  };
  constexpr int kReservationInformation = 3;
  size_t found = 0;
  for (uintptr_t address = 0; address < kEnd;) {
    MEMORY_BASIC_INFORMATION info;
    Reservation reservation;
    if (g_nt.query_virtual_memory(Self(), reinterpret_cast<void*>(address),
                                  kReservationInformation, &reservation,
                                  sizeof(reservation), nullptr) < 0) {
      // Free memory does not belong to one.
      if (!Query(address, &info) || info.State != MEM_FREE)
        return false;
      address += info.RegionSize;
      continue;
    }
    const uintptr_t end =
        reinterpret_cast<uintptr_t>(reservation.base) + reservation.size;
    if (end <= address)
      return false;
    if (reservation.size != kReservationSize ||
        reservation.protection != PAGE_READWRITE) {
      address = end;
      continue;
    }
    const bool is_own =
        reinterpret_cast<uintptr_t>(NtCurrentTeb()) - address <
            kReservationSize ||
        reinterpret_cast<uintptr_t>(own->peb) - address < kReservationSize;
    while (address < end) {
      if (!Query(address, &info))
        return false;
      const uintptr_t next = address + info.RegionSize;
      // The first page tells whether this is something else, so that no memory
      // of others is brought into the working set.
      bool is_teb = is_own;
      for (uintptr_t page = address;
           page < next && info.State == MEM_COMMIT &&
           info.Protect == PAGE_READWRITE && info.Type == MEM_PRIVATE &&
           (is_teb || page == address);
           page += kPageSize) {
        Teb teb;
        if (!Read(reinterpret_cast<void*>(page + kTebOffset), &teb,
                  sizeof(teb))) {
          return false;
        }
        if (reinterpret_cast<uintptr_t>(teb.self) != page ||
            teb.peb != own->peb || teb.process_id != own->process_id) {
          continue;
        }
        if (std::find(ids, ids + count, teb.thread_id) == ids + count)
          return false;
        is_teb = true;
        ++found;
      }
      address = next;
    }
  }
  return found == count;
}

// Whether this thread acts for somebody else, such as the client of a remote
// call. Leaves the last error alone.
bool IsImpersonating() {
  constexpr NTSTATUS kNoToken = static_cast<NTSTATUS>(0xC000007C);
  HANDLE token = nullptr;
  const NTSTATUS status =
      g_nt.open_thread_token(GetCurrentThread(), TOKEN_QUERY, TRUE, &token);
  if (status >= 0)
    CloseHandle(token);
  return status != kNoToken;
}

// Suspends all other threads of the process. Requires the lock.
class ScopedSuspendThreads {
 public:
  ScopedSuspendThreads() {
    // Windows only shows the threads that the client may open, if any. The list
    // lacks those that load DLLs, which do not run anybody else's code.
    if (g_is_sandboxed || (g_thread_list && IsImpersonating()))
      SuspendListed();
    else
      SuspendAll();
    // Suspending a thread does not wait until it has stopped, this does.
    for (size_t i = 0; i < count_; ++i) {
      g_context.ContextFlags = CONTEXT_CONTROL;
      g_nt.get_context_thread(g_threads[i], &g_context);
    }
  }
  ~ScopedSuspendThreads() {
    for (size_t i = 0; i < count_; ++i) {
      g_nt.resume_thread(g_threads[i], nullptr);
      if (!is_listed_)
        CloseHandle(g_threads[i]);
    }
  }
  ScopedSuspendThreads(const ScopedSuspendThreads&) = delete;
  ScopedSuspendThreads& operator=(const ScopedSuspendThreads&) = delete;

  size_t count() const { return count_; }
  // Threads that this process may not open are left out of the list without an
  // error. That is so for all of them in the sandbox of a renderer.
  bool is_complete() const { return is_complete_; }
  // To pack, nothing may run. To restore, threads can be left out that do not
  // use memory of ours yet: they wait for the lock before they do.
  bool can_pack() const {
    if (!is_listed_)
      return is_complete_;
    g_thread_ids[count_] = GetCurrentThreadId();
    return is_complete_ && AreAllThreads(g_thread_ids, count_ + 1);
  }

 private:
  void SuspendListed() {
    is_listed_ = true;
    // One is left free for this thread.
    const size_t count =
        g_thread_list(g_threads, g_thread_ids, std::size(g_threads) - 1);
    const DWORD self = GetCurrentThreadId();
    for (size_t i = 0; i < count; ++i) {
      // Fails for a thread that has ended.
      if (g_thread_ids[i] != self &&
          g_nt.suspend_thread(g_threads[i], nullptr) >= 0) {
        g_threads[count_] = g_threads[i];
        g_thread_ids[count_++] = g_thread_ids[i];
      }
    }
    is_complete_ = count != 0;
  }

  void SuspendAll() {
    const DWORD self = GetCurrentThreadId();
    HANDLE previous = nullptr;
    bool keep_previous = false;
    bool found_self = false;
    while (true) {
      // New threads are added to the end of the list. By the time that is
      // reached, there is no thread left that could start another one.
      HANDLE thread = nullptr;
      const NTSTATUS status =
          g_nt.get_next_thread(Self(), previous,
                               THREAD_SUSPEND_RESUME | THREAD_GET_CONTEXT |
                                   THREAD_QUERY_LIMITED_INFORMATION,
                               0, 0, &thread);
      if (previous != nullptr && !keep_previous)
        CloseHandle(previous);
      if (status < 0) {
        constexpr NTSTATUS kNoMoreEntries = static_cast<NTSTATUS>(0x8000001A);
        is_complete_ = status == kNoMoreEntries && found_self;
        break;
      }
      previous = thread;
      // Fails for a thread that is about to end.
      const bool is_self = GetThreadId(thread) == self;
      found_self |= is_self;
      keep_previous = !is_self && g_nt.suspend_thread(thread, nullptr) >= 0;
      if (keep_previous) {
        if (count_ == std::size(g_threads))
          Crash();
        g_threads[count_++] = thread;
      }
    }
  }

  size_t count_ = 0;
  bool is_listed_ = false;
  bool is_complete_ = false;
};

// -------------------------------------------------------------- System calls

// What the stub of every system call looks like. The test decides between two
// ways into the kernel; nothing but some hypervisors needs the second one. That
// is where the detour goes: the test is replaced by one of a flag of this file,
// and the second way by a jump to g_gate_entry. So nothing slows down while
// nothing is packed.
//
//   0  4C 8B D1                 mov r10, rcx
//   3  B8 nn nn 00 00           mov eax, nn
//   8  F6 04 25 08 03 FE 7F 01  test byte ptr [7FFE0308h], 1
//  16  75 03                    jne +3
//  18  0F 05                    syscall
//  20  C3                       ret
//  21  CD 2E                    int 2Eh
//  23  C3                       ret
//  24  (8 bytes of padding)
//
// The new test has the same length thanks to a prefix without effect:
//
//   8  40 F6 05 nn nn nn nn 01  test byte ptr [rip + nn], 1
//
// It finds the flag relative to the next instruction, like the jump. An address
// as in the original would have to be below 2 GB, but PartitionAlloc reserves
// all of that when the process starts (ZeroSegment).
constexpr uint8_t kStubStart[] = {0x4C, 0x8B, 0xD1, 0xB8};
constexpr uint8_t kStubEnd[] = {0xF6, 0x04, 0x25, 0x08, 0x03, 0xFE, 0x7F, 0x01,
                                0x75, 0x03, 0x0F, 0x05, 0xC3, 0xCD, 0x2E, 0xC3};
constexpr uint8_t kPadding[] = {0x0F, 0x1F, 0x84, 0, 0, 0, 0, 0};
constexpr size_t kStubSize = 24;
constexpr size_t kStubTest = 8;
constexpr size_t kStubSyscall = 18;
constexpr size_t kStubReturn = 20;
constexpr size_t kStubDetour = 21;
constexpr uintptr_t kSystemCallFlag = 0x7FFE0308;

// Two modules have system calls: numbers from 0 and from 0x1000.
constexpr uint32_t kNumbersPerModule = 0x800;
constexpr uint32_t kWindowNumbers = 0x1000;

enum Rule : uint8_t {
  // Restore everything first. The arguments may contain pointers in structures
  // that nobody described here.
  kRestore = 0,
  // The arguments of these can be checked; see kCalls.
  kCheckPointers,
  kCheckMemory,
  kCheckQuery,
  kCheckResult,
  kCheckRanges,
  kCheckSystemClass,
  kCheckProcessClass,
  kCheckBuffer,
  kCheckString,
  kCheckTraceControl,
  kCheckTraceEvent,
  kCheckPost,
  kCheckMessage,
  kCheckConnection,
  kCheckDescriptor,
};

struct Call {
  const char* name;
  Rule rule;
  uint16_t pointers;  // One bit for each argument that points to memory, at
                      // most one page of it, without more pointers.
  bool waits;         // An idle thread may be in it.
  // The same for arguments that have to be null, because they would point to
  // structures with more pointers.
  uint8_t empty = 0;
  // Which argument points to memory of any size, and which has the size, in
  // units of so many bytes.
  uint8_t buffer = 2;
  uint8_t size = 3;
  uint8_t unit = 1;
};
constexpr size_t kMaxArguments = 11;

// What idle threads wait in, and what they do when they wake up only to find
// that there is little to do.
constexpr Call kCalls[] = {
    {"NtWaitForSingleObject", kCheckPointers, 0b100, true},
    {"NtWaitForMultipleObjects", kCheckPointers, 0b10010, true},
    {"NtWaitForAlertByThreadId", kCheckPointers, 0b11, true},
    {"NtWaitForKeyedEvent", kCheckPointers, 0b1010, true},
    {"NtWaitForWorkViaWorkerFactory", kCheckPointers, 0b11010, true},
    {"NtRemoveIoCompletion", kCheckPointers, 0b11110, true},
    {"NtRemoveIoCompletionEx", kCheckPointers, 0b11010, true},
    {"NtDelayExecution", kCheckPointers, 0b10, true},
    {"NtSignalAndWaitForSingleObject", kCheckPointers, 0b1000, true},
    {"NtAlpcSendWaitReceivePort", kCheckMessage, 0, true},
    // Then these handle a call to this process and find out who makes it. The
    // others of this kind are not needed to answer, or not described here.
    {"NtAlpcAcceptConnectPort", kCheckConnection, 0b10001, false, 0b1000},
    {"NtAlpcDisconnectPort", kCheckPointers, 0, false},
    {"NtAlpcQueryInformation", kCheckPointers, 0b10100, false},
    {"NtAlpcQueryInformationMessage", kCheckPointers, 0b101010, false},
    {"NtAlpcCancelMessage", kCheckPointers, 0b100, false},
    {"NtAlpcImpersonateClientOfPort", kCheckPointers, 0b10, false},
    {"NtAlpcImpersonateClientContainerOfPort", kCheckPointers, 0b10, false},
    {"NtAlpcDeleteSecurityContext", kCheckPointers, 0, false},
    {"NtAlpcRevokeSecurityContext", kCheckPointers, 0, false},
    // Large messages.
    {"NtAlpcCreatePortSection", kCheckPointers, 0b110000, false},
    {"NtAlpcDeletePortSection", kCheckPointers, 0, false},
    {"NtAlpcCreateSectionView", kCheckPointers, 0b100, false},
    {"NtAlpcDeleteSectionView", kCheckPointers, 0, false},
    {"NtAlpcCreateResourceReserve", kCheckPointers, 0b1000, false},
    {"NtAlpcDeleteResourceReserve", kCheckPointers, 0, false},
    {"NtImpersonateAnonymousToken", kCheckPointers, 0, false},
    {"NtQueryInformationToken", kCheckBuffer, 0b10000, false},
    {"NtAccessCheckByType", kCheckDescriptor, 0b11111000010, false, 0b10000},
    {"NtAccessCheck", kCheckDescriptor, 0b11111000, false},
    {"NtYieldExecution", kCheckPointers, 0, false},
    {"NtAlertThreadByThreadId", kCheckPointers, 0, false},
    {"NtAlertThreadByThreadIdEx", kCheckPointers, 0b10, false},
    {"NtReleaseKeyedEvent", kCheckPointers, 0b1010, false},
    // Without a name. Timers of base/ make one each time they start.
    {"NtCreateEvent", kCheckPointers, 0b1, false, 0b100},
    {"NtSetEvent", kCheckPointers, 0b10, false},
    {"NtSetEventEx", kCheckPointers, 0b10, false},
    {"NtResetEvent", kCheckPointers, 0b10, false},
    {"NtClearEvent", kCheckPointers, 0, false},
    {"NtReleaseSemaphore", kCheckPointers, 0b100, false},
    {"NtReleaseMutant", kCheckPointers, 0b10, false},
    {"NtSetIoCompletion", kCheckPointers, 0, false},
    {"NtSetIoCompletionEx", kCheckPointers, 0, false},
    {"NtReleaseWorkerFactoryWorker", kCheckPointers, 0, false},
    {"NtWorkerFactoryWorkerReady", kCheckPointers, 0, false},
    {"NtSetInformationWorkerFactory", kCheckPointers, 0b100, false},
    {"NtSetTimer2", kCheckPointers, 0b1110, false},
    {"NtSetTimerEx", kCheckPointers, 0b100, false},
    {"NtSetTimer", kCheckPointers, 0b1000010, false},
    {"NtCancelTimer", kCheckPointers, 0b10, false},
    {"NtCreateTimer", kCheckPointers, 0b1, false, 0b100},
    {"NtCreateMutant", kCheckPointers, 0b1, false, 0b100},
    {"NtCancelTimer2", kCheckPointers, 0b10, false},
    {"NtAssociateWaitCompletionPacket", kCheckPointers, 0b10000000, false},
    {"NtCancelWaitCompletionPacket", kCheckPointers, 0, false},
    {"NtQueryWnfStateData", kCheckPointers, 0b111111, false},
    // DLLs of Windows count which of their features are used, and report it
    // after 5 minutes. Windows takes at most 4096 bytes.
    {"NtUpdateWnfStateData", kCheckPointers, 0b11011, false},
    // A state of the system has changed that some DLL wants to know.
    {"NtGetCompleteWnfStateSubscription", kCheckBuffer, 0b11, false, 0, 4, 5},
    // Somebody has started or stopped to trace events of this process, which
    // then may have to write some.
    {"NtTraceControl", kCheckTraceControl, 0b100000, false, 0b110, 3, 4},
    {"NtTraceEvent", kCheckTraceEvent, 0b1000, false},
    {"NtQueryPerformanceCounter", kCheckPointers, 0b11, false},
    {"NtClose", kCheckPointers, 0, false},
    // V8 has a handle for each thread, which the thread makes when it starts.
    {"NtDuplicateObject", kCheckPointers, 0b1000, false},
    {"NtTestAlert", kCheckPointers, 0, false},
    {"NtTerminateThread", kCheckPointers, 0, false},
    {"NtFlushProcessWriteBuffers", kCheckPointers, 0, false},
    {"NtQueryInformationThread", kCheckPointers, 0b10100, false},
    {"NtSetInformationThread", kCheckPointers, 0b100, false},
    // Idle threads of the system's thread pool.
    {"NtOpenProcessToken", kCheckPointers, 0b100, false},
    {"NtOpenProcessTokenEx", kCheckPointers, 0b1000, false},
    {"NtOpenThreadToken", kCheckPointers, 0b1000, false},
    {"NtOpenThreadTokenEx", kCheckPointers, 0b10000, false},
    // V8 and the allocators manage memory of their own with these.
    {"NtAllocateVirtualMemory", kCheckMemory, 3, false},
    {"NtAllocateVirtualMemoryEx", kCheckMemory, 2, false},
    {"NtFreeVirtualMemory", kCheckMemory, 2, false},
    {"NtProtectVirtualMemory", kCheckMemory, 2, false},
    {"NtUnlockVirtualMemory", kCheckMemory, 2, false},
    {"NtSetInformationVirtualMemory", kCheckRanges, 0b10000, false},
    {"NtQueryVirtualMemory", kCheckQuery, 0b101000, false},
    // Timers that look at the use of memory and processors.
    {"NtQuerySystemInformation", kCheckSystemClass, 0b1010, false},
    {"NtQueryInformationProcess", kCheckProcessClass, 0b10100, false},
    // The end of a window procedure.
    {"NtCallbackReturn", kCheckResult, 0, false},
    {"NtUserMsgWaitForMultipleObjectsEx", kCheckPointers, 0b10, true},
    {"NtUserGetMessage", kCheckPointers, 0b1, true},
    {"NtUserWaitMessage", kCheckPointers, 0, true},
    {"NtUserPeekMessage", kCheckPointers, 0b1, false},
    {"NtUserTranslateMessage", kCheckPointers, 0b1, false},
    {"NtUserDispatchMessage", kCheckPointers, 0b1, false},
    {"NtUserGetQueueStatus", kCheckPointers, 0, false},
    // Threads that Windows starts ask for these: a number in, a number out.
    {"NtUserGetKeyboardLayout", kCheckPointers, 0, false},
    {"NtUserGetThreadState", kCheckPointers, 0, false},
    {"NtUserSetTimer", kCheckPointers, 0, false},
    {"NtUserKillTimer", kCheckPointers, 0, false},
    {"NtUserPostThreadMessage", kCheckPointers, 0, false},
    // How COM gives a call to the thread that an object belongs to.
    {"NtUserPostMessage", kCheckPost, 0, false},
    // Chromium looks for windows that cover its own whenever any window has
    // moved, even of other programs.
    {"NtUserGetAncestor", kCheckPointers, 0, false},
    {"NtUserBuildHwndList", kCheckBuffer, 0b10000000, false, 0, 6, 5, 8},
    {"NtUserGetClassName", kCheckString, 0b100, false},
    {"NtUserGetLayeredWindowAttributes", kCheckPointers, 0b1110, false},
    {"NtUserTransformRect", kCheckPointers, 0b1, false},
    {"NtUserSetWinEventHook", kCheckPointers, 0, false, 0b1000},
    {"NtUserUnhookWinEvent", kCheckPointers, 0, false},
    {"NtGdiCreateRectRgn", kCheckPointers, 0, false},
    {"NtGdiCombineRgn", kCheckPointers, 0, false},
    {"NtGdiOffsetRgn", kCheckPointers, 0, false},
    {"NtGdiGetRgnBox", kCheckPointers, 0b10, false},
    {"NtGdiGetRegionData", kCheckBuffer, 0, false, 0, 2, 1},
    {"NtGdiFlush", kCheckPointers, 0, false},
};
// The first 32 arguments of the others are not looked at. These are left alone:
// they do not return to the stub, and get a structure on the stack.
constexpr const char* kUnchangedCalls[] = {"NtContinue", "NtContinueEx",
                                           "NtRaiseException"};

struct Module {
  uint8_t* first = nullptr;  // Stub.
  uint8_t* last = nullptr;
};
bool g_has_gate = false;
// ntdll.dll and win32u.dll. A process that may not use windows has no
// win32u.dll and does not need it, since all of its calls fail.
Module g_modules[2];
// The distance of each stub from the first one of its module, in units of 16
// bytes, plus one.
uint16_t g_stubs[2][kNumbersPerModule];
uint8_t g_rules[2][kNumbersPerModule];  // Index in kCalls plus one, or 0.
// Further stubs with a number that is in g_stubs already: ntdll.dll has some
// for its own use that it does not export.
constexpr size_t kMaxExtraStubs = 64;
uint8_t* g_extra_stubs[kMaxExtraStubs];
size_t g_extra_stub_count = 0;
// Copies of stubs that the sandbox has replaced, which are used instead.
constexpr size_t kMaxCopies = 32;
uint8_t* g_copies[kMaxCopies];
uint32_t g_copy_numbers[kMaxCopies];
size_t g_copy_count = 0;
bool g_has_unknown_copies = false;
uintptr_t g_waiting[64];  // Instruction pointers of waiting threads.
size_t g_waiting_count = 0;
uintptr_t g_callback_dispatcher = 0;
// Not 0 while something is packed. Has a page of its own, behind g_code.
volatile uint8_t* g_gate_flag = nullptr;
// One page of code within 2 GB of all stubs.
uint8_t* g_code = nullptr;
size_t g_code_used = 0;
uint8_t* g_gate_entry = nullptr;
constexpr size_t kCodeSize = kPageSize;

uint8_t* StubOf(uint32_t number) {
  const size_t module = number >= kWindowNumbers ? 1 : 0;
  const uint32_t index = number - (module ? kWindowNumbers : 0);
  if (index < kNumbersPerModule && g_stubs[module][index] != 0)
    return g_modules[module].first + (g_stubs[module][index] - 1) * size_t{16};
  for (size_t i = 0; i < g_copy_count; ++i) {
    if (g_copy_numbers[i] == number)
      return g_copies[i];
  }
  Crash();
}

bool IsStub(const uint8_t* code) {
  return memcmp(code, kStubStart, sizeof(kStubStart)) == 0 && code[6] == 0 &&
         code[7] == 0 && memcmp(code + 8, kStubEnd, sizeof(kStubEnd)) == 0;
}

// What the sandbox leaves of a stub: "mov rax, <address>; jmp rax", and the
// end.
bool IsReplaced(const uint8_t* stub) {
  constexpr size_t kUnchanged = 16;
  return stub[0] == 0x48 && stub[1] == 0xB8 && stub[10] == 0xFF &&
         stub[11] == 0xE0 &&
         memcmp(stub + kUnchanged, kStubEnd + kUnchanged - 8,
                kStubSize - kUnchanged) == 0;
}

uint32_t NumberOf(const uint8_t* stub) {
  uint32_t number;
  memcpy(&number, stub + 4, sizeof(number));
  return number;
}

// Calls `callback(stub)` for each stub in memory that can be executed, until it
// returns false. Every "syscall; ret" counts as one, whatever comes before it.
template <typename Callback>
bool ForEachStub(uintptr_t begin, uintptr_t end, Callback callback) {
  while (begin < end) {
    MEMORY_BASIC_INFORMATION info;
    if (!Query(begin, &info))
      return false;
    const uintptr_t next = std::min(
        end, reinterpret_cast<uintptr_t>(info.BaseAddress) + info.RegionSize);
    constexpr DWORD kReadable =
        PAGE_EXECUTE_READ | PAGE_EXECUTE_READWRITE | PAGE_EXECUTE_WRITECOPY;
    if (info.State == MEM_COMMIT && info.Protect == PAGE_EXECUTE)
      return false;  // Cannot be searched.
    if (info.State == MEM_COMMIT && (info.Protect & kReadable)) {
      constexpr uint32_t kSystemCall = 0xC3050F;  // syscall; ret
      for (uintptr_t address = begin; address + sizeof(uint32_t) <= next;
           ++address) {
        uint32_t code;
        memcpy(&code, reinterpret_cast<const void*>(address), sizeof(code));
        if ((code & 0xFFFFFF) != kSystemCall)
          continue;
        const uintptr_t stub = address - kStubSyscall;
        if (address < begin + kStubSyscall || stub + kStubSize > next ||
            !callback(reinterpret_cast<uint8_t*>(stub))) {
          return false;
        }
      }
    }
    begin = next;
  }
  return true;
}

bool IsHooked(const uint8_t* stub);

uintptr_t EndOfModule(HMODULE handle) {
  const uintptr_t base = reinterpret_cast<uintptr_t>(handle);
  const auto* dos = reinterpret_cast<const IMAGE_DOS_HEADER*>(base);
  const auto* headers =
      reinterpret_cast<const IMAGE_NT_HEADERS64*>(base + dos->e_lfanew);
  return base + headers->OptionalHeader.SizeOfImage;
}

// Stubs are in the order of their numbers. This is only right if there is a
// copy with the number.
uint32_t NumberOfReplaced(const uint8_t* first, const uint8_t* stub) {
  constexpr size_t kDistance = 32;
  uint32_t distance = 0;
  while (static_cast<size_t>(stub - first) >= kDistance) {
    stub -= kDistance;
    ++distance;
    if (IsStub(stub))
      return NumberOf(stub) + distance;
  }
  return ~0u;
}

// Finds all stubs of a module. Returns false if one of them was changed by
// somebody else, or if anything looks different.
bool FindStubs(size_t index, HMODULE handle) {
  Module& module = g_modules[index];
  const uintptr_t base = reinterpret_cast<uintptr_t>(handle);
  const uintptr_t end = EndOfModule(handle);
  uint8_t* replaced[kMaxCopies];
  size_t replaced_count = 0;
  if (!ForEachStub(base, end,
                   [&](uint8_t* stub) {
                     if (index == 0 && IsHooked(stub))
                       return true;
                     if (index == 0 && IsReplaced(stub)) {
                       if (replaced_count == g_copy_count)
                         return false;
                       replaced[replaced_count++] = stub;
                       return true;
                     }
                     if (!IsStub(stub))
                       return false;
                     if (!module.first)
                       module.first = stub;
                     module.last = stub;
                     return true;
                   }) ||
      !module.first) {
    return false;
  }
  const uint32_t offset = index ? kWindowNumbers : 0;
  if (!ForEachStub(
          reinterpret_cast<uintptr_t>(module.first),
          reinterpret_cast<uintptr_t>(module.last + kStubSize + 8),
          [&](uint8_t* stub) {
            if (!IsStub(stub))
              return true;
            const uint32_t number = NumberOf(stub) - offset;
            const size_t distance = (stub - module.first) / 16;
            if (number >= kNumbersPerModule ||
                (stub - module.first) % 16 != 0 || distance >= 0xFFFF) {
              return false;
            }
            if (g_stubs[index][number] == 0) {
              g_stubs[index][number] = static_cast<uint16_t>(distance + 1);
              return true;
            }
            if (g_extra_stub_count == kMaxExtraStubs)
              return false;
            g_extra_stubs[g_extra_stub_count++] = stub;
            return true;
          })) {
    return false;
  }
  if (index == 0) {
    // Each of them needs its copy, and the other way round. There can be a
    // further stub with the same number, which was not replaced.
    if (replaced_count != g_copy_count)
      return false;
    for (size_t i = 0; i < replaced_count; ++i) {
      const uint32_t number = NumberOfReplaced(module.first, replaced[i]);
      uint32_t* const copies_end = g_copy_numbers + g_copy_count;
      if (number >= kNumbersPerModule ||
          std::find(g_copy_numbers, copies_end, number) == copies_end) {
        return false;
      }
      for (size_t k = 0; k < i; ++k) {
        if (NumberOfReplaced(module.first, replaced[k]) == number)
          return false;
      }
    }
  }
  for (size_t i = 0; i < std::size(kCalls); ++i) {
    const auto* stub = reinterpret_cast<const uint8_t*>(
        GetProcAddress(handle, kCalls[i].name));
    if (!stub)
      continue;
    const bool is_replaced = index == 0 && IsReplaced(stub);
    if (!IsStub(stub) && (!is_replaced || kCalls[i].waits))
      return false;
    const uint32_t number =
        is_replaced ? NumberOfReplaced(module.first, stub) : NumberOf(stub);
    g_rules[index][number - offset] = static_cast<uint8_t>(i + 1);
    if (!kCalls[i].waits)
      continue;
    const auto add_waiting = [](const uint8_t* waiting) {
      if (g_waiting_count < std::size(g_waiting)) {
        g_waiting[g_waiting_count++] =
            reinterpret_cast<uintptr_t>(waiting + kStubReturn);
      }
    };
    add_waiting(StubOf(number));
    for (size_t k = 0; k < g_extra_stub_count; ++k) {
      if (NumberOf(g_extra_stubs[k]) == number)
        add_waiting(g_extra_stubs[k]);
    }
  }
  for (const char* name : kUnchangedCalls) {
    const auto* stub =
        reinterpret_cast<const uint8_t*>(GetProcAddress(handle, name));
    if (stub && IsStub(stub))
      g_stubs[index][NumberOf(stub) - offset] = 0;
  }
  return true;
}

void EmitBytes(std::initializer_list<uint8_t> bytes) {
  for (uint8_t byte : bytes)
    g_code[g_code_used++] = byte;
}
template <typename T>
void Emit(T value) {
  memcpy(g_code + g_code_used, &value, sizeof(value));
  g_code_used += sizeof(value);
}
void EmitJump(const void* target) {
  EmitBytes({0xFF, 0x25, 0, 0, 0, 0});  // jmp [rip]
  Emit(reinterpret_cast<uintptr_t>(target));
}
// test byte ptr [rip + distance], 1: 8 bytes.
void WriteTest(uint8_t* code) {
  const int32_t distance = static_cast<int32_t>(
      const_cast<const uint8_t*>(g_gate_flag) - (code + 8));
  constexpr uint8_t kTest[] = {0x40, 0xF6, 0x05};
  memcpy(code, kTest, sizeof(kTest));
  memcpy(code + sizeof(kTest), &distance, sizeof(distance));
  code[7] = 1;
}
void WriteJump(uint8_t* code, const uint8_t* target) {
  const int32_t distance = static_cast<int32_t>(target - (code + 5));
  code[0] = 0xE9;  // jmp rel32
  memcpy(code + 1, &distance, sizeof(distance));
}

// Allocates pages for g_code and the flag below `low`, but less than 2 GB below
// `high`, so that 32 bits are enough for the distance to everything in between.
uint8_t* AllocateNear(uintptr_t low, uintptr_t high) {
  constexpr size_t kSize = kCodeSize + kPageSize;
  constexpr uintptr_t kMaxDistance = 0x70000000;
  const uintptr_t limit = high > kMaxDistance ? high - kMaxDistance : 0x10000;
  for (uintptr_t address = low; address > limit;) {
    MEMORY_BASIC_INFORMATION info;
    if (!Query(address - 1, &info))
      return nullptr;
    const uintptr_t base = reinterpret_cast<uintptr_t>(info.BaseAddress);
    if (info.State == MEM_FREE) {
      const uintptr_t target =
          (base + info.RegionSize - kSize) & ~uintptr_t{0xFFFF};
      if (target >= base && target > limit) {
        if (void* result =
                VirtualAlloc(reinterpret_cast<void*>(target), kSize,
                             MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE)) {
          return static_cast<uint8_t*>(result);
        }
      }
      address = base;
    } else {
      address = reinterpret_cast<uintptr_t>(info.AllocationBase);
    }
  }
  return nullptr;
}

// A copy of a stub that skips the gate.
template <typename Function>
void MakeOriginal(const uint8_t* stub, Function* function) {
  void* const original = g_code + g_code_used;
  memcpy(function, &original, sizeof(original));
  EmitBytes({0x4C, 0x8B, 0xD1, 0xB8});
  Emit(NumberOf(stub));
  EmitJump(stub + kStubSyscall);
}

bool MakeWritable(uint8_t* begin, uint8_t* end, bool writable) {
  void* base = begin;
  SIZE_T size = end - begin;
  ULONG old;
  return g_nt.protect_virtual_memory(
             Self(), &base, &size,
             writable ? PAGE_EXECUTE_READWRITE : PAGE_EXECUTE_READ, &old) >= 0;
}

// Runs before each system call while something is packed. `registers` are the
// first four arguments, `stack` is where the stack pointer was. Returns where
// to continue.
const uint8_t* Gate(uint32_t number,
                    void* const* registers,
                    void* const* stack);

void EmitGateEntry() {
  // Saves the arguments and the number, and calls Gate().
  g_gate_entry = g_code + g_code_used;
  EmitBytes({0x41, 0x51,                    // push r9
             0x41, 0x50,                    // push r8
             0x52,                          // push rdx
             0x51,                          // push rcx
             0x50,                          // push rax
             0x48, 0x83, 0xEC, 0x20,        // sub rsp, 20h
             0x89, 0xC1,                    // mov ecx, eax
             0x48, 0x8D, 0x54, 0x24, 0x28,  // lea rdx, [rsp+28h]
             0x4C, 0x8D, 0x44, 0x24, 0x48,  // lea r8, [rsp+48h]
             0x48, 0xB8});                  // mov rax, Gate
  Emit(reinterpret_cast<uintptr_t>(&Gate));
  EmitBytes({0xFF, 0xD0,              // call rax
             0x49, 0x89, 0xC3,        // mov r11, rax
             0x48, 0x83, 0xC4, 0x20,  // add rsp, 20h
             0x58,                    // pop rax
             0x59,                    // pop rcx
             0x5A,                    // pop rdx
             0x41, 0x58,              // pop r8
             0x41, 0x59,              // pop r9
             0x49, 0x89, 0xCA,        // mov r10, rcx
             0x41, 0xFF, 0xE3});      // jmp r11
}

// A stub with the gate, for those that have no space for a jump.
uint8_t* EmitGatedStub(const uint8_t* stub) {
  uint8_t* const code = g_code + g_code_used;
  EmitBytes({0x4C, 0x8B, 0xD1, 0xB8});
  Emit(NumberOf(stub));
  WriteTest(g_code + g_code_used);
  g_code_used += 8;
  EmitBytes({0x0F, 0x85});  // jne
  Emit(static_cast<int32_t>(g_gate_entry - (g_code + g_code_used + 4)));
  EmitJump(stub + kStubSyscall);
  return code;
}

bool AddGateToStub(uint8_t* stub) {
  // Somebody may have changed it since FindStubs().
  if (!IsStub(stub) || g_code_used + 64 > kCodeSize)
    return false;
  if (memcmp(stub + kStubSize, kPadding, sizeof(kPadding)) != 0) {
    WriteJump(stub, EmitGatedStub(stub));
    return true;
  }
  WriteJump(stub + kStubDetour, g_gate_entry);
  WriteTest(stub + kStubTest);
  return true;
}

// The code that the sandbox runs instead of a stub calls the copy in the end.
bool AddGateToCopy(uint8_t* copy) {
  if (!IsStub(copy) || g_code_used + 64 > kCodeSize)
    return false;
  if (!MakeWritable(copy, copy + kStubSize, true))
    return false;
  // jmp [rip]: 14 bytes, so the end with the system call stays.
  const uint8_t* const target = EmitGatedStub(copy);
  constexpr uint8_t kJump[] = {0xFF, 0x25, 0, 0, 0, 0};
  memcpy(copy, kJump, sizeof(kJump));
  memcpy(copy + sizeof(kJump), &target, sizeof(target));
  return MakeWritable(copy, copy + kStubSize, false);
}

// Changes all stubs. No other thread may be in the middle of one, except behind
// the syscall instruction, which stays the same: that is where FindPins() found
// them all, and they cannot go on. If this fails half way, those that were
// changed still work as before, since the flag is 0.
bool InstallGate() {
  if (!MakeWritable(g_code, g_code + kCodeSize, true))
    return false;
  if (!g_gate_entry)
    EmitGateEntry();
  for (size_t index = 0; index < std::size(g_modules); ++index) {
    const Module& module = g_modules[index];
    if (!module.first)
      continue;
    if (!MakeWritable(module.first, module.last + 32, true))
      return false;
    for (uint32_t i = 0; i < kNumbersPerModule; ++i) {
      if (g_stubs[index][i] != 0 &&
          !AddGateToStub(module.first + (g_stubs[index][i] - 1) * size_t{16})) {
        return false;
      }
    }
    for (size_t i = 0; i < g_extra_stub_count; ++i) {
      uint8_t* const stub = g_extra_stubs[i];
      if (stub >= module.first && stub <= module.last && !AddGateToStub(stub))
        return false;
    }
    if (!MakeWritable(module.first, module.last + 32, false))
      return false;
  }
  for (size_t i = 0; i < g_copy_count; ++i) {
    if (!AddGateToCopy(g_copies[i]))
      return false;
  }
  g_has_gate = true;
  return MakeWritable(g_code, g_code + kCodeSize, false);
}

// ---------------------------------------------------------- Asynchronous I/O

// Everything that the kernel may write to, or read, after the call returned.
struct Operation {
  std::atomic<IO_STATUS_BLOCK*> status{nullptr};
  std::atomic<uint32_t> busy{0};  // The call has not returned yet.
  uint32_t unknown = 0;           // Not 0: refers to memory in an unknown way.
  // Not one array of pairs, to do without padding.
  const void* buffers[6] = {};
  uint32_t sizes[6] = {};
};
constexpr size_t kMaxOperations = 256;
constexpr size_t kProbes = 32;
constinit Operation g_operations[kMaxOperations];
std::atomic<uint32_t> g_lost_operations{0};

bool IsPending(IO_STATUS_BLOCK* block) {
  NTSTATUS status;
  return Read(block, &status, sizeof(status)) && status == kStatusPending;
}

void RestoreForIo(const void* address);

class ScopedOperation {
 public:
  ScopedOperation(IO_STATUS_BLOCK* status) : status_(status) {
    Check(status, sizeof(*status));
    const size_t start = (reinterpret_cast<uintptr_t>(status) >> 4) * 7;
    for (size_t i = 0; i < kProbes; ++i) {
      Operation& entry = g_operations[(start + i) % kMaxOperations];
      IO_STATUS_BLOCK* current = entry.status.load(std::memory_order_relaxed);
      // Blocks are used again and again. Two calls at the same time with the
      // same one would be a bug of the caller.
      if (current != nullptr && current != status &&
          (entry.busy.load(std::memory_order_relaxed) || IsPending(current))) {
        continue;
      }
      uint32_t expected = 0;
      if (!entry.busy.compare_exchange_strong(expected, 1))
        continue;
      if (entry.status.load(std::memory_order_relaxed) != current) {
        entry.busy = 0;
        continue;
      }
      entry_ = &entry;
      break;
    }
    if (!entry_) {
      // Nothing is packed any more, see FindPins().
      g_lost_operations.fetch_add(1, std::memory_order_relaxed);
      return;
    }
    entry_->status.store(status, std::memory_order_relaxed);
    entry_->unknown = 0;
    memset(entry_->buffers, 0, sizeof(entry_->buffers));
  }

  void AddBuffer(const void* address, uint32_t size) {
    if (address == nullptr || size == 0)
      return;
    Check(address, size);
    if (!entry_)
      return;
    if (buffer_count_ == std::size(entry_->buffers)) {
      entry_->unknown = 1;
      return;
    }
    entry_->buffers[buffer_count_] = address;
    entry_->sizes[buffer_count_++] = size;
  }

  // Memory that is referred to by a structure whose layout is not known here.
  void AddUnknown(const void* address, uint32_t code = 1) {
    if (g_packed_units.load(std::memory_order_relaxed) != 0)
      RestoreForIo(address);
    if (entry_)
      entry_->unknown = code;
  }

  // Kernel32 marks the block as pending before the call, others may not.
  void Start() {
    if (!status_)
      return;
    previous_ = status_->Status;
    status_->Status = kStatusPending;
  }

  NTSTATUS Finish(NTSTATUS result) {
    if (result < 0 && result != static_cast<NTSTATUS>(0x80000005) && status_ &&
        status_->Status == kStatusPending) {
      status_->Status = previous_;  // The kernel left it alone.
    }
    if (entry_) {
      if (result != kStatusPending)
        entry_->status.store(nullptr, std::memory_order_relaxed);
      entry_->busy.store(0, std::memory_order_release);
    }
    return result;
  }

 private:
  static void Check(const void* address, size_t size) {
    if (IsPacked(address, size))
      RestoreForIo(address);
  }

  IO_STATUS_BLOCK* const status_;
  Operation* entry_ = nullptr;
  size_t buffer_count_ = 0;
  NTSTATUS previous_ = 0;
};

using ApcRoutine = void*;
using ReadWriteFile = NTSTATUS(NTAPI*)(HANDLE,
                                       HANDLE,
                                       ApcRoutine,
                                       void*,
                                       IO_STATUS_BLOCK*,
                                       void*,
                                       ULONG,
                                       LARGE_INTEGER*,
                                       ULONG*);
using ControlFile = NTSTATUS(NTAPI*)(HANDLE,
                                     HANDLE,
                                     ApcRoutine,
                                     void*,
                                     IO_STATUS_BLOCK*,
                                     ULONG,
                                     void*,
                                     ULONG,
                                     void*,
                                     ULONG);
using NotifyDirectory = NTSTATUS(NTAPI*)(HANDLE,
                                         HANDLE,
                                         ApcRoutine,
                                         void*,
                                         IO_STATUS_BLOCK*,
                                         void*,
                                         ULONG,
                                         ULONG,
                                         BOOLEAN);
using NotifyDirectoryEx = NTSTATUS(NTAPI*)(HANDLE,
                                           HANDLE,
                                           ApcRoutine,
                                           void*,
                                           IO_STATUS_BLOCK*,
                                           void*,
                                           ULONG,
                                           ULONG,
                                           BOOLEAN,
                                           int);
using NotifyKey = NTSTATUS(NTAPI*)(HANDLE,
                                   HANDLE,
                                   ApcRoutine,
                                   void*,
                                   IO_STATUS_BLOCK*,
                                   ULONG,
                                   BOOLEAN,
                                   void*,
                                   ULONG,
                                   BOOLEAN);
using NotifyKeys = NTSTATUS(NTAPI*)(HANDLE,
                                    ULONG,
                                    void*,
                                    HANDLE,
                                    ApcRoutine,
                                    void*,
                                    IO_STATUS_BLOCK*,
                                    ULONG,
                                    BOOLEAN,
                                    void*,
                                    ULONG,
                                    BOOLEAN);
using LockFile = NTSTATUS(NTAPI*)(HANDLE,
                                  HANDLE,
                                  ApcRoutine,
                                  void*,
                                  IO_STATUS_BLOCK*,
                                  LARGE_INTEGER*,
                                  LARGE_INTEGER*,
                                  ULONG,
                                  BOOLEAN,
                                  BOOLEAN);
using QueryDirectory = NTSTATUS(NTAPI*)(HANDLE,
                                        HANDLE,
                                        ApcRoutine,
                                        void*,
                                        IO_STATUS_BLOCK*,
                                        void*,
                                        ULONG,
                                        int,
                                        BOOLEAN,
                                        void*,
                                        BOOLEAN);
using QueryDirectoryEx = NTSTATUS(NTAPI*)(HANDLE,
                                          HANDLE,
                                          ApcRoutine,
                                          void*,
                                          IO_STATUS_BLOCK*,
                                          void*,
                                          ULONG,
                                          int,
                                          ULONG,
                                          void*);

ReadWriteFile g_read_file;
ReadWriteFile g_write_file;
ReadWriteFile g_read_file_scatter;
ReadWriteFile g_write_file_gather;
ControlFile g_device_io_control_file;
ControlFile g_fs_control_file;
NotifyDirectory g_notify_directory;
NotifyDirectoryEx g_notify_directory_ex;
NotifyKey g_notify_key;
NotifyKeys g_notify_keys;
LockFile g_lock_file;
QueryDirectory g_query_directory;
QueryDirectoryEx g_query_directory_ex;

using EndProcess = NTSTATUS(NTAPI*)(HANDLE, NTSTATUS);
EndProcess g_terminate_process;

// Small arguments, which the kernel reads before it returns.
void CheckArgument(const void* address, size_t size) {
  if (address != nullptr && IsPacked(address, size))
    RestoreForIo(address);
}

NTSTATUS NTAPI OnReadFile(HANDLE file,
                          HANDLE event,
                          ApcRoutine apc,
                          void* context,
                          IO_STATUS_BLOCK* status,
                          void* buffer,
                          ULONG size,
                          LARGE_INTEGER* offset,
                          ULONG* key) {
  ScopedOperation operation(status);
  operation.AddBuffer(buffer, size);
  CheckArgument(offset, sizeof(*offset));
  CheckArgument(key, sizeof(*key));
  operation.Start();
  return operation.Finish(g_read_file(file, event, apc, context, status, buffer,
                                      size, offset, key));
}

NTSTATUS NTAPI OnWriteFile(HANDLE file,
                           HANDLE event,
                           ApcRoutine apc,
                           void* context,
                           IO_STATUS_BLOCK* status,
                           void* buffer,
                           ULONG size,
                           LARGE_INTEGER* offset,
                           ULONG* key) {
  ScopedOperation operation(status);
  operation.AddBuffer(buffer, size);
  CheckArgument(offset, sizeof(*offset));
  CheckArgument(key, sizeof(*key));
  operation.Start();
  return operation.Finish(g_write_file(file, event, apc, context, status,
                                       buffer, size, offset, key));
}

NTSTATUS NTAPI OnReadFileScatter(HANDLE file,
                                 HANDLE event,
                                 ApcRoutine apc,
                                 void* context,
                                 IO_STATUS_BLOCK* status,
                                 void* segments,
                                 ULONG size,
                                 LARGE_INTEGER* offset,
                                 ULONG* key) {
  ScopedOperation operation(status);
  operation.AddUnknown(segments);
  operation.Start();
  return operation.Finish(g_read_file_scatter(file, event, apc, context, status,
                                              segments, size, offset, key));
}

NTSTATUS NTAPI OnWriteFileGather(HANDLE file,
                                 HANDLE event,
                                 ApcRoutine apc,
                                 void* context,
                                 IO_STATUS_BLOCK* status,
                                 void* segments,
                                 ULONG size,
                                 LARGE_INTEGER* offset,
                                 ULONG* key) {
  ScopedOperation operation(status);
  operation.AddUnknown(segments);
  operation.Start();
  return operation.Finish(g_write_file_gather(file, event, apc, context, status,
                                              segments, size, offset, key));
}

// Sockets: sending and receiving have an array of buffers.
void AddSocketBuffers(ScopedOperation& operation,
                      const IO_STATUS_BLOCK* status,
                      ULONG code,
                      const void* input,
                      ULONG input_size) {
  constexpr ULONG kReceive = 0x12017;
  constexpr ULONG kReceiveDatagram = 0x1201B;
  constexpr ULONG kSend = 0x1201F;
  constexpr ULONG kSendDatagram = 0x12023;
  struct Buffer {
    ULONG size;
    void* address;
  };
  uintptr_t words[32];
  if (input == nullptr || input_size < sizeof(words[0]))
    return;
  const size_t count =
      std::min<size_t>(input_size / sizeof(words[0]), std::size(words));
  if (!Read(input, words, count * sizeof(words[0])))
    return;
  bool is_known = false;
  if ((code == kReceive || code == kReceiveDatagram || code == kSend ||
       code == kSendDatagram) &&
      count >= 2) {
    Buffer buffers[4];
    const size_t buffer_count = static_cast<uint32_t>(words[1]);
    const auto* array = reinterpret_cast<const Buffer*>(words[0]);
    if (buffer_count > 0 && buffer_count <= std::size(buffers)) {
      CheckArgument(array, buffer_count * sizeof(Buffer));
      if (Read(array, buffers, buffer_count * sizeof(Buffer))) {
        for (size_t i = 0; i < buffer_count; ++i)
          operation.AddBuffer(buffers[i].address, buffers[i].size);
        is_known = true;
      }
    }
  }
  for (size_t i = 0; i < count; ++i) {
    // Notifications about the network refer to their own OVERLAPPED again.
    if (!IsInRanges(words[i]) || (is_known && i == 0) ||
        words[i] == reinterpret_cast<uintptr_t>(status)) {
      continue;
    }
    const void* const address = reinterpret_cast<const void*>(words[i]);
    if (is_known) {
      // An address and its length.
      operation.AddBuffer(address, sizeof(SOCKADDR_STORAGE));
    } else {
      operation.AddUnknown(address, code);
    }
  }
}

NTSTATUS NTAPI OnDeviceIoControlFile(HANDLE file,
                                     HANDLE event,
                                     ApcRoutine apc,
                                     void* context,
                                     IO_STATUS_BLOCK* status,
                                     ULONG code,
                                     void* input,
                                     ULONG input_size,
                                     void* output,
                                     ULONG output_size) {
  ScopedOperation operation(status);
  CheckArgument(input, input_size);
  AddSocketBuffers(operation, status, code, input, input_size);
  operation.AddBuffer(input, input_size);
  if (output != input || output_size > input_size)
    operation.AddBuffer(output, output_size);
  operation.Start();
  return operation.Finish(
      g_device_io_control_file(file, event, apc, context, status, code, input,
                               input_size, output, output_size));
}

NTSTATUS NTAPI OnFsControlFile(HANDLE file,
                               HANDLE event,
                               ApcRoutine apc,
                               void* context,
                               IO_STATUS_BLOCK* status,
                               ULONG code,
                               void* input,
                               ULONG input_size,
                               void* output,
                               ULONG output_size) {
  ScopedOperation operation(status);
  operation.AddBuffer(input, input_size);
  operation.AddBuffer(output, output_size);
  operation.Start();
  return operation.Finish(g_fs_control_file(file, event, apc, context, status,
                                            code, input, input_size, output,
                                            output_size));
}

NTSTATUS NTAPI OnNotifyDirectory(HANDLE file,
                                 HANDLE event,
                                 ApcRoutine apc,
                                 void* context,
                                 IO_STATUS_BLOCK* status,
                                 void* buffer,
                                 ULONG size,
                                 ULONG filter,
                                 BOOLEAN tree) {
  ScopedOperation operation(status);
  operation.AddBuffer(buffer, size);
  operation.Start();
  return operation.Finish(g_notify_directory(file, event, apc, context, status,
                                             buffer, size, filter, tree));
}

NTSTATUS NTAPI OnNotifyDirectoryEx(HANDLE file,
                                   HANDLE event,
                                   ApcRoutine apc,
                                   void* context,
                                   IO_STATUS_BLOCK* status,
                                   void* buffer,
                                   ULONG size,
                                   ULONG filter,
                                   BOOLEAN tree,
                                   int kind) {
  ScopedOperation operation(status);
  operation.AddBuffer(buffer, size);
  operation.Start();
  return operation.Finish(g_notify_directory_ex(
      file, event, apc, context, status, buffer, size, filter, tree, kind));
}

NTSTATUS NTAPI OnNotifyKey(HANDLE key,
                           HANDLE event,
                           ApcRoutine apc,
                           void* context,
                           IO_STATUS_BLOCK* status,
                           ULONG filter,
                           BOOLEAN tree,
                           void* buffer,
                           ULONG size,
                           BOOLEAN asynchronous) {
  ScopedOperation operation(status);
  operation.AddBuffer(buffer, size);
  operation.Start();
  return operation.Finish(g_notify_key(key, event, apc, context, status, filter,
                                       tree, buffer, size, asynchronous));
}

NTSTATUS NTAPI OnNotifyKeys(HANDLE key,
                            ULONG count,
                            void* others,
                            HANDLE event,
                            ApcRoutine apc,
                            void* context,
                            IO_STATUS_BLOCK* status,
                            ULONG filter,
                            BOOLEAN tree,
                            void* buffer,
                            ULONG size,
                            BOOLEAN asynchronous) {
  ScopedOperation operation(status);
  if (others)
    operation.AddUnknown(others);
  operation.AddBuffer(buffer, size);
  operation.Start();
  return operation.Finish(g_notify_keys(key, count, others, event, apc, context,
                                        status, filter, tree, buffer, size,
                                        asynchronous));
}

NTSTATUS NTAPI OnLockFile(HANDLE file,
                          HANDLE event,
                          ApcRoutine apc,
                          void* context,
                          IO_STATUS_BLOCK* status,
                          LARGE_INTEGER* offset,
                          LARGE_INTEGER* size,
                          ULONG key,
                          BOOLEAN fail,
                          BOOLEAN exclusive) {
  ScopedOperation operation(status);
  CheckArgument(offset, sizeof(*offset));
  CheckArgument(size, sizeof(*size));
  operation.Start();
  return operation.Finish(g_lock_file(file, event, apc, context, status, offset,
                                      size, key, fail, exclusive));
}

NTSTATUS NTAPI OnQueryDirectory(HANDLE file,
                                HANDLE event,
                                ApcRoutine apc,
                                void* context,
                                IO_STATUS_BLOCK* status,
                                void* buffer,
                                ULONG size,
                                int kind,
                                BOOLEAN single,
                                void* name,
                                BOOLEAN restart) {
  ScopedOperation operation(status);
  if (name)
    operation.AddUnknown(name);
  operation.AddBuffer(buffer, size);
  operation.Start();
  return operation.Finish(g_query_directory(file, event, apc, context, status,
                                            buffer, size, kind, single, name,
                                            restart));
}

NTSTATUS NTAPI OnQueryDirectoryEx(HANDLE file,
                                  HANDLE event,
                                  ApcRoutine apc,
                                  void* context,
                                  IO_STATUS_BLOCK* status,
                                  void* buffer,
                                  ULONG size,
                                  int kind,
                                  ULONG flags,
                                  void* name) {
  ScopedOperation operation(status);
  if (name)
    operation.AddUnknown(name);
  operation.AddBuffer(buffer, size);
  operation.Start();
  return operation.Finish(g_query_directory_ex(
      file, event, apc, context, status, buffer, size, kind, flags, name));
}

// ExitProcess() starts by ending all other threads. If one of them has
// suspended this one, nobody would resume it any more.
NTSTATUS NTAPI OnTerminateProcess(HANDLE process, NTSTATUS exit_code) {
  if (process != nullptr)
    return g_terminate_process(process, exit_code);
  ScopedLock lock;
  return g_terminate_process(process, exit_code);
}

struct Hook {
  const char* name;
  const void* replacement;
  void* original;  // One of the variables above.
};

const Hook kHooks[] = {
    {"NtReadFile", reinterpret_cast<const void*>(&OnReadFile), &g_read_file},
    {"NtWriteFile", reinterpret_cast<const void*>(&OnWriteFile), &g_write_file},
    {"NtReadFileScatter", reinterpret_cast<const void*>(&OnReadFileScatter),
     &g_read_file_scatter},
    {"NtWriteFileGather", reinterpret_cast<const void*>(&OnWriteFileGather),
     &g_write_file_gather},
    {"NtDeviceIoControlFile",
     reinterpret_cast<const void*>(&OnDeviceIoControlFile),
     &g_device_io_control_file},
    {"NtFsControlFile", reinterpret_cast<const void*>(&OnFsControlFile),
     &g_fs_control_file},
    {"NtNotifyChangeDirectoryFile",
     reinterpret_cast<const void*>(&OnNotifyDirectory), &g_notify_directory},
    {"NtNotifyChangeDirectoryFileEx",
     reinterpret_cast<const void*>(&OnNotifyDirectoryEx),
     &g_notify_directory_ex},
    {"NtNotifyChangeKey", reinterpret_cast<const void*>(&OnNotifyKey),
     &g_notify_key},
    {"NtNotifyChangeMultipleKeys", reinterpret_cast<const void*>(&OnNotifyKeys),
     &g_notify_keys},
    {"NtLockFile", reinterpret_cast<const void*>(&OnLockFile), &g_lock_file},
    {"NtQueryDirectoryFile", reinterpret_cast<const void*>(&OnQueryDirectory),
     &g_query_directory},
    {"NtQueryDirectoryFileEx",
     reinterpret_cast<const void*>(&OnQueryDirectoryEx), &g_query_directory_ex},
    {"NtTerminateProcess", reinterpret_cast<const void*>(&OnTerminateProcess),
     &g_terminate_process},
};

uint8_t* g_hooked_stubs[std::size(kHooks)];

bool IsHooked(const uint8_t* stub) {
  return std::find(std::begin(g_hooked_stubs), std::end(g_hooked_stubs),
                   stub) != std::end(g_hooked_stubs);
}

bool FindHookedStubs(HMODULE ntdll) {
  for (size_t i = 0; i < std::size(kHooks); ++i) {
    uint8_t* const stub =
        reinterpret_cast<uint8_t*>(GetProcAddress(ntdll, kHooks[i].name));
    if (!stub || !IsStub(stub))
      return false;
    g_hooked_stubs[i] = stub;
  }
  return true;
}

// While the process starts, there may already be threads that load DLLs.
bool IsAnyThreadInHookedStub(size_t thread_count) {
  for (size_t i = 0; i < thread_count; ++i) {
    g_context.ContextFlags = CONTEXT_CONTROL;
    if (g_nt.get_context_thread(g_threads[i], &g_context) < 0)
      return true;
    for (const uint8_t* stub : g_hooked_stubs) {
      const uintptr_t start = reinterpret_cast<uintptr_t>(stub);
      if (g_context.Rip > start && g_context.Rip < start + kStubSyscall)
        return true;
    }
  }
  return false;
}

bool InstallHooks() {
  for (size_t i = 0; i < std::size(kHooks); ++i) {
    uint8_t* const stub = g_hooked_stubs[i];
    // What the first instructions of the stub did, then the rest of it. So a
    // thread that waits there is still found in the stub.
    MakeOriginal(stub, static_cast<void**>(kHooks[i].original));
    uint8_t* const jump = g_code + g_code_used;
    EmitJump(kHooks[i].replacement);
    if (!MakeWritable(stub, stub + kStubSize, true))
      return false;
    WriteJump(stub, jump);
    if (!MakeWritable(stub, stub + kStubSize, false))
      return false;
    if (g_waiting_count < std::size(g_waiting)) {
      g_waiting[g_waiting_count++] =
          reinterpret_cast<uintptr_t>(stub + kStubReturn);
    }
  }
  return true;
}

// ----------------------------------------------------------------- Restoring

void AddEvent(uint32_t kind,
              uint64_t address,
              const void* instruction,
              const void* const* stack,
              bool all) {
  Event& event = g_events[g_event_count++ % kMaxEvents];
  g_statistics.events++;
  event.time_ms = GetTickCount64();
  event.kind = kind;
  event.thread = GetCurrentThreadId();
  event.address = address;
  event.instruction = reinterpret_cast<uintptr_t>(instruction);
  event.all = all;
  memset(event.stack, 0, sizeof(event.stack));
  if (stack && g_has_stacks) {
    const auto* tib = reinterpret_cast<const NT_TIB*>(NtCurrentTeb());
    static uintptr_t begin, end;
    if (!begin) {
      begin = reinterpret_cast<uintptr_t>(GetModuleHandleW(nullptr));
      const auto* dos = reinterpret_cast<const IMAGE_DOS_HEADER*>(begin);
      end = begin +
            reinterpret_cast<const IMAGE_NT_HEADERS64*>(begin + dos->e_lfanew)
                ->OptionalHeader.SizeOfImage;
    }
    size_t count = 0;
    for (size_t i = 0; count < std::size(event.stack) && i < 600; ++i) {
      if (reinterpret_cast<uintptr_t>(stack + i + 1) >=
          reinterpret_cast<uintptr_t>(tib->StackBase)) {
        break;
      }
      const uintptr_t value = reinterpret_cast<uintptr_t>(stack[i]);
      if (value > begin + 0x1000 && value < end) {
        // After a call: E8 rel32, or FF /2 with 2 to 6 bytes.
        const auto* code = reinterpret_cast<const uint8_t*>(value);
        MEMORY_BASIC_INFORMATION info;
        if (!Query(value, &info) || !(info.Protect & 0xF0))
          continue;
        if (code[-5] == 0xE8 || code[-2] == 0xFF || code[-3] == 0xFF ||
            code[-6] == 0xFF) {
          event.stack[count++] = value;
        }
      }
    }
  }
}

uint64_t Microseconds() {
  LARGE_INTEGER frequency, now;
  QueryPerformanceFrequency(&frequency);
  QueryPerformanceCounter(&now);
  return now.QuadPart * 1000000 / frequency.QuadPart;
}

// Calls `callback(address, size)` for each run of adjacent pages.
template <typename Callback>
bool ForEachRun(const Unit& unit, Callback callback) {
  for (size_t i = 0; i < unit.count;) {
    size_t end = i + 1;
    while (end < unit.count && unit.delta[end] == unit.delta[end - 1] + 1)
      ++end;
    if (!callback(PageOf(unit, i), (end - i) * kPageSize))
      return false;
    i = end;
  }
  return true;
}

// With the lock.
bool CommitRestoreBuffer() {
  if (!g_has_restore_buffer) {
    g_has_restore_buffer = Commit(reinterpret_cast<uintptr_t>(g_restore_buffer),
                                  g_restore_context_size + kUnitSize);
  }
  return g_has_restore_buffer;
}

void ReleaseRestoreBuffer() {
  ScopedLock lock;
  if (g_has_restore_buffer &&
      Decommit(reinterpret_cast<uintptr_t>(g_restore_buffer),
               g_restore_context_size + kUnitSize)) {
    g_has_restore_buffer = false;
  }
}

// While all other threads are suspended. Can be repeated if it fails.
bool RestoreUnit(Unit& unit) {
  if (unit.size > 0 && !CommitRestoreBuffer())
    return false;
  // All or nothing: the other threads go on if this fails, and to them a page
  // without its contents would be one full of zeros.
  if (!ForEachRun(unit, Commit)) {
    if (!ForEachRun(unit, Decommit))
      Crash();
    return false;
  }
  if (unit.size > 0) {
    uint8_t* const buffer = g_restore_buffer + g_restore_context_size;
    const size_t size = (unit.count - __popcnt16(unit.zero)) * kPageSize;
    ZSTD_DCtx* const context =
        ZSTD_initStaticDCtx(g_restore_buffer, g_restore_context_size);
    // In one go if possible.
    const bool direct =
        unit.zero == 0 && unit.delta[unit.count - 1] == unit.count - 1;
    uint8_t* const target =
        direct ? reinterpret_cast<uint8_t*>(unit.first) : buffer;
    if (ZSTD_decompressDCtx(context, target, size, g_arena + unit.offset,
                            unit.size) != size) {
      Crash();
    }
    const uint8_t* source = buffer;
    for (size_t i = 0; !direct && i < unit.count; ++i) {
      if (unit.zero & (1 << i))
        continue;
      memcpy(reinterpret_cast<void*>(PageOf(unit, i)), source, kPageSize);
      source += kPageSize;
    }
  }
  unit.state = State::kRestored;
  if (g_packed_units.fetch_sub(1, std::memory_order_relaxed) == 1) {
    *g_gate_flag = 0;
    if (g_arena_committed > 0)
      Decommit(reinterpret_cast<uintptr_t>(g_arena), g_arena_committed);
    g_arena_committed = 0;
    g_arena_used = 0;
  }
  return true;
}

bool RestoreUnits() {
  const uint64_t start = Microseconds();
  for (size_t i = 0; i < g_unit_count; ++i) {
    if (g_units[i].state == State::kPacked && !RestoreUnit(g_units[i]))
      return false;
  }
  g_statistics.full_restores++;
  g_statistics.restore_us = static_cast<uint32_t>(Microseconds() - start);
  return true;
}

[[noreturn]] void OutOfMemory() {
  constexpr DWORD kOutOfMemory = 0xE0000008;  // As in base/process/memory.h.
  RaiseException(kOutOfMemory, EXCEPTION_NONCONTINUABLE, 0, nullptr);
  Crash();
}

void RestoreEverything(uint32_t kind,
                       uint64_t address,
                       const void* instruction,
                       const void* const* stack) {
  ScopedRestoring restoring;
  for (int attempt = 0; attempt < kMaxAttempts; ++attempt) {
    if (attempt > 0)
      Sleep(kRetryDelayMs);
    ScopedLock lock;
    if (g_packed_units.load(std::memory_order_relaxed) == 0)
      return;
    if (attempt == 0)
      AddEvent(kind, address, instruction, stack, true);
    g_restored_by_call = kind == Event::kSystemCall;
    ScopedSuspendThreads suspended;
    if (suspended.is_complete() && RestoreUnits())
      return;
  }
  OutOfMemory();
}

void RestoreForIo(const void* address) {
  RestoreEverything(Event::kIo, reinterpret_cast<uintptr_t>(address),
                    _ReturnAddress(),
                    reinterpret_cast<void**>(_AddressOfReturnAddress()));
}

// An access to `address` failed. Returns whether to try again.
bool RestoreForAccess(uintptr_t address,
                      uint32_t kind,
                      uint64_t event_address,
                      const void* instruction,
                      const void* const* stack) {
  ScopedRestoring restoring;
  for (int attempt = 0; attempt < kMaxAttempts; ++attempt) {
    if (attempt > 0)
      Sleep(kRetryDelayMs);
    ScopedLock lock;
    Unit* const unit = Find(address, 1, false);
    if (!unit || unit->state != State::kPacked) {
      // Another thread may have restored it since this one ran into it.
      MEMORY_BASIC_INFORMATION info;
      return Query(address, &info) && IsUsable(info);
    }
    if (attempt == 0) {
      const uint64_t now = GetTickCount64();
      if (now - g_burst_start > kBurstMs) {
        g_burst_start = now;
        g_burst_count = 0;
      }
      ++g_burst_count;
    }
    const bool all = g_burst_count > kMaxSingleRestores;
    if (attempt == 0) {
      AddEvent(kind, event_address, instruction, stack, all);
    }
    ScopedSuspendThreads suspended;
    // Threads that go on would see the pages before their contents.
    if (!suspended.is_complete())
      continue;
    if (all) {
      g_restored_by_call = false;
      if (RestoreUnits())
        return true;
    } else if (RestoreUnit(*unit)) {
      g_statistics.single_restores++;
      return true;
    }
  }
  OutOfMemory();
}

LONG CALLBACK OnException(EXCEPTION_POINTERS* exception) {
  const EXCEPTION_RECORD* record = exception->ExceptionRecord;
  // ExceptionInformation[0] is 0 for reads and 1 for writes.
  if (record->ExceptionCode != EXCEPTION_ACCESS_VIOLATION ||
      record->NumberParameters < 2 || record->ExceptionInformation[0] > 1 ||
      !IsInRanges(record->ExceptionInformation[1])) {
    return EXCEPTION_CONTINUE_SEARCH;
  }
  ScopedRestoring restoring;
  // A bug in this file.
  if (ScopedLock::IsHeldHere())
    return EXCEPTION_CONTINUE_SEARCH;
  // The code that is interrupted may be about to call GetLastError().
  const DWORD last_error = GetLastError();
  const ULONG_PTR address = record->ExceptionInformation[1];
  const ::CONTEXT& context = *exception->ContextRecord;
  const bool restored = RestoreForAccess(
      address,
      record->ExceptionInformation[0] == 1 ? Event::kWrite : Event::kRead,
      address, reinterpret_cast<const void*>(context.Rip),
      reinterpret_cast<const void* const*>(context.Rsp));
  SetLastError(last_error);
  return restored ? EXCEPTION_CONTINUE_EXECUTION : EXCEPTION_CONTINUE_SEARCH;
}

// Whether NtTraceEvent() can go ahead. Its own function because of the size of
// its variables.
__declspec(noinline) bool CheckTraceEvent(uint32_t flags,
                                          uint32_t size,
                                          const void* fields) {
  constexpr uint32_t kProviderEvent = 0x300;
  constexpr uint32_t kSystemEvent = 0x400;
  constexpr size_t kHeaderSize = 0x20;
  // Has no pointers to follow.
  if ((flags & 0xFF00) == kSystemEvent)
    return size <= kPageSize - kHeaderSize;
  // Says where the values are.
  struct {
    uint8_t header[0x54];
    uint32_t count;
    uintptr_t values;
    uintptr_t more[3];
  } event;
  static_assert(sizeof(event) == 0x78);
  EVENT_DATA_DESCRIPTOR values[MAX_EVENT_DATA_DESCRIPTORS];
  if ((flags & 0xFF00) != kProviderEvent || size != sizeof(event) ||
      !Read(fields, &event, sizeof(event)) || event.count > std::size(values) ||
      std::any_of(std::begin(event.more), std::end(event.more), IsInRanges)) {
    return false;
  }
  const void* const source = reinterpret_cast<const void*>(event.values);
  const size_t values_size = event.count * sizeof(values[0]);
  return event.count == 0 ||
         (!IsPacked(source, values_size) && Read(source, values, values_size) &&
          std::none_of(values, values + event.count, [](const auto& value) {
            return IsPacked(reinterpret_cast<const void*>(value.Ptr),
                            value.Size);
          }));
}

// Whether system call `number` can go ahead while something is packed. Restores
// what it needs, if that is clear. Nothing gets packed in the meantime, because
// this thread is not waiting.
bool PrepareCall(uint32_t number, void* const* registers, void* const* stack) {
  const uint8_t rule = number >= kWindowNumbers
                           ? g_rules[1][number - kWindowNumbers]
                           : g_rules[0][number];
  if (rule == 0)
    return false;
  const Call& call = kCalls[rule - 1];
  const auto argument = [&](size_t index) {
    // The stack starts with the return address and space for four arguments.
    return index < 4 ? registers[index] : stack[index + 1];
  };
  const auto address_in = [&](size_t index) {
    return reinterpret_cast<uintptr_t>(argument(index));
  };
  const auto number_in = [&](size_t index) {
    return static_cast<uint32_t>(address_in(index));
  };
  const auto restore = [&](const Unit& unit) {
    return RestoreForAccess(PageOf(unit, 0), Event::kSystemCall, number,
                            stack[0], stack);
  };
  const auto restore_range = [&](uintptr_t address, size_t size) {
    while (const Unit* unit = Find(address, size, true)) {
      if (!restore(*unit))
        return false;
    }
    return true;
  };

  if (call.rule == kCheckMemory) {
    void* const* const base = static_cast<void* const*>(argument(1));
    const SIZE_T* const size =
        static_cast<const SIZE_T*>(argument(call.pointers));
    if (!base || !size || !*base)
      return true;
    const uintptr_t begin = reinterpret_cast<uintptr_t>(*base);
    // Without a size, this releases a whole reservation.
    return *size == 0 ? !IsInRanges(begin) : restore_range(begin, *size);
  }
  for (size_t i = 0; i < kMaxArguments; ++i) {
    if ((call.pointers & (1 << i)) && IsPacked(argument(i), kPageSize))
      return false;
    if ((call.empty & (1 << i)) && argument(i) != nullptr)
      return false;
  }
  switch (call.rule) {
    case kCheckPointers:
      return true;
    case kCheckQuery: {
      constexpr uint32_t kBasicInformation = 0;
      constexpr uint32_t kWorkingSet = 4;
      if (number_in(2) == kWorkingSet) {
        // Has the addresses in the buffer, and says which are in memory.
        return !IsPacked(argument(3), address_in(4));
      }
      if (number_in(2) != kBasicInformation)
        return false;
      if (!IsInRanges(address_in(1)))
        return true;
      // Packed pages look like reserved ones. They must neither be in the
      // region that Windows finds, nor end it.
      while (true) {
        MEMORY_BASIC_INFORMATION info;
        if (!Query(address_in(1), &info))
          return false;
        const Unit* const unit =
            Find(reinterpret_cast<uintptr_t>(info.BaseAddress),
                 info.RegionSize + kPageSize, true);
        if (!unit)
          return true;
        if (!restore(*unit))
          return false;
      }
    }
    case kCheckResult: {
      // A small structure, which may point to further results.
      const auto* const words = static_cast<const uintptr_t*>(argument(0));
      const size_t size = number_in(1);
      if (size > kPageSize)
        return false;
      for (size_t i = 0; words && i < size / sizeof(uintptr_t); ++i) {
        if (IsInRanges(words[i]))
          return false;
      }
      return true;
    }
    case kCheckRanges: {
      // An array of addresses and sizes, usually with one element.
      constexpr uint32_t kPagePriority = 1;
      const auto* const range = static_cast<const uintptr_t*>(argument(3));
      return number_in(1) == kPagePriority && number_in(2) == 1 && range &&
             restore_range(range[0], range[1]);
    }
    case kCheckBuffer:
      return !IsPacked(argument(call.buffer),
                       size_t{number_in(call.size)} * call.unit);
    case kCheckString: {
      UNICODE_STRING string;
      return Read(argument(2), &string, sizeof(string)) &&
             !IsPacked(string.Buffer, string.MaximumLength);
    }
    case kCheckTraceControl: {
      constexpr uint32_t kReceiveNotification = 16;
      return number_in(0) == kReceiveNotification &&
             !IsPacked(argument(call.buffer), number_in(call.size));
    }
    case kCheckTraceEvent:
      return CheckTraceEvent(number_in(1), number_in(2), argument(3));
    case kCheckPost:
      // From here on, Windows passes both values on without looking at them.
      return number_in(1) >= WM_USER;
    case kCheckMessage:
    case kCheckConnection: {
      // RPC of Windows, whose threads may wake up in an idle process. It has
      // its own memory, so anything else is somebody who is not known here.
      const size_t first = call.rule == kCheckMessage ? 2 : 6;
      for (size_t i = first; i < 8; ++i) {
        if (IsInRanges(address_in(i)))
          return false;
      }
      // At 6, a message says where it lists memory for the receiver to read.
      const auto* const message = static_cast<const uint16_t*>(argument(first));
      if (message && message[3] != 0)
        return false;
      // The attributes of a message are of up to this size with all of them,
      // and some have pointers.
      uintptr_t attributes[20];
      return !argument(first + 1) ||
             (Read(argument(first + 1), attributes, sizeof(attributes)) &&
              std::none_of(std::begin(attributes), std::end(attributes),
                           IsInRanges));
    }
    case kCheckDescriptor: {
      // Of a security descriptor, all parts are behind each other, or there are
      // four pointers to them.
      SECURITY_DESCRIPTOR descriptor;
      if (IsInRanges(address_in(0)) ||
          !Read(argument(0), &descriptor, sizeof(descriptor))) {
        return false;
      }
      return (descriptor.Control & SE_SELF_RELATIVE) ||
             (!IsInRanges(reinterpret_cast<uintptr_t>(descriptor.Owner)) &&
              !IsInRanges(reinterpret_cast<uintptr_t>(descriptor.Group)) &&
              !IsInRanges(reinterpret_cast<uintptr_t>(descriptor.Sacl)) &&
              !IsInRanges(reinterpret_cast<uintptr_t>(descriptor.Dacl)));
    }
    case kCheckSystemClass: {
      // Basic, processor, performance, file cache, memory usage, physical
      // memory: numbers only.
      constexpr uint32_t kClasses[] = {0, 1, 2, 0x15, 0xB6, 0xFD};
      return number_in(2) <= kPageSize &&
             std::find(std::begin(kClasses), std::end(kClasses),
                       number_in(0)) != std::end(kClasses);
    }
    case kCheckProcessClass: {
      // Basic, quota limits, memory counters, image, cycle time.
      constexpr uint32_t kClasses[] = {0, 1, 3, 0x25, 0x26};
      return number_in(3) <= kPageSize &&
             std::find(std::begin(kClasses), std::end(kClasses),
                       number_in(1)) != std::end(kClasses);
    }
    default:
      return false;
  }
}

const uint8_t* Gate(uint32_t number,
                    void* const* registers,
                    void* const* stack) {
  const uint8_t* const next = StubOf(number) + kStubSyscall;
  // This is what restores something, or V8, or nothing is packed any more.
  const DWORD self = GetCurrentThreadId();
  if (g_suspension_lock.load(std::memory_order_relaxed) == self ||
      g_trusted_thread.load(std::memory_order_relaxed) == self ||
      g_packed_units.load(std::memory_order_relaxed) == 0) {
    return next;
  }
  const DWORD last_error = GetLastError();
  if (!PrepareCall(number, registers, stack))
    RestoreEverything(Event::kSystemCall, number, stack[0], stack);
  SetLastError(last_error);
  return next;
}

// ------------------------------------------------------------------- Packing

bool Pin(uintptr_t address, size_t size) {
  if (!IsInRanges(address))
    return true;
  for (uintptr_t page = address & ~(kPageSize - 1); page < address + size;
       page += kPageSize) {
    if (g_pin_count == std::size(g_pins))
      return false;
    g_pins[g_pin_count++] = page;
  }
  return true;
}

// Finds out what may not be packed now. Requires that all other threads are
// suspended. Returns false if one of them does not wait in the kernel, so that
// it could be about to use a pointer in any way.
bool FindPins(size_t thread_count) {
  g_pin_count = 0;
  // The number tells the reasons apart in the trace.
  const auto refuse = [](uint64_t reason, const void* where = nullptr) {
    AddEvent(Event::kBusy, reason, where, nullptr, false);
    return false;
  };
  if (g_restoring_threads.load() != 0)
    return refuse(1);
  for (size_t i = 0; i < thread_count; ++i) {
    g_context.ContextFlags = CONTEXT_CONTROL | CONTEXT_INTEGER;
    ThreadBasicInformation information;
    if (g_nt.get_context_thread(g_threads[i], &g_context) < 0 ||
        g_nt.query_information_thread(g_threads[i], 0, &information,
                                      sizeof(information), nullptr) < 0 ||
        information.teb == nullptr) {
      return refuse(2);
    }
    if (std::find(g_waiting, g_waiting + g_waiting_count, g_context.Rip) ==
        g_waiting + g_waiting_count) {
      AddEvent(Event::kBusy, GetThreadId(g_threads[i]),
               reinterpret_cast<const void*>(g_context.Rip), nullptr, false);
      return false;
    }
    const auto* tib = static_cast<const NT_TIB*>(information.teb);
    const uintptr_t base = reinterpret_cast<uintptr_t>(tib->StackBase);
    if (g_context.Rsp < reinterpret_cast<uintptr_t>(tib->StackLimit) ||
        g_context.Rsp >= base) {
      return refuse(3);
    }
    // Pointers for results are on the stack if they are the fifth argument or a
    // later one, or else likely to be near, where they came from.
    const uintptr_t registers[] = {g_context.Rbx, g_context.Rbp, g_context.Rsi,
                                   g_context.Rdi, g_context.R12, g_context.R13,
                                   g_context.R14, g_context.R15};
    for (uintptr_t value : registers) {
      if (!Pin(value, 1))
        return refuse(4);
    }
    const auto* words = reinterpret_cast<const uintptr_t*>(g_context.Rsp);
    const size_t word_count = (base - g_context.Rsp) / sizeof(uintptr_t);
    for (size_t k = 0;
         k < std::min(word_count, kPinnedStack / sizeof(uintptr_t)); ++k) {
      if (!Pin(words[k], 64))
        return refuse(4);
    }
    // A window procedure that was called by a system call, which has pointers
    // from further up the stack.
    constexpr size_t kWin32ThreadInfo = 0x78;
    const bool has_windows = *reinterpret_cast<void* const*>(
                                 static_cast<const char*>(information.teb) +
                                 kWin32ThreadInfo) != nullptr;
    for (size_t k = 0; has_windows && k < word_count; ++k) {
      if (words[k] > g_callback_dispatcher &&
          words[k] < g_callback_dispatcher + 0x60) {
        AddEvent(Event::kBusy, GetThreadId(g_threads[i]),
                 reinterpret_cast<const void*>(words[k]), nullptr, false);
        return false;
      }
    }
  }
  // What Windows reads before it calls OnException(). If that were packed, the
  // exception could not be handled.
  const LIST_ENTRY* entry = g_handler_entry;
  for (int i = 0; g_has_process_heaps && i < 64; ++i) {
    // Links and a reference count, which is a block of its own.
    constexpr size_t kSize = 6 * sizeof(void*);
    uintptr_t words[kSize / sizeof(void*)];
    if (!Read(entry, words, kSize) ||
        !Pin(reinterpret_cast<uintptr_t>(entry), kSize)) {
      return refuse(4);
    }
    for (uintptr_t word : words) {
      if (!Pin(word, sizeof(void*)))
        return refuse(4);
    }
    entry = reinterpret_cast<const LIST_ENTRY*>(words[0]);
    if (entry == g_handler_entry)
      break;
  }
  if (g_lost_operations.load(std::memory_order_relaxed) != 0)
    return refuse(5);
  for (Operation& operation : g_operations) {
    IO_STATUS_BLOCK* const status =
        operation.status.load(std::memory_order_relaxed);
    if (!status)
      continue;
    if (!operation.busy.load(std::memory_order_relaxed) && !IsPending(status)) {
      operation.status.store(nullptr, std::memory_order_relaxed);
      continue;
    }
    if (operation.unknown != 0)
      return refuse(uint64_t{operation.unknown} << 8, status);
    if (!Pin(reinterpret_cast<uintptr_t>(status), sizeof(OVERLAPPED)))
      return refuse(4);
    for (size_t i = 0; i < std::size(operation.buffers); ++i) {
      if (operation.buffers[i] &&
          !Pin(reinterpret_cast<uintptr_t>(operation.buffers[i]),
               operation.sizes[i])) {
        return refuse(4);
      }
    }
  }
  std::sort(g_pins, g_pins + g_pin_count);
  g_pin_count = std::unique(g_pins, g_pins + g_pin_count) - g_pins;
  return true;
}

bool IsZero(const uint8_t* page) {
  const auto* words = reinterpret_cast<const uint64_t*>(page);
  for (size_t i = 0; i < kPageSize / sizeof(uint64_t); i += 8) {
    if ((words[i] | words[i + 1] | words[i + 2] | words[i + 3] | words[i + 4] |
         words[i + 5] | words[i + 6] | words[i + 7]) != 0) {
      return false;
    }
  }
  return true;
}

// The sandbox does that to renderers. It cannot be undone.
bool IsWindowSystemDisabled() {
  PROCESS_MITIGATION_SYSTEM_CALL_DISABLE_POLICY policy = {};
  return GetProcessMitigationPolicy(GetCurrentProcess(),
                                    ProcessSystemCallDisablePolicy, &policy,
                                    sizeof(policy)) &&
         policy.DisallowWin32kSystemCalls;
}

// The addresses of pages whose age is being measured, later of those that did
// not come back.
uintptr_t* g_candidates = nullptr;
size_t g_candidate_count = 0;
size_t g_next_candidate = 0;  // What comes before it has been dealt with.
bool g_ages_known = false;
constexpr uintptr_t kPinnedBit = 1;  // In g_candidates.

class ScopedTrust {
 public:
  ScopedTrust() : previous_(g_trusted_thread.exchange(GetCurrentThreadId())) {}
  ~ScopedTrust() { g_trusted_thread = previous_; }
  ScopedTrust(const ScopedTrust&) = delete;
  ScopedTrust& operator=(const ScopedTrust&) = delete;

 private:
  const DWORD previous_;
};

struct WorkArea {
  Unit units[kUnitsPerStep];
  uint8_t pages[kUnitsPerStep][kUnitSize];
  uint8_t copies[kUnitsPerStep][kUnitSize];
};

enum class Step { kDone, kBusy, kFull };

// Suspends the other threads and replaces the pages of `count` units.
Step PackUnits(WorkArea* area, size_t count) {
  ScopedLock lock;
  const uint64_t start = Microseconds();
  ScopedSuspendThreads suspended;
  if (!suspended.can_pack() || !FindPins(suspended.count())) {
    g_statistics.busy++;
    return Step::kBusy;
  }
  if (!g_has_gate && !InstallGate()) {
    g_initialized = false;
    return Step::kFull;
  }
  // Forget units that were restored, and what the arena holds of them. Nobody
  // is in the exception handler now, see g_restoring_threads.
  size_t kept = 0;
  size_t used = 0;
  for (size_t i = 0; i < g_unit_count; ++i) {
    Unit unit = g_units[i];
    if (unit.state != State::kPacked)
      continue;
    if (unit.offset != used) {
      memmove(g_arena + used, g_arena + unit.offset, unit.size);
      unit.offset = static_cast<uint32_t>(used);
    }
    used += (unit.size + 7) & ~size_t{7};
    g_units[kept++] = unit;
  }
  g_unit_count = kept;
  g_arena_used = used;

  Step result = Step::kDone;
  for (size_t i = 0; i < count; ++i) {
    Unit& unit = area->units[i];
    bool pinned = false;
    for (size_t k = 0; k < unit.count && !pinned; ++k)
      pinned =
          std::binary_search(g_pins, g_pins + g_pin_count, PageOf(unit, k));
    if (pinned) {
      g_statistics.pinned_pages += unit.count;
      continue;
    }
    const uint8_t* expected = area->pages[i];
    size_t index = 0;
    // A run has to be in one region, and so in one reservation: Windows does
    // not commit across the border of two, even if they touch.
    const bool same = ForEachRun(unit, [&](uintptr_t address, size_t size) {
      MEMORY_BASIC_INFORMATION info;
      if (!Query(address, &info) || !IsUsable(info) ||
          address + size >
              reinterpret_cast<uintptr_t>(info.BaseAddress) + info.RegionSize) {
        return false;
      }
      for (; size > 0; size -= kPageSize, address += kPageSize, ++index) {
        const auto* page = reinterpret_cast<const uint8_t*>(address);
        if (unit.zero & (1 << index)) {
          if (!IsZero(page))
            return false;
        } else {
          if (memcmp(page, expected, kPageSize) != 0)
            return false;
          expected += kPageSize;
        }
      }
      return true;
    });
    if (!same) {
      g_statistics.changed_pages += unit.count;
      continue;
    }
    const size_t offset = g_arena_used;
    const size_t needed = offset + ((unit.size + 7) & ~7u);
    if (needed > kArenaSize || g_unit_count == kMaxUnits) {
      result = Step::kFull;
      break;
    }
    if (needed > g_arena_committed) {
      const size_t step =
          (needed - g_arena_committed + kArenaStep - 1) & ~(kArenaStep - 1);
      if (!Commit(reinterpret_cast<uintptr_t>(g_arena) + g_arena_committed,
                  step)) {
        result = Step::kFull;
        break;
      }
      g_arena_committed += step;
    }
    memcpy(g_arena + offset, area->copies[i], unit.size);
    g_arena_used = needed;
    unit.offset = static_cast<uint32_t>(offset);
    unit.state = State::kPacked;
    g_units[g_unit_count++] = unit;
    g_packed_units.fetch_add(1, std::memory_order_relaxed);
    *g_gate_flag = 1;
    if (!ForEachRun(unit, Decommit) &&
        !RestoreUnit(g_units[g_unit_count - 1])) {
      Crash();
    }
  }
  // Not needed until there is more.
  const size_t needed = (g_arena_used + kPageSize - 1) & ~(kPageSize - 1);
  if (needed < g_arena_committed) {
    Decommit(reinterpret_cast<uintptr_t>(g_arena) + needed,
             g_arena_committed - needed);
    g_arena_committed = needed;
  }
  g_statistics.suspended_us = std::max(
      g_statistics.suspended_us, static_cast<uint32_t>(Microseconds() - start));
  return result;
}

// The heaps of Windows, which its DLLs use. They grow by further reservations.
void AddProcessHeaps() {
  constexpr uint32_t kSegmentSignature = 0xFFEEFFEE;
  constexpr size_t kSignatureOffset = 0x10;
  MEMORY_BASIC_INFORMATION info;
  for (uintptr_t address = 0x10000; Query(address, &info);) {
    const uintptr_t base = reinterpret_cast<uintptr_t>(info.BaseAddress);
    address = base + info.RegionSize;
    if (address <= base)
      break;
    uint32_t signature;
    if (!IsUsable(info) || info.BaseAddress != info.AllocationBase ||
        !Read(reinterpret_cast<const void*>(base + kSignatureOffset),
              &signature, sizeof(signature)) ||
        signature != kSegmentSignature || IsInRanges(base)) {
      continue;
    }
    uintptr_t end = address;
    MEMORY_BASIC_INFORMATION next;
    while (Query(end, &next) && next.AllocationBase == info.AllocationBase)
      end += next.RegionSize;
    AddRange(base, end - base);
  }
}

template <typename Callback>
void ForEachUsablePage(Callback callback) {
  static PSAPI_WORKING_SET_EX_INFORMATION info[512];
  const size_t count = g_range_count.load(std::memory_order_acquire);
  for (size_t i = 0; i < count; ++i) {
    for (uintptr_t address = g_ranges[i].begin; address < g_ranges[i].end;) {
      MEMORY_BASIC_INFORMATION region;
      if (!Query(address, &region))
        break;
      const uintptr_t end = std::min(
          g_ranges[i].end,
          reinterpret_cast<uintptr_t>(region.BaseAddress) + region.RegionSize);
      if (!IsUsable(region)) {
        address = end;
        continue;
      }
      while (address < end) {
        const size_t pages =
            std::min(std::size(info), (end - address) / kPageSize);
        for (size_t k = 0; k < pages; ++k)
          info[k].VirtualAddress =
              reinterpret_cast<void*>(address + k * kPageSize);
        if (!QueryResident(info, pages))
          return;
        // Somebody locked pages for a reason, so leave them alone.
        for (size_t k = 0; k < pages; ++k)
          callback(address + k * kPageSize,
                   info[k].VirtualAttributes.Valid &&
                       !info[k].VirtualAttributes.Locked);
        address += pages * kPageSize;
      }
    }
  }
}

// The pages that came back since they were packed, and are still in use as
// memory.
void AddRestoredPages() {
  ScopedLock lock;
  for (size_t i = 0; i < g_unit_count; ++i) {
    const Unit& unit = g_units[i];
    if (unit.state != State::kRestored)
      continue;
    PSAPI_WORKING_SET_EX_INFORMATION info[kPagesPerUnit];
    for (size_t k = 0; k < unit.count; ++k)
      info[k].VirtualAddress = reinterpret_cast<void*>(PageOf(unit, k));
    if (!QueryResident(info, unit.count))
      return;
    for (size_t k = 0; k < unit.count; ++k) {
      MEMORY_BASIC_INFORMATION region;
      if (info[k].VirtualAttributes.Valid &&
          !info[k].VirtualAttributes.Locked &&
          g_candidate_count < kMaxCandidates &&
          Query(PageOf(unit, k), &region) && IsUsable(region)) {
        g_candidates[g_candidate_count++] = PageOf(unit, k);
      }
    }
  }
}

bool DropHotCandidates() {
  PSAPI_WORKING_SET_EX_INFORMATION info[64];
  size_t cold = 0;
  for (size_t i = 0; i < g_candidate_count; i += std::size(info)) {
    const size_t count = std::min(std::size(info), g_candidate_count - i);
    for (size_t k = 0; k < count; ++k)
      info[k].VirtualAddress = reinterpret_cast<void*>(g_candidates[i + k]);
    if (!QueryResident(info, count))
      return false;
    for (size_t k = 0; k < count; ++k) {
      if (info[k].VirtualAttributes.Valid) {
        g_statistics.hot_pages++;
      } else {
        g_candidates[cold++] = g_candidates[i + k];
      }
    }
  }
  g_candidate_count = cold;
  return true;
}

// Restoring takes as long as with a lower one, and compressing 100 units about
// 60 ms instead of 9, on a background thread and without anything suspended.
constexpr int kCompressionLevel = 9;

// For at most one unit. ZSTD_estimateCCtxSize() is for any size.
size_t GetCompressionContextSize() {
  size_t size = 0;
  for (size_t source_size = kPageSize; source_size <= kUnitSize;
       source_size *= 2) {
    size = std::max(size, ZSTD_estimateCCtxSize_usingCParams(ZSTD_getCParams(
                              kCompressionLevel, source_size, 0)));
  }
  return (size + 63) & ~size_t{63};
}

// Copies and compresses the next pages, starting with *next. Returns false if
// they are not worth it.
bool PrepareUnit(WorkArea* area,
                 size_t index,
                 size_t* next,
                 void* context_memory,
                 size_t context_size) {
  Unit& unit = area->units[index];
  memset(&unit, 0, sizeof(unit));
  size_t filled = 0;
  while (unit.count < kPagesPerUnit && *next < g_candidate_count) {
    const uintptr_t page = g_candidates[*next];
    if (page & kPinnedBit) {
      ++*next;
      continue;
    }
    if (unit.count > 0 && (page - unit.first) / kPageSize > 0xFFFF)
      break;
    ++*next;
    uint8_t* const target = area->pages[index] + filled;
    if (!Read(reinterpret_cast<void*>(page), target, kPageSize))
      continue;  // Has been given back in the meantime.
    if (unit.count == 0)
      unit.first = page;
    unit.delta[unit.count] =
        static_cast<uint16_t>((page - unit.first) / kPageSize);
    if (IsZero(target)) {
      unit.zero |= 1 << unit.count;
    } else {
      filled += kPageSize;
    }
    ++unit.count;
  }
  if (filled > 0) {
    ZSTD_CCtx* const context =
        ZSTD_initStaticCCtx(context_memory, context_size);
    const size_t size = ZSTD_compressCCtx(
        context, area->copies[index], kUnitSize, area->pages[index], filled,
        kCompressionLevel);
    if (ZSTD_isError(size) || size > unit.count * kPageSize / 4 * 3) {
      g_statistics.dense_pages += unit.count;
      return false;
    }
    unit.size = static_cast<uint32_t>(size);
  }
  return unit.count > 0;
}

}  // namespace

void SetThreadList(ThreadList threads) {
  g_thread_list = threads;
}

void UseInSandbox(void* const* copies, size_t count) {
  g_is_for_sandbox = true;
  for (size_t i = 0; i < count; ++i) {
    if (!copies[i])
      continue;
    auto* const copy = static_cast<uint8_t*>(copies[i]);
    if (g_copy_count == kMaxCopies || !IsStub(copy)) {
      g_has_unknown_copies = true;
      return;
    }
    g_copy_numbers[g_copy_count] = NumberOf(copy);
    g_copies[g_copy_count++] = copy;
  }
}

bool Initialize() {
  static bool attempted = false;
  if (attempted)
    return g_initialized;
  attempted = true;
  if (*reinterpret_cast<const volatile uint8_t*>(kSystemCallFlag) & 1 ||
      g_has_unknown_copies) {
    return false;
  }
  const HMODULE ntdll = GetModuleHandleW(L"ntdll.dll");
  const auto get = [ntdll](const char* name, auto* function) {
    *function = reinterpret_cast<std::remove_pointer_t<decltype(function)>>(
        reinterpret_cast<void*>(GetProcAddress(ntdll, name)));
    return *function != nullptr;
  };
  if (!get("NtGetNextThread", &g_nt.get_next_thread) ||
      !get("NtSuspendThread", &g_nt.suspend_thread) ||
      !get("NtResumeThread", &g_nt.resume_thread) ||
      !get("NtGetContextThread", &g_nt.get_context_thread) ||
      !get("NtQueryInformationThread", &g_nt.query_information_thread) ||
      !get("NtAllocateVirtualMemory", &g_nt.allocate_virtual_memory) ||
      !get("NtFreeVirtualMemory", &g_nt.free_virtual_memory) ||
      !get("NtProtectVirtualMemory", &g_nt.protect_virtual_memory) ||
      !get("NtReadVirtualMemory", &g_nt.read_virtual_memory) ||
      !get("NtQueryVirtualMemory", &g_nt.query_virtual_memory) ||
      !get("NtUnlockVirtualMemory", &g_nt.unlock_virtual_memory) ||
      !get("NtOpenThreadToken", &g_nt.open_thread_token) ||
      !get("RtlDllShutdownInProgress", &g_nt.dll_shutdown_in_progress)) {
    return false;
  }
  g_callback_dispatcher = reinterpret_cast<uintptr_t>(
      GetProcAddress(ntdll, "KiUserCallbackDispatcher"));
  if (!g_callback_dispatcher || !FindHookedStubs(ntdll))
    return false;
  // Otherwise it might be loaded later, without a gate.
  HMODULE win32u = GetModuleHandleW(L"win32u.dll");
  if (!win32u && !IsWindowSystemDisabled()) {
    win32u = LoadLibraryW(L"win32u.dll");
    if (!win32u)
      return false;
  }
  const std::pair<HMODULE, HMODULE> modules =
      std::minmax(ntdll, win32u ? win32u : ntdll);
  g_code = AllocateNear(reinterpret_cast<uintptr_t>(modules.first),
                        EndOfModule(modules.second));
  if (!g_code)
    return false;
  g_gate_flag = g_code + kCodeSize;
  g_handler_entry = static_cast<const LIST_ENTRY*>(
      AddVectoredExceptionHandler(1, OnException));
  if (!g_handler_entry)
    return false;
  DWORD old;
  if (!VirtualProtect(g_code, kCodeSize, PAGE_EXECUTE_READWRITE, &old))
    return false;
  const auto make_original = [](auto*... functions) {
    (MakeOriginal(reinterpret_cast<const uint8_t*>(*functions), functions),
     ...);
  };
  void* const functions[] = {
      reinterpret_cast<void*>(g_nt.get_next_thread),
      reinterpret_cast<void*>(g_nt.suspend_thread),
      reinterpret_cast<void*>(g_nt.resume_thread),
      reinterpret_cast<void*>(g_nt.get_context_thread),
      reinterpret_cast<void*>(g_nt.query_information_thread),
      reinterpret_cast<void*>(g_nt.allocate_virtual_memory),
      reinterpret_cast<void*>(g_nt.free_virtual_memory),
      reinterpret_cast<void*>(g_nt.read_virtual_memory),
      reinterpret_cast<void*>(g_nt.query_virtual_memory),
      reinterpret_cast<void*>(g_nt.unlock_virtual_memory),
      reinterpret_cast<void*>(g_nt.protect_virtual_memory)};
  for (void* function : functions) {
    if (!IsStub(static_cast<const uint8_t*>(function)))
      return false;
  }
  make_original(&g_nt.get_next_thread, &g_nt.suspend_thread,
                &g_nt.resume_thread, &g_nt.get_context_thread,
                &g_nt.query_information_thread, &g_nt.allocate_virtual_memory,
                &g_nt.free_virtual_memory, &g_nt.read_virtual_memory,
                &g_nt.query_virtual_memory, &g_nt.unlock_virtual_memory,
                &g_nt.protect_virtual_memory);
  for (int attempt = 0; attempt < 100 && !g_initialized; ++attempt) {
    if (attempt > 0)
      Sleep(1);
    ScopedLock lock;
    ScopedSuspendThreads suspended;
    if (!suspended.is_complete())
      break;
    if (IsAnyThreadInHookedStub(suspended.count()))
      continue;
    if (!InstallHooks())
      Crash();
    g_initialized = true;
    g_is_sandboxed = g_is_for_sandbox;
  }
  VirtualProtect(g_code, kCodeSize, PAGE_EXECUTE_READ, &old);
  return g_initialized;
}

void AddRange(uintptr_t begin, size_t size) {
  const size_t count = g_range_count.load(std::memory_order_relaxed);
  if (begin == 0 || size == 0 || count == kMaxRanges)
    return;
  g_ranges[count] = {begin, begin + size};
  g_range_count.store(count + 1, std::memory_order_release);
}

void IncludeProcessHeaps() {
  g_has_process_heaps = true;
}

std::atomic<uint32_t>* GetSuspensionLock() {
  return &g_suspension_lock;
}

bool HasPackedPages(uintptr_t address, size_t size) {
  if (size == SIZE_MAX)
    return g_packed_units.load(std::memory_order_relaxed) != 0;
  return IsPacked(reinterpret_cast<const void*>(address), size);
}

void TraceStacks() {
  g_has_stacks = true;
}

void RestoreAll() {
  if (g_packed_units.load(std::memory_order_relaxed) == 0)
    return;
  RestoreEverything(Event::kRequest, 0, _ReturnAddress(), nullptr);
}

Statistics GetStatistics() {
  ScopedLock lock;
  Statistics result = g_statistics;
  result.packed_pages = 0;
  result.compressed_bytes = 0;
  for (size_t i = 0; i < g_unit_count; ++i) {
    if (g_units[i].state != State::kPacked)
      continue;
    result.packed_pages += g_units[i].count;
    result.compressed_bytes += g_units[i].size;
  }
  return result;
}

size_t GetEvents(Event* events, size_t count) {
  ScopedLock lock;
  const size_t available = std::min(g_event_count, kMaxEvents);
  count = std::min(count, available);
  for (size_t i = 0; i < count; ++i)
    events[i] = g_events[(g_event_count - count + i) % kMaxEvents];
  return count;
}

// Takes all pages out of the working set. Whoever uses one of them, including
// the kernel, gets it back without a trip to the disk. This only measures the
// age of pages: those that are not packed afterwards are all put back.
Result Mark(Scope scope) {
  ScopedTrust trust;
  if (!g_initialized)
    return Result::kNothing;
  if (!g_modules[0].first) {
    const HMODULE win32u = GetModuleHandleW(L"win32u.dll");
    if (!FindStubs(0, GetModuleHandleW(L"ntdll.dll")) ||
        (win32u ? !FindStubs(1, win32u) : !IsWindowSystemDisabled())) {
      g_initialized = false;
      return Result::kNothing;
    }
  }
  if (!g_arena) {
    g_arena = static_cast<uint8_t*>(
        VirtualAlloc(nullptr, kArenaSize, MEM_RESERVE, PAGE_READWRITE));
    g_restore_context_size = (ZSTD_estimateDCtxSize() + 63) & ~size_t{63};
    g_restore_buffer = static_cast<uint8_t*>(
        VirtualAlloc(nullptr, g_restore_context_size + kUnitSize, MEM_RESERVE,
                     PAGE_READWRITE));
    if (!g_arena || !g_restore_buffer) {
      g_initialized = false;
      return Result::kNothing;
    }
  }
  if (!g_candidates) {
    g_candidates = static_cast<uintptr_t*>(
        VirtualAlloc(nullptr, kMaxCandidates * sizeof(uintptr_t),
                     MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE));
    if (!g_candidates)
      return Result::kNothing;
  }
  if (g_has_process_heaps)
    AddProcessHeaps();
  g_candidate_count = 0;
  g_next_candidate = 0;
  g_ages_known = false;
  if (scope == Scope::kRestored) {
    AddRestoredPages();
  } else {
    ForEachUsablePage([](uintptr_t page, bool is_resident) {
      if (is_resident && g_candidate_count < kMaxCandidates)
        g_candidates[g_candidate_count++] = page;
    });
  }
  std::sort(g_candidates, g_candidates + g_candidate_count);
  for (size_t i = 0; i < g_candidate_count;) {
    size_t end = i + 1;
    while (end < g_candidate_count &&
           g_candidates[end] == g_candidates[end - 1] + kPageSize) {
      ++end;
    }
    void* base = reinterpret_cast<void*>(g_candidates[i]);
    SIZE_T size = (end - i) * kPageSize;
    constexpr ULONG kMapProcess = 1;
    // Fails because the pages are not locked, but does this nevertheless.
    g_nt.unlock_virtual_memory(Self(), &base, &size, kMapProcess);
    i = end;
  }
  return g_candidate_count > 0 ? Result::kDone : Result::kNothing;
}

// Ends a round. Pages that were not packed are only out of the working set
// because of Mark().
void Finish() {
  ScopedTrust trust;
  for (size_t i = 0; i < g_candidate_count; ++i) {
    const void* const page =
        reinterpret_cast<void*>(g_candidates[i] & ~kPinnedBit);
    char byte;
    Read(page, &byte, 1);  // Fails for those that are packed.
  }
  g_candidate_count = 0;
  g_next_candidate = 0;
  g_ages_known = false;
  if (g_candidates)
    VirtualFree(g_candidates, 0, MEM_RELEASE);
  g_candidates = nullptr;
  ReleaseRestoreBuffer();
}

Result Pack() {
  ScopedTrust trust;
  if (!g_initialized || g_candidate_count == 0)
    return Result::kNothing;
  if (!g_ages_known) {
    g_statistics.hot_pages = 0;
    g_statistics.pinned_pages = 0;
    g_statistics.changed_pages = 0;
    g_statistics.dense_pages = 0;
    g_statistics.suspended_us = 0;
    if (!DropHotCandidates())
      return Result::kNothing;
    g_ages_known = true;
  }
  {
    // Leaves out what is known to be in use, so that it does not spoil units.
    ScopedLock lock;
    ScopedSuspendThreads suspended;
    if (!suspended.is_complete()) {
      g_initialized = false;
      return Result::kNothing;
    }
    if (!suspended.can_pack() || !FindPins(suspended.count())) {
      g_statistics.busy++;
      return Result::kBusy;
    }
    for (size_t i = g_next_candidate; i < g_candidate_count; ++i) {
      if (std::binary_search(g_pins, g_pins + g_pin_count,
                             g_candidates[i] & ~kPinnedBit)) {
        g_candidates[i] |= kPinnedBit;
        g_statistics.pinned_pages++;
      }
    }
  }

  const size_t context_size = GetCompressionContextSize();
  auto* const memory = static_cast<uint8_t*>(
      VirtualAlloc(nullptr, context_size + sizeof(WorkArea),
                   MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE));
  if (!memory)
    return Result::kNothing;
  auto* const area = reinterpret_cast<WorkArea*>(memory + context_size);
  Step step = Step::kDone;
  while (g_next_candidate < g_candidate_count && step == Step::kDone) {
    size_t next = g_next_candidate;
    size_t count = 0;
    while (count < kUnitsPerStep && next < g_candidate_count) {
      if (PrepareUnit(area, count, &next, memory, context_size))
        ++count;
    }
    if (count > 0)
      step = PackUnits(area, count);
    if (step != Step::kBusy)
      g_next_candidate = next;
  }
  VirtualFree(memory, 0, MEM_RELEASE);
  if (step == Step::kBusy)
    return Result::kBusy;
  g_statistics.rounds++;
  return Result::kDone;
}

// -------------------------------------------------------------------- Policy

namespace {

constexpr uint32_t kTickMs = 10000;
constexpr uint32_t kAgeMs = 30000;
constexpr uint32_t kRetryMs = 3000;
// The thread that woke this one, or one with a short task, may still be
// running.
constexpr DWORD kShortRetryMs = 20;
constexpr int kMaxShortRetries = 10;
constexpr uint32_t kFollowUpMs = 20000;
constexpr uint32_t kPackedTickMs = 60000;
constexpr uint64_t kLongTimeMs = 5 * 60 * 1000;
constexpr int kMaxBackoff = 16;
// A process may start over at once after a system call that restored
// everything: so many times in a row, and then once for each of these periods.
constexpr uint64_t kPeriodMs = 60 * 1000;
constexpr uint64_t kMaxStartsInARow = 5;
// What was packed was cold then. This is only to see if it is used again.
constexpr uint32_t kShortAgeMs = 10000;
constexpr int kMaxRetries = 10;
// Pages that were used once since they were packed. If fewer come back within a
// minute, the process counts as idle nevertheless.
constexpr size_t kMinRestoredPages = 64;
// A process that has just started or woken up still uses a lot while the age of
// its pages is measured. From so many pages on, it is worth looking again soon.
constexpr uint32_t kManyHotPages = 256;
constexpr int kMaxFollowUps = 2;
// How often to wait another kTickMs for a process that is busy when the age of
// its pages is known.
constexpr int kMaxExtensions = 3;

enum class Phase { kWaiting, kMeasuring, kPacked };
Phase g_phase = Phase::kWaiting;
uint64_t g_last_cycles = 0;
uint64_t g_last_tick = 0;
uint64_t g_not_before = 0;
uint64_t g_packed_since = 0;
uint64_t g_last_round = 0;
uint64_t g_last_full_round = 0;
// Until pages that came back are packed again. Grows if they keep coming back.
uint64_t g_repeat_ms = kPackedTickMs;
bool g_is_repeat = false;
bool g_is_addition = false;  // Something was packed when measuring started.
// Came back while the last rounds measured. Only a full round looks at it
// again.
size_t g_missed_pages = 0;
size_t g_missed_now = 0;
size_t g_restored_at_start = 0;
size_t g_restored_before = 0;  // As of the last round.
size_t g_last_restored = 0;    // As of the last call.
bool g_was_empty = false;      // When the last round started.
bool g_follow_up = false;
int g_follow_ups = 0;
int g_quiet_ticks = 0;
int g_backoff = 1;
int g_retries = 0;
int g_extensions = 0;
uint64_t g_saved_ms = kMaxStartsInARow * kPeriodMs;
uint64_t g_last_start = 0;

bool MayStartAtOnce(uint64_t now) {
  g_saved_ms =
      std::min(g_saved_ms + (now - g_last_start), kMaxStartsInARow * kPeriodMs);
  g_last_start = now;
  if (g_saved_ms < kPeriodMs)
    return false;
  g_saved_ms -= kPeriodMs;
  return true;
}

size_t CountRestoredPages() {
  ScopedLock lock;
  size_t result = 0;
  for (size_t i = 0; i < g_unit_count; ++i) {
    if (g_units[i].state == State::kRestored)
      result += g_units[i].count;
  }
  return result;
}

}  // namespace

// Others add handlers in front of this one later. V8 has one that looks at its
// own malloc memory, so that each access to packed memory restored that first.
void MoveHandlerToFront() {
  void* const handler = AddVectoredExceptionHandler(1, OnException);
  if (!handler)
    return;
  RemoveVectoredExceptionHandler(const_cast<LIST_ENTRY*>(g_handler_entry));
  g_handler_entry = static_cast<const LIST_ENTRY*>(handler);
}

uint32_t Tick() {
  if (!g_initialized)
    return kPackedTickMs;
  ScopedTrust trust;
  const uint64_t now = GetTickCount64();
  const bool is_packed = g_packed_units.load(std::memory_order_relaxed) != 0;
  const uint32_t interval = g_follow_up ? kFollowUpMs : kPackedTickMs;
  if (g_phase == Phase::kPacked && is_packed &&
      now - g_last_tick < interval - kTickMs / 2) {
    return kTickMs;
  }
  ULONG64 cycles = 0;
  QueryProcessCycleTime(GetCurrentProcess(), &cycles);
  // Less than one percent of one processor with about 3 GHz.
  const bool is_quiet =
      cycles - g_last_cycles < (now - g_last_tick) * uint64_t{30000};
  g_last_cycles = cycles;
  g_last_tick = now;
  const auto measure = [is_packed](Scope scope, uint32_t age_ms = kAgeMs) {
    if (!is_packed)
      MoveHandlerToFront();
    g_is_repeat = scope == Scope::kRestored;
    g_is_addition = is_packed;
    g_restored_at_start = CountRestoredPages();
    if (Mark(scope) != Result::kDone)
      return kPackedTickMs;
    g_retries = 0;
    g_extensions = 0;
    g_phase = Phase::kMeasuring;
    return age_ms;
  };
  switch (g_phase) {
    case Phase::kWaiting:
      g_quiet_ticks = is_quiet ? g_quiet_ticks + 1 : 0;
      if (g_quiet_ticks < 3 || now < g_not_before)
        return kTickMs;
      return measure(Scope::kAll);
    case Phase::kMeasuring:
      if (g_is_addition && !is_packed) {
        // Everything came back in the meantime, which was not measured.
        Finish();
        g_phase = Phase::kPacked;
        return kTickMs;
      }
      if (is_quiet || g_retries > 0) {
        if (g_retries == 0) {
          g_was_empty = !is_packed;
          g_missed_now = CountRestoredPages() - g_restored_at_start;
        }
        Result result = Pack();
        for (int i = 0; i < kMaxShortRetries && result == Result::kBusy; ++i) {
          Sleep(kShortRetryMs);
          result = Pack();
        }
        if (result == Result::kBusy && ++g_retries < kMaxRetries)
          return kRetryMs;
        Finish();
        g_phase = Phase::kPacked;
        // Its own work does not make the process busy.
        g_last_tick = g_last_round = GetTickCount64();
        QueryProcessCycleTime(GetCurrentProcess(), &g_last_cycles);
        if (g_is_repeat) {
          g_missed_pages += g_missed_now;
        } else {
          g_missed_pages = g_missed_now;
          g_last_full_round = g_last_round;
        }
        if (g_was_empty) {
          g_packed_since = g_last_round;
          g_follow_ups = 0;
        }
        // Only after everything had come back, and not if that happened soon
        // the last times.
        g_follow_up = !g_is_repeat && g_follow_ups < kMaxFollowUps &&
                      g_backoff <= 2 && g_statistics.hot_pages >= kManyHotPages;
        g_follow_ups += g_follow_up;
        g_restored_before = g_last_restored = CountRestoredPages();
        return kTickMs;
      }
      // A single task of a few seconds is no reason to start over. What it used
      // is not cold now, but the rest still is.
      if (g_extensions < kMaxExtensions) {
        ++g_extensions;
        return kTickMs;
      }
      Finish();
      if (is_packed) {
        g_phase = Phase::kPacked;
        return kTickMs;
      }
      g_quiet_ticks = 0;
      g_phase = Phase::kWaiting;
      return kTickMs;
    case Phase::kPacked: {
      // It takes 160 KB, and is only needed for the moment of a restore.
      ReleaseRestoreBuffer();
      if (is_packed) {
        // Another round adds to what is packed and restores nothing. It does
        // not have to wait until nothing at all is used any more, but there
        // should be few of them.
        const size_t restored = CountRestoredPages();
        const size_t used = restored - g_last_restored;
        g_last_restored = restored;
        if (g_follow_up)
          return is_quiet ? measure(Scope::kAll) : kTickMs;
        const uint64_t age = now - g_last_round;
        const size_t returned = restored - g_restored_before;
        if (!is_quiet || used >= kMinRestoredPages ||
            returned + g_missed_pages < kMinRestoredPages) {
          return kTickMs;
        }
        if (now - g_last_full_round >= kLongTimeMs)
          return measure(Scope::kAll);
        // Until then, only what has come back is looked at.
        if (returned < kMinRestoredPages || age < g_repeat_ms - kTickMs / 2)
          return kTickMs;
        g_repeat_ms = age >= kLongTimeMs - kTickMs
                          ? uint64_t{kPackedTickMs}
                          : std::min(g_repeat_ms * 2, kLongTimeMs);
        return measure(Scope::kRestored);
      }
      // A system call of a process that is idle otherwise is often caused by
      // somebody else, and says nothing about the use of its memory.
      if (is_quiet && g_restored_by_call && MayStartAtOnce(now)) {
        return g_follow_up ? measure(Scope::kAll)
                           : measure(Scope::kRestored, kShortAgeMs);
      }
      // Start over, but later and later if it is of no use.
      g_backoff = now - g_packed_since < kLongTimeMs
                      ? std::min(g_backoff * 2, kMaxBackoff)
                      : std::max(g_backoff / 2, 1);
      g_not_before = now + g_backoff * uint64_t{kTickMs};
      g_quiet_ticks = 0;
      g_phase = Phase::kWaiting;
      return kTickMs;
    }
  }
  return kPackedTickMs;
}

}  // namespace electron::cold_memory
