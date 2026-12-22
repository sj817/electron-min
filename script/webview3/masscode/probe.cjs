// Test entry point in a private copy. The application and its unpacked
// native module retain their original bytes, with a different archive name.
require('./loopback.cjs');
const { app, ipcMain, BrowserWindow } = require('electron');
const assert = require('node:assert/strict');
const { setTimeout: wait } = require('node:timers/promises');
const path = require('node:path');
const fs = require('node:fs');

assert.ok(process.send);
if (process.env.WV3_EXPERIMENT === 'software') app.disableHardwareAcceleration();
const profile = app.getPath('userData');
const version = process.versions.electron;
const phase = process.env.WV3_PHASE;
const name = 'WV3MeasuredEntry';
const initial = 'const size = 1';
const updated = 'const size = 2048';
const port = phase === 'blank' ? 0 : JSON.parse(fs.readFileSync(path.join(profile, 'v2/preferences.json'))).apiPort;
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
  const memory = process.env.WV3_MEMORY === '1' ? require('./memory.cjs') : null;
  const stages = memory ? { ready: memory.readProcesses() } : undefined;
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
  if (memory) stages.usable = memory.readProcesses();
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
  // WV3_PERF_DELAY (ms): idle first, so time-based reclamation (parked script
  // sources, flushed bytecode) has happened before the scenarios run.
  if (process.env.WV3_PERF === '1' && phase === 'read' && process.env.WV3_PERF_DELAY) {
    await wait(Number(process.env.WV3_PERF_DELAY));
    // WV3_PERF_PURGE: path of pagemap/purge.py; needs an elevated run. Pushes
    // trimmed pages out to the pagefile so they come back as hard faults.
    if (process.env.WV3_PERF_PURGE) {
      require('node:child_process').execFileSync('python', [process.env.WV3_PERF_PURGE], { stdio: 'inherit' });
      await wait(1000);
    }
  }
  const perf = process.env.WV3_PERF === '1' && phase === 'read'
    ? await require('./perf.cjs').run(wc, BrowserWindow.fromWebContents(wc), request)
    : undefined;
  const metrics = app.getAppMetrics();
  if (memory) {
    stages.done = memory.readProcesses();
    await wait(5000);
    stages.idle = await memory.detail(wc);
  }
  return {
    phase,
    version,
    native,
    stages,
    readyAt,
    apiAt,
    usableAt,
    searchMs,
    saveMs,
    // Highlighted tokens on screen; 0 means the grammar did not load.
    highlight: process.env.WV3_HOLD === '1' ? (await wait(2000), await js(`[...document.querySelectorAll('.CodeMirror-line span[class*="cm-"]')].map((e) => e.className + ':' + e.textContent).join(' ')`)) : undefined,
    perf,
    privateKiB: metrics.reduce((s, m) => s + m.memory.privateBytes, 0),
    processes: metrics.length
  };
}

