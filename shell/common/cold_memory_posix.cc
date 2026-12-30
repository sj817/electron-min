#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wunsafe-buffer-usage"
#pragma clang diagnostic ignored "-Wunsafe-buffer-usage-in-libc-call"
#pragma clang diagnostic ignored "-Wunsafe-buffer-usage-in-libc-call-io"
#pragma clang diagnostic ignored "-Wunsafe-buffer-usage-in-libc-call-scanf"
#pragma clang diagnostic ignored "-Wunsafe-buffer-usage-in-libc-call-numeric-conversion"
#pragma clang diagnostic ignored "-Wunsafe-buffer-usage-in-libc-call-string-examination"
#ifdef UNSAFE_BUFFERS_BUILD
#pragma allow_unsafe_buffers
#endif
// Copyright (c) 2026 electron-min Authors.
// Use of this source code is governed by the MIT license that can be
// found in the LICENSE file.

#include "shell/common/cold_memory_posix.h"

#include <errno.h>
#include <fcntl.h>
#include <malloc.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

#include <atomic>
#include <string>
#include <string_view>

#include "partition_alloc/buildflags.h"
#if PA_BUILDFLAG(USE_PARTITION_ALLOC)
#include "partition_alloc/memory_reclaimer.h"
#endif

#ifndef MADV_COLD
#define MADV_COLD 20
#endif
#ifndef MADV_PAGEOUT
#define MADV_PAGEOUT 21
#endif

