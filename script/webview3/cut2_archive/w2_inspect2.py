import pathlib, re

ROOT = pathlib.Path("dist/cr161/src")

def show_lines(rel, start=1, end=None):
    p = ROOT / rel
    print(f"\n=== {rel} ({p.stat().st_size} bytes) ===")
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    for i in range(max(0, start-1), min(len(lines), end or len(lines))):
        print(f"{i+1:4d}: {lines[i]}")

show_lines("media/filters/BUILD.gn", 75, 168)
show_lines("media/filters/BUILD.gn", 285, 330)

# Check media/base/media.cc and stream_parser_factory.cc for FFmpeg / ENABLE_FFMPEG
for rel in ["media/base/media.cc", "media/filters/stream_parser_factory.cc"]:
    p = ROOT / rel
    txt = p.read_text(encoding="utf-8", errors="replace")
    hits = [(i, l) for i, l in enumerate(txt.splitlines(), 1) if any(k in l for k in ["FFMPEG", "ffmpeg", "FFmpeg", "USE_OPUS", "OPUS"])]
    print(f"\n=== {rel} ({len(hits)} hits) ===")
    for i, l in hits[:20]:
        print(f"{i:4d}: {l}")

# Check sizes of decrypting_demuxer_stream & media_foundation_audio_decoder
for rel in [
    "media/filters/opus_audio_decoder.cc",
    "media/filters/decrypting_audio_decoder.cc",
    "media/filters/decrypting_video_decoder.cc",
    "media/filters/decrypting_demuxer_stream.cc",
    "media/filters/win/media_foundation_audio_decoder.cc",
]:
    p = ROOT / rel
    print(f"SIZE {rel}: {p.stat().st_size if p.exists() else 'MISSING'}")

# Check all GLES1Renderer callers in third_party/angle/src/libANGLE
print("\n=== ANGLE GLES1Renderer callers ===")
la = ROOT / "third_party/angle/src/libANGLE"
for p in sorted(la.rglob("*")):
    if p.suffix not in (".cpp", ".h", ".inl"):
        continue
    if "GLES1Renderer" in p.name:
        continue
    txt = p.read_text(encoding="utf-8", errors="replace")
    if "GLES1Renderer" in txt:
        hits = [(i, l.strip()) for i, l in enumerate(txt.splitlines(), 1) if "GLES1Renderer" in l]
        print(f"  {p.relative_to(ROOT)}: {hits[:5]}")

# Check ANGLE GLES1Renderer.cpp top (lines 1-95) and bottom (lines 1245-1298)
show_lines("third_party/angle/src/libANGLE/GLES1Renderer.cpp", 1, 95)
show_lines("third_party/angle/src/libANGLE/GLES1Renderer.cpp", 570, 678)
show_lines("third_party/angle/src/libANGLE/GLES1Renderer.cpp", 1245, 1298)
