"""Atomically write skia/ext/graphite_none.cc and guard remaining dead-subsystem link references for WebView3 v0.2.0."""
import os
from pathlib import Path

SRC = Path("D:/Github/electron/dist/cr161/src")


def atomic_write(path: Path, text: str, crlf: bool | None = None) -> None:
    if crlf is None and path.exists():
        raw = path.read_bytes()
        crlf = b"\r\n" in raw
    text_norm = text.replace("\r\n", "\n")
    if crlf:
        text_norm = text_norm.replace("\n", "\r\n")
    tmp = path.with_name(path.name + ".v020_stub.tmp")
    tmp.write_bytes(text_norm.encode("utf-8"))
    os.replace(tmp, path)


def edit_exact(path: Path, replacements: list[tuple[str, str]]) -> None:
    raw = path.read_bytes()
    crlf = b"\r\n" in raw
    txt = raw.decode("utf-8").replace("\r\n", "\n")
    for old, new in replacements:
        old_n = old.replace("\r\n", "\n")
        new_n = new.replace("\r\n", "\n")
        if new_n in txt and old_n not in txt:
            continue
        assert old_n in txt, f"Missing snippet in {path}:\n{old_n[:200]}"
        assert txt.count(old_n) == 1, f"Ambiguous snippet in {path}:\n{old_n[:200]}"
        txt = txt.replace(old_n, new_n, 1)
    atomic_write(path, txt, crlf=crlf)


