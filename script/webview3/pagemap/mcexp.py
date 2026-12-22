"""massCode variants: run masscode-hold.mjs with extra electron args, classify
every page of every process, kill, repeat.

  python mcexp.py RUNTIME_DIR --runs N  'label=--flag --flag' ...

Prints mean private (USS) per process and total for each variant.
"""
import argparse
import json
import os
import subprocess
import sys

import pagemap

HERE = os.path.dirname(os.path.abspath(__file__))


def once(runtime, flags):
  out = subprocess.run(['node', os.path.join(HERE, 'masscode-hold.mjs'), runtime, '--', *flags],
                       capture_output=True, text=True, timeout=300)
  line = out.stdout.strip().splitlines()[-1] if out.stdout.strip() else ''
  if not line.startswith('{'):
    raise SystemExit(out.stdout[-800:] + out.stderr[-800:])
  info = json.loads(line)
  per = {}
  try:
    for label, pid in info['pids'].items():
      t = pagemap.analyze(pid)['total']
      label = 'network' if 'Network' in label else label
      per[label] = (t['private'], t['commit'], t['threads'])
  finally:
    browser = info['pids'].get('Browser')
    subprocess.run(['taskkill', '/F', '/T', '/PID', str(browser)], capture_output=True)
  return per, info['data']


def main():
  ap = argparse.ArgumentParser()
  ap.add_argument('runtime')
  ap.add_argument('variants', nargs='+')
  ap.add_argument('--runs', type=int, default=2)
  args = ap.parse_args()
  runtime = os.path.abspath(args.runtime)
  for v in args.variants:
    label, _, flags = v.partition('=')
    rows = [once(runtime, flags.split()) for _ in range(args.runs)]
    keys = sorted({k for per, _ in rows for k in per})
    mean = {k: [sum(per.get(k, (0, 0, 0))[i] for per, _ in rows) / len(rows) for i in range(3)] for k in keys}
    total = sum(m[0] for m in mean.values())
    commit = sum(m[1] for m in mean.values())
    search = sum(d['searchMs'] for _, d in rows) / len(rows)
    detail = '  '.join(f'{k} {m[0] / 1048576:.1f}/{m[2]:.0f}t' for k, m in sorted(mean.items(), key=lambda kv: -kv[1][0]))
    print(f'{label:<28} total {total / 1048576:7.2f}  commit {commit / 1048576:7.2f}  search {search:6.0f} ms   {detail}',
          flush=True)


if __name__ == '__main__':
  main()
