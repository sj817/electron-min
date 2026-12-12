// Reuse Min's own file selection and afterPack fuse policy. Never flip the
// fuses of the shared runtime. electron-builder copies the runtime first.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { createHash, randomUUID } from 'node:crypto';
import fs from 'node:fs';
import { createRequire } from 'node:module';
import path from 'node:path';

const revision = 'ef39979f39a6cc6b578736d951eac7f5aa31db93';
const root = path.resolve('dist/webview3');
const project = path.join(root, 'min-src');
const runtime = fs.realpathSync(process.argv[2] || path.join(root, 'v47/runtime'));
const source = path.join(runtime, 'electron.exe');
const sha = (file) => createHash('sha256').update(fs.readFileSync(file)).digest('hex');
function bytes(dir) {
  return fs.readdirSync(dir, { withFileTypes: true }).reduce((total, entry) => {
    const file = path.join(dir, entry.name);
    assert.ok(!entry.isSymbolicLink(), 'Unexpected link: ' + file);
    return total + (entry.isDirectory() ? bytes(file) : fs.statSync(file).size);
  }, 0);
}
const inputHash = sha(source);
const version = fs.readFileSync(path.join(runtime, 'version'), 'utf8').trim().replace(/^v/, '');
assert.match(version, /^\d+\.\d+\.\d+(?:-[\w.-]+)?$/);
assert.equal(execFileSync('git', ['rev-parse', 'HEAD'], { cwd: project, encoding: 'utf8' }).trim(), revision);
for (const file of ['main.build.js', 'dist/bundle.js', 'dist/preload.js', 'dist/bundle.css']) {
  assert.ok(fs.statSync(path.join(project, file)).size > 0);
}
const output = fs.mkdtempSync(path.join(root, 'min-package-'));
const recipe = path.join(project, 'scripts/createPackage.js');
const require = createRequire(recipe);
const generated = path.join(project, 'scripts', 'webview3-' + randomUUID() + '.cjs');
const config = {
  electronDist: runtime,
  electronVersion: version,
  directories: { output, buildResources: 'resources' }
};
const original = fs.readFileSync(recipe, 'utf8');
const modified = original.replace(
  'config: options',
  'config: { ...options, ...' + JSON.stringify(config) + ', win: { ...options.win, signAndEditExecutable: false } }'
);
assert.notEqual(modified, original);
process.chdir(project);
fs.writeFileSync(generated, modified, { flag: 'wx' });
try {
  await require(generated)('win32', { arch: require('electron-builder').Arch.x64 });
} finally {
  fs.unlinkSync(generated);
  assert.equal(sha(source), inputHash, 'Runtime source was modified');
}
const image = path.join(output, 'win-unpacked');
const exe = path.join(image, 'Min.exe');
const { getCurrentFuseWire, FuseV1Options } = require('@electron/fuses');
const fuses = await getCurrentFuseWire(exe);
assert.equal(fuses[FuseV1Options.GrantFileProtocolExtraPrivileges], 0x30);
assert.equal(sha(path.join(image, 'resources/app/main.build.js')), sha(path.join(project, 'main.build.js')));
const manifest = {
  revision,
  version,
  imageBytes: bytes(image),
  appBytes: bytes(path.join(image, 'resources/app')),
  inputHash,
  imageHash: sha(exe),
  lockHash: sha(path.join(project, 'package-lock.json')),
  mainHash: sha(path.join(project, 'main.build.js'))
};
fs.writeFileSync(path.join(output, 'manifest.json'), JSON.stringify(manifest, null, 2));
console.log(image);
