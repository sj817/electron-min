// Checks webContents.discard() and webPreferences.discardWhenHidden: a hidden
// page gives back its renderer process and is there again when it is shown.
//
//   electron.exe <this dir> --webview3-trim-idle=0 --user-data-dir=<empty dir>     (env WV3_OUT=<result.txt>)
//
// Add --webview3-discard-hidden=2 to also check windows that do not set the
// preference. Shows windows; do not touch them. Takes about two minutes, exits
// with 0 if everything passed. Memory is private working set / private commit.
// Why a page was not discarded is logged with --enable-logging
// --vmodule=*webview3_discard*=1. WV3_CHECK_MEDIA=1 also plays a sound; builds
// with enable_device_audio=false cannot.
const { app, BaseWindow, BrowserWindow, WebContentsView, MessageChannelMain, ipcMain } = require('electron');
const { execFile } = require('node:child_process');
const { EventEmitter } = require('node:events');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const { setTimeout: sleep } = require('node:timers/promises');

// Release builds have no console.
const lines = [];
const log = (line) => { lines.push(line); fs.writeFileSync(process.env.WV3_OUT, lines.join('\n') + '\n'); };
const fatal = (what) => (e) => { log(`FAIL ${what} ${e?.stack || e}`); app.exit(2); };
process.on('uncaughtException', fatal('uncaught'));
process.on('unhandledRejection', fatal('unhandled'));

const preload = path.join(app.getPath('userData'), 'discard-check-preload.js');
app.on('window-all-closed', () => {});

const same = (a, b, what) => {
  const [x, y] = [JSON.stringify(a), JSON.stringify(b)];
  if (x !== y) throw new Error(`${what}: ${x} instead of ${y}`);
};
// Messages from the page and content's events do not travel in one channel.
const sameSet = (a, b, what) => same([...a].sort(), [...b].sort(), what);
const within = async (ms, what, promise) => {
  const late = new AbortController();
  try {
    return await Promise.race([promise, sleep(ms, undefined, { signal: late.signal }).then(() => { throw new Error(`no ${what} in ${ms} ms`); })]);
  } finally {
    late.abort();
  }
};
const next = (emitter, event, ms = 15000) => within(ms, event, new Promise((resolve) => emitter.once(event, (...args) => resolve(args))));
const until = async (ms, what, test) => {
  for (const end = performance.now() + ms; !test(); await sleep(20)) {
    if (performance.now() > end) throw new Error(`not ${what} after ${ms} ms`);
  }
};
const alive = (pid) => { try { process.kill(pid, 0); return true; } catch { return false; } };
const median = (a) => [...a].sort((x, y) => x - y)[a.length >> 1];

