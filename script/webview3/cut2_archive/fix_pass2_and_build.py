import os, re, subprocess as sp, sys

src = "D:/Github/electron/dist/cr161/src"

def rep(rel, fn):
    p = os.path.join(src, rel)
    raw = open(p, "rb").read()
    nl = b"\r\n" if b"\r\n" in raw else b"\n"
    old_t = raw.decode("utf-8").replace("\r\n", "\n")
    new_t = fn(old_t)
    assert new_t != old_t, f"No change in {rel}"
    open(p + ".tmp_p2", "wb").write(new_t.encode("utf-8").replace(b"\n", nl))
    os.replace(p + ".tmp_p2", p)
    print("Fixed:", rel, flush=True)

# 1. Decouple components/services/unzip from third_party/ced completely
rep("components/services/unzip/BUILD.gn",
    lambda t: t.replace('    "//third_party/ced",\n', '', 1))

rep("components/services/unzip/public/cpp/unzip.h",
    lambda t: t.replace(
        '#include "third_party/ced/util/encodings/encodings.h"\n',
        'enum Encoding : int {\n'
        '  ASCII_7BIT = 1,\n'
        '  UTF8 = 2,\n'
        '  UNKNOWN_ENCODING = 26,\n'
        '  NUM_ENCODINGS = 99,\n'
        '};\n',
        1,
    ))

def fix_unzipper_impl(t):
    t = t.replace('#include "third_party/ced/compact_enc_det/compact_enc_det.h"\n', '', 1)
    t = re.sub(
        r"// Reads the given ZIP archive[\s\S]*?return result;\n\}\n\n",
        "",
        t,
        count=1,
    )
    t = re.sub(
        r"Encoding GetEncoding\(const base::File& zip_file\) \{[\s\S]*?return encoding;\n\}\n\n",
        "",
        t,
        count=1,
    )
    t = re.sub(
        r'  std::string encoding_name;\n  if \(set_options->encoding == "auto"\) \{[\s\S]*?  \} else \{\n    encoding_name = set_options->encoding;\n  \}',
        '  std::string encoding_name;\n  if (set_options->encoding != "auto") {\n    encoding_name = set_options->encoding;\n  }',
        t,
        count=1,
    )
    t = re.sub(
        r"void UnzipperImpl::DetectEncoding\(base::File zip_file,\n                                  DetectEncodingCallback callback\) \{[\s\S]*?\}",
        "void UnzipperImpl::DetectEncoding(base::File zip_file,\n                                  DetectEncodingCallback callback) {\n  DCHECK(zip_file.IsValid());\n  std::move(callback).Run(26 /* UNKNOWN_ENCODING */);\n}",
        t,
        count=1,
    )
    return t

rep("components/services/unzip/unzipper_impl.cc", fix_unzipper_impl)

# 2. Clean remaining unreachable code & unused helper in base/trace_event/memory_dump_manager.cc
def fix_mdm2(t):
    t = re.sub(
        r"// Temporary \(until scheduler is moved[\s\S]*?global_dump_fn\.Run\(dump_type, level_of_detail\);\n\}\n\n",
        "",
        t,
        count=1,
    )
    t = re.sub(
        r"(void MemoryDumpManager::CreateProcessDump\([\s\S]*?    std::move\(callback\)\.Run\(ProcessMemoryDumpOutcome::kSuccess, args\.dump_guid,\n                            std::make_unique<ProcessMemoryDump>\(md_args\)\);\n  \}\n)  return;\n[\s\S]*?\n\}\n\n// Invokes OnMemoryDump",
        r"\1}\n\n// Invokes OnMemoryDump",
        t,
        count=1,
    )
    t = re.sub(
        r"(void MemoryDumpManager::SetupForTracing\(\n    const TraceConfig::MemoryDumpConfig& memory_dump_config\) \{\n  // WebView3 C1:[^\n]*\n)  return;\n[\s\S]*?\n\}\n\nvoid MemoryDumpManager::TeardownForTracing\(\)",
        r"\1  (void)memory_dump_config;\n}\n\nvoid MemoryDumpManager::TeardownForTracing()",
        t,
        count=1,
    )
    t = re.sub(
        r"(void MemoryDumpManager::TeardownForTracing\(\) \{\n  // WebView3 C1:[^\n]*\n)  return;\n[\s\S]*?\n\}\n\nMemoryDumpManager::ProcessMemoryDumpAsyncState::",
        r"\1}\n\nMemoryDumpManager::ProcessMemoryDumpAsyncState::",
        t,
        count=1,
    )
    return t

rep("base/trace_event/memory_dump_manager.cc", fix_mdm2)

# 3. Clean 12 entries in generated_in_modules.gni & 4 entries in generated_in_core.gni
mod_drop = [
    "v8_webcodecs_error_callback.h",
    "v8_webcodecs_error_callback.cc",
    "v8_video_encoder_encode_options_for_av_1.cc",
    "v8_video_encoder_encode_options_for_av_1.h",
    "v8_video_encoder_encode_options_for_vp_9.cc",
    "v8_video_encoder_encode_options_for_vp_9.h",
    "v8_file_system_change_type.h",
    "v8_file_system_change_type.cc",
    "v8_sync_iterator_media_key_status_map.h",
    "v8_sync_iterator_media_key_status_map.cc",
    "v8_union_mediakeystatus_undefined.cc",
    "v8_union_mediakeystatus_undefined.h",
]
core_drop = [
    "v8_performance_scroll_timing.h",
    "v8_performance_scroll_timing.cc",
    "v8_union_arraybufferallowshared_arraybufferviewallowshared_readablestream.cc",
    "v8_union_arraybufferallowshared_arraybufferviewallowshared_readablestream.h",
]

def drop_gni_entries(t, names):
    out = []
    removed = 0
    for line in t.splitlines(True):
        if any(f"/{n}\"" in line for n in names):
            removed += 1
            continue
        out.append(line)
    assert removed == len(names), f"Expected to remove {len(names)}, removed {removed}"
    return "".join(out)

rep("third_party/blink/renderer/bindings/generated_in_modules.gni",
    lambda t: drop_gni_entries(t, mod_drop))
rep("third_party/blink/renderer/bindings/generated_in_core.gni",
    lambda t: drop_gni_entries(t, core_drop))

env = dict(os.environ, PYTHONUTF8="1", DEPOT_TOOLS_UPDATE="0", DEPOT_TOOLS_WIN_TOOLCHAIN="0")
env["PATH"] = r"D:\Github\depot_tools;" + env.get("PATH", "")
gn = os.path.join(src, "buildtools/win/gn.exe")
siso = os.path.join(src, "third_party/siso/cipd/siso.exe")
lock = "D:/Github/electron/script/webview3/lock.py"

print("Running gn gen out/WebView3Release ...", flush=True)
r0 = sp.run([sys.executable, lock, "build", "--", gn, "gen", "out/WebView3Release"], cwd=src, env=env)
if r0.returncode != 0:
    sys.exit(r0.returncode)

cmd = [sys.executable, lock, "build", "--", siso, "ninja", "-C", "out/WebView3Release", "-offline", "-local_jobs=12", "-k", "100", "electron", "electron:electron_dist_zip"]
print("Running:", " ".join(cmd), flush=True)
r1 = sp.run(cmd, cwd=src, env=env)
sys.exit(r1.returncode)
