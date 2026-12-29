#!/usr/bin/env python3
"""electron-min 47.0.0-min.1: Regenerate generated_in_modules.gni from web_idl_database.pickle.
Usage: python3 dist/electron-min/regen_v050_blink_idls.py [--out out/electron-minRelease] [--verify-core]
"""
import argparse, collections, os, sys
from pathlib import Path

ROOT = Path(r"D:/Github/electron")
SRC = ROOT / "dist/cr161/src"

def read_norm(path: Path):
    raw = path.read_bytes()
    return raw.decode("utf-8").replace("\r\n", "\n"), (b"\r\n" in raw)

def write_atomic(path: Path, text: str, crlf: bool):
    text = text.replace("\r\n", "\n")
    if crlf: text = text.replace("\n", "\r\n")
    tmp = path.with_name(path.name + ".wv3tmp")
    tmp.write_bytes(text.encode("utf-8"))
    os.replace(tmp, path)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="out/electron-minRelease")
    ap.add_argument("--verify-core", action="store_true")
    args = ap.parse_args()
    OUT = (SRC / args.out).resolve()
    pkl = OUT / "gen/third_party/blink/renderer/bindings/web_idl_database.pickle"
    if not pkl.exists():
        raise FileNotFoundError(f"Missing {pkl}; build web_idl_database.pickle first.")
    for rel in [
        "third_party/blink/renderer/bindings/scripts",
        "third_party/ply",
        "tools/json_comment_eater",
        "third_party/pyjson5/src",
        "third_party/blink/renderer/build/scripts",
    ]:
        sys.path.insert(0, str(SRC / rel))
    import bind_gen, web_idl
    from bind_gen.path_manager import PathManager
    bind_gen.init(
        web_idl_database_path=str(pkl),
        root_src_dir=str(SRC),
        root_gen_dir=str(OUT / "gen"),
        component_reldirs={
            web_idl.Component("core"): "third_party/blink/renderer/bindings/core/v8",
            web_idl.Component("modules"): "third_party/blink/renderer/bindings/modules/v8",
        },
    )
    db = bind_gen.package_initializer.package_initializer().web_idl_database()
    defs_map = {
        "async_iterator": [i.async_iterator for i in db.interfaces if i.async_iterator],
        "callback_function": db.callback_functions,
        "callback_interface": db.callback_interfaces,
        "dictionary": db.dictionaries,
        "enumeration": db.enumerations,
        "interface": db.interfaces,
        "namespace": db.namespaces,
        "observable_array": db.observable_arrays,
        "sync_iterator": [i.sync_iterator for i in db.interfaces if i.sync_iterator],
        "union": db.union_types,
    }
    prod_mod, test_mod = collections.defaultdict(set), collections.defaultdict(set)
    gen_posix = (OUT / "gen").as_posix()
    def to_gn(path_s: str) -> str:
        pp = path_s.replace("\\", "/").lstrip("/")
        if pp.startswith("third_party/"): return f"$root_gen_dir/{pp}"
        if pp.startswith(gen_posix.lstrip("/") + "/"): return f"$root_gen_dir/{pp[len(gen_posix.lstrip('/'))+1:]}"
        if "/gen/" in pp: return f"$root_gen_dir/{pp.split('/gen/', 1)[1]}"
        raise RuntimeError(f"Unexpected PathManager path: {path_s}")
    for kind, defs in defs_map.items():
        for d in defs:
            if kind == "callback_function" and d.identifier in ("OnErrorEventHandlerNonNull", "OnBeforeUnloadEventHandlerNonNull"):
                continue
            pm = PathManager(d)
            tgt = test_mod if d.code_generator_info.for_testing else prod_mod
            if str(pm.api_component) == "modules":
                tgt[kind].add(to_gn(pm.api_path(ext="cc"))); tgt[kind].add(to_gn(pm.api_path(ext="h")))
            if pm.is_cross_components and str(pm.impl_component) == "modules":
                tgt[kind].add(to_gn(pm.impl_path(ext="cc"))); tgt[kind].add(to_gn(pm.impl_path(ext="h")))
    lines = ["# Copyright 2020 The Chromium Authors", "# Use of this source code is governed by a BSD-style license that can be", "# found in the LICENSE file.", "", "# AUTO-GENERATED for electron-min 47.0.0-min.1 from web_idl_database.pickle", ""]
    for var, kind in [
        ("generated_async_iterator_sources_in_modules", "async_iterator"),
        ("generated_callback_function_sources_in_modules", "callback_function"),
        ("generated_callback_interface_sources_in_modules", "callback_interface"),
        ("generated_dictionary_sources_in_modules", "dictionary"),
        ("generated_enumeration_sources_in_modules", "enumeration"),
        ("generated_interface_sources_in_modules", "interface"),
        ("generated_namespace_sources_in_modules", "namespace"),
        ("generated_observable_array_sources_in_modules", "observable_array"),
        ("generated_sync_iterator_sources_in_modules", "sync_iterator"),
        ("generated_typedef_sources_in_modules", None),
        ("generated_union_sources_in_modules", "union"),
    ]:
        items = sorted(prod_mod[kind]) if kind else []
        lines.append(f"{var} = [")
        lines.extend(f'  "{it}",' for it in items)
        lines.extend(["]", ""])
    lines.extend([
        "generated_interface_extra_sources_in_modules = [",
        '  "$root_gen_dir/third_party/blink/renderer/bindings/modules/v8/init_idl_interfaces.cc",',
        '  "$root_gen_dir/third_party/blink/renderer/bindings/modules/v8/init_idl_interfaces.h",',
        "]", "",
        "generated_dictionary_sources_for_testing_in_modules = [",
        *[f'  "{it}",' for it in sorted(test_mod["dictionary"])], "]", "",
        "generated_enumeration_sources_for_testing_in_modules = [",
        *[f'  "{it}",' for it in sorted(test_mod["enumeration"])], "]", "",
        "generated_interface_sources_for_testing_in_modules = [",
        *[f'  "{it}",' for it in sorted(test_mod["interface"])], "]", "",
        "generated_interface_extra_sources_for_testing_in_modules = [",
        '  "$root_gen_dir/third_party/blink/renderer/bindings/modules/v8/init_idl_interfaces_for_testing.cc",',
        '  "$root_gen_dir/third_party/blink/renderer/bindings/modules/v8/init_idl_interfaces_for_testing.h",',
        "]", "",
    ])
    gmod = SRC / "third_party/blink/renderer/bindings/generated_in_modules.gni"
    _, crlf = read_norm(gmod)
    write_atomic(gmod, "\n".join(lines), crlf)
    print(f"Updated generated_in_modules.gni: interfaces={len(prod_mod['interface'])//2}, dictionaries={len(prod_mod['dictionary'])//2}, unions={len(prod_mod['union'])//2}")
    removed_tokens = ["webcodecs", "video_frame", "audio_data", "encoded_audio_chunk", "encoded_video_chunk", "storage_quota", "paint_worklet", "notification", "plugin_array", "mime_type_array"]
    gmod_text = "\n".join(lines)
    rem_hits = [l.strip() for l in gmod_text.splitlines() if any(tok in l.lower() for tok in removed_tokens)]
    print(f"v0.6.0 removed module residual hits in generated_in_modules.gni: {len(rem_hits)}")
    for h in rem_hits[:20]:
        print("  RESIDUAL:", h)
    if args.verify_core:
        gcore = SRC / "third_party/blink/renderer/bindings/generated_in_core.gni"
        ct, _ = read_norm(gcore)
        bad = ["service_worker","cache_storage","media_stream","media_source","screen_details","screen_orientation","notification_event","crop_target","restriction_target","dom_file_system"]
        hits = [l.strip() for l in ct.splitlines() if any(k in l for k in bad)]
        print(f"generated_in_core.gni residual hits: {len(hits)}")
        for h in hits[:20]: print(" ", h)

if __name__ == "__main__":
    main()
