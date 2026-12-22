// Copyright (c) 2026 Anthropic, PBC.
// Use of this source code is governed by the MIT license that can be
// found in the LICENSE file.

#ifndef ELECTRON_SHELL_BROWSER_WEBVIEW3_DISCARD_CONTROLLER_H_
#define ELECTRON_SHELL_BROWSER_WEBVIEW3_DISCARD_CONTROLLER_H_

#include <optional>
#include <string>
#include <string_view>
#include <vector>

#include "base/functional/callback_forward.h"
#include "base/memory/raw_ptr.h"
#include "base/memory/weak_ptr.h"
#include "base/time/time.h"
#include "base/timer/timer.h"
#include "content/public/browser/web_contents_observer.h"
#include "shell/browser/native_window_observer.h"
#include "third_party/skia/include/core/SkColor.h"

namespace base {
class Value;
}

namespace content {
class RenderFrameHost;
class WebContents;
}  // namespace content

namespace electron {

class NativeWindow;

// Ends the renderer process of a page nobody can see and loads the page again
// when it is needed: content::WebContents::Discard(), as in Chrome's memory
// saver, driven by the visibility of the owner window.
//
// webPreferences.discardWhenHidden sets the time a page has to be hidden for;
// --webview3-discard-hidden=SECONDS is the default for pages that do not. 0
// and no switch leave pages alone. Chrome's conditions for what may go
// (chrome/browser/performance_manager/policies/discard_eligibility_policy.cc)
// are in GetBlocker().
class DiscardController final : private content::WebContentsObserver,
                                private NativeWindowObserver {
 public:
  enum class Reason { kApi, kHidden };
  using DiscardCallback = base::OnceCallback<void(bool discarded)>;

  class Delegate {
   public:
    // Why the page has to stay for reasons this class cannot see. Empty if
    // there is none.
    virtual std::string_view GetDiscardBlocker() = 0;
    // Both run JavaScript, which may destroy the controller.
    virtual bool HasWillDiscardListener() = 0;
    virtual bool ConfirmDiscard(Reason reason, bool has_user_input) = 0;
    virtual void OnDiscarded(Reason reason) = 0;
    virtual void OnDiscardRefused(Reason reason, std::string_view why) = 0;
    // What to paint where the page was, until it has painted again.
    virtual void SetPlaceholderColor(std::optional<SkColor> color) = 0;

   protected:
    virtual ~Delegate() = default;
  };

  DiscardController(content::WebContents* web_contents, Delegate* delegate);
  ~DiscardController() override;

  DiscardController(const DiscardController&) = delete;
  DiscardController& operator=(const DiscardController&) = delete;

  // Whether |frame| belongs to the empty document a discard leaves behind.
  static bool IsDiscardedDocument(content::RenderFrameHost* frame);

  void SetOwnerWindow(NativeWindow* window);

  // Discards as soon as the page has been checked; false if it has to stay.
  void Discard(DiscardCallback callback);
  // Settles outstanding Discard() calls with false.
  void CancelCallbacks();

  // Whether the page is gone and nothing is loading it.
  bool IsDiscarded() const;
  // Whether the page is gone or being loaded again.
  bool IsAway() const { return IsDiscarded() || phase_ == Phase::kRestoring; }
  void Restore();
  // Runs |task| once the page is back, loading it if necessary. Only while
  // IsAway().
  void RunWhenBack(base::OnceClosure task);
  // The main process talked to the page: it is in use, so start counting anew.
  void OnActivity();
  // webContents.setPageFrozen() changed the page's state.
  void set_page_frozen(bool frozen) { page_frozen_ = frozen; }

  // The owner reports the outcome of beforeunload handlers, which is not for
  // the window if this returns true.
  bool OnBeforeUnloadFired(bool proceed);
  // A beforeunload handler wants to ask the user. Whether it is one that took
  // longer than content waits, which must not ask anything.
  bool TakeLateBeforeUnload();
  // The owner is about to run beforeunload handlers to close the window. If
  // this returns true they are busy here, and it happens afterwards.
  bool DeferClose();

  // The owner calls these before it emits the corresponding load events, which
  // have to be kept from the app while the empty document loads.
  bool SuppressLoadEvent();
  void OnLoadFinished();

  std::optional<SkColor> placeholder_color() const {
    return placeholder_color_;
  }

 private:
  enum class Phase {
    kLive,
    kChecking,    // Asking the page and the app.
    kDiscarding,  // Under way in the renderer.
    kDiscarded,
    kRestoring,  // Loading again.
  };

  // content::WebContentsObserver:
  void OnVisibilityChanged(content::Visibility visibility) override;
  void OnAudioStateChanged(bool audible) override;
  void DidStartNavigation(content::NavigationHandle* navigation) override;
  void DidFinishNavigation(content::NavigationHandle* navigation) override;
  void DidFirstVisuallyNonEmptyPaint() override;
  void WebContentsDestroyed() override;

  // NativeWindowObserver:
  void OnWindowShow() override;
  void OnWindowHide() override;
  void OnWindowMinimize() override;
  void OnWindowRestore() override;
  void OnWindowMaximize() override;
  void OnWindowEnterFullScreen() override;
  void OnWindowFocus() override;
  void OnWindowClosed() override;

  bool IsHidden();
  void UpdateVisibility();
  // Zero if the page must not go by itself.
  base::TimeDelta GetHiddenDelay();
  // Whether that time comes from the app rather than from the switch.
  bool IsDelaySetByApp();
  // Why the page has to stay, or empty. |may_load| leaves out that it is
  // loading.
  std::string_view GetBlocker(bool may_load);

  void ScheduleHiddenAttempt(base::TimeDelta delay);
  void OnHiddenLongEnough();
  void StartAttempt(Reason reason);
  void OnFrameAnswered(int probe, base::Value has_user_input);
  void OnProbeTimeout();
  void OnUserInputKnown();
  void RunBeforeUnload();
  void OnBeforeUnloadKnown(int probe, bool proceed);
  void OnBeforeUnloadTimeout();
  // Ends an attempt that must not go on. |retry| tries again later if the page
  // is still hidden then; otherwise it is left alone until it was shown.
  void Refuse(std::string_view why, bool retry);
  void StartDiscard();
  void OnDiscardTimeout();
  void FinishDiscard();
  void NotifyDiscarded();
  void NotifyRefused(Reason reason, const std::string& why);
  void StartRestoring();
  void RestoreNow();
  void RunDeferredTasks();
  void RunCallbacks(bool discarded);
  void SetPlaceholderColor(std::optional<SkColor> color);

  const raw_ptr<Delegate> delegate_;
  base::WeakPtr<NativeWindow> window_;

  Phase phase_ = Phase::kLive;
  Reason reason_ = Reason::kHidden;
  bool page_frozen_ = false;
  // Hidden pages that were never shown are left alone: apps use them as
  // workers, or load them ahead of time.
  bool was_shown_ = false;
  // The app or the page's own state said no; do not ask again until shown.
  bool declined_ = false;
  base::TimeTicks last_audible_;

  // State of the current attempt.
  int probe_ = 0;
  int pending_probes_ = 0;
  bool probe_failed_ = false;
  bool has_user_input_ = false;
  bool confirming_ = false;
  // An answer of the beforeunload handlers is due, even if the attempt is over.
  bool before_unload_pending_ = false;
  bool before_unload_late_ = false;
  bool close_requested_ = false;
  // The window waits for its own answer.
  bool closing_ = false;
  base::TimeTicks before_unload_start_;
  // Whether the load that brings the page back got as far as replacing it.
  bool reload_committed_ = false;
  std::vector<DiscardCallback> callbacks_;

  std::vector<base::OnceClosure> deferred_tasks_;
  std::optional<SkColor> placeholder_color_;

  base::OneShotTimer hidden_timer_;
  base::OneShotTimer attempt_timer_;
  base::WeakPtrFactory<DiscardController> weak_factory_{this};
};

}  // namespace electron

#endif  // ELECTRON_SHELL_BROWSER_WEBVIEW3_DISCARD_CONTROLLER_H_
