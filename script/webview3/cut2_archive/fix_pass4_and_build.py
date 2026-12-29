import os, re, subprocess as sp, sys

src = "D:/Github/electron/dist/cr161/src"

def rep(rel, fn):
    p = os.path.join(src, rel)
    raw = open(p, "rb").read()
    nl = b"\r\n" if b"\r\n" in raw else b"\n"
    old_t = raw.decode("utf-8").replace("\r\n", "\n")
    new_t = fn(old_t)
    assert new_t != old_t, f"No change in {rel}"
    open(p + ".tmp_p4", "wb").write(new_t.encode("utf-8").replace(b"\n", nl))
    os.replace(p + ".tmp_p4", p)
    print("Fixed:", rel, flush=True)

# 1. net/http/http_cache.cc: base::PickleIterator
rep(
    "net/http/http_cache.cc",
    lambda t: t.replace(
        '#include "base/numerics/safe_conversions.h"\n',
        '#include "base/numerics/safe_conversions.h"\n#include "base/pickle.h"\n',
        1,
    ),
)

# 2. gpu/command_buffer/service/graphite_precompile.cc: complete PrecompileContext
rep(
    "gpu/command_buffer/service/graphite_precompile.cc",
    lambda t: t.replace(
        '#include "gpu/command_buffer/service/graphite_precompile.h"\n',
        '#include "gpu/command_buffer/service/graphite_precompile.h"\n\n#include "third_party/skia/include/gpu/graphite/PrecompileContext.h"\n',
        1,
    ),
)

# 3. gpu/command_buffer/service/graphite_shared_context.cc: unreachable code after return
def fix_graphite_sc(t):
    t = t.replace(
        "  // WebView3 F7: Graphite disabled in production builds; Ganesh D3D only.\n"
        "  return nullptr;\n"
        "  AutoLock auto_lock(this);\n"
        "  return graphite_context_->makeRecorder(options);\n",
        "  // WebView3 F7: Graphite disabled in production builds; Ganesh D3D only.\n"
        "  (void)options;\n"
        "  return nullptr;\n",
        1,
    )
    t = t.replace(
        "std::unique_ptr<skgpu::graphite::PrecompileContext>\n"
        "GraphiteSharedContext::makePrecompileContext() {\n"
        "  return nullptr;\n"
        "  AutoLock auto_lock(this);\n"
        "  return graphite_context_->makePrecompileContext();\n"
        "}",
        "std::unique_ptr<skgpu::graphite::PrecompileContext>\n"
        "GraphiteSharedContext::makePrecompileContext() {\n"
        "  return nullptr;\n"
        "}",
        1,
    )
    t = re.sub(
        r"(bool GraphiteSharedContext::insertRecording\(\n    const skgpu::graphite::InsertRecordingInfo& info\) \{\n  return false;\n)  AutoLock auto_lock\(this\);[\s\S]*?  return true;\n\}",
        "bool GraphiteSharedContext::insertRecording(\n    const skgpu::graphite::InsertRecordingInfo& info) {\n  (void)info;\n  return false;\n}",
        t,
        count=1,
    )
    return t

rep("gpu/command_buffer/service/graphite_shared_context.cc", fix_graphite_sc)

# 4. components/viz/common/resources/peak_gpu_memory_callback.cc: unused anonymous namespace
rep(
    "components/viz/common/resources/peak_gpu_memory_callback.cc",
    lambda t: re.sub(
        r"namespace \{\n[\s\S]*?\}  // namespace\n\n",
        "",
        t,
        count=1,
    ),
)

# 5. gpu/command_buffer/service/shared_context_state.cc: dead Graphite helpers + unreachable tail
def fix_shared_context_state(t):
    t = re.sub(
        r"void ReportPipelineCacheStats\([\s\S]*?return context->makeRecorder\(options\);\n\}\n\n",
        "",
        t,
        count=1,
    )
    t = re.sub(
        r"(bool SharedContextState::InitializeGraphite\(\n"
        r"    const GpuPreferences& gpu_preferences,\n"
        r"    const GpuDriverBugWorkarounds& workarounds,\n"
        r"    GpuProcessShmCount\* use_shader_cache_shm_count\) \{\n"
        r"  // WebView3 F7:[^\n]*\n"
        r"  return false;\n)"
        r"  gpu::GraphiteSharedContext\* graphite_shared_context = nullptr;[\s\S]*?  return true;\n\}",
        r"\1}",
        t,
        count=1,
    )
    return t

