"""How much of massCode's settled memory does one full GC give back?

  python gc-exp.py RUNTIME [APP_IMAGE] -- FLAGS...
"""
import json, os, subprocess, sys, time
import psutil
here = os.path.dirname(os.path.abspath(__file__))
sep = sys.argv.index('--')
runtime, *image = sys.argv[1:sep]
out = os.path.abspath(os.path.join(here, '../../../dist/webview3/gc-exp.json'))
if os.path.exists(out): os.remove(out)
env = dict(os.environ, WV3_HOLD_GC='90000', WV3_HOLD_GC_OUT=out)
r = subprocess.run(['node', os.path.join(here, '../pagemap/masscode-hold.mjs'), runtime, *image, '--', *sys.argv[sep + 1:]],
                   env=env, capture_output=True, text=True, check=True)
start = time.time()
root = psutil.Process(json.loads(r.stdout.strip().split('\n')[-1])['pids']['Browser'])
procs = [root] + root.children(recursive=True)
def snap(label):
  m = [p.memory_full_info() for p in procs]
  print(f'{label:22}', f'{sum(x.uss for x in m)/2**20:6.1f}/{sum(x.private for x in m)/2**20:.0f}',
        ' '.join(f'{x.uss/2**20:.1f}/{x.private/2**20:.0f}' for x in m), flush=True)
def at(t): time.sleep(max(0, start + t - time.time()))
at(20); snap('20 s')
at(80); snap('80 s')
while not os.path.exists(out): time.sleep(0.5)
time.sleep(3); snap('3 s after full GC')
time.sleep(20); snap('23 s after')
time.sleep(60); snap('83 s after')
print(open(out).read())
subprocess.run(['taskkill', '/F', '/T', '/PID', str(root.pid)], capture_output=True)
