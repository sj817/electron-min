// Copyright (c) 2026 Anthropic, PBC.
// Use of this source code is governed by the MIT license that can be
// found in the LICENSE file.

// Some system libraries are only loaded for functions that kernel32.dll or
// kernelbase.dll have, too. A library costs every process up to 20 KB of private
// memory for its relocated and written pages.
//
// Code that calls an imported function does it through the pointer
// __imp_<function>. The linker does not look for a function in an import library
// if it already has that pointer, which this file defines. It must therefore
// come before all libraries, as the sources of the executable itself do.

#include <windows.h>

#include <atomic>

namespace {

template <typename Function>
Function Resolve(std::atomic<Function>& cache,
                 const wchar_t* module,
                 const char* name) {
  Function function = cache.load(std::memory_order_relaxed);
  if (!function) {
    // Both modules are always loaded.
    function = reinterpret_cast<Function>(
        ::GetProcAddress(::GetModuleHandleW(module), name));
    cache.store(function, std::memory_order_relaxed);
  }
  return function;
}

}  // namespace

// The headers that declare these functions as imported are not included here.
#define FORWARD(module, result, name, parameters, arguments)         \
  extern "C" result WINAPI name parameters {                         \
    static constinit std::atomic<result(WINAPI*) parameters> cache{}; \
    return Resolve(cache, module, #name) arguments;                  \
  }                                                                  \
  extern "C" result(WINAPI* const __imp_##name) parameters = &name;

// winmm.dll
FORWARD(L"kernel32.dll", DWORD, timeGetTime, (), ())
FORWARD(L"kernel32.dll", UINT, timeBeginPeriod, (UINT period), (period))
FORWARD(L"kernel32.dll", UINT, timeEndPeriod, (UINT period), (period))

// version.dll
FORWARD(L"kernelbase.dll",
        DWORD,
        GetFileVersionInfoSizeW,
        (LPCWSTR file, LPDWORD handle),
        (file, handle))
FORWARD(L"kernelbase.dll",
        BOOL,
        GetFileVersionInfoW,
        (LPCWSTR file, DWORD handle, DWORD size, LPVOID data),
        (file, handle, size, data))
FORWARD(L"kernelbase.dll",
        BOOL,
        VerQueryValueW,
        (LPCVOID block, LPCWSTR sub_block, LPVOID* buffer, PUINT size),
        (block, sub_block, buffer, size))

// shlwapi.dll. The other functions of it are still delay-loaded from there.
FORWARD(L"kernelbase.dll",
        BOOL,
        PathMatchSpecW,
        (LPCWSTR file, LPCWSTR spec),
        (file, spec))