rep("gpu/command_buffer/service/shared_context_state.cc", fix_shared_context_state)

# 6. media/capabilities/webrtc_video_stats_db_impl.cc: std::nullopt
rep(
    "media/capabilities/webrtc_video_stats_db_impl.cc",
    lambda t: t.replace(
        "std::move(get_stats_cb).Run(true, nullptr);",
        "std::move(get_stats_cb).Run(true, std::nullopt);",
    ),
)

# 7. cc/metrics/compositor_timing_history.h: remove event_metrics.h
rep(
    "cc/metrics/compositor_timing_history.h",
    lambda t: t.replace('#include "cc/metrics/event_metrics.h"\n', "", 1),
)

# 8. cc/trees/layer_tree_host.cc: remove heads_up_display_layer_impl.h
rep(
    "cc/trees/layer_tree_host.cc",
    lambda t: t.replace('#include "cc/layers/heads_up_display_layer_impl.h"\n', "", 1),
)

# 9. cc/trees/layer_tree_host_impl.h: CalculateRenderPasses 1-arg signature
rep(
    "cc/trees/layer_tree_host_impl.h",
    lambda t: t.replace(
        "  DrawResult CalculateRenderPasses(FrameData* frame,\n"
        "                                   bool expects_to_draw = false);",
        "  DrawResult CalculateRenderPasses(FrameData* frame);",
        1,
    ),
)

# 10. cc/animation/scroll_timeline.cc: complete cc::Animation
rep(
    "cc/animation/scroll_timeline.cc",
    lambda t: t.replace(
        '#include "cc/animation/animation_id_provider.h"\n',
        '#include "cc/animation/animation.h"\n#include "cc/animation/animation_id_provider.h"\n',
        1,
    ),
)

# 11. cc/animation/animation_host.cc: remove ToAnimationWorkletMutationState + include property_tree.h
def fix_animation_host(t):
    t = t.replace(
        '#include "cc/paint/deferred_values.h"\n',
        '#include "cc/paint/deferred_values.h"\n#include "cc/trees/property_tree.h"\n',
        1,
    )
    t = re.sub(
        r"AnimationWorkletMutationState ToAnimationWorkletMutationState\([\s\S]*?\n\}\n\n",
        "",
        t,
        count=1,
    )
    return t

rep("cc/animation/animation_host.cc", fix_animation_host)

# 12. third_party/blink/renderer/platform/animation/compositor_animation.h: remove worklet_animation.h
rep(
    "third_party/blink/renderer/platform/animation/compositor_animation.h",
    lambda t: t.replace('#include "cc/animation/worklet_animation.h"\n', "", 1),
)

# 13. dedicated_or_shared_worker_global_scope_context_impl.h: complete net::SiteForCookies
rep(
    "third_party/blink/renderer/platform/loader/fetch/url_loader/dedicated_or_shared_worker_global_scope_context_impl.h",
    lambda t: t.replace(
        '#include "mojo/public/cpp/bindings/shared_remote.h"\n',
        '#include "mojo/public/cpp/bindings/shared_remote.h"\n#include "net/cookies/site_for_cookies.h"\n',
        1,
    ),
)

# 14 & 15. memory_cache.h & memory_cache.cc: remove MemoryCacheDumpClient + include wtf.h
def fix_memory_cache_h(t):
    t = t.replace(
        '#include "third_party/blink/renderer/platform/wtf/vector.h"\n',
        '#include "third_party/blink/renderer/platform/wtf/vector.h"\n#include "third_party/blink/renderer/platform/wtf/wtf.h"\n',
        1,
    )
    t = t.replace(
        "class PLATFORM_EXPORT MemoryCache final : public GarbageCollected<MemoryCache>,\n"
        "                                          public MemoryCacheDumpClient,\n"
        "                                          public base::MemoryConsumer {",
        "class PLATFORM_EXPORT MemoryCache final : public GarbageCollected<MemoryCache>,\n"
        "                                          public base::MemoryConsumer {",
        1,
    )
    t = t.replace("  void Trace(Visitor*) const override;\n", "  void Trace(Visitor*) const;\n", 1)
    t = t.replace(
        "  // Take memory usage snapshot for tracing.\n"
        "  bool OnMemoryDump(WebMemoryDumpLevelOfDetail, WebProcessMemoryDump*) override;\n\n",
        "",
        1,
    )
    return t

rep("third_party/blink/renderer/platform/loader/fetch/memory_cache.h", fix_memory_cache_h)

