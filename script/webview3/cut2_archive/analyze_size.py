"""Exact PDB module/section-contribution & compressed archive size analysis for WebView3 v0.1.0 (v34)."""

import collections
import os
import re
import shutil
import subprocess as sp
import tempfile
from pathlib import Path

src = Path("D:/Github/electron/dist/cr161/src")
out = src / "out/WebView3Release"
pdbutil = src / "third_party/llvm-build/Release+Asserts/bin/llvm-pdbutil.exe"
pdb = out / "electron.exe.pdb"
CREATE_NO_WINDOW = getattr(sp, "CREATE_NO_WINDOW", 0x08000000)

print("1. Running llvm-pdbutil on electron.exe.pdb...", flush=True)
proc = sp.Popen(
    [str(pdbutil), "dump", "-modules", "-section-contribs", str(pdb)],
    stdout=sp.PIPE,
    text=True,
    encoding="utf-8",
    errors="replace",
    creationflags=CREATE_NO_WINDOW,
)

modules = {}
tot_sizes = collections.Counter()
sec_by_comp = collections.defaultdict(lambda: collections.Counter())

# PE section index -> name from electron.exe
# 1:.text 2:.rdata 3:.data 4:.pdata ...
SEC_NAMES = {1: ".text", 2: ".rdata", 3: ".data", 4: ".pdata"}


def grp(p):
    parts = p.split("/")
    if parts[0] in ("o:", "?", "* Linker *") or ":" in parts[0]:
        return "Linker/CRT/WinSDK", "Linker/CRT/WinSDK"
    d = 2 if parts[0] == "third_party" else 1
    parent = "/".join(parts[:d])
    if parent == "third_party/blink" and len(parts) > 2 and parts[2] == "renderer":
        d += 1
    sub = "/".join(parts[: min(len(parts), d + 1)])
    return parent, sub


in_contribs = False
sample_sc = []
for line in proc.stdout:
    if not in_contribs:
        if "Section Contributions" in line:
            in_contribs = True
            continue
        m = re.match(r"\s*Mod (\d+) \| `([^`]+)", line)
        if m:
            mod_path = m.group(2).replace("\\", "/")
            if "/obj/" in mod_path:
                mod_path = mod_path.split("/obj/", 1)[-1]
            elif "local_rustc_sysroot/" in mod_path:
                mod_path = "rust_std/" + mod_path.split("local_rustc_sysroot/", 1)[-1]
            modules[int(m.group(1))] = mod_path
    else:
        if "mod =" in line:
            if len(sample_sc) < 3:
                sample_sc.append(line.strip())
            m = re.search(r"SC\[.*?\]\s+\|\s+mod = (\d+),\s+(\d+):\d+,\s+size = (\d+)", line)
            if m:
                mid, sec_idx, sz = int(m.group(1)), int(m.group(2)), int(m.group(3))
            else:
                m2 = re.search(r"mod = (\d+), .*?size = (\d+)", line)
                if not m2:
                    continue
                mid, sec_idx, sz = int(m2.group(1)), 0, int(m2.group(2))
            mp = modules.get(mid, "?")
            tot_sizes[mp] += sz
            c, _ = grp(mp)
            sec_by_comp[c][SEC_NAMES.get(sec_idx, f"sec{sec_idx}")] += sz

proc.wait()
total_attr = sum(tot_sizes.values())
print(f"Parsed {len(modules)} modules, total attributed: {total_attr:,d} B ({total_attr/1048576:.2f} MiB)", flush=True)

comp = collections.Counter()
subg = collections.Counter()
for p, sz in tot_sizes.items():
    c, s = grp(p)
    comp[c] += sz
    subg[s] += sz

print("\n=== TOP 35 COMPONENTS IN electron.exe ===", flush=True)
for c, sz in comp.most_common(35):
    sc = sec_by_comp[c]
    print(
        f"  {c:36s}: {sz/1048576:6.2f} MiB ({sz/total_attr*100:5.2f}%) "
        f"[.text={sc['.text']/1048576:5.2f}, .rdata={sc['.rdata']/1048576:5.2f}, .data={sc['.data']/1048576:4.2f}]"
    )

print("\n=== TOP 45 SUBGROUPS IN electron.exe ===", flush=True)
for s, sz in subg.most_common(45):
    print(f"  {s:48s}: {sz/1048576:6.2f} MiB ({sz:11,d} B)")

