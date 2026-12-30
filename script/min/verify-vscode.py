#!/usr/bin/env python3
"""electron-min x VS Code 1.148.0 zero-external-patch E2E verification suite.

Phase A: 100% pure unmodified VS Code Junction bare launch (18s) with
         folderOpen ConPTY shell task + process tree sampling + log audit.
Phase B: Isomorphic resources/app Junctions + boot.cjs offscreen bootstrapper (x=-2400, y=-2400) importing
         unmodified VS Code out/main.js directly for BroadcastChannel,
         navigator.locks, Monaco syntax tokens/Worker, sendInputEvent edit +
         Ctrl+S disk persistence, terminal DOM mount, and capturePage() PNG.

Safety: unique ElectronMin-VSCode-Test.exe only; never matches/kills Code.exe;
never touches %APPDATA%/Code or %USERPROFILE%/.vscode; unlinks Junctions first.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time
import zlib
from pathlib import Path
from typing import Any

TEST_EXE_NAME = "ElectronMin-VSCode-Test.exe"
DEFAULT_RUNTIME = r"D:/Github/electron/dist/electron-min/Release-x64/runtime"
DEFAULT_VSCODE_APP = r"C:/Users/Administrator/AppData/Local/Programs/Microsoft VS Code/661626d0e7/resources/app"
DEFAULT_OUT_JSON = r"D:/Github/electron/dist/electron-min/vscode_e2e_report.json"
DEFAULT_SCREENSHOT = r"D:/Github/electron/dist/electron-min/vscode_e2e_capture.png"
DEFAULT_TERMINAL_SCREENSHOT = r"D:/Github/electron/dist/electron-min/vscode_terminal_unblurred.png"
DEFAULT_TMP_DIR = r"D:/Github/electron/dist/electron-min/vscode_e2e_tmp"
EDIT_MARKER = "export const electronMinMonacoEdit = 2026;"
CONPTY_MARKER = "ELECTRON_MIN_CONPTY_OK"


def _log(msg: str) -> None:
    print(f"[verify_vscode_e2e] {msg}", flush=True)


def _assert_safe_proc_name(name: str) -> None:
    low = name.strip().lower()
    if low != TEST_EXE_NAME.lower():
        raise RuntimeError(f"Refusing unsafe process target: {name}")


def link_or_copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        dst.unlink()
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def stage_runtime(runtime_dir: Path, dst_dir: Path) -> Path:
    if not runtime_dir.is_dir():
        raise FileNotFoundError(f"Runtime dir not found: {runtime_dir}")
    dst_dir.mkdir(parents=True, exist_ok=True)
    for root, _dirs, files in os.walk(runtime_dir):
        rel = Path(root).relative_to(runtime_dir)
        for fn in files:
            out_name = TEST_EXE_NAME if (rel == Path(".") and fn.lower() in ("electron.exe", "electron")) else fn
            link_or_copy(Path(root) / fn, dst_dir / rel / out_name)
    exe = dst_dir / TEST_EXE_NAME
    if not exe.is_file():
        raise FileNotFoundError(f"Staged exe missing: {exe}")
    return exe


def remove_junction(link_path: Path) -> None:
    if not (link_path.exists() or os.path.islink(link_path)):
        return
    if os.name != "nt":
        if os.path.islink(link_path):
            link_path.unlink()
        elif link_path.is_dir():
            os.rmdir(link_path)
        return
    res = subprocess.run(["cmd", "/c", "rmdir", str(link_path)], capture_output=True, text=True, encoding='utf-8', errors='replace', check=False)
    if res.returncode != 0 and link_path.exists():
        os.rmdir(link_path)


def create_junction(link_path: Path, target_path: Path) -> None:
    link_path.parent.mkdir(parents=True, exist_ok=True)
    remove_junction(link_path)
    if os.name != "nt":
        os.symlink(target_path, link_path)
        return
    res = subprocess.run(["cmd", "/c", "mklink", "/J", str(link_path), str(target_path)],
                         capture_output=True, text=True, encoding='utf-8', errors='replace', check=False)
    if res.returncode != 0 or not link_path.exists():
        raise RuntimeError(f"mklink /J failed: {res.stdout} {res.stderr}")


def safe_clean_tmp_dir(tmp_dir: Path, junctions: list[Path] | None = None) -> None:
    for jp in (junctions or []):
        remove_junction(jp)
    if not tmp_dir.exists():
        return
    reparse: list[Path] = []
    for root, dirs, _files in os.walk(tmp_dir, topdown=True, followlinks=False):
        keep: list[str] = []
        for d in dirs:
            dp = Path(root) / d
            try:
                is_rp = bool(getattr(os.lstat(dp), "st_file_attributes", 0) & 0x0400)
            except OSError:
                is_rp = False
            (reparse if (is_rp or dp.is_symlink()) else keep).append(dp if (is_rp or dp.is_symlink()) else d)
        dirs[:] = keep
    for rp in reparse:
        remove_junction(rp)
    shutil.rmtree(tmp_dir, ignore_errors=True)


def _read_smaps_rollup_bytes(pid: int) -> tuple[int, int]:
    rss = uss = 0
    try:
        for line in Path(f"/proc/{pid}/smaps_rollup").read_text(encoding="utf-8", errors="ignore").splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                kb = int(parts[1])
                if parts[0] == "Rss:":
                    rss = kb * 1024
                elif parts[0] in ("Private_Clean:", "Private_Dirty:"):
                    uss += kb * 1024
    except OSError:
        pass
    return rss, uss


def list_test_processes() -> list[dict[str, Any]]:
    _assert_safe_proc_name(TEST_EXE_NAME)
    if os.name != "nt":
        out: list[dict[str, Any]] = []
        for entry in Path("/proc").iterdir():
            if not entry.name.isdigit():
                continue
            pid = int(entry.name)
            try:
                comm = (entry / "comm").read_text(encoding="utf-8", errors="ignore").strip()
                cmd = (entry / "cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", "ignore").strip()
                if comm != TEST_EXE_NAME and TEST_EXE_NAME not in cmd:
                    continue
                stat_txt = (entry / "stat").read_text(encoding="utf-8", errors="ignore")
                ppid = int(stat_txt.rsplit(")", 1)[1].split()[1])
                rss, uss = _read_smaps_rollup_bytes(pid)
                out.append({
                    "ProcessId": pid,
                    "ParentProcessId": ppid,
                    "Name": comm,
                    "CommandLine": cmd,
                    "WorkingSetSize": rss,
                    "PrivatePageCount": uss,
                })
            except OSError:
                continue
        return out
    ps = (
        f"Get-CimInstance Win32_Process -Filter \"Name = '{TEST_EXE_NAME}'\" | "
        "Select-Object ProcessId,ParentProcessId,Name,CommandLine,WorkingSetSize,PrivatePageCount | "
        "ConvertTo-Json -Compress"
    )
    res = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                         capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=15, check=False)
    raw = (res.stdout or "").strip()
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []
    return [data] if isinstance(data, dict) else (data if isinstance(data, list) else [])


def list_descendant_pids(root_pid: int) -> list[int]:
    ps = (
        "$all = Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId,Name; "
        f"$q = [System.Collections.Generic.Queue[int]]::new(); $q.Enqueue({root_pid}); "
        f"$seen = [System.Collections.Generic.HashSet[int]]::new(); [void]$seen.Add({root_pid}); "
        "while ($q.Count -gt 0) { $cur = $q.Dequeue(); "
        "foreach ($p in $all) { if ($p.ParentProcessId -eq $cur -and $p.Name -ne 'Code.exe' "
        "-and $seen.Add([int]$p.ProcessId)) { $q.Enqueue([int]$p.ProcessId) } } }; "
        "$seen | ConvertTo-Json -Compress"
    )
    res = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                         capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=15, check=False)
    raw = (res.stdout or "").strip()
    if not raw:
        return [root_pid]
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return [root_pid]
    return [data] if isinstance(data, int) else ([int(x) for x in data] if isinstance(data, list) else [root_pid])


def terminate_pid_tree(root_pid: int | None) -> int:
    if os.name != "nt":
        import signal
        if root_pid is not None:
            try:
                os.kill(root_pid, signal.SIGTERM)
            except OSError:
                pass
        for proc in list_test_processes():
            try:
                os.kill(int(proc["ProcessId"]), signal.SIGKILL)
            except OSError:
                pass
        time.sleep(0.5)
        return len(list_test_processes())
    if root_pid is not None:
        for pid in reversed(list_descendant_pids(root_pid)):
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                           capture_output=True, text=True, encoding='utf-8', errors='replace', check=False)
    for proc in list_test_processes():
        if str(proc.get("Name", "")).lower() == TEST_EXE_NAME.lower() and proc.get("ProcessId"):
            subprocess.run(["taskkill", "/PID", str(proc["ProcessId"]), "/T", "/F"],
                           capture_output=True, text=True, encoding='utf-8', errors='replace', check=False)
    time.sleep(0.5)
    return len(list_test_processes())


def classify_process(cmd_line: str) -> str:
    raw = cmd_line or ""
    cl = raw.lower()
    if "--type=renderer" in cl:
        return "renderer"
    if "--type=gpu-process" in cl:
        return "gpu"
    if "--type=crashpad-handler" in cl:
        return "crashpad"
    if "extensionhost" in cl or "--type=extensionhost" in cl:
        return "extensionHost"
    if "ptyhost" in cl:
        return "ptyHost"
    if "shared-process" in cl or "sharedprocess" in cl:
        return "sharedProcess"
    if "filewatcher" in cl or "watcher" in cl:
        return "fileWatcher"
    if "agenthost" in cl or "agent-host" in cl:
        return "agentHost"
    m = re.search(r'--utility-sub-type=([^\s"]+)', raw, re.IGNORECASE)
    if m:
        sub = m.group(1).strip()
        sub_low = sub.lower()
        if "network" in sub_low:
            return "networkService"
        if "extension" in sub_low:
            return "extensionHost"
        if "pty" in sub_low:
            return "ptyHost"
        if "shared" in sub_low:
            return "sharedProcess"
        if "watcher" in sub_low:
            return "fileWatcher"
        if "agent" in sub_low:
            return "agentHost"
        return f"utility:{sub}"
    if "--type=utility" in cl:
        return "utility"
    if "--type=" in cl:
        return "other"
    if any(k in cl for k in ("electron_run_as_node", "tsserver", "bootstrap-fork", "typingsinstaller", "git.exe", ".js")):
        return "nodeChild"
    return "main"

def write_user_settings(user_data_dir: Path) -> Path:
    sp = user_data_dir / "User" / "settings.json"
    sp.parent.mkdir(parents=True, exist_ok=True)
    sp.write_text(json.dumps({
        "security.workspace.trust.enabled": False,
        "task.allowAutomaticTasks": "on",
        "telemetry.telemetryLevel": "off",
        "update.mode": "none",
        "window.restoreWindows": "none",
        "workbench.startupEditor": "none",
        "files.hotExit": "off",
        "terminal.integrated.gpuAcceleration": "on",
        "chat.commandCenter.enabled": False,
        "workbench.secondarySideBar.defaultVisibility": "hidden",
    }, indent=2), encoding="utf-8")
    return sp


def make_minimized_startupinfo() -> subprocess.STARTUPINFO:
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 7  # SW_SHOWMINNOACTIVE
    return si


def write_sample_workspace(ws_dir: Path, proof_path: Path) -> Path:
    vscode_dir = ws_dir / ".vscode"
    vscode_dir.mkdir(parents=True, exist_ok=True)
    hello_ts = ws_dir / "hello.ts"
    hello_ts.write_text("\n".join([
        "export interface GreetingTarget {",
        "  id: number;",
        "  name: string;",
        "  tags?: string[];",
        "}",
        "export function formatGreeting<T extends GreetingTarget>(target: T): string {",
        "  const suffix = target.tags?.join(', ') ?? 'electron-min';",
        "  return `Hello, ${target.name} (#${target.id}) [${suffix}]`;",
        "}",
        "export const sampleTarget: GreetingTarget = {",
        "  id: 1, name: 'VS Code 1.148.0', tags: ['monaco', 'conpty', 'exthost'],",
        "};",
        "console.log(formatGreeting(sampleTarget));",
        "",
    ]), encoding="utf-8")

    writer_py = vscode_dir / "write_conpty_proof.py"
    writer_py.write_text("\n".join([
        "import json, os, sys, time",
        "out = sys.argv[1]",
        "payload = {",
        f"    'marker': '{CONPTY_MARKER}',",
        "    'TERM_PROGRAM': os.environ.get('TERM_PROGRAM', ''),",
        "    'TERM_PROGRAM_VERSION': os.environ.get('TERM_PROGRAM_VERSION', ''),",
        "    'COLORTERM': os.environ.get('COLORTERM', ''),",
        "    'shell_pid': os.getppid(),",
        "    'worker_pid': os.getpid(),",
        "    'timestamp': time.time(),",
        "}",
        "os.makedirs(os.path.dirname(out), exist_ok=True)",
        "with open(out, 'w', encoding='utf-8') as f: json.dump(payload, f, indent=2)",
        f"print('{CONPTY_MARKER} TERM_PROGRAM=' + payload['TERM_PROGRAM'])",
    ]) + "\n", encoding="utf-8")

    cmd_wrap = vscode_dir / "run_conpty_proof.cmd"
    py_win = str(Path(sys.executable)).replace("/", "\\")
    wr_win = str(writer_py).replace("/", "\\")
    pr_win = str(proof_path).replace("/", "\\")
    cmd_wrap.write_text(f'@echo off\r\n"{py_win}" "{wr_win}" "{pr_win}"\r\n', encoding="utf-8")
    (vscode_dir / "tasks.json").write_text(json.dumps({
        "version": "2.0.0",
        "tasks": [{
            "label": "electron-min-conpty-proof",
            "type": "shell",
            "command": str(cmd_wrap).replace("\\", "/"),
            "options": {"shell": {"executable": "cmd.exe", "args": ["/d", "/c"]}},
            "runOptions": {"runOn": "folderOpen"},
            "presentation": {"reveal": "always", "panel": "shared", "focus": False, "showReuseMessage": False},
            "problemMatcher": [],
        }],
    }, indent=2), encoding="utf-8")
    return hello_ts


def scan_logs(logs_dir: Path) -> dict[str, Any]:
    counts = {
        "uv_os_gethostname": 0,
        "contentTracing": 0,
        "ERR_INSPECTOR_NOT_AVAILABLE": 0,
        "blocked_vscode_file_request": 0,
        "renderer_crash_markers": 0,
        "createWebSocketPatch": 0,
    }
    snippets: dict[str, str] = {}
    exts: set[str] = set()
    files_scanned: list[str] = []
    if not logs_dir.is_dir():
        return {"files_scanned": files_scanned, "error_counts": counts, "activated_extensions": []}
    ext_re = re.compile(
        r"(?:_doActivateExtension|Activating extension|Extension activated)[^A-Za-z0-9_.-]+([A-Za-z0-9_-]+\.[A-Za-z0-9_.-]+)"
    )
    crash_re = re.compile(r"reason['\"]?\s*[:=]\s*['\"]?crashed|-1073741819|0x[cC]0000005")
    for root, _dirs, files in os.walk(logs_dir):
        for fn in sorted(files):
            if not fn.endswith(".log"):
                continue
            fp = Path(root) / fn
            files_scanned.append(str(fp.relative_to(logs_dir)).replace("\\", "/"))
            try:
                text = fp.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            counts["uv_os_gethostname"] += text.count("uv_os_gethostname")
            counts["contentTracing"] += text.count("contentTracing")
            counts["ERR_INSPECTOR_NOT_AVAILABLE"] += text.count("ERR_INSPECTOR_NOT_AVAILABLE")
            counts["blocked_vscode_file_request"] += text.count("Blocked vscode-file request")
            counts["renderer_crash_markers"] += len(crash_re.findall(text))
            counts["createWebSocketPatch"] += text.count("createWebSocketPatch")
            low_fn = fn.lower()
            if "exthost" in low_fn:
                exts.update(m.group(1) for m in ext_re.finditer(text))
            if low_fn in ("terminal.log", "tasks.log", "exthost.log"):
                snippets[str(fp.relative_to(logs_dir)).replace("\\", "/")] = text[-1200:]
    return {"files_scanned": files_scanned, "error_counts": counts, "activated_extensions": sorted(exts), "snippets": snippets}


def run_phase_a(runtime_dir: Path, vscode_app: Path, tmp_dir: Path, hold_seconds: int) -> dict[str, Any]:
    _log(f"Phase A starting (pure Junction bare run, {hold_seconds}s)...")
    rt_pure = tmp_dir / "rt_pure"
    ud_pure = tmp_dir / "ud_pure"
    ext_pure = tmp_dir / "ext_pure"
    ws_pure = tmp_dir / "sample_ws"
    proof_path = tmp_dir / "terminal_conpty_proof.json"

    ext_pure.mkdir(parents=True, exist_ok=True)
    exe_path = stage_runtime(runtime_dir, rt_pure)
    junction_path = rt_pure / "resources" / "app"
    create_junction(junction_path, vscode_app)
    write_user_settings(ud_pure)
    hello_ts = write_sample_workspace(ws_pure, proof_path)

    stdout_log = tmp_dir / "phase_a_stdout.log"
    stderr_log = tmp_dir / "phase_a_stderr.log"
    stdout_fh = open(stdout_log, "w", encoding="utf-8", errors="replace")
    stderr_fh = open(stderr_log, "w", encoding="utf-8", errors="replace")
    proc = subprocess.Popen(
        [str(exe_path), f"--user-data-dir={ud_pure}", f"--extensions-dir={ext_pure}", str(ws_pure), str(hello_ts)],
        cwd=str(rt_pure),
        startupinfo=make_minimized_startupinfo(),
        stdout=stdout_fh,
        stderr=stderr_fh,
    )

    samples: list[dict[str, Any]] = []
    seen_roles: set[str] = set()
    main_exited_early = False
    early_exit_code: int | None = None
    t0 = time.time()
    try:
        for sec in range(hold_seconds):
            time.sleep(1.0)
            rc = proc.poll()
            if rc is not None:
                main_exited_early = True
                early_exit_code = rc
                _log(f"Phase A main exited early at t={sec + 1}s rc={rc}")
                break
            procs = list_test_processes()
            roles: dict[str, int] = {}
            mem_rows: list[dict[str, Any]] = []
            for pr in procs:
                role = "main" if pr.get("ProcessId") == proc.pid else classify_process(str(pr.get("CommandLine") or ""))
                roles[role] = roles.get(role, 0) + 1
                seen_roles.add(role)
                mem_rows.append({
                    "pid": pr.get("ProcessId"),
                    "role": role,
                    "working_set_mb": round((pr.get("WorkingSetSize") or 0) / 1048576, 2),
                    "private_mb": round((pr.get("PrivatePageCount") or 0) / 1048576, 2),
                })
            samples.append({
                "elapsed_s": round(time.time() - t0, 2),
                "total_procs": len(procs),
                "roles": roles,
                "mem": mem_rows,
            })
    finally:
        leftover = terminate_pid_tree(proc.pid)
        for fh in (stdout_fh, stderr_fh):
            try:
                fh.close()
            except OSError:
                pass
        remove_junction(junction_path)

    stdout_tail = stdout_log.read_text(encoding="utf-8", errors="replace")[-2000:] if stdout_log.is_file() else ""
    stderr_tail = stderr_log.read_text(encoding="utf-8", errors="replace")[-2000:] if stderr_log.is_file() else ""

    proof: dict[str, Any] | None = None
    if proof_path.is_file():
        try:
            proof = json.loads(proof_path.read_text(encoding="utf-8"))
        except Exception:
            proof = None
    log_audit = scan_logs(ud_pure / "logs")
    conpty_ok = bool(proof and proof.get("marker") == CONPTY_MARKER and proof.get("TERM_PROGRAM") == "vscode")
    zero_errs = all(v == 0 for v in log_audit["error_counts"].values())
    passed = (not main_exited_early) and leftover == 0 and conpty_ok and zero_errs and len(samples) >= max(1, hold_seconds - 1)
    return {
        "passed": passed,
        "hold_seconds": hold_seconds,
        "main_exited_early": main_exited_early,
        "early_exit_code": early_exit_code,
        "seen_roles": sorted(seen_roles),
        "sample_count": len(samples),
        "final_sample": samples[-1] if samples else None,
        "samples": samples,
        "conpty_proof": proof,
        "conpty_ok": conpty_ok,
        "log_audit": log_audit,
        "leftover_test_procs": leftover,
        "stdout_tail": stdout_tail,
        "stderr_tail": stderr_tail,
    }


def stage_phase_b_app_dir(vscode_app: Path, app_dir: Path) -> list[Path]:
    """Assemble an isomorphic rt_probe/resources/app directory.

    - Copies real VS Code package.json with only "main" switched to "./boot.cjs".
    - Creates directory Junctions (mklink /J) for all other top-level directories.
    - Hard-links or copies all other top-level files (product.json, node_modules.asar, etc.).
    Returns list of created Junction paths so callers can explicitly unlink them before rmtree.
    """
    app_dir.mkdir(parents=True, exist_ok=True)
    src_pkg = vscode_app / "package.json"
    if not src_pkg.is_file():
        raise FileNotFoundError(f"VS Code package.json not found: {src_pkg}")
    pkg = json.loads(src_pkg.read_text(encoding="utf-8"))
    pkg["main"] = "./boot.cjs"
    (app_dir / "package.json").write_text(json.dumps(pkg, indent=2), encoding="utf-8")

    created_junctions: list[Path] = []
    for entry in sorted(vscode_app.iterdir(), key=lambda x: x.name.lower()):
        if entry.name.lower() in ("package.json", "boot.cjs"):
            continue
        dst = app_dir / entry.name
        if entry.is_dir():
            create_junction(dst, entry)
            created_junctions.append(dst)
        elif entry.is_file():
            link_or_copy(entry, dst)
    return created_junctions


def build_phase_b_bootstrap_cjs(
    hello_ts: Path,
    proof_path: Path,
    screenshot_path: Path,
    result_path: Path,
    trace_path: Path,
) -> str:
    cfg = {
        "helloTsPath": str(hello_ts).replace("\\", "/"),
        "proofPath": str(proof_path).replace("\\", "/"),
        "screenshotPath": str(screenshot_path).replace("\\", "/"),
        "resultPath": str(result_path).replace("\\", "/"),
        "tracePath": str(trace_path).replace("\\", "/"),
        "editMarker": EDIT_MARKER,
        "conptyMarker": CONPTY_MARKER,
    }
    cfg_json = json.dumps(cfg, indent=2)
    return _PHASE_B_BOOT_CJS_TEMPLATE.replace("__CFG_JSON__", cfg_json)


_PHASE_B_BOOT_CJS_TEMPLATE = (
    '\'use strict\';\nconst fs = require(\'node:fs\');\nconst path = require(\'node:path\');\nconst { pathToFileURL } = require(\'node:url\');\n\nconst CFG = __CFG_JSON__;\n\nfunction trace(msg) {\n  try {\n    fs.mkdirSync(path.dirname(CFG.tracePath), { recursive: true });\n    fs.appendFileSync(CFG.tracePath, \'[\' + new Date().toISOString() + \'] \' + msg + \'\\n\', \'utf-8\');\n  } catch (_e) {}\n}\n\nfunction writeResult(payload) {\n  try {\n    fs.mkdirSync(path.dirname(CFG.resultPath), { recursive: true });\n    fs.writeFileSync(CFG.resultPath, JSON.stringify(payload, null, 2), \'utf-8\');\n  } catch (e) {\n    trace(\'writeResult failed: \' + String(e && e.stack ? e.stack : e));\n  }\n}\n\ntrace(\'boot.cjs entered; pid=\' + process.pid + \'; cwd=\' + process.cwd());\n\nconst unhandledErrors = [];\nprocess.on(\'uncaughtException\', (err) => {\n  const msg = String(err && err.stack ? err.stack : err);\n  unhandledErrors.push(\'uncaughtException: \' + msg.slice(0, 300));\n  trace(\'uncaughtException: \' + msg.slice(0, 500));\n});\n\nprocess.on(\'unhandledRejection\', (reason) => {\n  const msg = String(reason && reason.stack ? reason.stack : reason);\n  if (unhandledErrors.length < 20) unhandledErrors.push(\'unhandledRejection: \' + msg.slice(0, 300));\n  if (msg.indexOf(\'Canceled: Canceled\') === -1 || unhandledErrors.length <= 3) trace(\'unhandledRejection: \' + msg.slice(0, 300));\n});\n\nconst electron = require(\'electron\');\nconst { app, BrowserWindow } = electron;\ntrace(\'electron loaded; app=\' + !!app + \'; BrowserWindow=\' + !!BrowserWindow + \'; appPath=\' + (app && app.getAppPath ? app.getAppPath() : \'N/A\'));\n\nlet probeStarted = false;\nconst IS_PROBE_INSTANCE = process.argv.some((a) => String(a).includes(\'ud_probe\'));\ntrace(\'IS_PROBE_INSTANCE=\' + IS_PROBE_INSTANCE + \' argv=\' + JSON.stringify(process.argv.slice(0, 6)));\nconst sleep = (ms) => new Promise((r) => setTimeout(r, ms));\n\nfunction ensureOffscreenRenderable(win) {\n  try {\n    if (win.isDestroyed()) return;\n    if (win.isMinimized && win.isMinimized()) win.restore();\n    win.setPosition(-2400, -2400);\n    win.setSize(1360, 860);\n    if (win.showInactive) win.showInactive();\n  } catch (e) {\n    trace(\'ensureOffscreenRenderable warn: \' + String(e));\n  }\n}\n\nconst DISMISS_MODAL_JS = `(() => {\n  const clicked = [];\n  const isVis = (el) => {\n    if (!el) return false;\n    const cs = getComputedStyle(el);\n    if (cs.display === \'none\' || cs.visibility === \'hidden\' || parseFloat(cs.opacity || \'1\') === 0) return false;\n    const r = el.getBoundingClientRect();\n    return r.width > 0 && r.height > 0;\n  };\n  for (const el of document.querySelectorAll(\'a, button, .monaco-button, [role="button"], span, div\')) {\n    const tx = (el.textContent || \'\').trim();\n    if (tx === \'Continue without Signing In\' || tx === \'Get Started\' || (tx.includes(\'Continue without Signing In\') && tx.length < 60 && el.children.length === 0)) {\n      if (isVis(el)) { try { (el.closest(\'a, button, .monaco-button, [role="button"]\') || el).click(); clicked.push({ kind: \'continue\', text: tx }); } catch (_e) {} }\n    }\n  }\n  if (!clicked.length) {\n    for (const el of document.querySelectorAll(\'.codicon-dialog-close, .monaco-dialog-modal-block .codicon-close, [aria-label=\"Close\"], button[title=\"Close\"]\')) {\n      if (isVis(el)) { try { el.click(); clicked.push({ kind: \'close\', cls: String(el.className || \'\') }); } catch (_e) {} }\n    }\n  }\n  const activeModals = [];\n  for (const sel of [\'.monaco-modal-dialog\', \'.monaco-dialog-modal-block\', \'.monaco-dialog-box\']) {\n    for (const el of document.querySelectorAll(sel)) { if (isVis(el)) activeModals.push({ sel, text: (el.textContent || \'\').trim().slice(0, 80) }); }\n  }\n  const backdrops = [];\n  for (const el of document.querySelectorAll(\'div, section\')) {\n    if (!isVis(el)) continue;\n    const cs = getComputedStyle(el), bf = cs.backdropFilter || cs.webkitBackdropFilter || \'\';\n    if (bf && bf !== \'none\' && bf.includes(\'blur\')) {\n      const r = el.getBoundingClientRect();\n      if (r.width >= 300 && r.height >= 200) backdrops.push({ bf, w: Math.round(r.width), h: Math.round(r.height) });\n    }\n  }\n  const hasWelcomeText = (document.body.innerText || \'\').includes(\'Continue without Signing In\');\n  return { clicked, activeModals, backdrops, hasWelcomeText, modalGone: activeModals.length === 0 && backdrops.length === 0 && !hasWelcomeText };\n})()`;\n\nasync function dismissModals(win, withTimeout, label, maxIters) {\n  let last = null, allClicked = [], clearAt = -1;\n  for (let i = 0; i < maxIters; i++) {\n    last = await withTimeout(win.webContents.executeJavaScript(DISMISS_MODAL_JS), 8000, \'dm_\' + label + \'_\' + i);\n    if (last && last.clicked && last.clicked.length) {\n      allClicked = allClicked.concat(last.clicked);\n      trace(\'dismissModals[\' + label + \'] iter=\' + i + \' clicked=\' + JSON.stringify(last.clicked));\n    }\n    if (last && last.modalGone) { if (clearAt < 0) clearAt = Date.now(); if (Date.now() - clearAt >= 500) break; } else { clearAt = -1; }\n    await sleep(250);\n  }\n  if (last && last.modalGone && clearAt > 0 && Date.now() - clearAt < 500) await sleep(500 - (Date.now() - clearAt));\n  return { totalClicked: allClicked, finalState: last, clearedFor500ms: Boolean(last && last.modalGone) };\n}\n\nasync function runProbe(win) {\n  if (!IS_PROBE_INSTANCE) { trace(\'ignoring runProbe in non-probe instance pid=\' + process.pid); return; }\n  if (probeStarted) return;\n  probeStarted = true;\n  trace(\'runProbe started\');\n  const out = {\n    ok: false, webApis: null, monaco: null, editSave: null,\n    terminalDom: null, conptyProof: null, screenshotSaved: false, unhandledErrors, error: null,\n  };\n  try {\n    ensureOffscreenRenderable(win);\n    trace(\'ensureOffscreenRenderable done; isDestroyed=\' + win.isDestroyed());\n    const withTimeout = (prom, ms, label) => Promise.race([prom, new Promise((_, rej) => setTimeout(() => rej(new Error(\'timeout:\' + label)), ms))]);\n    let readyState = null;\n    let mtkReadyAt = -1;\n    for (let i = 0; i < 30; i++) {\n      if (win.isDestroyed()) throw new Error(\'BrowserWindow destroyed\');\n      trace(\'poll iter \' + i);\n      readyState = await withTimeout(win.webContents.executeJavaScript(`(() => ({\n        hasViewLines: !!document.querySelector(\'.monaco-editor .view-lines\'),\n        mtkCount: document.querySelectorAll(\'.monaco-editor .view-lines span[class*="mtk"]\').length,\n        hasTerminalWrapper: !!document.querySelector(\'.terminal-wrapper\'),\n        hasXterm: !!document.querySelector(\'.xterm\'),\n        hasXtermScreen: !!document.querySelector(\'.xterm-screen\'),\n      }))()`), 8000, \'readyState_\' + i);\n      trace(\'poll iter \' + i + \' mtk=\' + (readyState && readyState.mtkCount) + \' xterm=\' + (readyState && readyState.hasXterm));\n      if (readyState && readyState.hasViewLines && readyState.mtkCount >= 10) {\n        if (mtkReadyAt < 0) mtkReadyAt = i;\n        if (readyState.hasXterm || readyState.hasTerminalWrapper || (i - mtkReadyAt) >= 4) break;\n      }\n      await sleep(400);\n    }\n    trace(\'readyState: \' + JSON.stringify(readyState));\n    out.monaco = { readyState, mtkCount: (readyState && readyState.mtkCount) || 0, highlightOk: !!readyState && readyState.mtkCount >= 10 };\n    writeResult(out);\n    await sleep(600);'
    + '    out.webApis = await win.webContents.executeJavaScript(`(async () => {\n      const broadcastChannel = await new Promise((resolve) => {\n        try {\n          const c1 = new BroadcastChannel(\'wv3_vscode_bc\');\n          const c2 = new BroadcastChannel(\'wv3_vscode_bc\');\n          const t = setTimeout(() => { c1.close(); c2.close(); resolve({ ok: false, reason: \'timeout\' }); }, 2000);\n          c2.onmessage = (ev) => { clearTimeout(t); c1.close(); c2.close(); resolve({ ok: ev.data === \'ping_wv3\', payload: ev.data }); };\n          c1.postMessage(\'ping_wv3\');\n        } catch (e) { resolve({ ok: false, error: String(e) }); }\n      });\n      let navigatorLocks = { ok: false, name: null };\n      try {\n        const got = await navigator.locks.request(\'wv3_vscode_lock\', async (l) => l ? l.name : null);\n        navigatorLocks = { ok: got === \'wv3_vscode_lock\', name: got };\n      } catch (e) { navigatorLocks = { ok: false, error: String(e) }; }\n      const spans = Array.from(document.querySelectorAll(\'.monaco-editor .view-lines span[class*="mtk"]\'));\n      const sampleTokens = spans.slice(0, 12).map((el) => ({ cls: el.className, text: (el.textContent || \'\').trim(), color: getComputedStyle(el).color })).filter((t) => t.text);\n      const workerUrls = performance.getEntriesByType(\'resource\').map((r) => r.name).filter((n) => n.toLowerCase().includes(\'worker\'));\n      return { broadcastChannel, navigatorLocks, mtkCount: spans.length, sampleTokens, workerResourceCount: workerUrls.length, workerResourcesSample: workerUrls.slice(0, 6) };\n    })()`);\n    out.monaco = { readyState, mtkCount: out.webApis.mtkCount, highlightOk: out.webApis.mtkCount >= 10, sampleTokens: out.webApis.sampleTokens };\n    trace(\'monaco mtkCount=\' + out.monaco.mtkCount + \' bc=\' + (out.webApis.broadcastChannel && out.webApis.broadcastChannel.ok) + \' locks=\' + (out.webApis.navigatorLocks && out.webApis.navigatorLocks.ok));\n    writeResult(out);\n\n    trace(\'skipping pre-edit capturePage\');\n    trace(\'focusing editor\');\n    ensureOffscreenRenderable(win);\n    await withTimeout(win.webContents.executeJavaScript(`(() => {\n      const vl = document.querySelector(\'.monaco-editor .view-lines\');\n      if (vl) {\n        const r = vl.getBoundingClientRect();\n        vl.dispatchEvent(new MouseEvent(\'mousedown\', { bubbles: true, clientX: r.left + 20, clientY: r.top + 10 }));\n        vl.dispatchEvent(new MouseEvent(\'mouseup\', { bubbles: true, clientX: r.left + 20, clientY: r.top + 10 }));\n      }\n      const ta = document.querySelector(\'.monaco-editor textarea.inputarea\');\n      if (ta) ta.focus();\n      return !!ta;\n    })()`), 8000, \'focusEditor\');\n    trace(\'editor focused; sending Ctrl+End\');\n    await sleep(300);\n\n    win.webContents.sendInputEvent({ type: \'keyDown\', keyCode: \'End\', modifiers: [\'control\'] });\n    win.webContents.sendInputEvent({ type: \'keyUp\', keyCode: \'End\', modifiers: [\'control\'] });\n    await sleep(100);\n    win.webContents.sendInputEvent({ type: \'keyDown\', keyCode: \'Return\' });\n    win.webContents.sendInputEvent({ type: \'char\', keyCode: \'\\r\' });\n    win.webContents.sendInputEvent({ type: \'keyUp\', keyCode: \'Return\' });\n    trace(\'sent Return; typing editMarker\');\n    await sleep(100);\n    for (const ch of CFG.editMarker) {\n      win.webContents.sendInputEvent({ type: \'keyDown\', keyCode: ch });\n      win.webContents.sendInputEvent({ type: \'char\', keyCode: ch });\n      win.webContents.sendInputEvent({ type: \'keyUp\', keyCode: ch });\n    }\n    trace(\'typed editMarker; checking domHasMarker\');\n    await sleep(400);\n\n    const domHasMarker = await withTimeout(win.webContents.executeJavaScript(`(() => {\n      const vl = document.querySelector(\'.monaco-editor .view-lines\');\n      return vl ? (vl.textContent || \'\').includes(\'electronMinMonacoEdit\') : false;\n    })()`), 8000, \'domHasMarker\');\n    trace(\'domHasMarker=\' + domHasMarker + \'; sending Ctrl+S\');\n'
    + "    try {\n      win.webContents.sendInputEvent({ type: 'keyDown', keyCode: 's', modifiers: ['control'] });\n      win.webContents.sendInputEvent({ type: 'keyUp', keyCode: 's', modifiers: ['control'] });\n      trace('sent Ctrl+S (without bare Control keyCode)');\n    } catch (se) { trace('Ctrl+S err=' + String(se)); }\n\n    let diskHasMarker = false;\n    let diskTail = '';\n    let fallbackSaveAttempted = false;\n    const checkDisk = () => {\n      try {\n        const txt = fs.readFileSync(CFG.helloTsPath, 'utf-8');\n        diskTail = txt.slice(-240);\n        if (txt.includes(CFG.editMarker)) { diskHasMarker = true; return true; }\n      } catch (_e) {}\n      return false;\n    };\n\n    for (let i = 0; i < 10; i++) {\n      await sleep(500);\n      if (checkDisk()) break;\n    }\n\n    if (!diskHasMarker) {\n      fallbackSaveAttempted = true;\n      trace('primary Ctrl+S did not flush to disk; attempting fallback save');\n      try {\n        await win.webContents.executeJavaScript(`(() => {\n          const target = document.activeElement || document.querySelector('.monaco-editor textarea.inputarea') || document.body;\n          if (target) {\n            target.dispatchEvent(new KeyboardEvent('keydown', { key: 's', code: 'KeyS', keyCode: 83, which: 83, ctrlKey: true, bubbles: true, cancelable: true }));\n            target.dispatchEvent(new KeyboardEvent('keyup', { key: 's', code: 'KeyS', keyCode: 83, which: 83, ctrlKey: true, bubbles: true, cancelable: true }));\n          }\n          return true;\n        })()`);\n        win.webContents.sendInputEvent({ type: 'keyDown', keyCode: 's', modifiers: ['control'] });\n        win.webContents.sendInputEvent({ type: 'keyUp', keyCode: 's', modifiers: ['control'] });\n      } catch (fe) {\n        trace('fallback save warn: ' + String(fe));\n      }\n      for (let i = 0; i < 6; i++) {\n        await sleep(500);\n        if (checkDisk()) break;\n      }\n    }\n\n    out.editSave = {\n      marker: CFG.editMarker,\n      keyboard_typed_in_dom: !!domHasMarker,\n      disk_saved_verified: !!diskHasMarker,\n      domHasMarker: !!domHasMarker,\n      diskHasMarker: !!diskHasMarker,\n      fallbackSaveAttempted,\n      diskTail,\n    };\n    trace('editSave: dom=' + domHasMarker + '; disk=' + diskHasMarker + '; fallback=' + fallbackSaveAttempted);\n    writeResult(out);\n"
    + "    trace('polling terminal DOM & conpty proof (max 60 x 500ms)');\n    out.modalDismiss = await dismissModals(win, withTimeout, 'preTerm', 10);\n    for (let i = 0; i < 60; i++) {\n      const md = await withTimeout(win.webContents.executeJavaScript(DISMISS_MODAL_JS), 8000, 'dm_term_' + i);\n      if (md && md.clicked && md.clicked.length) { out.modalDismiss.totalClicked = (out.modalDismiss.totalClicked || []).concat(md.clicked); trace('term poll iter ' + i + ' dismissed=' + JSON.stringify(md.clicked)); }\n      out.terminalDom = await withTimeout(win.webContents.executeJavaScript(`(() => {\n        const rect = (s) => { const el = document.querySelector(s); if (!el) return null; const r = el.getBoundingClientRect(); return { width: Math.round(r.width), height: Math.round(r.height), top: Math.round(r.top), left: Math.round(r.left) }; };\n        const canvases = Array.from(document.querySelectorAll('.xterm canvas')).map((c) => { const r = c.getBoundingClientRect(); let gl2 = null, rnd = null; try { gl2 = c.getContext('webgl2'); if (gl2) { const d = gl2.getExtension('WEBGL_debug_renderer_info'); rnd = d ? gl2.getParameter(d.UNMASKED_RENDERER_WEBGL) : gl2.getParameter(gl2.RENDERER); } } catch (_e) {} return { cls: String(c.className || ''), attrW: c.width, attrH: c.height, rectW: Math.round(r.width), rectH: Math.round(r.height), hasWebGL2: !!gl2, webgl2Renderer: rnd, lost: gl2 && gl2.isContextLost ? gl2.isContextLost() : null }; });\n        return { terminalWrapper: rect('.terminal-wrapper'), xterm: rect('.xterm'), xtermScreen: rect('.xterm-screen'), panelPart: rect('.part.panel'), viewport: { innerWidth: window.innerWidth, innerHeight: window.innerHeight, devicePixelRatio: window.devicePixelRatio || 1 }, canvasCount: canvases.length, hasWebGL2Canvas: canvases.some((c) => c.hasWebGL2), canvases };\n      })()`), 8000, 'terminalDom_' + i);\n      const proofReady = fs.existsSync(CFG.proofPath);\n      const tw = out.terminalDom && out.terminalDom.terminalWrapper;\n      const termDomReady = Boolean((tw && tw.width > 0 && tw.height > 0) || (out.terminalDom && out.terminalDom.xterm));\n      if (proofReady) {\n        try { out.conptyProof = JSON.parse(fs.readFileSync(CFG.proofPath, 'utf-8')); } catch (_e) {}\n      }\n      trace('term poll iter ' + i + ' domReady=' + termDomReady + ' proofReady=' + proofReady + ' tw=' + JSON.stringify(tw));\n      if (termDomReady && proofReady && (out.terminalDom.hasWebGL2Canvas || i >= 8)) break;\n      await sleep(500);\n    }\n    if (!out.conptyProof && fs.existsSync(CFG.proofPath)) {\n      try { out.conptyProof = JSON.parse(fs.readFileSync(CFG.proofPath, 'utf-8')); } catch (_e) {}\n    }\n\n    ensureOffscreenRenderable(win);\n    await sleep(300);\n    const finalDm = await dismissModals(win, withTimeout, 'preCapture', 12);\n    out.modalDismiss = { totalClicked: ((out.modalDismiss && out.modalDismiss.totalClicked) || []).concat(finalDm.totalClicked || []), finalState: finalDm.finalState, clearedFor500ms: finalDm.clearedFor500ms };\n    out.devicePixelRatio = (out.terminalDom && out.terminalDom.viewport && out.terminalDom.viewport.devicePixelRatio) || 1;\n    out.webglInfo = { hasWebGL2Canvas: Boolean(out.terminalDom && out.terminalDom.hasWebGL2Canvas), canvasCount: (out.terminalDom && out.terminalDom.canvasCount) || 0, canvases: (out.terminalDom && out.terminalDom.canvases) || [] };\n    trace('preCapture modalCleared=' + out.modalDismiss.clearedFor500ms + ' gl2=' + out.webglInfo.hasWebGL2Canvas + ' canvases=' + out.webglInfo.canvasCount + ' dmFinal=' + JSON.stringify(out.modalDismiss.finalState));\n    trace('calling capturePage');\n    const img = await withTimeout(win.webContents.capturePage(), 10000, 'capturePage');\n    trace('capturePage done size=' + JSON.stringify(img.getSize ? img.getSize() : null));\n    fs.mkdirSync(path.dirname(CFG.screenshotPath), { recursive: true });\n    fs.writeFileSync(CFG.screenshotPath, img.toPNG());\n    out.screenshotSaved = fs.existsSync(CFG.screenshotPath);\n    out.ok = Boolean(\n      out.webApis && out.webApis.broadcastChannel && out.webApis.broadcastChannel.ok &&\n      out.webApis && out.webApis.navigatorLocks && out.webApis.navigatorLocks.ok &&\n      out.monaco && out.monaco.highlightOk &&\n      out.editSave && out.editSave.disk_saved_verified &&\n      out.terminalDom && out.terminalDom.terminalWrapper &&\n      out.terminalDom.terminalWrapper.width > 0 && out.terminalDom.terminalWrapper.height > 0 &&\n      out.screenshotSaved\n    );\n    trace('runProbe complete; ok=' + out.ok + '; screenshotSaved=' + out.screenshotSaved);\n  } catch (err) {\n    out.error = String(err && err.stack ? err.stack : err);\n    trace('runProbe error: ' + out.error);\n  } finally {\n    writeResult(out);\n    setTimeout(() => app.quit(), 300);\n  }\n}\n\napp.on('browser-window-created', (_ev, win) => {\n  trace('browser-window-created');\n  try {\n    win.setPosition(-2400, -2400);\n    win.setSize(1360, 860);\n  } catch (e) {\n    trace('setPosition/setSize warn: ' + String(e));\n  }\n  win.webContents.once('did-finish-load', () => {\n    trace('did-finish-load');\n    setTimeout(() => runProbe(win), 1500);\n  });\n  win.webContents.once('dom-ready', () => {\n    trace('dom-ready url=' + (win.webContents.getURL ? win.webContents.getURL() : ''));\n  });\n});\n\nconst winPoll = setInterval(() => {\n  if (probeStarted) { clearInterval(winPoll); return; }\n  try {\n    const wins = BrowserWindow.getAllWindows ? BrowserWindow.getAllWindows() : [];\n    if (wins && wins.length > 0) {\n      const w = wins[0];\n      if (!w.isDestroyed() && w.webContents) {\n        const u = w.webContents.getURL ? w.webContents.getURL() : '';\n        if (u && !w.webContents.isLoading()) {\n          trace('winPoll triggering runProbe url=' + u);\n          clearInterval(winPoll);\n          setTimeout(() => runProbe(w), 1000);\n        }\n      }\n    }\n  } catch (_e) {}\n}, 1500);\n\nsetTimeout(() => {\n  trace('global timeout reached');\n  if (!fs.existsSync(CFG.resultPath)) {\n    writeResult({ ok: false, error: 'phase_b_global_timeout' });\n  }\n  app.quit();\n}, 80000);\n\nconst mainEntry = path.join(__dirname, 'out', 'main.js');\ntrace('importing VS Code main: ' + mainEntry);\nimport(pathToFileURL(mainEntry).href).catch((err) => {\n  const msg = String(err && err.stack ? err.stack : err);\n  trace('import main failed: ' + msg);\n  writeResult({ ok: false, error: 'import_main_failed: ' + msg });\n  setTimeout(() => app.quit(), 200);\n});\n"
)

def _decode_png(png_path: Path) -> tuple[int, int, int, bytearray]:
    data = png_path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Not a valid PNG")
    pos, width, height, bit_depth, color_type = 8, 0, 0, 0, 0
    idat = bytearray()
    while pos + 8 <= len(data):
        ln = struct.unpack(">I", data[pos:pos + 4])[0]
        ct = data[pos + 4:pos + 8]
        chunk = data[pos + 8:pos + 8 + ln]
        pos += 12 + ln
        if ct == b"IHDR":
            width, height, bit_depth, color_type = struct.unpack(">IIBB", chunk[:10])
        elif ct == b"IDAT":
            idat.extend(chunk)
        elif ct == b"IEND":
            break
    if bit_depth != 8 or color_type not in (2, 6):
        raise ValueError(f"Unsupported PNG: depth={bit_depth} type={color_type}")
    bpp = 4 if color_type == 6 else 3
    stride = width * bpp
    raw = zlib.decompress(bytes(idat))
    recon = bytearray(height * stride)
    src = 0
    for y in range(height):
        flt = raw[src]
        src += 1
        rs, ps = y * stride, (y - 1) * stride
        for x in range(stride):
            v = raw[src + x]
            a = recon[rs + x - bpp] if x >= bpp else 0
            b = recon[ps + x] if y > 0 else 0
            c = recon[ps + x - bpp] if (y > 0 and x >= bpp) else 0
            if flt == 0:
                recon[rs + x] = v
            elif flt == 1:
                recon[rs + x] = (v + a) & 0xFF
            elif flt == 2:
                recon[rs + x] = (v + b) & 0xFF
            elif flt == 3:
                recon[rs + x] = (v + ((a + b) >> 1)) & 0xFF
            elif flt == 4:
                pv = a + b - c
                pa, pb, pc = abs(pv - a), abs(pv - b), abs(pv - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                recon[rs + x] = (v + pr) & 0xFF
        src += stride
    return width, height, bpp, recon


def _png_chunk(ct: bytes, payload: bytes) -> bytes:
    crc = zlib.crc32(payload, zlib.crc32(ct)) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + ct + payload + struct.pack(">I", crc)


def _encode_png(dst: Path, w: int, h: int, bpp: int, px: bytes | bytearray) -> None:
    stride = w * bpp
    rows = bytearray(h * (stride + 1))
    for y in range(h):
        ro, so = y * (stride + 1), y * stride
        rows[ro] = 0
        rows[ro + 1:ro + 1 + stride] = px[so:so + stride]
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6 if bpp == 4 else 2, 0, 0, 0)
    idat = zlib.compress(bytes(rows), 6)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", idat) + _png_chunk(b"IEND", b""))


def crop_terminal_png(src_png: Path, dst_png: Path, probe: dict[str, Any]) -> dict[str, Any]:
    if not src_png.is_file():
        return {"ok": False, "error": "source_png_missing"}
    w, h, bpp, recon = _decode_png(src_png)
    td = (probe or {}).get("terminalDom") or {}
    vp = td.get("viewport") or {}
    vw, vh = float(vp.get("innerWidth") or 0), float(vp.get("innerHeight") or 0)
    dpr = float((probe or {}).get("devicePixelRatio") or 1.0)
    sx, sy = (w / vw if vw > 0 else dpr), (h / vh if vh > 0 else dpr)
    rect = td.get("panelPart") or td.get("terminalWrapper") or td.get("xterm")
    if rect and rect.get("width", 0) > 20 and rect.get("height", 0) > 20:
        x0, y0 = int(round(rect["left"] * sx)), int(round(rect["top"] * sy))
        x1, y1 = int(round((rect["left"] + rect["width"]) * sx)), int(round((rect["top"] + rect["height"]) * sy))
    else:
        x0, y0, x1, y1 = 0, int(h * 0.62), w, h
    x0, y0 = max(0, min(w - 1, x0)), max(0, min(h - 1, y0))
    x1, y1 = max(x0 + 1, min(w, x1)), max(y0 + 1, min(h, y1))
    cw, ch, stride, cs = x1 - x0, y1 - y0, w * bpp, (x1 - x0) * bpp
    buf = bytearray(ch * cs)
    for y in range(ch):
        so = (y0 + y) * stride + x0 * bpp
        buf[y * cs:(y + 1) * cs] = recon[so:so + cs]
    _encode_png(dst_png, cw, ch, bpp, buf)
    st = analyze_png(dst_png, exact_scan=True)
    st["crop_box_px"] = {"x0": x0, "y0": y0, "x1": x1, "y1": y1}
    st["scale_factors"] = {"sx": round(sx, 4), "sy": round(sy, 4)}
    st["ok"] = bool(st.get("valid_png"))
    return st


def analyze_png(png_path: Path, exact_scan: bool = False) -> dict[str, Any]:
    if not png_path.is_file():
        return {"exists": False}
    data = png_path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return {"exists": True, "valid_png": False, "bytes": len(data)}
    w, h, bpp, recon = _decode_png(png_path)
    stride = w * bpp
    step = 1 if (exact_scan or w * h <= 400_000) else 2
    sr = sg = sb = sampled = pure_red = bright_px = 0
    quant: dict[tuple[int, int, int], int] = {}
    for y in range(h):
        row, sy_ok = y * stride, (y % step == 0)
        for x in range(w):
            i = row + x * bpp
            r, g, b = recon[i], recon[i + 1], recon[i + 2]
            if r > 180 and g < 30 and b < 30:
                pure_red += 1
            if sy_ok and (x % step == 0):
                sr += r; sg += g; sb += b; sampled += 1
                if r >= 160 and g >= 160 and b >= 160:
                    bright_px += 1
                k = (r >> 4, g >> 4, b >> 4)
                quant[k] = quant.get(k, 0) + 1
    dom = max(quant.values()) if quant else sampled
    return {
        "exists": True, "valid_png": True, "bytes": len(data),
        "width": w, "height": h, "total_pixels": w * h,
        "sampled_pixels": sampled, "sample_step": step,
        "quantized_color_count": len(quant),
        "rgb_mean": [round(sr / max(1, sampled), 2), round(sg / max(1, sampled), 2), round(sb / max(1, sampled), 2)],
        "non_solid_ratio": round(1.0 - (dom / max(1, sampled)), 4),
        "pure_red_pixels": pure_red,
        "bright_text_pixels_sampled": bright_px,
    }

def run_phase_b(runtime_dir: Path, vscode_app: Path, tmp_dir: Path, screenshot_path: Path, terminal_screenshot_path: Path) -> dict[str, Any]:
    _log("Phase B starting (isomorphic app dir + boot.cjs offscreen probe)...")
    rt_probe = tmp_dir / "rt_probe"
    ud_probe = tmp_dir / "ud_probe"
    ext_probe = tmp_dir / "ext_probe"
    ws_probe = tmp_dir / "sample_ws_b"
    proof_path = tmp_dir / "terminal_conpty_proof_b.json"
    result_path = tmp_dir / "phase_b_result.json"
    trace_path = tmp_dir / "boot_trace.log"

    ext_probe.mkdir(parents=True, exist_ok=True)
    exe_path = stage_runtime(runtime_dir, rt_probe)
    write_user_settings(ud_probe)
    hello_ts = write_sample_workspace(ws_probe, proof_path)

    app_dir = rt_probe / "resources" / "app"
    phase_b_junctions = stage_phase_b_app_dir(vscode_app, app_dir)
    (app_dir / "boot.cjs").write_text(
        build_phase_b_bootstrap_cjs(hello_ts, proof_path, screenshot_path, result_path, trace_path),
        encoding="utf-8",
    )

    stdout_log = tmp_dir / "phase_b_stdout.log"
    stderr_log = tmp_dir / "phase_b_stderr.log"
    stdout_fh = open(stdout_log, "w", encoding="utf-8", errors="replace")
    stderr_fh = open(stderr_log, "w", encoding="utf-8", errors="replace")
    proc = subprocess.Popen(
        [str(exe_path), f"--user-data-dir={ud_probe}", f"--extensions-dir={ext_probe}", str(ws_probe), str(hello_ts)],
        cwd=str(rt_probe),
        startupinfo=make_minimized_startupinfo(),
        stdout=stdout_fh,
        stderr=stderr_fh,
    )
    exit_code: int | None = None
    leftover = 0
    try:
        exit_code = proc.wait(timeout=100)
    except subprocess.TimeoutExpired:
        _log("Phase B timed out waiting for app.quit(); terminating PID tree.")
    finally:
        leftover = terminate_pid_tree(proc.pid)
        for fh in (stdout_fh, stderr_fh):
            try:
                fh.close()
            except OSError:
                pass
        for jp in phase_b_junctions:
            remove_junction(jp)

    stdout_tail = stdout_log.read_text(encoding="utf-8", errors="replace")[-2000:] if stdout_log.is_file() else ""
    stderr_tail = stderr_log.read_text(encoding="utf-8", errors="replace")[-2000:] if stderr_log.is_file() else ""

    probe: dict[str, Any] = {"ok": False, "error": "missing_phase_b_result_json"}
    if result_path.is_file():
        try:
            probe = json.loads(result_path.read_text(encoding="utf-8"))
        except Exception as exc:
            probe = {"ok": False, "error": f"parse_error: {exc}"}
    boot_trace_head = ""
    boot_trace_tail = ""
    if trace_path.is_file():
        try:
            full_bt = trace_path.read_text(encoding="utf-8", errors="replace")
            boot_trace_head = full_bt[:2500]
            boot_trace_tail = full_bt[-4000:]
        except OSError:
            pass
    png_stats = analyze_png(screenshot_path, exact_scan=True)
    term_png_stats = crop_terminal_png(screenshot_path, terminal_screenshot_path, probe)
    passed = bool(
        probe.get("ok")
        and png_stats.get("valid_png")
        and png_stats.get("width", 0) >= 800
        and png_stats.get("quantized_color_count", 0) >= 8
        and png_stats.get("pure_red_pixels", -1) == 0
        and term_png_stats.get("ok")
        and term_png_stats.get("pure_red_pixels", -1) == 0
        and leftover == 0
    )
    return {
        "passed": passed,
        "exit_code": exit_code,
        "leftover_test_procs": leftover,
        "probe": probe,
        "boot_trace_head": boot_trace_head,
        "boot_trace_tail": boot_trace_tail,
        "log_audit": scan_logs(ud_probe / "logs"),
        "stdout_tail": stdout_tail,
        "stderr_tail": stderr_tail,
        "screenshot": png_stats,
        "terminal_screenshot": term_png_stats,
        "terminal_screenshot_path": str(terminal_screenshot_path),
    }

def main() -> int:
    ap = argparse.ArgumentParser(description="electron-min VS Code 1.148.0 E2E verifier")
    ap.add_argument("--runtime", default=DEFAULT_RUNTIME)
    ap.add_argument("--vscode-app", default=DEFAULT_VSCODE_APP)
    ap.add_argument("--out-json", default=DEFAULT_OUT_JSON)
    ap.add_argument("--screenshot", default=DEFAULT_SCREENSHOT)
    ap.add_argument("--terminal-screenshot", default=DEFAULT_TERMINAL_SCREENSHOT)
    ap.add_argument("--tmp-dir", default=DEFAULT_TMP_DIR)
    ap.add_argument("--phase-a-seconds", type=int, default=18)
    ap.add_argument("--skip-phase-a", action="store_true")
    args = ap.parse_args()

    runtime_dir, vscode_app = Path(args.runtime), Path(args.vscode_app)
    out_json, screenshot_path, terminal_screenshot_path, tmp_dir = Path(args.out_json), Path(args.screenshot), Path(args.terminal_screenshot), Path(args.tmp_dir)
    known_junctions = [tmp_dir / "rt_pure" / "resources" / "app"]

    safe_clean_tmp_dir(tmp_dir, known_junctions)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    out_json.parent.mkdir(parents=True, exist_ok=True)
    screenshot_path.parent.mkdir(parents=True, exist_ok=True)

    report: dict[str, Any] = {
        "suite": "electron_min_vscode_1_148_0_e2e",
        "test_exe_name": TEST_EXE_NAME,
        "runtime": str(runtime_dir),
        "vscode_app": str(vscode_app),
        "screenshot_path": str(screenshot_path),
        "terminal_screenshot_path": str(terminal_screenshot_path),
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "phase_a": None,
        "phase_b": None,
        "overall_passed": False,
        "final_leftover_test_procs": -1,
    }
    try:
        if not args.skip_phase_a:
            report["phase_a"] = run_phase_a(runtime_dir, vscode_app, tmp_dir, args.phase_a_seconds)
        report["phase_b"] = run_phase_b(runtime_dir, vscode_app, tmp_dir, screenshot_path, terminal_screenshot_path)
    finally:
        safe_clean_tmp_dir(tmp_dir, known_junctions)
        report["final_leftover_test_procs"] = len(list_test_processes())

    report["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    report["overall_passed"] = bool(
        report["phase_a"] and report["phase_a"].get("passed")
        and report["phase_b"] and report["phase_b"].get("passed")
        and report["final_leftover_test_procs"] == 0
    )
    out_json.write_text(json.dumps(report, indent=2), encoding="utf-8")
    _log(
        f"Done. PhaseA={report['phase_a'].get('passed') if report['phase_a'] else None} PhaseB={report['phase_b'].get('passed')} "
        f"Overall={report['overall_passed']} Leftover={report['final_leftover_test_procs']}"
    )
    return 0 if report["overall_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
