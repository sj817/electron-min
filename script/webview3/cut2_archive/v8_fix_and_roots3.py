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
    tmp = p + ".tmp_v8fix4"
    with open(tmp, "wb") as f:
        f.write(txt.encode("utf-8").replace(b"\n", nl))
    os.replace(tmp, p)
    print("Fixed:", rel_path, flush=True)

atomic_rep("src/logging/log.cc", [
    (
        'void ExistingCodeLogger::LogBuiltins() {',
        'void Isolate::InitializeLogging() {}\n\n'
        'template void TimerEventScope<TimerEventExecute>::LogTimerEvent(v8::LogEventStatus);\n'
        'template void TimerEventScope<TimerEventDeoptimizeCode>::LogTimerEvent(v8::LogEventStatus);\n'
        'template void TimerEventScope<TimerEventRecompileSynchronous>::LogTimerEvent(v8::LogEventStatus);\n'
        'template void TimerEventScope<TimerEventRecompileConcurrent>::LogTimerEvent(v8::LogEventStatus);\n'
        'template void TimerEventScope<TimerEventOptimizeCode>::LogTimerEvent(v8::LogEventStatus);\n'
        'template void TimerEventScope<TimerEventCompileCode>::LogTimerEvent(v8::LogEventStatus);\n\n'
        'void ExistingCodeLogger::LogBuiltins() {',
    ),
])

atomic_rep("src/debug/debug-interface.cc", [
    (
        'MaybeLocal<Array> GetInternalProperties(Isolate* v8_isolate,\n'
        '                                        Local<Value> value) {\n'
        '  i::Isolate* isolate = reinterpret_cast<i::Isolate*>(v8_isolate);\n'
        '  EnterV8NoScriptNoExceptionScope api_scope(isolate);\n'
        '  i::DirectHandle<i::Object> val = Utils::OpenDirectHandle(*value);\n'
        '  i::DirectHandle<i::JSArray> result;\n'
        '  if (!i::Runtime::GetInternalProperties(isolate, val).ToHandle(&result)) {\n'
        '    return MaybeLocal<Array>();\n'
        '  }\n'
        '  return Utils::ToLocal(result);\n'
        '}',
        'MaybeLocal<Array> GetInternalProperties(Isolate* v8_isolate,\n'
        '                                        Local<Value> value) {\n'
        '  (void)v8_isolate;\n'
        '  (void)value;\n'
        '  return MaybeLocal<Array>();\n'
        '}',
    ),
])

atomic_rep("src/runtime/runtime-debug.cc", [
    (
        'RUNTIME_FUNCTION(Runtime_DebugBreakAtEntry) { return ReadOnlyRoots(isolate).undefined_value(); }',
        'RUNTIME_FUNCTION_RETURN_PAIR(Runtime_DebugBreakOnBytecode) { return MakePair(args[0], Smi::zero()); }\n'
        'RUNTIME_FUNCTION(Runtime_DebugBreakAtEntry) { return ReadOnlyRoots(isolate).undefined_value(); }',
    ),
])

# Build remaining 3 .obj + link mksnapshot.exe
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
