"""Page map of massCode (editor open, settled) on several runtimes, side by side.

  python mapdiff.py SETTLE_S label=RUNTIME[|APP_IMAGE] ... -- FLAGS...
"""
import json, os, subprocess, sys, time
import psutil
import pagemap as pm
here = os.path.dirname(os.path.abspath(__file__))
sep = sys.argv.index('--')
settle, *variants = sys.argv[1:sep]
tables = {}
for v in variants:
  label, _, rest = v.partition('=')
  run = subprocess.run(['node', os.path.join(here, 'masscode-hold.mjs'), *rest.split('|'), '--', *sys.argv[sep + 1:]],
                       capture_output=True, text=True, check=True)
  root = psutil.Process(json.loads(run.stdout.strip().split('\n')[-1])['pids']['Browser'])
  procs = [root] + root.children(recursive=True)
  time.sleep(float(settle))
  for p in procs:
    kind = next((c[7:] for c in p.cmdline() if c.startswith('--type=')), 'browser')
    r = pm.analyze(p.pid)
    for g in r['groups']:
      owner = g['owner'] if g['kind'] != 'image' else 'image ' + g['owner'].split('!')[1]
      if g['kind'] == 'stack': owner = 'thread stacks'
      row = tables.setdefault(kind, {}).setdefault(owner, {})
      row[label] = row.get(label, 0) + g['private']
  subprocess.run(['taskkill', '/F', '/T', '/PID', str(root.pid)], capture_output=True)
  time.sleep(1.5)
labels = [v.partition('=')[0] for v in variants]
for kind, rows in tables.items():
  print(f'\n{kind:44}', *(f'{x:>10}' for x in labels))
  for owner, row in sorted(rows.items(), key=lambda kv: -max(kv[1].values())):
    if max(row.values()) >= 300 * 1024:
      print(f'{owner[:44]:44}', *(f'{row.get(x, 0) / 2**20:10.1f}' for x in labels))
  print(f'{"TOTAL":44}', *(f'{sum(r.get(x, 0) for r in rows.values()) / 2**20:10.1f}' for x in labels))