// WV3_HOLD=1 (pagemap/masscode-hold.mjs): after a successful run, settle,
// report every process and keep running for external memory analysis.
const done = (payload, exitCode) => {
  if (process.env.WV3_HOLD === '1' && exitCode === 0) {
    const dir = process.env.WV3_HOLD_V8;
    if (dir) {
      // V8 breakdown for both processes: stats now, snapshots last.
      const v8 = require('node:v8');
      const stats = () => ({ heap: v8.getHeapStatistics(), spaces: v8.getHeapSpaceStatistics(),
        code: v8.getHeapCodeStatistics(), modules: process.moduleLoadList?.length });
      fs.writeFileSync(path.join(dir, 'v8-main.json'), JSON.stringify(stats()));
      const wc = BrowserWindow.getAllWindows()[0]?.webContents;
      const src = `(() => { if (typeof require !== 'function') return null; const v8 = require('v8');
        const s = (${stats.toString().replace('process.moduleLoadList?.length', 'process.moduleLoadList && process.moduleLoadList.length')})();
        v8.writeHeapSnapshot(${JSON.stringify(path.join(dir, 'renderer.heapsnapshot'))}); return s; })()`;
      // Node lives in Electron's isolated world (999) under contextIsolation.
      wc?.executeJavaScriptInIsolatedWorld(999, [{ code: src }]).then((s) => s ?? wc.executeJavaScript(src)).then((s) => {
        fs.writeFileSync(path.join(dir, 'v8-renderer.json'), JSON.stringify(s));
        v8.writeHeapSnapshot(path.join(dir, 'main.heapsnapshot'));
      }, (e) => fs.writeFileSync(path.join(dir, 'v8-renderer.json'), JSON.stringify({ error: String(e) })));
    }
    // WV3_HOLD_OFFSCREEN: really show the window, but beside all screens. A window
    // that was never shown paints without its frames ever being presented.
    if (process.env.WV3_HOLD_OFFSCREEN) {
      const win = BrowserWindow.getAllWindows()[0];
      win.setSkipTaskbar(true);
      win.setPosition(-20000, -20000);
      win.showInactive();
      win.hide();
      win.showInactive();
      win.setPosition(-20000, -20000);
      assert.equal(win.isVisible(), true);
      win.webContents.backgroundThrottling = true;
    }
    // WV3_HOLD_HIDE (ms): hide the window at that time, as closing to the tray
    // does. WV3_HOLD_SHOW (ms): show it again and time the way back.
    if (process.env.WV3_HOLD_HIDE) {
      const win = BrowserWindow.getAllWindows()[0];
      // The harness starts massCode without showing it; a window that was never
      // shown is not eligible for discarding.
      // Windows ignores the first ShowWindow() of a process started hidden.
      win.show();
      win.hide();
      win.show();
      assert.equal(win.isVisible(), true);
      // The benchmark turned throttling off above, which also rules out discards.
      win.webContents.backgroundThrottling = true;
      setTimeout(() => win.hide(), Number(process.env.WV3_HOLD_HIDE));
      if (process.env.WV3_HOLD_SHOW) {
        setTimeout(async () => {
          const discarded = win.webContents.isDiscarded?.();
          const start = performance.now();
          const ready = discarded ? new Promise((resolve) => win.webContents.once('did-finish-load', resolve)) : undefined;
          win.show();
          await ready;
          const loadedMs = performance.now() - start;
          let editorMs;
          while (performance.now() - start < 15000) {
            const text = await win.webContents.executeJavaScript(
              "document.querySelector('[data-editor-mount] .CodeMirror')?.CodeMirror.getValue()").catch(() => undefined);
            if (text) { editorMs = performance.now() - start; break; }
            await new Promise((resolve) => setTimeout(resolve, 20));
          }
          fs.writeFileSync(process.env.WV3_HOLD_SHOW_OUT, JSON.stringify({ discarded, loadedMs, editorMs }));
        }, Number(process.env.WV3_HOLD_SHOW));
      }
    }
    // Uses the app for a few seconds: types in the editor, scrolls, searches and
    // calls the HTTP API.
    const act = async () => {
      const wc = BrowserWindow.getAllWindows()[0]?.webContents;
      const result = await wc?.executeJavaScript(`(async () => {
        const cm = document.querySelector('[data-editor-mount] .CodeMirror').CodeMirror;
        const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
        // The change and its layout; the window is hidden, so frames are
        // throttled. The first ones have to compile what was dropped while
        // the app was idle.
        const stamp = ' ' + Date.now().toString(36) + ' ';
        // The very first change pays for waking up, so it is the first entry.
        const woken = performance.now();
        cm.replaceRange('soak' + stamp, { line: cm.lineCount(), ch: 0 }, undefined, '+input');
        cm.getWrapperElement().getBoundingClientRect();
        const keys = [+(performance.now() - woken).toFixed(1)];
        const key = (i) => {
          const start = performance.now();
          cm.replaceRange('abcdefgh'[i % 8], { line: cm.lineCount(), ch: 0 }, undefined, '+input');
          cm.getWrapperElement().getBoundingClientRect();
          keys.push(+(performance.now() - start).toFixed(1));
        };
        cm.focus();
        for (let i = 0; i < 20; i++) { key(i); await pause(50); }
        for (let i = 0; i < 150; i++) {
          cm.replaceRange(i % 15 ? 'abcdefgh'[i % 8] : '\\n', { line: cm.lineCount(), ch: 0 }, undefined, '+input');
          await pause(16);
        }
        for (let i = 0; i < 40; i++) { cm.scrollTo(0, i * 20 % 400); await pause(16); }
        // Searching selects another snippet.
        const found = cm.getValue().split('soak' + stamp).length - 1;
        const input = document.querySelector('input[placeholder*="search" i]');
        for (const text of ['a', 'ab', '']) {
          input.value = text; input.dispatchEvent(new Event('input', { bubbles: true })); await pause(400);
        }
        return { length: cm.getValue().length, keys, typed: 1, found };
      })()`).catch((e) => String(e));
      let requests = 0;
      const requestMs = [];
      try {
        for (; requests < 60; requests++) {
          const start = performance.now();
          await request('?search=x' + requests);
          requestMs.push(+(performance.now() - start).toFixed(1));
        }
      } catch (e) { requests = String(e); }
      return { result, requests, requestMs: requestMs.slice(0, 8), requestP50: [...requestMs].sort((a, b) => a - b)[requestMs.length >> 1] };
    };
    // WV3_HOLD_ACT (ms): do that once at that time, then write the marker file.
    if (process.env.WV3_HOLD_ACT) {
      setTimeout(async () => fs.writeFileSync(process.env.WV3_HOLD_ACT_OUT, JSON.stringify(await act())), Number(process.env.WV3_HOLD_ACT));
    }
    // WV3_HOLD_SOAK (file): do that again and again after 12 to 70 idle seconds,
    // check that the editor contains what was typed, and append a line per round.
    if (process.env.WV3_HOLD_SOAK) {
      (async () => {
        // WV3_HOLD_SOAK_ROUNDS: leave the app alone afterwards.
        for (let round = 1; round <= Number(process.env.WV3_HOLD_SOAK_ROUNDS || Infinity); round++) {
          const idle = process.env.WV3_HOLD_SOAK_ROUNDS ? 12000 : 12000 + Math.random() ** 2 * 58000;
          await wait(idle);
          const wc = BrowserWindow.getAllWindows()[0]?.webContents;
          const start = performance.now();
          const { result, requests, requestMs } = await act();
          const highlighted = await wc?.executeJavaScript("document.querySelectorAll('.CodeMirror-line span[class*=cm-]').length").catch((e) => String(e));
          const ok = result?.length > 0 && result.typed === result.found && requests === 60 && highlighted > 0;
          fs.appendFileSync(process.env.WV3_HOLD_SOAK, `${ok ? 'ok' : 'BAD'} ${round} idle ${(idle / 1000).toFixed(0)} s, ${(performance.now() - start).toFixed(0)} ms, first keys ${result?.keys?.slice(0, 3)} ms, first requests ${requestMs.slice(0, 2)} ms${ok ? '' : ' ' + JSON.stringify({ result, requests, highlighted })}
`);
        }
        // WV3_HOLD_SNAPSHOT (file): what the page holds on to after that.
        if (process.env.WV3_HOLD_SNAPSHOT) {
          await wait(45000);
          const wc = BrowserWindow.getAllWindows()[0].webContents;
          const elements = await wc.executeJavaScript("document.getElementsByTagName('*').length");
          await wc.takeHeapSnapshot(process.env.WV3_HOLD_SNAPSHOT);
          fs.writeFileSync(process.env.WV3_HOLD_SNAPSHOT + '.json', JSON.stringify({ elements }));
        }
      })();
    }
    // WV3_HOLD_GC (ms): one full, compacting collection in both processes at
    // that time, to see how much of the settled heap is garbage or slack.
    if (process.env.WV3_HOLD_GC) {
      setTimeout(async () => {
        const collect = (v8, vm) => {
          v8.setFlagsFromString('--expose-gc');
          const gc = vm.runInNewContext('gc');
          const before = v8.getHeapStatistics();
          const start = performance.now();
          gc({ type: 'major', execution: 'sync', flavor: 'last-resort' });
          const after = v8.getHeapStatistics();
          return { ms: performance.now() - start, usedMiB: [before.used_heap_size >> 20, after.used_heap_size >> 20],
            totalMiB: [before.total_physical_size >> 20, after.total_physical_size >> 20] };
        };
        const wc = BrowserWindow.getAllWindows()[0]?.webContents;
        const main = collect(require('node:v8'), require('node:vm'));
        const renderer = await wc?.executeJavaScriptInIsolatedWorld(999, [{ code:
          `(() => { if (typeof require !== 'function') return 'no node'; return (${collect})(require('v8'), require('vm')); })()` }])
          .catch((e) => String(e));
        fs.writeFileSync(process.env.WV3_HOLD_GC_OUT, JSON.stringify({ main, renderer }));
      }, Number(process.env.WV3_HOLD_GC));
    }
    setTimeout(() => process.send({
      ...payload,
      pids: app.getAppMetrics().map(({ pid, type, serviceName }) => ({ pid, type, serviceName }))
    }), 5000);
    return;
  }
  process.send(payload, () => app.exit(exitCode));
};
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
if (phase === 'blank') {
  clearTimeout(deadline);
  app.whenReady().then(async () => {
    const memory = require('./memory.cjs');
    const win = new BrowserWindow({
      show: false, width: 1200, height: 800,
      webPreferences: { nodeIntegration: true, contextIsolation: true }
    });
    const readyAt = Date.now();
    await win.loadURL('about:blank');
    win.webContents.backgroundThrottling = false;
    const usableAt = Date.now();
    await wait(5000);
    const idle = await memory.detail(win.webContents);
    done({ data: { phase, version, readyAt, apiAt: null, usableAt, stages: { idle } } }, 0);
  }).catch((e) => done({ error: e.stack }, 1));
} else {
  require('../masscode.asar/build/main/index.js');
}
