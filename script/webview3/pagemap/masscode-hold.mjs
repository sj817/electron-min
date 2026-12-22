// Run massCode on a runtime, then leave it running for pagemap tools.
//
//   node masscode-hold.mjs RUNTIME_DIR [MASSCODE_IMAGE] [-- extra electron args]
//
// Stages RUNTIME_DIR (hard links; exe renamed so app.isPackaged holds) with the verified massCode archive from MASSCODE_IMAGE
// (default dist/webview3/masscode-EimG04/native), runs the benchmark's write
// phase (new SQLite library, search, CodeMirror edit, autosave), then starts
// the read phase (restart, search, editor reads back) with WV3_HOLD=1. Prints
// one JSON line {root, pids, data}; the app keeps running, hidden.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import fs from 'node:fs';
import net from 'node:net';
import path from 'node:path';

const here = import.meta.dirname;
const repo = path.resolve(here, '../../..');
const argv = process.argv.slice(2);
const sep = argv.indexOf('--');
const extra = sep >= 0 ? argv.slice(sep + 1) : [];
const [runtimeArg, imageArg] = sep >= 0 ? argv.slice(0, sep) : argv;
const runtime = path.resolve(runtimeArg);
const source = path.resolve(imageArg || path.join(repo, 'dist/webview3/masscode-EimG04/native'));

const root = fs.mkdtempSync(path.join(repo, 'dist/webview3/pagemap-mc-'));
const image = path.join(root, 'image');
function link(from, to) {
  for (const entry of fs.readdirSync(from, { withFileTypes: true })) {
    const a = path.join(from, entry.name);
    const b = path.join(to, entry.name);
    if (entry.isDirectory()) {
      fs.mkdirSync(b, { recursive: true });
      link(a, b);
    } else {
      try { fs.linkSync(a, b); } catch { fs.copyFileSync(a, b); }
    }
  }
}
fs.mkdirSync(image);
link(runtime, image);
fs.renameSync(path.join(image, 'electron.exe'), path.join(image, 'massCode-WebView3.exe'));
const resources = path.join(image, 'resources');
fs.mkdirSync(resources, { recursive: true });
fs.copyFileSync(path.join(source, 'resources/app.asar'), path.join(resources, 'masscode.asar'));
fs.cpSync(path.join(source, 'resources/app.asar.unpacked'), path.join(resources, 'masscode.asar.unpacked'),
  { recursive: true });
const app = path.join(resources, 'app');
fs.mkdirSync(app);
fs.writeFileSync(path.join(app, 'package.json'), JSON.stringify({ name: 'masscode', version: '4.7.1', main: 'probe.cjs' }));
for (const file of ['probe.cjs', 'memory.cjs', 'loopback.cjs']) {
  fs.copyFileSync(path.join(repo, 'script/webview3/masscode', file), path.join(app, file));
}

const profile = path.join(root, 'profile');
const storagePath = path.join(profile, 'storage');
fs.mkdirSync(storagePath, { recursive: true });
fs.mkdirSync(path.join(profile, 'v2'));
fs.writeFileSync(path.join(profile, 'v2/app.json'), JSON.stringify({ isAutoMigratedFromJson: true }));
const socket = net.createServer();
socket.listen(0, '127.0.0.1');
await once(socket, 'listening');
const apiPort = socket.address().port;
await new Promise((resolve) => socket.close(resolve));
fs.writeFileSync(path.join(profile, 'v2/preferences.json'), JSON.stringify({
  language: 'en_US', storagePath, apiPort, storage: { engine: 'sqlite', vaultPath: null }
}));

function launch(phase, hold) {
  const env = { ...process.env, WV3_PHASE: phase, WV3_ENGINE: process.env.WV3_ENGINE || 'native', NODE_ENV: 'production' };
  delete env.ELECTRON_RUN_AS_NODE;
  if (hold) {
    env.WV3_HOLD = '1';
    if (process.env.WV3_HOLD_V8 === '1') env.WV3_HOLD_V8 = root;
  }
  const child = spawn(path.join(image, 'massCode-WebView3.exe'), [
    '--user-data-dir=' + profile,
    '--no-proxy-server',
    '--host-resolver-rules=MAP localhost 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1',
    ...extra
  ], { cwd: image, env, stdio: ['ignore', 'ignore', 'ignore', 'ipc'], windowsHide: true, detached: hold });
  return child;
}

// The write phase identifies the engine as 'native' only when setPageFrozen
// exists, which holds for WebView3 builds.
const write = launch('write', false);
let writeMsg;
write.once('message', (m) => { writeMsg = m; });
const [code] = await once(write, 'exit');
assert.equal(code, 0, writeMsg?.error);
assert.equal(fs.readFileSync(path.join(storagePath, 'massCode.db')).toString('ascii', 0, 16), 'SQLite format 3\x00');

const read = launch('read', true);
const timer = setTimeout(() => { read.kill(); console.error('timeout'); process.exit(1); }, 90000);
const [msg] = await once(read, 'message');
clearTimeout(timer);
if (msg.error) {
  read.kill();
  throw new Error(msg.error);
}
const pids = {};
for (const p of msg.pids) pids[p.serviceName || p.type] = p.pid;
const { stages, ...data } = msg.data;
console.log(JSON.stringify({ root, pids, data }));
read.disconnect();
read.unref();
process.exit(0);
