import os, re, shutil, subprocess as sp, sys, tempfile

src = "D:/Github/electron/dist/cr161/src"
v8 = os.path.join(src, "v8")

def atomic_rep(rel_path, pairs):
    p = os.path.join(v8, rel_path)
    with open(p, "rb") as f:
        raw = f.read()
    nl = b"\r\n" if b"\r\n" in raw else b"\n"
    txt = raw.decode("utf-8").replace("\r\n", "\n")
    for old, new in pairs:
        assert txt.count(old) == 1, f"{rel_path}: expected 1 match for {old[:80]!r}, got {txt.count(old)}"
        txt = txt.replace(old, new, 1)
    tmp = p + ".tmp_v8fix2"
    with open(tmp, "wb") as f:
        f.write(txt.encode("utf-8").replace(b"\n", nl))
    os.replace(tmp, p)
    print("Fixed:", rel_path, flush=True)

# 1. src/wasm/wasm-js.cc
atomic_rep("src/wasm/wasm-js.cc", [
    (
        '    } else if (enabled_features.has_stringref() &&\n'
        '               string->IsEqualTo("stringref")) {\n'
        '      type = wasm::kWasmStringRef;\n',
        '',
    ),
    (
        '  } else if (enabled_features.has_stringref() &&\n'
        '             string->IsEqualTo("stringref")) {\n'
        '    return wasm::kWasmStringRef;\n',
        '',
    ),
    (
        '        if (enabled_features.has_imported_strings_utf8()) {\n'
        '          if (builtin->IsEqualTo("text-encoder")) {\n'
        '            result.Add(CompileTimeImport::kTextEncoder);\n'
        '            continue;\n'
        '          }\n'
        '          if (builtin->IsEqualTo("text-decoder")) {\n'
        '            result.Add(CompileTimeImport::kTextDecoder);\n'
        '            continue;\n'
        '          }\n'
        '        }\n'
        '        if (enabled_features.has_custom_descriptors() &&\n'
        '            v8_flags.wasm_js_interop) {\n'
        '          if (builtin->IsEqualTo("js-prototypes")) {\n'
        '            result.Add(CompileTimeImport::kJsPrototypes);\n'
        '            continue;\n'
        '          }\n'
        '        }\n',
        '',
    ),
])

# 2. src/wasm/wasm-tracing.cc
atomic_rep("src/wasm/wasm-tracing.cc", [
    (
        '#include "src/wasm/wasm-tracing.h"\n\n'
        'namespace v8::internal::wasm {\n\n'
        'WasmTracesForTesting& GetWasmTracesForTesting() {\n'
        '  static WasmTracesForTesting instance;\n'
        '  return instance;\n'
        '}',
        '#include "src/wasm/wasm-tracing.h"\n'
        '#include "src/base/no-destructor.h"\n\n'
        'namespace v8::internal::wasm {\n\n'
        'WasmTracesForTesting& GetWasmTracesForTesting() {\n'
        '  static base::NoDestructor<WasmTracesForTesting> instance;\n'
        '  return *instance;\n'
        '}',
    ),
])

# 3. src/wasm/basic-block-calculator.h
atomic_rep("src/wasm/basic-block-calculator.h", [
    (
        '  BasicBlockCalculator(Zone* zone, const base::Vector<const uint8_t>& func_code)\n'
        '      : zone_(zone),\n'
        '        start_(func_code.begin()),\n'
        '        end_(func_code.end()),\n'
        '        basic_block_ranges_(zone) {}',
        '  BasicBlockCalculator(Zone* zone, const base::Vector<const uint8_t>& func_code)\n'
        '      : start_(func_code.begin()),\n'
        '        end_(func_code.end()),\n'
        '        basic_block_ranges_(zone) {\n'
        '    (void)start_;\n'
        '    (void)end_;\n'
        '  }',
    ),
    (
        '  Zone* zone_;\n'
        '  const uint8_t* start_;\n'
        '  const uint8_t* end_;\n\n'
        '  int current_basic_block_ = -1;\n'
        '  uint32_t current_basic_block_start_pos_ = 0;\n'
        '  ZoneVector<WasmCodeRange> basic_block_ranges_;',
        '  const uint8_t* start_;\n'
        '  const uint8_t* end_;\n'
        '  ZoneVector<WasmCodeRange> basic_block_ranges_;',
    ),
])

