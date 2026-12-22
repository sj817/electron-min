// Copyright (c) 2026 Anthropic, PBC.
// Use of this source code is governed by the MIT license that can be
// found in the LICENSE file.

#include "shell/browser/webview3_discard_controller.h"

#include <algorithm>
#include <string>
#include <utility>

#include "base/command_line.h"
#include "base/feature_list.h"
#include "base/functional/bind.h"
#include "base/functional/callback_helpers.h"
#include "base/location.h"
#include "base/logging.h"
#include "base/strings/string_number_conversions.h"
#include "base/task/bind_post_task.h"
#include "base/values.h"
#include "content/browser/renderer_host/render_frame_host_impl.h"  // nogncheck
#include "content/browser/renderer_host/render_process_host_impl.h"  // nogncheck
#include "content/public/browser/browser_task_traits.h"
#include "content/public/browser/browser_thread.h"
#include "content/public/browser/devtools_agent_host.h"
#include "content/public/browser/navigation_controller.h"
#include "content/public/browser/navigation_entry.h"
#include "content/public/browser/navigation_handle.h"
#include "content/public/browser/visibility.h"
#include "content/public/browser/web_contents.h"
#include "content/public/browser/web_contents_capability_type.h"
#include "content/public/common/content_features.h"
#include "content/public/common/isolated_world_ids.h"
#include "mojo/public/cpp/bindings/callback_helpers.h"
#include "shell/browser/native_window.h"
#include "shell/browser/web_contents_preferences.h"
#include "third_party/blink/public/common/scheduler/web_scheduler_tracked_feature.h"
#include "third_party/blink/public/mojom/frame/sudden_termination_disabler_type.mojom-shared.h"
#include "third_party/blink/public/mojom/frame/user_activation_notification_type.mojom-shared.h"
#include "url/url_constants.h"

namespace electron {

namespace {

constexpr char kDiscardHiddenSwitch[] = "webview3-discard-hidden";
// webPreferences.discardWhenHidden: true, without a time in the switch.
constexpr base::TimeDelta kDefaultDelay = base::Seconds(60);
// How long a page that could not go keeps its process before the next try.
constexpr base::TimeDelta kRetryDelay = base::Seconds(60);
// Playback pauses between tracks; Chrome waits as long.
constexpr base::TimeDelta kAudioProtection = base::Seconds(60);
constexpr base::TimeDelta kProbeTimeout = base::Seconds(5);
// content stops waiting for beforeunload handlers after this time and lets the
// page go (kUnloadTimeout in render_frame_host_impl.cc).
constexpr base::TimeDelta kBeforeUnloadTimeout = base::Milliseconds(500);
// Until when one that wants to ask the user is taken to be such a handler.
constexpr base::TimeDelta kLateBeforeUnload = base::Seconds(30);
constexpr base::TimeDelta kDiscardTimeout = base::Seconds(10);

// Whether the user typed or changed something since the document loaded.
// Restoring session history brings back plain form fields only, and nothing
// that scripts keep elsewhere.
constexpr char16_t kUserInputProbe[] =
    uR"((() => {
      try {
        return document.queryCommandEnabled('undo') ||
               !!document.querySelector(':user-valid, :user-invalid');
      } catch {
        return false;  // Not an HTML document.
      }
    })())";

base::TimeDelta GetSwitchDelay() {
  static const base::TimeDelta delay = [] {
    double seconds = 0;
    base::StringToDouble(
        base::CommandLine::ForCurrentProcess()->GetSwitchValueASCII(
            kDiscardHiddenSwitch),
        &seconds);
    return base::Seconds(std::max(seconds, 0.0));
  }();
  return delay;
}

void PostTask(base::OnceClosure task) {
  content::GetUIThreadTaskRunner({})->PostTask(FROM_HERE, std::move(task));
}

