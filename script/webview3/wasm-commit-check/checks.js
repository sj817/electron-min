// Checks that run in the main process and, unchanged, in a page.
//   env.commit()     private commit of this process in MiB
//   env.lazy         whether --wasm-lazy-commit is expected to be in effect
//   env.worker(msgs) starts one worker per message, resolves to their results
//   env.extra        more checks, [name, function]
globalThis.wv3Checks = async (env, report) => {
  const MiB = 1 << 20;
  const PAGE = 65536;
  const options = { initial: 150 * 16, maximum: 160 * 16 };
  // Nothing is collected before the end, so that commit only changes for the reason under test.
  const keep = [];
  const create = () => {
    const w = wv3Module.instantiate(options);
    keep.push(w);
    return { w, heap: new Uint8Array(w.memory.buffer), start: env.commit() };
  };
  const assert = (condition, what) => { if (!condition) throw new Error(what); };
  const same = (a, b, what) => assert(Object.is(a, b), `${what}: ${a} instead of ${b}`);
  const traps = (f, what) => {
    let error;
    try { f(); } catch (e) { error = e; }
    assert(error instanceof WebAssembly.RuntimeError, `${what}: ${error || 'no exception'}`);
  };
  // The commit added since `start`; only large if the memory is not lazy.
  const small = (start, limit, what) => {
    const delta = env.commit() - start;
    if (env.lazy) assert(delta < limit, `${what} committed ${delta.toFixed(1)} MiB, expected less than ${limit}`);
    return `${what}: +${delta.toFixed(1)} MiB`;
  };

  const checks = [
    ['declare 150 MiB', () => {
      const before = env.commit();
      create();
      const delta = env.commit() - before;
      assert(env.lazy ? delta < 4 : delta > 145, `commit changed by ${delta.toFixed(1)} MiB`);
      return `commit ${before.toFixed(1)} -> ${(before + delta).toFixed(1)} MiB`;
    }],
    ['scattered writes', () => {
      const { w, heap, start } = create();
      const ints = new Int32Array(w.memory.buffer);
      const view = new DataView(w.memory.buffer);
      const at = [];
      for (let i = 0; i < 5; i++) at.push(i * 29 * MiB + i * 4100);
      at.forEach((a, i) => {
        w.store(a, i + 1);
        ints[(a + 9 * MiB) >> 2] = i + 1;
        view.setInt32(a + 17 * MiB + 2, i + 1, true);
      });
      at.forEach((a, i) => {
        same(ints[a >> 2], i + 1, 'written by wasm');
        same(w.load(a + 9 * MiB), i + 1, 'written by JS');
        same(w.load(a + 17 * MiB + 2), i + 1, 'written by DataView');
      });
      heap[heap.length - 1] = 9;
      same(w.load(heap.length - 4) >>> 24, 9, 'last byte');
      return small(start, 16, '16 writes');
    }],
    ['hot loops', () => {
      // Optimised JS and wasm code, descending as well as ascending.
      const { w, heap } = create();
      const f = (h, from, to, step) => { let s = 0; for (let i = from; step > 0 ? i < to : i > to; i += step) { s += h[i]; h[i] = 1; } return s; };
      for (let i = 0; i < 2000; i++) f(heap, 0, 512, 1);
      same(f(heap, 30 * MiB, 50 * MiB, 7), 0, 'ascending');
      same(f(heap, 90 * MiB, 70 * MiB, -7), 0, 'descending');
      same(f(heap, 30 * MiB, 50 * MiB, 7), Math.ceil(20 * MiB / 7), 'second pass');
      w.touch(100 * MiB, 120 * MiB, 64, 5);
      same(w.load(120 * MiB - 64), 5, 'wasm loop');
    }],
    ['untouched memory is zero', () => {
      const { w, heap } = create();
      for (let a = 3; a < 150 * MiB; a += 7 * MiB + 13) same(w.load(a), 0, `load(${a})`);
      same(heap[149 * MiB], 0, 'heap[]');
      same(new Float64Array(w.memory.buffer, 33 * MiB, 1000).reduce((x, y) => x + y), 0, 'Float64Array');
      assert(heap.slice(60 * MiB - 5, 61 * MiB).every((x) => x === 0), 'slice');
      same(heap.subarray(70 * MiB, 71 * MiB).findIndex((x) => x !== 0), -1, 'findIndex');
    }],
    ['out of bounds', () => {
      const { w, heap } = create();
      const end = heap.length;
      for (const a of [end, end - 3, end + 5 * MiB, -4, -1]) {
        traps(() => w.load(a), `load(${a})`);
        traps(() => w.store(a, -1), `store(${a})`);
      }
      for (const a of [0, 1, end - 4]) traps(() => w.loadFar(a), `loadFar(${a})`);
      traps(() => w.fill(end - 10, 1, 11), 'fill');
      traps(() => w.copy(end - 10, 0, 11), 'copy');
      traps(() => w.touch(end - MiB, end + 4, 4, 1), 'loop');
      same(heap[end - 1], 0, 'last byte');
      same(heap[end], undefined, 'heap[end]');
      heap[end] = 1;
      let error;
      try { heap.set([1, 2], end - 1); } catch (e) { error = e; }
      assert(error instanceof RangeError, 'set() beyond the end');
    }],
    ['grow', () => {
      const { w, heap } = create();
      w.store(140 * MiB, 77);
      same(w.grow(1), 150 * 16, 'grow(1)');
      same(heap.length, 0, 'old buffer');
      let size = w.memory.buffer.byteLength;
      same(size, 150 * MiB + PAGE, 'size');
      w.store(size - 4, 1);
      traps(() => w.store(size, 1), 'after grow(1)');
      const start = env.commit();
      same(w.memory.grow(8 * 16), 150 * 16 + 1, 'memory.grow(8 MiB)');
      const note = small(start, 1, 'grow by 8 MiB');
      size = w.memory.buffer.byteLength;
      same(w.load(size - 4), 0, 'new memory');
      w.store(size - 4, 3);
      same(new Uint8Array(w.memory.buffer)[size - 4], 3, 'written after growing');
      traps(() => w.load(size), 'after growing');
      same(w.grow(10000), -1, 'grow beyond the maximum');
      same(w.load(140 * MiB), 77, 'old contents');
      return note;
    }],
    ['memory.fill and memory.copy', () => {
      const { w, heap } = create();
      w.fill(40 * MiB - 100000, 0xab, 5 * MiB);
      same(heap[40 * MiB - 100001], 0, 'before fill');
      same(heap[40 * MiB - 100000], 0xab, 'fill start');
      same(heap[45 * MiB - 100001], 0xab, 'fill end');
      same(heap[45 * MiB - 100000], 0, 'after fill');
      for (let i = 0; i < 1000; i++) heap[80 * MiB - 500 + i] = i;
      w.copy(100 * MiB - 777, 80 * MiB - 500, 3 * MiB);
      for (let i = 0; i < 1000; i++) same(heap[100 * MiB - 777 + i], i & 255, 'copy');
      w.copy(100 * MiB - 767, 100 * MiB - 777, 3 * MiB);
      for (let i = 0; i < 1000; i++) same(heap[100 * MiB - 767 + i], i & 255, 'overlapping copy');
      heap.copyWithin(120 * MiB, 80 * MiB - 500, 80 * MiB + 500);
      same(heap[120 * MiB + 999], 999 & 255, 'copyWithin');
      heap.fill(6, 130 * MiB - 9, 130 * MiB + 9);
      same(heap[130 * MiB + 8], 6, 'TypedArray fill');
    }],
    ['text and streams keep it lazy', async () => {
      const { heap, start } = create();
      const text = 'Grüße, 世界! '.repeat(5000);
      const utf8 = new TextEncoder().encode(text);
      heap.set(utf8, 30 * MiB - 11);
      same(new TextDecoder().decode(heap.subarray(30 * MiB - 11, 30 * MiB - 11 + utf8.length)), text, 'decode');
      same(new TextDecoder().decode(heap.subarray(50 * MiB, 50 * MiB + 100000)), '\0'.repeat(100000), 'decode of untouched memory');
      const target = heap.subarray(70 * MiB - 11, 71 * MiB);
      same(new TextEncoder().encodeInto(text, target).written, utf8.length, 'encodeInto');
      same(new TextDecoder().decode(target.subarray(0, utf8.length)), text, 'encodeInto contents');
      return small(start, 16, 'text');
    }],
    ['random values and blobs', async () => {
      const { heap, start } = create();
      const random = crypto.getRandomValues(heap.subarray(90 * MiB - 30000, 90 * MiB + 30000));
      assert(random.some((x) => x) && heap.subarray(90 * MiB, 90 * MiB + 30000).some((x) => x), 'getRandomValues');
      const blob = await new Blob([random, heap.subarray(110 * MiB, 110 * MiB + 100000)]).arrayBuffer();
      const bytes = new Uint8Array(blob);
      assert(bytes.length === 160000 && random.every((x, i) => x === bytes[i]) && bytes[159999] === 0, 'Blob');
      const delta = env.commit() - start;
      // Node asks for the whole buffer here; Blink does not.
      if (env.lazy && env.name === 'page') assert(delta < 16, `committed ${delta.toFixed(1)} MiB`);
      return `+${delta.toFixed(1)} MiB`;
    }],
    ['memory64', () => {
      const before = env.commit();
      let memory;
      try { memory = new WebAssembly.Memory({ address: 'i64', initial: 2400n, maximum: 2500n }); } catch (e) { return `skipped: ${e.message}`; }
      keep.push(memory);
      const note = small(before, 4, 'declared 150 MiB');
      const heap = new Uint8Array(memory.buffer);
      heap[100 * MiB] = 4;
      same(heap[100 * MiB] + heap[120 * MiB], 4, 'contents');
      return note;
    }],
    ['postMessage of a view', async () => {
      // The clone contains the whole buffer, not only the view.
      const { heap } = create();
      heap[20 * MiB] = 21;
      heap[21 * MiB - 1] = 22;
      const [result] = await env.worker([{ job: 'view', view: heap.subarray(20 * MiB, 21 * MiB), first: 21, last: 22 }]);
      same(result, true, 'worker');
    }],
    ['shared memory and two workers', async () => {
      const before = env.commit();
      const memory = new WebAssembly.Memory({ ...options, shared: true });
      keep.push(memory);
      const note = small(before, 4, 'declared 150 MiB');
      const message = { job: 'shared', memory, options: { ...options, shared: true } };
      const results = await env.worker([message, { ...message, grow: true }]);
      results.forEach((result) => same(result, true, 'worker'));
      const w = wv3Module.instantiate(message.options, memory);
      for (let a = 0; a < 100 * MiB; a += 16384) if (w.load(a) !== 2 || w.load(a + 8) !== 2) throw new Error(`${w.load(a)} ${w.load(a + 8)} at ${a}`);
      same(memory.buffer.byteLength, 154 * MiB, 'grown size');
      same(w.load(154 * MiB - 4), 0, 'grown memory');
      traps(() => w.load(154 * MiB), 'beyond the grown size');
      return note;
    }],
    ...env.extra,
    ['throughput', () => {
      const rows = [];
      for (let round = 0; round < 3; round++) {
        for (const kind of ['wasm', 'js']) {
          const { w, heap } = create();
          const pass = kind === 'wasm' ? () => w.touch(0, 100 * MiB, 64, 1) : () => heap.fill(1, 0, 100 * MiB);
          const t = [performance.now()];
          for (let i = 0; i < 2; i++) { pass(); t.push(performance.now()); }
          rows.push(`${kind} ${(t[1] - t[0]).toFixed(1)}/${(t[2] - t[1]).toFixed(1)}`);
        }
      }
      return `ms for the first/second pass over 100 MiB: ${rows.join(', ')}`;
    }]
  ];
  let failed = 0;
  for (const [name, check] of checks) {
    let line;
    try {
      const note = await check({ create, assert, same, small, MiB });
      line = `PASS ${env.name}: ${name}${note ? ` (${note})` : ''}`;
    } catch (e) {
      failed++;
      line = `FAIL ${env.name}: ${name}: ${e.stack || e}`;
    }
    report(line);
  }
  return failed;
};