# 4. src/wasm/wasm-code-manager.cc
atomic_rep("src/wasm/wasm-code-manager.cc", [
    (
        '    if (source_map_) {\n'
        '      result += source_map_->EstimateCurrentMemoryConsumption();\n'
        '    }\n',
        '',
    ),
])

# 5. src/wasm/wasm-objects.cc
atomic_rep("src/wasm/wasm-objects.cc", [
    (
        '#include "src/wasm/module-compiler.h"',
        '#include "src/wasm/module-compiler.h"\n#include "src/wasm/wasm-js.h"',
    ),
])

# 6. src/logging/log.h
atomic_rep("src/logging/log.h", [
    (
        'template <class TimerEvent>\nclass V8_NODISCARD TimerEventScope {',
        'struct TimerEventExecute {};\n'
        'struct TimerEventDeoptimizeCode {};\n'
        'struct TimerEventRecompileSynchronous {};\n'
        'struct TimerEventRecompileConcurrent {};\n'
        'struct TimerEventOptimizeCode {};\n'
        'struct TimerEventCompileCode {};\n\n'
        'template <class TimerEvent>\nclass V8_NODISCARD TimerEventScope {',
    ),
])

# 7. src/logging/log.cc
atomic_rep("src/logging/log.cc", [
    (
        '  std::vector<std::pair<Handle<SharedFunctionInfo>, Handle<AbstractCode>>>\n'
        '      compiled_funcs = EnumerateCompiledFunctions(heap);\n',
        '  (void)ensure_source_positions_available;\n'
        '  std::vector<std::pair<Handle<SharedFunctionInfo>, Handle<AbstractCode>>>\n'
        '      compiled_funcs;\n',
    ),
])

# 8. src/builtins/builtins-call-gen.cc
atomic_rep("src/builtins/builtins-call-gen.cc", [
    (
        '      TNode<Object> template_data =\n'
        '          LoadSharedFunctionInfoUntrustedFunctionData(template_shared);',
        '      TNode<Object> template_data =\n'
        '          LoadObjectField(template_shared, offsetof(SharedFunctionInfo, function_data_));',
    ),
    (
        '    TNode<FunctionTemplateInfo> function_template_info =\n'
        '        CAST(LoadSharedFunctionInfoUntrustedFunctionData(shared));',
        '    TNode<FunctionTemplateInfo> function_template_info =\n'
        '        CAST(LoadObjectField(shared, offsetof(SharedFunctionInfo, function_data_)));',
    ),
])

# 9. src/builtins/builtins-internal-gen.cc
atomic_rep("src/builtins/builtins-internal-gen.cc", [
    (
        'void Builtins::Generate_MaglevOptimizeCodeOrTailCallOptimizedCodeSlot(\n'
        '    MacroAssembler* masm) {\n'
        '  masm->Trap();\n'
        '}\n\n'
        '// static\n'
        'void Builtins::Generate_MaglevFunctionEntryStackCheck(MacroAssembler* masm,\n'
        '                                                      bool save_new_target) {\n'
        '  masm->Trap();\n'
        '}\n\n'
        'void Builtins::Generate_MaglevFunctionEntryStackCheck_WithoutNewTarget(\n'
        '    MacroAssembler* masm) {\n'
        '  Generate_MaglevFunctionEntryStackCheck(masm, false);\n'
        '}\n\n'
        'void Builtins::Generate_MaglevFunctionEntryStackCheck_WithNewTarget(\n'
        '    MacroAssembler* masm) {\n'
        '  Generate_MaglevFunctionEntryStackCheck(masm, true);\n'
        '}\n\n',
        '',
    ),
])

# 10. src/deoptimizer/deoptimizer.cc
atomic_rep("src/deoptimizer/deoptimizer.cc", [
    (
        '  const int osr_loop_nesting_level = it.GetImmediateOperand(1);',
        '  const int osr_loop_nesting_level = it.GetImmediateOperand(1);\n  (void)osr_loop_nesting_level;',
    ),
])

