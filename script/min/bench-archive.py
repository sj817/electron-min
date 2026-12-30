#!/usr/bin/env python3
"""Fair same-algorithm archive benchmark: Official Stock Electron 47 vs latest electron-min.
Pass extra label=path args to include e.g. v0.6.0-v39=D:/.../electron-min/runtime.
"""
import argparse, json, os, shutil, subprocess, tempfile, time
from pathlib import Path

SEVEN_ZIP = r"C:\Program Files-Zipz.exe" if os.name == "nt" else (shutil.which("7z") or "")
OUT_JSON = Path("D:/Github/electron/dist/electron-min/fair_archive_baselines.json")
EXCLUDE = {"default_app.asar", "v8_read_only_heap.bin"}
DEFAULT_TARGETS = [
    ("Official-47", Path("D:/Github/electron/dist/electron-min/v47/runtime")),
    ("v0.5.0-v38", Path("D:/Github/electron/dist/electron-min/Release-x64-v38/runtime")),
]
OFFICIAL_ZIP = Path("D:/Github/electron/dist/electron-min/v47/electron-v47.0.0-nightly.20261211-win32-x64.zip")

def stage(src: Path, dst: Path):
    tot, cnt, ex = 0, 0, []
    for root, _, files in os.walk(src):
        for fn in files:
            sf = Path(root) / fn
            rel = sf.relative_to(src)
            if fn.lower() in EXCLUDE:
                ex.append(str(rel).replace("\\", "/"))
                continue
            df = dst / rel
            df.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(sf, df)
            tot += sf.stat().st_size
            cnt += 1
    return tot, cnt, sorted(ex)

def bench(label: str, rt: Path):
    with tempfile.TemporaryDirectory(prefix=f"wv3_{label}_") as td:
        tdp = Path(td); sd = tdp / "s"; sd.mkdir()
        unp, cnt, ex = stage(rt, sd)
        t0 = time.time()
        zp = tdp / "a.zip"
        subprocess.run([SEVEN_ZIP,"a","-tzip","-mx=9","-mfb=258","-mpass=15",str(zp),"*"],
                       cwd=str(sd), check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        zt = round(time.time() - t0, 1)
        t0 = time.time()
        sp = tdp / "a.7z"
        subprocess.run([SEVEN_ZIP,"a","-t7z","-mx=9","-m0=BCJ2","-m1=LZMA2:d=128m:fb=273",
                        "-m2=LZMA:d=4m","-m3=LZMA:d=4m","-mb0:1","-mb0s1:2","-mb0s2:3",str(sp),"*"],
                       cwd=str(sd), check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        st = round(time.time() - t0, 1)
        row = {"label": label, "runtime_dir": str(rt), "file_count": cnt, "excluded": ex,
               "unpacked_bytes": unp, "zip_mx9_bytes": zp.stat().st_size, "zip_s": zt,
               "sevenz_bcj2_lzma2_bytes": sp.stat().st_size, "sevenz_s": st}
        if label == "Official-47" and OFFICIAL_ZIP.exists():
            row["official_shipped_zip_bytes"] = OFFICIAL_ZIP.stat().st_size
            row["official_shipped_zip_note"] = "Includes default_app.asar (upstream Deflate zip)"
        print(f"{label:12s} | files={cnt:3d} | unp={unp:>11,d} B | zip={row['zip_mx9_bytes']:>11,d} B ({zt}s) | 7z={row['sevenz_bcj2_lzma2_bytes']:>10,d} B ({st}s)", flush=True)
        return row

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("targets", nargs="*", help="Optional label=path pairs (defaults to Official-47 + v0.5.0-v38)")
    a = ap.parse_args()
    targets = [ (x.split("=",1)[0], Path(x.split("=",1)[1])) for x in a.targets ] if a.targets else DEFAULT_TARGETS
    rows = [bench(l, p) for l, p in targets if p.is_dir()]
    OUT_JSON.write_text(json.dumps({
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "exclusion_filter": sorted(EXCLUDE),
        "zip_method": "7z a -tzip -mx=9 -mfb=258 -mpass=15",
        "sevenz_method": "7z a -t7z -mx=9 -m0=BCJ2 -m1=LZMA2:d=128m:fb=273 -m2=LZMA:d=4m -m3=LZMA:d=4m -mb0:1 -mb0s1:2 -mb0s2:3",
        "results": rows
    }, indent=2, ensure_ascii=False), encoding="utf-8")
    print("WROTE", OUT_JSON)

if __name__ == "__main__": main()
