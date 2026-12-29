"""Final 1-second micro-verification before writing apply_v020_size_cuts.py."""
import subprocess as sp
from pathlib import Path

REPO = Path("D:/Github/electron")
SRC = REPO / "dist/cr161/src"
q_py = REPO / "dist/webview3/cut2/q.py"

def run_q(*args):
    r = sp.run(["python", str(q_py), *args], capture_output=True, text=True)
    for l in r.stdout.splitlines():
        if "_unittest" not in l and "_browsertest" not in l and "/test/" not in l:
            print(" ", l)

def show_lines(rel_path, start, end):
    p = SRC / rel_path
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    print(f"--- {rel_path}:{start}-{end} ---")
    for i in range(max(1, start), min(len(lines), end) + 1):
        print(f"  {i:5d}: {lines[i-1]}")

print("1. device/bluetooth/ includes in content:")
run_q("device/bluetooth/", "content/browser", "content/public/browser")

print("\n2. device/fido/ includes in content (excluding content/browser/webauth):")
r = sp.run(["python", str(q_py), "device/fido/", "content/browser", "content/public/browser"], capture_output=True, text=True)
for l in r.stdout.splitlines():
    if "content/browser/webauth/" not in l and "_unittest" not in l and "_browsertest" not in l:
        print(" ", l)

print("\n3. DefaultAuthenticatorRequestClientDelegate & AuthenticatorEnvironment outside webauth:")
run_q("DefaultAuthenticatorRequestClientDelegate", "content")
run_q("AuthenticatorEnvironment", "content/public")
show_lines("content/public/browser/authenticator_request_client_delegate.cc", 1, 70)
show_lines("content/public/browser/web_authentication_delegate.cc", 1, 70)

print("\n4. services/network/trust_tokens/ includes outside trust_tokens/:")
r = sp.run(["python", str(q_py), "services/network/trust_tokens/", "services/network"], capture_output=True, text=True)
for l in r.stdout.splitlines():
    if not l.startswith("services/network/trust_tokens/") and "_unittest" not in l:
        print(" ", l)

print("\n5. MediaInternals external callers in content/browser:")
r = sp.run(["python", str(q_py), "MediaInternals", "content/browser"], capture_output=True, text=True)
for l in r.stdout.splitlines():
    if "media_internals" not in l.split(":", 1)[0] and "_unittest" not in l:
        print(" ", l)

print("\n6. WebBluetoothService in content/browser:")
r = sp.run(["python", str(q_py), "WebBluetoothService", "content/browser"], capture_output=True, text=True)
for l in r.stdout.splitlines():
    if "content/browser/bluetooth/" not in l and "_unittest" not in l:
        print(" ", l)

print("\n7. services/network/network_service.cc:1100-1128 & network_context.cc:828-844,3410-3422:")
show_lines("services/network/network_service.cc", 1100, 1128)
show_lines("services/network/network_context.cc", 828, 844)
show_lines("services/network/network_context.cc", 3410, 3422)
show_lines("services/network/network_context.h", 78, 92)
show_lines("services/network/network_context.h", 665, 676)
show_lines("services/network/network_context.h", 1082, 1092)
