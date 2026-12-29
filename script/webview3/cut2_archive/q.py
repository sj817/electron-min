"""q.py NAME [DIR...] [-l] [-s] [-n MAX]: where is NAME used? Searches an index, not the tree. Prints path:line:text.
NAME   an identifier, or any piece of a line that contains one, such as "modules/ml/ml.h" or "kFoo = "
DIR    only below these directories (relative to src)     -l  only files     -n  at most so many lines (default 60)
-s     NAME is a part of identifiers: lists the identifiers that contain it, with the number of files
Several names at once: q.py -m A B C [-- DIR...]   prints for each name how many files are left, and which (use it after a cut)."""
import array,os,re,sqlite3,sys
S='D:/Github/electron/dist/cr161/src'; H='D:/Github/electron/dist/webview3/cut2/index'
a=sys.argv[1:]; many='-m' in a; only='-l' in a; sub='-s' in a; mx=60
if '-n' in a: i=a.index('-n'); mx=int(a[i+1]); del a[i:i+2]
a=[x for x in a if x not in('-m','-l','-s')]
if not a: sys.exit(__doc__)
if many: i=a.index('--') if '--' in a else len(a); N,D=a[:i],a[i+1:]
else: N,D=a[:1],[x for x in a[1:] if x!='--']
D=tuple(d.strip('/').replace('\\','/') for d in D); DB=[sqlite3.connect(f'file:{H}/{i}.db?mode=ro',uri=True) for i in range(5)]
ok=lambda p: not D or any(p==d or p.startswith(d+'/') for d in D)
def cand(n):
  T=re.findall(r'[A-Za-z_][A-Za-z0-9_]{2,}',n)
  if not T: sys.exit('needs an identifier of at least 3 letters')
  for c in DB:
    s=None
    for t in T:
      r=c.execute('select v from t where k=?',(t,)).fetchone(); x=array.array('I'); r and x.frombytes(r[0]); s=set(x) if s is None else s&set(x)
      if not s: break
    for i in sorted(s or ()):
      p=c.execute('select p from f where i=?',(i,)).fetchone()[0]
      if ok(p): yield p
def hits(n):
  w=re.compile((r'(?<![A-Za-z0-9_])' if re.match(r'\w',n) else '')+re.escape(n)+(r'(?![A-Za-z0-9_])' if re.search(r'\w$',n) else ''))
  for p in cand(n):
    try: L=open(S+'/'+p,encoding='utf-8',errors='replace').read().split('\n')
    except OSError: continue
    h=[(i+1,l) for i,l in enumerate(L) if w.search(l)]
    if h: yield p,h
if sub:
  z={}
  for c in DB:
    for k,v in c.execute("select k,length(v)/4 from t where k like ? escape '\\'",('%'+N[0].replace('_','\\_')+'%',)): z[k]=z.get(k,0)+v
  for k,v in sorted(z.items(),key=lambda x:-x[1])[:mx*3]: print(v,k)
elif many:
  for n in N: r=[p for p,h in hits(n)]; print(len(r),n,*r[:8])
else:
  k=0; fs=0
  for p,h in hits(N[0]):
    fs+=1
    if only: 
      if fs<=mx*3: print(len(h),p)
      continue
    for i,l in h:
      k+=1
      if k<=mx: print(f'{p}:{i}:{l.strip()[:170]}')
  print(f'-- {fs} files'+('' if only else f', {k} lines'+(' (more with -n)' if k>mx else '')))
