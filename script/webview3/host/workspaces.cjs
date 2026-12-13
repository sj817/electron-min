const { app, Menu } = require('electron');
const path = require('node:path');

function start(createHost, onReady) {
  const ids = ['one', 'two', 'three'];
  const background = Boolean(onReady);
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
        ephemeral: background,
        setup(wc, url) {
          const allowed = (event) => event.senderFrame === wc.mainFrame && event.senderFrame.url === url;
          wc.ipc.handle('desk:status', (event) => {
            if (!allowed(event)) throw new Error('Unexpected frame');
            const metrics = app.getAppMetrics();
            return {
              id,
              chrome: process.versions.chrome,
              engine: process.versions.electron,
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
      if (!background) current.win.show();
      return current.win;
    }
    switching = true;
    try {
      const previous = current;
      const win = await host.open(id, { show: !background });
      current = { id, win };
      if (!watched.has(win)) {
        watched.add(win);
        win.once('closed', () => {
          if (current?.win === win && !quitting && !background) app.quit();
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

  if (!app.requestSingleInstanceLock()) {
    app.quit();
  } else {
    app.on('second-instance', () => {
      if (current && !background) current.win.show();
    });
    app.on('before-quit', () => {
      quitting = true;
    });
    app
      .whenReady()
      .then(async () => {
        Menu.setApplicationMenu(null);
        host = createHost(apps);
        if (onReady) await onReady(activate, host);
        else await activate('one');
      })
      .catch(fail);
  }
}

module.exports = { start };
