"""snap2.py NAME: keeps the present sources in refs/webview3/NAME and tag webview3-NAME of src, v8, node and perfetto. Copies the changed files first, because git crashes when a file changes while it reads it."""
import os,shutil,subprocess as sp,sys,tempfile,time
S='D:/Github/electron/dist/cr161/src'; B='refs/webview3/before-cut2'; N=sys.argv[1]
DIRS={'':'content third_party/blink third_party/libxslt third_party/skia third_party/angle components services net base cc media ui gpu extensions mojo storage build skia chrome device url printing ipc sandbox gin crypto pdf sql tools/json_schema_compiler tools/json_comment_eater'.split(),'v8':['src','include','BUILD.gn','gni','tools'],'third_party/electron_node':['src','lib','deps/uv','node.gyp','unofficial.gni'],'third_party/perfetto':['src','include','gn','BUILD.gn']}
OK=('.cc','.h','.inc','.js','.ts','.tq','.gn','.gni','.mojom','.idl','.json5','.json','.py','.css','.html','.tmpl','.c','.def','.rs','.toml')
for r,dirs in DIRS.items():
  R=S+('/'+r if r else ''); t0=time.time()
  g=lambda *a,**k: sp.run(['git','-c','core.safecrlf=false','--no-optional-locks',*a],cwd=R,capture_output=True,text=True,encoding='utf-8',errors='replace',**k)
  dirs=[d for d in dirs if os.path.exists(R+'/'+d)]
  ch=[f for f in g('diff','--name-only','-z',B,'--',*dirs).stdout.split('\0') if f]; new=[f for f in g('ls-files','-o','--exclude-standard','-z','--',*dirs).stdout.split('\0') if f.endswith(OK) and not f.endswith('~')]
  T=tempfile.mkdtemp(prefix='snap-'); env=dict(os.environ,GIT_INDEX_FILE=T+'.idx',GIT_DIR=g('rev-parse','--absolute-git-dir').stdout.strip(),GIT_WORK_TREE=T)
  gone=[]; have=[]
  for f in dict.fromkeys(ch+new):
    for i in range(5):
      try: os.makedirs(os.path.dirname(T+'/'+f),exist_ok=True); shutil.copyfile(R+'/'+f,T+'/'+f); have.append(f); break
      except FileNotFoundError: gone.append(f); break
      except OSError: time.sleep(.3)
    else: print('could not read',f)
  h=lambda *a,inp=None: sp.run(['git','-c','core.safecrlf=false',*a],cwd=T,env=env,capture_output=True,input=inp)
  h('read-tree',B); a=h('add','-f','--pathspec-from-file=-','--pathspec-file-nul',inp='\0'.join(have).encode()) if have else None; b=h('update-index','--force-remove','-z','--stdin',inp='\0'.join(gone).encode()) if gone else None
  for x in (a,b):
    if x and x.returncode: sys.exit(f'{r}: {x.stderr.decode()[:400]}')
  c=h('commit-tree',h('write-tree').stdout.decode().strip(),'-p',B,'-m','webview3 '+N).stdout.decode().strip(); h('update-ref','refs/webview3/'+N,c); h('tag','-f','-a','-m',N+', not built','webview3-'+N,c)
  print(r or 'src',c[:10],h('diff','--shortstat',B,c).stdout.decode().strip(),f'{time.time()-t0:.0f} s',flush=True); shutil.rmtree(T,ignore_errors=True); os.path.exists(T+'.idx') and os.remove(T+'.idx')
