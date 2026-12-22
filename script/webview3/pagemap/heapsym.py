"""Symbolize and group the profiles written by WEBVIEW3_HEAP_PROFILE.

  python heapsym.py DIR [--depth N] [--grep TEXT] [--top N]

Every sample stands for `total` live bytes. Samples are grouped by their first
N frames that say something about the caller (allocator plumbing and generic
containers are skipped). --grep lists full stacks that contain TEXT.
"""
import argparse
import collections
import glob
import os
import re
import subprocess

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), '../../..'))
SRC = os.path.join(REPO, 'dist/cr161/src')
SYMBOLIZER = os.path.join(SRC, 'third_party/llvm-build/Release+Asserts/bin/llvm-symbolizer.exe')
EXE = os.path.join(SRC, 'out/WebView3Release/electron.exe')
IMAGE_SIZE = 0x20000000

PLUMBING = re.compile(
    r'PoissonAllocationSampler|ThreadLocalStorage|UncheckedMalloc|sampling_heap_profiler|poisson_allocation|allocation_sampler|allocator_shim|partition_alloc|PartitionAlloc|'
    r'allocator::|^operator new|^malloc|^calloc|^realloc|^_?aligned|^std::|^__|^absl::|^base::internal::(Partition|Vector)|'
    r'^WTF::(Vector|HashTable|Partition)|^blink::(Vector|HashTable|Partitions|HashMap|HashSet)|'
    r'dispatcher|HeapProfile|^base::(HeapArray|flat_|BindOnce|BindRepeating|MakeRef)|make_unique|^base::circular_deque')
LOOP = re.compile(r'^base::(TaskAnnotator|MessagePump|RunLoop|sequence_manager|internal::(Thread|Worker|Invoker|Bind))|'
                  r'OnceCallback|RepeatingCallback|^BaseThreadInit|^RtlUser')


def names_for(rvas):
  # One query per address, blank-line separated with the LLVM style.
  proc = subprocess.run([SYMBOLIZER, '--obj=' + EXE, '--relative-address', '--demangle', '--output-style=LLVM'],
                        input='\n'.join(hex(r) for r in rvas), capture_output=True, text=True, check=True)
  out = {}
  for rva, block in zip(rvas, proc.stdout.replace('\r', '').strip('\n').split('\n\n')):
    lines = block.split('\n')
    out[rva] = [(lines[i], lines[i + 1] if i + 1 < len(lines) else '') for i in range(0, len(lines), 2)]
  return out


def short(name):
  name = re.sub(r'\(.*', '', name)
  while '<' in name:
    new = re.sub(r'<[^<>]*>', '', name)
    if new == name:
      break
    name = new
  return name


def component(name):
  # The release PDB has public symbols only, so group by outermost namespace.
  m = re.match(r"[`\[]?([A-Za-z_]\w*)::", name)
  return m.group(1) if m else 'C / other'


def main():
  p = argparse.ArgumentParser()
  p.add_argument('dir')
  p.add_argument('--depth', type=int, default=3)
  p.add_argument('--top', type=int, default=30)
  p.add_argument('--grep')
  args = p.parse_args()
  profiles = {}
  rvas = set()
  for path in glob.glob(os.path.join(args.dir, 'heap-*.txt')):
    with open(path) as f:
      base = int(f.readline().split()[1], 16)
      rows = []
      for line in f:
        total, size, kind, *pcs = line.split()
        # Return addresses: step back into the call.
        stack = [int(pc, 16) - base - 1 for pc in pcs]
        rows.append((int(total), int(size), int(kind), stack))
        rvas.update(a for a in stack if 0 < a < IMAGE_SIZE)
    profiles[os.path.basename(path)] = rows
  names = names_for(sorted(rvas))

  for profile, rows in profiles.items():
    total = sum(r[0] for r in rows)
    print(f'\n=== {profile}: {total / 1048576:.1f} MiB live in {len(rows)} samples')
    groups = collections.defaultdict(lambda: [0, collections.Counter()])
    comps = collections.Counter()
    for bytes_, size, _, stack in rows:
      frames = []
      for a in stack:
        for name, loc in names.get(a, [('[system dll]', '')]):
          frames.append((short(name), loc))
      useful = [f for f in frames if not PLUMBING.search(f[0]) and f[0] != '??']
      if args.grep:
        if any(args.grep in f[0] for f in frames):
          print(f'{bytes_ / 1024:8.0f} KiB size {size}')
          for name, loc in useful:
            print('      ', name)
        continue
      key = [f[0] for f in useful if not LOOP.search(f[0])][:args.depth]
      g = groups[' < '.join(key)]
      g[0] += bytes_
      g[1][size] += 1
      if useful:
        comps[component(useful[0][0])] += bytes_
    if args.grep:
      continue
    print('-- by component')
    for name, value in comps.most_common(18):
      print(f'{value / 1024:8.0f} KiB  {name}')
    print('-- by caller')
    for key, (value, sizes) in sorted(groups.items(), key=lambda kv: -kv[1][0])[:args.top]:
      print(f'{value / 1024:8.0f} KiB  {key}   sizes {dict(sizes.most_common(3))}')


if __name__ == '__main__':
  main()
