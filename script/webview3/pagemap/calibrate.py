"""Identify which reservation holds which allocator by allocating known kinds
of memory and watching which reservation grows.

  python calibrate.py RUNTIME_DIR
"""
import json
import os
import subprocess
import sys
import tempfile
import time

import pagemap
import run

STEPS = ['main-js', 'main-buffer', 'renderer-js', 'renderer-arraybuffer', 'renderer-dom']


def wait(path, proc, timeout=60):
  end = time.time() + timeout
  while not os.path.exists(path):
    if proc.poll() is not None or time.time() > end:
      raise SystemExit(f'gave up waiting for {path}')
    time.sleep(0.2)


def by_base(result):
  return {r['base']: r for r in result['reservations']}


def main():
  runtime = os.path.abspath(sys.argv[1])
  root = tempfile.mkdtemp(prefix='pagemap-cal-', dir=os.path.join(run.HERE, '..', '..', '..', 'dist', 'webview3'))
  exe = run.stage(runtime, os.path.join(run.HERE, 'blank'), root)
  ready = os.path.join(root, 'ready.json')
  env = dict(os.environ, WV3_PAGEMAP_READY=ready, WV3_PAGEMAP_SETTLE='3', WV3_PAGEMAP_CALIBRATE='1')
  env.pop('ELECTRON_RUN_AS_NODE', None)
  proc = subprocess.Popen([exe], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
  out = {}
  try:
    wait(ready, proc)
    info = json.load(open(ready, encoding='utf-8'))
    pids = {'main': next(p['pid'] for p in info['processes'] if p['type'] == 'Browser'),
            'renderer': info['renderer']}
    before = {k: by_base(pagemap.analyze(pid)) for k, pid in pids.items()}
    for n, step in enumerate(STEPS):
      with open(f'{ready}.go-{n}', 'w') as f:
        f.write(step)
      wait(f'{ready}.done-{n}', proc)
      side = step.split('-')[0]
      after = by_base(pagemap.analyze(pids[side]))
      grew = []
      for base, r in after.items():
        d = r['private'] - before[side].get(base, {'private': 0})['private']
        if d > 1 << 20:
          grew.append((d, r))
      grew.sort(key=lambda x: -x[0])
      print(f'\n== {step} ({side} pid {pids[side]})')
      for d, r in grew[:6]:
        print(f"   +{d / 1048576:7.2f} MiB  {r['base']:>16}  size {r['size'] >> 20:>8} MiB  {r['label']}")
      out[step] = [{'delta': d, **r} for d, r in grew]
      before[side] = after
  finally:
    run.kill_tree(proc)
  with open(os.path.join(root, 'calibration.json'), 'w', encoding='utf-8') as f:
    json.dump(out, f, indent=1)


if __name__ == '__main__':
  main()