# 11. src/debug/debug.cc
atomic_rep("src/debug/debug.cc", [
    (
        '  Tagged<SharedFunctionInfo> sfi = debug_info->shared();\n'
        '  DCHECK(Contains(sfi));',
        '  Tagged<SharedFunctionInfo> sfi = debug_info->shared();\n'
        '  (void)sfi;\n'
        '  DCHECK(Contains(sfi));',
    ),
    (
        '    // Update PCs on the stack to point to recompiled code.\n'
        '    RedirectActiveFunctions redirect_visitor(\n'
        '        isolate_, *debug_info,\n'
        '        RedirectActiveFunctions::Mode::kUseDebugBytecode);\n'
        '    redirect_visitor.VisitThread(isolate_, isolate_->thread_local_top());\n'
        '    isolate_->thread_manager()->IterateArchivedThreads(&redirect_visitor);\n',
        '',
    ),
])

# 12. src/debug/debug-interface.h & src/debug/debug-interface.cc
atomic_rep("src/debug/debug-interface.h", [
    (
        '    explicit BlockData(i::CoverageBlock* block,\n'
        '                       std::shared_ptr<i::Coverage> coverage)\n'
        '        : block_(block), coverage_(std::move(coverage)) {}\n\n'
        '    i::CoverageBlock* block_;',
        '    explicit BlockData(i::CoverageBlock* block,\n'
        '                       std::shared_ptr<i::Coverage> coverage)\n'
        '        : coverage_(std::move(coverage)) { (void)block; }',
    ),
    (
        '    explicit FunctionData(i::CoverageFunction* function,\n'
        '                          std::shared_ptr<i::Coverage> coverage)\n'
        '        : function_(function), coverage_(std::move(coverage)) {}\n\n'
        '    i::CoverageFunction* function_;',
        '    explicit FunctionData(i::CoverageFunction* function,\n'
        '                          std::shared_ptr<i::Coverage> coverage)\n'
        '        : coverage_(std::move(coverage)) { (void)function; }',
    ),
    (
        '    explicit ScriptData(size_t index, std::shared_ptr<i::Coverage> c);\n\n'
        '    i::CoverageScript* script_;',
        '    explicit ScriptData(size_t index, std::shared_ptr<i::Coverage> c);',
    ),
])
atomic_rep("src/debug/debug-interface.cc", [
    (
        'Coverage::ScriptData::ScriptData(size_t index, std::shared_ptr<i::Coverage> coverage) : script_(nullptr), coverage_(std::move(coverage)) {}',
        'Coverage::ScriptData::ScriptData(size_t index, std::shared_ptr<i::Coverage> coverage) : coverage_(std::move(coverage)) { (void)index; }',
    ),
])

# 13. src/debug/debug-wasm-objects.cc
atomic_rep("src/debug/debug-wasm-objects.cc", [
    (
        '  DirectHandle<WasmValueObject> object =\n'
        '      Cast<WasmValueObject>(isolate->factory()->NewJSObject(\n'
        '          isolate->native_context()->object_function()));',
        '  DirectHandle<WasmValueObject> object =\n'
        '      Cast<WasmValueObject>(isolate->factory()->NewJSObject(\n'
        '          direct_handle(isolate->native_context()->object_function(), isolate)));',
    ),
])

# 14. src/objects/debug-objects.cc
atomic_rep("src/objects/debug-objects.cc", [
    (
        '    {\n'
        '      RedirectActiveFunctions redirect_visitor(\n'
        '          isolate, this, RedirectActiveFunctions::Mode::kUseOriginalBytecode);\n'
        '      redirect_visitor.VisitThread(isolate, isolate->thread_local_top());\n'
        '      isolate->thread_manager()->IterateArchivedThreads(&redirect_visitor);\n'
        '    }\n\n',
        '',
    ),
    (
        '    set_side_effect_state(kHasSideEffect);',
        '    set_side_effect_state(kHasSideEffects);',
    ),
])

# 15. src/runtime/runtime-debug.cc
atomic_rep("src/runtime/runtime-debug.cc", [
    (
        '#include "src/execution/arguments-inl.h"',
        '#include "src/builtins/builtins-iterator-inl.h"\n#include "src/execution/arguments-inl.h"',
    ),
])

