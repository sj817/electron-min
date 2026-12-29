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
    open(p + ".tmp_p7", "wb").write(new_t.encode("utf-8").replace(b"\n", nl))
    os.replace(p + ".tmp_p7", p)
    print("Fixed:", rel, flush=True)


def write_whole(rel, text):
    p = os.path.join(src, rel)
    raw = open(p, "rb").read()
    nl = b"\r\n" if b"\r\n" in raw else b"\n"
    open(p + ".tmp_p7", "wb").write(text.replace("\r\n", "\n").encode("utf-8").replace(b"\n", nl))
    os.replace(p + ".tmp_p7", p)
    print("Rewrote:", rel, flush=True)


# 1. css_selector_parser.cc: replace PseudoElementFeatureMapEntry..FeatureForWebKitCustomPseudoElement with WebFeature-free table
def fix_css_sel(t):
    i1 = t.index("struct PseudoElementFeatureMapEntry {")
    i2 = t.index("bool IsKnownWebKitCustomPseudoElement(const AtomicString& name) {")
    return t[:i1] + t[i2:]


rep("third_party/blink/renderer/core/css/parser/css_selector_parser.cc", fix_css_sel)

# 2. performance_timing_for_reporting.cc: drop nonexistent paint_timing.h & stub PaintTiming dereferences (06:12 metrics-only)
def fix_perf_reporting(t):
    t = t.replace('#include "third_party/blink/renderer/core/paint/timing/paint_timing.h"\n', "")
    # Replace GetPaintTiming() body with nullptr
    t = re.sub(
        r"const PaintTiming\* PerformanceTimingForReporting::GetPaintTiming\(\) const \{[\s\S]*?\n\}\n",
        "const PaintTiming* PerformanceTimingForReporting::GetPaintTiming() const {\n  return nullptr;\n}\n",
        t,
        count=1,
    )
    # Any method calling GetPaintTiming() returns its null-guard return value directly
    lines = t.splitlines()
    out = []
    i = 0
    while i < len(lines):
        out.append(lines[i])
        if "GetPaintTiming();" in lines[i]:
            # Next lines are `if (!paint_timing) { return X; }` or `if (!timing) { return X; }`
            # Find the return statement inside the null guard, emit it, and skip until enclosing function's closing `}`
            ret_stmt = None
            depth = 0
            j = i + 1
            while j < len(lines):
                s = lines[j]
                if ret_stmt is None and s.strip().startswith("return "):
                    ret_stmt = s.strip()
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
                    assert ret_stmt is not None, f"No return stmt found after line {i}"
                    out.pop()  # pop `const PaintTiming* ... = GetPaintTiming();`
                    out.append("  " + ret_stmt)
                    out.append("}")
                    i = j
                    break
                j += 1
        i += 1
    return "\n".join(out) + "\n"


rep("third_party/blink/renderer/core/timing/performance_timing_for_reporting.cc", fix_perf_reporting)

# 3. platform_notification_context_impl.cc: keep only kPlatformNotificationsDirectory in anonymous namespace
rep(
    "content/browser/notifications/platform_notification_context_impl.cc",
    lambda t: re.sub(
        r"namespace \{\n[\s\S]*?\}  // namespace\n",
        "namespace {\n\n"
        "const base::FilePath::CharType kPlatformNotificationsDirectory[] =\n"
        '    FILE_PATH_LITERAL("Platform Notifications");\n\n'
        "}  // namespace\n",
        t,
        count=1,
    ),
)

# 4. mojo_interface_interceptor.cc: use base::NoDestructor<AtomicString> instead of removed std_lib_extras.h
rep(
    "third_party/blink/renderer/core/mojo/test/mojo_interface_interceptor.cc",
    lambda t: t.replace(
        '#include "third_party/blink/renderer/platform/wtf/std_lib_extras.h"\n',
        '#include "base/no_destructor.h"\n',
        1,
    ).replace(
        '  DEFINE_STATIC_LOCAL(const AtomicString, name, ("MojoInterfaceInterceptor"));\n  return name;',
        '  static const base::NoDestructor<AtomicString> name("MojoInterfaceInterceptor");\n  return *name;',
        1,
    ),
)

# 5. browser_child_process_host_impl_receiver_bindings.cc: include content_browser_client.h
rep(
    "content/browser/browser_child_process_host_impl_receiver_bindings.cc",
    lambda t: t.replace(
        '#include "content/public/browser/browser_thread.h"\n',
        '#include "content/public/browser/browser_thread.h"\n'
        '#include "content/public/browser/content_browser_client.h"\n',
        1,
    ),
)

# 6. devtools_preload_storage.{h,cc}: minimal DocumentUserData shell (0 callers when enable_devtools=false)
write_whole(
    "content/browser/devtools/devtools_preload_storage.h",
    """// Copyright 2024 The Chromium Authors
// Use of this source code is governed by a BSD-style license that can be
// found in the LICENSE file.

#ifndef CONTENT_BROWSER_DEVTOOLS_DEVTOOLS_PRELOAD_STORAGE_H_
#define CONTENT_BROWSER_DEVTOOLS_DEVTOOLS_PRELOAD_STORAGE_H_

#include "content/public/browser/document_user_data.h"

namespace content {

class DevToolsPreloadStorage : public DocumentUserData<DevToolsPreloadStorage> {
 public:
  ~DevToolsPreloadStorage() override;

 private:
  explicit DevToolsPreloadStorage(RenderFrameHost* rfh);
  friend DocumentUserData;
  DOCUMENT_USER_DATA_KEY_DECL();
};

}  // namespace content

#endif  // CONTENT_BROWSER_DEVTOOLS_DEVTOOLS_PRELOAD_STORAGE_H_
""",
)

write_whole(
    "content/browser/devtools/devtools_preload_storage.cc",
    """// Copyright 2024 The Chromium Authors
// Use of this source code is governed by a BSD-style license that can be
// found in the LICENSE file.

#include "content/browser/devtools/devtools_preload_storage.h"

#include "content/public/browser/render_frame_host.h"

namespace content {

DOCUMENT_USER_DATA_KEY_IMPL(DevToolsPreloadStorage);

DevToolsPreloadStorage::~DevToolsPreloadStorage() = default;

DevToolsPreloadStorage::DevToolsPreloadStorage(RenderFrameHost* rfh)
    : DocumentUserData<DevToolsPreloadStorage>(rfh) {}

}  // namespace content
""",
)

print("All 6 Pass-7 fixes applied cleanly!", flush=True)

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
