const { app } = require('electron');
const path = require('node:path');
const { ViewHost } = require('./view-host.cjs');
const { start } = require('./workspaces.cjs');

async function smoke(activate, host) {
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

start(
  (apps) => new ViewHost(apps, { capacity: 1, allowDebugger: true }),
  app.commandLine.hasSwitch('wv3-smoke') ? smoke : undefined
);
