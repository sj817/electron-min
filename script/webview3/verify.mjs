import assert from 'node:assert/strict';
import { execFile } from 'node:child_process';
import { createHash } from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { promisify } from 'node:util';
import { setTimeout as sleep } from 'node:timers/promises';
import pin from './runtime.json' with { type: 'json' };

const run = promisify(execFile);
const dist = path.resolve('dist/webview3');
const zip = path.resolve(process.argv[2]);
const count = Number(process.argv[3] ?? 7);
assert.ok(Number.isInteger(count) && count > 0);
const digest = file => createHash('sha256').update(fs.readFileSync(file)).digest('hex');
assert.equal(digest(zip), pin.sha256);
const root = fs.mkdtempSync(path.join(dist, 'test-'));
const cache = path.join(root, '缓存 space');
const base = path.join(cache, pin.sha256);
const runtime = path.join(base, 'runtime');
const stat = file => fs.statSync(file, { bigint: true });
const exe = dir => path.join(dir, 'WebView3App.exe');
const payload = dir => path.join(dir, 'resources', 'app.asar');
const size = file => fs.statSync(file).size;
const files = dir => fs.readdirSync(dir, { recursive: true })
  .map(name => path.join(dir, name)).filter(file => fs.statSync(file).isFile());

function fixture (name, source) {
  const dir = path.join(root, name);
  fs.mkdirSync(dir);
  for (const file of ['WebView3.exe', 'app.asar']) {
    fs.copyFileSync(path.join(dist, source, file), path.join(dir, file));
  }
  return {
    launcher: path.join(dir, 'WebView3.exe'),
    image: path.join(base, digest(path.join(dir, 'app.asar'))),
    archive: path.join(dir, 'runtime.zip'),
    app: path.join(dir, 'app.asar')
  };
}