namespace electron::cold_memory {

namespace {

constexpr size_t kPageSize = 4096;
constexpr size_t kMinRegionSize = 32 * 1024;
constexpr uintptr_t kStackGuardBytes = 8u * 1024u * 1024u;

std::atomic<uint32_t> g_suspension_lock{0};
std::atomic<uint32_t> g_rounds{0};
std::atomic<uint32_t> g_paged_out{0};
std::atomic<uint32_t> g_hot_pages{0};
std::atomic<uint32_t> g_pinned_pages{0};
int g_maps_fd = -1;
bool g_initialized = false;
bool g_is_browser_process = false;

void ReclaimAllocatorsOnly() {
  ::malloc_trim(0);
#if PA_BUILDFLAG(USE_PARTITION_ALLOC)
  if (auto* reclaimer = partition_alloc::MemoryReclaimer::Instance()) {
    reclaimer->ReclaimAll();
  }
#endif
}

void GetCurrentStackBounds(uintptr_t* low, uintptr_t* high) {
  *low = 0;
  *high = 0;
  pthread_attr_t attr;
  if (pthread_getattr_np(pthread_self(), &attr) == 0) {
    void* stack_addr = nullptr;
    size_t stack_size = 0;
    if (pthread_attr_getstack(&attr, &stack_addr, &stack_size) == 0 &&
        stack_addr && stack_size > 0) {
      *low = reinterpret_cast<uintptr_t>(stack_addr);
      *high = *low + stack_size;
    }
    pthread_attr_destroy(&attr);
  }
}

bool ShouldSkipMapping(const char* perms, const char* path) {
  std::string_view p(perms ? perms : "");
  // Only private readable mappings (never touch shared IPC/GPU/DMA buffers).
  if (p.size() < 4 || p[0] != 'r' || p[3] != 'p')
    return true;
  std::string_view sv(path ? path : "");
  if (sv.empty())
    return false;
  if (sv.starts_with("/dev/"))
    return true;
  if (sv[0] == '[') {
    if (sv == "[heap]" || sv.starts_with("[anon"))
      return false;
    return true;
  }
  return sv[0] != '/';
}

void ReclaimSelfMappings() {
  int fd = g_maps_fd;
  bool owned_fd = false;
  if (fd < 0) {
    fd = ::open("/proc/self/maps", O_RDONLY | O_CLOEXEC);
    if (fd < 0)
      return;
    owned_fd = true;
  }
  if (::lseek(fd, 0, SEEK_SET) < 0) {
    if (owned_fd)
      ::close(fd);
    return;
  }

  std::string content;
  content.reserve(64 * 1024);
  char buf[8192];
  for (;;) {
    ssize_t n = ::read(fd, buf, sizeof(buf));
    if (n > 0) {
      content.append(buf, static_cast<size_t>(n));
      if (content.size() > 8u * 1024u * 1024u)
        break;
      continue;
    }
    if (n < 0 && errno == EINTR)
      continue;
    break;
  }
  if (owned_fd)
    ::close(fd);

  volatile int stack_marker = 0;
  const uintptr_t sp = reinterpret_cast<uintptr_t>(&stack_marker);
  const uintptr_t marker_low = sp > kStackGuardBytes ? sp - kStackGuardBytes : 0;
  const uintptr_t marker_high =
      (UINTPTR_MAX - sp) > kStackGuardBytes ? sp + kStackGuardBytes : UINTPTR_MAX;

  uintptr_t stack_low = 0, stack_high = 0;
  GetCurrentStackBounds(&stack_low, &stack_high);

  uint32_t paged = 0;
  uint32_t pinned = 0;
  size_t pos = 0;
  while (pos < content.size()) {
    size_t nl = content.find('\n', pos);
    if (nl == std::string::npos)
      nl = content.size();
    std::string line = content.substr(pos, nl - pos);
    pos = nl + 1;
    if (line.empty())
      continue;

    unsigned long long start = 0, end = 0;
    char perms[8] = {};
    char path[512] = {};
    int matched = sscanf(line.c_str(), "%llx-%llx %7s %*s %*s %*s %511[^\n]",
                         &start, &end, perms, path);
    if (matched < 3 || end <= start)
      continue;
    const char* pt = path;
    while (*pt == ' ' || *pt == '\t')
      ++pt;

    const uintptr_t rstart = static_cast<uintptr_t>(start);
    const uintptr_t rend = static_cast<uintptr_t>(end);
    const size_t len = rend - rstart;

    if (len < kMinRegionSize || ShouldSkipMapping(perms, pt)) {
      ++pinned;
      continue;
    }
    if ((rstart < marker_high && rend > marker_low) ||
        (stack_low != 0 && rstart < stack_high && rend > stack_low)) {
      ++pinned;
      continue;
    }

    void* const addr = reinterpret_cast<void*>(rstart);
    if (::madvise(addr, len, MADV_PAGEOUT) == 0) {
      paged += static_cast<uint32_t>(len / kPageSize);
    }
    // Pure executable code segments (r-xp, regular disk file, never /dev/ or
    // GNU_RELRO r--p/rw-p): drop clean PTEs directly (critical for WSL2 9p
    // /usr/lib/wsl drivers where MADV_PAGEOUT is a no-op).
    std::string_view pv(perms);
    if (pv == "r-xp" && pt[0] == '/') {
      ::madvise(addr, len, MADV_DONTNEED);
    }
  }

  g_paged_out.fetch_add(paged, std::memory_order_relaxed);
  g_pinned_pages.store(pinned, std::memory_order_relaxed);
}

void ReclaimProcessMemory() {
  (void)g_is_browser_process;
  ReclaimAllocatorsOnly();
  const uint32_t round = g_rounds.fetch_add(1, std::memory_order_relaxed);
  if (round == 0) {
    // First tick fires at t=10s: keep allocator trim only so startup settles.
    return;
  }
  ReclaimSelfMappings();
}

}  // namespace

bool Initialize(bool is_browser_process) {
  g_is_browser_process = is_browser_process;
  if (g_maps_fd < 0) {
    g_maps_fd = ::open("/proc/self/maps", O_RDONLY | O_CLOEXEC);
  }
  g_initialized = true;
  return true;
}
void AddRange(uintptr_t, size_t) {}
void IncludeProcessHeaps() {}
void SetThreadList(ThreadList) {}
void UseInSandbox(void* const*, size_t) {}
void RestoreAll() {}
bool HasPackedPages(uintptr_t, size_t) { return false; }
std::atomic<uint32_t>* GetSuspensionLock() { return &g_suspension_lock; }
uint32_t Tick() {
  if (!g_initialized) return 45000;
  ReclaimProcessMemory();
  const uint32_t r = g_rounds.load(std::memory_order_relaxed);
  // First Tick() fires at t=10s (round 1):
  //   round 1 -> +10s => t=20s (first MADV_PAGEOUT sweep before t=30s)
  //   round 2 -> +25s => t=45s (second MADV_PAGEOUT sweep before t=60s)
  //   round 3+ -> +45s steady state
  if (r <= 1) return 10000;
  if (r == 2) return 25000;
  return 45000;
}
Statistics GetStatistics() {
  Statistics s = {};
  s.packed_pages = g_paged_out.load(std::memory_order_relaxed);
  s.hot_pages = g_hot_pages.load(std::memory_order_relaxed);
  s.pinned_pages = g_pinned_pages.load(std::memory_order_relaxed);
  s.rounds = g_rounds.load(std::memory_order_relaxed);
  return s;
}
size_t GetEvents(Event*, size_t) { return 0; }
void TraceStacks() {}
Result Mark(Scope) { return Result::kDone; }
Result Pack() { ReclaimAllocatorsOnly(); ReclaimSelfMappings(); g_rounds.fetch_add(1, std::memory_order_relaxed); return Result::kDone; }
void Finish() {}
}  // namespace electron::cold_memory