// The page is tall, has every kind of state, and an allocation big enough to
// stand out. |first-frame| comes after the frame that painted it.
const page = `<!doctype html><meta charset="utf-8"><title>Discard check</title>
<style>body { background: #204060; color: white; height: 5000px }</style>
<form><input id="text"><textarea id="area"></textarea>
<select id="choice"><option>a<option>b<option>c</select><input id="box" type="checkbox">
<input id="secret" type="password"></form>
<div id="rich" contenteditable>rich</div><iframe src="/frame"></iframe>
<script>
  globalThis.ballast = new Uint8Array(32 << 20).fill(1);
  api.log('page ' + document.wasDiscarded);
  addEventListener('pagehide', () => api.log('pagehide'));
</script>`;
// Beforeunload handlers, by the name of their page.
const handlers = {
  passive: "addEventListener('beforeunload', () => api.log('beforeunload'), { passive: true })",
  'prevent-default': "addEventListener('beforeunload', (e) => { api.log('beforeunload'); e.preventDefault(); })",
  'return-text': "onbeforeunload = () => { api.log('beforeunload'); return 'Stay?'; }",
  // Longer than content waits.
  'too-late': "addEventListener('beforeunload', (e) => { api.log('beforeunload'); const end = Date.now() + 900; while (Date.now() < end); e.preventDefault(); })",
  navigate: "addEventListener('beforeunload', () => { api.log('beforeunload'); location = '/second'; })",
  'in-frame': "const f = document.createElement('iframe'); f.srcdoc = `<script>onbeforeunload = () => { parent.api.log('beforeunload'); return 'x'; }<\\/script>`; document.body.append(f)"
};
const pages = {
  ...Object.fromEntries(Object.entries(handlers).map(([name, code]) => [`/${name}`, `${page}<script>${code}</script>`])),
  '/page': page,
  '/frame': '<!doctype html><p>frame',
  '/second': '<!doctype html><title>Second</title>'
};
// Ten seconds of a quiet tone.
const wave = () => {
  const rate = 8000;
  const data = Buffer.alloc(44 + 20 * rate);
  data.write('RIFF', 0);
  data.writeUInt32LE(data.length - 8, 4);
  data.write('WAVEfmt ', 8);
  [[16, 16], [1, 20, 2], [1, 22, 2], [rate, 24], [2 * rate, 28], [2, 32, 2], [16, 34, 2]]
    .forEach(([value, at, size = 4]) => data.writeUIntLE(value, at, size));
  data.write('data', 36);
  data.writeUInt32LE(20 * rate, 40);
  for (let i = 0; i < 10 * rate; i++) data.writeInt16LE(300 * Math.sin(i / 3), 44 + 2 * i);
  return data;
};
fs.mkdirSync(path.dirname(preload), { recursive: true });
fs.writeFileSync(preload, `
  const { contextBridge, ipcRenderer } = require('electron');
  ipcRenderer.send('log', 'preload');
  contextBridge.exposeInMainWorld('api', {
    log: (what) => ipcRenderer.send('log', what),
    ask: (n) => ipcRenderer.invoke('ask', n)
  });
  ipcRenderer.on('message', (event, n) => ipcRenderer.send('log', 'message ' + n));
  ipcRenderer.on('port', (event, n) => event.ports[0].postMessage(n + 1));
  addEventListener('DOMContentLoaded', () => requestAnimationFrame(() => {
    const { port1, port2 } = new MessageChannel();
    port1.onmessage = () => ipcRenderer.send('first-frame');
    port2.postMessage(0);
  }));`);

let origin;
const events = new EventEmitter();
ipcMain.handle('ask', (event, n) => n * 2);

// Everything observable about a page, in order.
const watch = (contents) => {
  const seen = [];
  for (const name of ['will-discard', 'did-discard', 'render-process-gone', 'will-prevent-unload', 'close', '-before-unload-fired', 'did-start-loading', 'dom-ready', 'did-finish-load', 'did-stop-loading', 'destroyed']) {
    contents.on(name, () => seen.push(name));
  }
  contents.ipc.on('log', (event, what) => { seen.push(what); events.emit(`log ${what}`); });
  contents.ipc.on('first-frame', () => events.emit('first-frame'));
  return seen;
};
const open = async (webPreferences = {}, { show = true, url = '/page' } = {}) => {
  // On top, because a covered page does not paint.
  const win = new BrowserWindow({ width: 700, height: 500, show, alwaysOnTop: true, webPreferences: { preload, ...webPreferences } });
  win.seen = watch(win.webContents);
  await win.loadURL(origin + url);
  await until(5000, 'done loading', () => !win.webContents.isLoading());
  if (show) await until(5000, 'visible', () => win.isVisible());
  return win;
};
const run = (win, code) => win.webContents.executeJavaScript(code);
const discardNow = async (win) => {
  const pid = win.webContents.getOSProcessId();
  same(await within(10000, 'answer from discard()', win.webContents.discard()), true, 'discard()');
  await until(5000, 'without a renderer', () => !alive(pid));
};
const stays = async (win, ms) => {
  await sleep(ms);
  same([win.webContents.isDiscarded(), win.seen.includes('did-discard')], [false, false], 'discarded');
};
const showAndTime = async (win, show = () => win.show()) => {
  const frame = next(events, 'first-frame');
  const load = next(win.webContents, 'did-finish-load');
  const start = performance.now();
  show();
  const timed = async (promise) => { await promise; return performance.now() - start; };
  const [painted, loaded] = await Promise.all([timed(frame), timed(load)]);
  return { painted, loaded };
};