def fix_memory_cache_cc(t):
    t = t.replace("  MemoryCacheDumpProvider::Instance()->SetMemoryCache(this);\n", "", 1)
    t = t.replace("  MemoryCacheDumpClient::Trace(visitor);\n", "", 1)
    t = re.sub(
        r"bool MemoryCache::OnMemoryDump\(WebMemoryDumpLevelOfDetail level_of_detail,\n[\s\S]*?  return true;\n\}\n",
        "",
        t,
        count=1,
    )
    return t

rep("third_party/blink/renderer/platform/loader/fetch/memory_cache.cc", fix_memory_cache_cc)

# 16. resource_request_sender.h: net::LoadTimingInfo
rep(
    "third_party/blink/renderer/platform/loader/fetch/url_loader/resource_request_sender.h",
    lambda t: t.replace(
        '#include "net/base/host_port_pair.h"\n',
        '#include "net/base/host_port_pair.h"\n#include "net/base/load_timing_info.h"\n',
        1,
    ),
)

# 17. main_thread_task_queue.cc: remove SetTaskExecutionTraceLogger
rep(
    "third_party/blink/renderer/platform/scheduler/main_thread/main_thread_task_queue.cc",
    lambda t: t.replace(
        "    task_queue_->SetTaskExecutionTraceLogger(base::BindRepeating(\n"
        "        &MainThreadTaskQueue::LogTaskExecution, base::Unretained(this)));\n",
        "",
        1,
    ),
)

# 18 & 19. services/viz/public/cpp/gpu/context_provider_command_buffer.{h,cc}: remove GLES2TraceImplementation
rep(
    "services/viz/public/cpp/gpu/context_provider_command_buffer.h",
    lambda t: t.replace(
        "  // Points to gles2_impl_.\n"
        "  std::unique_ptr<gpu::gles2::GLES2TraceImplementation> trace_impl_;\n",
        "",
        1,
    ),
)

def fix_cpcb_cc(t):
    t = t.replace('#include "gpu/command_buffer/client/gles2_trace_implementation.h"\n', "", 1)
    t = re.sub(
        r"    if \(base::CommandLine::ForCurrentProcess\(\)->HasSwitch\(\n"
        r"            switches::kEnableGpuClientTracing\)\) \{[\s\S]*?      gl = trace_impl_\.get\(\);\n    \}\n\n",
        "",
        t,
        count=1,
    )
    t = t.replace(
        "  if (trace_impl_) {\n    return trace_impl_.get();\n  }\n",
        "",
        1,
    )
    return t

rep("services/viz/public/cpp/gpu/context_provider_command_buffer.cc", fix_cpcb_cc)

# 20. widget_base.cc: remove deleted EventMetrics nullptr arg
rep(
    "third_party/blink/renderer/platform/widget/widget_base.cc",
    lambda t: t.replace(
        "mojom::blink::InputEventResultState::kNotConsumed, attribution, nullptr,\n"
        "      HandledEventCallback(), !uses_input_handler);",
        "mojom::blink::InputEventResultState::kNotConsumed, attribution,\n"
        "      HandledEventCallback(), !uses_input_handler);",
        1,
    ),
)

# 21. subresource_integrity.cc: remove unused IsHashingAlgorithm
rep(
    "third_party/blink/renderer/platform/loader/subresource_integrity.cc",
    lambda t: re.sub(
        r"static bool IsHashingAlgorithm\(IntegrityAlgorithm alg\) \{[\s\S]*?\n\}\n\n",
        "",
        t,
        count=1,
    ),
)

# 22. widget_input_handler_manager.cc: remove deleted EventMetrics nullptr arg
rep(
    "third_party/blink/renderer/platform/widget/input/widget_input_handler_manager.cc",
    lambda t: t.replace(
        "  input_handler_proxy_->HandleInputEventWithLatencyInfo(\n"
        "      std::move(event), nullptr, base::DoNothing());",
        "  input_handler_proxy_->HandleInputEventWithLatencyInfo(\n"
        "      std::move(event), base::DoNothing());",
        1,
    ),
)

# 23. third_party/blink/renderer/platform/exported/platform.cc: wtf.h + remove MemoryCacheDumpProvider
def fix_platform_cc(t):
    t = t.replace(
        '#include "third_party/blink/renderer/platform/heap/thread_state.h"\n',
        '#include "third_party/blink/renderer/platform/heap/thread_state.h"\n#include "third_party/blink/renderer/platform/wtf/wtf.h"\n',
        1,
    )
    t = t.replace(
        "  base::trace_event::MemoryDumpManager::GetInstance()->RegisterDumpProvider(\n"
        '      MemoryCacheDumpProvider::Instance(), "MemoryCache",\n'
        "      base::SingleThreadTaskRunner::GetCurrentDefault());\n",
        "",
        1,
    )
    return t

