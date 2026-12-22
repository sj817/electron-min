"""Walk PartitionAlloc metadata of a live process and attribute malloc memory.

  python pawalk.py PDB_DUMP_DIR PID [PID ...] [--top N]

For every super page in the PartitionAlloc pools the out-of-gigacage metadata
(one 32-byte PartitionPageMetadata per 16 KiB partition page) gives each slot
span's bucket (slot size) and live slot count. Live slots whose first qword
is an electron.exe vtable are counted per class (vtables from the PDB
publics dump, see datamap.py).

Layout facts (47.0.0-webview3.4, x64, MOVE_METADATA_OUT_OF_GIGACAGE):
  metadata(S) = metadata_region + (S - pool_base) + inner(pool)
  inner: regular 4 KiB, BRP 12 KiB, configurable 20 KiB
  PartitionPageMetadata: freelist_head, next_slot_span, bucket, u32
  {num_allocated:15, num_unprovisioned:15, marked_full:1}, ..., last byte
  {slot_span_metadata_offset:6, is_valid:1, has_valid_span_after:1}
  PartitionBucket: 3 pointers, size_t slot_size, u32 {pages_per_span:8, ...}
"""
import argparse
import collections
import ctypes
import os
import re
import struct

import pagemap

GIB = 1 << 30
SUPER = 2 << 20
PPAGE = 16 << 10
INNER = {'regular': 4096, 'brp': 3 * 4096, 'configurable': 5 * 4096}


def vtables(dump):
  out = {}
  text = open(os.path.join(dump, 'publics.txt'), encoding='utf-8', errors='replace').read()
  for m in re.finditer(r"S_PUB32 \[size = \d+\] `(\?\?_7[^`]*)`\s+flags = [^,]*, addr = 0002:(\d+)", text):
    out[int(m.group(2))] = m.group(1)
  return out


def demangle_vft(name):
  # ??_7Foo@bar@@6B@ -> bar::Foo
  m = re.match(r'\?\?_7(.*?)@@6B', name)
  if not m:
    return name
  parts = [p for p in m.group(1).split('@') if p]
  return '::'.join(reversed(parts))


def exe_info(h):
  buf = ctypes.create_unicode_buffer(1024)
  for r in pagemap.regions(h):
    if r.Type == pagemap.MEM_IMAGE and r.BaseAddress == r.AllocationBase:
      if pagemap.k32.K32GetMappedFileNameW(h, r.BaseAddress, buf, 1024) and buf.value.lower().endswith('.exe'):
        secs = {n: (lo, hi) for lo, hi, n in pagemap.pe_sections(pagemap.dos_path(buf.value))}
        return r.BaseAddress, secs
  raise SystemExit('electron.exe not mapped')


