// massCode in two packaging layouts, same scenario, no probe:
//   plain   - ordinary Electron app: exe renamed, resources/app.asar
//   wrapper - WebView3 test layout: resources/app/{package.json,loader.cjs}
//             requiring ../masscode.asar (what the benchmarks use, minus probe)
// Launches like a user (window shown), waits SETTLE_S and measures USS ("idle"),
// then drives massCode's own local HTTP API (150 creates with content, 100
// searches), waits 10 s and measures again ("loaded").
//
//   node trad.mjs RUNS SETTLE_S 'label=RUNTIME_DIR[|--flags[|plain|wrapper[|APP_IMAGE]]]' ...
//
// APP_IMAGE holds resources/app.asar (default: the stock massCode image).
// Each run uses a fresh profile whose library lives inside it; network is
// blocked except 127.0.0.1. Writes report.json into the work directory.
import { execFileSync, spawn } from 'node:child_process';
import { once } from 'node:events';
import fs from 'node:fs';
import net from 'node:net';
import path from 'node:path';
import { setTimeout as sleep } from 'node:timers/promises';

const repo = path.resolve(import.meta.dirname, '../../..');
const [runsArg, settleArg, ...variantArgs] = process.argv.slice(2);
const runs = Number(runsArg || 3);
const settle = Number(settleArg || 20);
const source = path.join(repo, 'dist/webview3/masscode-EimG04/native/resources');
const work = fs.mkdtempSync(path.join(repo, 'dist/webview3/trad-'));
console.log(work);

function link (from, to) {
  for (const e of fs.readdirSync(from, { withFileTypes: true })) {
    const a = path.join(from, e.name);
    const b = path.join(to, e.name);
    if (e.isDirectory()) { fs.mkdirSync(b, { recursive: true }); link(a, b); } else {
      try { fs.linkSync(a, b); } catch { fs.copyFileSync(a, b); }
    }
  }
}