content::RenderFrameHostImpl* ToImpl(content::RenderFrameHost* frame) {
  return static_cast<content::RenderFrameHostImpl*>(frame);
}

}  // namespace

DiscardController::DiscardController(content::WebContents* web_contents,
                                     Delegate* delegate)
    : content::WebContentsObserver(web_contents), delegate_(delegate) {}

DiscardController::~DiscardController() {
  if (window_)
    window_->RemoveObserver(this);
}

// static
bool DiscardController::IsDiscardedDocument(content::RenderFrameHost* frame) {
  return ToImpl(frame)
      ->GetOutermostMainFrame()
      ->document_associated_data()
      .is_discarded();
}

void DiscardController::SetOwnerWindow(NativeWindow* window) {
  if (window != window_.get()) {
    if (window_)
      window_->RemoveObserver(this);
    window_ = window ? window->GetWeakPtr() : nullptr;
    if (window_)
      window_->AddObserver(this);
  }
  UpdateVisibility();
}

void DiscardController::Discard(DiscardCallback callback) {
  switch (phase_) {
    case Phase::kDiscarded:
      std::move(callback).Run(true);
      return;
    case Phase::kRestoring:
      std::move(callback).Run(false);
      return;
    case Phase::kChecking:
      reason_ = Reason::kApi;
      [[fallthrough]];
    case Phase::kDiscarding:
      callbacks_.push_back(std::move(callback));
      return;
    case Phase::kLive:
      callbacks_.push_back(std::move(callback));
      StartAttempt(Reason::kApi);
      return;
  }
}

void DiscardController::CancelCallbacks() {
  RunCallbacks(false);
}

bool DiscardController::IsDiscarded() const {
  return phase_ == Phase::kDiscarding || phase_ == Phase::kDiscarded;
}

// Loading can destroy objects that are on the stack of whatever noticed that
// the page is needed, so it gets a task of its own. content does the same when
// the page becomes visible; whichever runs second finds nothing left to do.
void DiscardController::Restore() {
  if (IsDiscarded()) {
    PostTask(base::BindOnce(&DiscardController::RestoreNow,
                            weak_factory_.GetWeakPtr()));
  }
}

void DiscardController::RestoreNow() {
  if (IsDiscarded() && web_contents())
    web_contents()->GetController().LoadIfNecessary();
}

void DiscardController::RunWhenBack(base::OnceClosure task) {
  DCHECK(IsAway());
  deferred_tasks_.push_back(std::move(task));
  Restore();
}

void DiscardController::RunDeferredTasks() {
  if (IsAway())
    return;
  std::vector<base::OnceClosure> tasks = std::exchange(deferred_tasks_, {});
  for (auto& task : tasks)
    std::move(task).Run();
}

void DiscardController::OnActivity() {
  if (hidden_timer_.IsRunning())
    hidden_timer_.Reset();
  if (phase_ == Phase::kChecking && reason_ == Reason::kHidden && !confirming_)
    Refuse("the main process sent it something", /*retry=*/true);
}

bool DiscardController::SuppressLoadEvent() {
  if (!IsDiscarded())
    return false;
  // A load without a navigation behind it is the empty document's.
  if (!web_contents()->GetController().GetPendingEntry())
    return true;
  StartRestoring();
  return false;
}

void DiscardController::StartRestoring() {
  if (!IsDiscarded())
    return;
  // The page may be wanted back before the old renderer has confirmed.
  FinishDiscard();
  phase_ = Phase::kRestoring;
  reload_committed_ = false;
}

void DiscardController::OnLoadFinished() {
  if (phase_ != Phase::kRestoring || !web_contents())
    return;
  if (!reload_committed_) {
    // The load was stopped before it replaced the empty document.
    web_contents()->GetController().SetNeedsReload();
    web_contents()->SetWasDiscarded(true);
    phase_ = Phase::kDiscarded;
    return;
  }
  phase_ = Phase::kLive;
  // After the event this belongs to: what its listeners send comes first, as
  // when the app started.
  PostTask(base::BindOnce(&DiscardController::RunDeferredTasks,
                          weak_factory_.GetWeakPtr()));
  UpdateVisibility();
}

