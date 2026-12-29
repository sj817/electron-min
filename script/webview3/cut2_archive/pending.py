"""pending.py: writes the patches that are merged but not exported yet into patches/<target>/ as git am files, in the order they were applied"""
import os,re
R='D:/Github/electron'; C=R+'/dist/webview3/cut'
order=['browser-layer/22','v8-image/07','malloc/08','malloc/09','malloc/10','malloc/11','malloc/12','malloc/13','malloc/14','malloc/17','browser-layer/25','browser-layer/26','v8-core/11']+[f'browser-layer/{n}' for n in(24,27,28,29,30,31,32,33,34)]
for x in order:
  a,n=x.split('/'); d=f'{C}/{a}/patches'; f=[q for q in os.listdir(d) if q.startswith(n+'-')]
  if not f: print('missing',x); continue
  f=f[0]; k=f.split('-')[1]; t=open(f'{d}/{f}',encoding='utf-8',newline='').read().replace('\r\n','\n')
  if k not in('v8','chromium','node','perfetto'): print('repo   ',f); continue
  i=t.index('diff --git'); head=re.sub(r'^(From|Date|Subject|index).*\n','',t[:i],flags=re.M).strip().rstrip('-').strip(); title=f[len(n)+2+len(k):-6].replace('-',' ')
  lines=[l for l in head.split('\n')]; s=lines[0].strip() if lines and lines[0].strip() and len(lines[0])<90 else title
  s=re.sub(r'^\[?PATCH\]?\s*','',s); s=s if re.match(r'^(feat|fix|perf|chore|build|refactor)',s) else 'perf: '+s[0].lower()+s[1:]
  body='\n'.join(lines[1:]).strip() if lines and lines[0].strip()==s or len(lines)>1 else ''
  name=re.sub(r'[^A-Za-z0-9-]+','_',s).strip('_')[:80]+'.patch'
  p=f'{R}/patches/{k}/{name}'; body=body or 'See dist/webview3/cut, merged for WebView3 v34.'
  open(p,'w',encoding='utf-8',newline='\n').write(f'From 0000000000000000000000000000000000000000 Mon Sep 17 00:00:00 2001\nFrom: Electron Scripts <scripts@electron>\nDate: Wed, 23 Dec 2026 00:00:00 +0000\nSubject: {s}\n\n{body}\n\n{t[i:]}')
  l=f'{R}/patches/{k}/.patches'; o=open(l,encoding='utf-8',newline='').read(); nl='\r\n' if '\r\n' in o else '\n'
  if name not in o.split(nl): open(l,'w',encoding='utf-8',newline='').write(o.rstrip()+nl+name+nl)
  print(k,name)
