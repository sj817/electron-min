import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';

const count = Number(process.argv[2]);
const images = process.argv.slice(3);
assert.ok(Number.isSafeInteger(count) && count > 0 && images.length > 0);
if (process.env.WV3_NATIVE_INDEX !== undefined) {
  assert.ok(
    images.some((_, i) => String(i) === process.env.WV3_NATIVE_INDEX),
    'Missing native image'
  );
}
const root = fs.mkdtempSync(path.resolve('dist/webview3/min-bench-'));
console.log(root);
const variants = images.map((source, index) => {
  const image = path.join(root, String(index));
  assert.ok(fs.existsSync(path.join(source, 'Min.exe')));
  const build = JSON.parse(fs.readFileSync(path.resolve(source, '../manifest.json'), 'utf8'));
  fs.cpSync(source, image, { recursive: true, errorOnExist: true, force: false });
  const main = path.join(image, 'resources/app/main.build.js');
  const code = fs.readFileSync(main, 'utf8');
  const hidden = code.replace('new BaseWindow({', 'new BaseWindow({ show: false,');
  assert.notEqual(hidden, code);
  fs.writeFileSync(main, hidden + '\n;require("./wv3-probe.cjs");\n');
  fs.copyFileSync(path.join(import.meta.dirname, 'probe.cjs'), path.join(path.dirname(main), 'wv3-probe.cjs'));
  return { source, image, index, build, results: [] };
});
assert.ok(
  variants.every(
    (v) => v.build.mainHash === variants[0].build.mainHash && v.build.lockHash === variants[0].build.lockHash
  )
);

async function sample({ image, index, results }) {
  const profile = fs.mkdtempSync(path.join(root, 'profile-'));
  // Use Min's empty-session startup path instead of fetching its online tour.
  fs.writeFileSync(path.join(profile, 'sessionRestore.json'), JSON.stringify({ version: 2, state: { tasks: [] } }));
  fs.writeFileSync(
    path.join(profile, 'windowBounds.json'),
    JSON.stringify({ width: 1000, height: 700, x: 0, y: 0, maximized: false })
  );
  const env = { ...process.env, WV3_REQUIRE_NATIVE: process.env.WV3_NATIVE_INDEX === String(index) ? '1' : '0' };
  delete env.ELECTRON_RUN_AS_NODE;
  const start = Date.now();
  const child = spawn(
    path.join(image, 'Min.exe'),
    ['--user-data-dir=' + profile, '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1', '--no-proxy-server'],
    { cwd: image, env, stdio: ['ignore', 'inherit', 'inherit', 'ipc'], windowsHide: true }
  );
  let message;
  child.once('message', (value) => {
    message = value;
  });
  const timer = setTimeout(() => child.kill(), 60000);
  try {
    const code = await new Promise((resolve, reject) => {
      child.once('error', reject);
      child.once('exit', resolve);
    });
    if (message?.error) throw new Error(message.error);
    assert.equal(code, 0);
    const { readyAt, firstTabAt, ...rest } = message.data;
    assert.equal(rest.electron, variants[index].build.version);
    const row = { readyMs: readyAt - start, firstTabMs: firstTabAt - start, ...rest };
    results.push(row);
    console.log(index, results.length, row);
  } finally {
    clearTimeout(timer);
  }
}

for (let i = 0; i < count; i++) {
  for (const variant of i % 2 ? [...variants].reverse() : variants) {
    await sample(variant);
    fs.writeFileSync(path.join(root, 'report.json'), JSON.stringify(variants, null, 2));
  }
}

for (const variant of variants) {
  const median = (name) => {
    const sorted = variant.results.map((row) => row[name]).sort((a, b) => a - b);
    return (sorted[Math.floor(count / 2)] + sorted[Math.floor((count - 1) / 2)]) / 2;
  };
  variant.medians = Object.fromEntries(
    ['readyMs', 'firstTabMs', 'switchMs', 'privateKiB', 'processes'].map((key) => [key, median(key)])
  );
  console.log(variant.build.version, variant.medians);
}
fs.writeFileSync(path.join(root, 'report.json'), JSON.stringify(variants, null, 2));
