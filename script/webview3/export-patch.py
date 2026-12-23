"""Export uncommitted changes of dist/cr161/src as new patches on top of patches/.

  python export-patch.py TARGET SPEC.json

TARGET is chromium, node, v8 or perfetto. SPEC.json lists the new patches in order:

  [{"file": "perf_x.patch", "subject": "perf: x", "body": "why",
    "hunks": {"src/a.cc": [""], "BUILD.gn": ["idle-heap-reducer"]}}]

`hunks` selects, per file, the hunks whose added or removed lines contain one of
the strings ("" selects all that are left). The base of the comparison is HEAD
plus every patch listed in .patches that touches those files and is not one of the
commits at HEAD. Fails if a change to one of the files is left over, or if the patches do not reproduce the
tree. Line endings are normalised to LF.
"""
import json
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '../..'))
SRC = os.path.join(ROOT, 'dist/cr161/src')
REPOS = {'chromium': SRC, 'v8': SRC + '/v8', 'node': SRC + '/third_party/electron_node',
         'perfetto': SRC + '/third_party/perfetto'}


def git(cwd, *args, stdin=None, check=True):
  run = subprocess.run(['git', '-c', 'core.autocrlf=false', '-c', 'core.safecrlf=false', *args],
                       cwd=cwd, input=stdin, capture_output=True, check=False)
  if check and run.returncode:
    raise SystemExit(f'git {" ".join(args)[:200]}: {run.stderr.decode()[:2000]}')
  return run


def lf(data):
  return data.replace(b'\r\n', b'\n')


def write(path, data):
  os.makedirs(os.path.dirname(path), exist_ok=True)
  with open(path, 'wb') as f:
    f.write(data)


def read(path):
  with open(path, 'rb') as f:
    return f.read()


def split(diff):
  """Yields (path, header, hunks) for each file of a diff."""
  for part in re.split(rb'(?m)^(?=diff --git )', diff)[1:]:
    pieces = re.split(rb'(?m)^(?=@@ )', part)
    path = re.match(rb'diff --git a/(.*) b/', part).group(1).decode()
    yield path, pieces[0], pieces[1:]


def subject(text):
  """The subject line, unfolded and without a [PATCH] tag."""
  found = re.search(rb'(?m)^Subject: (.*(?:\n[ \t].*)*)', text)
  return re.sub(r'\s+', ' ', re.sub(r'^\[PATCH[^]]*\] ?', '', found.group(1).decode())).strip()


def main():
  target, spec_path = sys.argv[1:]
  repo = REPOS[target]
  patch_dir = os.path.join(ROOT, 'patches', target)
  spec = json.loads(read(spec_path))
  files = sorted({f for p in spec for f in p['hunks']})
  listed = read(patch_dir + '/.patches').decode().split()
  new = [p['file'] for p in spec]
  commits = set(git(repo, 'log', '-600', '--format=%s').stdout.decode().splitlines())
  with tempfile.TemporaryDirectory() as tmp:
    git(tmp, 'init', '-q')
    for f in files:
      shown = git(repo, 'show', 'HEAD:' + f, check=False)
      if shown.returncode == 0:
        write(f'{tmp}/{f}', lf(shown.stdout))
    for name in listed:
      if name in new:
        continue
      text = lf(read(f'{patch_dir}/{name}'))
      if subject(text) in commits:
        continue
      parts = [h + b''.join(k) for path, h, k in split(text) if path in files]
      if parts:
        git(tmp, 'apply', '--whitespace=nowarn', '-', stdin=b''.join(parts))
    commit = ('-c', 'user.name=x', '-c', 'user.email=x@x', 'commit', '-q', '--allow-empty', '-m', 'x')
    git(tmp, 'add', '-A')
    git(tmp, *commit)
    for f in files:
      write(f'{tmp}/{f}', lf(read(f'{repo}/{f}')))
    git(tmp, 'add', '-A')
    final = git(tmp, 'write-tree').stdout.strip()
    git(tmp, 'reset', '-q', '--hard')

    for p in spec:
      diff = git(tmp, 'diff', '--full-index', '-U3', 'HEAD', final.decode()).stdout
      chosen = b''
      for path, header, hunks in split(diff):
        wanted = p['hunks'].get(path)
        if wanted is None:
          continue
        changed = [b'\n'.join(l for l in h.split(b'\n')[1:] if l[:1] in b'+-') for h in hunks]
        keep = [h for h, c in zip(hunks, changed) if any(w.encode() in c for w in wanted)]
        if keep:
          chosen += header + b''.join(keep)
      if not chosen:
        raise SystemExit(f'{p["file"]}: nothing selected')
      git(tmp, 'apply', '--whitespace=nowarn', '--recount', '--index', '-', stdin=chosen)
      # As it applies: with the line numbers and context of this point.
      out = git(tmp, 'diff', '--full-index', '-U3', '--cached', 'HEAD').stdout
      git(tmp, *commit)
      head = ('From 0000000000000000000000000000000000000000 Mon Sep 17 00:00:00 2001\n'
              'From: Electron Scripts <scripts@electron>\n'
              f'Date: {p.get("date", "Tue, 22 Dec 2026 02:00:00 +0000")}\n'
              f'Subject: {p["subject"]}\n\n{p["body"].strip()}\n\n').encode()
      write(f'{patch_dir}/{p["file"]}', head + out)
      print(p['file'], len(re.findall(rb'(?m)^diff --git', out)), 'files',
            f"+{len(re.findall(rb'(?m)^[+](?![+][+] )', out))} -{len(re.findall(rb'(?m)^-(?!-- )', out))}")
    left = git(tmp, 'diff', '--stat', 'HEAD', final.decode()).stdout.decode()
    if left:
      raise SystemExit('changes that no patch contains:\n' + left)
  with open(patch_dir + '/.patches', 'a', newline='\n') as f:
    for name in new:
      if name not in listed:
        f.write(name + '\n')


main()
