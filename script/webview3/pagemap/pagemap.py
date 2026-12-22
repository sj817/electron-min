"""Per-page memory classifier for Windows processes.

Walks every committed region of a process with VirtualQueryEx, asks the
kernel about every page with QueryWorkingSetEx, and attributes each page to
an owner:

  image    module!section       (PE section parsed from the file on disk)
  mapped   file path            (file-backed views)
  section  anonymous shared     (pagefile-backed sections: Mojo, discardable, ...)
  stack    thread name          (TEB DeallocationStack)
  heap     NT heap #n           (PEB ProcessHeaps)
  private  reservation          (other private allocations, grouped by reservation)

For every owner it reports
  private  resident pages that are not shareable   (sums to psutil USS)
  sole     resident shareable pages mapped only by this process (ShareCount==1)
  shared   resident shareable pages mapped by others too
  commit   committed bytes of private (MEM_PRIVATE) memory

Usage:  python pagemap.py PID [PID ...] [--json out.json] [--top N]
"""
import argparse
import bisect
import ctypes
import json
import os
import struct
import sys
from ctypes import wintypes as wt

import psutil

PAGE = 4096
MEM_COMMIT = 0x1000
MEM_IMAGE, MEM_MAPPED, MEM_PRIVATE = 0x1000000, 0x40000, 0x20000
PROCESS_QUERY_INFORMATION, PROCESS_VM_READ = 0x400, 0x10
THREAD_QUERY_LIMITED_INFORMATION = 0x800
TH32CS_SNAPTHREAD = 0x4

k32 = ctypes.WinDLL('kernel32', use_last_error=True)
ntdll = ctypes.WinDLL('ntdll')


class MBI(ctypes.Structure):
  _fields_ = [('BaseAddress', ctypes.c_uint64), ('AllocationBase', ctypes.c_uint64),
              ('AllocationProtect', wt.DWORD), ('PartitionId', wt.WORD),
              ('RegionSize', ctypes.c_uint64), ('State', wt.DWORD), ('Protect', wt.DWORD),
              ('Type', wt.DWORD)]


class WSEX(ctypes.Structure):
  _fields_ = [('VirtualAddress', ctypes.c_uint64), ('VirtualAttributes', ctypes.c_uint64)]


class THREADENTRY32(ctypes.Structure):
  _fields_ = [('dwSize', wt.DWORD), ('cntUsage', wt.DWORD), ('th32ThreadID', wt.DWORD),
              ('th32OwnerProcessID', wt.DWORD), ('tpBasePri', wt.LONG),
              ('tpDeltaPri', wt.LONG), ('dwFlags', wt.DWORD)]


class TBI(ctypes.Structure):
  _fields_ = [('ExitStatus', wt.LONG), ('TebBaseAddress', ctypes.c_uint64),
              ('UniqueProcess', ctypes.c_uint64), ('UniqueThread', ctypes.c_uint64),
              ('AffinityMask', ctypes.c_uint64), ('Priority', wt.LONG), ('BasePriority', wt.LONG)]


class PBI(ctypes.Structure):
  _fields_ = [('ExitStatus', ctypes.c_uint64), ('PebBaseAddress', ctypes.c_uint64),
              ('AffinityMask', ctypes.c_uint64), ('BasePriority', ctypes.c_uint64),
              ('UniqueProcessId', ctypes.c_uint64), ('InheritedFrom', ctypes.c_uint64)]


k32.OpenProcess.restype = wt.HANDLE
k32.OpenThread.restype = wt.HANDLE
k32.CreateToolhelp32Snapshot.restype = wt.HANDLE
k32.VirtualQueryEx.argtypes = [wt.HANDLE, ctypes.c_uint64, ctypes.POINTER(MBI), ctypes.c_size_t]
k32.VirtualQueryEx.restype = ctypes.c_size_t
k32.K32QueryWorkingSetEx.argtypes = [wt.HANDLE, ctypes.c_void_p, wt.DWORD]
k32.K32GetMappedFileNameW.argtypes = [wt.HANDLE, ctypes.c_uint64, wt.LPWSTR, wt.DWORD]
k32.ReadProcessMemory.argtypes = [wt.HANDLE, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_size_t,
                                  ctypes.POINTER(ctypes.c_size_t)]
