"""mkindex.py: one index of all names in the sources that matter, so that nobody has to scan the tree. 5 processes with low priority."""
import array,multiprocessing as mp,os,re,sqlite3,subprocess,sys,time
S='D:/Github/electron/dist/cr161/src'; H='D:/Github/electron/dist/webview3/cut2/index'; N=5
TOP=('content/','third_party/blink/','components/','services/','net/','base/','gpu/','media/','ui/','cc/','storage/','mojo/','ipc/','url/','crypto/','gin/','extensions/','printing/','pdf/','skia/','sandbox/','device/','build/','chrome/','google_apis/','sql/','tools/json','tools/metrics/histograms/enums','third_party/closure_compiler/externs','third_party/libaddressinput/chromium','ppapi/','google_update/','headless/')
EXT=('.cc','.h','.inc','.tq','.gn','.gni','.mojom','.idl','.json5','.json','.py','.tmpl','.c','.js','.ts','.def','.rc','.conf','.pb','.proto','.hpp','.cpp','.asm','.pidl','.grd','.grdp')
BAD=re.compile(r'(_unittest|_browsertest|_test|_tests|_perftest|_fuzzer|test_util|_uitest)\w*\.\w+$|/(tests?|testing|web_tests|unittests|fuzzers?|fuzz|wpt|android|ios|mac|chromeos|fuchsia|cast|resources/ash)/|^chrome/(android|updater|test|browser/(ash|ui|extensions|resources|safe_browsing|enterprise))')
def names():
  out=[]
  for r,pre in((S,''),(S+'/v8','v8/'),(S+'/third_party/electron_node','third_party/electron_node/'),(S+'/third_party/perfetto','third_party/perfetto/')):
    for f in subprocess.run(['git','ls-tree','-r','-z','--name-only','refs/webview3/before-cut2'],cwd=r,capture_output=True).stdout.decode('utf-8','replace').split('\0'):
      if not f.endswith(EXT): continue
      if pre=='' and not f.startswith(TOP): continue
      if pre=='v8/' and not f.startswith(('src/','include/','BUILD.gn','gni/','tools/gen','tools/v8heap','build_overrides','.gn')): continue
      if pre.endswith('node/') and not f.startswith(('src/','lib/','node.gyp','unofficial','BUILD','deps/uv/src','tools/js2c')): continue
      if pre.endswith('perfetto/') and not f.startswith(('src/','include/','BUILD','gn/')): continue
      if BAD.search(pre+f): continue
      out.append(pre+f)
  for d,_,fs in os.walk(S+'/electron'):
    q=d.replace('\\','/')[len(S)+1:]
    if any(x in q for x in('node_modules','/dist','/docs','/spec','/.git')): _[:]=[]; continue
    out+=[q+'/'+f for f in fs if f.endswith(EXT+('.patch',)) and '/patches' not in q]
  return out
def work(a):
  i,files=a
  try: import psutil; psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
  except Exception: pass
  T=re.compile(rb'[A-Za-z_][A-Za-z0-9_]{2,}'); m={}
  for k,f in enumerate(files):
    try: b=open(S+'/'+f,'rb').read()
    except OSError: continue
    if len(b)>3_000_000: continue
    for t in set(T.findall(b)): 
      v=m.get(t)
      if v is None: m[t]=v=array.array('I')
      v.append(k)
  p=f'{H}/{i}.new'; os.path.exists(p) and os.remove(p); c=sqlite3.connect(p); c.execute('pragma journal_mode=off'); c.execute('pragma synchronous=off'); c.execute('create table f(i integer primary key,p text)'); c.execute('create table t(k text primary key,v blob) without rowid')
  c.executemany('insert into f values(?,?)',enumerate(files)); c.executemany('insert into t values(?,?)',((t.decode('ascii'),m[t].tobytes()) for t in sorted(m))); c.commit(); c.close(); os.replace(p,f'{H}/{i}.db'); return len(files),len(m)
if __name__=='__main__':
  t=time.time(); n=names(); print(len(n),'files',round(time.time()-t),'s',flush=True)
  with mp.Pool(N) as p: print(p.map(work,[(i,n[i::N]) for i in range(N)]),round(time.time()-t),'s')
