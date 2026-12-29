import os
import re
import subprocess as sp
import sys

src = "D:/Github/electron/dist/cr161/src"


def rep(rel, fn):
    p = os.path.join(src, rel)
    raw = open(p, "rb").read()
    nl = b"\r\n" if b"\r\n" in raw else b"\n"
    old_t = raw.decode("utf-8").replace("\r\n", "\n")
    new_t = fn(old_t)
    assert new_t != old_t, f"No change in {rel}"
    open(p + ".tmp_p5", "wb").write(new_t.encode("utf-8").replace(b"\n", nl))
    os.replace(p + ".tmp_p5", p)
    print("Fixed:", rel, flush=True)


def write_whole(rel, text):
    p = os.path.join(src, rel)
    raw = open(p, "rb").read()
    nl = b"\r\n" if b"\r\n" in raw else b"\n"
    open(p + ".tmp_p5", "wb").write(text.replace("\r\n", "\n").encode("utf-8").replace(b"\n", nl))
    os.replace(p + ".tmp_p5", p)
    print("Rewrote:", rel, flush=True)


# 1. [Block 1] policy_helper.cc.tmpl: Jinja2 {{% token collision on lines 43 & 87
rep(
    "third_party/blink/renderer/build/scripts/templates/policy_helper.cc.tmpl",
    lambda t: t.replace(
        "Enabled()) {{% else %}if constexpr (false) {{% endif %}",
        "Enabled()) { {% else %}if constexpr (false) { {% endif %}",
    ),
)

# 2. [Block 2] graphite_shared_context.cc: unused private fields
rep(
    "gpu/command_buffer/service/graphite_shared_context.cc",
    lambda t: t.replace(
        "bool GraphiteSharedContext::insertRecording(\n"
        "    const skgpu::graphite::InsertRecordingInfo& info) {\n"
        "  (void)info;\n"
        "  return false;\n"
        "}",
        "bool GraphiteSharedContext::insertRecording(\n"
        "    const skgpu::graphite::InsertRecordingInfo& info) {\n"
        "  (void)info;\n"
        "  (void)max_pending_recordings_;\n"
        "  (void)max_pending_commands_;\n"
        "  return false;\n"
        "}",
        1,
    ),
)

# 3. [Block 3] compositor_animation.cc: ToWorkletAnimation removed
rep(
    "third_party/blink/renderer/platform/animation/compositor_animation.cc",
    lambda t: t.replace(
        "  cc::ToWorkletAnimation(animation_.get())->UpdatePlaybackRate(playback_rate);",
        "  (void)playback_rate;",
        1,
    ),
)

# 4. [Block 4] animation_trigger.cc: complete cc::AnimationHost
rep(
    "third_party/blink/renderer/core/animation/animation_trigger.cc",
    lambda t: t.replace(
        '#include "third_party/blink/renderer/core/animation/animation_trigger.h"\n',
        '#include "third_party/blink/renderer/core/animation/animation_trigger.h"\n\n#include "cc/animation/animation_host.h"\n',
        1,
    ),
)

# 5. [Block 5] filter_operation_resolver.cc: remove CountFilterUse
def fix_filter_op(t):
    t = t.replace(
        "      CountFilterUse(FilterOperation::OperationType::kReference,\n"
        "                     state.GetDocument());\n\n",
        "",
        1,
    )
    t = t.replace(
        "    CountFilterUse(operation_type, state.GetDocument());\n",
        "",
        1,
    )
    return t


rep("third_party/blink/renderer/core/css/resolver/filter_operation_resolver.cc", fix_filter_op)

# 6. [Block 6] fragment_builder.cc: unused GetSnapAxesForPropagatedSnapAreas
rep(
    "third_party/blink/renderer/core/layout/fragment_builder.cc",
    lambda t: re.sub(
        r"\nPhysicalAxes GetSnapAxesForPropagatedSnapAreas\([\s\S]*?\n\}\n",
        "\n",
        t,
        count=1,
    ),
)

# 7. [Block 7] v8_code_cache.cc: remove V8.ProduceCodeCacheMicroseconds histogram & timer
def fix_v8_code_cache(t):
    t = t.replace("      base::ElapsedTimer timer;\n", "", 1)
    t = t.replace(
        '        base::UmaHistogramMicrosecondsTimes("V8.ProduceCodeCacheMicroseconds",\n'
        "                                            timer.Elapsed());\n",
        "",
        1,
    )
    return t


rep("third_party/blink/renderer/bindings/core/v8/v8_code_cache.cc", fix_v8_code_cache)

# 8. [Block 8] trusted_types_util.cc: LegacyNullToEmptyString union getter name
def fix_trusted_types(t):
    t = t.replace(
        "String TrustedTypesCheckForHTML(const V8UnionStringLegacyNullToEmptyStringOrTrustedHTML* v,\n"
        "    const ExecutionContext*, const AtomicString&, const AtomicString&, ExceptionState&) {\n"
        "  return !v ? g_empty_string : (v->IsTrustedHTML() ? v->GetAsTrustedHTML()->toString() : v->GetAsString());\n"
        "}",
        "String TrustedTypesCheckForHTML(const V8UnionStringLegacyNullToEmptyStringOrTrustedHTML* v,\n"
        "    const ExecutionContext*, const AtomicString&, const AtomicString&, ExceptionState&) {\n"
        "  return !v ? g_empty_string : (v->IsTrustedHTML() ? v->GetAsTrustedHTML()->toString() : v->GetAsStringLegacyNullToEmptyString());\n"
        "}",
        1,
    )
    t = t.replace(
        "String TrustedTypesCheckForScript(const V8UnionStringLegacyNullToEmptyStringOrTrustedScript* v,\n"
        "    const ExecutionContext*, const AtomicString&, const AtomicString&, ExceptionState&) {\n"
        "  return !v ? g_empty_string : (v->IsTrustedScript() ? v->GetAsTrustedScript()->toString() : v->GetAsString());\n"
        "}",
        "String TrustedTypesCheckForScript(const V8UnionStringLegacyNullToEmptyStringOrTrustedScript* v,\n"
        "    const ExecutionContext*, const AtomicString&, const AtomicString&, ExceptionState&) {\n"
        "  return !v ? g_empty_string : (v->IsTrustedScript() ? v->GetAsTrustedScript()->toString() : v->GetAsStringLegacyNullToEmptyString());\n"
        "}",
        1,
    )
    t = t.replace(
        "std::tuple<String, FragmentParserOptions> TrustedTypesCheckForLegacyFragment(\n"
        "    const V8UnionStringLegacyNullToEmptyStringOrTrustedHTML* h,\n"
        "    const ExecutionContext*, const AtomicString&, const AtomicString&, bool, ExceptionState&) {\n"
        "  return {!h ? g_empty_string : (h->IsTrustedHTML() ? h->GetAsTrustedHTML()->toString() : h->GetAsString()), FragmentParserOptions()};\n"
        "}",
        "std::tuple<String, FragmentParserOptions> TrustedTypesCheckForLegacyFragment(\n"
        "    const V8UnionStringLegacyNullToEmptyStringOrTrustedHTML* h,\n"
        "    const ExecutionContext*, const AtomicString&, const AtomicString&, bool, ExceptionState&) {\n"
        "  return {!h ? g_empty_string : (h->IsTrustedHTML() ? h->GetAsTrustedHTML()->toString() : h->GetAsStringLegacyNullToEmptyString()), FragmentParserOptions()};\n"
        "}",
        1,
    )
    return t


