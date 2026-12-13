// External test entry. The packaged application never loads this file.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const net = require('node:net');
const path = require('node:path');
const { once } = require('node:events');
const { setTimeout: wait } = require('node:timers/promises');
const { app, BrowserWindow, session } = require('electron');

async function verify() {
  const port = Number(app.commandLine.getSwitchValue('remote-debugging-port'));
  assert.ok(Number.isInteger(port) && port > 0 && port <= 65535);
  assert.equal(process.features.inspector, false);
  assert.throws(() => require('node:inspector'), { code: 'ERR_INSPECTOR_NOT_AVAILABLE' });
  assert.throws(() => process._linkedBinding('electron_common_testing'), /electron_common_testing/);
  const features = process._linkedBinding('electron_common_features');
  assert.equal(features.isExtensionsEnabled(), false);
  assert.equal(features.isPDFViewerEnabled(), false);
  assert.equal(features.isPrintingEnabled(), false);
  const ses = session.defaultSession;
  for (const name of ['extensions', 'loadExtension', 'removeExtension', 'getExtension', 'getAllExtensions']) {
    assert.equal(name in ses, false, name);
  }
  assert.equal(typeof ses.webRequest.onBeforeRequest, 'function');
  assert.equal(typeof ses.cookies.get, 'function');
  const win = new BrowserWindow({
    show: false,
    paintWhenInitiallyHidden: false,
    webPreferences: { devTools: true, sandbox: true, contextIsolation: true }
  });
  await win.loadURL('about:blank');
  const wc = win.webContents;
  for (const name of ['print', 'printToPDF', 'getPrintersAsync']) {
    assert.equal(name in wc, false, name);
  }
  assert.equal(await wc.executeJavaScript('navigator.pdfViewerEnabled'), false);
  let opened = false;
  wc.on('devtools-opened', () => {
    opened = true;
  });
  wc.openDevTools({ activate: false });
  wc.inspectElement(0, 0);
  assert.throws(() => wc.debugger.attach(), /Debugging is disabled in this build/);
  await wait(1000);
  assert.equal(wc.debugger.isAttached(), false);
  assert.equal(wc.isDevToolsOpened(), false);
  assert.equal(opened, false);
  assert.equal(wc.setPageFrozen(true), true);
  assert.equal(wc.setPageFrozen(false), true);
  assert.equal(await wc.executeJavaScript('6 * 7'), 42);
  // The host must still be able to bind the requested port while Electron runs.
  const socket = net.createServer();
  socket.listen(port, '127.0.0.1');
  await once(socket, 'listening');
  socket.close();
  fs.writeFileSync(
    path.join(app.getPath('userData'), 'no-debug.json'),
    JSON.stringify({
      electron: process.versions.electron,
      chromium: process.versions.chrome,
      inspector: process.features.inspector,
      extensionLoader: features.isExtensionsEnabled(),
      bundledPdfViewer: features.isPDFViewerEnabled(),
      printing: features.isPrintingEnabled(),
      devTools: opened,
      debugger: wc.debugger.isAttached(),
      testingBinding: false,
      portAvailable: true,
      nativeFreeze: true
    })
  );
}

app
  .whenReady()
  .then(verify)
  .then(
    () => app.exit(0),
    (err) => {
      console.error(err);
      app.exit(1);
    }
  );