// Python with psutil, as for the other tools here. Sees every process, also one
// the app was not told about.
const psutil = `
import json, sys, psutil
out = []
root = psutil.Process(int(sys.argv[1]))
for p in [root] + root.children(recursive=True):
  try:
    kind = next((a[7:] for a in p.cmdline() if a.startswith('--type=')), 'browser')
    if p.name() != root.name(): continue
    m = p.memory_full_info()
    out.append({'type': kind, 'uss': m.uss / 1048576, 'commit': m.private / 1048576})
  except psutil.Error: pass
print(json.dumps(out))`;
const memory = () => new Promise((resolve, reject) => execFile('python', ['-c', psutil, String(process.pid)],
  { windowsHide: true }, (error, stdout) => error ? reject(error) : resolve(JSON.parse(stdout))));
const noRenderer = async (what) => same((await memory()).filter((p) => p.type === 'renderer').length, 0, `renderer processes ${what}`);
const describe = (processes) => {
  const total = (key) => processes.reduce((sum, p) => sum + p[key], 0);
  return `${total('uss').toFixed(1)} / ${total('commit').toFixed(0)} MiB  (` +
    processes.map((p) => `${p.type} ${p.uss.toFixed(1)} / ${p.commit.toFixed(0)}`).join(', ') + ')';
};

const fill = `
  scrollTo(0, 1500);
  history.replaceState({ kept: 7 }, '');
  text.focus(); document.execCommand('insertText', false, 'typed');
  area.focus(); document.execCommand('insertText', false, 'two\\nlines');
  secret.focus(); document.execCommand('insertText', false, 'hidden');
  rich.focus(); document.execCommand('insertText', false, 'edited ');
  choice.value = 'c'; box.checked = true; scrollTo(0, 1500); 0`;
const state = '({ y: scrollY, text: text.value, area: area.value, choice: choice.value, box: box.checked, history: history.state?.kept })';
const filled = { y: 1500, text: 'typed', area: 'two\nlines', choice: 'c', box: true, history: 7 };
const renderers = () => app.getAppMetrics().filter((p) => p.type === 'Tab').length;