k32.GetThreadDescription.argtypes = [wt.HANDLE, ctypes.POINTER(wt.LPWSTR)]
k32.LocalFree.argtypes = [ctypes.c_void_p]


def _devices():
  out = {}
  buf = ctypes.create_unicode_buffer(1024)
  for letter in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ':
    if k32.QueryDosDeviceW(letter + ':', buf, 1024):
      out[buf.value] = letter + ':'
  return out


DEVICES = _devices()


def dos_path(nt):
  for dev, drive in DEVICES.items():
    if nt.lower().startswith(dev.lower() + '\\'):
      return drive + nt[len(dev):]
  return nt


_sections = {}


def pe_sections(path):
  """[(rva_start, rva_end, name)] sorted, from the PE file on disk."""
  if path in _sections:
    return _sections[path]
  result = []
  try:
    with open(path, 'rb') as f:
      head = f.read(4096)
      off = struct.unpack_from('<I', head, 0x3C)[0]
      if head[off:off + 4] == b'PE\0\0':
        count, = struct.unpack_from('<H', head, off + 6)
        opt, = struct.unpack_from('<H', head, off + 20)
        table = off + 24 + opt
        f.seek(table)
        raw = f.read(40 * count)
        for i in range(count):
          name = raw[i * 40:i * 40 + 8].rstrip(b'\0').decode('ascii', 'replace')
          vsize, va = struct.unpack_from('<II', raw, i * 40 + 8)
          result.append((va, va + ((vsize + PAGE - 1) // PAGE) * PAGE, name))
  except OSError:
    pass
  result.sort()
  _sections[path] = result
  return result


def section_of(sections, starts, rva):
  i = bisect.bisect_right(starts, rva) - 1
  if i < 0:
    return 'headers'
  start, end, name = sections[i]
  return name if rva < end else 'gap'


def read(h, addr, size):
  buf = ctypes.create_string_buffer(size)
  n = ctypes.c_size_t()
  if not k32.ReadProcessMemory(h, addr, buf, size, ctypes.byref(n)) or n.value != size:
    return None
  return buf.raw


def thread_stacks(h, pid):
  """{DeallocationStack: thread label}"""
  stacks = {}
  snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0)
  te = THREADENTRY32()
  te.dwSize = ctypes.sizeof(te)
  ok = k32.Thread32First(snap, ctypes.byref(te))
  while ok:
    if te.th32OwnerProcessID == pid:
      th = k32.OpenThread(THREAD_QUERY_LIMITED_INFORMATION, False, te.th32ThreadID)
      if th:
        tbi = TBI()
        if ntdll.NtQueryInformationThread(th, 0, ctypes.byref(tbi), ctypes.sizeof(tbi), None) == 0:
          raw = read(h, tbi.TebBaseAddress + 0x1478, 8)
          name = wt.LPWSTR()
          label = ''
          if k32.GetThreadDescription(th, ctypes.byref(name)) >= 0 and name.value:
            label = name.value
            k32.LocalFree(name)
          if raw:
            stacks[struct.unpack('<Q', raw)[0]] = label or f'tid {te.th32ThreadID}'
          mbi = MBI()
          if k32.VirtualQueryEx(h, tbi.TebBaseAddress, ctypes.byref(mbi), ctypes.sizeof(mbi)):
            stacks.setdefault(('teb', mbi.AllocationBase), 0)
            stacks[('teb', mbi.AllocationBase)] += 1
        k32.CloseHandle(th)
    ok = k32.Thread32Next(snap, ctypes.byref(te))
  k32.CloseHandle(snap)
  return stacks


def process_heaps(h):
  pbi = PBI()
  if ntdll.NtQueryInformationProcess(h, 0, ctypes.byref(pbi), ctypes.sizeof(pbi), None):
    return {}
  raw = read(h, pbi.PebBaseAddress + 0xE8, 16)
  if not raw:
    return {}
  count, = struct.unpack_from('<I', raw, 0)
  array, = struct.unpack_from('<Q', raw, 8)
  ptrs = read(h, array, 8 * count) or b''
  return {p: f'NT heap #{i}' for i, p in enumerate(struct.unpack(f'<{len(ptrs) // 8}Q', ptrs))}


GIB = 1 << 30


def reservation_label(size, head):
  """Label a private reservation from its size and the first bytes of it."""
  # Identities confirmed by calibrate.py on 47.0.0-webview3.4.
  if size == 32 * GIB:
    return 'PA core pools'  # regular + BRP glued; Oilpan cage is resolved in analyze()
  if size == 4 * GIB:
    return 'V8 JS heap (pointer cage)'
  if size == 16 * GIB:
    return 'ArrayBuffer pool (V8 sandbox)'
  if size >= 2 * GIB:
    return f'pool {size // GIB} GiB ?'
  if head and len(head) >= 0x18:
    sig, = struct.unpack_from('<I', head, 0x10)
    if sig == 0xFFEEFFEE:
      return 'NT heap segment'  # refined to owning heap in analyze()
    if sig == 0xDDEEDDEE:
      return 'segment heap'
  return None


def regions(h):
  addr, mbi = 0, MBI()
  while k32.VirtualQueryEx(h, addr, ctypes.byref(mbi), ctypes.sizeof(mbi)):
    yield MBI.from_buffer_copy(mbi)
    nxt = mbi.BaseAddress + mbi.RegionSize
    if nxt <= addr:
      break
    addr = nxt


def page_bits(h, base, size):
  n = size // PAGE
  arr = (WSEX * n)()
  for i in range(n):
    arr[i].VirtualAddress = base + i * PAGE
  if not k32.K32QueryWorkingSetEx(h, arr, ctypes.sizeof(arr)):
    raise ctypes.WinError(ctypes.get_last_error())
  return [a.VirtualAttributes for a in arr]


def analyze(pid):
  h = k32.OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, False, pid)
  if not h:
    raise ctypes.WinError(ctypes.get_last_error())
  try:
    all_regions = list(regions(h))
    stacks = thread_stacks(h, pid)
    heaps = process_heaps(h)
    reserve = {}
    for r in all_regions:
      if r.State != 0x10000:  # not MEM_FREE
        reserve[r.AllocationBase] = reserve.get(r.AllocationBase, 0) + r.RegionSize

    # Two kinds of 32 GiB reservation: PartitionAlloc core pools and Oilpan
    # caged heaps. PA commits slot spans 16 KiB into each 2 MiB super page
    # (after the guard partition page) and may use the upper BRP half; Oilpan
    # commits whole 128 KiB pages only. Without BRP the upper half is unused,
    # so alignment is what tells them apart.
    oilpan = set()
    for base, size in reserve.items():
      if size == 32 * GIB:
        pa = any(r.AllocationBase == base and r.State == MEM_COMMIT and
                 (r.BaseAddress >= base + 16 * GIB or (r.BaseAddress - base) % 0x20000)
                 for r in all_regions)
        if not pa:
          oilpan.add(base)

    groups = {}
    detail = {}
    heads = {}
    names = {}
    name_buf = ctypes.create_unicode_buffer(1024)

    def owner_name(r):
      if r.AllocationBase not in names:
        n = k32.K32GetMappedFileNameW(h, r.BaseAddress, name_buf, 1024)
        names[r.AllocationBase] = dos_path(name_buf.value) if n else ''
      return names[r.AllocationBase]

    for r in all_regions:
      if r.State != MEM_COMMIT:
        continue
      if r.Type == MEM_IMAGE:
        path = owner_name(r)
        secs = pe_sections(path)
        starts = [s[0] for s in secs]
        module = os.path.basename(path) or '?'
        key_of = lambda addr: ('image', f'{module}!{section_of(secs, starts, addr - r.AllocationBase)}')
      elif r.Type == MEM_MAPPED:
        path = owner_name(r)
        size = reserve[r.AllocationBase]
        if path:
          key = ('mapped', path)
        elif size >= 1 << 40:
          key = ('section', f'CFG bitmap ({size >> 30} GiB view)')
        else:
          key = ('section', f'anonymous {size >> 10} KiB')
        key_of = lambda addr, key=key: key
      else:
        base = r.AllocationBase
        label = None
        if ('teb', base) in stacks:
          key = ('private', 'TEB block')
        elif base in stacks:
          key = ('stack', stacks[base])
        elif base in heaps:
          key = ('heap', heaps[base])
        else:
          size = reserve[base]
          if base not in heads:
            heads[base] = read(h, r.BaseAddress, 0x30) if r.BaseAddress == base else None
          label = 'Oilpan (Blink GC heap)' if base in oilpan else (
              reservation_label(size, heads[base]) or f'reservation {size >> 10} KiB')
          if label == 'NT heap segment':
            owner, = struct.unpack_from('<Q', heads[base], 0x28)
            label = (heaps.get(owner) or 'NT heap ?') + ' (extra segment)'
            key = ('heap', label)
          if label and not label.endswith('(extra segment)'):
            key = ('private', label)
        if label == 'PA core pools':
          half = base + 16 * GIB
          key_of = lambda addr, half=half: ('private', 'PA regular pool (malloc)' if addr < half else 'PA BRP pool (malloc)')
        else:
          key_of = lambda addr, key=key: key
        res = detail.setdefault(base, {'base': hex(base), 'size': reserve[base], 'label': key[1],
                                       'private': 0, 'commit': 0, 'protect': hex(r.AllocationProtect)})

      chunk = 1 << 28
      off = 0
      while off < r.RegionSize:
        size = min(chunk, r.RegionSize - off)
        base = r.BaseAddress + off
        bits = page_bits(h, base, size)
        for i, v in enumerate(bits):
          g = groups.setdefault(key_of(base + i * PAGE), [0, 0, 0, 0])
          if r.Type == MEM_PRIVATE:
            g[3] += PAGE
            res['commit'] += PAGE
          if not v & 1:
            continue
          if not v & (1 << 15):
            g[0] += PAGE
            if r.Type == MEM_PRIVATE:
              res['private'] += PAGE
          elif (v >> 1) & 7 == 1:
            g[1] += PAGE
          else:
            g[2] += PAGE
        off += size

    rows = [{'kind': k, 'owner': o, 'private': g[0], 'sole': g[1], 'shared': g[2], 'commit': g[3]}
            for (k, o), g in groups.items()]
    rows.sort(key=lambda x: -x['private'])
    total = {f: sum(x[f] for x in rows) for f in ('private', 'sole', 'shared', 'commit')}
    p = psutil.Process(pid)
    full = p.memory_full_info()
    total['psutil_uss'] = full.uss
    total['psutil_private'] = full.private
    total['threads'] = p.num_threads()
    reservations = sorted(detail.values(), key=lambda x: -x['private'])
    thread_names = sorted(v for k, v in stacks.items() if not isinstance(k, tuple))
    return {'pid': pid, 'name': p.name(), 'total': total, 'groups': rows, 'reservations': reservations,
            'thread_names': thread_names}
  finally:
    k32.CloseHandle(h)


def mib(b):
  return f'{b / 1048576:8.2f}'


def print_report(result, top, label=''):
  t = result['total']
  print(f"\n== pid {result['pid']} {label or result['name']}  threads {t['threads']}")
  print(f"   private {mib(t['private'])} MiB (psutil USS {mib(t['psutil_uss'])})"
        f"  sole-shareable {mib(t['sole'])}  shared {mib(t['shared'])}"
        f"  commit {mib(t['commit'])} (psutil private {mib(t['psutil_private'])})")
  kinds = {}
  for g in result['groups']:
    k = kinds.setdefault(g['kind'], [0, 0, 0])
    k[0] += g['private']; k[1] += g['sole']; k[2] += g['commit']
  print('   by kind:  ' + '  '.join(f'{k} {mib(v[0]).strip()}/{mib(v[1]).strip()}'
                                     for k, v in sorted(kinds.items(), key=lambda kv: -kv[1][0])))
  print(f"   {'private':>8} {'sole':>8} {'commit':>8}  owner")
  for g in sorted(result['groups'], key=lambda g: -(g['private'] + g['sole']))[:top]:
    print(f"   {mib(g['private'])} {mib(g['sole'])} {mib(g['commit'])}  {g['kind']}: {g['owner']}")


def main():
  ap = argparse.ArgumentParser()
  ap.add_argument('pids', nargs='+', type=int)
  ap.add_argument('--json')
  ap.add_argument('--top', type=int, default=25)
  args = ap.parse_args()
  results = [analyze(pid) for pid in args.pids]
  for r in results:
    print_report(r, args.top)
  if args.json:
    with open(args.json, 'w', encoding='utf-8') as f:
      json.dump(results, f, indent=1)


if __name__ == '__main__':
  main()