void DiscardController::OnVisibilityChanged(content::Visibility visibility) {
  UpdateVisibility();
}

void DiscardController::OnAudioStateChanged(bool audible) {
  last_audible_ = base::TimeTicks::Now();
}

void DiscardController::DidStartNavigation(
    content::NavigationHandle* navigation) {
  if (navigation->IsInPrimaryMainFrame() && !navigation->IsSameDocument())
    StartRestoring();
}

void DiscardController::DidFinishNavigation(
    content::NavigationHandle* navigation) {
  if (navigation->IsInPrimaryMainFrame() && navigation->HasCommitted() &&
      !navigation->IsSameDocument()) {
    reload_committed_ = true;
    before_unload_pending_ = false;
    before_unload_late_ = false;
    closing_ = false;
    page_frozen_ = false;
    declined_ = false;
    UpdateVisibility();
  }
}

void DiscardController::DidFirstVisuallyNonEmptyPaint() {
  if (!IsDiscarded())
    SetPlaceholderColor(std::nullopt);
}

void DiscardController::WebContentsDestroyed() {
  hidden_timer_.Stop();
  attempt_timer_.Stop();
  weak_factory_.InvalidateWeakPtrs();
  phase_ = Phase::kLive;
}

void DiscardController::OnWindowShow() {
  UpdateVisibility();
}

void DiscardController::OnWindowHide() {
  UpdateVisibility();
}

void DiscardController::OnWindowMinimize() {
  UpdateVisibility();
}

void DiscardController::OnWindowRestore() {
  UpdateVisibility();
}

void DiscardController::OnWindowMaximize() {
  UpdateVisibility();
}

void DiscardController::OnWindowEnterFullScreen() {
  UpdateVisibility();
}

void DiscardController::OnWindowFocus() {
  UpdateVisibility();
}

void DiscardController::OnWindowClosed() {
  if (window_)
    window_->RemoveObserver(this);
  window_ = nullptr;
}

// Being covered by other windows does not count: it ends without notice, and
// the user would find the page missing.
bool DiscardController::IsHidden() {
  if (window_ && (!window_->IsVisible() || window_->IsMinimized()))
    return true;
  return web_contents()->GetVisibility() == content::Visibility::HIDDEN;
}

void DiscardController::UpdateVisibility() {
  if (!web_contents() || web_contents()->IsBeingDestroyed())
    return;
  if (IsHidden()) {
    ScheduleHiddenAttempt(GetHiddenDelay());
    return;
  }
  was_shown_ = true;
  declined_ = false;
  page_frozen_ = false;
  hidden_timer_.Stop();
  Restore();
}

bool DiscardController::IsDelaySetByApp() {
  const auto* prefs = WebContentsPreferences::From(web_contents());
  return prefs && !prefs->discard_when_hidden().is_none();
}

base::TimeDelta DiscardController::GetHiddenDelay() {
  if (!IsDelaySetByApp())
    return GetSwitchDelay();
  const base::Value& value =
      WebContentsPreferences::From(web_contents())->discard_when_hidden();
  if (value.is_int() || value.is_double())
    return base::Seconds(std::max(value.GetDouble(), 0.0));
  if (!value.is_bool() || !value.GetBool())
    return base::TimeDelta();
  return GetSwitchDelay().is_positive() ? GetSwitchDelay() : kDefaultDelay;
}

