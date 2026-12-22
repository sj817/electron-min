"""How much private memory never changes once the app has settled?

  python pagestab.py RUNTIME [APP_IMAGE] -- FLAGS...

Runs massCode (editor open), hashes every resident private page after 75 s,
uses the app for a few seconds (typing, scrolling, search, HTTP API), waits and
hashes again. A page with the same contents at the same address is one that a
file-backed image of the settled process could provide without private memory;
the rest has to stay private. Also counts zero-filled pages and pages whose
contents occur more than once.
"""
import collections
import hashlib
import json
import os
import subprocess
import sys
import time

import psutil

import pagemap as pm

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '../../..'))
ZERO = hashlib.blake2b(bytes(4096), digest_size=8).digest()


def snapshot(pid):
  """{address: (owner, digest)} of resident, non-shareable pages."""
  h = pm.k32.OpenProcess(pm.PROCESS_QUERY_INFORMATION | pm.PROCESS_VM_READ, False, pid)
  regions = list(pm.regions(h))
  stacks, heaps = pm.thread_stacks(h, pid), pm.process_heaps(h)
  reserve = collections.Counter()
  for r in regions:
    if r.State != 0x10000:
      reserve[r.AllocationBase] += r.RegionSize
  oilpan = {b for b, s in reserve.items() if s == 32 * pm.GIB and not any(
      r.AllocationBase == b and r.State == pm.MEM_COMMIT and
      (r.BaseAddress >= b + 16 * pm.GIB or (r.BaseAddress - b) % 0x20000) for r in regions)}

  def owner(r):
    b = r.AllocationBase
    if r.Type == pm.MEM_IMAGE:
      return 'image data (.data etc.)'
    if r.Type == pm.MEM_MAPPED:
      return 'mapped'
    if b in stacks:
      return 'thread stacks'
    if b in heaps:
      return 'NT heap'
    size = reserve[b]
    if b in oilpan:
      return 'Oilpan'
    label = pm.reservation_label(size, None)
    if label:
      return label
    if size == pm.GIB:
      return 'V8 trusted space (1 GiB)'
    if size == pm.GIB // 2:
      return 'V8 code range (512 MiB)'
    return 'other private'

  out = {}
  for r in regions:
    if r.State != pm.MEM_COMMIT or r.Protect & 0x101:  # no access / guard
      continue
    name = owner(r)
    for off in range(0, r.RegionSize, 1 << 24):
      size = min(1 << 24, r.RegionSize - off)
      base = r.BaseAddress + off
      bits = pm.page_bits(h, base, size)
      resident = [i for i, v in enumerate(bits) if v & 1 and not v & (1 << 15)]
      start = 0
      while start < len(resident):
        end = start
        while end + 1 < len(resident) and resident[end + 1] == resident[end] + 1:
          end += 1
        first = resident[start]
        data = pm.read(h, base + first * 4096, (end - start + 1) * 4096)
        for k in range(end - start + 1):
          digest = hashlib.blake2b(data[k * 4096:(k + 1) * 4096], digest_size=8).digest() if data else os.urandom(8)
          out[base + (first + k) * 4096] = (name, digest)
        start = end + 1
  pm.k32.CloseHandle(h)
  return out


def main():
  sep = sys.argv.index('--')
  runtime, *image = sys.argv[1:sep]
  marker = os.path.join(REPO, 'dist/webview3/pagestab-act.json')
  if os.path.exists(marker):
    os.remove(marker)
  env = dict(os.environ, WV3_HOLD_ACT='100000', WV3_HOLD_ACT_OUT=marker)
  run = subprocess.run(['node', os.path.join(HERE, 'masscode-hold.mjs'), runtime, *image, '--', *sys.argv[sep + 1:]],
                       env=env, capture_output=True, text=True, check=True)
  start = time.time()
  root = psutil.Process(json.loads(run.stdout.strip().split('\n')[-1])['pids']['Browser'])
  procs = [root] + root.children(recursive=True)
  time.sleep(75)
  first = [snapshot(p.pid) for p in procs]
  if time.time() - start > 97:
    print('warning: first snapshot was slow')
  while not os.path.exists(marker):
    time.sleep(0.5)
  time.sleep(12)
  second = [snapshot(p.pid) for p in procs]
  print('activity', open(marker).read())
  every = collections.Counter(d for s in second for _, d in s.values())
  mib = lambda n: f'{n / 256:7.1f}'
  for p, a, b in zip(procs, first, second):
    rows = collections.defaultdict(lambda: [0] * 5)
    for addr, (name, digest) in b.items():
      row = rows[name]
      row[0] += 1
      row[1] += a.get(addr, (0, 0))[1] == digest
      row[2] += addr in a and a[addr][1] != digest
      row[3] += digest == ZERO
      row[4] += digest != ZERO and every[digest] > 1
    kind = next((c[7:] for c in p.cmdline() if c.startswith('--type=')), 'browser')
    print(f'\n{kind}: MiB private  unchanged  changed    zero  repeated  (settled snapshot {len(a) / 256:.1f})')
    for name, row in sorted(rows.items(), key=lambda kv: -kv[1][0]) + [('TOTAL', [sum(r[i] for r in rows.values()) for i in range(5)])]:
      if row[0] >= 25:
        print(f'{name:28}', *(mib(n) for n in row))
  subprocess.run(['taskkill', '/F', '/T', '/PID', str(root.pid)], capture_output=True)


if __name__ == '__main__':
  main()
