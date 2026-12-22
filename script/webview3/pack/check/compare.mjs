// Does a rewritten massCode archive behave like the original? Runs the same
// scenario (scenario.cjs) on both and compares everything it recorded: API
// replies, texts on every page, highlight tokens, formatted code, console
// messages and errors.
//
//   node compare.mjs RUNTIME_DIR ORIGINAL_IMAGE REWRITTEN_IMAGE... [--keep]
//
// An image holds resources/app.asar. Starts applications: run it under
// lock.py measure. Exits with 1 when anything differs.
import assert from 'node:assert/strict';
import { execFileSync, spawn } from 'node:child_process';
import { once } from 'node:events';
import fs from 'node:fs';
import net from 'node:net';
import path from 'node:path';
import { setTimeout as sleep } from 'node:timers/promises';

const here = import.meta.dirname;
const repo = path.resolve(here, '../../../..');
const keep = process.argv.includes('--keep');
const [runtime, ...images] = process.argv
  .slice(2)
  .filter((a) => !a.startsWith('--'))
  .map((p) => path.resolve(p));
assert.ok(images.length >= 1, 'usage: compare.mjs RUNTIME_DIR ORIGINAL_IMAGE REWRITTEN_IMAGE...');
const work = fs.mkdtempSync(path.join(repo, 'dist/webview3/pack-check-'));

function link(from, to) {
  fs.mkdirSync(to, { recursive: true });
  for (const e of fs.readdirSync(from, { withFileTypes: true })) {
    const [a, b] = [path.join(from, e.name), path.join(to, e.name)];
    if (e.isDirectory()) link(a, b);
    else {
      try {
        fs.linkSync(a, b);
      } catch {
        fs.copyFileSync(a, b);
      }
    }
  }
}

async function run(image, n) {
  const dir = path.join(work, String(n));
  const stage = path.join(dir, 'image');
  link(runtime, stage);
  fs.renameSync(path.join(stage, 'electron.exe'), path.join(stage, 'massCode.exe'));
  const resources = path.join(stage, 'resources');
  const wrapper = path.join(resources, 'app');
  fs.mkdirSync(wrapper, { recursive: true });
  fs.copyFileSync(path.join(image, 'resources/app.asar'), path.join(resources, 'masscode.asar'));
  fs.cpSync(path.join(image, 'resources/app.asar.unpacked'), path.join(resources, 'masscode.asar.unpacked'), {
    recursive: true
  });
  fs.writeFileSync(
    path.join(wrapper, 'package.json'),
    JSON.stringify({ name: 'masscode', version: '4.7.1', main: 'scenario.cjs' })
  );
  fs.copyFileSync(path.join(here, 'scenario.cjs'), path.join(wrapper, 'scenario.cjs'));
  fs.copyFileSync(path.join(here, '../../masscode/loopback.cjs'), path.join(wrapper, 'loopback.cjs'));
  const profile = path.join(dir, 'profile');
  const storagePath = path.join(profile, 'storage');
  fs.mkdirSync(storagePath, { recursive: true });
  fs.mkdirSync(path.join(profile, 'v2'));
  fs.writeFileSync(path.join(profile, 'v2/app.json'), JSON.stringify({ isAutoMigratedFromJson: true }));
  const socket = net.createServer().listen(0, '127.0.0.1');
  await once(socket, 'listening');
  const apiPort = socket.address().port;
  await new Promise((resolve) => socket.close(resolve));
  fs.writeFileSync(
    path.join(profile, 'v2/preferences.json'),
    JSON.stringify({ language: 'en_US', storagePath, apiPort, storage: { engine: 'sqlite', vaultPath: null } })
  );
  const env = { ...process.env, NODE_ENV: 'production' };
  delete env.ELECTRON_RUN_AS_NODE;
  const child = spawn(
    path.join(stage, 'massCode.exe'),
    [
      '--user-data-dir=' + profile,
      '--no-proxy-server',
      '--webview3-trim-idle=0',
      '--host-resolver-rules=MAP localhost 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'
    ],
    { cwd: stage, env, stdio: ['ignore', 'ignore', 'ignore', 'ipc'], windowsHide: true }
  );
  let result;
  child.once('message', (m) => {
    result = m;
  });
  const timer = setTimeout(
    () => execFileSync('taskkill', ['/F', '/T', '/PID', String(child.pid)], { stdio: 'ignore' }),
    150000
  );
  await once(child, 'exit');
  clearTimeout(timer);
  await sleep(500);
  assert.ok(result, image + ': no result');
  // What legitimately differs between two runs. Stack lines name files and
  // positions, which are the packer's to change.
  const own = [
    [dir, 'DIR'],
    [dir.replaceAll('\\', '/'), 'DIR'],
    [dir.replaceAll('\\', '\\\\'), 'DIR'],
    [String(apiPort), 'PORT']
  ];
  const clean = (v) => {
    let s = JSON.stringify(v, null, 1);
    for (const [from, to] of own) s = s.replaceAll(from, to);
    return s.replace(/\b1[5-9]\d{11}\b/g, 'TIME').replace(/mermaid-[\w-]+/g, 'mermaid-ID');
  };
  return {
    image,
    result,
    steps: Object.fromEntries(Object.entries(result.steps).map(([k, v]) => [k, clean(v)])),
    console: clean([...new Set(result.console.map((l) => l.replace(/\n\s+at .*/g, '')))].sort()),
    errors: result.errors
  };
}

const results = [];
for (const [n, image] of images.entries()) {
  const r = await run(image, n);
  results.push(r);
  console.log(
    `${path.relative(repo, image)}: ready ${r.result.readyMs} ms, API ${r.result.apiMs} ms, usable ${r.result.usableMs} ms, ${r.result.modules} archive files in require.cache, ${Object.keys(r.steps).length} steps, errors: ${r.errors.length}`
  );
  for (const e of r.errors) console.log('   ', e.split('\n').slice(0, 3).join(' | '));
}
let bad = results[0].errors.length;
// Random generators and clocks: compare the shape only.
const loose = (route, s) => s.replace(/[0-9a-f]{8}-[0-9a-f-]{27}/g, 'UUID');
for (const r of results.slice(1)) {
  bad += r.errors.length;
  for (const k of new Set([...Object.keys(results[0].steps), ...Object.keys(r.steps), 'console'])) {
    const a = loose(k, k === 'console' ? results[0].console : (results[0].steps[k] ?? ''));
    const b = loose(k, k === 'console' ? r.console : (r.steps[k] ?? ''));
    if (a === b) {
      console.log('same   ', k);
      continue;
    }
    bad++;
    const [x, y] = [a.split('\n'), b.split('\n')];
    const at = x.findIndex((l, i) => l !== y[i]);
    console.log('DIFFERS', k, `line ${at}:\n    ${x[at]?.slice(0, 300)}\n    ${y[at]?.slice(0, 300)}`);
  }
}
fs.writeFileSync(path.join(work, 'results.json'), JSON.stringify(results, null, 1));
if (keep || bad) console.log('results:', path.join(work, 'results.json'));
for (const n of images.keys()) {
  fs.rmSync(path.join(work, String(n)), { recursive: true, force: true, maxRetries: 5, retryDelay: 300 });
}
if (!keep && !bad) fs.rmSync(work, { recursive: true, force: true });
process.exitCode = bad ? 1 : 0;
