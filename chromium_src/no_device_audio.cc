// Copyright (c) 2026 Electron contributors.
// Use of this source code is governed by the MIT license.

#include "content/public/browser/audio_service.h"

#include <memory>
#include <optional>
#include <utility>

#include "base/functional/bind.h"
#include "base/location.h"
#include "base/no_destructor.h"
#include "base/task/sequenced_task_runner.h"
#include "content/public/browser/audio_service_info.h"
#include "media/audio/audio_system.h"

namespace content {
namespace {

// Device enumeration is asynchronous even when there is no audio backend.
// MediaStreamManager still needs a valid AudioSystem for camera-only calls.
class NoDevices final : public media::AudioSystem {
 public:
  void GetInputStreamParameters(const std::string&,
                                OnAudioParamsCallback cb) override {
    Reply(std::move(cb), std::optional<media::AudioParameters>());
  }
  void GetOutputStreamParameters(const std::string&,
                                 OnAudioParamsCallback cb) override {
    Reply(std::move(cb), std::optional<media::AudioParameters>());
  }
  void HasInputDevices(OnBoolCallback cb) override {
    Reply(std::move(cb), false);
  }
  void HasOutputDevices(OnBoolCallback cb) override {
    Reply(std::move(cb), false);
  }
  void GetDeviceDescriptions(bool, OnDeviceDescriptionsCallback cb) override {
    Reply(std::move(cb), media::AudioDeviceDescriptions());
  }
  void GetAssociatedOutputDeviceID(const std::string&,
                                   OnDeviceIdCallback cb) override {
    Reply(std::move(cb), std::optional<std::string>());
  }
  void GetInputDeviceInfo(const std::string&,
                          OnInputDeviceInfoCallback cb) override {
    Reply(std::move(cb), std::optional<media::AudioParameters>(),
          std::optional<std::string>());
  }

 private:
  template <typename Callback, typename... Args>
  static void Reply(Callback cb, Args... args) {
    base::SequencedTaskRunner::GetCurrentDefault()->PostTask(
        FROM_HERE, base::BindOnce(std::move(cb), std::move(args)...));
  }
};

// Drop unsupported pipes immediately. No service process, hardware monitor,
// device handles or simulated streams are created.
class UnavailableAudio final : public audio::mojom::AudioService {
 public:
  void BindSystemInfo(mojo::PendingReceiver<audio::mojom::SystemInfo>) override {}
  void BindDebugRecording(
      mojo::PendingReceiver<audio::mojom::DebugRecording>) override {}
  void BindStreamFactory(
      mojo::PendingReceiver<media::mojom::AudioStreamFactory>) override {}
  void BindDeviceNotifier(
      mojo::PendingReceiver<audio::mojom::DeviceNotifier>) override {}
  void BindLogFactoryManager(
      mojo::PendingReceiver<audio::mojom::LogFactoryManager>) override {}
  void BindTestingApi(mojo::PendingReceiver<audio::mojom::TestingApi>) override {}
  void BindMlModelManager(
      mojo::PendingReceiver<audio::mojom::MlModelManager>) override {}
};

audio::mojom::AudioService* g_override = nullptr;
}  // namespace

audio::mojom::AudioService& GetAudioService() {
  static base::NoDestructor<UnavailableAudio> service;
  if (g_override)
    return *g_override;
  return *service;
}

base::AutoReset<audio::mojom::AudioService*> OverrideAudioServiceForTesting(
    audio::mojom::AudioService* service) {
  return {&g_override, service};
}

void ResetAudioServiceForTesting() {}

std::unique_ptr<media::AudioSystem> CreateAudioSystemForAudioService() {
  return std::make_unique<NoDevices>();
}

AudioServiceStreamFactoryBinder GetAudioServiceStreamFactoryBinder() {
  return base::BindRepeating(
      [](mojo::PendingReceiver<media::mojom::AudioStreamFactory>) {});
}

void AddAudioServiceProcessObserver(AudioServiceProcessObserver*) {}
void RemoveAudioServiceProcessObserver(AudioServiceProcessObserver*) {}

base::ProcessId GetProcessIdForAudioService() {
  return base::kNullProcessId;
}

}  // namespace content
