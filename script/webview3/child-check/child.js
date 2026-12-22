// The same file for fork(), ELECTRON_RUN_AS_NODE and utilityProcess.
const path = require('node:path');
const fs = require('node:fs');
const { fileURLToPath, pathToFileURL } = require('node:url');
const { Worker } = require('node:worker_threads');
const port = process.parentPort ?? process;
const send = (m) => process.parentPort ? process.parentPort.postMessage(m) : process.send(m);
port.on('message', async (e) => {
  const n = e.data ?? e;
  const worker = new Worker('require("node:worker_threads").parentPort.postMessage([1, 2, 3].map((x) => x * 2))', { eval: true });
  const fromWorker = await new Promise((resolve, reject) => { worker.on('message', resolve); worker.on('error', reject); });
  let stack;
  try { null.x; } catch (error) { stack = error.stack.split('\n')[1]; }
  send({
    double: n * 2, fromWorker, line: /child\.js:13:/.test(stack),
    real: fs.realpathSync(__filename) === fs.realpathSync(path.join(__dirname, '..', path.basename(__dirname), 'child.js')),
    url: fileURLToPath(pathToFileURL(__filename)) === __filename
  });
});
