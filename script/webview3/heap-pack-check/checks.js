// Every check gives the same answer whenever it is asked. main.cjs asks for the
// answers once, waits until V8 has packed the heap (--idle-heap-packing), and
// makes one check the first thing that runs afterwards. Runs in the main
// process, in a worker thread, in a page and in an isolated world.
globalThis.heapPackChecks = (where) => {
  const node = typeof process === 'object' && !!process.versions?.node && typeof require === 'function';
  const hash = (text) => { let h = 7; for (let i = 0; i < text.length; i++) h = (h * 31 + text.charCodeAt(i)) | 0; return h; };
  let seed = 12345;
  const random = () => (seed = (seed * 1103515245 + 12345) & 0x7fffffff);

  // About 6 MB of all sorts of objects that stay alive.
  const graph = [];
  for (let i = 0; i < 12000; i++) {
    const r = random();
    graph.push({
      id: i, text: `item ${r} `.repeat(3), wide: '中文' + r, half: r / 2, big: BigInt(r) * 12345678901234567890n, list: [r, r + 0.5, `${i}`],
      map: i % 50 ? null : new Map([[r, i], ['k' + i, { r }]]), set: i % 50 ? null : new Set([r, i, 'x']), bytes: i % 20 ? null : new Uint8Array(32).fill(i),
      f: i % 10 ? null : new Function('a', `return a + ${i}`), date: i % 30 ? null : new Date(r), weak: i % 30 ? null : new WeakRef(graph[i - 1] ?? graph), sym: Symbol.for('s' + (i % 100))
    });
  }
  const large = Array.from({ length: 100000 }, (_, i) => i % 3 ? i : { i });
  const doubles = Array.from({ length: 50000 }, (_, i) => i / 7);
  const one = (o) => [o.id, o.text, o.wide, o.half, o.big, o.list.join(), o.map && [...o.map].map(([k, v]) => k + JSON.stringify(v)).join(), o.set && [...o.set].join(),
    o.bytes && o.bytes.reduce((a, b) => a + b, 0), o.f?.(1), o.date?.toISOString(), !!o.weak?.deref(), o.sym.toString()].join('|');
  const garbage = (n = 300000) => { let keep; for (let i = 0; i < n; i++) keep = [i, keep && i]; return keep.length; };

  const checks = {
    // A few scattered objects, and then everything.
    sparse: () => [17, 5000, 11999, 6001].map((i) => one(graph[i])).join('\n'),
    everything: () => hash(graph.map(one).join('\n')) + ':' + large.reduce((s, x) => s + (typeof x === 'number' ? x : x.i), 0) + ':' + doubles.reduce((a, b) => a + b),
    // References from old to new objects, which only the write barrier knows of, and a young GC.
    writeBarrier: () => {
      for (let i = 0; i < graph.length; i += 97) graph[i].extra = { i, text: 'new ' + i };
      garbage();
      let sum = 0;
      for (let i = 0; i < graph.length; i += 97) { sum += graph[i].extra.i + graph[i].extra.text.length; delete graph[i].extra; }
      return sum;
    },
    // Allocates in old space right away, from free lists that are packed.
    pretenured: () => { const a = new Array(20000).fill(0).map((_, i) => 'p' + i); const b = structuredClone(graph.slice(0, 300).map(({ text, half, list }) => ({ text, half, list }))); return a.length + hash(JSON.stringify(b)); },
    // Optimizing compilers on background threads.
    tierUp: () => {
      const f = new Function('list', 'let s = 0; for (let i = 0; i < list.length; i++) { const x = list[i]; s += typeof x === "number" ? x : x.i; } return s;');
      let r = 0; for (let i = 0; i < 200; i++) r = f(large);
      return r;
    },
    regexps: () => graph[500].text.replace(/(\d)(\d)/g, '$2$1') + graph.filter((o) => /77\d+ /.test(o.text)).length,
    errors: () => { try { null.x; } catch (e) { return e.message + e.stack.split('\n')[1].includes('checks.js'); } },
    async: async () => { const out = []; await Promise.all(graph.slice(0, 50).map(async (o) => { await null; out.push(o.id); })); await new Promise((resolve) => setTimeout(resolve, 5)); return out.join(); },
    wasm: async () => {
      const bytes = new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0, 1, 7, 1, 96, 2, 127, 127, 1, 127, 3, 2, 1, 0, 7, 7, 1, 3, 97, 100, 100, 0, 0, 10, 9, 1, 7, 0, 32, 0, 32, 1, 106, 11]);
      const { instance } = await WebAssembly.instantiate(bytes); return instance.exports.add(20, 22);
    }
  };

  if (node) {
    const fs = require('node:fs'); const os = require('node:os'); const path = require('node:path'); const v8 = require('node:v8'); const vm = require('node:vm'); const crypto = require('node:crypto');
    v8.setFlagsFromString('--expose-gc');
    const file = path.join(os.tmpdir(), `heap-pack-${process.pid}-${where}.txt`);
    const text = 'short on-heap text ' + where; const small = Uint8Array.from({ length: 40 }, (_, i) => i); const target = new Uint8Array(40);
    // Data on the V8 heap that ends up in system calls. A system call fails for a
    // pointer to packed memory, so these must have copied or touched it before.
    checks.systemCalls = () => {
      const fd = fs.openSync(file, 'w+');
      fs.writeSync(fd, small); fs.writeSync(fd, text); fs.writeSync(fd, graph[4000].wide);
      fs.readSync(fd, target, 0, 40, 0); fs.closeSync(fd);
      const back = fs.readFileSync(file); crypto.randomFillSync(target.subarray(0, 8)); fs.unlinkSync(file);
      return hash(back.toString('latin1')) + crypto.createHash('sha1').update(small).update(text).digest('hex');
    };
    checks.asyncFiles = async () => { await fs.promises.writeFile(file + 'a', graph[4001].text); const r = await fs.promises.readFile(file + 'a', 'utf8'); await fs.promises.unlink(file + 'a'); return r; };
    checks.heapSnapshot = async () => { let n = 0; for await (const part of v8.getHeapSnapshot()) n += part.length; return n > 1e6; };
    checks.statistics = () => v8.getHeapSpaceStatistics().length + (v8.getHeapStatistics().used_heap_size > 5e6 ? ' ok' : ' too small');
    checks.fullGc = () => { vm.runInNewContext('gc')(); return hash(graph.map(one).join('\n')); };
    checks.minorGc = () => { vm.runInNewContext('gc')({ type: 'minor' }); return one(graph[9000]); };
    const source = graph.slice(0, 2000).map((o) => `function f${o.id}(a) { return a + ${o.id}; }`).join('\n') + '\nf1(1) + f1999(1)';
    const cachedData = new vm.Script(source, { produceCachedData: true }).createCachedData();
    checks.codeCache = () => { const s = new vm.Script(source, { cachedData }); return s.cachedDataRejected + ':' + s.runInThisContext(); };
  }

  if (typeof document === 'object') {
    // Objects of Blink, for --idle-cppheap-packing.
    const root = document.createElement('div');
    for (let i = 0; i < 4000; i++) { const e = document.createElement(i % 2 ? 'span' : 'p'); e.textContent = 't' + i; e.dataset.i = i; e.className = 'c' + (i % 7); root.append(e); }
    document.body.append(root);
    let clicks = 0; root.addEventListener('click', (e) => { clicks += Number(e.target.dataset.i); });
    checks.dom = () => { clicks = 0; root.children[1234].click(); return [clicks, root.querySelectorAll('.c3').length, root.children[3999].textContent, getComputedStyle(root.children[10]).display, root.innerHTML.length].join(); };
    checks.domChanges = () => { const e = document.createElement('b'); e.textContent = 'x'; root.children[2000].append(e); const r = root.getBoundingClientRect().height > 0; const n = root.querySelectorAll('b').length; e.remove(); return r + ':' + n; };
    // These hand objects to other threads. The build has no Web Audio.
    checks.digest = async () => [...new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(graph[1].text)))].join();
    checks.blob = async () => (await new Blob([graph[2].text, graph[3].wide]).text()).length;
    if (typeof OffscreenCanvas === 'function') checks.image = async () => { const c = new OffscreenCanvas(20, 20); const g = c.getContext('2d'); g.fillStyle = '#123456'; g.fillRect(0, 0, 20, 20); const b = await createImageBitmap(await c.convertToBlob()); g.clearRect(0, 0, 20, 20); g.drawImage(b, 0, 0); return g.getImageData(5, 5, 1, 1).data.join(); };
    if (typeof OfflineAudioContext === 'function') checks.audio = async () => { const a = new OfflineAudioContext(1, 4410, 44100); const o = a.createOscillator(); o.connect(a.destination); o.start(); return (await a.startRendering()).length; };
    checks.pageWorker = () => new Promise((resolve, reject) => { const w = new Worker(URL.createObjectURL(new Blob(['onmessage = (e) => postMessage(e.data.length)']))); w.onmessage = (e) => { w.terminate(); resolve(e.data); }; w.onerror = reject; w.postMessage(graph[4].text); });
    // Runs in the world of the page, so an isolated world cannot see the result.
    if (where === 'page') checks.streamedScript = () => new Promise((resolve, reject) => { const s = document.createElement('script'); s.src = 'hot.js?' + Math.random(); s.async = true; s.onload = () => { s.remove(); resolve(globalThis.hot400(1, 2)); }; s.onerror = reject; document.head.append(s); });
  }
  return checks;
};
