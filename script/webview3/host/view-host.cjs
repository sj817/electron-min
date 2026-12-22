const { ViewHost: NativeHost } = require('./native-host.cjs');

async function freezeWithDebugger(contents) {
  // Optional experiment for stock Electron builds. Do not take over another
  // debugger. Keep the session attached only as long as the page is parked.
  if ((await contents.executeJavaScriptInIsolatedWorld(9999, [{ code: 'document.visibilityState' }])) !== 'hidden') {
    return null;
  }
  const client = contents.debugger;
  if (!client || client.isAttached() || contents.isDevToolsOpened()) return null;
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

class ViewHost extends NativeHost {
  constructor(apps, { capacity = 1, allowDebugger = false } = {}) {
    super(apps, { capacity, fallback: allowDebugger ? freezeWithDebugger : undefined });
  }
}

module.exports = { ViewHost };
