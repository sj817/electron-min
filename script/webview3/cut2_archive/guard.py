"""guard.py: keeps the computer usable while agents work. Everything they start in this repo (grep, find, git, python, sed ...) gets 8 of 32 cores and the lowest priority;
recursive searches end after 90 s, compilers at once. Ends when cut2/STOP exists or after 6 hours. Does not touch anything outside the repo."""
import os,psutil,time
H='D:/Github/electron/dist/webview3/cut2'; seen=set(); t0=time.time(); log=open(H+'/guard.log','a',encoding='utf-8')
SMALL={'grep.exe','find.exe','rg.exe','git.exe','python.exe','python3.13.exe','sed.exe','awk.exe','gawk.exe','perl.exe','xargs.exe','sort.exe','wc.exe','cat.exe','node.exe'}; BAN={'siso.exe','ninja.exe','clang-cl.exe','lld-link.exe','gn.exe','mksnapshot.exe'}
psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
while not os.path.exists(H+'/STOP') and time.time()-t0<6*3600:
  now=time.time()
  for p in psutil.process_iter(['pid','name','create_time']):
    n=(p.info['name'] or '').lower(); k=(p.info['pid'],p.info['create_time'])
    if n not in SMALL and n not in BAN: continue
    try:
      if k not in seen:
        w=(p.cwd() or '').replace('\\','/').lower(); c=' '.join(p.cmdline()).replace('\\','/').lower()
        if 'github/electron' not in w and 'github/electron' not in c: seen.add(k); continue
        if n in BAN: p.kill(); print(time.strftime('%H:%M:%S'),'ended',n,c[-150:],file=log,flush=True); continue
        p.cpu_affinity(list(range(8))); p.nice(psutil.IDLE_PRIORITY_CLASS)
        try: p.ionice(psutil.IOPRIO_VERYLOW)
        except Exception: pass
        if n not in('grep.exe','find.exe','rg.exe'): seen.add(k)
      if n in('grep.exe','find.exe','rg.exe') and now-p.info['create_time']>90:
        c=' '.join(p.cmdline()); print(time.strftime('%H:%M:%S'),'ended after 90 s',n,c[-150:],file=log,flush=True); p.kill()
    except (psutil.Error,OSError): pass
  time.sleep(0.7)
