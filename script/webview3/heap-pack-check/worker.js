// A worker whose isolate packs its own heap while the main thread uses its heap.
const { parentPort } = require('node:worker_threads');
require('./checks.js');
const checks = globalThis.heapPackChecks('worker');
parentPort.on('message', async (name) => {
  try { parentPort.postMessage({ value: await checks[name]() }); } catch (e) { parentPort.postMessage({ error: String(e?.stack || e) }); }
});