std::string_view DiscardController::GetBlocker(bool may_load) {
  content::WebContents* contents = web_contents();
  if (!contents || contents->IsBeingDestroyed() || closing_)
    return "it is being closed";
  if (!base::FeatureList::IsEnabled(features::kWebContentsDiscard))
    return "the WebContentsDiscard feature is disabled";
  if (!IsHidden())
    return "it is visible";

  content::RenderFrameHostImpl* main_frame =
      ToImpl(contents->GetPrimaryMainFrame());
  if (contents->IsCrashed() || !main_frame->IsRenderFrameLive())
    return "it has no renderer";
  content::NavigationController& controller = contents->GetController();
  if (!may_load &&
      (contents->IsLoading() || controller.GetPendingEntry() ||
       contents->HasUncommittedNavigationInPrimaryMainFrame())) {
    return "it is loading";
  }

  // What cannot be loaded again, or not without side effects.
  content::NavigationEntry* entry = controller.GetLastCommittedEntry();
  if (!entry || entry->IsInitialEntry())
    return "it has not loaded anything";
  const GURL& url = entry->GetURL();
  if (!url.is_valid() || url.SchemeIs(url::kAboutScheme) || url.SchemeIsBlob())
    return "its URL does not bring it back";
  if (entry->GetHasPostData())
    return "it is the result of a POST request";
  if (contents->GetContentsMimeType() == "application/pdf")
    return "PDF viewers do not keep their state";

  // What the user or a device would notice.
  if (contents->IsCurrentlyAudible())
    return "it is audible";
  if (reason_ == Reason::kHidden && !last_audible_.is_null() &&
      base::TimeTicks::Now() - last_audible_ < kAudioProtection) {
    return "it was audible a moment ago";
  }
  if (contents->IsBeingCaptured())
    return "it is being captured";
  if (contents->HasPictureInPictureVideo() ||
      contents->HasPictureInPictureDocument()) {
    return "it has a picture-in-picture window";
  }
  using Capability = content::WebContentsCapabilityType;
  for (const Capability capability :
       {Capability::kUSB, Capability::kBluetoothConnected,
        Capability::kBluetoothScanning, Capability::kHID, Capability::kSerial,
        Capability::kGeolocation}) {
    if (contents->IsCapabilityActive(capability))
      return "it is using a device";
  }

  if (content::DevToolsAgentHost::IsDebuggerAttached(contents))
    return "a debugger is attached";
  if (!contents->GetInnerWebContents().empty())
    return "it contains a <webview>";

  // The app opted in to losing connections and file handles if it set a time.
  const bool keep_connections =
      reason_ == Reason::kHidden && !IsDelaySetByApp();
  if (keep_connections && contents->HasFileSystemAccessHandles())
    return "it has access to local files";

  using Feature = blink::scheduler::WebSchedulerTrackedFeature;
  std::string_view blocker;
  main_frame->ForEachRenderFrameHost([&](content::RenderFrameHost* frame) {
    if (ToImpl(frame)->HasMediaStreams(
            content::RenderFrameHostImpl::kCapturingMediaStream)) {
      blocker = "it is recording";
    }
    const auto in_use = ToImpl(frame)->GetBackForwardCacheDisablingFeatures();
    if (in_use.Has(Feature::kWebRTC))
      blocker = "it has a WebRTC connection";
    if (keep_connections && (in_use.Has(Feature::kWebSocket) ||
                             in_use.Has(Feature::kWebTransport))) {
      blocker = "it has an open connection";
    }
  });
  if (!blocker.empty())
    return blocker;

  // Other users of the process keep it alive, so there would be nothing to
  // gain, and they would lose a worker or a window they can script.
  auto* process =
      static_cast<content::RenderProcessHostImpl*>(main_frame->GetProcess());
  if (process->worker_ref_count() > 0)
    return "its process runs a shared or service worker";
  process->ForEachRenderFrameHost([&](content::RenderFrameHost* frame) {
    auto* other = content::WebContents::FromRenderFrameHost(frame);
    if (other && other != contents &&
        other->GetVisibility() == content::Visibility::VISIBLE) {
      blocker = "it shares its process with a visible page";
    }
  });
  if (!blocker.empty())
    return blocker;

  return delegate_->GetDiscardBlocker();
}