rep("third_party/blink/renderer/platform/exported/platform.cc", fix_platform_cc)

# 24. bitmap_image.cc: remove unused HasVisibleImageSize
rep(
    "third_party/blink/renderer/platform/graphics/bitmap_image.cc",
    lambda t: t.replace(
        "static inline bool HasVisibleImageSize(gfx::Size size) {\n"
        "  return (size.width() > 1 || size.height() > 1);\n"
        "}\n\n",
        "",
        1,
    ),
)

# 25. input_handler_proxy.cc: drop unused result
rep(
    "third_party/blink/renderer/platform/widget/input/input_handler_proxy.cc",
    lambda t: t.replace(
        "  cc::InputHandlerScrollEndResult result =\n"
        "      InputHandlerScrollEnd(scroll_delta_vector);",
        "  InputHandlerScrollEnd(scroll_delta_vector);",
        1,
    ),
)

# 26. client_hints_preferences.cc: complete GURL
rep(
    "third_party/blink/renderer/platform/loader/fetch/client_hints_preferences.cc",
    lambda t: t.replace(
        '#include "url/origin.h"\n',
        '#include "url/gurl.h"\n#include "url/origin.h"\n',
        1,
    ),
)

# 27. video_frame_submitter.cc: remove .was_decoded_with_end_time
rep(
    "third_party/blink/renderer/platform/graphics/video_frame_submitter.cc",
    lambda t: t.replace(
        "            .was_decoded_with_end_time =\n"
        "                video_frame->metadata().decode_end_time.has_value(),\n",
        "",
        1,
    ),
)

# 28. source_location.cc: non-const v8::Location
rep(
    "third_party/blink/renderer/platform/bindings/source_location.cc",
    lambda t: t.replace(
        "    const v8::Location location = v8_frame->GetLocation();",
        "    v8::Location location = v8_frame->GetLocation();",
        1,
    ),
)

# 29. image_resource_content.h & image_resource_info.h: WebURLRequest::Priority
rep(
    "third_party/blink/renderer/core/loader/resource/image_resource_content.h",
    lambda t: t.replace(
        '#include "third_party/blink/renderer/core/core_export.h"\n',
        '#include "third_party/blink/public/platform/web_url_request.h"\n#include "third_party/blink/renderer/core/core_export.h"\n',
        1,
    ),
)

rep(
    "third_party/blink/renderer/core/loader/resource/image_resource_info.h",
    lambda t: t.replace(
        '#include "third_party/blink/renderer/core/core_export.h"\n',
        '#include "third_party/blink/public/platform/web_url_request.h"\n#include "third_party/blink/renderer/core/core_export.h"\n',
        1,
    ),
)

# 30. animation_frame_timing_monitor.h: atomic_string_hash.h + viz::FrameTimingDetails
def fix_aftm_h(t):
    t = t.replace(
        '#include "third_party/blink/renderer/platform/wtf/text/atomic_string.h"\n',
        '#include "third_party/blink/renderer/platform/wtf/text/atomic_string.h"\n#include "third_party/blink/renderer/platform/wtf/text/atomic_string_hash.h"\n',
        1,
    )
    t = t.replace(
        "namespace base {\nclass TimeTicks;\n}\n",
        "namespace base {\nclass TimeTicks;\n}\n\nnamespace viz {\nclass FrameTimingDetails;\n}\n",
        1,
    )
    return t

rep("third_party/blink/renderer/core/frame/animation_frame_timing_monitor.h", fix_aftm_h)

# 31. web_settings_impl.cc: SetDNSPrefetchingEnabled no-op
rep(
    "third_party/blink/renderer/core/exported/web_settings_impl.cc",
    lambda t: t.replace(
        "void WebSettingsImpl::SetDNSPrefetchingEnabled(bool enabled) {\n"
        "  settings_->SetDNSPrefetchingEnabled(enabled);\n"
        "}",
        "void WebSettingsImpl::SetDNSPrefetchingEnabled(bool enabled) {\n"
        "  (void)enabled;\n"
        "}",
        1,
    ),
)

