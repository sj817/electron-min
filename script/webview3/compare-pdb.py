"""Summarize llvm-pdbutil dump -modules -section-contribs output by object path."""

import collections
import csv
import json
import re
import sys
from pathlib import Path


def load_sizes(path):
    modules = {}
    sizes = collections.Counter()
    with path.open(encoding="utf-8", errors="replace") as stream:
        for line in stream:
            if "Section Contributions" in line:
                break
            match = re.match(r"\s*Mod (\d+) \| `([^`]+)", line)
            if match:
                modules[int(match[1])] = match[2].replace(chr(92), "/").split("/obj/")[-1]
        for line in stream:
            if "mod =" in line:
                match = re.search(r"mod = (\d+), .*?size = (\d+)", line)
                if match:
                    sizes[modules.get(int(match[1]), "?")] += int(match[2])
    if not sizes or len(modules) < 1000:
        raise ValueError("Expected a complete WebView3 PDB dump")
    return sizes


def groups(path):
    parts = path.split("/")
    depth = 2 if parts[0] == "third_party" else 1
    if parts[0] in {"o:", "?", "* Linker *"}:
        return ("Linker / LTO", "Linker / LTO")
    parent = "/".join(parts[:depth])
    if parent == "third_party/blink" and parts[2] == "renderer":
        depth += 1
    sub = "/".join(parts[:depth+1])
    if parent == "third_party/electron_node" and sub.endswith("/libnode"):
        sub += "/js2c" if path.endswith("node_javascript.obj") else "/other"
    return parent, sub


def compare(dumps, output):
    output.mkdir(parents=True, exist_ok=True)
    levels = [collections.defaultdict(lambda: [0, 0]) for _ in range(3)]
    for version, dump in enumerate(dumps):
        for path, size in load_sizes(dump).items():
            for index, label in enumerate((*groups(path), path)):
                levels[index][label][version] += size
    for level, rows in zip(("components", "subgroups", "objects"), levels):
        with (output / (level + ".csv")).open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(("path", "v3_bytes", "v4_bytes", "delta_bytes", "v4_share"))
            total = sum(row[1] for row in rows.values())
            for path, (old, new) in sorted(rows.items(), key=lambda x: -x[1][1]):
                writer.writerow((path, old, new, new - old, f"{new / total:.6%}"))
    for level in levels[:2]:
        print([sum(x[i] for x in level.values()) for i in range(2)])
    (output / "components.json").write_text(
        json.dumps(dict(components=levels[0], subgroups=levels[1]), indent=2), encoding="utf-8")


if __name__ == "__main__":
    compare([Path(arg) for arg in sys.argv[1:3]], Path(sys.argv[3]))
