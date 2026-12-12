document.querySelector('#versions').textContent =
  'Electron ' + window.versions.electron + '   /   Chromium ' + window.versions.chrome;
window.probe = async () => {
  const ctx = document.querySelector('canvas').getContext('2d');
  ctx.fillStyle = '#123456';
  ctx.fillRect(0, 0, 800, 400);
  await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  const paint = Date.now();
  const ipc = await window.ping(41);
  const t = performance.now();
  for (let i = 0; i < 10000; i++) {
    ctx.fillStyle = i % 2 ? '#408060' : '#ff9000';
    ctx.fillRect(i % 800, i % 400, 80, 40);
  }
  const pixel = ctx.getImageData(799, 399, 1, 1).data[3];
  const canvasMs = performance.now() - t;
  const start = performance.now();
  let sum = 0;
  for (let i = 0; i < 10000000; i++) sum = (sum + Math.imul(i, 31)) | 0;
  return { paint, ipc, pixel, canvasMs, sum, jsMs: performance.now() - start,
    isolated: typeof require === 'undefined', rtc: typeof RTCPeerConnection === 'function',
    wasm: WebAssembly.validate(new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0])) };
};

window.benchmarkTable = async () => {
  const ids = Uint32Array.from({ length: 4096 }, (_, i) => (i * 191) % 8192);
  const timings = {};
  const measure = async (key, read) => {
    const t = performance.now();
    const values = await read();
    timings[key] = performance.now() - t;
    if (values.length !== ids.length ||
        !ids.every((id, i) => values[i] === (Math.imul(id + 1, 2654435761) >>> 0))) {
      throw new Error('Incorrect table result');
    }
    document.getElementById(key).textContent = timings[key].toFixed(2) + ' ms';
  };
  await window.readRows(0);
  await window.readRows(ids.slice(0, 2));
  await measure('serialMs', async () => {
    const values = [];
    for (const id of ids) values.push(await window.readRows(id));
    return values;
  });
  await measure('parallelMs', async () => {
    const values = [];
    for (let i = 0; i < ids.length; i += 64) {
      values.push(...await Promise.all(Array.from(ids.subarray(i, i + 64), id => window.readRows(id))));
    }
    return values;
  });
  await measure('batchMs', () => window.readRows(ids));
  document.getElementById('state').textContent = '测试完成，三种读取方式返回的数据完全一致。';
  return timings;
};