GRAPHITE_NONE_CC = """// Copyright 2026 The WebView3 Authors
// No-op link stubs for Skia Graphite public symbols when skia_enable_graphite = false.
// WebView3 uses Skia Ganesh (D3D11 via ANGLE) exclusively; Chromium's gpu/cc/viz
// headers still include public Graphite headers unconditionally without SK_GRAPHITE guards.

#include "include/core/SkCanvas.h"
#include "include/core/SkColorSpace.h"
#include "include/core/SkData.h"
#include "include/core/SkImage.h"
#include "include/core/SkImageInfo.h"
#include "include/core/SkSurface.h"
#include "include/gpu/graphite/BackendSemaphore.h"
#include "include/gpu/graphite/BackendTexture.h"
#include "include/gpu/graphite/Context.h"
#include "include/gpu/graphite/GraphiteTypes.h"
#include "include/gpu/graphite/Image.h"
#include "include/gpu/graphite/ImageProvider.h"
#include "include/gpu/graphite/PrecompileContext.h"
#include "include/gpu/graphite/Recorder.h"
#include "include/gpu/graphite/Recording.h"
#include "include/gpu/graphite/Surface.h"
#include "include/gpu/graphite/TextureInfo.h"
#include "include/gpu/graphite/YUVABackendTextures.h"

class SkCaptureAsset : public SkRefCnt {
 public:
  ~SkCaptureAsset() override;
};
SkCaptureAsset::~SkCaptureAsset() = default;

namespace skgpu {
class RefCntedCallback : public SkRefCnt {
 public:
  ~RefCntedCallback() override;
};
RefCntedCallback::~RefCntedCallback() = default;

class TokenTracker {};
}  // namespace skgpu

namespace sktext::gpu {
class StrikeCache {};
class TextBlobRedrawCoordinator {};
}  // namespace sktext::gpu

namespace skgpu::graphite {

class BackendTextureData {
 public:
  virtual ~BackendTextureData();
};
BackendTextureData::~BackendTextureData() = default;

class BackendSemaphoreData {
 public:
  virtual ~BackendSemaphoreData();
};
BackendSemaphoreData::~BackendSemaphoreData() = default;

class SharedContext : public SkRefCnt {
 public:
  ~SharedContext() override;
};
SharedContext::~SharedContext() = default;

class RuntimeEffectDictionary : public SkRefCnt {
 public:
  ~RuntimeEffectDictionary() override;
};
RuntimeEffectDictionary::~RuntimeEffectDictionary() = default;

class Device : public SkRefCnt {
 public:
  ~Device() override;
};
Device::~Device() = default;

class Resource : public SkRefCnt {
 public:
  ~Resource() override;
};
Resource::~Resource() = default;

class Texture : public SkRefCnt {
 public:
  ~Texture() override;
};
Texture::~Texture() = default;

class TextureProxy : public SkRefCnt {
 public:
  ~TextureProxy() override;
};
TextureProxy::~TextureProxy() = default;

class ResourceProvider {};
class ClientMappedBufferManager {};
class QueueManager {};
class TaskList {};
class UploadList {};
class UploadBufferManager {};
class DrawBufferManager {};
class ProxyReadCountMap {};
class PipelineDataGatherer {};
class PaintParamsKeyBuilder {};
class AtlasProvider {};

// TextureInfo
TextureInfo::TextureInfo(const TextureInfo& that)
    : fBackend(that.fBackend),
      fViewFormat(that.fViewFormat),
      fProtected(that.fProtected) {}

TextureInfo& TextureInfo::operator=(const TextureInfo& that) {
  if (this != &that) {
    fData.reset();
    fBackend = that.fBackend;
    fViewFormat = that.fViewFormat;
    fProtected = that.fProtected;
  }
  return *this;
}

bool TextureInfo::isCompatible(const TextureInfo&, bool) const {
  return false;
}

SkString TextureInfo::toString() const {
  return SkString();
}

// BackendTexture
BackendTexture::BackendTexture() = default;
BackendTexture::BackendTexture(const BackendTexture& that)
    : fDimensions(that.fDimensions), fInfo(that.fInfo) {}
BackendTexture::~BackendTexture() = default;
BackendTexture& BackendTexture::operator=(const BackendTexture& that) {
  if (this != &that) {
    fTextureData.reset();
    fDimensions = that.fDimensions;
    fInfo = that.fInfo;
  }
  return *this;
}
bool BackendTexture::operator==(const BackendTexture&) const {
  return false;
}

// BackendSemaphore
BackendSemaphore::BackendSemaphore()
    : fBackend(BackendApi::kUnsupported), fIsValid(false) {}
BackendSemaphore::BackendSemaphore(const BackendSemaphore& that)
    : fBackend(that.fBackend), fIsValid(that.fIsValid) {}
BackendSemaphore::~BackendSemaphore() = default;
BackendSemaphore& BackendSemaphore::operator=(const BackendSemaphore& that) {
  if (this != &that) {
    fSemaphoreData.reset();
    fBackend = that.fBackend;
    fIsValid = that.fIsValid;
  }
  return *this;
}

// YUVABackendTextureInfo & YUVABackendTextures
YUVABackendTextureInfo::YUVABackendTextureInfo(const SkYUVAInfo&,
                                               SkSpan<const TextureInfo>,
                                               Mipmapped) {}
bool YUVABackendTextureInfo::operator==(const YUVABackendTextureInfo&) const {
  return false;
}

YUVABackendTextures::YUVABackendTextures(const SkYUVAInfo&,
                                         SkSpan<const BackendTexture>) {}

// Recording & PrecompileContext
Recording::LazyProxyData::~LazyProxyData() = default;
Recording::~Recording() = default;

PrecompileContext::~PrecompileContext() = default;
void PrecompileContext::purgePipelinesNotUsedInMs(std::chrono::milliseconds) {}
void PrecompileContext::reportPipelineStats(StatOptions) {}
bool PrecompileContext::precompile(sk_sp<SkData>) {
  return false;
}

// RecorderOptions & Recorder
RecorderOptions::RecorderOptions() = default;
RecorderOptions::RecorderOptions(const RecorderOptions&) = default;
RecorderOptions::~RecorderOptions() = default;

Recorder::~Recorder() = default;
BackendApi Recorder::backend() const {
  return BackendApi::kUnsupported;
}
skcpu::Recorder* Recorder::cpuRecorder() {
  return nullptr;
}
std::unique_ptr<Recording> Recorder::snap() {
  return nullptr;
}
int Recorder::maxTextureSize() const {
  return 0;
}
BackendTexture Recorder::createBackendTexture(SkISize, const TextureInfo&) {
  return BackendTexture();
}
bool Recorder::updateBackendTexture(const BackendTexture&,
                                    const SkPixmap[],
                                    int,
                                    GpuFinishedProc,
                                    GpuFinishedContext) {
  return false;
}
bool Recorder::updateCompressedBackendTexture(const BackendTexture&,
                                              const void*,
                                              size_t,
                                              GpuFinishedProc,
                                              GpuFinishedContext) {
  return false;
}
void Recorder::deleteBackendTexture(const BackendTexture&) {}
void Recorder::addFinishInfo(const InsertFinishInfo&) {}
SkCanvas* Recorder::makeDeferredCanvas(const SkImageInfo&, const TextureInfo&) {
  return nullptr;
}
void Recorder::freeGpuResources() {}
void Recorder::performDeferredCleanup(std::chrono::milliseconds,
                                      std::optional<std::chrono::microseconds>) {}
size_t Recorder::currentBudgetedBytes() const {
  return 0;
}
size_t Recorder::currentPurgeableBytes() const {
  return 0;
}
size_t Recorder::maxBudgetedBytes() const {
  return 0;
}
void Recorder::setMaxBudgetedBytes(size_t) {}
void Recorder::dumpMemoryStatistics(SkTraceMemoryDump*) const {}
SkCanvas* Recorder::makeCaptureCanvas(SkCanvas*) {
  return nullptr;
}
void Recorder::createCaptureBreakpoint(SkSurface*) {}
void Recorder::deregisterCaptureCanvas(SkCanvas*) {}

// Context
Context::~Context() = default;
BackendApi Context::backend() const {
  return BackendApi::kUnsupported;
}
std::unique_ptr<Recorder> Context::makeRecorder(const RecorderOptions&) {
  return nullptr;
}
std::unique_ptr<PrecompileContext> Context::makePrecompileContext() {
  return nullptr;
}
InsertStatus Context::insertRecording(const InsertRecordingInfo&) {
  return InsertStatus::kInvalidRecording;
}
bool Context::submit(SubmitInfo) {
  return false;
}
bool Context::hasUnfinishedGpuWork() const {
  return false;
}
bool Context::hasPendingGPUWork() const {
  return false;
}
void Context::asyncRescaleAndReadPixels(const SkImage*,
                                        const SkImageInfo&,
                                        const SkIRect&,
                                        SkImage::RescaleGamma,
                                        SkImage::RescaleMode,
                                        SkImage::ReadPixelsCallback callback,
                                        SkImage::ReadPixelsContext context) {
  if (callback) {
    callback(context, nullptr);
  }
}
void Context::asyncRescaleAndReadPixels(const SkSurface*,
                                        const SkImageInfo&,
                                        const SkIRect&,
                                        SkImage::RescaleGamma,
                                        SkImage::RescaleMode,
                                        SkImage::ReadPixelsCallback callback,
                                        SkImage::ReadPixelsContext context) {
  if (callback) {
    callback(context, nullptr);
  }
}
void Context::asyncRescaleAndReadPixelsYUV420(
    const SkImage*,
    SkYUVColorSpace,
    sk_sp<SkColorSpace>,
    const SkIRect&,
    const SkISize&,
    SkImage::RescaleGamma,
    SkImage::RescaleMode,
    SkImage::ReadPixelsCallback callback,
    SkImage::ReadPixelsContext context) {
  if (callback) {
    callback(context, nullptr);
  }
}
void Context::asyncRescaleAndReadPixelsYUV420(
    const SkSurface*,
    SkYUVColorSpace,
    sk_sp<SkColorSpace>,
    const SkIRect&,
    const SkISize&,
    SkImage::RescaleGamma,
    SkImage::RescaleMode,
    SkImage::ReadPixelsCallback callback,
    SkImage::ReadPixelsContext context) {
  if (callback) {
    callback(context, nullptr);
  }
}
void Context::asyncRescaleAndReadPixelsYUVA420(
    const SkImage*,
    SkYUVColorSpace,
    sk_sp<SkColorSpace>,
    const SkIRect&,
    const SkISize&,
    SkImage::RescaleGamma,
    SkImage::RescaleMode,
    SkImage::ReadPixelsCallback callback,
    SkImage::ReadPixelsContext context) {
  if (callback) {
    callback(context, nullptr);
  }
}
void Context::asyncRescaleAndReadPixelsYUVA420(
    const SkSurface*,
    SkYUVColorSpace,
    sk_sp<SkColorSpace>,
    const SkIRect&,
    const SkISize&,
    SkImage::RescaleGamma,
    SkImage::RescaleMode,
    SkImage::ReadPixelsCallback callback,
    SkImage::ReadPixelsContext context) {
  if (callback) {
    callback(context, nullptr);
  }
}
void Context::checkAsyncWorkCompletion() {}
void Context::deleteBackendTexture(const BackendTexture&) {}
void Context::freeGpuResources() {}
void Context::performDeferredCleanup(std::chrono::milliseconds,
                                     std::optional<std::chrono::microseconds>) {}
size_t Context::currentBudgetedBytes() const {
  return 0;
}
size_t Context::currentPurgeableBytes() const {
  return 0;
}
size_t Context::maxBudgetedBytes() const {
  return 0;
}
void Context::setMaxBudgetedBytes(size_t) {}
void Context::dumpMemoryStatistics(SkTraceMemoryDump*) const {}
bool Context::isDeviceLost() const {
  return true;
}
int Context::maxTextureSize() const {
  return 0;
}
bool Context::supportsProtectedContent() const {
  return false;
}
GpuStatsFlags Context::supportedGpuStats() const {
  return GpuStatsFlags::kNone;
}
bool Context::setMutableState(const BackendTexture&,
                              const skgpu::MutableTextureState&) {
  return false;
}

}  // namespace skgpu::graphite

namespace SkImages {

sk_sp<SkImage> WrapTexture(skgpu::graphite::Recorder*,
                           const skgpu::graphite::BackendTexture&,
                           SkAlphaType,
                           sk_sp<SkColorSpace>,
                           skgpu::Origin,
                           GenerateMipmapsFromBase,
                           TextureReleaseProc,
                           ReleaseContext,
                           std::string_view) {
  return nullptr;
}

sk_sp<SkImage> WrapTexture(skgpu::graphite::Recorder*,
                           const skgpu::graphite::BackendTexture&,
                           SkColorType,
                           SkAlphaType,
                           sk_sp<SkColorSpace>,
                           skgpu::Origin,
                           GenerateMipmapsFromBase,
                           TextureReleaseProc,
                           ReleaseContext,
                           std::string_view) {
  return nullptr;
}

sk_sp<SkImage> WrapTexture(skgpu::graphite::Recorder*,
                           const skgpu::graphite::BackendTexture&,
                           SkColorType,
                           SkAlphaType,
                           sk_sp<SkColorSpace>,
                           skgpu::Origin,
                           TextureReleaseProc,
                           ReleaseContext,
                           std::string_view) {
  return nullptr;
}

sk_sp<SkImage> WrapTexture(skgpu::graphite::Recorder*,
                           const skgpu::graphite::BackendTexture&,
                           SkColorType,
                           SkAlphaType,
                           sk_sp<SkColorSpace>,
                           TextureReleaseProc,
                           ReleaseContext,
                           std::string_view) {
  return nullptr;
}

sk_sp<SkImage> PromiseTextureFrom(skgpu::graphite::Recorder*,
                                  SkISize,
                                  const skgpu::graphite::TextureInfo&,
                                  const SkColorInfo&,
                                  skgpu::Origin,
                                  skgpu::graphite::Volatile,
                                  GraphitePromiseTextureFulfillProc,
                                  GraphitePromiseImageReleaseProc imageRelease,
                                  GraphitePromiseTextureReleaseProc,
                                  GraphitePromiseImageContext imageContext,
                                  std::string_view) {
  if (imageRelease) {
    imageRelease(imageContext);
  }
  return nullptr;
}

sk_sp<SkImage> PromiseTextureFrom(skgpu::graphite::Recorder*,
                                  SkISize,
                                  const skgpu::graphite::TextureInfo&,
                                  const SkColorInfo&,
                                  skgpu::graphite::Volatile,
                                  GraphitePromiseTextureFulfillProc,
                                  GraphitePromiseImageReleaseProc imageRelease,
                                  GraphitePromiseTextureReleaseProc,
                                  GraphitePromiseImageContext imageContext) {
  if (imageRelease) {
    imageRelease(imageContext);
  }
  return nullptr;
}

sk_sp<SkImage> PromiseTextureFromYUVA(
    skgpu::graphite::Recorder*,
    const skgpu::graphite::YUVABackendTextureInfo&,
    sk_sp<SkColorSpace>,
    skgpu::graphite::Volatile,
    GraphitePromiseTextureFulfillProc,
    GraphitePromiseImageReleaseProc imageRelease,
    GraphitePromiseTextureReleaseProc,
    GraphitePromiseImageContext imageContext,
    GraphitePromiseTextureFulfillContext[],
    std::string_view) {
  if (imageRelease) {
    imageRelease(imageContext);
  }
  return nullptr;
}

sk_sp<SkImage> TextureFromImage(skgpu::graphite::Recorder*,
                                const SkImage*,
                                SkImage::RequiredProperties) {
  return nullptr;
}

sk_sp<SkImage> TextureFromYUVAPixmaps(skgpu::graphite::Recorder*,
                                      const SkYUVAPixmaps&,
                                      SkImage::RequiredProperties,
                                      bool,
                                      sk_sp<SkColorSpace>,
                                      std::string_view) {
  return nullptr;
}

sk_sp<SkImage> TextureFromYUVATextures(
    skgpu::graphite::Recorder*,
    const skgpu::graphite::YUVABackendTextures&,
    sk_sp<SkColorSpace>,
    TextureReleaseProc,
    ReleaseContext,
    std::string_view) {
  return nullptr;
}

sk_sp<SkImage> TextureFromYUVAImages(skgpu::graphite::Recorder*,
                                     const SkYUVAInfo&,
                                     SkSpan<const sk_sp<SkImage>>,
                                     sk_sp<SkColorSpace>) {
  return nullptr;
}

sk_sp<SkImage> SubsetTextureFrom(skgpu::graphite::Recorder*,
                                 const SkImage*,
                                 const SkIRect&,
                                 SkImage::RequiredProperties) {
  return nullptr;
}

sk_sp<SkImage> MakeWithFilter(skgpu::graphite::Recorder*,
                              sk_sp<SkImage>,
                              const SkImageFilter*,
                              const SkIRect&,
                              const SkIRect&,
                              SkIRect*,
                              SkIPoint*) {
  return nullptr;
}

}  // namespace SkImages

namespace SkSurfaces {

sk_sp<SkImage> AsImage(sk_sp<const SkSurface>) {
  return nullptr;
}

sk_sp<SkImage> AsImageCopy(sk_sp<const SkSurface>,
                           const SkIRect*,
                           skgpu::Mipmapped) {
  return nullptr;
}

sk_sp<SkSurface> RenderTarget(skgpu::graphite::Recorder*,
                              const SkImageInfo&,
                              skgpu::Mipmapped,
                              const SkSurfaceProps*,
                              std::string_view) {
  return nullptr;
}

sk_sp<SkSurface> WrapBackendTexture(skgpu::graphite::Recorder*,
                                    const skgpu::graphite::BackendTexture&,
                                    SkColorType,
                                    sk_sp<SkColorSpace>,
                                    const SkSurfaceProps*,
                                    TextureReleaseProc,
                                    ReleaseContext,
                                    std::string_view) {
  return nullptr;
}

sk_sp<SkSurface> WrapBackendTexture(skgpu::graphite::Recorder*,
                                    const skgpu::graphite::BackendTexture&,
                                    sk_sp<SkColorSpace>,
                                    const SkSurfaceProps*,
                                    TextureReleaseProc,
                                    ReleaseContext,
                                    std::string_view) {
  return nullptr;
}

}  // namespace SkSurfaces
"""

