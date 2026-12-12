const { app } = require('electron');
const path = require('node:path');
const { ViewHost } = require('./view-host.cjs');

const ids = ['one', 'two', 'three'];
const test = app.commandLine.hasSwitch('wv3-smoke');
let host;
let current;
let switching = false;
let quitting = false;
const watched = new WeakSet();

const apps = Object.fromEntries(
  ids.map((id) => [
    id,
    {
      entry: path.join(__dirname, 'desk.html'),
      preload: path.join(__dirname, 'desk-preload.cjs'),
      canDiscard: true,
      ephemeral: test,
      setup(wc, url) {
        const allowed = (event) => event.senderFrame === wc.mainFrame && event.senderFrame.url === url;
        wc.ipc.handle('desk:status', (event) => {
          if (!allowed(event)) throw new Error('Unexpected frame');
          const metrics = app.getAppMetrics();
          return {
            id,
            chrome: process.versions.chrome,
            pid: wc.getOSProcessId(),
            processes: metrics.length,
            privateKiB: metrics.reduce((sum, m) => sum + m.memory.privateBytes, 0)
          };
        });
        wc.ipc.on('desk:switch', (event, target) => {
          if (!allowed(event) || current?.id !== id || !ids.includes(target)) return;
          activate(target).catch(fail);
        });
      }
    }
  ])
);

async function activate(id) {
  if (switching || quitting) return;
  if (current?.id === id) {
    if (!test) current.win.show();
    return current.win;
  }
  switching = true;
  try {
    const previous = current;
    const win = await host.open(id, { show: !test });
    current = { id, win };
    if (!watched.has(win)) {
      watched.add(win);
      win.once('closed', () => {
        if (current?.win === win && !quitting && !test) app.quit();
      });
    }
    if (previous && !previous.win.isDestroyed()) {
      if (!(await host.park(previous.id))) await host.close(previous.id);
    }
    return win;
  } finally {
    switching = false;
  }
}

function fail(error) {
  console.error(error);
  app.exit(1);
}

async function smoke() {
  const assert = require('node:assert/strict');
  const one = await activate('one');
  const read = (win) => win.webContents.executeJavaScript('window.desk.status()');
  const first = await read(one);
  assert.equal(first.id, 'one');
  await one.webContents.executeJavaScript(`(() => {
    window.retained = 42;
    const note = document.querySelector('textarea');
    note.value = 'isolated sample';
    note.dispatchEvent(new Event('input'));
  })()`);
  const readNote = (win) => win.webContents.executeJavaScript("document.querySelector('textarea').value");
  assert.equal(await one.webContents.executeJavaScript("document.querySelector('h1').textContent"), '收件箱');
  const two = await activate('two');
  const second = await read(two);
  assert.equal(await readNote(two), '');
  assert.notEqual(second.pid, first.pid);
  const again = await activate('one');
  assert.equal(again, one);
  assert.equal(await again.webContents.executeJavaScript('window.retained'), 42);
  assert.equal(await readNote(again), 'isolated sample');
  const three = await activate('three');
  assert.equal((await read(three)).id, 'three');
  assert.equal(two.isDestroyed(), true);
  await activate('two');
  assert.equal(one.isDestroyed(), true);
  const restored = await activate('one');
  assert.equal(await readNote(restored), 'isolated sample');
  assert.equal(await restored.webContents.executeJavaScript('window.retained'), undefined);
  const report = { first, second, packaged: app.isPackaged, retained: true, evicted: true };
  require('node:fs').writeFileSync(path.join(app.getPath('userData'), 'wv3-smoke.json'), JSON.stringify(report));
  await host.closeAll();
  app.exit(0);
}

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (current && !test) current.win.show();
  });
  app.on('before-quit', () => {
    quitting = true;
  });
  app
    .whenReady()
    .then(async () => {
      host = new ViewHost(apps, { capacity: 1, allowDebugger: true });
      if (test) await smoke();
      else await activate('one');
    })
    .catch(fail);
}
