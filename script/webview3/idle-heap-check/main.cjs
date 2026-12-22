// Checks V8's --idle-heap-reduction: code that was discarded while the process
// was idle compiles again and behaves the same, in the main process, a vm
// context, a worker thread, a page and an isolated world.
//
//   electron.exe <this dir> --no-sandbox   (env WV3_OUT=<result.txt>)
//
// The app sets the V8 flags itself. --no-sandbox lets the renderer append to
// the trace file. Exits with 0 if everything passed.
const { app, BrowserWindow } = require('electron');
const { once } = require('node:events');
const fs = require('node:fs');
const path = require('node:path');
const { setTimeout: sleep } = require('node:timers/promises');
const vm = require('node:vm');
const { Worker } = require('node:worker_threads');

const lines = [];
const log = (line) => { lines.push(line); fs.writeFileSync(process.env.WV3_OUT, lines.join('\n') + '\n'); };
const fail = (what) => (e) => { log(`FAIL ${what} ${e?.stack || e}`); app.exit(2); };
process.on('uncaughtException', fail('uncaught'));
process.on('unhandledRejection', fail('unhandled'));

const trace = process.env.WV3_OUT + '.trace';
const { JS_FLAGS = '--idle-heap-reduction --idle-heap-reduction-delay-ms=1500 --idle-heap-reduction-min-kb=0' } = process.env;
app.commandLine.appendSwitch('js-flags', `${JS_FLAGS} --trace-idle-heap-reduction --trace-idle-heap-reduction-file=${trace}`);
require('node:v8').setFlagsFromString('--trace-idle-heap-reduction');
require('node:v8').setFlagsFromString(`--trace-idle-heap-reduction-file=${trace}`);
require('node:v8').setFlagsFromString('--idle-heap-reduction-delay-ms=1500');
require('node:v8').setFlagsFromString('--idle-heap-reduction-min-kb=0');
let traced = '';
const reductions = () => {
  // Another process may be writing to it: use what was there the last time.
  try { traced = fs.readFileSync(trace, 'utf8'); } catch (e) { if (!['ENOENT', 'EBUSY', 'EPERM'].includes(e.code)) throw e; }
  return traced.split('\n').filter(Boolean);
};

app.whenReady().then(async () => {
  const source = fs.readFileSync(path.join(__dirname, 'cases.js'), 'utf8');
  require('./cases.js');
  const context = vm.createContext({ WebAssembly, console, setInterval });
  vm.runInContext(source, context, { filename: 'cases.js' });
  const worker = new Worker(path.join(__dirname, 'worker.js'));
  const quiet = new Worker(path.join(__dirname, 'quiet-worker.js'));
  const ask = async (w) => { w.postMessage(0); return (await once(w, 'message'))[0]; };
  const win = new BrowserWindow({ show: false, webPreferences: { backgroundThrottling: false } });
  await win.loadFile('page.html');
  await win.webContents.executeJavaScriptInIsolatedWorld(1000, [{ code: source + '; globalThis.run = idleHeapCases(); 0' }]);
  const places = {
    main: globalThis.idleHeapCases(),
    vm: vm.runInContext('idleHeapCases()', context),
    worker: () => ask(worker),
    'quiet worker': () => ask(quiet),
    page: () => win.webContents.executeJavaScript('run()'),
    'isolated world': () => win.webContents.executeJavaScriptInIsolatedWorld(1000, [{ code: 'run()' }])
  };
  await ask(quiet);
  const expected = {};
  for (const [place, run] of Object.entries(places)) expected[place] = await run();
  // The cases must agree everywhere, apart from stack traces.
  for (const [name, value] of Object.entries(expected.main)) {
    if (name !== 'errors') for (const place in places) if (place !== 'quiet worker' && expected[place][name] !== value) throw new Error(`${place} ${name}: ${expected[place][name]} instead of ${value}`);
  }

  let failed = 0;
  // A crash here takes the whole process down (exit code 0xffff7003).
  log('     timers after an idle period: started');
  const timers = Array.from({ length: 60 }, (_, k) => new Worker(path.join(__dirname, 'timer-worker.js'), { workerData: k + 1 }));
  const sums = await Promise.all(timers.map(async (w) => { const [sum] = await once(w, 'message'); await w.terminate(); return sum; }));
  const wrong = sums.filter((sum) => sum !== 400 * 399 / 2).length;
  failed += wrong;
  log(`${wrong ? 'FAIL' : 'PASS'} timers after an idle period: ${sums.length} workers, ${wrong} wrong`);
  const rounds = Number(process.env.WV3_ROUNDS || 6);
  for (let round = 1; round <= rounds; round++) {
    // In the first round, an isolate may have been idle long enough already.
    const before = round === 1 ? 0 : reductions().length;
    const until = Date.now() + 60000;
    // Main process, two workers and the renderer. Polling often would keep the
    // main process from being idle.
    const isolates = () => new Set(reductions().slice(before).filter((l) => / discarded [1-9]/.test(l)).map((l) => l.split(' ')[0])).size;
    while (isolates() < 4 && Date.now() < until) await sleep(2000);
    if (isolates() < 4) { failed++; log(`FAIL round ${round}: only ${isolates()} of 4 isolates discarded code. ${reductions().length - before} reductions`); }
    for (const [place, run] of Object.entries(places)) {
      const start = performance.now();
      const got = await run();
      const ms = performance.now() - start;
      const wrong = Object.keys(expected[place]).filter((name) => got[name] !== expected[place][name]);
      failed += wrong.length;
      log(`${wrong.length ? 'FAIL' : 'PASS'} round ${round} ${place}: ${Object.keys(got).length} cases, ${ms.toFixed(0)} ms ${wrong.map((name) => `${name}: ${got[name]} instead of ${expected[place][name]}`).join('; ')}`);
    }
  }
  for (const line of reductions()) log('     ' + line);
  log(failed ? `${failed} FAILED` : 'ALL PASSED');
  app.exit(failed ? 1 : 0);
}).catch(fail('app'));
