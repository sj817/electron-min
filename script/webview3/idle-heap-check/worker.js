const { parentPort } = require('node:worker_threads');
require('./cases.js');
const run = globalThis.idleHeapCases();
parentPort.on('message', async () => parentPort.postMessage(await run()));
