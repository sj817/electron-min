import hashlib
import os
import subprocess as sp
import sys

src = "D:/Github/electron/dist/cr161/src"
inner_electron = "D:/Github/electron/dist/cr161/src/electron"
outer_electron = "D:/Github/electron"


def rep_electron(rel, fn):
    p_in = os.path.join(inner_electron, rel)
    p_out = os.path.join(outer_electron, rel)
    raw = open(p_in, "rb").read()
    nl = b"\r\n" if b"\r\n" in raw else b"\n"
    old_t = raw.decode("utf-8").replace("\r\n", "\n")
    new_t = fn(old_t)
    assert new_t != old_t, f"No change in {rel}"
    new_bytes = new_t.encode("utf-8").replace(b"\n", nl)

    for target in (p_in, p_out):
        tmp = target + ".tmp_p8"
        open(tmp, "wb").write(new_bytes)
        os.replace(tmp, target)

    h_in = hashlib.sha256(open(p_in, "rb").read()).hexdigest()
    h_out = hashlib.sha256(open(p_out, "rb").read()).hexdigest()
    assert h_in == h_out, f"Dual-tree hash mismatch on {rel}: {h_in} != {h_out}"
    print(f"Fixed & dual-synced ({'CRLF' if nl == b'\\r\\n' else 'LF'}): {rel} [{h_in[:12]}]", flush=True)


# 1. preload_realm_global_scope.h: remove UseCounter overrides
rep_electron(
    "shell/renderer/preload_realm_global_scope.h",
    lambda t: t.replace(
        "  // UseCounter:\n"
        "  void CountUse(mojom::blink::WebFeature feature) override;\n"
        "  void CountDeprecation(mojom::blink::WebFeature feature) override;\n"
        "  void CountWebDXFeature(mojom::blink::WebDXFeature feature) override;\n\n",
        "",
        1,
    ),
)

# 2. preload_realm_global_scope.cc: remove UseCounter definitions
rep_electron(
    "shell/renderer/preload_realm_global_scope.cc",
    lambda t: t.replace(
        "// Preload scripts are app code, so their feature usage is not counted as the\n"
        "// initiator's.\n"
        "void PreloadRealmGlobalScope::CountUse(mojom::blink::WebFeature feature) {}\n\n"
        "void PreloadRealmGlobalScope::CountDeprecation(\n"
        "    mojom::blink::WebFeature feature) {}\n\n"
        "void PreloadRealmGlobalScope::CountWebDXFeature(\n"
        "    mojom::blink::WebDXFeature feature) {}\n\n",
        "",
        1,
    ),
)

# 3. electron_browser_context.cc: guard platform-specific serial device keys
rep_electron(
    "shell/browser/electron_browser_context.cc",
    lambda t: t.replace(
        'constexpr std::string_view kDeviceInstanceIdKey = "device_instance_id";\n'
        'constexpr std::string_view kVendorIdKey = "vendor_id";\n'
        'constexpr std::string_view kProductIdKey = "product_id";\n'
        'constexpr std::string_view kSerialNumberKey = "serial_number";\n'
        'constexpr std::string_view kUsbDriverKey = "usb_driver";\n',
        '#if BUILDFLAG(IS_WIN)\n'
        'constexpr std::string_view kDeviceInstanceIdKey = "device_instance_id";\n'
        '#else\n'
        'constexpr std::string_view kVendorIdKey = "vendor_id";\n'
        'constexpr std::string_view kProductIdKey = "product_id";\n'
        'constexpr std::string_view kSerialNumberKey = "serial_number";\n'
        '#if BUILDFLAG(IS_MAC)\n'
        'constexpr std::string_view kUsbDriverKey = "usb_driver";\n'
        '#endif\n'
        '#endif\n',
        1,
    ),
)

# 4. electron_renderer_client.cc: 2-arg GetSupportedKeySystemsCB
rep_electron(
    "shell/renderer/electron_renderer_client.cc",
    lambda t: t.replace(
        "  std::move(cb).Run({});\n  return nullptr;",
        "  std::move(cb).Run({}, {});\n  return nullptr;",
        1,
    ),
)

# 5. electron_sandboxed_renderer_client.cc: 2-arg GetSupportedKeySystemsCB
rep_electron(
    "shell/renderer/electron_sandboxed_renderer_client.cc",
    lambda t: t.replace(
        "  std::move(cb).Run({});\n  return nullptr;",
        "  std::move(cb).Run({}, {});\n  return nullptr;",
        1,
    ),
)

# 6. electron_bindings.cc: undef Win32 GetProcessMemoryInfo macro after <psapi.h> and call ::K32GetProcessMemoryInfo
rep_electron(
    "shell/common/api/electron_bindings.cc",
    lambda t: t.replace(
        "#include <psapi.h>\n#endif",
        "#include <psapi.h>\n#undef GetProcessMemoryInfo\n#endif",
        1,
    ).replace(
        "  const BOOL ok = ::GetProcessMemoryInfo(\n",
        "  const BOOL ok = ::K32GetProcessMemoryInfo(\n",
        1,
    ),
)

print("All 6 Pass-8 Electron fixes applied & dual-synced cleanly!", flush=True)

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
