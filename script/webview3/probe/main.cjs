const { app, BrowserWindow, ipcMain } = require('electron');
const fs = require('node:fs');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const exposeTable = require('./read-table.cjs');
const report = process.env.WV3_REPORT;
const start = Number(process.env.WV3_START) || Date.now();
let win;

function finish (data, code = 0) {
  if (!report) {
    if (code) {
      console.error(data.error);
      app.exit(code);
    }
    return;
  }
  fs.writeFileSync(report + '.tmp', JSON.stringify(data));
  fs.renameSync(report + '.tmp', report);
  app.exit(code);
}

process.on('uncaughtException', e => finish({ error: e.stack }, 1));
process.on('unhandledRejection', e => finish({ error: e.stack }, 1));
if (report) setTimeout(() => finish({ error: 'timeout' }, 1), 30000);
app.whenReady().then(async () => {
  const ready = Date.now() - start;
  win = new BrowserWindow({
    show: !report,
    width: 900,
    height: 700,
    backgroundColor: '#101a24',
    autoHideMenuBar: true,
    webPreferences: { preload: path.join(__dirname, 'preload.cjs'), sandbox: true, contextIsolation: true }
  });
  ipcMain.handle('probe', (_, value) => value + 1);
  exposeTable(win.webContents, pathToFileURL(path.join(__dirname, 'index.html')).href,
    Uint32Array.from({ length: 8192 }, (_, i) => Math.imul(i + 1, 2654435761)));
  await win.loadFile('index.html');
  const result = await win.webContents.executeJavaScript('window.probe()');
  const rendered = result.paint - start;
  const metrics = app.getAppMetrics();
  const pdf = typeof win.webContents.printToPDF === 'function' ? await win.webContents.printToPDF({}) : null;
  const screenshot = await win.webContents.capturePage();
  const table = await win.webContents.executeJavaScript('window.benchmarkTable()');
  finish({
    ready, rendered, ...result, ...table,
    name: app.name,
    packaged: app.isPackaged,
    electron: process.versions.electron,
    chrome: process.versions.chrome,
    exe: process.execPath,
    userData: app.getPath('userData'),
    pdf: pdf && pdf.subarray(0, 5).toString() === '%PDF-',
    captured: !screenshot.isEmpty(),
    processes: metrics.length,
    privateKiB: metrics.reduce((total, p) => total + p.memory.privateBytes, 0)
  });
});
