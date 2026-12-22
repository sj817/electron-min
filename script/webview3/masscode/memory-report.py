"""Summarize WV3_MEMORY=1 massCode benchmark samples. All sizes are MiB."""

import csv
import json
from pathlib import Path
from statistics import mean, median
import sys


def role(row):
    if row.get("serviceName") == "network.mojom.NetworkService":
        return "Network"
    return {"Browser": "Main", "Tab": "Renderer"}.get(row["type"], row["type"])


def by_process(rows, key):
    values = {}
    for row in rows:
        name = role(row)
        values[name] = values.get(name, 0) + row[key] / 1024
    return values


def summarize(samples):
    roles = sorted({role(r) for s in samples for r in s["stages"]["idle"]["rows"]})
    out = {"n": len(samples), "stages": {}, "v8": {}, "time": {}}
    for stage in samples[0]["stages"]:
        rows = [s["stages"][stage] for s in samples]
        fields = ["commitKiB"]
        if stage == "idle":
            rows = [s["rows"] for s in rows]
            fields.extend(["ussKiB", "residentKiB"])
        averages = {}
        for field in fields:
            splits = [by_process(r, field) for r in rows]
            data = {k: mean(x.get(k, 0) for x in splits) for k in roles}
            totals = [sum(x.values()) for x in splits]
            averages[field[:-3]] = dict(roles=data, total=mean(totals),
                                        low=min(totals), high=max(totals), median=median(totals))
        out["stages"][stage] = averages
    for name in ["Main", "Renderer"]:
        heaps = [next(r["v8"] for r in s["stages"]["idle"]["rows"]
                      if role(r) == name and "v8" in r) for s in samples]
        data = {key: mean(h[key] for h in heaps) / 1048576 for key in
                ("heapUsed", "heapTotal", "external", "arrayBuffers")}
        data["codeHeap"] = mean(h["heap"]["totalHeapSizeExecutable"] for h in heaps) / 1024
        if name == "Renderer":
            data["blinkUsed"] = mean(h["blink"]["allocated"] for h in heaps) / 1024
            data["blinkTotal"] = mean(h["blink"]["total"] for h in heaps) / 1024
        out["v8"][name] = data
    for key in ("readyMs", "usableMs", "apiMs", "searchMs", "saveMs"):
        vals = [s[key] for s in samples if s.get(key) is not None]
        if vals:
            out["time"][key] = dict(median=median(vals), low=min(vals), high=max(vals))
    return out


def main(src, output):
    raw = json.loads(src.read_text(encoding="utf-8"))
    output.mkdir(exist_ok=True, parents=True)
    results = {}
    for engine, samples in raw["samples"].items():
        results[engine] = {"version": raw["manifest"]["images"][engine]["version"]}
        for phase in ("blank", "write", "restart"):
            results[engine][phase] = summarize([s[phase] for s in samples])
    (output / "memory.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    with (output / "memory.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["version", "scenario", "stage", "metric", "process", "mean_MiB", "share", "n"])
        for engine in results.values():
            for phase in ("blank", "write", "restart"):
                for stage, metrics in engine[phase]["stages"].items():
                    for field, data in metrics.items():
                        for k, value in data["roles"].items():
                            share = "" if field == "resident" else f"{value / data['total']:.4%}"
                            writer.writerow([engine["version"], phase, stage, field, k, round(value, 4),
                                             share, engine[phase]["n"]])
    for engine in results.values():
        print(engine["version"], {p: round(engine[p]["stages"]["idle"]["uss"]["total"], 1)
                                  for p in ("blank", "write", "restart")})


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
