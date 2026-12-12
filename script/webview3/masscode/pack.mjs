// Local acceptance build of massCode 4.7.1. Use the exact same packaged app
// and SQLite addon on both engines. Never mutate a cached Electron image.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import fs from 'node:fs';
import { createRequire } from 'node:module';
import path from 'node:path';

const root = path.resolve('dist/webview3');
const src = path.join(root, 'masscode-src');
const stage = path.join(root, 'mc-stage');
const revision = '034f6c267b153d75305851293b09562bc512aa6b';
assert.equal(execFileSync('git', ['rev-parse', 'HEAD'], { cwd: src, encoding: 'utf8' }).trim(), revision);
const require = createRequire(path.join(src, 'package.json'));
const builder = require('electron-builder');
const config = require('./electron-builder.json');
const read = (p) => fs.readFileSync(p, 'utf8');
const hash = (p) => createHash('sha256').update(fs.readFileSync(p)).digest('hex');
const addon = 'node_modules/better-sqlite3/build/Release/better_sqlite3.node';
const addonHash = hash(path.join(stage, addon));
const output = fs.mkdtempSync(path.join(root, 'masscode-'));
console.log(output);
// Vite bundles the renderer dependencies. Only ship the main process and
// preload dependencies (including both dynamic importEsm calls) again.
const pkg = JSON.parse(read(path.join(src, 'package.json')));
pkg.dependencies['better-sqlite3'] = '13.2.0';
const modules = [
  '@elysiajs/cors',
  '@elysiajs/node',
  '@elysiajs/swagger',
  '@sinclair/typebox',
  'better-sqlite3',
  'chokidar',
  'date-fns',
  'electron-store',
  'elysia',
  'fs-extra',
  'i18next',
  'i18next-fs-backend',
  'js-yaml',
  'nanoid',
  'prettier',
  'slash'
];
pkg.dependencies = Object.fromEntries(
  modules.map((m) => {
    assert.ok(pkg.dependencies[m], m);
    return [m, pkg.dependencies[m]];
  })
);
for (const peer of ['exact-mirror', 'file-type', 'openapi-types', 'srvx']) {
  pkg.dependencies[peer] = JSON.parse(read(path.join(stage, 'node_modules', peer, 'package.json'))).version;
}
fs.writeFileSync(path.join(stage, 'package.json'), JSON.stringify(pkg, null, 2));
for (const dir of ['main', 'renderer', 'icons']) {
  fs.cpSync(path.join(src, 'build', dir), path.join(stage, 'build', dir), { recursive: true });
}
function adjust(file, match, replacement) {
  const dest = path.join(stage, 'build/main', file);
  const code = read(dest);
  const next = code.replace(match, replacement);
  assert.notEqual(next, code, file);
  fs.writeFileSync(dest, next);
}
// Avoid claiming a URL protocol, starting the updater, or using the user's
// database, preferences or themes from an installed copy of massCode.
adjust('index.js', /if \(process\.defaultApp\) \{[\s\S]*?function createWindow\(\)/, 'function createWindow()');
adjust('index.js', '(0, updates_1.checkForUpdates)();', '');
adjust('index.js', 'new electron_1.BrowserWindow({', 'new electron_1.BrowserWindow({ show: !process.send,');
adjust('index.js', 'showFeatureNotice();', 'if (!process.send) showFeatureNotice();');
adjust('ipc/handlers/theme.js', '(0, node_os_1.homedir)()', "electron_1.app.getPath('userData')");
// Preferences are evaluated both in main and in the unsandboxed preload.
// Resolve the same profile in both via the existing electron-store bridge.
const prefs = 'store/module/preferences.js';
adjust(prefs, /\(0, node_os_1\.homedir\)\(\)|electron_1\.app\.getPath\('userData'\)/g, 'profileRoot');
adjust(
  prefs,
  'const storagePath =',
  "const profileRoot = electron_1.app?.getPath('userData') ?? electron_1.ipcRenderer.sendSync('electron-store-get-data').defaultCwd;\nconst storagePath ="
);
adjust('api/index.js', '.listen(port)', ".listen({ port, host: '127.0.0.1' })");
assert.ok(!read(path.join(stage, 'build/main/index.js')).includes('setAsDefaultProtocolClient'));
const runtime = path.join(root, 'native/runtime');
const version = read(path.join(runtime, 'version')).trim();
const nativeOutput = path.join(output, 'native');
const productName = 'massCode-WebView3';
const exe = productName + '.exe';
const buildConfig = {
  ...config,
  appId: 'local.webview3.masscode',
  productName,
  protocols: [],
  electronVersion: version,
  electronDist: runtime,
  npmRebuild: false,
  directories: { output: nativeOutput },
  win: { ...config.win, target: 'dir', signAndEditExecutable: false },
  files: [
    ...config.files,
    '!**/better-sqlite3/{prebuilds,src,deps}/**/*',
    '!**/better-sqlite3/build/Release/obj/**/*',
    '!**/*.{pdb,lib,exp,ipdb,iobj,obj,map}',
    '!**/test_extension.node'
  ],
  asarUnpack: [addon]
};
await builder.build({
  projectDir: stage,
  targets: builder.Platform.WINDOWS.createTarget(['dir'], builder.Arch.x64),
  config: buildConfig
});
const native = path.join(nativeOutput, 'win-unpacked');
const stock = path.join(output, 'stock');
const stockRuntime = path.join(root, 'v47/runtime');
fs.cpSync(stockRuntime, stock, {
  recursive: true,
  filter: (p) => path.basename(p) !== 'default_app.asar'
});
fs.renameSync(path.join(stock, 'electron.exe'), path.join(stock, exe));
for (const item of ['app.asar', 'app.asar.unpacked']) {
  fs.cpSync(path.join(native, 'resources', item), path.join(stock, 'resources', item), { recursive: true });
}
const appHash = hash(path.join(native, 'resources/app.asar'));
const manifest = { revision, exe, appHash, addonHash, images: {} };
for (const [key, image, engine] of [
  ['native', native, runtime],
  ['stock', stock, stockRuntime]
]) {
  assert.equal(hash(path.join(image, 'resources/app.asar.unpacked', addon)), addonHash);
  assert.equal(hash(path.join(image, 'resources/app.asar')), appHash);
  // electron-builder writes the ASAR integrity resource into the native PE.
  // Keep both hashes so a packaged executable isn't confused with the input.
  const inputHash = hash(path.join(engine, 'electron.exe'));
  const exeHash = hash(path.join(image, exe));
  if (key === 'stock') assert.equal(inputHash, exeHash);
  const files = fs.readdirSync(image, { recursive: true, withFileTypes: true }).filter((f) => f.isFile());
  const bytes = files.reduce((n, f) => n + fs.statSync(path.join(f.parentPath, f.name)).size, 0);
  manifest.images[key] = {
    path: path.relative(output, image),
    version: read(path.join(engine, 'version')).trim(),
    bytes,
    inputHash,
    exeHash
  };
}
fs.writeFileSync(path.join(output, 'manifest.json'), JSON.stringify(manifest, null, 2));
console.log(manifest);
