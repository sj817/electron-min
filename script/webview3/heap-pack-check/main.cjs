// Checks V8's --idle-heap-packing: after the heaps of the main process, a worker
// thread, a page and an isolated world were packed, everything still works,
// whatever comes first.
//
//   electron.exe <this dir> --no-sandbox   (env WV3_OUT=<result.txt>)
//
// Env WV3_CPPHEAP=1 also packs the heap of Blink. Env WV3_PACKING=0 runs the same
// checks without packing, as a control. The app sets the V8 flags itself.
// Env WV3_SANDBOX=1, without --no-sandbox, is for a sandboxed page. That cannot
// write to the trace, so its private memory shows whether it was packed.
// Exits with 0 if everything passed. Takes about 6 minutes.
const { app, BrowserWindow } = require('electron');
const { once } = require('node:events');
const fs = require('node:fs');
const path = require('node:path');
const { setTimeout: sleep } = require('node:timers/promises');
const { Worker } = require('node:worker_threads');

const lines = [];
const log = (line) => { lines.push(line); fs.writeFileSync(process.env.WV3_OUT, lines.join('\n') + '\n'); };
const fail = (what) => (e) => { log(`FAIL ${what} ${e?.stack || e}`); app.exit(2); };
process.on('uncaughtException', fail('uncaught'));
process.on('unhandledRejection', fail('unhandled'));

const packing = !['0', 'none'].includes(process.env.WV3_PACKING);
const cppHeap = process.env.WV3_CPPHEAP === '1';
const sandbox = process.env.WV3_SANDBOX === '1';
const trace = process.env.WV3_OUT + '.trace';
const flags = ['--idle-heap-reduction', packing ? '--idle-heap-packing' : '--no-idle-heap-packing', '--idle-heap-reduction-delay-ms=1500',
  '--idle-heap-reduction-min-kb=0', ...(cppHeap ? ['--idle-cppheap-packing'] : []), '--trace-idle-heap-reduction', `--trace-idle-heap-reduction-file=${trace}`];
// WV3_PACKING=none is for a runtime that does not know the flag.
const used = flags.filter((f) => process.env.WV3_PACKING !== 'none' || !/packing/.test(f));
app.commandLine.appendSwitch('js-flags', used.join(' '));
// V8 runs already in this process, which includes its worker threads. The preset
// has turned the reduction itself on.
for (const flag of used) require('node:v8').setFlagsFromString(flag);
let traced = '';
const events = () => {
  // Another process may be writing to it: use what was there the last time.
  try { traced = fs.readFileSync(trace, 'utf8'); } catch (e) { if (!['ENOENT', 'EBUSY', 'EPERM'].includes(e.code)) throw e; }
  return traced.split('\n').filter(Boolean);
};
const isolateOf = (line) => line.match(/^\[(.*?)\]/)[1];
const isPacked = (line) => /idle heap packing, packed: [1-9]/.test(line);
const privateKB = (pid) => app.getAppMetrics().find((p) => p.pid === pid).memory.privateBytes;
const residentMiB = () => app.getAppMetrics().reduce((sum, p) => sum + p.memory.privateBytes, 0) / 1024;