atomic_write(SRC / "skia/ext/graphite_none.cc", GRAPHITE_NONE_CC, crlf=False)
print("[OK] Wrote skia/ext/graphite_none.cc")

edit_exact(
    SRC / "skia/BUILD.gn",
    [
        (
            """    if (skia_enable_graphite) {
      public_deps += [ ":skia_graphite_public" ]
      deps += [ ":skia_graphite_private" ]
    }""",
            """    if (skia_enable_graphite) {
      public_deps += [ ":skia_graphite_public" ]
      deps += [ ":skia_graphite_private" ]
    } else {
      sources += [ "ext/graphite_none.cc" ]
    }""",
        )
    ],
)
print("[OK] Updated skia/BUILD.gn")

edit_exact(
    SRC / "content/browser/browser_main_loop.cc",
    [
        (
            '#include "content/browser/webrtc/webrtc_internals.h"',
            """#if !defined(CONTENT_WITHOUT_INTERNAL_PAGES)
#include "content/browser/webrtc/webrtc_internals.h"
#endif""",
        ),
        (
            "  WebRTCInternals::CreateSingletonInstance();",
            """#if !defined(CONTENT_WITHOUT_INTERNAL_PAGES)
  WebRTCInternals::CreateSingletonInstance();
#endif""",
        ),
    ],
)
print("[OK] Updated content/browser/browser_main_loop.cc")

