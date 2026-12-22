// Runs as a web worker and as a node:worker_threads worker.
(async () => {
  const node = typeof require === 'function' && typeof importScripts !== 'function';
  const port = node ? require('node:worker_threads').parentPort : self;
  if (node) require('./module.js'); else importScripts('module.js');
  const MiB = 1 << 20;

  const jobs = {
    // Checks the received copy of a view.
    view: ({ view, first, last }) => view[0] === first && view[view.length - 1] === last && view[view.length >> 1] === 0,
    // Adds to the same addresses as the other worker; one of them grows the memory meanwhile.
    shared: ({ memory, options, grow }) => {
      const w = wv3Module.instantiate(options, memory);
      for (let mib = 0; mib < 100; mib += 10) {
        if (grow && mib === 50) w.grow(64);
        w.add(mib * MiB, (mib + 10) * MiB, 16384, 1);
        const heap = new Int32Array(memory.buffer);
        for (let i = mib * MiB + 8; i < (mib + 10) * MiB; i += 16384) Atomics.add(heap, i >> 2, 1);
      }
      return true;
    },
    // Reads and writes a file straight from and into memory that was never touched.
    opfs: async ({ options }) => {
      if (!navigator.storage?.getDirectory) return 'skipped: no origin private file system';
      const heap = new Uint8Array(wv3Module.instantiate(options).memory.buffer);
      const name = 'wasm-commit-check';
      const root = await navigator.storage.getDirectory();
      const file = await (await root.getFileHandle(name, { create: true })).createSyncAccessHandle();
      const n = 300000;
      const zeros = file.write(heap.subarray(20 * MiB, 20 * MiB + n), { at: 0 });
      file.write(new Uint8Array([7]), { at: n - 1 });
      const read = file.read(heap.subarray(60 * MiB + 1, 60 * MiB + 1 + n), { at: 0 });
      file.close();
      await root.removeEntry(name);
      return zeros === n && read === n && heap[60 * MiB + n] === 7;
    }
  };

  const onMessage = async (data) => {
    try { port.postMessage({ result: await jobs[data.job](data) }); } catch (e) { port.postMessage({ result: String(e.stack || e) }); }
  };
  if (node) port.on('message', onMessage); else port.onmessage = (e) => onMessage(e.data);
})();
