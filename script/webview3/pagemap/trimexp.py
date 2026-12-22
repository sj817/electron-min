"""Working-set trimming experiment on a running app tree.

  python trimexp.py ROOT_PID [API_PORT]

Measures USS (private working set) of the tree, empties every process's
working set with EmptyWorkingSet, then measures again right away, after
idling, and after an API burst (which faults pages back in). Reports the
time the burst took before and after trimming.
"""
import ctypes
import json
import sys
import time
import urllib.request

import psutil

psapi = ctypes.WinDLL('psapi', use_last_error=True)
k32 = ctypes.WinDLL('kernel32', use_last_error=True)
PROCESS_SET_QUOTA = 0x0100
PROCESS_QUERY_INFORMATION = 0x0400


def tree(root):
  p = psutil.Process(root)
  return [p] + p.children(recursive=True)


def uss(procs):
  out = {}
  for p in procs:
    try:
      out[p.pid] = p.memory_full_info().uss / 1048576
    except psutil.Error:
      pass
  return out


def fmt(d):
  return f'{sum(d.values()):6.1f} MiB  [' + ' '.join(f'{v:.1f}' for v in d.values()) + ']'


def trim(procs):
  for p in procs:
    h = k32.OpenProcess(PROCESS_SET_QUOTA | PROCESS_QUERY_INFORMATION, False, p.pid)
    if h:
      psapi.EmptyWorkingSet(h)
      k32.CloseHandle(h)


def burst(port):
  if not port:
    return None
  t = time.perf_counter()
  for i in range(40):
    req = urllib.request.Request(f'http://127.0.0.1:{port}/snippets/', method='POST',
                                 data=json.dumps({'name': f'Trim{i}'}).encode(),
                                 headers={'Content-Type': 'application/json'})
    urllib.request.urlopen(req, timeout=5).read()
  for i in range(40):
    urllib.request.urlopen(f'http://127.0.0.1:{port}/snippets/?search=Trim{i}', timeout=5).read()
  return (time.perf_counter() - t) * 1000


def main():
  root = int(sys.argv[1])
  port = int(sys.argv[2]) if len(sys.argv) > 2 else 0
  procs = tree(root)
  print('before trim      ', fmt(uss(procs)))
  b0 = burst(port)
  print(f'burst (warm)      {b0:.0f} ms' if b0 else '')
  time.sleep(5)
  trim(procs)
  time.sleep(1)
  print('trim +1 s        ', fmt(uss(procs)))
  time.sleep(30)
  print('trim +31 s idle  ', fmt(uss(procs)))
  b1 = burst(port)
  print(f'burst (trimmed)   {b1:.0f} ms' if b1 else '')
  print('after burst      ', fmt(uss(procs)))
  time.sleep(30)
  print('+30 s idle       ', fmt(uss(procs)))


if __name__ == '__main__':
  main()
