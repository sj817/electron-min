"""Which globals dirty electron.exe's .data pages (copy-on-write -> private).

  python datamap.py PDB_DUMP_DIR PID [PID ...] [--top N]

PDB_DUMP_DIR holds llvm-pdbutil dumps of electron.exe.pdb:
  contribs.txt (dump --section-contribs), modules.txt (dump --modules),
  publics.txt (dump --publics)
Each dirty (resident, non-shared) page of .data is split between the section
contributions (object files) overlapping it, proportional to overlap.
"""
import argparse
import bisect
import collections
import ctypes
import os
import re

import pagemap

DATA_SECTION = 3  # .text=1 .rdata=2 .data=3 in electron.exe


def load(dump):
  mods = {}
  for m in re.finditer(r'Mod (\d+) \| `([^`]*)`', open(os.path.join(dump, 'modules.txt'), encoding='utf-8',
                                                     errors='replace').read()):
    mods[int(m.group(1))] = m.group(2)
  contribs = []
  for m in re.finditer(r'SC\[\.data\]\s+\| mod = (\d+), (\d{4}):(\d+), size = (\d+)',
                       open(os.path.join(dump, 'contribs.txt'), encoding='utf-8', errors='replace').read()):
    if int(m.group(2)) == DATA_SECTION:
      contribs.append((int(m.group(3)), int(m.group(4)), mods.get(int(m.group(1)), '?')))
  contribs.sort()
  pubs = []
  text = open(os.path.join(dump, 'publics.txt'), encoding='utf-8', errors='replace').read()
  for m in re.finditer(r'S_PUB32 \[size = \d+\] `([^`]*)`\s+flags = [^,]*, addr = (\d{4}):(\d+)', text):
    if int(m.group(2)) == DATA_SECTION:
      pubs.append((int(m.group(3)), m.group(1)))
  pubs.sort()
  return contribs, pubs


def component(obj):
  p = obj.replace('\\', '/').split('/obj/')[-1]
  parts = p.split('/')
  if parts[0] == 'third_party' and len(parts) > 2:
    return '/'.join(parts[:2]) if parts[1] not in ('blink',) else '/'.join(parts[:4])
  if parts[0] in ('electron', 'v8', 'base', 'content', 'net', 'services', 'components', 'ui', 'media', 'gpu',
                  'skia', 'cc', 'mojo', 'url', 'ipc', 'sandbox', 'device', 'storage', 'gin', 'crypto'):
    return '/'.join(parts[:2]) if len(parts) > 2 else parts[0]
  return parts[0] if len(parts) > 1 else p


def dirty_pages(pid):
  h = pagemap.k32.OpenProcess(pagemap.PROCESS_QUERY_INFORMATION | pagemap.PROCESS_VM_READ, False, pid)
  buf = ctypes.create_unicode_buffer(1024)
  base = None
  for r in pagemap.regions(h):
    if r.Type == pagemap.MEM_IMAGE and r.BaseAddress == r.AllocationBase:
      if pagemap.k32.K32GetMappedFileNameW(h, r.BaseAddress, buf, 1024) and buf.value.lower().endswith('\\electron.exe'):
        base = r.BaseAddress
        break
  secs = {name: (lo, hi) for lo, hi, name in pagemap.pe_sections(pagemap.dos_path(buf.value))}
  lo, hi = secs['.data']
  bits = pagemap.page_bits(h, base + lo, hi - lo)
  pagemap.k32.CloseHandle(h)
  return [i * pagemap.PAGE for i, v in enumerate(bits) if v & 1 and not v & (1 << 15)], hi - lo


def main():
  ap = argparse.ArgumentParser()
  ap.add_argument('dump')
  ap.add_argument('pids', nargs='+', type=int)
  ap.add_argument('--top', type=int, default=25)
  args = ap.parse_args()
  contribs, pubs = load(args.dump)
  starts = [c[0] for c in contribs]
  pub_starts = [p[0] for p in pubs]
  for pid in args.pids:
    pages, size = dirty_pages(pid)
    by_comp, by_obj, pub_hits = collections.Counter(), collections.Counter(), collections.Counter()
    for off in pages:
      i = max(bisect.bisect_right(starts, off) - 1, 0)
      overlaps = []
      while i < len(contribs) and contribs[i][0] < off + pagemap.PAGE:
        s, n, obj = contribs[i]
        ov = min(s + n, off + pagemap.PAGE) - max(s, off)
        if ov > 0:
          overlaps.append((ov, obj))
        i += 1
      total = sum(o for o, _ in overlaps) or 1
      for ov, obj in overlaps:
        share = pagemap.PAGE * ov / total
        by_comp[component(obj)] += share
        by_obj[obj.replace('\\', '/').split('/obj/')[-1]] += share
      j = bisect.bisect_left(pub_starts, off)
      while j < len(pubs) and pubs[j][0] < off + pagemap.PAGE:
        pub_hits[pubs[j][1]] += 1
        j += 1
    print(f'\n== pid {pid}: {len(pages)} dirty pages = {len(pages) * 4} KiB of .data ({size // 1024} KiB)')
    print('   by component:')
    for c, b in by_comp.most_common(args.top):
      print(f'   {b / 1024:8.1f} KiB  {c}')
    print('   by object file:')
    for c, b in by_obj.most_common(args.top):
      print(f'   {b / 1024:8.1f} KiB  {c}')


if __name__ == '__main__':
  main()