edit_exact(
    SRC / "content/browser/webrtc/webrtc_connections_observer.cc",
    [
        (
            '#include "content/browser/webrtc/webrtc_internals.h"',
            """#if !defined(CONTENT_WITHOUT_INTERNAL_PAGES)
#include "content/browser/webrtc/webrtc_internals.h"
#endif""",
        ),
        (
            """  WebRTCInternals* webrtc_internals = WebRTCInternals::GetInstance();
  if (!webrtc_internals)
    return;
  webrtc_internals->AddConnectionsObserver(this);""",
            """#if !defined(CONTENT_WITHOUT_INTERNAL_PAGES)
  WebRTCInternals* webrtc_internals = WebRTCInternals::GetInstance();
  if (!webrtc_internals)
    return;
  webrtc_internals->AddConnectionsObserver(this);
#endif""",
        ),
        (
            """  WebRTCInternals* webrtc_internals = WebRTCInternals::GetInstance();
  if (!webrtc_internals)
    return;
  webrtc_internals->RemoveConnectionsObserver(this);""",
            """#if !defined(CONTENT_WITHOUT_INTERNAL_PAGES)
  WebRTCInternals* webrtc_internals = WebRTCInternals::GetInstance();
  if (!webrtc_internals)
    return;
  webrtc_internals->RemoveConnectionsObserver(this);
#endif""",
        ),
    ],
)
print("[OK] Updated content/browser/webrtc/webrtc_connections_observer.cc")

