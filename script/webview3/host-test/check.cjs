const { app } = require('electron');
const assert = require('node:assert/strict');
const { once } = require('node:events');
const path = require('node:path');
const { setTimeout: wait } = require('node:timers/promises');
const { ViewHost } = require('../host/view-host.cjs');

const ids = ['one', 'two', 'three'];
const apps = Object.fromEntries(
  ids.map((id) => [
    id,
    {
      entry: path.join(__dirname, 'page.html'),
      preload: path.join(__dirname, 'preload.cjs'),
      canDiscard: id !== 'three',
      setup(wc, url) {
        wc.ipc.handle('wv3:identity', (event) => {
          if (event.senderFrame !== wc.mainFrame || event.senderFrame.url !== url) {
            throw new Error('Unexpected client');
          }
          return id;
        });
      }
    }
  ])
);

let host;
const hidden = { show: false };
async function inspect(win, id) {
  const data = await win.webContents.executeJavaScript('window.check()');
  assert.equal(data.id, id);
  assert.equal(data.isolated, true);
  assert.deepEqual(data.pixel, [33, 118, 148, 255]);
  assert.equal(win.webContents.getLastWebPreferences().sandbox, true);
  return data;
}

async function open(id) {
  const start = performance.now();
  const win = await host.open(id, hidden);
  const data = await inspect(win, id);
  return { ms: performance.now() - start, pid: win.webContents.getOSProcessId(), data };
}

// Check a fresh compositor readback, not just the renderer's canvas buffer.
// Each color is used once, so a cached screenshot cannot pass the check.
async function readback() {
  const warm = [];
  const reload = [];
  let token = 0;
  const measure = async (id, samples) => {
    const red = ++token * 7;
    const start = performance.now();
    const win = await host.open(id, hidden);
    const wc = win.webContents;
    // Hidden windows with paintWhenInitiallyHidden disabled have no surface
    // until the compositor is activated. Apply the same policy to both arms.
    wc.backgroundThrottling = false;
    const { events } = await inspect(win, id);
    if (id === 'one') {
      assert.equal(win, one);
      assert.equal(events.length, 2 * (warm.length + 1));
      assert.deepEqual(
        events.slice(-2).map((e) => e.type),
        ['freeze', 'resume']
      );
    } else {
      assert.equal(events.length, 0);
    }
    await wc.executeJavaScript(`(() => {
      const c = document.querySelector('canvas').getContext('2d');
      c.fillStyle = 'rgb(${red}, 118, 148)';
      c.fillRect(16, 16, 64, 64);
      return new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve())));
    })()`);
    const until = performance.now() + 3000;
    for (;;) {
      const image = await wc.capturePage({ x: 48, y: 48, width: 8, height: 8 }).catch((error) => {
        if (!error.message.includes('surface not available') || performance.now() >= until) throw error;
        return null;
      });
      if (!image) {
        await wait(16);
        continue;
      }
      const pixel = image.toBitmap().subarray(0, 4);
      // Windows NativeImage bitmaps use BGRA byte order.
      if (pixel.equals(Buffer.from([148, 118, red, 255]))) break;
      assert.ok(performance.now() < until, 'Missing compositor update: ' + pixel.toString('hex'));
      await wait(16);
    }
    samples.push(performance.now() - start);
    wc.backgroundThrottling = true;
  };
  const one = await host.open('one', hidden);
  await inspect(one, 'one');
  for (let i = 0; i < 11; i++) {
    await host.close('two');
    // Capture and navigation can briefly keep the document active.
    const until = performance.now() + 2000;
    while (!(await host.park('one'))) {
      assert.ok(performance.now() < until, 'Cannot park after ' + i + ' readbacks');
      await wait(16);
    }
    await wait(100);
    if (i % 2) await measure('two', reload);
    await measure('one', warm);
    if (!(i % 2)) await measure('two', reload);
  }
  return { warm, reload };
}

