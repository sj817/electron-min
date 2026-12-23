// Copyright (c) 2026 Anthropic, PBC.
// Use of this source code is governed by the MIT license that can be
// found in the LICENSE file.

#include "shell/renderer/webview3_mapped_resources.h"

#include <cstdint>
#include <memory>
#include <utility>

#include "base/containers/span.h"
#include "base/files/file_path.h"
#include "base/memory/raw_span.h"
#include "net/base/filename_util.h"
#include "shell/common/asar/archive.h"
#include "shell/common/asar/asar_util.h"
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

}  // namespace

void UseMappedAsarResources() {
  blink::WebMappedResource::SetProvider(&FindMappedAsarFile);
}

}  // namespace electron
