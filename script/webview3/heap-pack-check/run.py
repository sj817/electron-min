"""run.py RUNTIME_DIR [flags...]: runs the check in main.cjs, prints its result. Set WV3_CPPHEAP=1, WV3_SANDBOX=1 or WV3_PACKING=0 as needed.
Start it through script/webview3/lock.py measure."""
import os, shutil, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '../../..'))
sys.path.insert(0, os.path.join(HERE, '../pagemap'))
import run as runmod
root = tempfile.mkdtemp(prefix='heap-pack-', dir=os.path.join(REPO, 'dist/webview3'))
app = os.path.join(root, 'app')
os.makedirs(app)
for f in ('package.json', 'main.cjs', 'page.html', 'checks.js', 'hot.js', 'worker.js'):
  shutil.copy2(os.path.join(HERE, f), app)
exe = runmod.stage(os.path.abspath(sys.argv[1]), app, root)
out = os.path.join(root, 'out.txt')
env = dict(os.environ, WV3_OUT=out)
env.pop('ELECTRON_RUN_AS_NODE', None)
# The preset turns packing on before main.cjs could turn it off.
control = ['--js-flags=--no-idle-heap-packing'] if env.get('WV3_PACKING') == '0' else []
p = subprocess.Popen([exe, *([] if os.environ.get('WV3_SANDBOX') == '1' else ['--no-sandbox']), '--user-data-dir=' + os.path.join(root, 'profile'), *control, *sys.argv[2:]], env=env,
                     stdout=open(os.path.join(root, 'stdout.txt'), 'w'), stderr=subprocess.STDOUT)
try:
  code = p.wait(timeout=1500)
except subprocess.TimeoutExpired:
  code = 'timeout'
  runmod.kill_tree(p)
text = open(out, encoding='utf8').read() if os.path.exists(out) else 'no output'
print(text)
# app.quit() ends with 0 whatever process.exitCode is.
if code == 0 and 'ALL PASSED' not in text: code = 1
print('exit code', code)
if code == 0:
  shutil.rmtree(root, ignore_errors=True)
else:
  print('kept', root)
sys.exit(0 if code == 0 else 1)
