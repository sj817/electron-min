"""Launch a runtime with an app, wait until it settles, classify every page of
every process, then shut it down.

  python run.py RUNTIME_DIR [--app DIR] [--show] [--settle S] [--out DIR] [--top N] [-- extra electron args]

RUNTIME_DIR holds electron.exe (e.g. dist/webview3/Release-x64-v4/runtime).
The runtime is hard-linked into a staging image with the app under
resources/app, so image pages are identical to the original files.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

import psutil

import pagemap

HERE = os.path.dirname(os.path.abspath(__file__))


def stage(runtime, app, root):
  image = os.path.join(root, 'image')
  for dirpath, _, files in os.walk(runtime):
    rel = os.path.relpath(dirpath, runtime)
    if rel.split(os.sep)[0] == 'resources' and os.path.isdir(os.path.join(runtime, 'resources', 'app')):
      continue
    os.makedirs(os.path.join(image, rel), exist_ok=True)
    for f in files:
      src, dst = os.path.join(dirpath, f), os.path.join(image, rel, f)
      try:
        os.link(src, dst)
      except OSError:
        shutil.copy2(src, dst)
  shutil.copytree(app, os.path.join(image, 'resources', 'app'))
  return os.path.join(image, 'electron.exe')


def kill_tree(proc):
  try:
    parent = psutil.Process(proc.pid)
    for p in parent.children(recursive=True) + [parent]:
      try:
        p.kill()
      except psutil.NoSuchProcess:
        pass
  except psutil.NoSuchProcess:
    pass
  proc.wait(timeout=30)


def summarize(results, labels, top):
  print('\n== summary (MiB)')
  print(f"   {'process':<22}{'private':>9}{'sole':>9}{'commit':>9}{'psutilUSS':>11}{'threads':>9}")
  agg = {}
  for r in results:
    t = r['total']
    print(f"   {labels[r['pid']]:<22}{pagemap.mib(t['private'])} {pagemap.mib(t['sole'])}"
          f" {pagemap.mib(t['commit'])} {pagemap.mib(t['psutil_uss'])}  {t['threads']:>7}")
    for g in r['groups']:
      owner = g['owner']
      if g['kind'] == 'stack':
        owner = 'thread stacks'
      a = agg.setdefault((g['kind'], owner), [0, 0, 0])
      a[0] += g['private']; a[1] += g['sole']; a[2] += g['commit']
  tot = {f: sum(r['total'][f] for r in results) for f in ('private', 'sole', 'commit', 'psutil_uss')}
  print(f"   {'TOTAL':<22}{pagemap.mib(tot['private'])} {pagemap.mib(tot['sole'])}"
        f" {pagemap.mib(tot['commit'])} {pagemap.mib(tot['psutil_uss'])}")
  print(f'\n== top owners across all processes (private / sole / commit MiB)')
  for (k, o), v in sorted(agg.items(), key=lambda kv: -(kv[1][0] + kv[1][1]))[:top]:
    print(f'   {pagemap.mib(v[0])} {pagemap.mib(v[1])} {pagemap.mib(v[2])}  {k}: {o}')


def main():
  argv = sys.argv[1:]
  extra = []
  if '--' in argv:
    extra = argv[argv.index('--') + 1:]
    argv = argv[:argv.index('--')]
  ap = argparse.ArgumentParser()
  ap.add_argument('runtime')
  ap.add_argument('--app', default=os.path.join(HERE, 'blank'))
  ap.add_argument('--show', action='store_true')
  ap.add_argument('--settle', type=float, default=5)
  ap.add_argument('--out')
  ap.add_argument('--top', type=int, default=30)
  ap.add_argument('--per-process', type=int, default=15)
  args = ap.parse_args(argv)

  root = args.out or tempfile.mkdtemp(prefix='pagemap-', dir=os.path.join(HERE, '..', '..', '..', 'dist', 'webview3'))
  os.makedirs(root, exist_ok=True)
  exe = stage(os.path.abspath(args.runtime), os.path.abspath(args.app), root)
  ready = os.path.join(root, 'ready.json')
  env = dict(os.environ, WV3_PAGEMAP_READY=ready, WV3_PAGEMAP_SHOW='1' if args.show else '0',
             WV3_PAGEMAP_SETTLE=str(args.settle))
  env.pop('ELECTRON_RUN_AS_NODE', None)
  proc = subprocess.Popen([exe, *extra], env=env, stdout=open(os.path.join(root, 'stdout.log'), 'w'),
                          stderr=subprocess.STDOUT)
  try:
    deadline = time.time() + 60 + args.settle
    while not os.path.exists(ready):
      if proc.poll() is not None:
        raise SystemExit(f'runtime exited with {proc.returncode}, see {root}/stdout.log')
      if time.time() > deadline:
        raise SystemExit('timed out waiting for ready.json')
      time.sleep(0.2)
    info = json.load(open(ready, encoding='utf-8'))
    labels = {p['pid']: (p.get('serviceName') or p['type']) for p in info['processes']}
    results = [pagemap.analyze(pid) for pid in labels]
  finally:
    kill_tree(proc)
  for r in results:
    pagemap.print_report(r, args.per_process, labels[r['pid']])
  summarize(results, labels, args.top)
  report = {'runtime': os.path.abspath(args.runtime), 'show': args.show, 'settle': args.settle,
            'extra': extra, 'info': info, 'labels': labels, 'results': results}
  with open(os.path.join(root, 'pagemap.json'), 'w', encoding='utf-8') as f:
    json.dump(report, f, indent=1)
  print(f'\nreport: {os.path.join(root, "pagemap.json")}')


if __name__ == '__main__':
  main()
