"""Build a link order file that packs globals written at run time together.

  python dataorder.py PDB_DUMP_DIR OUT_FILE PID [PID ...]

For every process: read the private (dirty) pages of the exe's .data, diff
them qword by qword against the file image (.bss against zero), and map each
changed qword to the PDB public symbol that contains it (section 3 = .data).
Writes the union of symbol names, most-written first, one per line, for
lld-link /order:@file. Only external symbols can be ordered; writes to static
globals are reported as unattributed.
"""
import bisect
import collections
import ctypes
import os
import re
import struct
import sys

import datamap
import pagemap


def data_publics(dump):
  text = open(os.path.join(dump, 'publics.txt'), encoding='utf-8', errors='replace').read()
  out = [(int(m.group(2)), m.group(1)) for m in
         re.finditer(r'S_PUB32 \[size = \d+\] `([^`]*)`\s+flags = [^,]*, addr = 0003:(\d+)', text)]
  out.sort()
  return out


def file_data(path):
  f = open(path, 'rb').read()
  off = struct.unpack_from('<I', f, 0x3C)[0]
  n = struct.unpack_from('<H', f, off + 6)[0]
  opt = struct.unpack_from('<H', f, off + 20)[0]
  t = off + 24 + opt
  for i in range(n):
    if f[t + i * 40:t + i * 40 + 8].rstrip(b'\0') == b'.data':
      vs, va, rs, rp = struct.unpack_from('<IIII', f, t + i * 40 + 8)
      return va, f[rp:rp + rs] + b'\0' * max(0, vs - rs)
  raise SystemExit('.data not found')


def main():
  dump, out_file, *pids = sys.argv[1:]
  pubs = data_publics(dump)
  starts = [p[0] for p in pubs]
  hits = collections.Counter()
  for pid in map(int, pids):
    h = pagemap.k32.OpenProcess(pagemap.PROCESS_QUERY_INFORMATION | pagemap.PROCESS_VM_READ, False, pid)
    buf = ctypes.create_unicode_buffer(1024)
    base = path = None
    for r in pagemap.regions(h):
      if r.Type == pagemap.MEM_IMAGE and r.BaseAddress == r.AllocationBase and \
          pagemap.k32.K32GetMappedFileNameW(h, r.BaseAddress, buf, 1024) and buf.value.lower().endswith('.exe'):
        base, path = r.BaseAddress, pagemap.dos_path(buf.value)
        break
    va, image = file_data(path)
    pages, _ = datamap.dirty_pages(pid)
    changed = unattributed = 0
    for page in pages:
      live = pagemap.read(h, base + va + page, 4096) or b''
      for k in range(0, len(live), 8):
        if live[k:k + 8] != image[page + k:page + k + 8]:
          changed += 1
          j = bisect.bisect_right(starts, page + k) - 1
          if j >= 0:
            hits[pubs[j][1]] += 1
          else:
            unattributed += 1
    print(f'pid {pid}: {len(pages)} dirty pages, {changed} changed qwords')
  names = [n for n, _ in hits.most_common()]
  with open(out_file, 'w', encoding='utf-8', newline='\n') as f:
    f.write('\n'.join(names) + '\n')
  print(f'{len(names)} symbols -> {out_file}')


if __name__ == '__main__':
  main()
