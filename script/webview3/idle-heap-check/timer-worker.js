// The first JavaScript that runs after an idle period is Node's timer entry
// point, whose baseline code may have been compiled just before and still be
// waiting to be installed. main.cjs starts many of these, so that one ends its
// burst of timers right when that happens.
const { parentPort, workerData } = require('node:worker_threads');
// Many lists that are due at once: the entry point loops over them.
let sum = 0;
for (let i = 0; i < 400; i++) setTimeout(() => { sum += i; }, 7000 + i);
// Blocks past the due times, so that all lists expire in one call.
setTimeout(() => Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 500), 6999);
setTimeout(() => parentPort.postMessage(sum), 8000);
let left = workerData;
const next = () => { if (left-- > 0) setTimeout(next, 1); };
next();
