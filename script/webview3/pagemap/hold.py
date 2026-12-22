"""Launch the blank app and leave it running for debugger inspection.

  python hold.py RUNTIME_DIR [-- extra electron args]

Prints a JSON line {root, pids:{label:pid}} once the page settled. Kill the
tree with `taskkill /F /T /PID <Browser pid>` when done.
"""
import json
import os
import subprocess
import sys
import tempfile
import time

import run


def main():
  argv = sys.argv[1:]
  extra = argv[argv.index('--') + 1:] if '--' in argv else []
  runtime = os.path.abspath(argv[0])
  root = tempfile.mkdtemp(prefix='pagemap-hold-', dir=os.path.join(run.HERE, '..', '..', '..', 'dist', 'webview3'))
  exe = run.stage(runtime, os.path.join(run.HERE, 'blank'), root)
  ready = os.path.join(root, 'ready.json')
  env = dict(os.environ, WV3_PAGEMAP_READY=ready, WV3_PAGEMAP_SETTLE='5')
  env.update({k: v for k, v in os.environ.items() if k.startswith('WV3_')})
  env.pop('ELECTRON_RUN_AS_NODE', None)
  subprocess.Popen([exe, *extra], env=env, stdout=open(os.path.join(root, 'stdout.log'), 'w'),
                   stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
  end = time.time() + 90
  while not os.path.exists(ready):
    if time.time() > end:
      raise SystemExit('not ready')
    time.sleep(0.2)
  info = json.load(open(ready, encoding='utf-8'))
  pids = {(p.get('serviceName') or p['type']): p['pid'] for p in info['processes']}
  print(json.dumps({'root': os.path.abspath(root), 'pids': pids}))


if __name__ == '__main__':
  main()