async function lifecycle() {
  let release;
  const gate = new Promise((resolve) => {
    release = resolve;
  });
  const concurrent = new ViewHost({
    stalled: { ...apps.one, ephemeral: true, setup: () => gate },
    fast: { ...apps.two, ephemeral: true }
  });
  const slow = concurrent.open('stalled', hidden);
  const fast = await concurrent.open('fast', hidden);
  await inspect(fast, 'two');
  release();
  await slow;
  await concurrent.closeAll();
  await assert.rejects(host.open('unregistered', hidden), /Unknown app ID/);
  const [a, again] = await Promise.all([host.open('one', hidden), host.open('one', hidden)]);
  assert.equal(a, again);
  const b = await host.open('two', hidden);
  const wc = a.webContents;
  assert.notEqual(wc.session, b.webContents.session);
  assert.notEqual(wc.getOSProcessId(), b.webContents.getOSProcessId());
  await wc.session.cookies.set({ url: 'https://sample.invalid/', name: 'owner', value: 'one' });
  assert.equal((await b.webContents.session.cookies.get({ name: 'owner' })).length, 0);
  assert.equal((await wc.session.cookies.get({ name: 'owner' }))[0].value, 'one');
  await inspect(a, 'one');
  await inspect(b, 'two');
  const first = await inspect(a, 'one');
  wc.backgroundThrottling = false;
  assert.equal(await host.park('one'), false);
  wc.backgroundThrottling = true;
  if (process.env.WV3_REQUIRE_NO_DEBUG === '1') {
    if (process.versions.electron === '47.0.0-webview3.2') {
      assert.throws(() => wc.debugger.attach(), /Debugging is disabled in this build/);
      assert.equal(wc.debugger.isAttached(), false);
    } else {
      assert.equal('debugger' in wc, false);
    }
    wc.openDevTools({ activate: false });
    assert.equal(wc.isDevToolsOpened(), false);
  } else {
    wc.debugger.attach();
    assert.equal(await host.park('one'), false);
    assert.ok(wc.debugger.isAttached());
    wc.debugger.detach();
  }
  await wait(2300);
  const before = await inspect(a, 'one');
  assert.ok(before.ticks > first.ticks, 'Hidden timer did not run before freeze');
  const backend = await host.park('one');
  assert.ok(backend, 'Cannot freeze, hidden=' + before.hidden);
  assert.equal(await host.park('one'), backend);
  await wait(2300);
  const resumed = await open('one');
  assert.equal(resumed.pid, wc.getOSProcessId());
  const events = resumed.data.events;
  assert.deepEqual(
    events.map((e) => e.type),
    ['freeze', 'resume']
  );
  assert.equal(events[0].ticks, events[1].ticks);
  await wait(1600);
  assert.ok((await inspect(a, 'one')).ticks > resumed.data.ticks, 'Timer failed to resume');
  const warm = [];
  const reload = [];
  for (let i = 0; i < 15; i++) {
    assert.equal(await host.park('one'), backend);
    await wait(100);
    const next = await open('one');
    assert.equal(next.data.events.length, 4 + i * 2);
    warm.push(next.ms);
    await host.close('two');
    const recreated = await open('two');
    assert.equal(recreated.data.previous, 'two');
    reload.push(recreated.ms);
  }
  const third = await host.open('three', hidden);
  assert.equal(await host.park('three'), false);
  assert.equal(await host.park('one'), backend);
  assert.equal(await host.park('two'), backend);
  assert.ok(a.isDestroyed());
  assert.ok(!third.isDestroyed());
  const restored = await open('one');
  assert.equal(restored.data.previous, 'one');
  assert.equal(restored.data.events.length, 0);
  const [reopened, parked] = await Promise.all([host.open('two', hidden), host.park('one')]);
  assert.equal(parked, backend);
  await inspect(reopened, 'two');
  const [x, y] = await Promise.all([host.park('one'), host.open('one', hidden)]);
  assert.equal(x, backend);
  await inspect(y, 'one');
  const gone = once(y, 'closed');
  y.webContents.forcefullyCrashRenderer();
  await gone;
  const recovered = await open('one');
  assert.equal(recovered.data.previous, 'one');
  await inspect(third, 'three');
  const replacement = await host.open('one', hidden);
  assert.equal(await host.park('one'), backend);
  if (backend === 'cdp') {
    replacement.webContents.debugger.detach();
    await assert.rejects(host.open('one', hidden), /Lost the parked page debugger/);
    assert.ok(replacement.isDestroyed());
    await open('one');
  }
  return {
    backend,
    timerBefore: before.ticks - first.ticks,
    timerFrozen: events[1].ticks - events[0].ticks,
    warm,
    reload,
    events
  };
}

app.on('window-all-closed', () => {});
app
  .whenReady()
  .then(async () => {
    if (!process.send) throw new Error('Use the host benchmark runner');
    host = new ViewHost(apps, { capacity: 1, allowDebugger: process.env.WV3_REQUIRE_NATIVE !== '1' });
    process.on('message', async ({ op, id }) => {
      try {
        if (op === 'exit') {
          await host.closeAll();
          return app.exit(0);
        }
        let data;
        if (op === 'open') data = await open(id);
        else if (op === 'lifecycle') data = await lifecycle();
        else if (op === 'readback') data = await readback();
        else if (op === 'metrics') {
          data = app.getAppMetrics().map(({ pid, type, memory }) => ({
            pid,
            type,
            privateKiB: memory.privateBytes,
            workingKiB: memory.workingSetSize
          }));
        } else throw new Error('Invalid command');
        process.send({ data });
      } catch (error) {
        process.send({ error: error.stack });
      }
    });
    process.send({ data: { electron: process.versions.electron, chrome: process.versions.chrome } });
  })
  .catch((error) => {
    console.error(error);
    app.exit(1);
  });
