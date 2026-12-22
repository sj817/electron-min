"""Break a V8 .heapsnapshot down by node type, constructor/name and script.

  python heapsnap.py FILE [--top N]

Prints self size grouped by (type), by (type, name) for objects, strings by
length bucket and duplication, code/bytecode by owning script, and native
contexts with what their global object retains (a dominator walk).
"""
import argparse
import collections
import json
import sys


def load(path):
  snap = json.load(open(path, encoding='utf-8'))
  meta = snap['snapshot']['meta']
  nf = meta['node_fields']
  ef = meta['edge_fields']
  ntypes = meta['node_types'][0]
  etypes = meta['edge_types'][0]
  nodes = snap['nodes']
  edges = snap['edges']
  strings = snap['strings']
  N = len(nodes) // len(nf)
  fi = {f: i for i, f in enumerate(nf)}
  ei = {f: i for i, f in enumerate(ef)}
  return snap, nf, ef, ntypes, etypes, nodes, edges, strings, N, fi, ei


def main():
  ap = argparse.ArgumentParser()
  ap.add_argument('file')
  ap.add_argument('--top', type=int, default=25)
  a = ap.parse_args()
  snap, nf, ef, ntypes, etypes, nodes, edges, strings, N, fi, ei = load(a.file)
  W, EW = len(nf), len(ef)
  T, NM, ID, SZ, EC = fi['type'], fi['name'], fi['id'], fi['self_size'], fi['edge_count']
  typ = [ntypes[nodes[i * W + T]] for i in range(N)]
  name = [strings[nodes[i * W + NM]] for i in range(N)]
  size = [nodes[i * W + SZ] for i in range(N)]
  total = sum(size)
  MiB = 1 << 20
  print(f'{N} nodes, self size total {total / MiB:.2f} MiB')

  by_type = collections.Counter()
  for i in range(N):
    by_type[typ[i]] += size[i]
  print('\n== by node type')
  for t, s in by_type.most_common():
    print(f'  {s / MiB:7.2f}  {t}')

  by_name = collections.Counter()
  cnt = collections.Counter()
  for i in range(N):
    if typ[i] in ('object', 'closure', 'array', 'hidden', 'code', 'native', 'object shape', 'synthetic'):
      key = (typ[i], name[i][:80])
      by_name[key] += size[i]
      cnt[key] += 1
  print(f'\n== top (type, name) by self size')
  for (t, n), s in by_name.most_common(a.top * 2):
    print(f'  {s / MiB:7.2f}  {cnt[(t, n)]:7d}  {t:12} {n}')

  # Strings: totals, duplication, two-byte estimate (any char > 0xFF).
  sdup = collections.Counter()
  scount = collections.Counter()
  two = one = 0
  for i in range(N):
    if typ[i] in ('string', 'concatenated string', 'sliced string'):
      sdup[name[i]] += size[i]
      scount[name[i]] += 1
      if typ[i] == 'string':
        if any(ord(c) > 0xFF for c in name[i][:2000]):
          two += size[i]
        else:
          one += size[i]
  dup = sum(s - s / scount[k] for k, s in sdup.items() if scount[k] > 1)
  print(f'\n== strings: one-byte-ish {one / MiB:.2f} MiB, two-byte {two / MiB:.2f} MiB, duplicate copies {dup / MiB:.2f} MiB')
  for k, s in sorted(sdup.items(), key=lambda kv: -kv[1])[:12]:
    print(f'  {s / MiB:7.2f}  x{scount[k]:<5d} {k[:90]!r}')

  # Build forward edges and compute dominators (Lengauer-Tarjan simplified:
  # iterative algorithm on reverse postorder) to get retained sizes.
  first = [0] * (N + 1)
  e = 0
  for i in range(N):
    first[i] = e
    e += nodes[i * W + EC] * EW
  first[N] = e
  ET, ETO = ei['type'], ei['to_node']
  weak = etypes.index('weak') if 'weak' in etypes else -1
  succ = [[] for _ in range(N)]
  for i in range(N):
    for k in range(first[i], first[i + 1], EW):
      if edges[k + ET] == weak:
        continue
      succ[i].append(edges[k + ETO] // W)
  # postorder from root 0
  order = []
  seen = bytearray(N)
  stack = [(0, 0)]
  seen[0] = 1
  while stack:
    v, j = stack[-1]
    if j < len(succ[v]):
      stack[-1] = (v, j + 1)
      w = succ[v][j]
      if not seen[w]:
        seen[w] = 1
        stack.append((w, 0))
    else:
      order.append(v)
      stack.pop()
  po = {v: k for k, v in enumerate(order)}
  preds = [[] for _ in range(N)]
  for v in order:
    for w in succ[v]:
      if seen[w]:
        preds[w].append(v)
  idom = [-1] * N
  idom[0] = 0
  rpo = order[::-1]
  changed = True
  while changed:
    changed = False
    for v in rpo[1:]:
      new = -1
      for p in preds[v]:
        if idom[p] == -1:
          continue
        if new == -1:
          new = p
          continue
        x, y = p, new
        while x != y:
          while po[x] < po[y]:
            x = idom[x]
          while po[y] < po[x]:
            y = idom[y]
        new = x
      if new != -1 and idom[v] != new:
        idom[v] = new
        changed = True
  retained = size[:]
  for v in order:  # children before parents
    if v != 0 and idom[v] >= 0:
      retained[idom[v]] += retained[v]
  print(f'\n== unreachable from root: {sum(size[i] for i in range(N) if not seen[i]) / MiB:.2f} MiB')

  print('\n== native contexts (retained)')
  for i in range(N):
    if typ[i] == 'hidden' and name[i].startswith('system / NativeContext'):
      print(f'  {retained[i] / MiB:7.2f} MiB  {name[i][:100]}')

  print('\n== top retainers (retained size, excluding root/synthetic)')
  cand = [i for i in range(N) if typ[i] not in ('synthetic',) and retained[i] > 256 * 1024]
  cand.sort(key=lambda i: -retained[i])
  for i in cand[:a.top]:
    print(f'  {retained[i] / MiB:7.2f}  {size[i] / 1024:9.1f} KiB self  {typ[i]:10} {name[i][:90]}')

  # Code and bytecode grouped by script name where the snapshot names it.
  print('\n== compiled code / bytecode by name prefix')
  code = collections.Counter()
  for i in range(N):
    if typ[i] == 'code':
      code[name[i][:60]] += size[i]
  for n, s in code.most_common(15):
    print(f'  {s / MiB:7.2f}  {n}')


if __name__ == '__main__':
  main()
