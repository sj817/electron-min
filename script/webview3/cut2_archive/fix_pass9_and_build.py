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
    tmp = p + ".tmp_p9"
    open(tmp, "wb").write(new_t.encode("utf-8").replace(b"\n", nl))
    os.replace(tmp, p)
    print("Fixed:", rel, flush=True)


def write_whole(rel, text):
    p = os.path.join(src, rel)
    raw = open(p, "rb").read()
    nl = b"\r\n" if b"\r\n" in raw else b"\n"
    tmp = p + ".tmp_p9"
    open(tmp, "wb").write(text.replace("\r\n", "\n").encode("utf-8").replace(b"\n", nl))
    os.replace(tmp, p)
    print("Rewrote:", rel, flush=True)


# 1. content/browser/resource_coordinator_service.cc: drop GetDumpThreadTaskRunner() check
write_whole(
    "content/browser/resource_coordinator_service.cc",
    """// Copyright 2019 The Chromium Authors
// Use of this source code is governed by a BSD-style license that can be
// found in the LICENSE file.

#include "content/public/browser/resource_coordinator_service.h"

#include "services/resource_coordinator/memory_instrumentation/coordinator_impl.h"
#include "services/resource_coordinator/public/cpp/memory_instrumentation/registry.h"

namespace content {

memory_instrumentation::Registry* GetMemoryInstrumentationRegistry() {
  static memory_instrumentation::Registry* registry =
      new memory_instrumentation::CoordinatorImpl();
  return registry;
}

}  // namespace content
""",
)

# 2. content/browser/tracing/memory_instrumentation_util.cc: no-op browser memory-infra tracing client on startup
write_whole(
    "content/browser/tracing/memory_instrumentation_util.cc",
    """// Copyright 2019 The Chromium Authors
// Use of this source code is governed by a BSD-style license that can be
// found in the LICENSE file.

#include "content/browser/tracing/memory_instrumentation_util.h"

namespace content {

void InitializeBrowserMemoryInstrumentationClient() {}

}  // namespace content
""",
)

# 3. content/browser/web_contents/web_contents_impl.cc: remove trimmed FedCM FederatedEmbedderLoginRequest call
rep(
    "content/browser/web_contents/web_contents_impl.cc",
    lambda t: t.replace(
        "void WebContentsImpl::OnFedCmFederatedLogin(\n"
        "    webid::FederatedLoginResult result,\n"
        "    const std::optional<url::Origin>& idp_origin) {\n"
        "  observers_.NotifyObservers(&WebContentsObserver::OnFedCmFederatedLogin,\n"
        "                             result == webid::FederatedLoginResult::kSuccess);\n\n"
        "  // OnFedCmFederatedLogin() may be invoked while the WebContents is being\n"
        "  // destroyed, so be careful when trying to access the Page.\n"
        "  if (IsBeingDestroyed()) {\n"
        "    return;\n"
        "  }\n\n"
        "  webid::FederatedEmbedderLoginRequest* embedder_login_request =\n"
        "      webid::FederatedEmbedderLoginRequest::Get(this);\n"
        "  // Continue waiting if the resolved IdP isn't the same IdP from the embedder\n"
        "  // request.\n"
        "  if (embedder_login_request && idp_origin &&\n"
        "      *idp_origin == embedder_login_request->idp_origin()) {\n"
        "    embedder_login_request->OnFederatedResultReceived(result);\n"
        "  }\n"
        "}",
        "void WebContentsImpl::OnFedCmFederatedLogin(\n"
        "    webid::FederatedLoginResult result,\n"
        "    const std::optional<url::Origin>& idp_origin) {\n"
        "  (void)idp_origin;\n"
        "  observers_.NotifyObservers(&WebContentsObserver::OnFedCmFederatedLogin,\n"
        "                             result == webid::FederatedLoginResult::kSuccess);\n"
        "}",
        1,
    ),
)

print("All 3 Pass-9 link fixes applied cleanly!", flush=True)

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
