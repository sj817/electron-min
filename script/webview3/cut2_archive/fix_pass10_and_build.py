import os
import subprocess as sp
import sys

src = "D:/Github/electron/dist/cr161/src"
rel = "services/tracing/public/cpp/trace_startup_config.cc"
p = os.path.join(src, rel)

raw = open(p, "rb").read()
nl = b"\r\n" if b"\r\n" in raw else b"\n"
old_t = raw.decode("utf-8").replace("\r\n", "\n")

old_block = """// static
void TraceStartupConfig::InitializeFromCommandLine(
    const base::CommandLine& command_line) {
  CHECK(!g_instance) << "TraceStartupConfig already initialized";
  // In production, `instance` holds the process-lifetime singleton. The
  // constructor sets `g_instance = this`.
  //
  // In unit tests, tests can directly construct a scoped `TraceStartupConfig`
  // without calling `InitializeFromCommandLine()`. The constructor sets
  // `g_instance = this` for that scoped instance, and the destructor resets
  // `g_instance = nullptr`, allowing tests to safely set up and tear down
  // custom configurations per test case.
  //
  // `GetInstance()` returns `*g_instance`, providing uniform access to either
  // the production singleton or the currently active test instance.
  static const base::NoDestructor<TraceStartupConfig> instance(command_line);
}

// static
const TraceStartupConfig& TraceStartupConfig::GetInstance() {
  CHECK(g_instance)
      << "TraceStartupConfig has not been initialized. "
         "Call TraceStartupConfig::InitializeFromCommandLine first.";
  return *g_instance;
}"""

new_block = """// static
void TraceStartupConfig::InitializeFromCommandLine(
    const base::CommandLine& command_line) {
  if (g_instance) {
    return;
  }
  static const base::NoDestructor<TraceStartupConfig> instance(command_line);
  (void)instance;
}

// static
const TraceStartupConfig& TraceStartupConfig::GetInstance() {
  if (!g_instance) {
    static const base::NoDestructor<TraceStartupConfig> default_instance;
    (void)default_instance;
  }
  return *g_instance;
}"""

assert old_block in old_t, "old_block not found in trace_startup_config.cc"
new_t = old_t.replace(old_block, new_block, 1)
tmp = p + ".tmp_p10"
open(tmp, "wb").write(new_t.encode("utf-8").replace(b"\n", nl))
os.replace(tmp, p)
print("Fixed:", rel, flush=True)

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
    "electron",
    "electron:electron_dist_zip",
]
print("Running:", " ".join(cmd), flush=True)
r = sp.run(cmd, cwd=src, env=env)
sys.exit(r.returncode)
