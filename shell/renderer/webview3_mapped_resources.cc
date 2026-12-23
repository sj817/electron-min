// Copyright (c) 2026 Anthropic, PBC.
// Use of this source code is governed by the MIT license that can be
// found in the LICENSE file.

#include "shell/renderer/webview3_mapped_resources.h"

#include <cstdint>
#include <memory>
#include <utility>

#include "base/containers/span.h"
#include "base/files/file_path.h"
#include "base/files/memory_mapped_file.h"
#include "base/memory/raw_span.h"
#include "net/base/filename_util.h"
#include "shell/common/asar/archive.h"
#include "shell/common/asar/asar_util.h"
#include "third_party/blink/public/platform/web_mapped_copy.h"
#include "third_party/blink/public/platform/web_mapped_resource.h"
#include "third_party/blink/public/platform/web_url.h"
#include "url/gurl.h"

namespace electron {

namespace {

class MappedAsarFile : public blink::WebMappedResource {
 public:
  MappedAsarFile(std::shared_ptr<asar::Archive> archive,
                 base::span<const uint8_t> bytes)
      : archive_(std::move(archive)), bytes_(bytes) {}

  // blink::WebMappedResource:
  base::span<const uint8_t> Bytes() const override { return bytes_; }

 private:
  const std::shared_ptr<asar::Archive> archive_;
  const base::raw_span<const uint8_t> bytes_;
};

std::unique_ptr<blink::WebMappedResource> FindMappedAsarFile(
    const blink::WebURL& url) {
  base::FilePath path, asar_path, relative_path;
  if (!url.ProtocolIs("file") || !net::FileURLToFilePath(GURL(url), &path) ||
      !asar::GetAsarArchivePath(path, &asar_path, &relative_path)) {
    return nullptr;
  }
  std::shared_ptr<asar::Archive> archive =
      asar::GetOrCreateAsarArchive(asar_path);
  asar::Archive::FileInfo info;
  // A file with an integrity record is checked whenever it is read, which a
  // mapping can't do.
  if (!archive || !archive->GetFileInfo(relative_path, &info) ||
      info.unpacked || info.integrity.has_value()) {
    return nullptr;
  }
  const base::span<const uint8_t> bytes =
      archive->MappedBytes(info.offset, info.size);
  if (bytes.empty()) {
    return nullptr;
  }
  return std::make_unique<MappedAsarFile>(std::move(archive), bytes);
}

// The bytes of a file that is part of the app, for a page that may change them.
class MappedAsarCopy : public blink::WebMappedCopy {
 public:
  explicit MappedAsarCopy(std::unique_ptr<base::MemoryMappedFile> mapping)
      : mapping_(std::move(mapping)) {}

  // blink::WebMappedCopy:
  base::span<uint8_t> Bytes() override { return mapping_->mutable_bytes(); }

 private:
  const std::unique_ptr<base::MemoryMappedFile> mapping_;
};

std::unique_ptr<blink::WebMappedCopy> CreateMappedAsarCopy(
    base::span<const base::span<const uint8_t>> pieces) {
  std::shared_ptr<asar::Archive> archive;
  const base::span<const uint8_t> bytes =
      asar::FindMappedBytes(pieces, &archive);
  if (bytes.empty()) {
    return nullptr;
  }
  std::unique_ptr<base::MemoryMappedFile> copy =
      archive->MapWritableCopy(bytes);
  if (!copy) {
    return nullptr;
  }
  return std::make_unique<MappedAsarCopy>(std::move(copy));
}

}  // namespace

void UseMappedAsarResources() {
  blink::WebMappedResource::SetProvider(&FindMappedAsarFile);
  blink::WebMappedCopy::SetProvider(&CreateMappedAsarCopy);
}

}  // namespace electron