// Splits on spaces outside double quotes, so that a --js-flags value with
// several flags stays one argument: "--js-flags=--a --b" --other
const splitFlags = (s) => (s.match(/(?:[^\s"]|"[^"]*")+/g) ?? []).map((f) => f.replaceAll('"', ''));

const variants = variantArgs.map((arg, n) => {
  const i = arg.indexOf('=');
  const [dir, flags = '', layout = 'plain', app] = arg.slice(i + 1).split('|');
  const from = app ? path.resolve(app, 'resources') : source;
  const image = path.join(work, 'image' + n);
  fs.mkdirSync(image);
  link(path.resolve(dir), image);
  // Ordinary layout: no default app, the application archive is resources/app.asar.
  fs.rmSync(path.join(image, 'resources'), { recursive: true, force: true });
  fs.mkdirSync(path.join(image, 'resources'));
  const archive = layout === 'wrapper' ? 'masscode.asar' : 'app.asar';
  fs.copyFileSync(path.join(from, 'app.asar'), path.join(image, 'resources', archive));
  fs.cpSync(path.join(from, 'app.asar.unpacked'), path.join(image, 'resources', archive + '.unpacked'), { recursive: true });
  if (layout === 'wrapper') {
    const app = path.join(image, 'resources/app');
    fs.mkdirSync(app);
    fs.writeFileSync(path.join(app, 'package.json'), JSON.stringify({ name: 'masscode', version: '4.7.1', main: 'loader.cjs' }));
    fs.writeFileSync(path.join(app, 'loader.cjs'), "require('./loopback.cjs');\nrequire('../masscode.asar/build/main/index.js');\n");
    fs.copyFileSync(path.join(import.meta.dirname, 'loopback.cjs'), path.join(app, 'loopback.cjs'));
  }
  const exe = fs.readdirSync(image).find((f) => f.endsWith('.exe'));
  fs.renameSync(path.join(image, exe), path.join(image, 'massCode.exe'));
  return { label: arg.slice(0, i), layout, image, exe: path.join(image, 'massCode.exe'), flags: splitFlags(flags) };
});

async function profile () {
  const dir = fs.mkdtempSync(path.join(work, 'profile-'));
  const storagePath = path.join(dir, 'storage');
  fs.mkdirSync(storagePath);
  fs.mkdirSync(path.join(dir, 'v2'));
  fs.writeFileSync(path.join(dir, 'v2/app.json'), JSON.stringify({ isAutoMigratedFromJson: true }));
  const s = net.createServer();
  s.listen(0, '127.0.0.1');
  await once(s, 'listening');
  const apiPort = s.address().port;
  await new Promise((resolve) => s.close(resolve));
  fs.writeFileSync(path.join(dir, 'v2/preferences.json'), JSON.stringify({
    language: 'en_US', storagePath, apiPort, storage: { engine: 'sqlite', vaultPath: null }
  }));
  return { dir, apiPort };
}

async function api (port, suffix = '', body) {
  const r = await fetch(`http://127.0.0.1:${port}/snippets/${suffix}`, {
    method: body ? 'POST' : 'GET', headers: { 'Content-Type': 'application/json' },
    body: body && JSON.stringify(body), signal: AbortSignal.timeout(5000)
  });
  if (!r.ok) throw new Error('API ' + r.status);
  return r.json();
}
async function load (port) {
  const deadline = Date.now() + 30000;
  for (;;) {
    try { await api(port, '?search=x'); break; } catch (e) { if (Date.now() > deadline) throw e; await sleep(200); }
  }
  for (let i = 0; i < 150; i++) {
    const { id } = await api(port, '', { name: 'Trad' + i });
    await api(port, id + '/contents', { label: 'main', language: 'javascript', value: ('const n = ' + i + ';\n').repeat(20) });
  }
  for (let i = 0; i < 100; i++) await api(port, '?search=Trad' + (i % 150));
}

const measure = `
import json, sys, psutil
root = psutil.Process(int(sys.argv[1]))
out = []
for p in [root] + root.children(recursive=True):
  try:
    c = p.cmdline(); t = next((a[7:] for a in c if a.startswith('--type=')), 'browser')
    sub = next((a.split('=')[1] for a in c if a.startswith('--utility-sub-type=')), '')
    m = p.memory_full_info()
    out.append({'pid': p.pid, 'type': t + ('/' + sub.split('.')[-1] if sub else ''), 'uss': m.uss, 'private': m.private,
                'wset': m.wset, 'peak_wset': m.peak_wset, 'faults': m.num_page_faults, 'threads': p.num_threads(),
                'handles': p.num_handles()})
  except psutil.Error:
    pass
print(json.dumps(out))
`;

const samples = Object.fromEntries(variants.map((v) => [v.label, []]));
for (let r = 0; r < runs; r++) {
  for (const v of r % 2 ? [...variants].reverse() : variants) {
    const { dir, apiPort } = await profile();
    const env = { ...process.env, NODE_ENV: 'production' };
    delete env.ELECTRON_RUN_AS_NODE;
    const child = spawn(v.exe, ['--user-data-dir=' + dir, '--no-proxy-server',
      '--host-resolver-rules=MAP localhost 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1', ...v.flags],
    { cwd: v.image, env, stdio: 'ignore' });
    const snap = () => {
      const procs = JSON.parse(execFileSync('python', ['-c', measure, String(child.pid)], { encoding: 'utf8' }));
      return {
        uss: procs.reduce((a, p) => a + p.uss, 0) / 1048576,
        commit: procs.reduce((a, p) => a + p.private, 0) / 1048576,
        procs
      };
    };
    await sleep(settle * 1000);
    const idle = snap();
    await load(apiPort);
    await sleep(10000);
    const loaded = snap();
    execFileSync('taskkill', ['/F', '/T', '/PID', String(child.pid)], { stdio: 'ignore' });
    await sleep(1500);
    samples[v.label].push({ idle, loaded });
    const fmt = (x) => x.uss.toFixed(1) + '/' + x.commit.toFixed(0) + ' [' + x.procs.map((p) => `${p.type.split('/').pop().replace('-process', '')}:${(p.uss / 1048576).toFixed(1)}`).join(' ') + ']';
    console.log(v.label, r, 'idle', fmt(idle), 'loaded', fmt(loaded));
    fs.writeFileSync(path.join(work, 'report.json'), JSON.stringify({ variants, samples }, null, 2));
  }
}
const med = (a) => { const s = [...a].sort((x, y) => x - y); return (s[(s.length - 1) >> 1] + s[s.length >> 1]) / 2; };
const table = {};
for (const v of variants) {
  const row = {};
  for (const k of ['idle', 'loaded']) {
    const s = samples[v.label].map((x) => x[k]);
    row[k + ' MiB'] = +med(s.map((x) => x.uss)).toFixed(1);
    row[k + ' range'] = Math.min(...s.map((x) => x.uss)).toFixed(0) + '-' + Math.max(...s.map((x) => x.uss)).toFixed(0);
    row[k + ' commit'] = +med(s.map((x) => x.commit)).toFixed(0);
    const byType = {};
    for (const x of s) for (const p of x.procs) (byType[p.type.split('/').pop().replace('-process', '')] ??= []).push(p.uss / 1048576);
    if (k === 'loaded') for (const [t, a] of Object.entries(byType)) row[t] = +med(a).toFixed(1);
  }
  row.procs = samples[v.label][0].loaded.procs.length;
  table[v.label] = row;
}
fs.writeFileSync(path.join(work, 'report.json'), JSON.stringify({ variants, samples, table }, null, 2));
console.table(table);
