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
  assert.equal(features.isBuiltinSpellCheckerEnabled(), false);
  assert.equal(features.isPromptAPIEnabled(), false);
  assert.equal(features.isContentTracingEnabled(), false);
  assert.equal('contentTracing' in require('electron'), false);
  const ses = session.defaultSession;
  assert.equal('registerLocalAIHandler' in ses, false);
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
  assert.equal('debugger' in wc, false);
  await wait(1000);
  assert.equal(wc.isDevToolsOpened(), false);
  assert.equal(opened, false);
  assert.equal(wc.setPageFrozen(true), true);
  assert.equal(wc.setPageFrozen(false), true);
  assert.equal(await wc.executeJavaScript('6 * 7'), 42);
  let media;
  if (process.env.WV3_CHECK_MEDIA === '1') {
    const page = path.join(app.getPath('userData'), 'media-check.html');
    fs.writeFileSync(page, '<!doctype html><title>Media check</title>');
    await win.loadFile(page);
    media = await wc.executeJavaScript(`(() => {
      const construct = (fn) => {
        try { fn(); return 'available'; } catch (e) { return e.name; }
      };
      return {
        rtc: construct(() => new RTCPeerConnection()),
        videoEncoder: construct(() => new VideoEncoder({ output() {}, error() {} })),
        decoder: typeof VideoDecoder,
        webmVideo: MediaRecorder.isTypeSupported('video/webm;codecs=vp8')
      };
    })()`);
    console.log(JSON.stringify(media));
    assert.equal(media.rtc, 'NotSupportedError');
    assert.equal(media.videoEncoder, 'NotSupportedError');
    assert.equal(media.decoder, 'function');
    assert.equal(media.webmVideo, false);
  }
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
      debugger: 'debugger' in wc,
      testingBinding: false,
      portAvailable: true,
      media,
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