const a = fixture('应用 A', 'a');
const b = fixture('app B', 'b');
const bad = fixture('bad', 'a');
const standalone = path.join(root, 'bundled');
const env = { ...process.env, WV3_TEST_CACHE: cache };
const opts = { windowsHide: true, env, timeout: 30000 };
const prepare = app => run(app.launcher, ['--prepare-only'], opts);
const timed = async fn => {
  const start = performance.now();
  await fn();
  return performance.now() - start;
};
const reject = async (app, pattern) => {
  await assert.rejects(prepare(app), e => e.code === 1 && pattern.test(e.stderr));
  assert.ok(!fs.existsSync(app.image));
  assert.ok(!fs.existsSync(path.join(base, 'staging')));
};
const corrupt = Buffer.alloc(size(bad.app));
fs.writeFileSync(bad.app, corrupt);
await reject(bad, /SHA-256 mismatch/);
fs.writeFileSync(a.archive, 'broken');
await reject(a, /Unexpected file size/);
fs.copyFileSync(zip, a.archive);
const coldMs = await timed(() => Promise.all([prepare(a), prepare(a), prepare(a)]));
fs.writeFileSync(a.archive, 'broken');
fs.writeFileSync(b.archive, 'broken');
const reuseMs = await timed(() => prepare(b));
const warmMs = await timed(() => prepare(a));
assert.notEqual(a.image, b.image);
const shared = path.join(runtime, 'electron.exe');
assert.equal(stat(shared).ino, stat(exe(a.image)).ino);
assert.equal(stat(shared).ino, stat(exe(b.image)).ino);
assert.notEqual(stat(payload(a.image)).ino, stat(payload(b.image)).ino);
assert.equal(stat(shared).nlink, 3n);
for (const file of files(runtime)) {
  const relative = path.relative(runtime, file);
  if (relative === '.ready' || relative === 'resources\\default_app.asar') continue;
  for (const app of [a, b]) {
    const linked = relative === 'electron.exe' ? exe(app.image) : path.join(app.image, relative);
    assert.equal(stat(file).ino, stat(linked).ino, relative);
  }
}
// Only touch this run's private fixture files. A damaged app can be repaired
// without downloading the engine, even when the adjacent archive is invalid.
fs.writeFileSync(payload(a.image), corrupt);
await prepare(a);
assert.equal(digest(payload(a.image)), digest(a.app));
fs.unlinkSync(path.join(b.image, 'icudtl.dat'));
await prepare(b);
assert.equal(stat(path.join(b.image, 'icudtl.dat')).ino, stat(path.join(runtime, 'icudtl.dat')).ino);
console.log('Passed integrity, concurrency, offline reuse, NTFS identity and repair checks.');
fs.mkdirSync(standalone);
await run(path.join(process.env.SystemRoot, 'System32', 'tar.exe'), ['-xf', zip, '-C', standalone], opts);
fs.renameSync(path.join(standalone, 'electron.exe'), exe(standalone));
fs.unlinkSync(path.join(standalone, 'resources', 'default_app.asar'));
fs.copyFileSync(a.app, payload(standalone));
assert.equal(digest(a.app), digest(path.join(dist, 'release/app.asar')));
// Same archive tool and compression level for both distribution layouts.
const bundleZip = path.join(root, 'bundled.zip');
await run(process.env.WV3_PWSH || 'pwsh.exe', ['-NoProfile', '-NonInteractive', '-Command',
  'Compress-Archive -Path (Join-Path $env:WV3_INPUT "*") -DestinationPath $env:WV3_ZIP -CompressionLevel Optimal -ErrorAction Stop'],
{ ...opts, timeout: 180000, env: { ...env, WV3_INPUT: standalone, WV3_ZIP: bundleZip } });
await sleep(1000);
let seq = 0;
async function probe (program, profile, name) {
  const userData = path.join(root, profile);
  const report = path.join(root, 'report-' + (++seq) + '.json');
  await run(program, ['--user-data-dir=' + userData], {
    ...opts, env: { ...env, WV3_REPORT: report, WV3_START: String(Date.now()) }
  });
  for (let i = 0; i < 500 && !fs.existsSync(report); i++) await sleep(50);
  const data = JSON.parse(fs.readFileSync(report));
  assert.ifError(data.error);
  assert.equal(data.name, name);
  assert.equal(data.electron, pin.version);
  assert.equal(data.userData, userData);
  for (const key of ['packaged', 'pdf', 'captured', 'rtc', 'wasm', 'isolated']) assert.equal(data[key], true, key);
  assert.equal(data.ipc, 42);
  assert.equal(data.pixel, 255);
  assert.equal(data.sum, 1982448448);
  assert.ok(data.privateKiB > 0);
  await sleep(180);
  return data;
}
const bundle = () => probe(exe(standalone), 'control', 'webview3-probe');
const thin = () => probe(a.launcher, 'candidate', 'webview3-probe');
const second = await probe(b.launcher, 'second', 'webview3-second');
assert.equal(second.exe, exe(b.image));
await bundle();
const first = await thin();
assert.equal(first.exe, exe(a.image));
const samples = { bundled: [], shared: [] };
for (let i = 0; i < count; i++) {
  for (const key of i % 2 ? ['shared', 'bundled'] : ['bundled', 'shared']) {
    samples[key].push(await (key === 'shared' ? thin() : bundle()));
  }
}
const median = values => {
  values.sort((a, b) => a - b);
  return (values[Math.floor(values.length / 2)] + values[Math.floor((values.length - 1) / 2)]) / 2;
};
const stats = {};
for (const [key, rows] of Object.entries(samples)) {
  stats[key] = {};
  for (const metric of ['ready', 'rendered', 'canvasMs', 'jsMs', 'privateKiB', 'processes', 'serialMs', 'parallelMs', 'batchMs']) {
    stats[key][metric] = median(rows.map(r => r[metric]));
  }
}
const summary = {
  count, chrome: first.chrome, coldMs, reuseMs, warmMs,
  zipBytes: size(zip), bundledZipBytes: size(bundleZip),
  bundleBytes: size(path.join(dist, 'release/bundle.zip')),
  launcherBytes: size(path.join(dist, 'release/WebView3.exe')),
  asarBytes: size(a.app),
  installedRuntimeBytes: files(runtime).reduce((sum, f) => sum + size(f), 0),
  installedAppBytes: files(b.image).filter(f => stat(f).nlink === 1n).reduce((sum, f) => sum + size(f), 0),
  stats
};
console.log(JSON.stringify(summary, null, 2));
fs.writeFileSync(path.join(root, 'results.json'), JSON.stringify({ summary, samples }, null, 2));
console.log('Results:', root);