app.whenReady().then(async () => {
  let failed = 0;
  const result = (ok, text) => { if (!ok) failed++; log(`${ok ? 'PASS' : 'FAIL'} ${text}`); };
  const source = fs.readFileSync(path.join(__dirname, 'checks.js'), 'utf8');
  require('./checks.js');
  const main = globalThis.heapPackChecks('main');
  const worker = new Worker(path.join(__dirname, 'worker.js'));
  worker.on('error', fail('worker'));
  const win = new BrowserWindow({ show: false, webPreferences: { backgroundThrottling: false, sandbox } });
  win.webContents.on('render-process-gone', (_, details) => fail('renderer')(`${details.reason} ${details.exitCode}`));
  await win.loadFile('page.html');
  const inPage = (code) => win.webContents.executeJavaScript(code);
  const inWorld = (code) => win.webContents.executeJavaScriptInIsolatedWorld(1000, [{ code }]);
  await inPage("globalThis.checks = heapPackChecks('page'); 0");
  await inWorld(source + "; globalThis.checks = heapPackChecks('world'); 0");
  const askWorker = async (name) => {
    worker.postMessage(name);
    const [answer] = await once(worker, 'message');
    if (answer.error) throw new Error(answer.error);
    return answer.value;
  };
  const places = {
    main: { names: Object.keys(main), run: (name) => main[name]() },
    worker: { names: Object.keys(main), run: askWorker },
    page: { names: await inPage('Object.keys(checks)'), run: (name) => inPage(`checks.${name}()`) },
    world: { names: await inWorld('Object.keys(checks)'), run: (name) => inWorld(`checks.${name}()`) }
  };
  // Names a check that never ends instead of waiting for it.
  for (const [place, entry] of Object.entries(places)) {
    const { run } = entry;
    entry.run = (name) => Promise.race([run(name), sleep(30000, null, { ref: false }).then(() => { throw new Error(`${place} ${name}: no answer`); })]);
  }
  log(`     ${Object.entries(places).map(([place, { names }]) => `${place}: ${names.length} checks`).join(', ')}`);
  const expected = {};
  for (const [place, { names, run }] of Object.entries(places)) {
    expected[place] = {};
    for (const name of names) expected[place][name] = String(await run(name));
  }

  // Waits until the main process, the worker and the page have packed their
  // heaps since `mark`. Polling often would keep the main process busy.
  const heaps = sandbox ? 2 : 3;
  const saved = [];
  const settle = async (mark) => {
    const until = Date.now() + 60000;
    const page = win.webContents.getOSProcessId();
    const awake = privateKB(page);
    const isolates = () => new Set(events().slice(mark).filter(isPacked).map(isolateOf)).size;
    while (packing && isolates() < heaps && Date.now() < until) await sleep(2500);
    if (!packing) await sleep(6000);
    if (sandbox) {
      await sleep(4000);
      saved.push(awake - privateKB(page));
    }
    return !packing || isolates() >= heaps;
  };
  // WV3_ONLY=timer skips the rounds, to look at the timer with a debugger.
  const rounds = process.env.WV3_ONLY === 'timer' ? 0 : Math.max(...Object.values(places).map(({ names }) => names.length));
  let mark = 0;
  for (let round = 0; round < rounds; round++) {
    const packed = await settle(mark);
    if (!packed) result(false, `round ${round}: a heap was not packed: ${events().slice(mark).join(' / ')}`);
    mark = events().length;
    // A different check comes first in every round; all of the others follow in
    // every third round. All places at once, so that several isolates restore
    // their heaps at the same time.
    const outcome = await Promise.all(Object.entries(places).map(async ([place, { names, run }]) => {
      const wrong = []; const first = names[round % names.length];
      const start = performance.now();
      const got = String(await run(first));
      const ms = performance.now() - start;
      if (got !== expected[place][first]) wrong.push(`${first}: ${got.slice(0, 200)} instead of ${expected[place][first].slice(0, 200)}`);
      for (const name of round % 3 === 2 ? names : ['sparse', 'everything']) {
        const again = String(await run(name));
        if (again !== expected[place][name]) wrong.push(`${name} later: ${again.slice(0, 200)} instead of ${expected[place][name].slice(0, 200)}`);
      }
      return { text: `${place} ${first} ${ms.toFixed(1)} ms`, wrong };
    }));
    const wrong = outcome.flatMap((o) => o.wrong);
    result(!wrong.length, `round ${round}: ${outcome.map((o) => o.text).join(', ')} ${wrong.join('; ')}`);
  }

  if (sandbox) {
    const median = saved.toSorted((a, b) => a - b)[saved.length >> 1];
    result(!packing || median > 500, `sandboxed page: private memory shrinks by ${median} KB (${saved.join(', ')})`);
  }

  // A timer that uses a few objects must not undo the packing again and again.
  if (packing && !sandbox) {
    await inPage("globalThis.ticks = 0; globalThis.timer = setInterval(() => { ticks += checks.sparse().length > 0 ? 1 : 0; }, 300); 0");
    const before = events().length;
    log(`     timer runs in ${win.webContents.getOSProcessId()}`);
    await sleep(45000);
    const page = String(win.webContents.getOSProcessId());
    // Settling takes a few attempts: after each reduction, and once more to leave
    // out what the timer uses. Then it has to stay that way.
    const settled = events().length;
    await sleep(30000);
    // Packing again only what the timer has used takes 2 or 3 ms and is fine.
    const passes = (from, to) => events().slice(from, to).filter((l) => isolateOf(l).startsWith(page + ':') && isPacked(l))
      .map((l) => ({ chunks: Number(l.match(/packed: (\d+) chunks/)[1]), ms: Number(l.match(/([\d.]+) ms/)[1]) }));
    const full = (list) => list.filter(({ ms }) => ms > 10).length;
    const settling = passes(before, settled); const later = passes(settled);
    result(full(later) <= 1 && passes(0).at(-1)?.chunks > 100 && await inPage('ticks') > 150,
      `timer: ${full(settling)} full and ${settling.length - full(settling)} partial passes in 45 s, then ${full(later)} and ${later.length - full(later)} in 30 s, ` +
      `${passes(0).at(-1)?.chunks} chunks packed`);
    await inPage('clearInterval(timer); 0');
  }

  // Teardown while packed: of a worker, of a page, and of the process below.
  await settle(events().length);
  await worker.terminate();
  await win.webContents.loadURL('about:blank');
  await win.loadFile('page.html');
  result(await inPage("typeof heapPackChecks('page').sparse()") === 'string', 'teardown of a worker and a page');
  log(`     private commit ${residentMiB().toFixed(1)} MiB`);
  await sleep(packing ? 12000 : 0);
  for (const line of events().filter((l) => /packing/.test(l)).slice(-40)) log('     ' + line);
  log(failed ? `${failed} FAILED` : 'ALL PASSED');
  // Runs all destructors, unlike app.exit().
  process.exitCode = failed ? 1 : 0;
  app.quit();
}).catch(fail('app'));