# 32. web_page_popup_impl.cc: 2-arg HandleInputEvent
rep(
    "third_party/blink/renderer/core/exported/web_page_popup_impl.cc",
    lambda t: t.replace(
        "  widget_base_->input_handler().HandleInputEvent(event, nullptr,\n"
        "                                                 base::DoNothing());",
        "  widget_base_->input_handler().HandleInputEvent(event, base::DoNothing());",
        1,
    ),
)

# 33. html_document_parser.cc: unused isolate & elapsed_time
def fix_html_doc_parser(t):
    t = t.replace("  v8::Isolate* isolate = document->GetAgent().isolate();\n", "", 1)
    t = t.replace(
        "  base::ElapsedTimer timer;\n"
        "  preloader_->TakeAndPreload(queued_preloads_);\n"
        "  base::TimeDelta elapsed_time = timer.Elapsed();\n",
        "  preloader_->TakeAndPreload(queued_preloads_);\n",
        1,
    )
    return t

rep("third_party/blink/renderer/core/html/parser/html_document_parser.cc", fix_html_doc_parser)

# 34. external_patch_loader.h & .cc: remove unused private fields
rep(
    "third_party/blink/renderer/core/html/parser/external_patch_loader.h",
    lambda t: t.replace(
        "  ParserContentPolicy content_policy_ = kAllowScriptingContent;\n"
        "  enum ReadyState { kWaitingForResource, kReady, kErrorOccurred };\n"
        "  ReadyState ready_state_ = kReady;\n",
        "",
        1,
    ),
)

rep(
    "third_party/blink/renderer/core/html/parser/external_patch_loader.cc",
    lambda t: t.replace(
        "      sanitizer_(sanitizer),\n"
        "      content_policy_(content_policy),\n"
        "      ready_state_(kErrorOccurred) {}",
        "      sanitizer_(sanitizer) {\n  (void)content_policy;\n}",
        1,
    ),
)

# 35. document.cc & preload_helper.cc: HTMLSlotElement + DNSPrefetch / LogDnsPrefetchAndPreconnect
def fix_document_cc(t):
    t = t.replace(
        '#include "third_party/blink/renderer/core/dom/document.h"\n',
        '#include "third_party/blink/renderer/core/dom/document.h"\n#include "third_party/blink/renderer/core/html/html_slot_element.h"\n',
        1,
    )
    t = re.sub(
        r"void Document::InitDNSPrefetch\(\) \{[\s\S]*?      is_dns_prefetch_enabled_ = false;\n  \}\n\}",
        "void Document::InitDNSPrefetch() {\n"
        "  have_explicitly_disabled_dns_prefetch_ = false;\n"
        "  is_dns_prefetch_enabled_ = false;\n"
        "}",
        t,
        count=1,
    )
    return t

rep("third_party/blink/renderer/core/dom/document.cc", fix_document_cc)

def fix_preload_helper_cc(t):
    t = re.sub(
        r"  if \(params\.rel\.IsDNSPrefetch\(\)\) \{[\s\S]*?      \}\n    \}\n  \}",
        "  (void)params;\n  (void)document;\n  (void)frame;\n  (void)caller;",
        t,
        count=1,
    )
    t = re.sub(
        r"    Settings\* settings = frame \? frame->GetSettings\(\) : nullptr;\n"
        r"    if \(settings && settings->GetLogDnsPrefetchAndPreconnect\(\)\) \{[\s\S]*?      \}\n    \}\n",
        "",
        t,
        count=1,
    )
    return t

rep("third_party/blink/renderer/core/loader/preload_helper.cc", fix_preload_helper_cc)

# 36. make_policy_helper.py & policy_helper.cc.tmpl: handle removed RuntimeEnabledFeatures cleanly
rep(
    "third_party/blink/renderer/build/scripts/make_policy_helper.py",
    lambda t: t.replace(
        "                    'runtime_to_permissions_policy_map': runtime_to_permissions_policy_map,\n",
        "                    'runtime_feature_names': {str(f['name']) for f in runtime_features},\n"
        "                    'runtime_to_permissions_policy_map': runtime_to_permissions_policy_map,\n",
        1,
    ),
)

rep(
    "third_party/blink/renderer/build/scripts/templates/policy_helper.cc.tmpl",
    lambda t: t.replace(
        "  if (RuntimeEnabledFeatures::{{runtime_feature_name}}Enabled()) {",
        "  {% if runtime_feature_name in runtime_feature_names %}if (RuntimeEnabledFeatures::{{runtime_feature_name}}Enabled()) {{% else %}if constexpr (false) {{% endif %}",
    ),
)

