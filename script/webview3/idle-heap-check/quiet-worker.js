// Leaves functions that just became hot, and then nothing runs: V8 compiles
// them to baseline code on another thread, but installs that code only when
// JavaScript runs again. By then the functions have been discarded, and get new
// bytecode that the waiting code does not belong to.
const { parentPort } = require('node:worker_threads');
const body = 's += i % 7; '.repeat(150);
const make = (k) => new Function('n', `let s = ${k}; for (let i = 0; i < n; i++) { ${body} } return s;`);
// Functions are queued for compilation in the 5th and in the 22nd pass
// (--trace-baseline). It has to be the last one.
const passes = [5, 22, 6, 21, 4, 23];
let functions = [];
let round = 0;
parentPort.on('message', () => {
  parentPort.postMessage({ loops: functions.map((f) => f(300)).join() });
  functions = Array.from({ length: 60 }, (_, k) => make(k));
  const count = passes[round++ % passes.length];
  for (let i = 0; i < count; i++) for (const f of functions) f(1);
});
