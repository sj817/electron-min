// Child processes that run Node.js, and the V8 read-only heap mapped from
// v8_read_only_heap.bin.
//
//   electron.exe <this dir>   (env WV3_OUT=<result.txt>)
const { app, BrowserWindow, utilityProcess } = require('electron');
const { execFileSync, fork } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');

const lines = [];
const log = (line) => { lines.push(line); fs.writeFileSync(process.env.WV3_OUT, lines.join('\n') + '\n'); };
const child = path.join(__dirname, 'child.js');
const expected = JSON.stringify({ double: 42, fromWorker: [2, 4, 6], line: true, real: true, url: true });
const talk = (proc, post) => new Promise((resolve, reject) => {
  const timer = setTimeout(() => reject(new Error('no answer in 20 s')), 20000);
  proc.on('message', (m) => { clearTimeout(timer); resolve(JSON.stringify(m)); });
  proc.on('exit', (code) => reject(new Error(`exit code ${code}`)));
  post(21);
});
const same = (got, want) => { if (got !== want) throw new Error(`${got} instead of ${want}`); };

const checks = {
  'run as node': () => same(execFileSync(process.execPath, ['-e', 'console.log(1 + 1, process.versions.electron)'],
    { env: { ...process.env, ELECTRON_RUN_AS_NODE: '1' }, encoding: 'utf8' }).trim(), `2 ${process.versions.electron}`),
  'run as node, exit code and stderr': () => {
    try {
      execFileSync(process.execPath, ['-e', 'throw new Error("boom")'], { env: { ...process.env, ELECTRON_RUN_AS_NODE: '1' }, encoding: 'utf8', stdio: 'pipe' });
    } catch (e) { if (e.status === 1 && /Error: boom/.test(e.stderr) && /\[eval\]:1/.test(e.stderr)) return; throw new Error(`status ${e.status}: ${e.stderr}`); }
    throw new Error('did not fail');
  },
  fork: async () => { const c = fork(child); same(await talk(c, (n) => c.send(n)), expected); c.removeAllListeners('exit'); c.kill(); },
  utilityProcess: async () => { const c = utilityProcess.fork(child); same(await talk(c, (n) => c.postMessage(n)), expected); c.removeAllListeners('exit'); c.kill(); },
  'two windows': async () => {
    for (let i = 0; i < 2; i++) {
      const win = new BrowserWindow({ show: false });
      await win.loadURL('data:text/html,ok');
      same(await win.webContents.executeJavaScript('[document.body.textContent, [3, 1, 2].sort().join(), new Intl.NumberFormat("de").format(1234.5)].join()'), 'ok,1,2,3,1.234,5');
    }
  }
};
app.whenReady().then(async () => {
  let failed = 0;
  for (const [name, check] of Object.entries(checks)) {
    try { await check(); log(`PASS ${name}`); } catch (e) { failed++; log(`FAIL ${name}: ${e.message.slice(0, 500)}`); }
  }
  log(failed ? `${failed} FAILED` : 'ALL PASSED');
  // Through the normal way out, which takes V8 down.
  process.exitCode = failed ? 1 : 0;
  app.quit();
});
app.on('will-quit', () => log('will-quit'));
