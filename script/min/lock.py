"""Run a command while holding a named machine-wide lock (Windows & POSIX).

  python lock.py measure -- node script/min/masscode/editor-mem.mjs ...
  python lock.py build -- <siso command>
  python lock.py light -- <check that does not measure time>
"""
import os
import subprocess
import sys
import time

if os.name == 'nt':
  import msvcrt
else:
  import fcntl

DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '../../dist/electron-min'))


def acquire(*names):
  """Waits until one of these locks is free."""
  os.makedirs(DIR, exist_ok=True)
  files = [open(os.path.join(DIR, f'.lock-{name}'), 'a+') for name in names]
  waited = False
  while True:
    for f in files:
      try:
        if os.name == 'nt':
          f.seek(0)
          msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
          fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return f
      except OSError:
        pass
    if not waited:
      print(f'waiting for the {names[0]} lock', file=sys.stderr, flush=True)
      waited = True
    time.sleep(2)


def main():
  name, sep, *command = sys.argv[1:]
  if name not in ('measure', 'build', 'light') or sep != '--' or not command:
    raise SystemExit(__doc__)
  held = [acquire('light', 'light-2', 'light-3')] if name == 'light' else [acquire(name), acquire('cpu')]
  try:
    return subprocess.call(command)
  finally:
    for f in reversed(held):
      f.close()


if __name__ == '__main__':
  sys.exit(main())
