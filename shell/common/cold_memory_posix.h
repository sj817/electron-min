// Copyright (c) 2026 electron-min Authors.
// Use of this source code is governed by the MIT license that can be
// found in the LICENSE file.

#ifndef ELECTRON_SHELL_COMMON_COLD_MEMORY_POSIX_H_
#define ELECTRON_SHELL_COMMON_COLD_MEMORY_POSIX_H_

#include <stddef.h>
#include <stdint.h>

#include <atomic>

namespace electron::cold_memory {

// Linux POSIX transparent cold memory reclaimer.
// Uses malloc_trim(0) + PartitionAlloc MemoryReclaimer + /proc/self/clear_refs
// (soft-dirty bit tracking via /proc/self/pagemap) + madvise(..., MADV_PAGEOUT)
// on idle private mappings. Never suspends threads or hooks syscalls.
bool Initialize(bool is_browser_process);
void AddRange(uintptr_t begin, size_t size);
void IncludeProcessHeaps();
uint32_t Tick();

using ThreadList = size_t (*)(void** handles, uint32_t* ids, size_t capacity);
void SetThreadList(ThreadList threads);
void UseInSandbox(void* const* copies, size_t count);

void RestoreAll();
bool HasPackedPages(uintptr_t address, size_t size);
std::atomic<uint32_t>* GetSuspensionLock();

struct Statistics {
  uint32_t packed_pages;
  uint32_t compressed_bytes;
  uint32_t hot_pages;
  uint32_t pinned_pages;
  uint32_t changed_pages;
  uint32_t dense_pages;
  uint32_t rounds;
  uint32_t busy;
  uint32_t single_restores;
  uint32_t full_restores;
  uint32_t suspended_us;
  uint32_t restore_us;
  uint32_t events;
};
Statistics GetStatistics();

struct Event {
  enum Kind : uint32_t { kRead, kWrite, kSystemCall, kIo, kRequest, kBusy };
  uint64_t time_ms;
  uint32_t kind;
  uint32_t thread;
  uint64_t address;
  uint64_t instruction;
  uint32_t all;
  uint32_t reserved;
  uint64_t stack[8];
};
size_t GetEvents(Event* events, size_t count);
void TraceStacks();

enum class Result { kDone, kBusy, kNothing };
enum class Scope { kAll, kRestored };
Result Mark(Scope scope = Scope::kAll);
Result Pack();
void Finish();

}  // namespace electron::cold_memory

#endif  // ELECTRON_SHELL_COMMON_COLD_MEMORY_POSIX_H_
