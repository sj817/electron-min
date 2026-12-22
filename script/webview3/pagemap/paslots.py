"""Sample PartitionAlloc slots of one size and show what is in them.

  python paslots.py PDB_DUMP_DIR PID SLOT_SIZE [--n 12] [--kind exe|ascii|utf16|other]

Prints hex + ASCII of sample slots and, for every qword that points into the
main exe, the nearest PDB public symbol. Also tallies the first-qword target
and simple content classes across all slots of that size (live and free).
"""
import argparse
import bisect
import collections
import os
import re
import struct

import pagemap
import pawalk

ASCII = re.compile(rb'[\x20-\x7e]{6,}.*', re.S)
UTF16 = re.compile(rb'(?:[\x20-\x7e]\x00){4,}.*', re.S)


def publics(dump):
  text = open(os.path.join(dump, 'publics.txt'), encoding='utf-8', errors='replace').read()
  out = collections.defaultdict(list)
  for m in re.finditer(r'S_PUB32 \[size = \d+\] `([^`]*)`\s+flags = [^,]*, addr = (\d{4}):(\d+)', text):
    out[int(m.group(2))].append((int(m.group(3)), m.group(1)))
  for v in out.values():
    v.sort()
  return out


def spans(h):
  """Yield (span_address, slot_size, live, span_bytes) for the PA core pools."""
  regs = list(pagemap.regions(h))
  reserve = collections.Counter()
  for r in regs:
    if r.State != 0x10000:
      reserve[r.AllocationBase] += r.RegionSize
  committed = [r for r in regs if r.State == pagemap.MEM_COMMIT]
  exe_base, _ = pawalk.exe_info(h)
  GIB, SUP = pawalk.GIB, pawalk.SUPER

  def commits_in(lo, hi):
    return sorted({r.BaseAddress & ~(SUP - 1) for r in committed if lo <= r.BaseAddress < hi})

  def plausible(addr):
    raw = pagemap.read(h, addr, 128 * 32)
    return bool(raw) and any(raw[i * 32 + 31] & 0x40 and not raw[i * 32 + 31] & 0x3f and
                             exe_base <= struct.unpack_from('<Q', raw, i * 32 + 16)[0] < exe_base + (1 << 32)
                             for i in range(1, 127))
  for base, size in reserve.items():
    if size != 32 * GIB:
      continue
    brp = commits_in(base + 16 * GIB, base + 32 * GIB)
    for cand in [b for b, s in reserve.items() if s >= GIB and b != base]:
      if not (brp and any(plausible(cand + (s - base - 16 * GIB) + 3 * 4096) for s in brp[:4])):
        continue
      for pool, inner in ((base, 4096), (base + 16 * GIB, 3 * 4096)):
        for s in commits_in(pool, pool + 16 * GIB):
          meta = pagemap.read(h, cand + (s - pool) + inner, 128 * 32)
          if not meta:
            continue
          for i in range(1, 127):
            e = meta[i * 32:(i + 1) * 32]
            if not e[31] & 0x40 or e[31] & 0x3f:
              continue
            b = pagemap.read(h, struct.unpack_from('<Q', e, 16)[0], 40)
            if not b:
              continue
            ss, bits = struct.unpack_from('<QI', b, 24)
            live = struct.unpack_from('<I', e, 24)[0] & 0x7fff
            yield s + i * pawalk.PPAGE, ss, live, (bits & 0xff) * 4096 if ss < (1 << 20) else ss
      return


def main():
  ap = argparse.ArgumentParser()
  ap.add_argument('dump')
  ap.add_argument('pid', type=int)
  ap.add_argument('size', type=int)
  ap.add_argument('--n', type=int, default=10)
  ap.add_argument('--kind', default=None)
  args = ap.parse_args()
  pubs = publics(args.dump)
  h = pagemap.k32.OpenProcess(pagemap.PROCESS_QUERY_INFORMATION | pagemap.PROCESS_VM_READ, False, args.pid)
  exe_base, secs = pawalk.exe_info(h)
  ordered = [n for n, _ in sorted(secs.items(), key=lambda kv: kv[1][0])]

  def sym(q):
    rva = q - exe_base
    for name, (lo, hi) in secs.items():
      if lo <= rva < hi:
        lst = pubs.get(ordered.index(name) + 1, [])
        j = bisect.bisect_right(lst, (rva - lo, '￿')) - 1
        return f'{name}:{lst[j][1][:80]}+{rva - lo - lst[j][0]:#x}' if j >= 0 else name
    return None

  first, kinds = collections.Counter(), collections.Counter()
  shown = total = 0
  for addr, ss, live, nbytes in spans(h):
    if ss != args.size or not live:
      continue
    data = pagemap.read(h, addr, nbytes) or b''
    for off in range(0, len(data) - ss + 1, ss):
      slot = data[off:off + ss]
      s0 = sym(struct.unpack_from('<Q', slot, 0)[0])
      total += 1
      if s0:
        cls = 'exe'
        first[s0.split('+')[0]] += 1
      elif ASCII.fullmatch(slot[:16]):
        cls = 'ascii'
      elif UTF16.fullmatch(slot[:16]):
        cls = 'utf16'
      else:
        cls = 'zero' if not any(slot) else 'other'
      kinds[cls] += 1
      if shown < args.n and cls != 'zero' and args.kind in (None, cls) and (total * 7919) % 4001 == 3:
        shown += 1
        qs = [struct.unpack_from('<Q', slot, k)[0] for k in range(0, min(ss, 64), 8)]
        print(f'{addr + off:#x}: ' + ' '.join(f'{q:016x}' for q in qs))
        print('    ' + ''.join(chr(c) if 32 <= c < 127 else '.' for c in slot[:min(ss, 96)]))
        for q in qs:
          s = sym(q)
          if s:
            print(f'    -> {q:#x} {s}')
  print(f'\n{total} slots scanned (live and free) of size {args.size}')
  print('first qword target:', first.most_common(12))
  print('content:', kinds.most_common())


if __name__ == '__main__':
  main()
