"""Inventory explicit Ninja link inputs and GRIT payloads without rebuilding."""
import csv
import re
import struct
import sys
from collections import Counter, defaultdict
from pathlib import Path


def save(name, header, rows):
    with (dest / name).open('w', encoding='utf-8', newline='') as f:
        writer = csv.writer(f, lineterminator='\n')
        writer.writerow(header)
        writer.writerows(rows)


def inputs(line):
    return set(re.findall(r'obj/[^\s$]+?\.(?:obj|lib)\b', line.split(' |')[0]))


def inventory():
    with (out / 'obj/electron/electron_app.ninja').open(encoding='utf-8') as f:
        direct = inputs(next(line for line in f if line.startswith('build ./electron.exe ')))
    libs = {x for x in direct if x.endswith('.lib')}
    objects = direct - libs
    rules = {}
    archives = {}
    for path in (out / 'obj').rglob('*.ninja'):
        for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
            if not line.startswith('build obj/'):
                continue
            target, _, rest = line[6:].partition(': ')
            if target in libs and rest.startswith('alink '):
                archives[target] = inputs(rest)
            elif target.endswith('.obj'):
                fields = rest.split(' ', 2)
                if len(fields) >= 2:
                    rules[target] = fields[1].removeprefix('../../')
    expanded = set(objects)
    for members in archives.values():
        expanded.update(members)
    compare = defaultdict(Counter)
    counts = defaultdict(Counter)
    for obj in expanded:
        src = rules.get(obj, '')
        path = (src or obj).split('/')
        if shot and src and not src.startswith(('gen/', '../', 'electron/')):
            key = '/'.join(path[:4 if src.startswith('third_party/blink/') else 2])
            compare[key][(shot / src).is_file()] += 1
        levels = 4 if path[:2] == ['third_party', 'blink'] else 3
        group = '/'.join(path[:-1][:levels]) if src else '(unmapped)'
        counts[group]['direct' if obj in objects else 'archive'] += 1
    rows = [(k, c['direct'], c['archive'], sum(c.values())) for k, c in counts.items()]
    save('source-groups.csv', ['source_prefix', 'direct_obj', 'archive_only_obj', 'total_obj'],
         sorted(rows, key=lambda r: (-r[-1], r[0])))
    if shot:
        paths = [(k, sum(v.values()), v[True], v[False]) for k, v in compare.items()]
        save('shotium-paths.csv',
             ['source_prefix', 'baseline_objects', 'shotium_same_path', 'shotium_missing_path'],
             sorted(paths, key=lambda r: (-r[3], r[0])))
    save('archives.csv', ['link_input', 'explicit_members'],
         [(x, len(archives[x]) if x in archives else '') for x in sorted(libs)])
    print(len(direct), len(objects), len(libs), len(archives), len(expanded), len(expanded - rules.keys()))
    save('units.csv', ['object', 'source'], [(x, rules.get(x, '')) for x in sorted(expanded)])


def pak(name):
    data = (out / name).read_bytes()
    version, count, aliases = struct.unpack_from('<I4xHH', data)
    if version != 5:
        raise ValueError(name)
    entries = [struct.unpack_from('<HI', data, 12 + 6*i) for i in range(count + 1)]
    info = {}
    for line in (out / (name + '.info')).read_text(encoding='utf-8').splitlines():
        key, rid, path = line.split(',', 2)
        info[int(rid)] = key, path
    for (rid, start), (_, end) in zip(entries, entries[1:]):
        key, path = info.get(rid, ('', ''))
        yield name, rid, key, path, end - start


if __name__ == '__main__':
    out, dest = map(Path, sys.argv[1:3])
    shot = Path(sys.argv[3]) if len(sys.argv) > 3 else None
    dest.mkdir(parents=True, exist_ok=True)
    inventory()
    rows = [r for name in ('resources.pak', 'chrome_100_percent.pak',
                           'chrome_200_percent.pak') for r in pak(name)]
    save('payloads.csv', ['pack', 'id', 'key', 'grd', 'payload_bytes'],
         sorted(rows, key=lambda r: -r[-1]))