const checks = {
  // First, because Electron starts one spare renderer with the default session,
  // which only a sandboxed window can use.
  async 'no spare renderer, preload with Node.js'() {
    const win = await open({ sandbox: false, contextIsolation: false, nodeIntegration: true, preload: undefined, discardWhenHidden: 1 }, { url: '/second' });
    same(await run(win, 'typeof require("node:fs").readFileSync'), 'function', 'Node.js in the page');
    win.minimize();
    await next(win.webContents, 'did-discard');
    for (const wait of [1000, 5000]) { await sleep(wait); await noRenderer(`${wait} ms later`); }
    const load = next(win.webContents, 'did-finish-load');
    win.restore();
    await load;
    same(await run(win, 'typeof require("node:fs").readFileSync'), 'function', 'Node.js in the restored page');
    win.hide();
    await next(win.webContents, 'did-discard');
    await sleep(1000);
    await noRenderer('the second time');
    win.destroy();
    const other = await open({ sandbox: false, discardWhenHidden: 1 });
    other.minimize();
    await next(other.webContents, 'did-discard');
    await sleep(3000);
    await noRenderer('with a preload');
    const { painted } = await showAndTime(other, () => other.restore());
    other.destroy();
    return `first frame ${painted.toFixed(0)} ms after restore`;
  },

  async 'hidden for the time set, then shown'() {
    const win = await open({ discardWhenHidden: 2 });
    const { webContents: contents } = win;
    let details;
    contents.on('will-discard', (event) => { details = { reason: event.reason, hasUserInput: event.hasUserInput }; });
    await run(win, fill);
    same(await run(win, state), filled, 'state before');
    const [pid, frame] = [contents.getOSProcessId(), contents.mainFrame];
    const before = await memory();
    win.seen.length = 0;
    const start = performance.now();
    win.hide();
    await next(contents, 'did-discard', 20000);
    const waited = performance.now() - start;
    if (waited < 1900) throw new Error(`discarded after ${waited} ms`);
    await until(5000, 'without a renderer', () => !alive(pid));
    const gone = performance.now() - start;
    same(details, { reason: 'hidden', hasUserInput: true }, 'will-discard');
    same([contents.isDiscarded(), contents.isCrashed(), contents.isLoading(), contents.getTitle(), contents.getURL()],
      [true, false, false, 'Discard check', `${origin}/page`], 'the discarded page');
    // Long enough for a crash event or a spare renderer to turn up.
    await sleep(3000);
    sameSet(win.seen, ['will-discard', 'pagehide', 'did-discard'], 'events');
    same(renderers(), 0, 'renderers');
    log(`     before ${describe(before)}`);
    log(`     after  ${describe(await memory())}`);

    win.seen.length = 0;
    const times = await showAndTime(win);
    sameSet(win.seen.filter((e) => e !== 'did-stop-loading'), ['did-start-loading', 'preload', 'page true', 'dom-ready', 'did-finish-load'], 'events');
    same(contents.isDiscarded(), false, 'isDiscarded()');
    same(await run(win, state), filled, 'state after');
    same(await run(win, '[secret.value, rich.textContent]'), ['', 'rich'], 'what is not restored');
    if (contents.getOSProcessId() === pid) throw new Error('same process');
    // The connections to the app are back.
    same(await run(win, 'api.ask(21)'), 42, 'invoke');
    contents.send('message', 1);
    await next(events, 'log message 1');
    same(contents.mainFrame === frame && !frame.isDestroyed(), true, 'mainFrame');
    same(await frame.executeJavaScript('6 * 7'), 42, 'mainFrame.executeJavaScript()');
    win.destroy();
    return `gone ${gone.toFixed(0)} ms after hide; first frame ${times.painted.toFixed(0)} ms, loaded ${times.loaded.toFixed(0)} ms after show`;
  },

  async 'minimized and restored'() {
    const win = await open({ discardWhenHidden: 1 });
    win.minimize();
    await next(win.webContents, 'did-discard');
    await sleep(1500);
    same(win.webContents.isDiscarded(), true, 'isDiscarded()');
    const load = next(win.webContents, 'did-finish-load');
    win.restore();
    await load;
    win.destroy();
  },

  async 'shown again in time'() {
    const win = await open({ discardWhenHidden: 2 });
    for (let i = 0; i < 3; i++) {
      win.hide();
      await sleep(1200);
      win.show();
      await sleep(200);
    }
    await stays(win, 2500);
    win.destroy();
  },

  async 'state from just before discard()'() {
    const win = await open();
    win.hide();
    await run(win, fill);
    await discardNow(win);
    const load = next(win.webContents, 'did-finish-load');
    win.show();
    await load;
    same(await run(win, state), filled, 'state after');
    win.destroy();
  },

  async 'session history'() {
    const win = await open();
    await win.loadURL(`${origin}/second`);
    const { navigationHistory: history } = win.webContents;
    const back = next(win.webContents, 'did-finish-load');
    history.goBack();
    await back;
    win.hide();
    await discardNow(win);
    same([history.length(), history.getActiveIndex(), history.canGoForward()], [2, 0, true], 'history while discarded');
    const load = next(win.webContents, 'did-finish-load');
    win.show();
    await load;
    same(win.webContents.getURL(), `${origin}/page`, 'URL');
    const forward = next(win.webContents, 'did-finish-load');
    history.goForward();
    await forward;
    same(win.webContents.getURL(), `${origin}/second`, 'URL after goForward()');
    win.destroy();
  },

  async 'canceled by the app'() {
    const win = await open({ discardWhenHidden: 1 });
    win.webContents.on('will-discard', (event) => event.preventDefault());
    win.hide();
    await next(win.webContents, 'will-discard');
    await stays(win, 2500);
    same(win.seen.filter((e) => e === 'will-discard').length, 1, 'times asked');
    same(await win.webContents.discard(), false, 'discard()');
    same(await run(win, '6 * 7'), 42, 'the page');
    win.destroy();
  },

  async 'pages that have to stay'() {
    const wrong = [];
    const expect = async (what, test) => { try { await test(); } catch (e) { wrong.push(`${what}: ${e.message}`); } };
    const refused = (what, win) => expect(what, async () => {
      same(await win.webContents.discard(), false, 'discard()');
      win.destroy();
    });
    await refused('visible', await open());
    const hidden = async (preferences, options) => { const win = await open(preferences, options); win.hide(); return win; };
    await refused('backgroundThrottling', await hidden({ backgroundThrottling: false }));
    const loading = await hidden();
    loading.webContents.loadURL(`${origin}/slow`).catch(() => {});
    await refused('loading', loading);
    const blank = new BrowserWindow({ show: false });
    await blank.loadURL('about:blank');
    await refused('about:blank', blank);
    const call = await hidden();
    // Builds leave out WebRTC and Web Audio.
    if (await run(call, 'try { globalThis.pc = new RTCPeerConnection(); pc.createDataChannel("x"); true } catch { false }')) {
      await sleep(500);
      await refused('WebRTC', call);
    } else {
      call.destroy();
      log('     no WebRTC in this build: not checked');
    }
    if (process.env.WV3_CHECK_MEDIA === '1') {
      const sound = await hidden();
      same(await run(sound, `(globalThis.tone = new Audio('/tone')).play().then(() => 'yes', String)`), 'yes', 'played');
      await until(5000, 'audible', () => sound.webContents.isCurrentlyAudible());
      await refused('audible', sound);
    }

    // Without a listener nobody could save the text.
    const typed = await open({ discardWhenHidden: 1 });
    typed.webContents.removeAllListeners('will-discard');
    await run(typed, fill);
    typed.hide();
    await expect('user input', () => stays(typed, 3000));
    typed.destroy();
    // Apps use such windows as workers.
    const unseen = await open({ discardWhenHidden: 1 }, { show: false });
    await expect('never shown', () => stays(unseen, 3000));
    await expect('never shown', async () => same(await unseen.webContents.discard(), true, 'discard()'));
    unseen.destroy();
    const off = await open({ discardWhenHidden: false });
    off.hide();
    await expect('turned off', () => stays(off, 3000));
    off.destroy();
    if (wrong.length) throw new Error(wrong.join('; '));
  },

  async 'talking to a discarded page'() {
    const win = await open();
    const { webContents: contents } = win;
    win.hide();
    await discardNow(win);
    win.seen.length = 0;
    for (let i = 1; i <= 3; i++) contents.send('message', i);
    const { port1, port2 } = new MessageChannelMain();
    contents.postMessage('port', 41, [port2]);
    const reply = next(port1, 'message');
    port1.start();
    same((await reply)[0].data, 42, 'reply through the port');
    await until(2000, 'delivered', () => win.seen.filter((e) => e.startsWith('message')).length === 3);
    same(win.seen.filter((e) => e.startsWith('message')), ['message 1', 'message 2', 'message 3'], 'messages');
    same([win.isVisible(), contents.isDiscarded()], [false, false], 'after send()');

    await discardNow(win);
    same(await within(15000, 'result', run(win, 'document.wasDiscarded')), true, 'executeJavaScript()');
    await discardNow(win);
    same(await contents.insertCSS('a {}').then(() => 'done', (e) => e.message), 'The page is discarded', 'insertCSS()');
    same(contents.setPageFrozen(true), false, 'setPageFrozen()');
    same(await contents.mainFrame.executeJavaScript('1').then(() => 'done', () => 'rejected'), 'rejected', 'mainFrame.executeJavaScript()');
    same((await contents.capturePage()).isEmpty(), true, 'capturePage()');
    same(await contents.discard(), true, 'discard() again');
    const load = next(contents, 'did-finish-load');
    contents.setBackgroundThrottling(false);
    await load;
    win.destroy();
  },

  async 'messages restart the time'() {
    const win = await open({ discardWhenHidden: 2 });
    win.hide();
    for (let i = 0; i < 4; i++) {
      await sleep(1200);
      win.webContents.send('message', i);
    }
    same(win.webContents.isDiscarded(), false, 'discarded');
    await next(win.webContents, 'did-discard');
    win.destroy();
  },

  async 'frozen page'() {
    const win = await open({ discardWhenHidden: 2 });
    win.hide();
    same(win.webContents.setPageFrozen(true), true, 'setPageFrozen()');
    await next(win.webContents, 'did-discard');
    const load = next(win.webContents, 'did-finish-load');
    win.show();
    await load;
    same(await within(5000, 'timer', run(win, 'new Promise((r) => setTimeout(r, 50, 1))')), 1, 'timers after');
    win.destroy();
  },

  async 'WebContentsView in a visible window'() {
    const win = new BaseWindow({ width: 700, height: 500 });
    const views = [0, 1].map((i) => {
      const view = new WebContentsView({ webPreferences: { preload, discardWhenHidden: 1 } });
      view.seen = watch(view.webContents);
      win.contentView.addChildView(view);
      view.setBounds({ x: 350 * i, y: 0, width: 350, height: 500 });
      return view;
    });
    for (const { webContents } of views) await webContents.loadURL(`${origin}/page`);
    await sleep(500);
    views[1].setVisible(false);
    await next(views[1].webContents, 'did-discard');
    same(views[0].webContents.isDiscarded(), false, 'the other view');
    const load = next(views[1].webContents, 'did-finish-load');
    views[1].setVisible(true);
    await load;
    win.hide();
    await Promise.all(views.map((view) => next(view.webContents, 'did-discard')));
    const loads = views.map((view) => next(view.webContents, 'did-finish-load'));
    win.show();
    await Promise.all(loads);
    for (const { webContents } of views) webContents.close();
    win.destroy();
  },

  async 'closed while discarded'() {
    for (const [how, close] of Object.entries({ close: (win) => win.close(), destroy: (win) => win.destroy(), 'webContents.close': (win) => win.webContents.close() })) {
      const win = await open();
      win.hide();
      await discardNow(win);
      const closed = within(5000, `closed after ${how}`, new Promise((resolve) => win.once('closed', resolve)));
      close(win);
      await closed;
      await until(2000, 'destroyed', () => win.seen.includes('destroyed'));
      same(win.seen.includes('render-process-gone'), false, 'render-process-gone');
    }
    // In the middle of it.
    const win = await open();
    win.hide();
    const answer = win.webContents.discard();
    win.destroy();
    await within(5000, 'answer from discard()', answer);
  },

  async 'default from the command line'() {
    if (!app.commandLine.hasSwitch('webview3-discard-hidden')) return 'not checked: no --webview3-discard-hidden';
    const limit = 1000 * app.commandLine.getSwitchValue('webview3-discard-hidden') + 10000;
    // Shown by the constructor, and nothing else happens to it before.
    const plain = new BrowserWindow();
    plain.loadURL(`${origin}/second`);
    await next(plain.webContents, 'did-stop-loading');
    plain.minimize();
    await next(plain.webContents, 'did-discard', limit);
    plain.destroy();
    const win = await open();
    win.hide();
    await next(win.webContents, 'did-discard', limit);
    win.destroy();
  },

  // No dialog, and nothing that looks like closing the window.
  async 'beforeunload handlers'() {
    const wrong = [];
    for (const [name, goes] of Object.entries({ passive: true, navigate: true, 'prevent-default': false, 'return-text': false, 'in-frame': false, 'too-late': false })) {
      const win = await open({}, { url: `/${name}` });
      win.hide();
      win.seen.length = 0;
      let closing = false;
      let why;
      win.on('close', () => { closing = true; });
      win.webContents.on('discard-refused', (event) => { why = event.message; });
      const answer = await within(10000, 'answer from discard()', win.webContents.discard());
      await sleep(name === 'too-late' ? 1500 : 300);
      try {
        same(answer, goes, 'discard()');
        // The timer may ask a second time while the first answer is late.
        if (name === 'too-late') win.seen.splice(0, Infinity, ...new Set(win.seen));
        sameSet(win.seen, goes ? ['will-discard', 'beforeunload', 'pagehide', 'did-discard'] : ['will-discard', 'beforeunload'], 'events');
        same([closing, win.isDestroyed(), !why], [false, false, goes], 'closing, destroyed, no reason');
        if (goes) {
          const load = next(win.webContents, 'did-finish-load');
          win.show();
          await load;
        }
        same(win.webContents.getURL(), `${origin}/${name}`, 'URL');
        same(await run(win, '6 * 7'), 42, 'the page');
      } catch (e) {
        wrong.push(`${name}: ${e.message} (${why})`);
      }
      win.destroy();
    }
    if (wrong.length) throw new Error(wrong.join('; '));
  },

  async 'closed while its handlers are asked'() {
    for (let delay = 0; delay < 12; delay++) {
      const win = await open({}, { url: '/passive' });
      win.hide();
      win.webContents.discard();
      if (delay) await sleep(delay);
      const closed = within(5000, `closed, ${delay} ms after discard()`, new Promise((resolve) => win.once('closed', resolve)));
      win.close();
      await closed;
    }
  },

  async 'as soon as it is loaded'() {
    const win = new BrowserWindow({ show: false });
    await win.loadURL(`${origin}/second`);
    same(await win.webContents.discard(), true, 'discard() after loadURL()');
    win.destroy();
  },

  async '20 times'() {
    const win = await open();
    const browser = () => process.getProcessMemoryInfo().then((m) => m.private / 1024);
    const [painted, loaded, discarded] = [[], [], []];
    let commit;
    for (let i = 0; i < 20; i++) {
      win.hide();
      await run(win, `scrollTo(0, ${100 * i + 100}); 0`);
      const start = performance.now();
      await discardNow(win);
      discarded.push(performance.now() - start);
      same(renderers(), 0, 'renderers');
      const times = await showAndTime(win);
      painted.push(times.painted);
      loaded.push(times.loaded);
      same(await run(win, 'scrollY'), 100 * i + 100, 'scroll position');
      if (i === 4) commit = await browser();
    }
    same(win.seen.includes('render-process-gone'), false, 'render-process-gone');
    const grown = await browser() - commit;
    win.destroy();
    const range = (a) => `${median(a).toFixed(0)} (max ${Math.max(...a).toFixed(0)}) ms`;
    return `discard ${range(discarded)}, first frame ${range(painted)}, loaded ${range(loaded)}, main process ${grown.toFixed(1)} MiB commit in the last 15`;
  }
};

app.whenReady().then(async () => {
  const server = http.createServer((request, response) => {
    if (request.url === '/slow') return;
    const tone = request.url === '/tone';
    response.writeHead(200, { 'content-type': tone ? 'audio/wav' : 'text/html' });
    response.end(tone ? wave() : pages[request.url] ?? '');
  }).listen(0, '127.0.0.1');
  await next(server, 'listening');
  origin = `http://127.0.0.1:${server.address().port}`;
  log(`electron ${process.versions.electron}, ${process.argv.slice(1).filter((a) => a.startsWith('--')).join(' ')}`);
  let failed = 0;
  for (const [name, check] of Object.entries(checks)) {
    try {
      const note = await check();
      log(`PASS ${name}${note ? `: ${note}` : ''}`);
    } catch (e) {
      failed++;
      log(`FAIL ${name}: ${e.stack}`);
    }
    for (const win of BaseWindow.getAllWindows()) win.destroy();
    await sleep(300);
  }
  log(failed ? `${failed} FAILED` : 'ALL PASSED');
  app.exit(failed ? 1 : 0);
}).catch(fatal('setup'));