void DiscardController::ScheduleHiddenAttempt(base::TimeDelta delay) {
  if (delay.is_positive() && phase_ == Phase::kLive && was_shown_ &&
      !declined_ && !hidden_timer_.IsRunning()) {
    hidden_timer_.Start(FROM_HERE, delay, this,
                        &DiscardController::OnHiddenLongEnough);
  }
}

void DiscardController::OnHiddenLongEnough() {
  if (phase_ == Phase::kLive)
    StartAttempt(Reason::kHidden);
}

void DiscardController::StartAttempt(Reason reason) {
  reason_ = reason;
  phase_ = Phase::kChecking;
  // The page still counts as loading when loadURL() resolves and in
  // 'did-finish-load', where apps are likely to call discard(). That ends in
  // the same task of the renderer, so before the page can answer.
  if (const std::string_view blocker = GetBlocker(/*may_load=*/true);
      !blocker.empty()) {
    Refuse(blocker, /*retry=*/true);
    return;
  }
  // Scripts do not run in a frozen page.
  if (page_frozen_)
    web_contents()->SetPageFrozen(false);

  ++probe_;
  has_user_input_ = false;
  probe_failed_ = false;
  // One answer comes from here, in a task of its own even if there is no frame
  // to ask: Discard() may have been called from inside content.
  pending_probes_ = 1;
  web_contents()->GetPrimaryMainFrame()->ForEachRenderFrameHost(
      [&](content::RenderFrameHost* frame) {
        if (!frame->IsRenderFrameLive())
          return;
        ++pending_probes_;
        frame->ExecuteJavaScriptInIsolatedWorld(
            kUserInputProbe,
            // The frame may go away instead, where the app must not get to run.
            mojo::WrapCallbackWithDefaultInvokeIfNotRun(
                base::BindPostTaskToCurrentDefault(
                    base::BindOnce(&DiscardController::OnFrameAnswered,
                                   weak_factory_.GetWeakPtr(), probe_)),
                base::Value()),
            content::ISOLATED_WORLD_ID_MAX);
      });
  attempt_timer_.Start(FROM_HERE, kProbeTimeout, this,
                       &DiscardController::OnProbeTimeout);
  PostTask(base::BindOnce(&DiscardController::OnFrameAnswered,
                          weak_factory_.GetWeakPtr(), probe_,
                          base::Value(false)));
}

void DiscardController::OnFrameAnswered(int probe, base::Value has_user_input) {
  if (probe != probe_ || phase_ != Phase::kChecking)
    return;
  if (!has_user_input.is_bool())
    probe_failed_ = true;
  else if (has_user_input.GetBool())
    has_user_input_ = true;
  if (--pending_probes_ == 0)
    OnUserInputKnown();
}

void DiscardController::OnProbeTimeout() {
  probe_failed_ = true;
  OnUserInputKnown();
}

void DiscardController::OnUserInputKnown() {
  attempt_timer_.Stop();
  ++probe_;
  if (const std::string_view blocker = GetBlocker(/*may_load=*/false);
      !blocker.empty()) {
    Refuse(blocker, /*retry=*/true);
    return;
  }
  if (reason_ == Reason::kHidden && probe_failed_) {
    Refuse("it did not answer", /*retry=*/true);
    return;
  }

  base::WeakPtr<DiscardController> self = weak_factory_.GetWeakPtr();
  if (reason_ == Reason::kHidden && has_user_input_) {
    // Without a listener nobody could save it.
    const bool has_listener = delegate_->HasWillDiscardListener();
    if (!self)
      return;
    if (!has_listener) {
      Refuse("it has user input", /*retry=*/false);
      return;
    }
  }

  confirming_ = true;
  const bool confirmed =
      delegate_->ConfirmDiscard(reason_, has_user_input_ || probe_failed_);
  if (!self)
    return;
  confirming_ = false;
  if (!confirmed) {
    Refuse("the app prevented it", /*retry=*/false);
    return;
  }
  // The listener may have done anything, such as showing the window.
  if (const std::string_view blocker = GetBlocker(/*may_load=*/false);
      !blocker.empty()) {
    Refuse(blocker, /*retry=*/true);
    return;
  }

  // Last, because a handler that does not object takes it that the page goes.
  bool has_handler = false;
  web_contents()->GetPrimaryMainFrame()->ForEachRenderFrameHost(
      [&](content::RenderFrameHost* frame) {
        has_handler =
            has_handler ||
            frame->GetSuddenTerminationDisablerState(
                blink::mojom::SuddenTerminationDisablerType::
                    kBeforeUnloadHandler);
      });
  if (has_handler)
    RunBeforeUnload();
  else
    StartDiscard();
}

