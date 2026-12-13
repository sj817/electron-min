// Copyright (c) 2026 Electron contributors. MIT license.
#define NOMINMAX
#include <windows.h>

#include <bcrypt.h>
#include <shlobj.h>
#include <wofapi.h>

#include <bit>
#include <cstdint>
#include <cstdio>
#include <filesystem>
#include <memory>
#include <stdexcept>
#include <string>
#include <vector>

#include "pin.h"

namespace {
namespace fs = std::filesystem;
using Path = fs::path;
using std::wstring;
using Handle = std::unique_ptr<void, decltype(&CloseHandle)>;

void Check(bool ok, const char* message) {
  if (!ok)
    throw std::runtime_error(message);
}

Path LauncherDir() {
  wchar_t name[32768];
  DWORD length = GetModuleFileNameW(nullptr, name, ARRAYSIZE(name));
  Check(length && length < ARRAYSIZE(name), "Cannot locate launcher");
  return Path(name).parent_path();
}

Path Cache() {
  if constexpr (kTest) {
    wchar_t path[32768];
    DWORD n = GetEnvironmentVariableW(L"WV3_TEST_CACHE", path, ARRAYSIZE(path));
    Check(n && n < ARRAYSIZE(path) && Path(path).is_absolute(),
          "Test launcher requires an absolute WV3_TEST_CACHE");
    return path;
  }
  PWSTR path = nullptr;
  Check(
      SUCCEEDED(SHGetKnownFolderPath(FOLDERID_LocalAppData, 0, nullptr, &path)),
      "LocalAppData unavailable");
  Path base(path);
  CoTaskMemFree(path);
  return base / L"WebView3" / L"win-x64";
}

wstring Quote(const Path& path) {
  return L"\"" + path.wstring() + L"\"";
}

void Run(const Path& exe, wstring args, bool wait) {
  auto command = Quote(exe) + L" " + args;
  STARTUPINFOW startup{sizeof(startup)};
  PROCESS_INFORMATION proc{};
  Check(CreateProcessW(exe.c_str(), command.data(), nullptr, nullptr, FALSE,
                       wait ? CREATE_NO_WINDOW : 0, nullptr, nullptr, &startup,
                       &proc),
        "Cannot start runtime or installation tool");
  CloseHandle(proc.hThread);
  Handle process(proc.hProcess, CloseHandle);
  if (wait) {
    DWORD code;
    Check(WaitForSingleObject(process.get(), INFINITE) == WAIT_OBJECT_0 &&
              GetExitCodeProcess(process.get(), &code) && code == 0,
          "Download or extraction failed");
  }
}

// Keep the verified archive open without write/delete sharing through
// extraction.
Handle Verify(const Path& file, uint64_t size, const wchar_t* digest) {
  Handle input(CreateFileW(file.c_str(), GENERIC_READ, FILE_SHARE_READ, nullptr,
                           OPEN_EXISTING, FILE_FLAG_SEQUENTIAL_SCAN, nullptr),
               CloseHandle);
  Check(input.get() != INVALID_HANDLE_VALUE && fs::file_size(file) == size,
        "Unexpected file size");
  BCRYPT_HASH_HANDLE raw = nullptr;
  Check(BCryptCreateHash(BCRYPT_SHA256_ALG_HANDLE, &raw, nullptr, 0, nullptr, 0,
                         0) == 0,
        "Cannot initialize SHA-256");
  std::unique_ptr<void, decltype(&BCryptDestroyHash)> hash(raw,
                                                           BCryptDestroyHash);
  std::vector<BYTE> buffer(256 * 1024);
  for (;;) {
    DWORD n = 0;
    Check(ReadFile(input.get(), buffer.data(),
                   static_cast<DWORD>(buffer.size()), &n, nullptr),
          "Cannot read archive");
    if (!n)
      break;
    Check(BCryptHashData(raw, buffer.data(), n, 0) == 0, "SHA-256 failed");
  }
  BYTE bytes[32];
  Check(BCryptFinishHash(raw, bytes, sizeof(bytes), 0) == 0, "SHA-256 failed");
  constexpr wchar_t hex[] = L"0123456789abcdef";
  for (BYTE b : bytes)
    Check(*digest++ == hex[b >> 4] && *digest++ == hex[b & 15],
          "SHA-256 mismatch");
  return input;
}

struct Stage {
  Path root;
  ~Stage() {
    std::error_code ignored;
    fs::remove_all(root, ignored);
  }
};

constexpr wchar_t kExe[] = L"WebView3App.exe";

// Detect incomplete installs and normal in-place corruption without reading
// hundreds of MB on each launch. The per-user cache is a trusted install dir.
// Windows enumerates each directory in name order on NTFS.
bool CheckFiles(const Path& root, bool write) {
  auto path = root / L".ready";
  FILE* raw = nullptr;
  if (_wfopen_s(&raw, path.c_str(), write ? L"wb" : L"rb"))
    return false;
  std::unique_ptr<FILE, decltype(&fclose)> file(raw, fclose);
  std::error_code ec;
  fs::recursive_directory_iterator iter(root, ec);
  for (; !ec && iter != fs::recursive_directory_iterator();
       iter.increment(ec)) {
    const auto& entry = *iter;
    if (entry.is_symlink(ec) || ec)
      return false;
    if (entry.is_directory(ec) || entry.path() == path)
      continue;
    const auto relative = entry.path().lexically_relative(root).wstring();
    const auto size = entry.file_size(ec);
    if (ec)
      return false;
    const auto time = entry.last_write_time(ec).time_since_epoch().count();
    if (ec)
      return false;
    auto line = relative + L"\t" + std::to_wstring(size) + L"\t" +
                std::to_wstring(time) + L"\n";
    if (write) {
      if (fwrite(line.data(), sizeof(wchar_t), line.size(), file.get()) !=
          line.size())
        return false;
    } else {
      wstring saved(line.size(), 0);
      if (fread(saved.data(), sizeof(wchar_t), saved.size(), file.get()) !=
              saved.size() ||
          saved != line)
        return false;
    }
  }
  if (ec)
    return false;
  return write ? fflush(file.get()) == 0
               : fgetc(file.get()) == EOF && !ferror(file.get());
}

bool Ready(const Path& root, const wchar_t* exe) {
  return fs::is_regular_file(root / exe) && CheckFiles(root, false);
}

void Publish(const Path& from, const Path& to, const Path& old) {
  bool replace = fs::exists(to);
  if (replace)
    fs::rename(to, old);
  std::error_code ec;
  fs::rename(from, to, ec);
  if (ec) {
    if (replace)
      fs::rename(old, to);
    throw std::runtime_error("Cannot publish runtime");
  }
}

// Only touch the private staging directory, before publishing or linking any
// files. The Windows Overlay Filter keeps the original byte stream readable.
// Missing WOF support, denied access and incompressible files are all OK.
void TryCompact(const Path& root) {
  auto module =
      LoadLibraryExW(L"wofutil.dll", nullptr, LOAD_LIBRARY_SEARCH_SYSTEM32);
  if (!module)
    return;
  std::unique_ptr<HINSTANCE__, decltype(&FreeLibrary)> library(module,
                                                               FreeLibrary);
  auto compress = std::bit_cast<decltype(&WofSetFileDataLocation)>(
      GetProcAddress(module, "WofSetFileDataLocation"));
  if (!compress)
    return;

  WOF_FILE_COMPRESSION_INFO info{FILE_PROVIDER_COMPRESSION_LZX, 0};
  for (const auto& entry : fs::recursive_directory_iterator(root)) {
    if (entry.is_symlink() || !entry.is_regular_file() ||
        entry.file_size() < 64 * 1024)
      continue;
    Handle file(CreateFileW(entry.path().c_str(), GENERIC_READ | GENERIC_WRITE,
                            0, nullptr, OPEN_EXISTING,
                            FILE_FLAG_OPEN_REPARSE_POINT, nullptr),
                CloseHandle);
    if (file.get() != INVALID_HANDLE_VALUE)
      compress(file.get(), WOF_PROVIDER_FILE, &info, sizeof(info));
  }
}

void Install(const Path& runtime, const Path& stage, const Path& source) {
  wchar_t system[MAX_PATH];
  Check(GetSystemDirectoryW(system, MAX_PATH) != 0, "System tools unavailable");
  Path zip = stage / L"runtime.zip";
  Path offline = source / L"runtime.zip";
  if (fs::exists(offline)) {
    zip = offline;
  } else {
    Check(kUrl[0] != L'\0',
          "Place runtime.zip next to WebView3.exe for the first installation");
    Run(Path(system) / L"curl.exe",
        L"-q -fsSL --proto =https --proto-redir =https --retry 2 "
        L"--connect-timeout 20 --max-time 600 --max-filesize " +
            std::to_wstring(kZipSize) + L" -o " + Quote(zip) + L" " + kUrl,
        true);
  }
  auto verified = Verify(zip, kZipSize, kRuntime);
  Path unpacked = stage / L"runtime";
  fs::create_directory(unpacked);
  Run(Path(system) / L"tar.exe",
      L"-xf " + Quote(zip) + L" -C " + Quote(unpacked), true);
  if constexpr (kCompactRuntime)
    TryCompact(unpacked);
  Check(fs::is_regular_file(unpacked / L"version") &&
            fs::is_regular_file(unpacked / L"resources.pak") &&
            CheckFiles(unpacked, true) && Ready(unpacked, L"electron.exe"),
        "Incomplete Electron release");
  Publish(unpacked, runtime, stage / L"old-runtime");
}

bool HasApp(const Path& image) {
  Path app = image / L"resources" / L"app.asar";
  return fs::is_regular_file(app) && fs::file_size(app) == kAppSize &&
         Ready(image, kExe);
}

void Prepare(const Path& base, const Path& runtime, const Path& image) {
  fs::create_directories(base);
  // Lock only the slow path. The OS releases the lock after a crash.
  Handle lock(CreateFileW((base / L"install.lock").c_str(), GENERIC_WRITE,
                          FILE_SHARE_WRITE | FILE_SHARE_READ, nullptr,
                          OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr),
              CloseHandle);
  OVERLAPPED offset{};
  Check(lock.get() != INVALID_HANDLE_VALUE &&
            LockFileEx(lock.get(), LOCKFILE_EXCLUSIVE_LOCK, 0, 1, 0, &offset),
        "Cannot lock runtime cache");
  if (HasApp(image))
    return;
  Path source = LauncherDir();
  Stage stage{base / L"staging"};
  fs::remove_all(stage.root);
  fs::create_directory(stage.root);
  Path next = stage.root / L"image";
  fs::create_directories(next / L"resources");
  Path payload = next / L"resources" / L"app.asar";
  fs::copy_file(source / L"app.asar", payload);
  auto verified = Verify(payload, kAppSize, kApp);
  if (!Ready(runtime, L"electron.exe"))
    Install(runtime, stage.root, source);
  // Normal packaged Electron layout. Only the app and directory entries are
  // private. Never modify shared binaries, including their icons and fuses.
  for (const auto& entry : fs::recursive_directory_iterator(runtime)) {
    auto relative = entry.path().lexically_relative(runtime);
    if (relative == L"resources\\default_app.asar" || relative == L".ready")
      continue;
    if (relative == L"electron.exe")
      relative = kExe;
    Check(!entry.is_symlink(), "Unexpected runtime link");
    if (entry.is_directory())
      fs::create_directories(next / relative);
    else
      fs::create_hard_link(entry.path(), next / relative);
  }
  verified.reset();
  Check(CheckFiles(next, true) && HasApp(next), "Incomplete app image");
  Publish(next, image, stage.root / L"old-image");
}
}  // namespace

int WINAPI wWinMain(HINSTANCE, HINSTANCE, PWSTR args, int) {
  try {
    Path base = Cache() / kRuntime;
    Path image = base / kApp;
    if (!HasApp(image))
      Prepare(base, base / L"runtime", image);
    if constexpr (kTest) {
      if (wstring(args) == L"--prepare-only")
        return 0;
    }
    Run(image / kExe, args, false);
    return 0;
  } catch (const std::exception& error) {
    if constexpr (!kTest)
      MessageBoxA(nullptr, error.what(), "WebView3", MB_OK | MB_ICONERROR);
    else
      fprintf(stderr, "%s\n", error.what());
    return 1;
  }
}
