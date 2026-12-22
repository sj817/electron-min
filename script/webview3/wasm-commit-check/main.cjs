// Checks V8's --wasm-lazy-commit: large WebAssembly memories are committed on
// first access, nothing observable changes, and system calls that are given
// pointers into such a memory still work.
//
//   electron.exe <this dir> --js-flags=--wasm-lazy-commit     (env WV3_OUT=<result.txt>)
//   electron.exe <this dir> --js-flags=--no-wasm-lazy-commit  (and WV3_EXPECT=eager)
//
// The second run checks the same behaviour without the flag, for comparison of
// the commit and throughput figures. Exits with 0 if everything passed. Needs
// about 5 GiB of free commit.
const { app, BrowserWindow, ipcMain } = require('electron');
const fs = require('node:fs');
const http = require('node:http');
const net = require('node:net');
const os = require('node:os');
const path = require('node:path');
const { once } = require('node:events');
const { Worker } = require('node:worker_threads');
require('./module.js');
require('./checks.js');

// Release builds have no console.
const lines = [];
const log = (line) => { lines.push(line); fs.writeFileSync(process.env.WV3_OUT, lines.join('\n') + '\n'); };
const fail = (what) => (e) => { log(`FAIL ${what} ${e?.stack || e}`); app.exit(2); };
process.on('uncaughtException', fail('uncaught'));
process.on('unhandledRejection', fail('unhandled'));

const lazy = process.env.WV3_EXPECT !== 'eager';
const commit = (pid) => app.getAppMetrics().find((p) => p.pid === pid).memory.privateBytes / 1024;

const worker = (messages) => Promise.all(messages.map(async (message) => {
  const w = new Worker(path.join(__dirname, 'worker.js'));
  w.postMessage(message);
  const [{ result }] = await once(w, 'message');
  await w.terminate();
  return result;
}));

// The kernel accesses memory that was never touched.
const temp = path.join(os.tmpdir(), `wasm-commit-check-${process.pid}`);
const files = ['files', async ({ create, assert, same, small, MiB }) => {
  const { heap, start } = create();
  const n = 300000;
  const fd = fs.openSync(temp, 'w+');
  try {
    same(fs.writeSync(fd, heap.subarray(10 * MiB, 10 * MiB + n), 0, n, 0), n, 'writeSync');
    fs.writeSync(fd, 'end', n - 3);
    same(fs.readSync(fd, heap.subarray(33 * MiB - 1000, 34 * MiB), 0, n, 0), n, 'readSync');
    same(Buffer.from(heap.slice(33 * MiB - 1000 + n - 3, 33 * MiB - 1000 + n)).toString(), 'end', 'contents');
    const note = small(start, 16, 'views');
    // The whole memory with an offset, as emscripten does. This commits everything.
    same(fs.readSync(fd, heap, 120 * MiB, n, 0), n, 'readSync into the whole memory');
    same(heap[120 * MiB + n - 1], 'd'.charCodeAt(0), 'contents');
    const other = create().heap;
    const { bytesRead } = await new Promise((resolve, reject) => fs.read(fd, other, 80 * MiB, n, 0, (e, bytesRead) => e ? reject(e) : resolve({ bytesRead })));
    same(bytesRead, n, 'read');
    same(other[80 * MiB + n - 1], 'd'.charCodeAt(0), 'contents');
    const handle = await fs.promises.open(temp);
    same((await handle.read(create().heap.subarray(5 * MiB, 6 * MiB), 0, n, 0)).bytesRead, n, 'promises read');
    await handle.close();
    assert(!small(start, Infinity, '').includes('NaN'), 'commit');
    return note;
  } finally {
    fs.closeSync(fd);
    fs.unlinkSync(temp);
  }
}];

const sockets = ['sockets', async ({ create, same, small, MiB }) => {
  const { heap, start } = create();
  const n = 1000000;
  const echo = net.createServer((s) => s.pipe(s)).listen(0, '127.0.0.1');
  await once(echo, 'listening');
  const out = heap.subarray(40 * MiB, 40 * MiB + n);
  // Received straight into the memory, at a new place every time.
  let received = 0;
  let sum = 0;
  let place = 60;
  const socket = net.connect({
    port: echo.address().port,
    host: '127.0.0.1',
    onread: {
      buffer: () => heap.subarray(place * MiB, place * MiB + 30000),
      callback: (count, buffer) => {
        received += count;
        for (let i = 0; i < count; i++) sum += buffer[i];
        place = 60 + (place - 59) % 80;
        if (received === n) socket.end();
        return true;
      }
    }
  });
  await once(socket, 'connect');
  heap[40 * MiB + n - 1] = 5;
  socket.write(out);
  await once(socket, 'close');
  echo.close();
  same(received, n, 'received');
  same(sum, 5, 'contents');
  return small(start, Infinity, 'views');
}];

const inPage = async () => {
  const types = { '.html': 'text/html', '.js': 'text/javascript' };
  const server = http.createServer((request, response) => {
    const file = path.join(__dirname, path.basename(request.url));
    if (!fs.existsSync(file)) return response.writeHead(404).end();
    // Shared memory needs cross-origin isolation.
    response.writeHead(200, {
      'content-type': types[path.extname(file)],
      'cross-origin-opener-policy': 'same-origin',
      'cross-origin-embedder-policy': 'require-corp'
    }).end(fs.readFileSync(file));
  }).listen(0, '127.0.0.1');
  await once(server, 'listening');
  const window = new BrowserWindow({ show: false, webPreferences: { preload: path.join(__dirname, 'preload.cjs'), backgroundThrottling: false } });
  window.webContents.on('render-process-gone', (_, details) => { log(`FAIL page: renderer ${JSON.stringify(details)}`); app.exit(1); });
  window.webContents.on('console-message', ({ message }) => { if (/^(PASS|FAIL) /.test(message)) log(message); });
  await window.loadURL(`http://127.0.0.1:${server.address().port}/page.html`);
  const run = async (lazy) => {
    const worker = (messages) => Promise.all(messages.map((message) => new Promise((resolve, reject) => {
      const w = new Worker('worker.js');
      w.onmessage = ({ data }) => { w.terminate(); resolve(data.result); };
      w.onerror = (e) => reject(new Error(e.message));
      w.postMessage(message);
    })));
    const extra = [['file system access handle', async () => {
      const [result] = await worker([{ job: 'opfs', options: { initial: 2400, maximum: 2560 } }]);
      if (typeof result === 'string' && result.startsWith('skipped')) return result;
      if (result !== true) throw new Error(result);
    }]];
    return wv3Checks({ name: 'page', lazy, commit: () => wv3.commit(), worker, extra }, (line) => console.log(line));
  };
  return window.webContents.executeJavaScript(`(${run})(${lazy})`);
};

app.on('window-all-closed', () => {});
ipcMain.on('commit', (event) => { event.returnValue = commit(event.sender.getOSProcessId()); });
app.whenReady().then(async () => {
  log(`expecting ${lazy ? 'lazy' : 'eager'} commit, js-flags "${app.commandLine.getSwitchValue('js-flags')}"`);
  // First, while the main process does not hold several GiB yet.
  let failed = await inPage();
  failed += await wv3Checks({ name: 'main', lazy, commit: () => commit(process.pid), worker, extra: [files, sockets] }, log);
  log(failed ? `${failed} failed` : 'all passed');
  app.exit(failed ? 1 : 0);
});