rep("third_party/blink/renderer/core/trustedtypes/trusted_types_util.cc", fix_trusted_types)

# 9. [Blocks 9, 22, 23, 30, 31, 40, 44, 45, 48] web_frame_widget_impl.{h,cc}:
#    Move UnboundedSurfaceState::Trace out-of-line, drop dead if(false) SetUnboundedFrameSinkId, fix 2-arg HandleInputEvent
rep(
    "third_party/blink/renderer/core/frame/web_frame_widget_impl.h",
    lambda t: t.replace(
        "    void Trace(Visitor* visitor) const override {\n"
        "      visitor->Trace(widget_);\n"
        "      visitor->Trace(client_receiver_);\n"
        "      visitor->Trace(host_);\n"
        "      visitor->Trace(active_element_);\n"
        "      visitor->Trace(unbounded_element_resolver_);\n"
        "      ExecutionContextLifecycleObserver::Trace(visitor);\n"
        "    }",
        "    void Trace(Visitor* visitor) const override;",
        1,
    ),
)


def fix_web_frame_widget_cc(t):
    t = t.replace(
        "WebFrameWidgetImpl::UnboundedSurfaceState*\n"
        "WebFrameWidgetImpl::GetOrCreateUnboundedSurfaceState(",
        "void WebFrameWidgetImpl::UnboundedSurfaceState::Trace(Visitor* visitor) const {\n"
        "  visitor->Trace(widget_);\n"
        "  visitor->Trace(client_receiver_);\n"
        "  visitor->Trace(host_);\n"
        "  visitor->Trace(active_element_);\n"
        "  visitor->Trace(unbounded_element_resolver_);\n"
        "  ExecutionContextLifecycleObserver::Trace(visitor);\n"
        "}\n\n"
        "WebFrameWidgetImpl::UnboundedSurfaceState*\n"
        "WebFrameWidgetImpl::GetOrCreateUnboundedSurfaceState(",
        1,
    )
    t = re.sub(
        r"    if \(false\) \{\n[\s\S]*?    \} else \{\n",
        "    {\n",
        t,
        count=1,
    )
    t = t.replace(
        "  widget_base_->input_handler().HandleInputEvent(event, nullptr,\n"
        "                                                 std::move(callback));",
        "  widget_base_->input_handler().HandleInputEvent(event, std::move(callback));",
        1,
    )
    return t


rep("third_party/blink/renderer/core/frame/web_frame_widget_impl.cc", fix_web_frame_widget_cc)

# 10. [Block 10] document_style_environment_variables.cc: remove deleted link_parameter_* Trace
rep(
    "third_party/blink/renderer/core/css/document_style_environment_variables.cc",
    lambda t: t.replace(
        "  visitor->Trace(link_parameter_map_);\n"
        "  visitor->Trace(link_parameter_list_);\n",
        "",
        1,
    ),
)

# 11. [Block 11] dom_window.cc: unused execution_context
rep(
    "third_party/blink/renderer/core/frame/dom_window.cc",
    lambda t: t.replace(
        "  ExecutionContext* execution_context = nullptr;\n"
        "  if (auto* local_dom_window = DynamicTo<LocalDOMWindow>(this)) {\n"
        "    execution_context = local_dom_window->GetExecutionContext();\n"
        "  }\n\n",
        "",
        1,
    ),
)

# 12. [Block 12] css_selector_parser.cc: include web_feature.h for custom webkit pseudo validation & fix :visited walk
def fix_css_selector_parser(t):
    t = t.replace(
        '#include "third_party/blink/renderer/core/css/parser/css_selector_parser.h"\n',
        '#include "third_party/blink/renderer/core/css/parser/css_selector_parser.h"\n\n#include "third_party/blink/renderer/core/frame/web_feature.h"\n',
        1,
    )
    t = re.sub(
        r"static void RecordUsageAndDeprecationsOneSelector\([\s\S]*?void CSSSelectorParser::RecordUsageAndDeprecations\([\s\S]*?\n\}\n",
        "static void RecordUsageAndDeprecationsOneSelector(\n"
        "    const CSSSelector* selector,\n"
        "    bool* has_visited_pseudo) {\n"
        "  if (selector->GetPseudoType() == CSSSelector::kPseudoVisited &&\n"
        "      has_visited_pseudo) {\n"
        "    *has_visited_pseudo = true;\n"
        "  }\n"
        "  if (selector->SelectorList()) {\n"
        "    for (const CSSSelector* current = selector->SelectorList()->First();\n"
        "         current; current = current->NextSimpleSelector()) {\n"
        "      RecordUsageAndDeprecationsOneSelector(current, has_visited_pseudo);\n"
        "    }\n"
        "  }\n"
        "}\n\n"
        "void CSSSelectorParser::RecordUsageAndDeprecations(\n"
        "    const base::span<CSSSelector> selector_vector,\n"
        "    CSSNestingType /*nesting_type*/,\n"
        "    bool* has_visited_pseudo) {\n"
        "  if (!has_visited_pseudo || context_->Mode() == kUASheetMode) {\n"
        "    return;\n"
        "  }\n"
        "  for (const CSSSelector& current : selector_vector) {\n"
        "    RecordUsageAndDeprecationsOneSelector(&current, has_visited_pseudo);\n"
        "  }\n"
        "}\n",
        t,
        count=1,
    )
    return t


rep("third_party/blink/renderer/core/css/parser/css_selector_parser.cc", fix_css_selector_parser)

