import assert from 'node:assert/strict';
import { execFileSync, spawn } from 'node:child_process';
import { createHash } from 'node:crypto';
import { once } from 'node:events';
import fs from 'node:fs';
import net from 'node:net';
import path from 'node:path';

const root = path.resolve(process.argv[2]);
const count = Number(process.argv[3] || 3);
assert.ok(Number.isSafeInteger(count) && count > 0);
const manifest = JSON.parse(fs.readFileSync(path.join(root, 'manifest.json')));
const work = fs.mkdtempSync(path.join(root, 'test-'));
console.log(work);
const sha = (file) => createHash('sha256').update(fs.readFileSync(file)).digest('hex');
const experiment = process.env.WV3_EXPERIMENT;
if (experiment) {
  assert.ok(['gc', 'control', 'software'].includes(experiment));
  assert.equal(process.env.WV3_MEMORY, '1');
  manifest.experiment = experiment;
}
const keys = experiment ? ['native'] : manifest.images.testing ? ['native', 'stock', 'testing'] : ['native', 'stock'];
const samples = Object.fromEntries(keys.map((key) => [key, []]));
for (const key of keys) {
  const image = path.join(work, key);
  const source = path.join(root, manifest.images[key].path);
  fs.cpSync(source, image, { recursive: true });
  if (process.argv[4] === '--compact') {
    // Only operate on the fresh benchmark copy, before adding the test entry.
    const result = execFileSync(
      'pwsh.exe',
      ['-NoProfile', '-NonInteractive', '-File', path.join(import.meta.dirname, 'measure.ps1'), '-Image', image],
      { encoding: 'utf8', windowsHide: true }
    );
    const sizes = JSON.parse(result);
    assert.equal(sizes.logicalBytes, manifest.images[key].bytes);
    manifest.images[key].compact = sizes;
    console.log(key, sizes);
  }
  const dir = path.join(image, 'resources');
  const app = path.join(dir, 'app');
  fs.mkdirSync(app);
  for (const suffix of ['', '.unpacked']) {
    fs.renameSync(path.join(dir, 'app.asar' + suffix), path.join(dir, 'masscode.asar' + suffix));
  }
  assert.equal(sha(path.join(dir, 'masscode.asar')), manifest.appHash);
  fs.writeFileSync(
    path.join(app, 'package.json'),
    JSON.stringify({ name: 'masscode', version: '4.7.1', main: 'probe.cjs' })
  );
  for (const file of ['probe.cjs', 'memory.cjs', 'loopback.cjs']) {
    fs.copyFileSync(path.join(import.meta.dirname, file), path.join(app, file));
  }
}

async function launch(key, phase, profile) {
  const image = path.join(work, key);
  const env = { ...process.env, WV3_PHASE: phase, WV3_ENGINE: key, NODE_ENV: 'production' };
  delete env.ELECTRON_RUN_AS_NODE;
  const start = Date.now();
  const child = spawn(
    path.join(image, manifest.exe),
    [
      '--user-data-dir=' + profile,
      '--no-proxy-server',
      ...(['gc', 'control'].includes(experiment) ? ['--js-flags=--expose-gc'] : []),
      '--host-resolver-rules=MAP localhost 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'
    ],
    { cwd: image, env, stdio: ['ignore', 'inherit', 'inherit', 'ipc'], windowsHide: true }
  );
  let message;
  child.once('message', (payload) => {
    message = payload;
  });
  const timeout = setTimeout(() => child.kill(), 60000);
  try {
    const [code] = await once(child, 'exit');
    if (message?.error) throw new Error(message.error);
    assert.equal(code, 0);
    const { readyAt, apiAt, usableAt, ...row } = message.data;
    assert.equal(row.version, manifest.images[key].version);
    const result = { ...row, readyMs: readyAt - start, apiMs: apiAt === null ? null : apiAt - start, usableMs: usableAt - start };
    console.log(key, phase, result);
    return result;
  } finally {
    clearTimeout(timeout);
  }
}

async function run(key) {
  const profile = fs.mkdtempSync(path.join(work, 'profile-'));
  const storagePath = path.join(profile, 'storage');
  fs.mkdirSync(storagePath);
  fs.mkdirSync(path.join(profile, 'v2'));
  fs.writeFileSync(path.join(profile, 'v2/app.json'), JSON.stringify({ isAutoMigratedFromJson: true }));
  const socket = net.createServer();
  socket.listen(0, '127.0.0.1');
  await once(socket, 'listening');
  const apiPort = socket.address().port;
  await new Promise((resolve) => socket.close(resolve));
  fs.writeFileSync(
    path.join(profile, 'v2/preferences.json'),
    JSON.stringify({
      language: 'en_US',
      storagePath,
      apiPort,
      storage: { engine: 'sqlite', vaultPath: null }
    })
  );
  const write = await launch(key, 'write', profile);
  const db = fs.readFileSync(path.join(storagePath, 'massCode.db'));
  assert.equal(db.toString('ascii', 0, 16), 'SQLite format 3\x00');
  const restart = await launch(key, 'read', profile);
  const blank = process.env.WV3_MEMORY === '1'
    ? await launch(key, 'blank', fs.mkdtempSync(path.join(work, 'control-')))
    : undefined;
  samples[key].push({ write, restart, blank });
}
const save = (summary) =>
  fs.writeFileSync(path.join(work, 'report.json'), JSON.stringify({ manifest, samples, summary }, null, 2));
for (let i = 0; i < count; i++) {
  // Alternate both orders for pairs or cover all six permutations of a triple.
  const start = keys.length === 3 ? Math.floor(i / 2) % 3 : 0;
  const order = keys.slice(start).concat(keys.slice(0, start));
  for (const key of i % 2 ? order.reverse() : order) {
    await run(key);
    save();
  }
}
const summary = {};
for (const key of keys) {
  summary[key] = {};
  for (const phase of ['write', 'restart']) {
    const result = {};
    for (const name of ['readyMs', 'apiMs', 'usableMs', 'searchMs', 'saveMs', 'privateKiB', 'processes']) {
      const sorted = samples[key]
        .map((row) => row[phase][name])
        .filter(Number.isFinite)
        .sort((a, b) => a - b);
      if (sorted.length) result[name] = (sorted[Math.floor(count / 2)] + sorted[Math.floor((count - 1) / 2)]) / 2;
    }
    summary[key][phase] = result;
  }
}
save(summary);
console.log(summary);
