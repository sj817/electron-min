// Copyright (c) 2014 GitHub, Inc.
// Use of this source code is governed by the MIT license that can be
// found in the LICENSE file.

#ifndef ELECTRON_SHELL_COMMON_ASAR_ARCHIVE_H_
#define ELECTRON_SHELL_COMMON_ASAR_ARCHIVE_H_

#include <memory>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

#include "base/containers/span.h"
#include "base/files/file.h"
#include "base/files/file_path.h"
#include "base/files/memory_mapped_file.h"
#include "base/synchronization/lock.h"
#include "base/thread_annotations.h"
#include "base/values.h"
#include "build/build_config.h"
#include "shell/common/uv_includes.h"
#include "third_party/abseil-cpp/absl/container/flat_hash_map.h"

namespace asar {

class ScopedTemporaryFile;

enum class HashAlgorithm {
  kSHA256,
  kNone,
};

struct IntegrityPayload {
  IntegrityPayload();
  ~IntegrityPayload();
  IntegrityPayload(const IntegrityPayload& other);
  IntegrityPayload(IntegrityPayload&& other);
  IntegrityPayload& operator=(const IntegrityPayload& other);
  IntegrityPayload& operator=(IntegrityPayload&& other);
  HashAlgorithm algorithm = HashAlgorithm::kNone;
  std::string hash;
  uint32_t block_size = 0U;
  std::vector<std::string> blocks;
};

// This class represents an asar package, and provides methods to read
// information from it. It is thread-safe after |Init| has been called.
class Archive {
 public:
  struct FileInfo {
    FileInfo();
    ~FileInfo();
    bool unpacked = false;
    bool executable = false;
    uint32_t size = 0U;
    uint64_t offset = 0U;
    std::optional<IntegrityPayload> integrity;
  };

  enum class FileType {
    kFile = UV_DIRENT_FILE,
    kDirectory = UV_DIRENT_DIR,
    kLink = UV_DIRENT_LINK,
  };

  struct Stats : public FileInfo {
    FileType type = FileType::kFile;
  };

  explicit Archive(const base::FilePath& path);
  virtual ~Archive();

  // disable copy
  Archive(const Archive&) = delete;
  Archive& operator=(const Archive&) = delete;

  // Read and parse the header.
  bool Init();
  bool is_initialized() const { return index_ != nullptr; }

  // Whether both archives have the same file on disk open.
  bool IsSameFile(const Archive& other) const;

#if BUILDFLAG(IS_MAC) || BUILDFLAG(IS_WIN)
  std::optional<IntegrityPayload> HeaderIntegrity() const;
  std::optional<base::FilePath> RelativePath() const;
#endif

  // Paths inside the archive are UTF-8, relative to the archive root, with the
  // platform's separators. The std::string_view overloads are what the fs
  // binding uses on every call and avoid a base::FilePath round trip.

  // Get the info of a file.
  bool GetFileInfo(const base::FilePath& path, FileInfo* info) const;
  bool GetFileInfo(std::string_view path, FileInfo* info) const;

  // Fs.stat(path).
  bool Stat(std::string_view path, Stats* stats) const;

  // Fs.readdir(path). Fills |names| with the entry names under |path| and,
  // when |types| is non-null, the matching FileType of each entry.
  bool Readdir(std::string_view path,
               std::vector<std::string>* names,
               std::vector<FileType>* types) const;

  // Fs.realpath(path): |path| itself, or the link target if it is a link.
  bool Realpath(std::string_view path, std::string* realpath) const;

  // Copy the file into a temporary file, and return the new path.
  // For unpacked file, this method will return its real path.
  bool CopyFileOut(const base::FilePath& path, base::FilePath* out);

  // Reads |buf.size()| bytes at |offset| from the archive's retained file
  // handle. Reading through the retained handle (instead of re-opening the
  // archive by path) keeps reads consistent with the header that was
  // integrity-validated when the archive was first opened, even if the file
  // on disk has since been atomically replaced (e.g. by an app update while
  // the app is running).
  bool ReadFileAt(uint64_t offset, base::span<uint8_t> buf);

  // A read-only view of |size| bytes at |offset| of the archive, from a
  // mapping of the whole file made on first use. The pages are file-backed and
  // shared, so callers can hand them to V8 as external string data instead of
  // keeping private copies. Valid for the lifetime of this Archive. Empty if
  // the range is out of bounds or the file cannot be mapped.
  base::span<const uint8_t> MappedBytes(uint64_t offset, uint32_t size);

  // The view that MappedBytes() returns for the first file in the archive that
  // has exactly the bytes in |pieces|. Empty if there is none, and for archives
  // whose files have to be checked when they are read.
  base::span<const uint8_t> FindMappedBytes(
      base::span<const base::span<const uint8_t>> pieces);

  // Maps |bytes|, which must be part of what MappedBytes() returned, once more.
  // The new view can be written to, which copies the page and leaves the file as
  // it is. Null if it fails.
  std::unique_ptr<base::MemoryMappedFile> MapWritableCopy(
      base::span<const uint8_t> bytes);

  // Returns a duplicate of the archive's retained file handle, for consumers
  // that need exclusive ownership of a base::File (e.g. concurrent streaming
  // reads). The duplicate refers to the same underlying file as |file_|, so
  // like ReadFileAt() it is unaffected by the on-disk file being replaced.
  base::File DuplicateFile();

  // Returns the file's fd.
  // Using this fd will not validate the integrity of any files
  // you read out of the ASAR manually.  Callers are responsible
  // for integrity validation after this fd is handed over.
  int GetUnsafeFD() const;

  // Compact, read-only form of the JSON header (defined in archive.cc).
  struct Index;

 private:
  // Resolves |path|, following at most a bounded number of chained "link"
  // entries so that a cyclic link in the header cannot recurse forever.
  bool GetFileInfo(std::string_view path, FileInfo* info, int depth) const;

  // Returns the node index for |path| or UINT32_MAX. Children are sorted, so
  // this is one binary search per component; a memo of looked-up paths cost
  // more memory (0.4 MiB) than the index itself.
  uint32_t LookupNode(std::string_view path) const;

  bool initialized_ = false;
  bool header_validated_ = false;
  const base::FilePath path_;
  base::File file_{base::File::FILE_OK};
  int fd_ = -1;
  uint32_t header_size_ = 0;
  uint64_t file_size_ = 0;
  // The header is not kept as base::Value: a generic dictionary costs about
  // four times the JSON size per process (6.3 MiB for a 1.6 MB header).
  std::unique_ptr<const Index> index_;

  base::Lock mapping_lock_;
  bool mapping_tried_ GUARDED_BY(mapping_lock_) = false;
  std::unique_ptr<base::MemoryMappedFile> mapping_ GUARDED_BY(mapping_lock_);

  // Cached external temporary files.
  base::Lock external_files_lock_;
  absl::flat_hash_map<base::FilePath::StringType,
                      std::unique_ptr<ScopedTemporaryFile>>
      external_files_;
};

}  // namespace asar

#endif  // ELECTRON_SHELL_COMMON_ASAR_ARCHIVE_H_
