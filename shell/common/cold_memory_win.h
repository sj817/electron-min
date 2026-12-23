// Copyright (c) 2026 Anthropic, PBC.
// Use of this source code is governed by the MIT license that can be
// found in the LICENSE file.

#ifndef ELECTRON_SHELL_COMMON_COLD_MEMORY_WIN_H_
#define ELECTRON_SHELL_COMMON_COLD_MEMORY_WIN_H_

#include <stddef.h>
#include <stdint.h>

#include <atomic>

namespace electron::cold_memory {

// Replaces private memory that an idle process does not use with compressed
// copies: malloc memory, Blink's garbage collected heap and array buffers.
// Unlike the JavaScript heap (v8/src/heap/packed-memory.h), any thread can use
// this memory at any time, and pointers to it are given to the kernel. So:
//
//  - Nothing is packed unless every other thread of the process is suspended in
//    a system call that waits.
//  - User mode: an access to a packed page raises an exception. Its handler
//    suspends all other threads and brings the page back, or everything if more
//    follows.
//  - Kernel mode: system calls fail if they are given a pointer to a packed
//    page. Therefore, while something is packed, the system call stubs of
//    ntdll.dll and win32u.dll take a detour to a function that restores
//    everything first, except for a list of calls whose pointers it can check.
//  - Asynchronous I/O lets the kernel write to memory later. The stubs that can
//    start it always record that, and memory that belongs to a pending
//    operation is not packed.
//
// If anything looks different than expected, for example because security
// software has changed the stubs, nothing is ever packed.

// Windows x64 only. Initialize() has to be called before other threads exist or
// asynchronous I/O starts. Returns false if this process cannot use it.
bool Initialize();

// Reserved address space whose private, writable pages may be packed. The
// memory in it must not be shared with other processes or devices.
void AddRange(uintptr_t begin, size_t size);

// Packs the heaps that the DLLs of Windows allocate from, too.
void IncludeProcessHeaps();

// Does what is due and returns after how many milliseconds to call it again, on
// any thread but never on two at the same time.
uint32_t Tick();

// For threads that may not see the other ones of this process, because they
// handle a call of somebody else or are in the sandbox. Before Initialize().
// `threads` stores the handle and the id of each thread and returns how many
// there are; it is called with the lock below.
using ThreadList = size_t (*)(void** handles, uint32_t* ids, size_t capacity);
void SetThreadList(ThreadList threads);

// For a process in the sandbox, which needs the list, before Initialize(). The
// sandbox has replaced system calls. `copies` are the original ones, which the
// replacements use; entries may be null.
void UseInSandbox(void* const* copies, size_t count);

// Any thread.
void RestoreAll();

// Whether some of this memory is packed, so that looking at it would bring it
// back. Any thread, except that it must not wait before it uses the result. A
// size of SIZE_MAX stands for all of the memory.
bool HasPackedPages(uintptr_t address, size_t size);

// What the handler of another exception may hold while it suspends the threads
// of this process, so that two threads never try to suspend each other: 0, or
// the id of a thread.
std::atomic<uint32_t>* GetSuspensionLock();

struct Statistics {
  uint32_t packed_pages;
  uint32_t compressed_bytes;
  uint32_t hot_pages;      // Used while their age was measured.
  uint32_t pinned_pages;   // Referred to by pending operations or stacks.
  uint32_t changed_pages;  // Used while they were being packed.
  uint32_t dense_pages;    // Not worth it.
  uint32_t rounds;
  uint32_t busy;  // Attempts given up as some thread was not waiting.
  uint32_t single_restores;
  uint32_t full_restores;
  uint32_t suspended_us;  // The longest time threads were suspended to pack.
  uint32_t restore_us;    // Of the last full restore.
  uint32_t events;
};
Statistics GetStatistics();

// Why packed memory was needed again, for diagnosis. The latest 64 are kept.
struct Event {
  enum Kind : uint32_t { kRead, kWrite, kSystemCall, kIo, kRequest, kBusy };
  uint64_t time_ms;  // GetTickCount64()
  uint32_t kind;
  uint32_t thread;
  uint64_t address;  // Or the number of the system call.
  uint64_t instruction;
  uint32_t all;
  uint32_t reserved;
  uint64_t stack[8];  // Plausible return addresses, not a real stack trace.
};
size_t GetEvents(Event* events, size_t count);
// Fills in Event::stack from now on, which takes longer.
void TraceStacks();

// The parts of Tick(), for tests.
enum class Result { kDone, kBusy, kNothing };
enum class Scope { kAll, kRestored };  // All pages, or those that came back.
Result Mark(Scope scope = Scope::kAll);
Result Pack();  // After kBusy, it can be called again to go on.
void Finish();

}  // namespace electron::cold_memory

#endif  // ELECTRON_SHELL_COMMON_COLD_MEMORY_WIN_H_
