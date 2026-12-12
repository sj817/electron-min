import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import fs from 'node:fs';
import path from 'node:path';
import { setTimeout as wait } from 'node:timers/promises';

const binary = path.resolve(process.argv[2] || 'dist/webview3/v47/runtime/electron.exe');
const count = Number(process.argv[3] || 5);
assert.ok(Number.isInteger(count) && count > 0 && fs.existsSync(binary));
const root = fs.mkdtempSync(path.resolve('dist/webview3/host-'));
const children = new Set();
const ids = ['one', 'two', 'three'];
let seq = 0;
let versions;

function receive(child) {
  return new Promise((resolve, reject) => {
    const clear = () => {
      clearTimeout(timer);
      child.off('exit', exit);
      child.off('error', fail);
      child.off('message', message);
    };
    const fail = (err) => {
      clear();
      reject(err);
    };
    const exit = (code) => fail(new Error('Unexpected Electron exit ' + code));
    const message = ({ data, error }) => {
      clear();
      if (error) reject(new Error(error));
      else resolve(data);
    };
    const timer = setTimeout(() => fail(new Error('Host timeout')), 30000);
    child.once('exit', exit);
    child.once('error', fail);
    child.once('message', message);
  });
}

async function start() {
  const profile = path.join(root, String(++seq));
  const env = { ...process.env };
  delete env.ELECTRON_RUN_AS_NODE;
  const child = spawn(binary, ['--user-data-dir=' + profile, path.join(import.meta.dirname, 'host-test/check.cjs')], {
    stdio: ['ignore', 'inherit', 'inherit', 'ipc'],
    env,
    windowsHide: true
  });
  children.add(child);
  child.once('exit', () => children.delete(child));
  versions = await receive(child);
  return (op, id) => {
    const response = receive(child);
    child.send({ op, id });
    return response;
  };
}

async function stop() {
  await Promise.all(
    [...children].map(async (child) => {
      const done = once(child, 'exit');
      const timeout = setTimeout(() => child.kill(), 5000);
      try {
        if (child.connected) child.send({ op: 'exit' });
        else child.kill();
        await done;
      } finally {
        clearTimeout(timeout);
      }
    })
  );
}

async function sample(shared) {
  const clients = [];
  const openMs = [];
  const renderers = new Set();
  for (const id of ids) {
    const t = performance.now();
    if (!shared || !clients.length) clients.push(await start());
    const view = await clients.at(-1)('open', id);
    openMs.push(performance.now() - t);
    assert.equal(view.data.previous, null);
    renderers.add(view.pid);
  }
  assert.equal(renderers.size, ids.length);
  await wait(800);
  const metrics = (await Promise.all(clients.map((client) => client('metrics')))).flat();
  assert.equal(new Set(metrics.map((m) => m.pid)).size, metrics.length);
  assert.equal(metrics.filter((m) => m.type === 'Browser').length, clients.length);
  assert.ok(metrics.every((m) => m.privateKiB > 0));
  const privateKiB = metrics.reduce((sum, m) => sum + m.privateKiB, 0);
  await stop();
  return { privateKiB, openMs, processes: metrics.length, metrics };
}

const median = (values) => {
  const sorted = [...values].sort((a, b) => a - b);
  return (sorted[Math.floor(values.length / 2)] + sorted[Math.floor((values.length - 1) / 2)]) / 2;
};
try {
  const client = await start();
  console.log(versions);
  const lifecycle = await client('lifecycle');
  if (process.env.WV3_REQUIRE_NATIVE === '1') assert.equal(lifecycle.backend, 'native');
  console.log(lifecycle);
  await stop();
  const readback = await (await start())('readback');
  await stop();
  const samples = { independent: [], shared: [] };
  for (let i = 0; i < count; i++) {
    for (const key of i % 2 ? ['shared', 'independent'] : ['independent', 'shared']) {
      const row = await sample(key === 'shared');
      samples[key].push(row);
      console.log(i + 1, key, row.privateKiB, row.processes);
    }
  }
  const summary = {
    ...versions,
    count,
    backend: lifecycle.backend,
    resumeMs: median(lifecycle.warm),
    recreateMs: median(lifecycle.reload),
    resumeReadbackMs: median(readback.warm),
    recreateReadbackMs: median(readback.reload)
  };
  for (const [key, rows] of Object.entries(samples)) {
    summary[key] = {
      privateKiB: median(rows.map((r) => r.privateKiB)),
      processes: median(rows.map((r) => r.processes)),
      firstMs: median(rows.map((r) => r.openMs[0])),
      additionalMs: median(rows.flatMap((r) => r.openMs.slice(1)))
    };
  }
  console.log(summary);
  const output = path.join(root, 'benchmark.json');
  fs.writeFileSync(output, JSON.stringify({ summary, lifecycle, readback, samples }, null, 2));
  console.log(output);
} finally {
  await stop();
}