extern "C" __attribute__((visibility("default"))) void
ElectronMinColdMemoryPackNow() {
  electron::cold_memory::Pack();
}

#include "sandbox/policy/linux/sandbox_linux.h"
#include <string>

// electron-min-linux-link-stubs

namespace audio {
bool AudioPreSandboxHook(sandbox::policy::SandboxLinux::Options) {
  return true;
}
}  // namespace audio

namespace shape_detection {
bool ShapeDetectionPreSandboxHook(sandbox::policy::SandboxLinux::Options) {
  return true;
}
}  // namespace shape_detection

namespace aura { class Window; }
namespace gtk { class GtkUiPlatform; }
struct _GtkWidget;
struct _GtkIconTheme;
struct _GIcon;
struct _GskRenderNode;
struct _GdkTexture;
struct _GdkPaintable;
struct _GtkSnapshot;
struct _GtkIconInfo;
using GtkTextDirection = int;
enum GtkIconLookupFlags { GTK_ICON_LOOKUP_DUMMY = 0 };
using SkColor = uint32_t;

namespace gtk {
bool GtkCheckVersion(unsigned int, unsigned int, unsigned int) { return false; }
_GtkIconTheme* GetDefaultIconTheme() { return nullptr; }
_GtkIconInfo* Gtk4IconThemeLookupByGicon(_GtkIconTheme*, _GIcon*, int, int, GtkTextDirection, GtkIconLookupFlags) { return nullptr; }
_GtkIconInfo* Gtk3IconThemeLookupByGiconForScale(_GtkIconTheme*, _GIcon*, int, int, GtkIconLookupFlags) { return nullptr; }
_GdkTexture* GetTextureFromRenderNode(_GskRenderNode*) { return nullptr; }
void SetGtkTransientForAura(_GtkWidget*, aura::Window*, gtk::GtkUiPlatform*) {}
SkColor GetBgColor(const std::string&) { return 0; }
SkColor GetFgColor(const std::string&) { return 0; }
}  // namespace gtk

extern "C" {
unsigned long gdk_paintable_get_type() { return 0; }
_GtkSnapshot* gtk_snapshot_new() { return nullptr; }
void gdk_paintable_snapshot(_GdkPaintable*, _GtkSnapshot*, double, double) {}
_GskRenderNode* gtk_snapshot_free_to_node(_GtkSnapshot*) { return nullptr; }
int gdk_texture_get_width(_GdkTexture*) { return 0; }
int gdk_texture_get_height(_GdkTexture*) { return 0; }
void gdk_texture_download(_GdkTexture*, unsigned char*, size_t) {}
void gsk_render_node_unref(_GskRenderNode*) {}
}

#include "base/files/file_path.h"
#include "base/files/file_util.h"
#include "base/strings/string_number_conversions.h"

extern const char kProcessSingletonLockDelimiter = '-';

bool ParseProcessSingletonLock(const base::FilePath& path,
                               std::string* hostname,
                               int* pid) {
  base::FilePath target;
  if (!base::ReadSymbolicLink(path, &target))
    return false;
  std::string value = target.value();
  size_t pos = value.rfind(kProcessSingletonLockDelimiter);
  if (pos == std::string::npos || pos == 0)
    return false;
  int parsed_pid = 0;
  if (!base::StringToInt(value.substr(pos + 1), &parsed_pid) || parsed_pid <= 0)
    return false;
  if (hostname)
    *hostname = value.substr(0, pos);
  if (pid)
    *pid = parsed_pid;
  return true;
}

#pragma clang diagnostic pop
