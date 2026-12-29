"""Create WebView3 v0.1.0 (v34 cut2) snapshots, outer main-repo commit, and PGP-signed annotated tags."""

import os
import re
import shutil
import subprocess as sp
import tempfile
from pathlib import Path

ROOT = Path("D:/Github/electron")
SRC = ROOT / "dist/cr161/src"
CREATE_NO_WINDOW = getattr(sp, "CREATE_NO_WINDOW", 0x08000000)

ALLOWED_NEW_EXT = re.compile(r"\.(cc|h|inc|js|ts|tq|gn|gni|mojom|idl|json5?|py|css|html)$")


def run_git(cwd, args, env=None, check=True):
    r = sp.run(
        ["git", "-c", "core.autocrlf=false", "-c", "core.safecrlf=false", *args],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=CREATE_NO_WINDOW,
    )
    if check and r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} in {cwd} failed ({r.returncode}):\n{r.stderr}")
    return r


def tag_if_absent(repo, tag_name, target_commit, msg):
    exists = run_git(repo, ["rev-parse", "-q", "--verify", f"refs/tags/{tag_name}"], check=False).returncode == 0
    if exists:
        print(f"  [skip existing tag] {repo.name}: {tag_name}", flush=True)
        return
    run_git(repo, ["tag", "-s", "-a", tag_name, target_commit, "-m", msg])
    print(f"  [tagged] {repo.name}: {tag_name} -> {target_commit[:10]}", flush=True)


def snap_subrepo(repo: Path, parent_ref: str, dirs: list[str], tag_msg: str):
    print(f"=== Snapshotting {repo} ===", flush=True)
    git_dir = Path(run_git(repo, ["rev-parse", "--absolute-git-dir"]).stdout.strip())
    if not git_dir.is_absolute():
        git_dir = (repo / git_dir).resolve()

    with tempfile.TemporaryDirectory(prefix="wv3_idx_") as td:
        tmp_idx = Path(td) / "index"
        shutil.copy2(git_dir / "index", tmp_idx)
        env = dict(os.environ, GIT_INDEX_FILE=str(tmp_idx))

        valid_dirs = []
        for d in dirs:
            ls = run_git(repo, ["ls-files", "--", d], env=env, check=False).stdout.strip()
            if ls or (repo / d).exists():
                valid_dirs.append(d)

        run_git(repo, ["add", "-u", "--", *valid_dirs], env=env)
        untracked = run_git(repo, ["ls-files", "-o", "--exclude-standard", "--", *valid_dirs], env=env).stdout.splitlines()
        new_files = [
            f for f in untracked
            if ALLOWED_NEW_EXT.search(f)
            and not f.startswith(("out/", "dist/", "node_modules/", "spec/node_modules/"))
        ]
        if new_files:
            new_list = Path(td) / "new_files.txt"
            new_list.write_text("\n".join(new_files) + "\n", encoding="utf-8")
            run_git(repo, ["add", f"--pathspec-from-file={new_list}"], env=env)

        tree = run_git(repo, ["write-tree"], env=env).stdout.strip()
        commit = run_git(
            repo,
            ["commit-tree", "-S", tree, "-p", parent_ref, "-m", "release: WebView3 v0.1.0 (v34 cut2)"],
            env=env,
        ).stdout.strip()
        run_git(repo, ["update-ref", "refs/webview3/v0.1.0", commit])
        stat = run_git(repo, ["diff", "--shortstat", parent_ref, commit]).stdout.strip()
        print(f"  refs/webview3/v0.1.0 = {commit[:10]} ({stat}, new_files={len(new_files)})", flush=True)

        tag_if_absent(repo, "webview3-v0.1.0", commit, tag_msg)
        tag_if_absent(repo, "v0.1.0", commit, tag_msg)
        return commit


TAG_SUMMARY = (
    "WebView3 v0.1.0 (v34 cut2, Electron 47 / Chromium 161 / V8 16.1 / Windows x64): "
    "electron.exe 151.39 MiB (7z runtime 48.37 MiB), blank window 10.54 MiB USS, "
    "massCode active 39.4 MiB USS, idle compressed 12.8 to 13.1 MiB USS"
)

c_v8 = snap_subrepo(SRC / "v8", "refs/webview3/before-cut2", ["src", "include", "BUILD.gn", "gni", "tools"], TAG_SUMMARY)
c_node = snap_subrepo(SRC / "third_party/electron_node", "refs/webview3/before-cut2", ["src", "lib", "deps", "node.gyp"], TAG_SUMMARY)
c_perf = snap_subrepo(SRC / "third_party/perfetto", "refs/webview3/before-cut2", ["src", "include", "gn", "BUILD.gn"], TAG_SUMMARY)
c_src = snap_subrepo(
    SRC,
    "refs/webview3/before-cut2",
    [
        "content", "third_party/blink", "third_party/libxslt", "third_party/skia",
        "components", "services", "net", "base", "cc", "media", "ui", "gpu",
        "extensions", "mojo", "storage", "build", "skia", "chrome", "device",
        "url", "printing", "ipc", "sandbox", "gin", "crypto", "pdf", "tools",
    ],
    TAG_SUMMARY,
)
c_inner_e = snap_subrepo(
    SRC / "electron",
    "refs/webview3/cut2-wave5-868k",
    ["BUILD.gn", "filenames.gni", "filenames.auto.gni", "build", "buildflags", "chromium_src", "lib", "shell", "spec", "typings"],
    TAG_SUMMARY,
)

print("=== Committing outer D:/Github/electron on min-electron/core-cut ===", flush=True)
run_git(ROOT, ["add", "-u"])
if (ROOT / "patches/v8/perf_one_internalized_string.patch").exists():
    run_git(ROOT, ["add", "patches/v8/perf_one_internalized_string.patch"])

staged = run_git(ROOT, ["diff", "--cached", "--shortstat"]).stdout.strip()
print("  Outer staged:", staged, flush=True)

commit_msg = f"""release: WebView3 v0.1.0 (v34 dual-kernel cut2)

Complete V8 16.1 + Chromium 161 / Blink dual-kernel deep trimming (cut2,
-878,348 lines across 5,301 files) and Official ThinLTO + PGO verification:

- Binary: electron.exe 158,743,552 B (151.39 MiB, -22.0% vs v32), full 7z
  runtime 48.37 MiB (45.58 MiB without legacy SwiftShader/D3D/credits).
- Memory (USS, without working-set flushing):
  - Blank sandboxed window (uncompressed): 10.54 MiB (7.77 main + 2.77 tab)
  - massCode editor open (active, uncompressed): 39.4 MiB (14.80 + 24.63)
  - massCode editor open (idle compressed): 12.8-13.1 MiB (6.89 + 6.12)
- Kernel sub-repository snapshot commits (refs/webview3/v0.1.0 & webview3-v0.1.0):
  - chromium/src: {c_src[:10]}
  - v8:           {c_v8[:10]}
  - electron_node:{c_node[:10]}
  - perfetto:     {c_perf[:10]}
  - src/electron: {c_inner_e[:10]}
"""

run_git(ROOT, ["commit", "-S", "-m", commit_msg])
c_outer = run_git(ROOT, ["rev-parse", "HEAD"]).stdout.strip()
run_git(ROOT, ["update-ref", "refs/webview3/v0.1.0", c_outer])
print(f"  Outer HEAD committed: {c_outer[:10]}", flush=True)
tag_if_absent(ROOT, "webview3-v0.1.0", c_outer, TAG_SUMMARY)
print("=== All v0.1.0 commits & tags completed cleanly! ===", flush=True)
