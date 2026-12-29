"""Read-only exact context dump for every remaining edit site in v0.2.0."""
import subprocess as sp
from pathlib import Path

REPO = Path("D:/Github/electron")
SRC = REPO / "dist/cr161/src"
q_py = REPO / "dist/webview3/cut2/q.py"

def show_lines(rel_path, start, end):
    p = SRC / rel_path
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    print(f"--- {rel_path}:{start}-{end} (total {len(lines)}) ---")
    for i in range(max(1, start), min(len(lines), end) + 1):
        print(f"  {i:5d}: {lines[i-1]}")

def run_q(*args):
    r = sp.run(["python", str(q_py), *args], capture_output=True, text=True)
    print(r.stdout.strip())

print("=== 1. Blink modules touchpoints ===")
run_q("v8_document.h", "third_party/blink/renderer")
show_lines("third_party/blink/renderer/modules/modules_initializer.cc", 40, 70)
show_lines("third_party/blink/renderer/modules/modules_initializer.cc", 185, 290)
run_q("MediaControlsRotateToFullscreenDelegate", "third_party/blink/renderer/modules/media_controls")
run_q("MediaControlsOrientationLockDelegate", "third_party/blink/renderer/modules/media_controls")
run_q("image_capture", "third_party/blink/renderer/modules/mediastream")
run_q("ImageCapture", "third_party/blink/renderer/modules/mediastream")
show_lines("third_party/blink/renderer/modules/event_target_modules_names.json5", 1, 90)

print("\n=== 2. WebAuthn & WebBluetooth touchpoints ===")
run_q("content/browser/bluetooth/", "content")
run_q("content/browser/webauth/", "content")
show_lines("content/browser/webauth/webauth_request_security_checker_impl.h", 1, 60)
show_lines("content/browser/webauth/webauth_request_security_checker_impl.cc", 1, 45)
show_lines("content/browser/payments/stub_secure_payment_confirmation_service.h", 1, 75)
show_lines("content/browser/payments/stub_secure_payment_confirmation_service.cc", 1, 95)
show_lines("content/browser/renderer_host/render_frame_host_impl.cc", 15898, 15922)
show_lines("content/browser/storage_partition_impl.cc", 1648, 1665)

# Find bluetooth/fido/webauth/echo_ai lines in content/browser/BUILD.gn
cb_gn = (SRC / "content/browser/BUILD.gn").read_text(encoding="utf-8").splitlines()
print("--- content/browser/BUILD.gn hits for bluetooth/fido/webauth/echo_ai ---")
for idx, l in enumerate(cb_gn, 1):
    if any(k in l for k in ("bluetooth", "fido", "webauth", "echo_ai", "media_internals")):
        print(f"  {idx:5d}: {l}")

print("\n=== 3. Network service touchpoints ===")
show_lines("services/network/BUILD.gn", 35, 65)
show_lines("services/network/BUILD.gn", 275, 320)
run_q("DeviceBoundSessionManager", "services/network")
run_q("WebBundleManager", "services/network")
run_q("MaybeCreateDurableMessageWriter", "services/network")
run_q("TrustToken", "services/network")
show_lines("net/BUILD.gn", 1060, 1082)