# 13. [Block 13] vtt_cue.cc: css_value_keywords.h
rep(
    "third_party/blink/renderer/core/html/track/vtt/vtt_cue.cc",
    lambda t: t.replace(
        '#include "third_party/blink/renderer/core/html/track/vtt/vtt_cue.h"\n',
        '#include "third_party/blink/renderer/core/html/track/vtt/vtt_cue.h"\n#include "third_party/blink/renderer/core/css_value_keywords.h"\n',
        1,
    ),
)

# 14. [Block 14] frame_client_hints_preferences_context.cc: silence unused frame_
rep(
    "third_party/blink/renderer/core/loader/frame_client_hints_preferences_context.cc",
    lambda t: t.replace(
        "    : frame_(frame) {}",
        "    : frame_(frame) { (void)frame_; }",
        1,
    ),
)

# 15. [Block 15] css_parser.cc: remove context->Count(unresolved_property)
rep(
    "third_party/blink/renderer/core/css/parser/css_parser.cc",
    lambda t: t.replace("    context->Count(unresolved_property);\n", "").replace(
        "  context->Count(unresolved_property);\n", ""
    ),
)

# 16. [Block 16] callback_invoke_helper.cc: script_promise.h & v8_microtasks_scope.h
rep(
    "third_party/blink/renderer/bindings/core/v8/callback_invoke_helper.cc",
    lambda t: t.replace(
        '#include "third_party/blink/renderer/bindings/core/v8/callback_invoke_helper.h"\n',
        '#include "third_party/blink/renderer/bindings/core/v8/callback_invoke_helper.h"\n\n'
        '#include "third_party/blink/renderer/bindings/core/v8/script_promise.h"\n'
        '#include "third_party/blink/renderer/bindings/core/v8/v8_microtasks_scope.h"\n',
        1,
    ),
)

# 17. [Block 17] mojo_interface_interceptor.cc: static AtomicString InterfaceName
rep(
    "third_party/blink/renderer/core/mojo/test/mojo_interface_interceptor.cc",
    lambda t: t.replace(
        "  return event_target_names::kMojoInterfaceInterceptor;",
        '  DEFINE_STATIC_LOCAL(const AtomicString, name, ("MojoInterfaceInterceptor"));\n  return name;',
        1,
    ),
)

# 18. [Block 18] message_port.cc: unused target_origin
rep(
    "third_party/blink/renderer/core/messaging/message_port.cc",
    lambda t: t.replace(
        "    const SecurityOrigin* target_origin = context->GetSecurityOrigin();\n",
        "",
        1,
    ),
)

# 19. [Block 19] css_parsing_utils.cc: unused IsNonZeroUserUnitsValue
rep(
    "third_party/blink/renderer/core/css/properties/css_parsing_utils.cc",
    lambda t: re.sub(
        r"\nnamespace \{\n\nbool IsNonZeroUserUnitsValue\([\s\S]*?\}  // namespace\n",
        "\n",
        t,
        count=1,
    ),
)

# 20. [Block 20] content_security_policy.cc: truncate 21 permissive-return stubs & strip 3 dead anon namespaces
def fix_csp(t):
    marker = "// WebView3: CSP disabled (permissive)"
    lines = t.splitlines()
    out = []
    i = 0
    trunc_count = 0
    while i < len(lines):
        l = lines[i]
        out.append(l)
        if marker in l:
            depth = 0
            j = i + 1
            while j < len(lines):
                s = lines[j]
                if "//" in s:
                    s = s[: s.index("//")]
                for ch in s:
                    if ch == "{":
                        depth += 1
                    elif ch == "}":
                        depth -= 1
                        if depth < 0:
                            break
                if depth < 0:
                    out.append("}")
                    trunc_count += 1
                    i = j
                    break
                j += 1
        i += 1
    assert trunc_count == 21, f"Expected 21 CSP truncations, got {trunc_count}"
    res = "\n".join(out) + "\n"
    res, n_ns = re.subn(r"\nnamespace \{\n[\s\S]*?\n\}  // namespace\n", "\n", res)
    assert n_ns == 3, f"Expected 3 CSP anon namespaces stripped, got {n_ns}"
    return res


rep("third_party/blink/renderer/core/frame/csp/content_security_policy.cc", fix_csp)

# 21. [Block 21] grid_item.cc: remove grid-lanes is_alignment_axis_reversed
def fix_grid_item(t):
    t = t.replace(
        "return is_alignment_axis_reversed ? AxisEdge::kEnd : AxisEdge::kStart;",
        "return AxisEdge::kStart;",
        1,
    )
    t = t.replace(
        "return is_alignment_axis_reversed ? AxisEdge::kStart : AxisEdge::kEnd;",
        "return AxisEdge::kEnd;",
        1,
    )
    return t


rep("third_party/blink/renderer/core/layout/grid/grid_item.cc", fix_grid_item)

# 22. [Block 24] xml_http_request.cc: unused window variable
rep(
    "third_party/blink/renderer/core/xmlhttprequest/xml_http_request.cc",
    lambda t: t.replace(
        "if (auto* window = DynamicTo<LocalDOMWindow>(GetExecutionContext())) {",
        "if (IsA<LocalDOMWindow>(GetExecutionContext())) {",
        1,
    ),
)

# 23. [Blocks 25, 27, 57] SingleThreadTaskRunner includes
for rel, hdr in [
    ("third_party/blink/renderer/core/clipboard/data_transfer_item.cc", "third_party/blink/renderer/core/clipboard/data_transfer_item.h"),
    ("third_party/blink/renderer/bindings/core/v8/script_promise_resolver.cc", "third_party/blink/renderer/bindings/core/v8/script_promise_resolver.h"),
    ("third_party/blink/renderer/modules/filesystem/dom_file_system.cc", "third_party/blink/renderer/modules/filesystem/dom_file_system.h"),
]:
    rep(
        rel,
        lambda t, h=hdr: t.replace(
            f'#include "{h}"\n',
            f'#include "{h}"\n\n#include "base/task/single_thread_task_runner.h"\n',
            1,
        ),
    )

# 24. [Block 26] at_rule_descriptor_parser.cc: remove context.Count
rep(
    "third_party/blink/renderer/core/css/parser/at_rule_descriptor_parser.cc",
    lambda t: t.replace("  context.Count(equivalent_property_id);\n", "", 1),
)

# 25. [Block 28] css_parser_impl.cc: unused lambda capture &string
rep(
    "third_party/blink/renderer/core/css/parser/css_parser_impl.cc",
    lambda t: t.replace(
        "[&style_sheet, &result, &string, allow_import_rules, context]",
        "[&style_sheet, &result, allow_import_rules, context]",
        1,
    ),
)

