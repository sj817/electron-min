// Loaded only by the temporary test copy, after Min's original main module.
const { app, BaseWindow, webContents } = require('electron');
const assert = require('node:assert/strict');
const http = require('node:http');
const { setTimeout: wait } = require('node:timers/promises');
const { once } = require('node:events');

async function until(name, condition) {
  const start = performance.now();
  do {
    const value = await condition();
    if (value) return value;
    await wait(20);
  } while (performance.now() - start < 15000);
  throw new Error('Timed out waiting for ' + name);
}

async function test() {
  await app.whenReady();
  assert.ok(app.isPackaged);
  const all = () => webContents.getAllWebContents();
  const ui = await until('Min UI', () => all().find((wc) => wc.getURL() === 'min://app/index.html' && !wc.isLoading()));
  const evaluate = (code) => ui.executeJavaScript(code);
  await until('tab strip', () => evaluate("document.querySelectorAll('.tab-item').length"));
  const readyAt = Date.now();
  const win = BaseWindow.getAllWindows().find((w) => w.contentView.children[0]?.webContents === ui);
  assert.ok(win);
  const selected = (wc) => win.contentView.children.some((v) => v.webContents === wc);
  const server = http.createServer((req, res) => {
    const name = { '/a': 'WV3 Alpha', '/b': 'WV3 Beta' }[req.url];
    if (!name) return res.writeHead(404).end();
    res.writeHead(200, { 'Content-Type': 'text/html', 'Cache-Control': 'no-store' });
    res.end('<!doctype html><title>' + name + '</title><textarea></textarea><canvas></canvas>');
  });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  const origin = 'http://127.0.0.1:' + server.address().port;
  async function add(path, title) {
    const url = origin + path;
    ui.send('addTab', { url });
    const wc = await until(title, () =>
      all().find((item) => item.getURL() === url && !item.isLoading() && selected(item))
    );
    const prefs = wc.getLastWebPreferences();
    assert.equal(prefs.sandbox, true);
    assert.equal(prefs.contextIsolation, true);
    assert.equal(prefs.nodeIntegration, false);
    assert.equal(await wc.executeJavaScript('typeof require'), 'undefined');
    const selector = `[...document.querySelectorAll('.tab-item')].find(el => el.querySelector('.title')?.textContent.includes('${title}'))`;
    const id = await until(title + ' label', () => evaluate(selector + '?.dataset.tab'));
    assert.match(id, /^[\w-]+$/);
    return { wc, id, selector: `document.querySelector('.tab-item[data-tab="${id}"]')` };
  }
  const a = await add('/a', 'WV3 Alpha');
  const firstTabAt = Date.now();
  await a.wc.executeJavaScript(`
    document.querySelector('textarea').value = 'unsaved';
    localStorage.setItem('wv3', 'stored');
    window.transitions = [];
    for (const event of ['freeze', 'resume']) document.addEventListener(event, () => transitions.push(event));
    window.ticks = 0;
    window.freezeTicks = [];
    for (const event of ['freeze', 'resume']) document.addEventListener(event, () => freezeTicks.push(ticks));
    setInterval(() => ticks++, 50);
  `);
  const b = await add('/b', 'WV3 Beta');
  assert.equal(selected(a.wc), false);
  assert.equal(await b.wc.executeJavaScript("localStorage.getItem('wv3')"), 'stored');
  assert.equal(await b.wc.executeJavaScript("document.querySelector('textarea').value"), '');
  const native = typeof a.wc.setPageFrozen === 'function';
  if (process.env.WV3_REQUIRE_NATIVE === '1') assert.ok(native);
  if (native) assert.equal(a.wc.setPageFrozen(true), true);
  await wait(1300);
  const metrics = app.getAppMetrics();
  const start = performance.now();
  if (native) assert.equal(a.wc.setPageFrozen(false), true);
  await evaluate(a.selector + '.click()');
  await until('first tab selected', () => selected(a.wc) && !selected(b.wc));
  const data = await a.wc.executeJavaScript(`(() => {
    const ctx = document.querySelector('canvas').getContext('2d');
    ctx.fillStyle = '#217694';
    ctx.fillRect(0,0,4,4);
    return { text: document.querySelector('textarea').value, pixel: [...ctx.getImageData(0,0,1,1).data], transitions, ticks, freezeTicks };
  })()`);
  const switchMs = performance.now() - start;
  assert.equal(data.text, 'unsaved');
  assert.deepEqual(data.pixel, [33, 118, 148, 255]);
  assert.deepEqual(data.transitions, native ? ['freeze', 'resume'] : []);
  if (native) assert.equal(data.freezeTicks[0], data.freezeTicks[1]);
  // A hidden BaseWindow doesn't guarantee a surface. Activate painting after
  // measuring the switch, then exercise Min's real thumbnail request handler.
  a.wc.backgroundThrottling = false;
  await a.wc.executeJavaScript('new Promise(r => requestAnimationFrame(() => requestAnimationFrame(() => r())))');
  const thumbnail = await evaluate(`new Promise((resolve, reject) => {
    const id = ${JSON.stringify(a.id)};
    const receive = (event, data) => {
      if (String(data.id) !== id) return;
      clearTimeout(timeout);
      window.ipc.removeListener('captureData', receive);
      resolve(data.url);
    };
    const timeout = setTimeout(() => reject(new Error('No Min thumbnail')), 6000);
    window.ipc.on('captureData', receive);
    window.ipc.send('getCapture', { id, width: 100, height: 70 });
  })`);
  a.wc.backgroundThrottling = true;
  assert.match(thumbnail, /^data:image\/png;base64,/);
  const png = Buffer.from(thumbnail.split(',')[1], 'base64');
  assert.equal(png.readUInt32BE(16), 100);
  assert.equal(png.readUInt32BE(20), 70);
  data.thumbnailBytes = png.length;
  await evaluate(b.selector + ".querySelector('.tab-close-button').click()");
  await until('second tab closed', () => b.wc.isDestroyed());
  assert.ok(selected(a.wc));
  server.close();
  return {
    readyAt,
    firstTabAt,
    switchMs,
    native,
    data,
    version: app.getVersion(),
    electron: process.versions.electron,
    chrome: process.versions.chrome,
    privateKiB: metrics.reduce((n, item) => n + item.memory.privateBytes, 0),
    processes: metrics.length
  };
}

const finish = (result, code) => process.send(result, () => app.exit(code));
test().then(
  (data) => finish({ data }, 0),
  (error) => finish({ error: error.stack }, 1)
);