// Handlers are common, but most of them only save or clean up something (Vue
// Router's saves the scroll position). content runs them in all frames and
// answers for one that wants to ask the user that he stays.
void DiscardController::RunBeforeUnload() {
  if (before_unload_pending_) {
    Refuse("its beforeunload handler has not answered yet", /*retry=*/true);
    return;
  }
  before_unload_pending_ = true;
  before_unload_late_ = false;
  before_unload_start_ = base::TimeTicks::Now();
  attempt_timer_.Start(FROM_HERE, kProbeTimeout, this,
                       &DiscardController::OnBeforeUnloadTimeout);
  // As when a window is closed. Handlers of pages that were never used have no
  // say otherwise.
  web_contents()->GetPrimaryMainFrame()->NotifyUserActivation(
      blink::mojom::UserActivationNotificationType::kInteraction);
  web_contents()->DispatchBeforeUnload(/*auto_cancel=*/true);
}

bool DiscardController::OnBeforeUnloadFired(bool proceed) {
  if (!std::exchange(before_unload_pending_, false)) {
    closing_ = false;
    return false;
  }
  // Set if the handlers are still running and may yet want to ask.
  before_unload_late_ =
      base::TimeTicks::Now() - before_unload_start_ >= kBeforeUnloadTimeout;
  if (phase_ == Phase::kChecking) {
    // content is in the middle of it.
    PostTask(base::BindOnce(&DiscardController::OnBeforeUnloadKnown,
                            weak_factory_.GetWeakPtr(), probe_, proceed));
  }
  return true;
}

void DiscardController::OnBeforeUnloadKnown(int probe, bool proceed) {
  if (probe != probe_ || phase_ != Phase::kChecking)
    return;
  attempt_timer_.Stop();
  if (close_requested_) {
    Refuse("it is being closed", /*retry=*/true);
  } else if (const std::string_view blocker = GetBlocker(/*may_load=*/false);
             !blocker.empty()) {
    Refuse(blocker, /*retry=*/true);
  } else if (before_unload_late_) {
    Refuse("its beforeunload handler did not answer", /*retry=*/true);
  } else if (!proceed) {
    Refuse("its beforeunload handler objects", /*retry=*/false);
  } else {
    StartDiscard();
  }
}

// content answers earlier, unless its hang monitor is off or the frame changed.
void DiscardController::OnBeforeUnloadTimeout() {
  before_unload_late_ = true;
  Refuse("its beforeunload handler did not answer", /*retry=*/true);
}

bool DiscardController::DeferClose() {
  before_unload_late_ = false;
  if (before_unload_pending_ && phase_ == Phase::kChecking) {
    close_requested_ = true;
    return true;
  }
  // Whatever answer comes now is for the window.
  before_unload_pending_ = false;
  closing_ = true;
  return false;
}

bool DiscardController::TakeLateBeforeUnload() {
  return std::exchange(before_unload_late_, false) &&
         base::TimeTicks::Now() - before_unload_start_ < kLateBeforeUnload;
}

