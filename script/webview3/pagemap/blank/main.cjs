// Minimal blank-window app for page-level memory analysis.
// WV3_PAGEMAP_READY: file to write {pids} into once the page settled.
// WV3_PAGEMAP_SHOW=1 shows the window; WV3_PAGEMAP_SETTLE seconds to wait (default 5).
const { app, BrowserWindow } = require('electron');
const fs = require('node:fs');
const path = require('node:path');

const ready = process.env.WV3_PAGEMAP_READY;
app.setPath('userData', path.join(path.dirname(ready), 'user-data'));

// WV3_PAGEMAP_ASAR=<archive>: make Electron parse (and cache) that archive's
// header in the main process, to measure what a parsed ASAR header costs.
if (process.env.WV3_PAGEMAP_ASAR) fs.readdirSync(process.env.WV3_PAGEMAP_ASAR);

app.whenReady().then(async () => {
  const win = new BrowserWindow({
    show: process.env.WV3_PAGEMAP_SHOW === '1',
    width: 900,
    height: 700,
    webPreferences: { sandbox: true, contextIsolation: true, backgroundThrottling: false }
  });
  await win.loadURL('about:blank');
  await new Promise((resolve) => setTimeout(resolve, 1000 * (Number(process.env.WV3_PAGEMAP_SETTLE) || 5)));
  const processes = app.getAppMetrics().map(({ pid, type, serviceName }) => ({ pid, type, serviceName }));
  fs.writeFileSync(ready + '.tmp', JSON.stringify({
    processes,
    renderer: win.webContents.getOSProcessId(),
    electron: process.versions.electron,
    argv: process.argv
  }));
  if (process.env.WV3_PAGEMAP_GC && typeof global.gc === 'function') {
    // Needs --js-flags=--expose-gc. Repeated full GCs age and flush bytecode.
    for (let i = 0; i < Number(process.env.WV3_PAGEMAP_GC); i++) {
      global.gc();
      await new Promise((resolve) => setTimeout(resolve, 100));
    }
    await win.webContents.executeJavaScript('typeof gc === "function" && [1,2,3,4,5,6,7,8].forEach(() => gc()); 0');
  }
  if (process.env.WV3_PAGEMAP_V8 === '1') {
    // Main-process V8 breakdown, written before ready so run.py sees it.
    const v8 = require('node:v8');
    fs.writeFileSync(path.join(path.dirname(ready), 'v8-main.json'), JSON.stringify({
      heap: v8.getHeapStatistics(),
      spaces: v8.getHeapSpaceStatistics(),
      code: v8.getHeapCodeStatistics(),
      memoryUsage: process.memoryUsage(),
      moduleLoadList: process.moduleLoadList
    }));
    v8.writeHeapSnapshot(path.join(path.dirname(ready), 'main.heapsnapshot'));
  }
  fs.renameSync(ready + '.tmp', ready);
  if (process.env.WV3_PAGEMAP_CALIBRATE === '1') calibrate(win.webContents);
});

// Calibration: run.py drops `<ready>.go-N` holding a step name; we allocate a
// known kind of memory, settle, and answer with `<ready>.done-N`.
const keep = [];
const steps = {
  'main-js': async () => { const a = []; for (let i = 0; i < 1e6; i++) a.push({ i, s: 'm' + i }); keep.push(a); },
  'main-buffer': async () => { keep.push(Buffer.alloc(64 << 20, 1)); },
  'renderer-js': (wc) => wc.executeJavaScript('window.k1=[];for(let i=0;i<1e6;i++)k1.push({i,s:"r"+i});0'),
  'renderer-arraybuffer': (wc) => wc.executeJavaScript('window.k2=new Uint8Array(64<<20).fill(1);0'),
  'renderer-dom': (wc) => wc.executeJavaScript(
    'for(let i=0;i<50000;i++){const d=document.createElement("div");d.textContent="n"+i;document.body.appendChild(d)};0')
};
function calibrate (wc) {
  let n = 0;
  setInterval(async () => {
    const go = `${ready}.go-${n}`;
    if (!fs.existsSync(go)) return;
    const step = fs.readFileSync(go, 'utf8').trim();
    n++;
    await steps[step](wc);
    await new Promise((resolve) => setTimeout(resolve, 2000));
    fs.writeFileSync(go.replace('.go-', '.done-'), step);
  }, 200);
}
