// Main-process host for a fixed set of trusted application frontends.
// No renderer can supply a path, register a preload, or select its partition.
const { BrowserWindow, session } = require('electron');
const { pathToFileURL } = require('node:url');

async function freeze(contents, allowDebugger) {
  if (
    !contents.backgroundThrottling ||
    contents.isLoading() ||
    contents.isCurrentlyAudible() ||
    contents.isBeingCaptured() ||
    contents.isDevToolsOpened() ||
    contents.debugger.isAttached()
  ) {
    return null;
  }

  if (typeof contents.setPageFrozen === 'function') {
    if (!contents.setPageFrozen(true)) return null;
    return { backend: 'native', resume: () => contents.setPageFrozen(false) };
  }
  // Optional experiment for stock Electron builds. Do not take over another
  // debugger. Keep the session attached only as long as the page is parked.
  if (
    !allowDebugger ||
    (await contents.executeJavaScriptInIsolatedWorld(9999, [{ code: 'document.visibilityState' }])) !== 'hidden'
  ) {
    return null;
  }
  const client = contents.debugger;
  if (client.isAttached() || contents.isDevToolsOpened()) return null;
  client.attach();
  const setState = (state) => client.sendCommand('Page.setWebLifecycleState', { state });
  try {
    await setState('frozen');
  } catch (error) {
    if (client.isAttached()) client.detach();
    throw error;
  }
  return {
    backend: 'cdp',
    async resume() {
      if (!client.isAttached()) throw new Error('Lost the parked page debugger');
      try {
        await setState('active');
      } finally {
        if (client.isAttached()) client.detach();
      }
    }
  };
}

class ViewHost {
  #apps = new Map();
  #live = new Map();
  #parked = new Map();
  #queues = new Map();
  #capacity;
  #allowDebugger;

  constructor(apps, { capacity = 1, allowDebugger = false } = {}) {
    if (!Number.isSafeInteger(capacity) || capacity < 0) throw new RangeError('Invalid capacity');
    this.#capacity = capacity;
    this.#allowDebugger = allowDebugger;
    for (const [id, config] of Object.entries(apps)) {
      if (!/^[a-z0-9-]{1,64}$/.test(id)) throw new Error('Invalid app ID');
      const url = pathToFileURL(config.entry).href;
      this.#apps.set(id, { ...config, url });
    }
  }

  // Keep lifecycle operations ordered per view. A slow navigation or preload
  // must not hold up an unrelated application's first window.
  #run(id, task) {
    const queue = this.#queues.get(id) || Promise.resolve();
    const pending = queue.then(task);
    const release = () => {
      if (this.#queues.get(id) === tail) this.#queues.delete(id);
    };
    const tail = pending.then(release, release);
    this.#queues.set(id, tail);
    return pending;
  }

  #drop(id, win) {
    if (this.#live.get(id) !== win) return;
    this.#parked.delete(id);
    this.#live.delete(id);
    if (!win.isDestroyed()) win.destroy();
  }

  open(id, { show = true } = {}) {
    return this.#run(id, async () => {
      const config = this.#apps.get(id);
      if (!config) throw new Error('Unknown app ID');
      let win = this.#live.get(id);
      const parked = this.#parked.get(id);
      if (parked) {
        // A concurrent park of another ID must not evict a resuming view.
        this.#parked.delete(id);
        try {
          await parked.resume();
        } catch (error) {
          this.#drop(id, win);
          throw error;
        }
      }
      if (!win) {
        win = new BrowserWindow({
          show: false,
          width: 900,
          height: 700,
          autoHideMenuBar: true,
          paintWhenInitiallyHidden: false,
          webPreferences: {
            session: session.fromPartition((config.ephemeral ? '' : 'persist:') + 'wv3-' + id),
            preload: config.preload,
            sandbox: true,
            nodeIntegration: false,
            contextIsolation: true
          }
        });
        this.#live.set(id, win);
        const wc = win.webContents;
        win.once('closed', () => this.#drop(id, win));
        wc.once('render-process-gone', () => {
          // Destroy outside the Chromium notification stack.
          setImmediate(() => this.#drop(id, win));
        });
        wc.setWindowOpenHandler(() => ({ action: 'deny' }));
        const checkNavigation = (event, target) => {
          if (target !== config.url) event.preventDefault();
        };
        wc.on('will-navigate', checkNavigation);
        wc.on('will-redirect', checkNavigation);
        try {
          await config.setup?.(wc, config.url);
          await wc.loadURL(config.url);
        } catch (error) {
          this.#drop(id, win);
          throw error;
        }
      }
      if (win.isDestroyed()) throw new Error('View closed during startup');
      if (show) win.show();
      return win;
    });
  }

  // Only explicitly disposable views can be evicted. Active views never count
  // against capacity. Apps must persist important state before parking.
  park(id) {
    return this.#run(id, async () => {
      const win = this.#live.get(id);
      if (!win) return false;
      if (this.#parked.has(id)) return this.#parked.get(id).backend;
      if (!this.#apps.get(id).canDiscard) return false;
      if (this.#capacity === 0) {
        this.#drop(id, win);
        return false;
      }
      const wasVisible = win.isVisible();
      win.hide();
      let parked;
      try {
        parked = await freeze(win.webContents, this.#allowDebugger);
      } finally {
        if (!parked && wasVisible && !win.isDestroyed()) win.show();
      }
      if (!parked || win.isDestroyed()) return false;
      this.#parked.set(id, parked);
      if (this.#parked.size > this.#capacity) {
        const oldest = this.#parked.keys().next().value;
        this.#drop(oldest, this.#live.get(oldest));
      }
      return parked.backend;
    });
  }

  close(id) {
    return this.#run(id, () => {
      const win = this.#live.get(id);
      if (win) this.#drop(id, win);
    });
  }

  closeAll() {
    return Promise.all([...this.#apps.keys()].map((id) => this.close(id)));
  }
}

module.exports = { ViewHost };