void DiscardController::Refuse(std::string_view why, bool retry) {
  VLOG(1) << "Page not discarded: " << why;
  attempt_timer_.Stop();
  ++probe_;
  phase_ = Phase::kLive;
  PostTask(base::BindOnce(&DiscardController::NotifyRefused,
                          weak_factory_.GetWeakPtr(), reason_,
                          std::string(why)));
  if (std::exchange(close_requested_, false) && web_contents()) {
    closing_ = true;
    PostTask(base::BindOnce(&content::WebContents::DispatchBeforeUnload,
                            web_contents()->GetWeakPtr(),
                            /*auto_cancel=*/false));
  }
  if (web_contents() && !web_contents()->IsBeingDestroyed()) {
    if (page_frozen_ && IsHidden())
      web_contents()->SetPageFrozen(true);
    if (retry)
      ScheduleHiddenAttempt(std::max(GetHiddenDelay(), kRetryDelay));
    else if (reason_ == Reason::kHidden)
      declined_ = true;
    else
      UpdateVisibility();
  }
  RunCallbacks(false);
}

void DiscardController::StartDiscard() {
  phase_ = Phase::kDiscarding;
  page_frozen_ = false;
  hidden_timer_.Stop();

  const std::optional<SkColor> color = web_contents()->GetBackgroundColor();
  if (color && SkColorGetA(*color) == SK_AlphaOPAQUE)
    SetPlaceholderColor(color);

  attempt_timer_.Start(FROM_HERE, kDiscardTimeout, this,
                       &DiscardController::OnDiscardTimeout);
  // The renderer runs the page's pagehide and unload handlers, commits an
  // empty document and answers; content then ends the process, unless other
  // pages use it.
  base::WeakPtr<DiscardController> self = weak_factory_.GetWeakPtr();
  web_contents()->Discard(
      base::BindOnce(&DiscardController::FinishDiscard, self));
  if (self && phase_ == Phase::kDiscarding &&
      !web_contents()->WasDiscarded()) {
    SetPlaceholderColor(std::nullopt);
    Refuse("a navigation is about to commit", /*retry=*/true);
  }
}

// The page's main thread hangs. It is not coming back, so do not wait for it.
void DiscardController::OnDiscardTimeout() {
  if (phase_ != Phase::kDiscarding || !web_contents())
    return;
  web_contents()->GetPrimaryMainFrame()->GetProcess()->FastShutdownIfPossible(
      /*page_count=*/0u, /*skip_unload_handlers=*/true,
      /*ignore_workers=*/true, /*ignore_keep_alive=*/true,
      /*ignore_pending_reuse=*/false,
      /*use_outermost_main_frame_check=*/true);
}

void DiscardController::FinishDiscard() {
  if (phase_ != Phase::kDiscarding)
    return;
  attempt_timer_.Stop();
  phase_ = Phase::kDiscarded;
  // This can be called while content tears the frame down, where the app must
  // not get to run.
  PostTask(base::BindOnce(&DiscardController::NotifyDiscarded,
                          weak_factory_.GetWeakPtr()));
}

void DiscardController::NotifyRefused(Reason reason, const std::string& why) {
  delegate_->OnDiscardRefused(reason, why);
}

void DiscardController::NotifyDiscarded() {
  base::WeakPtr<DiscardController> self = weak_factory_.GetWeakPtr();
  RunCallbacks(true);
  if (self)
    delegate_->OnDiscarded(reason_);
}

void DiscardController::RunCallbacks(bool discarded) {
  std::vector<DiscardCallback> callbacks = std::exchange(callbacks_, {});
  for (auto& callback : callbacks)
    std::move(callback).Run(discarded);
}

void DiscardController::SetPlaceholderColor(std::optional<SkColor> color) {
  if (placeholder_color_ == color)
    return;
  placeholder_color_ = color;
  delegate_->SetPlaceholderColor(color);
}

}  // namespace electron
