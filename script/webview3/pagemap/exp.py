"""Compare launch-flag variants on a blank window, no rebuild needed.

  python exp.py RUNTIME_DIR [--runs N] [--show]

Each variant runs run.py N times; prints mean private (USS) per process and
in total, plus commit and thread counts.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))

VARIANTS = {
  'baseline': [],
  'disable-gpu': ['--disable-gpu'],
  'in-process-gpu': ['--in-process-gpu'],
  'disable+in-process-gpu': ['--disable-gpu', '--in-process-gpu'],
  'network-in-process': ['--enable-features=NetworkServiceInProcess2'],
  'gpu+network in-process': ['--disable-gpu', '--in-process-gpu', '--enable-features=NetworkServiceInProcess2'],
  'single-process': ['--single-process'],
}


def once(runtime, flags, show):
  out = tempfile.mkdtemp(prefix='pagemap-exp-', dir=os.path.join(HERE, '..', '..', '..', 'dist', 'webview3'))
  cmd = [sys.executable, os.path.join(HERE, 'run.py'), runtime, '--out', out, '--per-process', '0', '--top', '0']
  if show:
    cmd.append('--show')
  res = subprocess.run(cmd + ['--', *flags], capture_output=True, text=True)
  path = os.path.join(out, 'pagemap.json')
  if not os.path.exists(path):
    return None, res.stdout[-400:] + res.stderr[-400:]
  return json.load(open(path, encoding='utf-8')), None


def main():
  ap = argparse.ArgumentParser()
  ap.add_argument('runtime')
  ap.add_argument('--runs', type=int, default=2)
  ap.add_argument('--show', action='store_true')
  ap.add_argument('--only', nargs='*')
  args = ap.parse_args()
  rows = {}
  for name, flags in VARIANTS.items():
    if args.only and name not in args.only:
      continue
    samples = []
    for _ in range(args.runs):
      rep, err = once(os.path.abspath(args.runtime), flags, args.show)
      if not rep:
        print(f'{name}: FAILED {err}')
        break
      per = {}
      for r in rep['results']:
        label = rep['labels'][str(r['pid'])]
        label = 'network' if 'Network' in label else label
        p = per.setdefault(label, [0, 0, 0])
        p[0] += r['total']['private']; p[1] += r['total']['commit']; p[2] += r['total']['threads']
      samples.append(per)
    if len(samples) == args.runs:
      keys = sorted({k for s in samples for k in s})
      rows[name] = {k: [sum(s.get(k, [0, 0, 0])[i] for s in samples) / args.runs for i in range(3)] for k in keys}
  print(f"\n{'variant':<26}{'total':>8}{'commit':>8}{'thr':>5}   per process (MiB)")
  for name, per in rows.items():
    tot = [sum(v[i] for v in per.values()) for i in range(3)]
    detail = '  '.join(f'{k} {v[0] / 1048576:.2f}' for k, v in sorted(per.items(), key=lambda kv: -kv[1][0]))
    print(f'{name:<26}{tot[0] / 1048576:8.2f}{tot[1] / 1048576:8.2f}{tot[2]:5.0f}   {detail}')


if __name__ == '__main__':
  main()
