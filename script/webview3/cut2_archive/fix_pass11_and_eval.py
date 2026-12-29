import os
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
    tmp = p + ".tmp_p11"
    open(tmp, "wb").write(new_t.encode("utf-8").replace(b"\n", nl))
    os.replace(tmp, p)
    print("Fixed:", rel, flush=True)


# 1. trace_startup.cc: initialize lightweight TrackRegistry singleton so direct base::TrackEvent::SetTrackDescriptor callers never dereference nullptr
rep(
    "services/tracing/public/cpp/trace_startup.cc",
    lambda t: t.replace(
        '#include "base/memory/unsafe_shared_memory_region.h"\n',
        '#include "base/memory/unsafe_shared_memory_region.h"\n'
        '#include "third_party/perfetto/include/perfetto/tracing/track.h"\n',
        1,
    ).replace(
        "void EnableEarlyTrackRegistration() {\n"
        "  // WebView3 C1: Perfetto runtime tracing disabled in production builds.\n"
        "}",
        "void EnableEarlyTrackRegistration() {\n"
        "  if (!perfetto::internal::TrackRegistry::Get()) {\n"
        "    perfetto::internal::TrackRegistry::InitializeInstance();\n"
        "  }\n"
        "}",
        1,
    ),
)

# 2. track_name_recorder.cc: skip protobuf TrackDescriptor generation when Perfetto tracing is uninitialized
rep(
    "services/tracing/public/cpp/perfetto/track_name_recorder.cc",
    lambda t: t.replace(
        "void TrackNameRecorder::SetProcessTrackDescriptor(\n"
        "    const std::string& process_name,\n"
        "    pbzero_enums::ProcessType process_type) {\n",
        "void TrackNameRecorder::SetProcessTrackDescriptor(\n"
        "    const std::string& process_name,\n"
        "    pbzero_enums::ProcessType process_type) {\n"
        "  if (!perfetto::Tracing::IsInitialized()) {\n"
        "    return;\n"
        "  }\n",
        1,
    ).replace(
        "void TrackNameRecorder::OnThreadNameChanged(const char* name) {\n"
        "  FillThreadTrack(perfetto::ThreadTrack::Current(), name);\n"
        "}",
        "void TrackNameRecorder::OnThreadNameChanged(const char* name) {\n"
        "  if (!perfetto::Tracing::IsInitialized()) {\n"
        "    return;\n"
        "  }\n"
        "  FillThreadTrack(perfetto::ThreadTrack::Current(), name);\n"
        "}",
        1,
    ),
)

env = dict(os.environ, PYTHONUTF8="1", DEPOT_TOOLS_UPDATE="0", DEPOT_TOOLS_WIN_TOOLCHAIN="0")
env["PATH"] = r"D:\Github\depot_tools;" + env.get("PATH", "")
siso = os.path.join(src, "third_party/siso/cipd/siso.exe")
lock = "D:/Github/electron/script/webview3/lock.py"

build_cmd = [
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
    "electron",
    "electron:electron_dist_zip",
]
print("Running build:", " ".join(build_cmd), flush=True)
r1 = sp.run(build_cmd, cwd=src, env=env)
if r1.returncode != 0:
    sys.exit(r1.returncode)

eval_cmd = [
    sys.executable,
    lock,
    "measure",
    "--",
    sys.executable,
    "D:/Github/electron/dist/webview3/cut2/run_v34_eval.py",
]
print("Running eval:", " ".join(eval_cmd), flush=True)
r2 = sp.run(eval_cmd, cwd="D:/Github/electron", env=env)
sys.exit(r2.returncode)