print("\n=== TARGETED DEAD-WEIGHT & DUPLICATE SUBSYSTEMS IN electron.exe ===", flush=True)
targets = {
    "Skia Graphite (skia/*graphite*)": lambda p: "skia" in p and "graphite" in p.lower(),
    "Rust ICU4X (third_party/rust/icu* + zerovec/zerotrie/tinystr/litemap/yoke)": lambda p: any(
        k in p for k in ("third_party/rust/icu", "zerovec", "zerotrie", "tinystr", "litemap", "yoke", "potential_utf", "writeable")
    ),
    "C++ ICU4C (third_party/icu/*)": lambda p: p.startswith("third_party/icu/"),
    "Rust Symphonia + RustFFT audio": lambda p: "symphonia" in p or "rustfft" in p,
    "WebPackage / SignedWebBundles / CBOR": lambda p: "web_package" in p or "cbor" in p,
    "Electron JS/Node code caches (*code_cache* + node_javascript)": lambda p: "code_cache" in p or "node_javascript" in p,
    "Mojo generated bindings (*mojom*.obj)": lambda p: "mojom" in p,
    "ANGLE (third_party/angle/*)": lambda p: p.startswith("third_party/angle/"),
    "BoringSSL (third_party/boringssl/*)": lambda p: p.startswith("third_party/boringssl/"),
    "Protobuf (third_party/protobuf/* + *pb*.obj)": lambda p: p.startswith("third_party/protobuf/") or ".pb" in p,
    "LibVPX + Dav1d + CrabbyAVIF": lambda p: any(k in p for k in ("libvpx", "dav1d", "crabbyavif")),
    "Perfetto (third_party/perfetto/* + services/tracing/*)": lambda p: p.startswith("third_party/perfetto/") or p.startswith("services/tracing/"),
    "V8 Compiler (turbofan/turboshaft/wasm compiler)": lambda p: p.startswith("v8/") and any(k in p for k in ("compiler", "turboshaft", "wasm")),
    "V8 Torque/Builtins/Snapshot": lambda p: p.startswith("v8/") and any(k in p for k in ("torque", "builtins", "snapshot", "embedded")),
    "Rust std + Crubit + PNG/Image/Skrifa/HarfRust": lambda p: p.startswith("rust_std/") or p.startswith("third_party/rust/") or "harfrust" in p,
}
for label, pred in targets.items():
    sz = sum(v for k, v in tot_sizes.items() if pred(k))
    print(f"  {label:56s}: {sz/1048576:6.2f} MiB ({sz:10,d} B)")

print("\n=== TOP 25 SINGLE LARGEST OBJECTS ===", flush=True)
for o, sz in tot_sizes.most_common(25):
    print(f"  {o:65s}: {sz/1048576:6.2f} MiB ({sz:10,d} B)")

# Test real 7z BCJ2+LZMA2 compression on:
# (A) electron.exe alone
# (B) Lean Win10/11 runtime (without vk_swiftshader.dll, vulkan-1.dll, d3dcompiler_47.dll, LICENSES.chromium.html, electron_wer.dll)
# (C) Lean Win10/11 runtime ALSO without icudtl.dat (using Windows system icu.dll)
sevenz = src / "third_party/lzma_sdk/bin/win64/7za.exe"
rt = Path("D:/Github/electron/dist/webview3/Release-x64-v34/runtime")
tmp_root = Path(tempfile.mkdtemp(prefix="wv3_7z_"))
try:
    def run7z(name, files):
        arc = tmp_root / f"{name}.7z"
        stage = tmp_root / name
        stage.mkdir(parents=True, exist_ok=True)
        raw_total = 0
        for f in files:
            rel = f.relative_to(rt)
            dst = stage / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(f, dst)
            except OSError:
                shutil.copy2(f, dst)
            raw_total += f.stat().st_size
        sp.run(
            [
                str(sevenz), "a", "-t7z",
                "-m0=BCJ2", "-m1=LZMA2:d=128m:fb=273", "-m2=LZMA2:d=24", "-m3=LZMA2:d=24",
                "-mb0:1", "-mb0s1:2", "-mb0s2:3", "-mx=9", "-mmt=8",
                str(arc), ".",
            ],
            cwd=stage,
            capture_output=True,
            creationflags=CREATE_NO_WINDOW,
        )
        csz = arc.stat().st_size
        print(f"  [{name:32s}] Raw={raw_total/1048576:6.2f} MiB -> 7z(BCJ2+LZMA2)={csz/1048576:6.2f} MiB ({csz:,d} B / {csz/1000000:.2f} MB)", flush=True)

    print("\n=== REAL 7z (BCJ2 + LZMA2 -mx=9) COMPRESSED ARCHIVE BENCHMARKS ===", flush=True)
    all_files = [f for f in rt.rglob("*") if f.is_file() and f.name != "v8_read_only_heap.bin"]
    run7z("full_v0.1.0_runtime", all_files)

    drop_dlls = {"vk_swiftshader.dll", "vk_swiftshader_icd.json", "vulkan-1.dll", "d3dcompiler_47.dll", "LICENSES.chromium.html", "electron_wer.dll"}
    lean_files = [f for f in all_files if f.name not in drop_dlls]
    run7z("win11_no_swiftshader_d3d_lic", lean_files)

    sys_icu_files = [f for f in lean_files if f.name not in {"icudtl.dat", "ffmpeg.dll"}]
    run7z("core_exe_paks_only", sys_icu_files)
finally:
    shutil.rmtree(tmp_root, ignore_errors=True)
