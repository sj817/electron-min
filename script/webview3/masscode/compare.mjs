// Reuse one compiled application on three private, unmodified engine copies.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';

const root = path.resolve('dist/webview3');
const prior = path.resolve(process.argv[2]);
const { revision, exe, appHash, addonHash } = JSON.parse(fs.readFileSync(path.join(prior, 'manifest.json')));
assert.equal(exe, 'massCode-WebView3.exe');
const appDir = path.join(prior, 'stock/resources');
const addon = 'app.asar.unpacked/node_modules/better-sqlite3/build/Release/better_sqlite3.node';
const sha = (file) => createHash('sha256').update(fs.readFileSync(file)).digest('hex');
assert.equal(sha(path.join(appDir, 'app.asar')), appHash);
assert.equal(sha(path.join(appDir, addon)), addonHash);
const output = fs.mkdtempSync(path.join(root, 'masscode-'));
const images = {};
for (const [key, folder] of [
  ['native', process.argv[3] || 'Release-x64'],
  ['testing', process.argv[4] || (process.argv[3] ? 'Release-x64' : 'native')],
  ['stock', 'v47']
]) {
  const source = path.join(root, folder, 'runtime');
  const image = path.join(output, key);
  const resources = path.join(image, 'resources');
  fs.cpSync(source, image, { recursive: true, filter: (p) => path.basename(p) !== 'default_app.asar' });
  fs.renameSync(path.join(image, 'electron.exe'), path.join(image, exe));
  for (const file of ['app.asar', 'app.asar.unpacked']) {
    fs.cpSync(path.join(appDir, file), path.join(resources, file), { recursive: true });
  }
  assert.equal(sha(path.join(resources, 'app.asar')), appHash);
  assert.equal(sha(path.join(resources, addon)), addonHash);
  const inputHash = sha(path.join(source, 'electron.exe'));
  const exeHash = sha(path.join(image, exe));
  assert.equal(exeHash, inputHash);
  const files = fs.readdirSync(image, { recursive: true, withFileTypes: true }).filter((f) => f.isFile());
  const bytes = files.reduce((total, file) => total + fs.statSync(path.join(file.parentPath, file.name)).size, 0);
  const version = fs.readFileSync(path.join(image, 'version'), 'utf8').trim();
  images[key] = { path: key, version, bytes, inputHash, exeHash };
}
assert.equal(new Set(Object.values(images).map((image) => image.exeHash)).size, 3);
fs.writeFileSync(
  path.join(output, 'manifest.json'),
  JSON.stringify({ revision, exe, appHash, addonHash, images }, null, 2)
);
console.log(output);