# 26. [Block 29] svg_image_chrome_client.cc: remove SetDidEncounterXSL
rep(
    "third_party/blink/renderer/core/svg/graphics/svg_image_chrome_client.cc",
    lambda t: t.replace(
        "\nvoid SVGImageChromeClient::SetDidEncounterXSL() {\n"
        "  if (image_) {\n"
        "    image_->SetDidEncounterXSL();\n"
        "  }\n"
        "}\n",
        "\n",
        1,
    ),
)

# 27. [Block 32] serialized_script_value.cc: 1-arg Entangle
rep(
    "third_party/blink/renderer/bindings/core/v8/serialization/serialized_script_value.cc",
    lambda t: t.replace(
        "local_port->Entangle(pipe.TakePort0(), nullptr);",
        "local_port->Entangle(pipe.TakePort0());",
        1,
    ),
)

# 28. [Block 33] model_context.cc: complete ScriptPromiseResolver & PendingWaitForToolsPromise
def fix_model_context(t):
    t = t.replace(
        '#include "third_party/blink/renderer/core/script_tools/model_context.h"\n',
        '#include "third_party/blink/renderer/core/script_tools/model_context.h"\n\n'
        '#include "third_party/blink/renderer/bindings/core/v8/script_promise_resolver.h"\n',
        1,
    )
    t = t.replace(
        "namespace blink {\n",
        "namespace blink {\n\n"
        "class ModelContext::PendingWaitForToolsPromise final\n"
        "    : public GarbageCollected<PendingWaitForToolsPromise> {\n"
        " public:\n"
        "  void Trace(Visitor*) const {}\n"
        "};\n",
        1,
    )
    return t


rep("third_party/blink/renderer/core/script_tools/model_context.cc", fix_model_context)

# 29. [Block 34] theme_painter.cc: remove unused IsMultipleFieldsTemporalInput
rep(
    "third_party/blink/renderer/core/paint/theme_painter.cc",
    lambda t: re.sub(
        r"\nnamespace \{\n\nbool IsMultipleFieldsTemporalInput\([\s\S]*?\}  // anonymous namespace\n",
        "\n",
        t,
        count=1,
    ),
)

# 30. [Block 35] frame_tree.cc: simplify GetName()
rep(
    "third_party/blink/renderer/core/page/frame_tree.cc",
    lambda t: re.sub(
        r"const AtomicString& FrameTree::GetName\(\) const \{[\s\S]*?  return name_;\n\}",
        "const AtomicString& FrameTree::GetName() const {\n  return name_;\n}",
        t,
        count=1,
    ),
)

# 31. [Block 36] style_invalidator.cc: element.IsFocused()
rep(
    "third_party/blink/renderer/core/css/invalidation/style_invalidator.cc",
    lambda t: t.replace("if (!IsFocused(element)) {", "if (!element.IsFocused()) {", 1),
)

# 32. [Block 37] vtt_cue_box.cc: silence unused original_percent_position_
rep(
    "third_party/blink/renderer/core/html/track/vtt/vtt_cue_box.cc",
    lambda t: t.replace(
        "void VTTCueBox::ApplyCSSProperties(const VTTDisplayParameters&) {}",
        "void VTTCueBox::ApplyCSSProperties(const VTTDisplayParameters&) { (void)original_percent_position_; }",
        1,
    ),
)

# 33. [Block 38 + proactive] WebInputEvent includes for CurrentInputEvent::Get()
for rel, hdr in [
    ("third_party/blink/renderer/core/loader/http_refresh_scheduler.cc", "third_party/blink/renderer/core/loader/http_refresh_scheduler.h"),
    ("third_party/blink/renderer/core/loader/navigation_policy.cc", "third_party/blink/renderer/core/loader/navigation_policy.h"),
    ("third_party/blink/renderer/core/html/forms/external_popup_menu.cc", "third_party/blink/renderer/core/html/forms/external_popup_menu.h"),
]:
    rep(
        rel,
        lambda t, h=hdr: t.replace(
            f'#include "{h}"\n',
            f'#include "{h}"\n\n#include "third_party/blink/public/common/input/web_input_event.h"\n',
            1,
        ),
    )

# 34. [Block 39] svg_graphics_element.cc: unused layout_object
rep(
    "third_party/blink/renderer/core/svg/svg_graphics_element.cc",
    lambda t: t.replace(
        "if (const auto* layout_object = GetLayoutObject()) {",
        "if (GetLayoutObject()) {",
        1,
    ),
)

# 35. [Block 41] preload_helper.cc: unused SendMessageToConsoleForPossiblyNullDocument
rep(
    "third_party/blink/renderer/core/loader/preload_helper.cc",
    lambda t: re.sub(
        r"\nvoid SendMessageToConsoleForPossiblyNullDocument\([\s\S]*?\n\}\n",
        "\n",
        t,
        count=1,
    ),
)

# 36. [Block 42] block_layout_algorithm_utils.cc: 1-arg ComputeContentAlignmentForBlock
rep(
    "third_party/blink/renderer/core/layout/block_layout_algorithm_utils.cc",
    lambda t: t.replace(
        "ComputeContentAlignmentForBlock(style, &builder.Node().GetDocument());",
        "ComputeContentAlignmentForBlock(style);",
        1,
    ),
)

# 37. [Block 43] script_controller.cc: unused IsTrivialScript
rep(
    "third_party/blink/renderer/bindings/core/v8/script_controller.cc",
    lambda t: re.sub(
        r"\nnamespace \{\nbool IsTrivialScript\([\s\S]*?\}  // namespace\n",
        "\n",
        t,
        count=1,
    ),
)

# 38. [Block 46] worker_thread.cc: remove DedicatedWorker histogram & timer
def fix_worker_thread(t):
    t = t.replace("  base::ElapsedTimer timer;\n", "", 1)
    t = re.sub(
        r"    // Record this only for the DedicatedWorker\.\n    if \(global_scope_creation_params->dedicated_worker_start_time\.has_value\(\)\) \{[\s\S]*?    \}\n",
        "",
        t,
        count=1,
    )
    return t


rep("third_party/blink/renderer/core/workers/worker_thread.cc", fix_worker_thread)

# 39. [Block 47] canvas_rendering_context.cc: empty RecordUMACanvasRenderingAPI
rep(
    "third_party/blink/renderer/core/html/canvas/canvas_rendering_context.cc",
    lambda t: re.sub(
        r"void CanvasRenderingContext::RecordUMACanvasRenderingAPI\(\) \{[\s\S]*?\n\}\n",
        "void CanvasRenderingContext::RecordUMACanvasRenderingAPI() {}\n",
        t,
        count=1,
    ),
)

