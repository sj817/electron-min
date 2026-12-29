import os, re, pathlib

ROOT = pathlib.Path("dist/cr161/src")
assert ROOT.exists(), f"ROOT not found: {ROOT.resolve()}"
print(f"CWD={os.getcwd()}, ROOT={ROOT.resolve()}")

def show_lines(rel, start=1, end=None, title=None):
    p = ROOT / rel
    print(f"\n=== {title or rel} ({p.stat().st_size} bytes) ===")
    if not p.exists():
        print("MISSING!")
        return
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    end = end or len(lines)
    for i in range(max(0, start-1), min(len(lines), end)):
        print(f"{i+1:4d}: {lines[i]}")

# 1. Perfetto track_event_macros.h
show_lines("third_party/perfetto/include/perfetto/tracing/internal/track_event_macros.h", 120, 285)

# 2. Check base/trace_event/ for macros that don't route through PERFETTO_INTERNAL_TRACK_EVENT_WITH_METHOD / CATEGORY_ENABLED / ADD_EMPTY_EVENT
print("\n=== base/trace_event macro scan ===")
bte = ROOT / "base/trace_event"
if bte.exists():
    for p in sorted(bte.rglob("*.h")):
        txt = p.read_text(encoding="utf-8", errors="replace")
        hits = []
        for idx, line in enumerate(txt.splitlines(), 1):
            if re.search(r"#\s*define\s+(TRACE_EVENT|INTERNAL_TRACE_EVENT)[A-Z0-9_]*\b", line):
                hits.append((idx, line.strip()))
        if hits:
            print(f"  {p.relative_to(ROOT)}: {len(hits)} defines")
            for idx, l in hits[:8]:
                if any(k in l for k in ["BINARY_EFFICIENT", "LEGACY", "EMPTY", "CATEGORY_ENABLED", "ADD_TRACE_EVENT"]):
                    print(f"    {idx}: {l}")

# 3. media/filters/BUILD.gn relevant lines
mf_gn = (ROOT / "media/filters/BUILD.gn").read_text(encoding="utf-8", errors="replace").splitlines()
print(f"\n=== media/filters/BUILD.gn ({len(mf_gn)} lines) ===")
kws = ["opus", "decrypting", "media_foundation_audio_decoder", "ffmpeg", "is_android", "third_party/opus", "sources -=", "media_use_ffmpeg"]
for i, line in enumerate(mf_gn, 1):
    low = line.lower()
    if any(k in low for k in kws):
        print(f"{i:4d}: {line}")

# 4. media/renderers/default_decoder_factory.cc
show_lines("media/renderers/default_decoder_factory.cc", 1, 250)

# 5. Scan media/ for OpusAudioDecoder, Decrypting*Decoder, DecryptingDemuxerStream, MediaFoundationAudioDecoder callers
print("\n=== media/ symbol callers ===")
syms = ["OpusAudioDecoder", "DecryptingAudioDecoder", "DecryptingVideoDecoder", "DecryptingDemuxerStream", "opus_audio_decoder", "decrypting_audio_decoder", "decrypting_video_decoder", "decrypting_demuxer_stream", "MediaFoundationAudioDecoder"]
sym_hits = {s: [] for s in syms}
for base_dir in ["media", "content/renderer/media", "content/browser/media"]:
    d = ROOT / base_dir
    if not d.exists():
        continue
    for p in d.rglob("*"):
        if p.suffix not in (".cc", ".h", ".gn", ".gni", ".mm"):
            continue
        if "unittest" in p.name or "test" in p.name.lower() or "fuzzer" in p.name.lower():
            continue
        try:
            txt = p.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        rel = str(p.relative_to(ROOT)).replace("\\", "/")
        for s in syms:
            if s in txt:
                sym_hits[s].append(rel)
for s, files in sym_hits.items():
    print(f"  {s} ({len(files)}): {files[:20]}")

# 6. Scan media/ for unguarded FFmpeg references (quick heuristic)
print("\n=== media/ FFmpeg references ===")
ffmpeg_tokens = ["FFmpegGlue", "FFmpegDemuxer", "AudioFileReader", "ffmpeg_common", "ffmpeg_decoding_loop", "ffmpeg_memory_protocol"]
ff_files = {}
for base_dir in ["media"]:
    d = ROOT / base_dir
    for p in d.rglob("*"):
        if p.suffix not in (".cc", ".h"):
            continue
        if "test" in p.name.lower() or "fuzzer" in p.name.lower() or "ffmpeg_" in p.name.lower():
            continue
        try:
            txt = p.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        found = [t for t in ffmpeg_tokens if t in txt]
        if found:
            has_guard = ("USE_FFMPEG" in txt or "ENABLE_FFMPEG" in txt or "media_use_ffmpeg" in txt)
            rel = str(p.relative_to(ROOT)).replace("\\", "/")
            ff_files[rel] = (found, has_guard)
for rel, (found, has_guard) in sorted(ff_files.items()):
    print(f"  {'[GUARDED]' if has_guard else '[NO_GUARD!]'} {rel}: {found}")

# 7. ANGLE GLES1 check
print("\n=== ANGLE GLES1 check ===")
angle_root = ROOT / "third_party/angle"
for p in [angle_root / "BUILD.gn", angle_root / "src/libANGLE/GLES1Renderer.cpp", angle_root / "src/libANGLE/GLES1Renderer.h"]:
    print(f"  {p.relative_to(ROOT)}: exists={p.exists()}, size={p.stat().st_size if p.exists() else 0}")

angle_gn = (angle_root / "BUILD.gn").read_text(encoding="utf-8", errors="replace").splitlines()
print("  ANGLE BUILD.gn GLES1 lines:")
for i, l in enumerate(angle_gn, 1):
    if "gles1" in l.lower() or "GLES1" in l:
        print(f"    {i:4d}: {l}")

ctx_cpp = (angle_root / "src/libANGLE/Context.cpp").read_text(encoding="utf-8", errors="replace").splitlines()
print("  Context.cpp GLES1Renderer lines:")
g1_hits = [(i, l.strip()) for i, l in enumerate(ctx_cpp, 1) if "GLES1Renderer" in l or "mGLES1Renderer" in l]
print(f"    total={len(g1_hits)}")
for i, l in g1_hits[:20]:
    print(f"    {i:5d}: {l}")

g1_cpp = (angle_root / "src/libANGLE/GLES1Renderer.cpp").read_text(encoding="utf-8", errors="replace").splitlines()
print(f"  GLES1Renderer.cpp total lines={len(g1_cpp)}, public method defs:")
for i, l in enumerate(g1_cpp, 1):
    if "GLES1Renderer::" in l:
        print(f"    {i:4d}: {l}")
