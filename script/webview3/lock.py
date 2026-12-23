"""Run a command while holding a named machine-wide lock.

  python lock.py measure -- node script/webview3/masscode/editor-mem.mjs ...
  python lock.py build -- <siso command>
  python lock.py light -- <check that does not measure time>

`measure` serialises anything that launches apps or needs a quiet machine;
`build` serialises use of dist/cr161/src/out. Both take the shared `cpu` lock,
so a build never runs during a measurement. `light` takes only one of three locks of its own
and may run next to a build: for checks of correctness and captures of memory,
but not for anything that measures time. Waits as long as needed; the OS
releases the lock if the process dies.
"""
import msvcrt
import os
import subprocess
import sys
import time

DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '../../dist/webview3'))


def acquire(*names):
  """Waits until one of these locks is free."""
  files = [open(os.path.join(DIR, f'.lock-{name}'), 'a+') for name in names]
  waited = False
  while True:
    for f in files:
      try:
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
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