# 40. [Block 49] performance_timing_for_reporting.cc: empty LCP reporting helper
rep(
    "third_party/blink/renderer/core/timing/performance_timing_for_reporting.cc",
    lambda t: re.sub(
        r"LargestContentfulPaintDetailsForReporting PerformanceTimingForReporting::\n"
        r"    PopulateLargestContentfulPaintDetailsForReporting\(\n"
        r"        const LargestContentfulPaintDetails& timing\) const \{[\s\S]*?\n\}\n",
        "LargestContentfulPaintDetailsForReporting PerformanceTimingForReporting::\n"
        "    PopulateLargestContentfulPaintDetailsForReporting(\n"
        "        const LargestContentfulPaintDetails& timing) const {\n"
        "  (void)timing;\n"
        "  return {};\n"
        "}\n",
        t,
        count=1,
    ),
)

# 41. [Block 50] animation_frame_timing_monitor.cc: complete LocalDOMWindow & LocalFrame
rep(
    "third_party/blink/renderer/core/frame/animation_frame_timing_monitor.cc",
    lambda t: t.replace(
        '#include "third_party/blink/renderer/core/frame/animation_frame_timing_monitor.h"\n',
        '#include "third_party/blink/renderer/core/frame/animation_frame_timing_monitor.h"\n\n'
        '#include "third_party/blink/renderer/core/frame/local_dom_window.h"\n'
        '#include "third_party/blink/renderer/core/frame/local_frame.h"\n',
        1,
    ),
)

# 42. [Block 51] local_dom_window.cc: remove unused IsRunningMicrotasks
rep(
    "third_party/blink/renderer/core/frame/local_dom_window.cc",
    lambda t: re.sub(
        r"bool IsRunningMicrotasks\(ScriptState\* script_state\) \{[\s\S]*?\n\}\n\n",
        "",
        t,
        count=1,
    ),
)

# 43. [Block 52] window_performance.cc: remove unused image_element in OnLargestContentfulPaintUpdated
rep(
    "third_party/blink/renderer/core/timing/window_performance.cc",
    lambda t: t.replace(
        "\n  Element* element = entry->element();\n"
        "  if (HTMLImageElement* image_element = DynamicTo<HTMLImageElement>(element)) {\n"
        "  }\n",
        "\n",
        1,
    ),
)

# 44. [Block 53] document_loader.cc: remove use_counter_.DidCommitLoad(frame_)
rep(
    "third_party/blink/renderer/core/loader/document_loader.cc",
    lambda t: t.replace(
        "  if (commit_reason_ != CommitReason::kInitialization)\n"
        "    use_counter_.DidCommitLoad(frame_);\n",
        "",
        1,
    ),
)

# 45. [Block 54] html_element.cc: empty OnRoleAttrChanged UseCounter body
rep(
    "third_party/blink/renderer/core/html/html_element.cc",
    lambda t: re.sub(
        r"void HTMLElement::OnRoleAttrChanged\(const AttributeModificationParams& params\) \{[\s\S]*?\n\}\n",
        "void HTMLElement::OnRoleAttrChanged(const AttributeModificationParams&) {}\n",
        t,
        count=1,
    ),
)

# 46. [Block 55] local_frame.cc: 2-arg ResolveVariable
rep(
    "third_party/blink/renderer/core/frame/local_frame.cc",
    lambda t: t.replace(
        "        {}, false /* record_metrics */));",
        "        {}));",
        1,
    ),
)

# 47. [Block 56] css_color_function_parser.cc: remove unused IsInGamutRec2020
rep(
    "third_party/blink/renderer/core/css/properties/css_color_function_parser.cc",
    lambda t: re.sub(
        r"\n// Returns true if, when converted to Rec2020 space[\s\S]*?bool IsInGamutRec2020\(Color color\) \{[\s\S]*?\n\}\n",
        "\n",
        t,
        count=1,
    ),
)

# 48. [Block 58] media_source.cc: include quota_exceeded_error.h
rep(
    "third_party/blink/renderer/modules/mediasource/media_source.cc",
    lambda t: t.replace(
        '#include "third_party/blink/renderer/core/dom/events/event.h"\n',
        '#include "third_party/blink/renderer/core/dom/events/event.h"\n'
        '#include "third_party/blink/renderer/core/dom/quota_exceeded_error.h"\n',
        1,
    ),
)

# 49. [Block 59] http_cache_data_remover.cc: remove unused NoVarySearchCache filter locals
rep(
    "services/network/http_cache_data_remover.cc",
    lambda t: re.sub(
        r"  // Store data from `url_filter` needed by ClearNoVarySearchCache\(\)[\s\S]*?    domains = base::flat_set<std::string>\(filter\.domains\.begin\(\),\n                                          filter\.domains\.end\(\)\);\n  \}\n\n",
        "",
        t,
        count=1,
    ),
)

# 50. [Block 60] websocket.cc: remove deleted throttling headers
rep(
    "services/network/websocket.cc",
    lambda t: t.replace(
        '#include "services/network/throttling/throttling_controller.h"\n'
        '#include "services/network/throttling/throttling_network_interceptor.h"\n',
        "",
        1,
    ),
)

# 51. [Block 61] network_service.cc: remove unused kRestrictedCookieManagerMetrics
rep(
    "services/network/network_service.cc",
    lambda t: t.replace(
        "BASE_FEATURE(kRestrictedCookieManagerMetrics, base::FEATURE_ENABLED_BY_DEFAULT);\n",
        "",
        1,
    ),
)

# 52. [Block 62] video_decode_stats_recorder.cc: remove unreachable code after return
rep(
    "media/mojo/services/video_decode_stats_recorder.cc",
    lambda t: re.sub(
        r"void VideoDecodeStatsRecorder::FinalizeRecord\(\) \{[\s\S]*?\n\}\n",
        "void VideoDecodeStatsRecorder::FinalizeRecord() {\n"
        "  (void)source_id_;\n"
        "  (void)is_top_frame_;\n"
        "  (void)player_id_;\n"
        "}\n",
        t,
        count=1,
    ),
)

# 53. [Block 63] event_source.cc: remove unused IsCorsUnsafeRequestHeaderByte
rep(
    "third_party/blink/renderer/modules/eventsource/event_source.cc",
    lambda t: re.sub(
        r"// https://fetch\.spec\.whatwg\.org/#cors-unsafe-request-header-byte\nbool IsCorsUnsafeRequestHeaderByte\(char c\) \{[\s\S]*?\n\}\n\n",
        "",
        t,
        count=1,
    ),
)