edit_exact(
    SRC / "content/browser/webrtc/mock_capture_device_controller.cc",
    [
        (
            """  EnsureConnectedToVideoSourceProvider();

  const std::string device_id = config.device_id;
  auto [it, inserted] = cameras_.try_emplace(device_id);
  DCHECK(inserted);
  CameraEntry& entry = it->second;
  entry.registration_id = ++next_registration_id_;
  entry.camera = std::make_unique<MockCameraDevice>(std::move(config));
  entry.callback = std::move(callback);

  source_provider_->AddSharedMemoryVirtualDevice(
      entry.camera->BuildDeviceInfo(), entry.camera->BindProducerRemote(),
      entry.camera->BindDeviceReceiver(),
      mojo::WrapCallbackWithDefaultInvokeIfNotRun(
          base::BindOnce(&MockCaptureDeviceController::OnCameraRegistered,
                         weak_factory_.GetWeakPtr(), device_id,
                         entry.registration_id),
          RegistrationResult::kErrorDroppedRequest));""",
            """#if defined(CONTENT_WITHOUT_INTERNAL_PAGES)
  (void)next_registration_id_;
  if (callback) {
    std::move(callback).Run(AddMockCameraResult::kNotSupported);
  }
  return;
#else
  EnsureConnectedToVideoSourceProvider();

  const std::string device_id = config.device_id;
  auto [it, inserted] = cameras_.try_emplace(device_id);
  DCHECK(inserted);
  CameraEntry& entry = it->second;
  entry.registration_id = ++next_registration_id_;
  entry.camera = std::make_unique<MockCameraDevice>(std::move(config));
  entry.callback = std::move(callback);

  source_provider_->AddSharedMemoryVirtualDevice(
      entry.camera->BuildDeviceInfo(), entry.camera->BindProducerRemote(),
      entry.camera->BindDeviceReceiver(),
      mojo::WrapCallbackWithDefaultInvokeIfNotRun(
          base::BindOnce(&MockCaptureDeviceController::OnCameraRegistered,
                         weak_factory_.GetWeakPtr(), device_id,
                         entry.registration_id),
          RegistrationResult::kErrorDroppedRequest));
#endif""",
        ),
        (
            """  if (result == RegistrationResult::kSuccess) {
    it->second.camera->StartProducingFrames();
  } else {""",
            """  if (result == RegistrationResult::kSuccess) {
#if !defined(CONTENT_WITHOUT_INTERNAL_PAGES)
    it->second.camera->StartProducingFrames();
#endif
  } else {""",
        ),
    ],
)
print("[OK] Updated content/browser/webrtc/mock_capture_device_controller.cc")

edit_exact(
    SRC / "components/network_session_configurator/browser/network_session_configurator.cc",
    [
        (
            """void SetQuicFlags(const VariationParameters& quic_trial_params) {
  std::string flags_list =
      GetVariationParam(quic_trial_params, "set_quic_flags");
  for (const auto& flag : base::SplitString(
           flags_list, ",", base::TRIM_WHITESPACE, base::SPLIT_WANT_ALL)) {
    std::vector<std::string> tokens = base::SplitString(
        flag, "=", base::TRIM_WHITESPACE, base::SPLIT_WANT_ALL);
    if (tokens.size() != 2)
      continue;
    net::SetQuicFlagByName(tokens[0], tokens[1]);
  }
}""",
            """void SetQuicFlags(const VariationParameters& /*quic_trial_params*/) {}""",
        ),
    ],
)
print("[OK] Updated components/network_session_configurator/browser/network_session_configurator.cc")
