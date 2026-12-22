// Certificate checks still work now that trust stores are built on first use:
// good sites load and bad certificates are refused, through Chromium (net and a
// window) and through Node. Needs network access.
//
//   electron.exe <this dir>   (env WV3_OUT=<result.txt>)
const { app, net, session, BrowserWindow } = require('electron');
const https = require('node:https');
const fs = require('node:fs');
// Release builds have no console.
const lines = [];
const log = (...a) => { lines.push(a.join(' ')); fs.writeFileSync(process.env.WV3_OUT, lines.join('\n') + '\n'); };
const good = 'https://example.com/';
const bad = ['https://expired.badssl.com/', 'https://self-signed.badssl.com/', 'https://wrong.host.badssl.com/'];
const viaNet = (url) => net.fetch(url).then((r) => 'ok ' + r.status, (e) => 'refused ' + e.message);
const viaNode = (url) => new Promise((resolve) => {
  const t = performance.now();
  https.get(url, (r) => { r.resume(); resolve(`ok ${r.statusCode} ${(performance.now() - t).toFixed(0)} ms`); })
    .on('error', (e) => resolve('refused ' + (e.code || e.message)));
});
const viaWindow = async (url) => {
  const w = new BrowserWindow({ show: false });
  try { await w.loadURL(url); return 'ok ' + w.webContents.getTitle(); } catch (e) { return 'refused ' + e.code; } finally { w.destroy(); }
};
process.on('uncaughtException', (e) => { log('uncaught', e.stack); app.exit(2); });
process.on('unhandledRejection', (e) => { log('unhandled', e.stack); app.exit(2); });
const limit = (p) => Promise.race([p, new Promise((resolve) => setTimeout(resolve, 15000, 'timeout'))]);
app.whenReady().then(async () => {
  log('ready', process.versions.electron);
  let failed = false;
  for (const [name, fn] of Object.entries({ net: viaNet, node: viaNode, window: viaWindow })) {
    for (const url of [good, ...bad]) {
      let result = await limit(fn(url));
      // A dropped connection proves nothing: ask again, and accept only an
      // error that names the certificate.
      const certificate = /CERT/;
      for (let i = 0; i < 4 && url !== good && result.startsWith('refused') && !certificate.test(result); i++) {
        await new Promise((resolve) => setTimeout(resolve, 2000));
        result = await limit(fn(url));
      }
      const pass = url === good ? result.startsWith('ok') : result.startsWith('refused') && certificate.test(result);
      failed ||= !pass;
      log(pass ? 'PASS' : 'FAIL', name, url, result);
    }
  }
  const other = session.fromPartition('second');
  log('second session:', await other.fetch(good).then((r) => 'ok ' + r.status, (e) => 'refused ' + e.message));
  const t = performance.now();
  require('node:tls').createSecureContext();
  log('later secure context', (performance.now() - t).toFixed(1), 'ms');
  app.exit(failed ? 1 : 0);
});
app.on('window-all-closed', () => {});
