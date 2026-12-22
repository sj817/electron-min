// Starts V8 in the main process and in a renderer, then quits. release.ps1 runs
// this with WEBVIEW3_DUMP_READ_ONLY_HEAP set to record both read-only heaps.
const { app, BrowserWindow } = require('electron');

app.whenReady().then(async () => {
  const win = new BrowserWindow({ show: false });
  await win.loadURL('data:text/html,<title>1</title>');
  const one = await win.webContents.executeJavaScript('document.title');
  app.exit(one === '1' ? 0 : 1);
}).catch(() => app.exit(2));