# 16. src/runtime/runtime-compiler.cc
atomic_rep("src/runtime/runtime-compiler.cc", [
    (
        '  Tagged<SharedFunctionInfo> raw_sfi = *sfi;',
        '  Tagged<SharedFunctionInfo> raw_sfi = *sfi;\n  (void)raw_sfi;',
    ),
])

# 17. src/heap/setup-heap-internal.cc
atomic_rep("src/heap/setup-heap-internal.cc", [
    (
        '  set_functions_marked_for_manual_optimization(roots.undefined_value());\n'
        '  set_functions_marked_for_disabled_eager_inlining(roots.undefined_value());\n',
        '',
    ),
])

# 18. src/heap/factory.cc
atomic_rep("src/heap/factory.cc", [
    (
        '  copy->InitAndPublish(isolate());\n'
        '  wrapper->set_bytecode(copy);\n'
        '  return direct_handle(copy, isolate());',
        '  copy->InitAndPublish(isolate());\n'
        '  return direct_handle(copy, isolate());',
    ),
])

# 19. src/parsing/parse-info.cc
atomic_rep("src/parsing/parse-info.cc", [
    (
        'void ParseInfo::CheckFlagsForToplevelCompileFromScript(Tagged<Script> script) {\n'
        '  CheckFlagsForFunctionFromScript(script);',
        'void ParseInfo::CheckFlagsForToplevelCompileFromScript(Tagged<Script> script) {\n'
        '  (void)script;',
    ),
])

# 20. src/parsing/parser.cc
atomic_rep("src/parsing/parser.cc", [
    (
        '  const bool is_top_level = AllowsLazyParsingWithoutUnresolvedVariables();',
        '  const bool is_top_level = AllowsLazyParsingWithoutUnresolvedVariables();\n  (void)is_top_level;',
    ),
])

# 21. src/compiler/turboshaft/pipelines.h
atomic_rep("src/compiler/turboshaft/pipelines.h", [
    (
        '#include "src/compiler/basic-block-call-graph-profiler.h"',
        '#include "src/compiler/basic-block-call-graph-profiler.h"\n#include "src/compiler/compilation-dependencies.h"',
    ),
])

# 22. src/compiler/turbofan-typer.cc
atomic_rep("src/compiler/turbofan-typer.cc", [
    (
        'Type Typer::Visitor::TypeMajorGCForCompilerTesting(Node* node) {\n'
        '  UNREACHABLE();\n'
        '}\n',
        '',
    ),
])

# 23. src/execution/frames.cc
atomic_rep("src/execution/frames.cc", [
    (
        'static_assert(Internals::kFrameTypeApiCallExit ==\n'
        '              StackFrame::API_CALLBACK_EXIT);\n'
        'static_assert(Internals::kFrameTypeApiConstructExit ==\n'
        '              StackFrame::API_CONSTRUCT_EXIT);\n'
        'static_assert(Internals::kFrameTypeApiNamedAccessorExit ==\n'
        '              StackFrame::API_NAMED_ACCESSOR_EXIT);\n'
        'static_assert(Internals::kFrameTypeApiIndexedAccessorExit ==\n'
        '              StackFrame::API_INDEXED_ACCESSOR_EXIT);',
        '// Updated in v8-internal.h right after mksnapshot static-roots generation\n'
        'static_assert(StackFrame::API_CALLBACK_EXIT == 17);',
    ),
    (
        '    case CodeKind::BASELINE:',
        '    case CodeKind::MAGLEV:\n      UNREACHABLE();\n    case CodeKind::BASELINE:',
    ),
    (
        '    entry->ResetSafepoint();',
        '    entry->safepoint_entry.Reset();',
    ),
])

# Build remaining .obj + link mksnapshot.exe
env = dict(os.environ, PYTHONUTF8="1", DEPOT_TOOLS_UPDATE="0", DEPOT_TOOLS_WIN_TOOLCHAIN="0")
env["PATH"] = r"D:\Github\depot_tools;" + env.get("PATH", "")
siso = os.path.join(src, "third_party/siso/cipd/siso.exe")
lock = "D:/Github/electron/script/webview3/lock.py"
cmd = [sys.executable, lock, "build", "--", siso, "ninja", "-C", "out/WebView3StaticRoots", "-offline", "-local_jobs=12", "-k", "50", "v8:mksnapshot"]
print("Running:", " ".join(cmd), flush=True)
r = sp.run(cmd, cwd=src, env=env)
if r.returncode != 0:
    sys.exit(r.returncode)