# 54. [Block 64] media_capabilities.cc: remove EME `access` arguments
def fix_media_capabilities(t):
    t = re.sub(
        r"  if \(access\) \{[\s\S]*?    use_hw_secure_codecs = access->UseHardwareSecureCodecs\(\);\n  \}\n\n",
        "",
        t,
        count=1,
    )
    t = t.replace(
        "  const int callback_id = InsertCallbackAndScheduleTimeout(\n"
        "      resolver, access, request_time);",
        "  const int callback_id = InsertCallbackAndScheduleTimeout(\n"
        "      resolver, request_time);",
        1,
    )
    t = t.replace(
        "  if (UseGpuFactoriesForPowerEfficient(execution_context, access)) {",
        "  if (UseGpuFactoriesForPowerEfficient(execution_context)) {",
        1,
    )
    t = t.replace(
        "      MakeGarbageCollected<MediaCapabilities::PendingCallbackState>(\n"
        "          resolver, access, request_time));",
        "      MakeGarbageCollected<MediaCapabilities::PendingCallbackState>(\n"
        "          resolver, request_time));",
        1,
    )
    return t


rep("third_party/blink/renderer/modules/media_capabilities/media_capabilities.cc", fix_media_capabilities)

# 55. [Block 65] websocket_interceptor.cc: silence unused net_log_source_id_
rep(
    "services/network/websocket_interceptor.cc",
    lambda t: t.replace(
        "    : net_log_source_id_(net_log_source_id), url_(url) {\n}",
        "    : net_log_source_id_(net_log_source_id), url_(url) {\n  (void)net_log_source_id_;\n}",
        1,
    ),
)

# 56. [Block 66] watch_time_recorder.cc: clean no-op stub avoiding -Wunreachable-code & -Wunused-*
write_whole(
    "media/mojo/services/watch_time_recorder.cc",
    """// Copyright 2017 The Chromium Authors
// Use of this source code is governed by a BSD-style license that can be
// found in the LICENSE file.

#include "media/mojo/services/watch_time_recorder.h"

#include <utility>

namespace media {

WatchTimeRecorder::WatchTimeUkmRecord::WatchTimeUkmRecord(
    mojom::SecondaryPlaybackPropertiesPtr properties)
    : secondary_properties(std::move(properties)) {}

WatchTimeRecorder::WatchTimeUkmRecord::WatchTimeUkmRecord(
    WatchTimeUkmRecord&& record) = default;

WatchTimeRecorder::WatchTimeUkmRecord::~WatchTimeUkmRecord() = default;

WatchTimeRecorder::WatchTimeRecorder(
    PictureInPictureEventsInfo::AutoPipReasonCallback auto_pip_reason_cb,
    mojom::PlaybackPropertiesPtr properties,
    ukm::SourceId source_id,
    bool is_top_frame,
    MediaPlayerUkmId player_id)
    : auto_pip_reason_cb_(std::move(auto_pip_reason_cb)),
      properties_(std::move(properties)),
      source_id_(source_id),
      is_top_frame_(is_top_frame),
      player_id_(player_id) {
  (void)source_id_;
  (void)is_top_frame_;
  (void)player_id_;
  (void)video_frames_decoded_;
  (void)video_frames_dropped_;
  (void)underflow_count_;
  (void)completed_underflow_count_;
  (void)pipeline_status_;
}

WatchTimeRecorder::~WatchTimeRecorder() = default;

void WatchTimeRecorder::RecordWatchTime(WatchTimeKey, base::TimeDelta) {}
void WatchTimeRecorder::FinalizeWatchTime(const std::vector<WatchTimeKey>&) {}
void WatchTimeRecorder::OnError(const PipelineStatus&) {}
void WatchTimeRecorder::UpdateSecondaryProperties(
    mojom::SecondaryPlaybackPropertiesPtr) {}
void WatchTimeRecorder::SetAutoplayInitiated(bool) {}
void WatchTimeRecorder::OnDurationChanged(base::TimeDelta) {}
void WatchTimeRecorder::UpdateVideoDecodeStats(uint32_t, uint32_t) {}
void WatchTimeRecorder::UpdateUnderflowCount(int32_t) {}
void WatchTimeRecorder::UpdateUnderflowDuration(int32_t, base::TimeDelta) {}
void WatchTimeRecorder::RecordUkmPlaybackData() {}
bool WatchTimeRecorder::ShouldRecordUma() const { return false; }
bool WatchTimeRecorder::MaybeRecordWatchTimeForAutoPipReason(
    WatchTimeKey,
    base::TimeDelta) {
  return true;
}

WatchTimeRecorder::ExtendedMetricsKeyMap::ExtendedMetricsKeyMap(
    const ExtendedMetricsKeyMap& copy)
    : ExtendedMetricsKeyMap(copy.watch_time_key,
                            copy.mtbr_key,
                            copy.smooth_rate_key,
                            copy.discard_key) {}

WatchTimeRecorder::ExtendedMetricsKeyMap::ExtendedMetricsKeyMap(
    WatchTimeKey watch_time_key,
    std::string_view mtbr_key,
    std::string_view smooth_rate_key,
    std::string_view discard_key)
    : watch_time_key(watch_time_key),
      mtbr_key(mtbr_key),
      smooth_rate_key(smooth_rate_key),
      discard_key(discard_key) {}

}  // namespace media
""",
)

# 57. [Block 67] cors_url_loader_factory.cc: remove unused IsTrustedNavigationRequestFromSecureContext
rep(
    "services/network/cors/cors_url_loader_factory.cc",
    lambda t: re.sub(
        r"\nbool IsTrustedNavigationRequestFromSecureContext\([\s\S]*?\n\}\n",
        "\n",
        t,
        count=1,
    ),
)

# 58. [Block 68] fido_discovery_factory.cc: silence unused cable_must_support_ctap_
rep(
    "device/fido/fido_discovery_factory.cc",
    lambda t: t.replace(
        "FidoDiscoveryFactory::FidoDiscoveryFactory() = default;",
        "FidoDiscoveryFactory::FidoDiscoveryFactory() { (void)cable_must_support_ctap_; }",
        1,
    ),
)

# 59. [Block 69] v8_context_snapshot_impl.cc: remove unused per_isolate_data
rep(
    "third_party/blink/renderer/bindings/modules/v8/v8_context_snapshot_impl.cc",
    lambda t: t.replace(
        "  V8PerIsolateData* per_isolate_data = V8PerIsolateData::From(isolate);\n",
        "",
        1,
    ),
)