def analyze(pid, vft, top):
  h = pagemap.k32.OpenProcess(pagemap.PROCESS_QUERY_INFORMATION | pagemap.PROCESS_VM_READ, False, pid)
  regs = list(pagemap.regions(h))
  reserve = collections.Counter()
  for r in regs:
    if r.State != 0x10000:
      reserve[r.AllocationBase] += r.RegionSize
  committed = [r for r in regs if r.State == pagemap.MEM_COMMIT]
  exe_base, secs = exe_info(h)
  rdata_lo = exe_base + secs['.rdata'][0]
  rdata_hi = exe_base + secs['.rdata'][1]

  # Pair (PA core pool, metadata region) by checking that the metadata entry
  # for the pool's first committed BRP super page is a valid slot span.
  def commits_in(lo, hi):
    return sorted({r.BaseAddress & ~(SUPER - 1) for r in committed if lo <= r.BaseAddress < hi})

  def plausible(addr):
    raw = pagemap.read(h, addr, 128 * 32)
    if not raw:
      return False
    ok = 0
    for i in range(1, 127):
      e = raw[i * 32:(i + 1) * 32]
      if e[31] & 0x40 and not e[31] & 0x3f and exe_base <= struct.unpack_from('<Q', e, 16)[0] < exe_base + (1 << 32):
        ok += 1
    return ok > 0

  pools, region = {}, None
  big = [b for b, sz in reserve.items() if sz >= GIB]
  for base, size in reserve.items():
    if size != 32 * GIB:
      continue
    # Oilpan's caged heap is also a 32 GiB reservation; PA commits slot spans
    # 16 KiB into each super page, Oilpan only whole 128 KiB pages.
    if not any(r.AllocationBase == base and (r.BaseAddress - base) % 0x20000 for r in committed):
      continue
    # With BackupRefPtr the slots live in the upper (BRP) half; without it
    # (enable_backup_ref_ptr_support=false) only the regular half is used.
    brp_supers = commits_in(base + 16 * GIB, base + 32 * GIB)
    reg_supers = commits_in(base, base + 16 * GIB)
    for cand in big:
      if cand == base:
        continue
      if any(plausible(cand + (s - base - 16 * GIB) + INNER['brp']) for s in brp_supers[:4]) or          any(plausible(cand + (s - base) + INNER['regular']) for s in reg_supers[:4]):
        pools['regular'] = (base, 16 * GIB)
        pools['brp'] = (base + 16 * GIB, 16 * GIB)
        region = cand
        break
    if region:
      break
  if region is None:
    raise SystemExit('PartitionAlloc pool / metadata region not found')
  for base, size in reserve.items():
    if size == 16 * GIB and base != region and base % (16 * GIB) == 0:
      pools['configurable'] = (base, 16 * GIB)

  supers = collections.defaultdict(set)
  for name, (pb, ps) in pools.items():
    supers[name] = set(commits_in(pb, pb + ps))
  print(f'   metadata region {region:#x}, pools ' + ', '.join(f'{k}@{v[0]:#x}' for k, v in pools.items()))

  bucket_cache = {}

  def bucket(addr):
    if addr not in bucket_cache:
      raw = pagemap.read(h, addr, 40)
      bucket_cache[addr] = struct.unpack_from('<QI', raw, 24) if raw else (0, 0)
    return bucket_cache[addr]

  by_size = collections.defaultdict(lambda: [0, 0, 0])  # + resident bytes appended per span  # slot_size -> live bytes, live slots, span bytes
  by_root = collections.Counter()
  by_class = collections.defaultdict(lambda: [0, 0])
  roots = {}
  total_live = total_span = 0
  for name, ss in supers.items():
    pb = pools[name][0]
    for s in sorted(ss):
      meta = pagemap.read(h, region + (s - pb) + INNER[name], 128 * 32)
      if not meta:
        continue
      root = struct.unpack_from('<Q', meta, 0)[0]
      for i in range(1, 127):
        e = meta[i * 32:(i + 1) * 32]
        flags = e[31]
        if not flags & 0x40 or flags & 0x3f:
          continue  # not valid, or not the head of a slot span
        bptr = struct.unpack_from('<Q', e, 16)[0]
        if not bptr:
          continue
        slot_size, bits = bucket(bptr)
        if not slot_size:
          continue
        word = struct.unpack_from('<I', e, 24)[0]
        live = word & 0x7fff
        span_pages = bits & 0xff
        span_bytes = span_pages * 4096 if slot_size < (1 << 20) else slot_size
        by_size[slot_size][0] += live * slot_size
        by_size[slot_size][1] += live
        by_size[slot_size][2] += span_bytes
        bits_list = pagemap.page_bits(h, s + i * PPAGE, span_bytes)
        by_size[slot_size].append(sum(4096 for b in bits_list if b & 1))
        by_root[(name, root)] += live * slot_size
        total_live += live * slot_size
        total_span += span_bytes
        if live and slot_size <= 64 << 10 and vft:
          span = pagemap.read(h, s + i * PPAGE, min(span_bytes, 256 << 10))
          if span:
            for off in range(0, len(span) - 8, slot_size):
              q = struct.unpack_from('<Q', span, off)[0]
              if span[off:off + 2] == bytes.fromhex('3082') and span[off + 4:off + 6] == bytes.fromhex('3082'):
                c = by_class['(DER certificate bytes)']
                c[0] += slot_size
                c[1] += 1
                continue
              if rdata_lo <= q < rdata_hi:
                cls = vft.get(q - rdata_lo)
                if cls:
                  c = by_class[demangle_vft(cls)]
                  c[0] += slot_size
                  c[1] += 1
  pagemap.k32.CloseHandle(h)

  print(f'\n== pid {pid}: live {total_live / 1048576:.2f} MiB in slots, span capacity {total_span / 1048576:.2f} MiB')
  print('   pools: ' + ', '.join(f'{k} {len(v)} super pages' for k, v in supers.items()))
  print('   by root (pool, PartitionRoot*):')
  for (pool, root), b in by_root.most_common(8):
    print(f'   {b / 1048576:8.2f} MiB  {pool} root {root:#x}')
  res_total = sum(sum(v[3:]) for v in by_size.values())
  print(f'   resident in slot spans {res_total / 1048576:.2f} MiB; by resident minus live:')
  print('   by slot size (live MiB, slots, span MiB, resident MiB):')
  order = os.environ.get('PAWALK_ORDER')
  key = (lambda kv: -kv[1][0]) if order == 'live' else (lambda kv: -(sum(kv[1][3:]) - kv[1][0]))
  for size, v in sorted(by_size.items(), key=key)[:top]:
    b, n, sp, res = v[0], v[1], v[2], sum(v[3:])
    print(f'   {size:>8} B  {b / 1048576:7.2f} MiB  {n:7}  span {sp / 1048576:6.2f}  resident {res / 1048576:6.2f}')
  print('   by vtable class (slot bytes, objects):')
  for cls, (b, n) in sorted(by_class.items(), key=lambda kv: -kv[1][0])[:top]:
    print(f'   {b / 1024:8.1f} KiB {n:6}  {cls[:110]}')
  return by_size, by_class


def main():
  ap = argparse.ArgumentParser()
  ap.add_argument('dump')
  ap.add_argument('pids', nargs='+', type=int)
  ap.add_argument('--top', type=int, default=25)
  args = ap.parse_args()
  vft = vtables(args.dump)
  print(f'{len(vft)} vtables from PDB')
  for pid in args.pids:
    analyze(pid, vft, args.top)


if __name__ == '__main__':
  main()