# 37. element.cc: remove unused HasLeftwardDirection & HasUpwardDirection
rep(
    "third_party/blink/renderer/core/dom/element.cc",
    lambda t: re.sub(
        r"bool HasLeftwardDirection\(const Element& element\) \{[\s\S]*?writing_direction\.BlockEnd\(\) == PhysicalDirection::kUp;\n\}\n\n",
        "",
        t,
        count=1,
    ),
)

# 38. mojo_interface_interceptor.h & mojo_interface_request_event.cc: AtomicString("interfacerequest")
rep(
    "third_party/blink/renderer/core/mojo/test/mojo_interface_interceptor.h",
    lambda t: t.replace(
        "  DEFINE_ATTRIBUTE_EVENT_LISTENER(interfacerequest, kInterfacerequest)",
        '  EventListener* oninterfacerequest() {\n'
        '    return GetAttributeEventListener(AtomicString("interfacerequest"));\n'
        '  }\n'
        '  void setOninterfacerequest(EventListener* listener) {\n'
        '    SetAttributeEventListener(AtomicString("interfacerequest"), listener);\n'
        '  }',
        1,
    ),
)

rep(
    "third_party/blink/renderer/core/mojo/test/mojo_interface_request_event.cc",
    lambda t: t.replace(
        "event_type_names::kInterfacerequest",
        'AtomicString("interfacerequest")',
        1,
    ),
)

# 39. ui/compositor/compositor.h: remove CompositorMetricsTrackerHost & saved_events_metrics_count_for_testing
def fix_compositor_h(t):
    t = t.replace(
        "      public viz::HostFrameSinkClient,\n"
        "      public CompositorMetricsTrackerHost {",
        "      public viz::HostFrameSinkClient {",
        1,
    )
    t = t.replace(
        "  size_t saved_events_metrics_count_for_testing() const {\n"
        "    return host_->saved_events_metrics_count_for_testing();\n"
        "  }\n",
        "",
        1,
    )
    return t

rep("ui/compositor/compositor.h", fix_compositor_h)

# 40. event_target.cc: empty AddedEventListener
rep(
    "third_party/blink/renderer/core/dom/events/event_target.cc",
    lambda t: t.replace(
        "void EventTarget::AddedEventListener(\n"
        "    const AtomicString& event_type,\n"
        "    RegisteredEventListener& registered_listener) {\n"
        "  const LocalDOMWindow* executing_window = ExecutingWindow();\n"
        "  Document* document =\n"
        "      executing_window ? executing_window->document() : nullptr;\n"
        "\n"
        "}",
        "void EventTarget::AddedEventListener(\n"
        "    const AtomicString& event_type,\n"
        "    RegisteredEventListener& registered_listener) {}",
        1,
    ),
)

# 41. measure_memory_controller.cc: remove unused IsDedicatedWorkerEntry
rep(
    "third_party/blink/renderer/core/timing/measure_memory/measure_memory_controller.cc",
    lambda t: re.sub(
        r"bool IsDedicatedWorkerEntry\(const WebMemoryBreakdownEntryPtr& breakdown_entry\) \{[\s\S]*?  return false;\n\}\n\n",
        "",
        t,
        count=1,
    ),
)

# 42. form_submission.cc: complete WebInputEvent
rep(
    "third_party/blink/renderer/core/loader/form_submission.cc",
    lambda t: t.replace(
        '#include "third_party/blink/public/common/security_context/insecure_request_policy.h"\n',
        '#include "third_party/blink/public/common/input/web_input_event.h"\n#include "third_party/blink/public/common/security_context/insecure_request_policy.h"\n',
        1,
    ),
)

print("All 42 Pass-4 edits applied cleanly!", flush=True)

env = dict(os.environ, PYTHONUTF8="1", DEPOT_TOOLS_UPDATE="0", DEPOT_TOOLS_WIN_TOOLCHAIN="0")
env["PATH"] = r"D:\Github\depot_tools;" + env.get("PATH", "")
siso = os.path.join(src, "third_party/siso/cipd/siso.exe")
lock = "D:/Github/electron/script/webview3/lock.py"

cmd = [
    sys.executable,
    lock,
    "build",
    "--",
    siso,
    "ninja",
    "-C",
    "out/WebView3Release",
    "-offline",
    "-local_jobs=12",
    "-k",
    "100",
    "electron",
    "electron:electron_dist_zip",
]
print("Running:", " ".join(cmd), flush=True)
r1 = sp.run(cmd, cwd=src, env=env)
sys.exit(r1.returncode)
