"""Dry-run lld-link /errorlimit:0 on electron.exe's inputs with full toolchain libpaths + rlibs to catch 100% of electron.exe undefined symbols!"""
import re
import subprocess as sp
from pathlib import Path

SRC = Path("D:/Github/electron/dist/cr161/src")
OUT = SRC / "out/WebView3Release"

tc_txt = (OUT / "toolchain.ninja").read_text(encoding="utf-8")
link_cmd_tpl = next(l.strip()[len("command = "):] for l in tc_txt.splitlines() if "lld-link.exe" in l and "${target_output_name}" in l)
# Keep everything up to /MACHINE:X64
prefix = link_cmd_tpl.split("/MACHINE:X64")[0] + "/MACHINE:X64"
prefix = re.sub(r'"/OUT:[^"]+"', '"/OUT:NUL"', prefix)

ninja_txt = (OUT / "obj/electron/electron_app.ninja").read_text(encoding="utf-8")
lines = ninja_txt.splitlines()
idx = next(i for i, l in enumerate(lines) if l.startswith("build ./electron.exe"))
block = [lines[idx]]
j = idx + 1
while j < len(lines) and (lines[j].startswith(" ") or lines[j - 1].endswith("$")):
    block.append(lines[j])
    j += 1

rhs = lines[idx].split(": link ", 1)[1]
explicit_inputs = rhs.split(" | ", 1)[0].split()
# Filter out any non-existent generated obj/res if needed
missing = [x for x in explicit_inputs if not (OUT / x).exists()]
if missing:
    print("Note: skipping missing pre-link inputs:", missing)
    explicit_inputs = [x for x in explicit_inputs if (OUT / x).exists()]

vars_map = {}
for b in block[1:]:
    s = b.strip()
    if " = " in s:
        k, v = s.split(" = ", 1)
        vars_map[k] = v

ldflags = vars_map.get("ldflags", "").replace("$:", ":").replace("$$", "$")
ldflags = re.sub(r'/demangle:no', '', ldflags)
ldflags = re.sub(r'/lldmap:\S+', '', ldflags)
ldflags = re.sub(r'/PDB:\S+', '', ldflags, flags=re.I)
# Disable ThinLTO codegen during symbol check! Wait: lld-link resolves symbols BEFORE ThinLTO codegen,
# or with /errorlimit:0 fails immediately at symbol resolution before running LTO backend!

rsp = OUT / "tmp_electron_undef_check.rsp"
rsp_parts = explicit_inputs + [
    vars_map.get("libs", ""),
    vars_map.get("solibs", ""),
    ldflags,
    vars_map.get("rlibs", ""),
]
rsp.write_text("\n".join(p for p in rsp_parts if p) + "\n", encoding="utf-8")

cmd = f'{prefix} /errorlimit:0 "@{rsp.name}"'
r = sp.run(cmd, cwd=str(OUT), shell=True, capture_output=True, text=True, errors="replace")
rsp.unlink(missing_ok=True)
ansi = re.compile(r"\x1b\[[0-9;]*m")
out_all = ansi.sub("", r.stdout + "\n" + r.stderr)
undefs = {}
other_errs = []
cur = None
for line in out_all.splitlines():
    if "undefined symbol:" in line:
        cur = line.split("undefined symbol:", 1)[1].strip()
        undefs.setdefault(cur, [])
    elif cur and ">>>" in line and len(undefs[cur]) < 3:
        undefs[cur].append(line.strip())
    elif "lld-link: error:" in line:
        other_errs.append(line.strip())

print(f"exit_code={r.returncode}, other_errs={len(other_errs)}, unique_undefs={len(undefs)}")
for e in other_errs[:10]:
    print(" ERR:", e)
for u, refs in undefs.items():
    print(" ", u)
    for rf in refs:
        print("   ", rf)
