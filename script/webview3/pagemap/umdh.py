"""Attribute NT-heap (HeapAlloc / malloc not served by PartitionAlloc) bytes to
call stacks with UMDH.

  python umdh.py RUNTIME_DIR [--process Browser] [--top N] [-- extra electron args]

Turns on the user-mode stack trace database for electron.exe with gflags
(+ust, machine-wide for that image name, removed again afterwards), launches
the blank app, snapshots the chosen process with umdh and summarizes the
live allocations by stack and by the first non-allocator frame.
Needs an elevated shell.
"""
import argparse
import collections
import json
import os
import re
import subprocess
import sys
import tempfile
import time

import run

DBG = r'C:\Program Files (x86)\Windows Kits\10\Debuggers\x64'
ROOT = os.path.abspath(os.path.join(run.HERE, '..', '..', '..'))
SYMBOLS = ';'.join([os.path.join(ROOT, r'dist\cr161\src\out\WebView3Release'),
                    'srv*' + os.path.join(ROOT, r'dist\symcache') + '*https://msdl.microsoft.com/download/symbols'])
ALLOCATOR = re.compile(r'^(ntdll!|KERNELBASE!|ucrtbase!|msvcrt!|electron!(malloc|calloc|realloc|operator new|_malloc|_calloc|'
                       r'base_|allocator_shim|_?o?_?malloc|_?o?_?calloc|_?o?_?realloc|_?recalloc|'
                       r'heap_|win_heap|partition_alloc))', re.I)


def gflags(flag):
  subprocess.run([os.path.join(DBG, 'gflags.exe'), '/i', 'electron.exe', flag], check=True,
                 capture_output=True)


def parse(path):
  """Yield (bytes, count, frames) per backtrace from a umdh single-log analysis."""
  text = open(path, encoding='utf-8', errors='replace').read()
  for m in re.finditer(r'^\s*([0-9A-F]+) bytes \+ ([0-9A-F]+) at [0-9A-F]+ by BackTrace\w+\s*\n((?:\s+\S.*\n)+)',
                       text, re.M):
    size = int(m.group(1), 16) + int(m.group(2), 16)
    frames = [f.strip() for f in m.group(3).splitlines() if f.strip()]
    yield size, frames


def main():
  argv = sys.argv[1:]
  extra = argv[argv.index('--') + 1:] if '--' in argv else []
  argv = argv[:argv.index('--')] if '--' in argv else argv
  ap = argparse.ArgumentParser()
  ap.add_argument('runtime')
  ap.add_argument('--process', default='Browser')
  ap.add_argument('--top', type=int, default=25)
  args = ap.parse_args(argv)

  root = tempfile.mkdtemp(prefix='pagemap-umdh-', dir=os.path.join(ROOT, 'dist', 'webview3'))
  exe = run.stage(os.path.abspath(args.runtime), os.path.join(run.HERE, 'blank'), root)
  ready = os.path.join(root, 'ready.json')
  env = dict(os.environ, WV3_PAGEMAP_READY=ready, WV3_PAGEMAP_SETTLE='5', _NT_SYMBOL_PATH=SYMBOLS)
  env.pop('ELECTRON_RUN_AS_NODE', None)
  gflags('+ust')
  subprocess.run([os.path.join(DBG, 'gflags.exe'), '/i', 'electron.exe', '/tracedb', '512'], check=True,
                 capture_output=True)
  proc = None
  try:
    proc = subprocess.Popen([exe, *extra], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    end = time.time() + 90
    while not os.path.exists(ready):
      if proc.poll() is not None or time.time() > end:
        raise SystemExit('app did not get ready')
      time.sleep(0.2)
    info = json.load(open(ready, encoding='utf-8'))
    pid = next(p['pid'] for p in info['processes']
               if (p.get('serviceName') or p['type']) == args.process or p['type'] == args.process)
    raw = os.path.join(root, 'heap.log')
    snap = subprocess.run([os.path.join(DBG, 'umdh.exe'), f'-p:{pid}', f'-f:{raw}'], env=env,
                          capture_output=True, text=True, errors='replace')
    if snap.returncode or not os.path.exists(raw):
      raise SystemExit(f'umdh snapshot failed ({snap.returncode}): '
                       + snap.stdout[-2000:] + snap.stderr[-2000:])
  finally:
    gflags('-ust')
    subprocess.run(['reg', 'delete', r'HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Image File Execution Options\electron.exe',
                    '/v', 'StackTraceDatabaseSizeInMb', '/f'], capture_output=True)
    if proc:
      run.kill_tree(proc)
  report = os.path.join(root, 'heap-analysis.txt')
  subprocess.run([os.path.join(DBG, 'umdh.exe'), '-v', raw, f'-f:{report}'], env=env, check=True,
                 capture_output=True)

  stacks, callers, modules = [], collections.Counter(), collections.Counter()
  total = 0
  for size, frames in parse(report):
    total += size
    caller = next((f for f in frames if not ALLOCATOR.match(f)), frames[-1] if frames else '?')
    caller = re.sub(r'\+0x[0-9a-f]+$', '', caller)
    callers[caller] += size
    modules[caller.split('!')[0]] += size
    stacks.append((size, frames))
  print(f'live NT-heap bytes in {args.process} (pid {pid}): {total / 1048576:.2f} MiB')
  print('\n== by module of first non-allocator frame')
  for mod, size in modules.most_common(15):
    print(f'   {size / 1048576:7.2f} MiB  {mod}')
  print('\n== by caller')
  for c, size in callers.most_common(args.top):
    print(f'   {size / 1048576:7.2f} MiB  {c}')
  stacks.sort(key=lambda s: -s[0])
  with open(os.path.join(root, 'top-stacks.txt'), 'w', encoding='utf-8') as f:
    for size, frames in stacks[:60]:
      f.write(f'{size} bytes\n' + ''.join(f'    {x}\n' for x in frames[:25]) + '\n')
  print(f'\nfull report: {report}\ntop stacks: {os.path.join(root, "top-stacks.txt")}')


if __name__ == '__main__':
  main()