# 60. [Block 70] bucket_info_mojom_traits.cc: include time_mojom_traits.h
rep(
    "components/services/storage/public/mojom/buckets/bucket_info_mojom_traits.cc",
    lambda t: t.replace(
        '#include "third_party/blink/public/common/storage_key/storage_key_mojom_traits.h"\n',
        '#include "mojo/public/cpp/base/time_mojom_traits.h"\n'
        '#include "third_party/blink/public/common/storage_key/storage_key_mojom_traits.h"\n',
        1,
    ),
)

# 61. [Block 71] blink_initializer.cc: remove deleted display_cutout_client_impl.h
rep(
    "third_party/blink/renderer/controller/blink_initializer.cc",
    lambda t: t.replace(
        '#include "third_party/blink/renderer/core/frame/display_cutout_client_impl.h"\n',
        "",
        1,
    ),
)

# 62. [Block 72] runtime_feature_state_document_data.cc: construct via public RuntimeFeatureStateContext
rep(
    "content/public/browser/runtime_feature_state/runtime_feature_state_document_data.cc",
    lambda t: t.replace(
        '#include "content/public/browser/render_frame_host.h"\n',
        '#include "content/public/browser/render_frame_host.h"\n'
        '#include "third_party/blink/public/common/runtime_feature_state/runtime_feature_state_context.h"\n',
        1,
    ).replace(
        "blink::RuntimeFeatureStateReadContext()",
        "blink::RuntimeFeatureStateContext()",
        1,
    ),
)

# 63. [Block 73] content_browser_client.{h,cc}: move 4 virtual methods out-of-line
def fix_cbc_h(t):
    t = t.replace(
        "  virtual bool BindChildProcessHostInterface(\n"
        "      BrowserChildProcessHost* host,\n"
        "      mojo::GenericPendingReceiver& receiver) {\n"
        "    return false;\n"
        "  }",
        "  virtual bool BindChildProcessHostInterface(\n"
        "      BrowserChildProcessHost* host,\n"
        "      mojo::GenericPendingReceiver& receiver);",
        1,
    )
    t = t.replace(
        "  virtual bool BindBrowserInterfaceForFrame(\n"
        "      RenderFrameHost* render_frame_host,\n"
        "      mojo::GenericPendingReceiver& receiver) {\n"
        "    return false;\n"
        "  }",
        "  virtual bool BindBrowserInterfaceForFrame(\n"
        "      RenderFrameHost* render_frame_host,\n"
        "      mojo::GenericPendingReceiver& receiver);",
        1,
    )
    t = t.replace(
        "  virtual bool BindBrowserInterfaceForServiceWorker(\n"
        "      const ServiceWorkerVersionBaseInfo& service_worker_version_info,\n"
        "      mojo::GenericPendingReceiver& receiver) {\n"
        "    return false;\n"
        "  }",
        "  virtual bool BindBrowserInterfaceForServiceWorker(\n"
        "      const ServiceWorkerVersionBaseInfo& service_worker_version_info,\n"
        "      mojo::GenericPendingReceiver& receiver);",
        1,
    )
    t = t.replace(
        "  virtual bool BindAssociatedInterfaceForServiceWorker(\n"
        "      const ServiceWorkerVersionBaseInfo& service_worker_version_info,\n"
        "      const std::string& interface_name,\n"
        "      mojo::ScopedInterfaceEndpointHandle& handle) {\n"
        "    return false;\n"
        "  }",
        "  virtual bool BindAssociatedInterfaceForServiceWorker(\n"
        "      const ServiceWorkerVersionBaseInfo& service_worker_version_info,\n"
        "      const std::string& interface_name,\n"
        "      mojo::ScopedInterfaceEndpointHandle& handle);",
        1,
    )
    return t


rep("content/public/browser/content_browser_client.h", fix_cbc_h)

rep(
    "content/public/browser/content_browser_client.cc",
    lambda t: t.replace(
        "bool ContentBrowserClient::BindAssociatedInterfaceForFrame(\n"
        "    RenderFrameHost& render_frame_host,\n"
        "    mojo::GenericPendingAssociatedReceiver& receiver) {\n"
        "  return false;\n"
        "}",
        "bool ContentBrowserClient::BindChildProcessHostInterface(\n"
        "    BrowserChildProcessHost* host,\n"
        "    mojo::GenericPendingReceiver& receiver) {\n"
        "  return false;\n"
        "}\n\n"
        "bool ContentBrowserClient::BindBrowserInterfaceForFrame(\n"
        "    RenderFrameHost* render_frame_host,\n"
        "    mojo::GenericPendingReceiver& receiver) {\n"
        "  return false;\n"
        "}\n\n"
        "bool ContentBrowserClient::BindBrowserInterfaceForServiceWorker(\n"
        "    const ServiceWorkerVersionBaseInfo& service_worker_version_info,\n"
        "    mojo::GenericPendingReceiver& receiver) {\n"
        "  return false;\n"
        "}\n\n"
        "bool ContentBrowserClient::BindAssociatedInterfaceForServiceWorker(\n"
        "    const ServiceWorkerVersionBaseInfo& service_worker_version_info,\n"
        "    const std::string& interface_name,\n"
        "    mojo::ScopedInterfaceEndpointHandle& handle) {\n"
        "  return false;\n"
        "}\n\n"
        "bool ContentBrowserClient::BindAssociatedInterfaceForFrame(\n"
        "    RenderFrameHost& render_frame_host,\n"
        "    mojo::GenericPendingAssociatedReceiver& receiver) {\n"
        "  return false;\n"
        "}",
        1,
    ),
)

# 64. [Block 74] initial_webui_navigation_url_loader.cc: 7-arg OnResponseStarted
rep(
    "content/browser/webui/initial_webui_navigation_url_loader.cc",
    lambda t: t.replace(
        "      SubresourceLoaderParams(),\n"
        "      /*early_hints=*/{});",
        "      SubresourceLoaderParams());",
        1,
    ),
)

# 65. [Block 75] browser_context_impl.h: forward-declare InitiatorNavigationState
rep(
    "content/browser/browser_context_impl.h",
    lambda t: t.replace(
        "class DownloadManager;\n",
        "class DownloadManager;\nclass InitiatorNavigationState;\n",
        1,
    ),
)

# 66. [Block 84] storage_partition_impl.cc: remove unused GetRoutingIdsForOrigin
rep(
    "content/browser/storage_partition_impl.cc",
    lambda t: re.sub(
        r"\nstd::vector<GlobalRenderFrameHostId> GetRoutingIdsForOrigin\([\s\S]*?\n\}\n",
        "\n",
        t,
        count=1,
    ),
)

