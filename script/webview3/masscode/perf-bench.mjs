// Performance benchmark of massCode on one runtime with launch-flag variants.
//
//   node perf-bench.mjs RUNTIME_DIR RUNS 'label=--flag --flag' ['label2=...' ...]
//
// A variant may use another runtime and another app image (a directory holding
// resources/app.asar): 'label@OTHER_RUNTIME_DIR[@APP_IMAGE]=--flags'.
//
// Each run: fresh profile, write phase (seeds the SQLite library), then the
// read phase with WV3_PERF=1 (restart, search, editor, then perf.cjs:
// typing latency, scroll frames, API throughput, GC, CPU, memory). Variants
// rotate order every run. Writes report.json and prints medians.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import fs from 'node:fs';
import net from 'node:net';
import path from 'node:path';

const repo = path.resolve(import.meta.dirname, '../../..');
const [runtimeArg, runsArg, ...variantArgs] = process.argv.slice(2);
const runs = Number(runsArg || 3);
const variants = (variantArgs.length ? variantArgs : ['default=']).map((v) => {
  const i = v.indexOf('=');
  const [label, rt, app] = v.slice(0, i).split('@');
  return { label, runtime: path.resolve(rt || runtimeArg), app, flags: (v.slice(i + 1).match(/(?:[^\s"]|"[^"]*")+/g) ?? []).map((f) => f.replaceAll('"', '')) };
});
const stock = path.join(repo, 'dist/webview3/masscode-EimG04/native');
const work = fs.mkdtempSync(path.join(repo, 'dist/webview3/perf-'));
console.log(work);

// Stage each runtime once: hard-linked runtime, exe renamed, verified massCode archive.
function link (from, to) {
  for (const e of fs.readdirSync(from, { withFileTypes: true })) {
    const a = path.join(from, e.name);
    const b = path.join(to, e.name);
    if (e.isDirectory()) { fs.mkdirSync(b, { recursive: true }); link(a, b); } else {
      try { fs.linkSync(a, b); } catch { fs.copyFileSync(a, b); }
    }
  }
}
const images = new Map();
function stage (rt, appImage) {
  const key = rt + '|' + appImage;
  if (images.has(key)) return images.get(key);
  const source = appImage ? path.resolve(appImage) : stock;
  const image = path.join(work, 'image' + images.size);
  fs.mkdirSync(image);
  link(rt, image);
  const exe = path.join(image, 'massCode-WebView3.exe');
  const found = fs.readdirSync(image).find((f) => f.toLowerCase().endsWith('.exe'));
  if (found !== 'massCode-WebView3.exe') fs.renameSync(path.join(image, found), exe);
  const resources = path.join(image, 'resources');
  fs.rmSync(resources, { recursive: true, force: true });
  fs.mkdirSync(resources, { recursive: true });
  fs.copyFileSync(path.join(source, 'resources/app.asar'), path.join(resources, 'masscode.asar'));
  fs.cpSync(path.join(source, 'resources/app.asar.unpacked'), path.join(resources, 'masscode.asar.unpacked'), { recursive: true });
  const app = path.join(resources, 'app');
  fs.mkdirSync(app);
  fs.writeFileSync(path.join(app, 'package.json'), JSON.stringify({ name: 'masscode', version: '4.7.1', main: 'probe.cjs' }));
  for (const f of ['probe.cjs', 'memory.cjs', 'perf.cjs', 'loopback.cjs']) fs.copyFileSync(path.join(import.meta.dirname, f), path.join(app, f));
  // Official builds lack WebView3's page-freezing API; the probe checks this.
  const engine = /webview3/.test(fs.readFileSync(path.join(image, 'version'), 'utf8')) ? 'native' : 'stock';
  images.set(key, { image, exe, engine });
  return images.get(key);
}
for (const v of variants) Object.assign(v, stage(v.runtime, v.app));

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
  return dir;
}

async function launch (phase, dir, { flags, exe, image, engine }) {
  const env = { ...process.env, WV3_PHASE: phase, WV3_ENGINE: engine, NODE_ENV: 'production' };
  delete env.ELECTRON_RUN_AS_NODE;
  if (phase === 'read') env.WV3_PERF = '1';
  const start = Date.now();
  const child = spawn(exe, [
    '--user-data-dir=' + dir, '--no-proxy-server',
    '--host-resolver-rules=MAP localhost 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1',
    ...flags
  ], { cwd: image, env, stdio: ['ignore', 'ignore', 'inherit', 'ipc'], windowsHide: true });
  let msg;
  child.once('message', (m) => { msg = m; });
  const timer = setTimeout(() => child.kill(), 180000);
  const [code] = await once(child, 'exit');
  clearTimeout(timer);
  if (msg?.error) throw new Error(msg.error);
  assert.equal(code, 0);
  const d = msg.data;
  return { readyMs: d.readyAt - start, usableMs: d.usableAt - start, searchMs: d.searchMs, perf: d.perf };
}

const samples = Object.fromEntries(variants.map((v) => [v.label, []]));
for (let r = 0; r < runs; r++) {
  const order = r % 2 ? [...variants].reverse() : variants;
  for (const v of order) {
    const dir = await profile();
    await launch('write', dir, v);
    const row = await launch('read', dir, v);
    samples[v.label].push(row);
    console.log(v.label, r, JSON.stringify({ usable: row.usableMs, type95: row.perf.typing.p95,
      scroll95: row.perf.scroll.p95, api: Math.round(row.perf.api.createMs), mem: row.perf.privateKiB }));
    fs.writeFileSync(path.join(work, 'report.json'), JSON.stringify({ variants, samples }, null, 2));
  }
}

const med = (arr) => {
  const s = arr.filter(Number.isFinite).sort((a, b) => a - b);
  return s.length ? (s[Math.floor((s.length - 1) / 2)] + s[Math.floor(s.length / 2)]) / 2 : NaN;
};
const pick = {
  'cold workingset MiB': (x) => x.perf.cold.workingSetKiB / 1024,
  'cold first API ms': (x) => x.perf.cold.firstApiMs,
  'cold first JS ms': (x) => x.perf.cold.firstJsMs,
  'first key ms': (x) => x.perf.typing.first,
  'first 5 keys max ms': (x) => x.perf.typing.firstMax5,
  'first 10 frames max ms': (x) => x.perf.scroll.firstMax10,
  'ready ms': (x) => x.readyMs,
  'usable ms': (x) => x.usableMs,
  'search+editor ms': (x) => x.searchMs,
  'type p50 ms': (x) => x.perf.typing.p50,
  'type p95 ms': (x) => x.perf.typing.p95,
  'type p99 ms': (x) => x.perf.typing.p99,
  'type wall ms': (x) => x.perf.typing.wallMs,
  'scroll mean ms': (x) => x.perf.scroll.mean,
  'scroll p95 ms': (x) => x.perf.scroll.p95,
  'scroll jank frames /239': (x) => x.perf.scroll.jank,
  'scroll >8.3ms frames': (x) => x.perf.scroll.over8,
  'scroll >16.7ms frames': (x) => x.perf.scroll.over16,
  'api create ms': (x) => x.perf.api.createMs,
  'api search ms': (x) => x.perf.api.searchMs,
  'main gc count': (x) => x.perf.mainGc.n,
  'main gc total ms': (x) => x.perf.mainGc.totalMs,
  'main gc max ms': (x) => x.perf.mainGc.max,
  'renderer longtasks': (x) => x.perf.rendererLongTasks.n,
  'renderer longtask ms': (x) => x.perf.rendererLongTasks.totalMs,
  'cpu s (all)': (x) => Object.values(x.perf.cpuSeconds).reduce((a, b) => a + b, 0),
  'private MiB after': (x) => x.perf.privateKiB / 1024
};
const table = {};
for (const [name, f] of Object.entries(pick)) {
  table[name] = Object.fromEntries(variants.map((v) => [v.label, Number(med(samples[v.label].map(f)).toFixed(2))]));
}
fs.writeFileSync(path.join(work, 'report.json'), JSON.stringify({ variants, samples, medians: table }, null, 2));
console.table(table);
