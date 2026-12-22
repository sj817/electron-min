"""Attribute live NT-heap blocks of a process without stack traces.

  python heapwho.py PID HEAP_ADDRESS [--out DIR]

1. `!heap -hl HEAP` (cdb, non-invasive) lists every block.
2. The first qword of each busy block is read; if it points into a loaded
   module it is treated as a vtable and resolved with `ln` (PDB / MS symbols).
3. Blocks without a vtable are classified by content (UTF-16 text, ASCII
   text, pointer array, other) and reported by size.
"""
import argparse
import collections
import ctypes
import os
import re
import subprocess
import tempfile

import pagemap

CDB = r'C:\Program Files (x86)\Windows Kits\10\Debuggers\x64\cdb.exe'
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
SYMBOLS = ';'.join([os.path.join(ROOT, r'dist\cr161\src\out\WebView3Release'),
                    'srv*' + os.path.join(ROOT, r'dist\symcache') + '*https://msdl.microsoft.com/download/symbols'])


def cdb(pid, commands, out):
  script = out + '.cdb'
  with open(script, 'w') as f:
    f.write('\n'.join(commands + ['q']) + '\n')
  with open(out, 'w', encoding='utf-8', errors='replace') as f:
    subprocess.run([CDB, '-pv', '-p', str(pid), '-y', SYMBOLS, '-cf', script], stdout=f, stderr=subprocess.STDOUT,
                   timeout=1800)
  return open(out, encoding='utf-8', errors='replace').read()


def modules(pid):
  import psutil
  out = []
  for m in psutil.Process(pid).memory_maps(grouped=False):
    pass
  return out


def classify(raw):
  if len(raw) < 16:
    return 'tiny'
  if re.fullmatch(rb'(?:[\x20-\x7e]\x00){4,}.*', raw[:64], re.S):
    return 'utf16 text'
  if re.fullmatch(rb'[\x09\x0a\x0d\x20-\x7e]{8,}.*', raw[:64], re.S):
    return 'ascii text'
  return 'other'


def main():
  ap = argparse.ArgumentParser()
  ap.add_argument('pid', type=int)
  ap.add_argument('heap')
  ap.add_argument('--out')
  ap.add_argument('--top', type=int, default=40)
  args = ap.parse_args()
  out = args.out or tempfile.mkdtemp(prefix='heapwho-')

  text = cdb(args.pid, [f'!heap -hl {args.heap}', 'lm'], os.path.join(out, 'hl.txt'))
  blocks = []
  for m in re.finditer(r'^\s+([0-9a-f]{12,16}): [0-9a-f]+ \. ([0-9a-f]+) \[[0-9a-f]+\] - busy \(([0-9a-f]+)\)', text, re.M):
    blocks.append((int(m.group(1), 16) + 0x10, int(m.group(3), 16)))
  for m in re.finditer(r'^\s+([0-9a-f]{12,16}): [0-9a-f]+ \[commited ([0-9a-f]+), unused ([0-9a-f]+)\] - busy', text, re.M):
    blocks.append((int(m.group(1), 16) + 0x40, int(m.group(2), 16) - int(m.group(3), 16)))
  for m in re.finditer(r'^\s+([0-9a-f]{12,16}): [0-9a-f]+ - busy \(([0-9a-f]+)\)', text, re.M):
    blocks.append((int(m.group(1), 16) + 0x10, int(m.group(2), 16)))
  mods = []
  for m in re.finditer(r'^([0-9a-f`]{17})\s+([0-9a-f`]{17})\s+(\S+)', text, re.M):
    mods.append((int(m.group(1).replace('`', ''), 16), int(m.group(2).replace('`', ''), 16), m.group(3)))

  h = pagemap.k32.OpenProcess(pagemap.PROCESS_QUERY_INFORMATION | pagemap.PROCESS_VM_READ, False, args.pid)
  first, kinds = {}, collections.Counter()
  by_ptr = collections.defaultdict(lambda: [0, 0])
  for addr, size in blocks:
    raw = pagemap.read(h, addr, min(size, 64)) or b''
    if len(raw) >= 0x18 and raw[0x14:0x18] == bytes.fromhex('c0d0e0f0'):
      continue  # LFH UserBlocks container; its entries are listed separately
    q = int.from_bytes(raw[:8], 'little') if len(raw) >= 8 else 0
    mod = next((name for lo, hi, name in mods if lo <= q < hi), None)
    if mod:
      by_ptr[q][0] += size
      by_ptr[q][1] += 1
    else:
      kinds[(classify(raw), size >= 4096)] += size
  pagemap.k32.CloseHandle(h)

  top = sorted(by_ptr.items(), key=lambda kv: -kv[1][0])[:200]
  names = {}
  if top:
    sym = cdb(args.pid, [f'.printf "@@%p ", 0x{q:x}; ln 0x{q:x}' for q, _ in top], os.path.join(out, 'ln.txt'))
    for m in re.finditer(r'@@([0-9a-f`]+) (.*?)(?=@@|\Z)', sym, re.S):
      q = int(m.group(1).replace('`', ''), 16)
      line = next((l.strip() for l in m.group(2).splitlines() if l.strip().startswith('(')), '')
      names[q] = re.sub(r'^\([0-9a-f`]+\)\s+', '', line).split('|')[0].strip() or hex(q)
  by_name = collections.defaultdict(lambda: [0, 0])
  for q, (size, count) in by_ptr.items():
    n = names.get(q) or next((f'{name} (unresolved)' for lo, hi, name in mods if lo <= q < hi), '?')
    n = re.sub(r'\+0x[0-9a-f]+$', '', n)
    by_name[n][0] += size
    by_name[n][1] += count

  containers = 0
  total = sum(s for _, s in blocks)
  print(f'{len(blocks)} busy blocks, {total / 1048576:.2f} MiB requested')
  print('\n== by first-qword symbol (vtable or code/data pointer)')
  for n, (size, count) in sorted(by_name.items(), key=lambda kv: -kv[1][0])[:args.top]:
    print(f'   {size / 1024:9.1f} KiB {count:6}  {n}')
  print('\n== no module pointer, by content (large = >=4 KiB blocks)')
  for (k, large), size in kinds.most_common():
    print(f'   {size / 1024:9.1f} KiB  {k}{" (large)" if large else ""}')
  big = sorted(blocks, key=lambda b: -b[1])[:12]
  print('\n== largest blocks: ' + ', '.join(f'{hex(a)}:{s // 1024}K' for a, s in big))


if __name__ == '__main__':
  main()