# 67. [Block 86] navigation_request.cc: remove RecordReadyToCommitMetrics UMA block & 3 orphan SXG lines
def fix_nav_request(t):
    t = re.sub(
        r"\nvoid RecordReadyToCommitMetrics\([\s\S]*?\n\}\n",
        "\n",
        t,
        count=1,
    )
    t = t.replace(
        "    RecordReadyToCommitMetrics(\n"
        "        previous_render_frame_host, GetRenderFrameHost(), *common_params_.get(),\n"
        "        ready_to_commit_time, origin_agent_cluster_end_result_);\n",
        "",
        1,
    )
    t = t.replace(
        "\n  const auto& exchanges = prefetched_signed_exchange_cache_->GetExchanges();\n"
        "  return exchanges.find(common_params().url) != exchanges.end();\n"
        "}\n",
        "\n",
        1,
    )
    return t


rep("content/browser/renderer_host/navigation_request.cc", fix_nav_request)

# 68. [Block 92] render_frame_impl.cc: include base/lazy_instance.h
rep(
    "content/renderer/render_frame_impl.cc",
    lambda t: t.replace(
        '#include "content/renderer/render_frame_impl.h"\n',
        '#include "content/renderer/render_frame_impl.h"\n\n#include "base/lazy_instance.h"\n',
        1,
    ),
)

# 69. [Block 95 + proactive] service_worker_{usb,hid}_delegate_observer.{h,cc} & embedded_worker_instance.cc
write_whole(
    "content/browser/service_worker/service_worker_usb_delegate_observer.h",
    """// Copyright 2023 The Chromium Authors
// Use of this source code is governed by a BSD-style license that can be
// found in the LICENSE file.

#ifndef CONTENT_BROWSER_SERVICE_WORKER_SERVICE_WORKER_USB_DELEGATE_OBSERVER_H_
#define CONTENT_BROWSER_SERVICE_WORKER_SERVICE_WORKER_USB_DELEGATE_OBSERVER_H_

#include "content/browser/service_worker/service_worker_device_delegate_observer.h"

namespace content {

class ServiceWorkerContextCore;

class CONTENT_EXPORT ServiceWorkerUsbDelegateObserver
    : public ServiceWorkerDeviceDelegateObserver {
 public:
  explicit ServiceWorkerUsbDelegateObserver(ServiceWorkerContextCore* context);
  ServiceWorkerUsbDelegateObserver(const ServiceWorkerUsbDelegateObserver&) =
      delete;
  ServiceWorkerUsbDelegateObserver& operator=(
      const ServiceWorkerUsbDelegateObserver&) = delete;
  ~ServiceWorkerUsbDelegateObserver() override;
};

}  // namespace content

#endif  // CONTENT_BROWSER_SERVICE_WORKER_SERVICE_WORKER_USB_DELEGATE_OBSERVER_H_
""",
)

write_whole(
    "content/browser/service_worker/service_worker_usb_delegate_observer.cc",
    """// Copyright 2023 The Chromium Authors
// Use of this source code is governed by a BSD-style license that can be
// found in the LICENSE file.

#include "content/browser/service_worker/service_worker_usb_delegate_observer.h"

namespace content {

ServiceWorkerUsbDelegateObserver::ServiceWorkerUsbDelegateObserver(
    ServiceWorkerContextCore* context)
    : ServiceWorkerDeviceDelegateObserver(context) {}

ServiceWorkerUsbDelegateObserver::~ServiceWorkerUsbDelegateObserver() = default;

}  // namespace content
""",
)

write_whole(
    "content/browser/service_worker/service_worker_hid_delegate_observer.h",
    """// Copyright 2023 The Chromium Authors
// Use of this source code is governed by a BSD-style license that can be
// found in the LICENSE file.

#ifndef CONTENT_BROWSER_SERVICE_WORKER_SERVICE_WORKER_HID_DELEGATE_OBSERVER_H_
#define CONTENT_BROWSER_SERVICE_WORKER_SERVICE_WORKER_HID_DELEGATE_OBSERVER_H_

#include "content/browser/service_worker/service_worker_device_delegate_observer.h"

namespace content {

class ServiceWorkerContextCore;

class CONTENT_EXPORT ServiceWorkerHidDelegateObserver
    : public ServiceWorkerDeviceDelegateObserver {
 public:
  explicit ServiceWorkerHidDelegateObserver(ServiceWorkerContextCore* context);
  ServiceWorkerHidDelegateObserver(const ServiceWorkerHidDelegateObserver&) =
      delete;
  ServiceWorkerHidDelegateObserver& operator=(
      const ServiceWorkerHidDelegateObserver&) = delete;
  ~ServiceWorkerHidDelegateObserver() override;
};

}  // namespace content

#endif  // CONTENT_BROWSER_SERVICE_WORKER_SERVICE_WORKER_HID_DELEGATE_OBSERVER_H_
""",
)

write_whole(
    "content/browser/service_worker/service_worker_hid_delegate_observer.cc",
    """// Copyright 2023 The Chromium Authors
// Use of this source code is governed by a BSD-style license that can be
// found in the LICENSE file.

#include "content/browser/service_worker/service_worker_hid_delegate_observer.h"

namespace content {

ServiceWorkerHidDelegateObserver::ServiceWorkerHidDelegateObserver(
    ServiceWorkerContextCore* context)
    : ServiceWorkerDeviceDelegateObserver(context) {}

ServiceWorkerHidDelegateObserver::~ServiceWorkerHidDelegateObserver() = default;

}  // namespace content
""",
)


def fix_embedded_worker(t):
    t = t.replace('#include "content/browser/hid/hid_service.h"\n', "", 1)
    t = t.replace('#include "content/browser/usb/web_usb_service_impl.h"\n', "", 1)
    t = re.sub(
        r"void EmbeddedWorkerInstance::BindHidService\([\s\S]*?\n\}\n",
        "void EmbeddedWorkerInstance::BindHidService(\n"
        "    const url::Origin&,\n"
        "    mojo::PendingReceiver<blink::mojom::HidService>) {}\n",
        t,
        count=1,
    )
    t = re.sub(
        r"void EmbeddedWorkerInstance::BindUsbService\([\s\S]*?\n\}\n",
        "void EmbeddedWorkerInstance::BindUsbService(\n"
        "    const url::Origin&,\n"
        "    mojo::PendingReceiver<blink::mojom::WebUsbService>) {}\n",
        t,
        count=1,
    )
    return t


rep("content/browser/service_worker/embedded_worker_instance.cc", fix_embedded_worker)

print("All Pass-5 edits applied cleanly!", flush=True)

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