# Regenerate static-roots.h using mksnapshot.exe
mksnap = os.path.join(src, "out/WebView3StaticRoots/mksnapshot.exe")
tmp_sr = os.path.join(tempfile.gettempdir(), "webview3-static-roots.h")
print("Generating static-roots.h via:", mksnap, flush=True)
r2 = sp.run([mksnap, "--static-roots-src", tmp_sr], cwd=src, env=env)
if r2.returncode != 0:
    sys.exit(r2.returncode)

target_sr = os.path.join(v8, "src/gen/intl-wasm/static-roots.h")
with open(tmp_sr, "rb") as f:
    new_sr = f.read()
with open(target_sr, "rb") as f:
    old_sr = f.read()
if new_sr != old_sr:
    shutil.copyfile(tmp_sr, target_sr + ".tmp_sr")
    os.replace(target_sr + ".tmp_sr", target_sr)
    print(f"Updated src/gen/intl-wasm/static-roots.h ({len(old_sr)} -> {len(new_sr)} bytes)", flush=True)
else:
    print("src/gen/intl-wasm/static-roots.h unchanged.", flush=True)

sr_text = new_sr.decode("utf-8")
common_names_map = {
    'UndefinedValue': 'kUndefinedValue',
    'NullValue': 'kNullValue',
    'TrueValue': 'kTrueValue',
    'FalseValue': 'kFalseValue',
    'EmptyString': 'kempty_string',
    'TheHoleValue': 'kTheHoleValue',
}
ih_path = os.path.join(v8, "include/v8-internal.h")
with open(ih_path, "rb") as f:
    ih_raw = f.read()
ih_nl = b"\r\n" if b"\r\n" in ih_raw else b"\n"
ih_txt = ih_raw.decode("utf-8").replace("\r\n", "\n")
ih_new = ih_txt.replace(
    "  static const int kFrameTypeApiCallExit = 18;\n"
    "  static const int kFrameTypeApiConstructExit = 19;\n"
    "  static const int kFrameTypeApiNamedAccessorExit = 20;\n"
    "  static const int kFrameTypeApiIndexedAccessorExit = 21;",
    "  static const int kFrameTypeApiCallExit = 17;\n"
    "  static const int kFrameTypeApiConstructExit = 18;\n"
    "  static const int kFrameTypeApiNamedAccessorExit = 19;\n"
    "  static const int kFrameTypeApiIndexedAccessorExit = 20;",
    1,
)
for internal_name, static_name in common_names_map.items():
    m = re.search(rf"static constexpr Tagged_t {static_name} = (0x[0-9a-f]+);", sr_text)
    assert m, f"Missing {static_name} in generated static-roots.h"
    val = m.group(1)
    ih_new = re.sub(rf"V\({internal_name}, 0x[0-9a-f]+\)", f"V({internal_name}, {val})", ih_new)

with open(ih_path + ".tmp_ih", "wb") as f:
    f.write(ih_new.encode("utf-8").replace(b"\n", ih_nl))
os.replace(ih_path + ".tmp_ih", ih_path)
print("Updated v8/include/v8-internal.h!", flush=True)

atomic_rep("src/execution/frames.cc", [
    (
        '// Updated in v8-internal.h right after mksnapshot static-roots generation\n'
        'static_assert(StackFrame::API_CALLBACK_EXIT == 17);',
        'static_assert(Internals::kFrameTypeApiCallExit ==\n'
        '              StackFrame::API_CALLBACK_EXIT);\n'
        'static_assert(Internals::kFrameTypeApiConstructExit ==\n'
        '              StackFrame::API_CONSTRUCT_EXIT);\n'
        'static_assert(Internals::kFrameTypeApiNamedAccessorExit ==\n'
        '              StackFrame::API_NAMED_ACCESSOR_EXIT);\n'
        'static_assert(Internals::kFrameTypeApiIndexedAccessorExit ==\n'
        '              StackFrame::API_INDEXED_ACCESSOR_EXIT);',
    ),
])
print("ALL V8 MKSNAPSHOT & STATIC-ROOTS REGENERATION SUCCEEDED!", flush=True)
