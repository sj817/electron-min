// Test entry point in a private copy. The application and its unpacked
// native module retain their original bytes, with a different archive name.
const { app, ipcMain, BrowserWindow } = require('electron');
const assert = require('node:assert/strict');
const { setTimeout: wait } = require('node:timers/promises');
const path = require('node:path');
const fs = require('node:fs');

assert.ok(process.send);
const profile = app.getPath('userData');
const version = process.versions.electron;
const phase = process.env.WV3_PHASE;
const name = 'WV3MeasuredEntry';
const initial = 'const size = 1';
const updated = 'const size = 2048';
const port = JSON.parse(fs.readFileSync(path.join(profile, 'v2/preferences.json'))).apiPort;
const url = 'http://127.0.0.1:' + port + '/snippets/';

async function until(stage, fn) {
  const deadline = Date.now() + 15000;
  do {
    const result = await fn();
    if (result) return result;
    await wait(80);
  } while (Date.now() < deadline);
  throw new Error('Timeout waiting for ' + stage);
}

async function request(suffix = '', body) {
  const response = await fetch(url + suffix, {
    method: body ? 'POST' : 'GET',
    headers: { 'Content-Type': 'application/json' },
    body: body && JSON.stringify(body),
    signal: AbortSignal.timeout(5000)
  });
  if (!response.ok) throw new Error('massCode API ' + response.status + ' ' + (await response.text()).slice(0, 250));
  return response.json();
}

async function test(wc) {
  const readyAt = Date.now();
  assert.equal(app.isPackaged, true);
  assert.equal(BrowserWindow.fromWebContents(wc).isVisible(), false);
  const native = typeof wc.setPageFrozen === 'function';
  assert.equal(native, ['native', 'testing'].includes(process.env.WV3_ENGINE));
  // Keep the hidden test window's rendering and debounced saves scheduled
  // like a foreground editor. Apply the same policy to both engines.
  wc.backgroundThrottling = false;
  const js = (code) => wc.executeJavaScript(code);
  const list = () => request('?search=' + name);
  await until('API', async () => {
    try {
      return await list();
    } catch (error) {
      if (error.cause?.code !== 'ECONNREFUSED') throw error;
    }
  });
  const apiAt = Date.now();
  assert.ok(
    Object.keys(require.cache).some((p) => p.endsWith('better_sqlite3.node')),
    'SQLite addon was not loaded'
  );
  if (phase === 'write') {
    assert.equal((await list()).length, 0);
    const { id } = await request('', { name });
    await request(id + '/contents', { label: 'main', language: 'javascript', value: initial });
  }
  const rows = await list();
  assert.equal(rows.length, 1);
  assert.equal(rows[0].name, name);
  const expected = phase === 'write' ? initial : updated;
  assert.equal(rows[0].contents[0].value, expected);
  assert.equal((await request('?search=NotTheMeasuredEntry')).length, 0);
  // Drive the real Vue search control, then the real CodeMirror instance.
  await until('library ready', () =>
    js(`!!document.querySelector('input[placeholder*="search" i]') &&
    !document.querySelector('.bg-bg.absolute.inset-0.z-50')`)
  );
  const search = performance.now();
  await js(`(() => {
    const input = document.querySelector('input[placeholder*="search" i]');
    input.value = '${name}';
    input.dispatchEvent(new Event('input', { bubbles: true }));
  })()`);
  await until('matching snippet', () =>
    js(`(() => {
    const el = [...document.querySelectorAll('[data-snippet-item]')].find(el => el.textContent.includes('${name}'));
    if (!el) return false;
    el.click();
    return true;
  })()`)
  );
  const editor = "document.querySelector('[data-editor-mount] .CodeMirror')?.CodeMirror";
  await until('selected result', () => js(`!!document.querySelector('[data-snippet-item].is-selected')`));
  await until('editor content', async () => (await js(editor + '?.getValue()')) === expected);
  await js('new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve())))');
  const searchMs = performance.now() - search;
  const usableAt = Date.now();
  let saveMs;
  if (phase === 'write') {
    const start = performance.now();
    await js(`(() => {
      const cm = ${editor};
      cm.focus();
      cm.execCommand('selectAll');
      cm.replaceSelection(${JSON.stringify(updated)}, 'end', '+input');
    })()`);
    assert.equal(await js(editor + '?.getValue()'), updated);
    await until('editor autosave', async () => (await list())[0]?.contents[0]?.value === updated);
    saveMs = performance.now() - start;
  }
  const metrics = app.getAppMetrics();
  return {
    phase,
    version,
    native,
    readyAt,
    apiAt,
    usableAt,
    searchMs,
    saveMs,
    privateKiB: metrics.reduce((s, m) => s + m.memory.privateBytes, 0),
    processes: metrics.length
  };
}

const done = (payload, exitCode) => process.send(payload, () => app.exit(exitCode));
app.on('web-contents-created', (_, wc) => {
  wc.on('console-message', (event, level, text) => {
    if (event.level === 'error' || level >= 3) console.error('renderer:', (event.message || text).slice(0, 350));
  });
  const filter = { urls: ['http://localhost/*', 'http://127.0.0.1/*'] };
  wc.session.webRequest.onCompleted(filter, (e) => {
    if (e.method === 'PATCH' || e.statusCode >= 400) console.log(e.method, new URL(e.url).pathname, e.statusCode);
  });
  wc.session.webRequest.onErrorOccurred(filter, (e) => console.error('API', e.method, e.error));
  wc.on('preload-error', (_, file, err) => console.error('preload:', file, err.message));
  wc.on('did-fail-load', (_, code, reason) => console.error('load:', code, reason));
  wc.on('render-process-gone', (_, details) => console.error('renderer gone:', details.reason));
});
const deadline = setTimeout(() => done({ error: 'No renderer-ready from massCode' }, 1), 20000);
ipcMain.once('system:renderer-ready', (event) => {
  clearTimeout(deadline);
  test(event.sender).then(
    (data) => done({ data }, 0),
    (e) => done({ error: e.stack }, 1)
  );
});
process.on('uncaughtException', (e) => done({ error: e.stack }, 1));
process.on('unhandledRejection', (e) => done({ error: e.stack || String(e) }, 1));
require('../masscode.asar/build/main/index.js');
