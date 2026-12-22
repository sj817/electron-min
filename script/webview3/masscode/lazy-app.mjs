// Build the "load on demand" variant of massCode used to test how much memory
// comes from what the app loads at startup. Applies lazy-app.patch semantics:
//   - grammars and the onigasm regex engine load when a snippet first needs them
//   - onigasm starts with 16 MiB of WebAssembly memory instead of 150 (it grows)
// and keeps the API server on the loopback interface.
//
//   git -C dist/webview3/masscode-src apply ../../../script/webview3/masscode/lazy-app.patch
//   node lazy-app.mjs
//
// Writes dist/webview3/masscode-lazy/resources, usable as APP_IMAGE.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';

const repo = path.resolve(import.meta.dirname, '../../..');
const src = path.join(repo, 'dist/webview3/masscode-src');
const stock = path.join(repo, 'dist/webview3/masscode-EimG04/native/resources/app.asar');
const asar = path.join(repo, 'dist/cr161/src/electron/node_modules/@electron/asar/bin/asar.mjs');
const out = path.join(repo, 'dist/webview3/masscode-lazy');
const run = (...args) => execFileSync(process.execPath, args, { cwd: src, stdio: ['ignore', 'ignore', 'inherit'] });

fs.rmSync(out, { recursive: true, force: true });
const app = path.join(out, 'app');
fs.mkdirSync(path.join(out, 'resources'), { recursive: true });
run(asar, 'extract', stock, app);
// Only the renderer is built from source, so this is corrected in the packaged
// main script: the option is called hostname, and with `host` the API server
// listens on all interfaces, which makes Windows Firewall ask for permission.
const api = path.join(app, 'build/main/api/index.js');
const server = fs.readFileSync(api, 'utf8');
const listen = ".listen({ port, host: '127.0.0.1' })";
assert.equal(server.split(listen).length, 2);
fs.writeFileSync(api, server.replace(listen, listen.replace('host:', 'hostname:')));
const renderer = path.join(app, 'build/renderer');
fs.rmSync(renderer, { recursive: true });
run(path.join(src, 'node_modules/vite/bin/vite.js'), 'build', '--outDir', renderer);

const assets = path.join(renderer, 'assets');
let scripts = 0;
let modules = 0;
for (const name of fs.readdirSync(assets)) {
  const file = path.join(assets, name);
  if (/^onigasm-.*\.wasm$/.test(name)) {
    // Import "env" "memory": kind 2, no maximum, minimum 2400 pages -> 256.
    const wasm = fs.readFileSync(file);
    const from = Buffer.from([...Buffer.from('\x03env\x06memory', 'latin1'), 2, 0, 0xe0, 0x12]);
    const at = wasm.indexOf(from);
    assert.ok(at > 0 && wasm.indexOf(from, at + 1) < 0);
    wasm.set([0x80, 0x02], at + from.length - 2);
    fs.writeFileSync(file, wasm);
    modules++;
  } else if (name.endsWith('.js')) {
    const js = fs.readFileSync(file, 'utf8');
    if (!js.includes('157286400')) continue;
    assert.equal(js.split('157286400').length, 2);
    fs.writeFileSync(file, js.replace('157286400', '16777216'));
    scripts++;
  }
}
assert.deepEqual([scripts, modules], [1, 1]);
run(asar, 'pack', app, path.join(out, 'resources/app.asar'), '--unpack', '**/*.node');
fs.rmSync(app, { recursive: true });
