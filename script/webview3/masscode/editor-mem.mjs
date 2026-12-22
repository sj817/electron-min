// Memory with the editor in use: write a snippet through the UI, restart,
// search, open it in CodeMirror (highlighting active), settle, then measure
// private working set (USS) and private commit per process, plus the highest
// working set / commit each process ever reached.
//
//   node editor-mem.mjs RUNS SETTLE_S 'label=RUNTIME_DIR[|flags[|APP_IMAGE]]' ...
//
// APP_IMAGE holds resources/app.asar (default: the stock massCode image). Flags
// split on spaces outside double quotes.
import { execFileSync, spawnSync } from 'node:child_process';
import path from 'node:path';
import { setTimeout as sleep } from 'node:timers/promises';

const here = import.meta.dirname;
const [runs, settle, ...args] = process.argv.slice(2);
const splitFlags = (s) => (s.match(/(?:[^\s"]|"[^"]*")+/g) ?? []).map((f) => f.replaceAll('"', ''));
const variants = args.map((a) => {
  const i = a.indexOf('=');
  const [runtime, flags = '', image = ''] = a.slice(i + 1).split('|');
  return { label: a.slice(0, i), runtime, flags: splitFlags(flags), image };
});
const measure = `
import json, sys, psutil
out = []
root = psutil.Process(int(sys.argv[1]))
try:
  code = root.wait(timeout=float(sys.argv[2]))
  raise SystemExit(f'the app ended by itself with exit code {code} ({code & 0xffffffff:#x})')
except psutil.TimeoutExpired: pass
for p in [root] + root.children(recursive=True):
  try:
    c = p.cmdline(); t = next((a[7:] for a in c if a.startswith('--type=')), 'browser')
    m = p.memory_full_info()
    out.append({'type': t, 'uss': m.uss / 1048576, 'commit': m.private / 1048576, 'peak': m.peak_wset / 1048576,
      'peakCommit': m.peak_pagefile / 1048576})
  except psutil.Error: pass
print(json.dumps(out))
`;
const med = (a) => { const s = [...a].sort((x, y) => x - y); return (s[(s.length - 1) >> 1] + s[s.length >> 1]) / 2; };
const all = Object.fromEntries(variants.map((v) => [v.label, []]));
for (let r = 0; r < Number(runs); r++) {
  for (const v of r % 2 ? [...variants].reverse() : variants) {
    const out = execFileSync('node', [path.join(here, '../pagemap/masscode-hold.mjs'), v.runtime,
      ...(v.image ? [v.image] : []), '--', ...v.flags], { encoding: 'utf8' });
    const { pids, data } = JSON.parse(out.trim().split('\n').pop());
    const root = String(pids.Browser);
    // Waits for the time to settle, and notices if the app ends meanwhile.
    const started = Date.now();
    const measured = spawnSync('python', ['-c', measure, root, settle], { encoding: 'utf8' });
    if (measured.status !== 0) {
      console.log(v.label, r, `FAILED after ${((Date.now() - started) / 1000).toFixed(0)} s:`, measured.stderr.trim().slice(-200));
      process.exitCode = 1;
      continue;
    }
    const procs = JSON.parse(measured.stdout);
    execFileSync('taskkill', ['/F', '/T', '/PID', root], { stdio: 'ignore' });
    await sleep(1500);
    const sum = (k) => procs.reduce((a, p) => a + p[k], 0);
    all[v.label].push({ uss: sum('uss'), commit: sum('commit'), peak: sum('peakCommit') });
    console.log(v.label, r, sum('uss').toFixed(1) + '/' + sum('commit').toFixed(0),
      procs.map((p) => `${p.type}:${p.uss.toFixed(1)}/${p.commit.toFixed(0)}`).join(' '),
      'peak ' + procs.map((p) => `${p.type}:${p.peak.toFixed(0)}/${p.peakCommit.toFixed(0)}`).join(' '),
      `highlight=${data.highlight?.split(' ').length ?? 0}`);
    if (r === 0) console.log('   ', data.highlight?.slice(0, 160));
  }
}
console.table(Object.fromEntries(variants.filter((v) => all[v.label].length).map((v) => [v.label, {
  'uss MiB': +med(all[v.label].map((x) => x.uss)).toFixed(1),
  'commit MiB': +med(all[v.label].map((x) => x.commit)).toFixed(0),
  'peak commit MiB': +med(all[v.label].map((x) => x.peak)).toFixed(0)
}])));
