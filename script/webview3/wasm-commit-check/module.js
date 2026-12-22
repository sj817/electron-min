// A hand-assembled module. Loaded by the main process, the page and all workers.
(() => {
  const u = (n) => { const out = []; do { out.push((n & 127) | (n > 127 ? 128 : 0)); n = Math.floor(n / 128); } while (n); return out; };
  const vec = (items) => [...u(items.length), ...items.flat()];
  const section = (id, items) => { const body = vec(items); return [id, ...u(body.length), ...body]; };
  const str = (s) => vec([...s].map((c) => c.charCodeAt(0)));
  const I32 = 0x7f;
  const get = (i) => [0x20, i];
  // [name, number of i32 parameters, returns an i32, code]
  const functions = [
    ['load', 1, true, [...get(0), 0x28, 0, 0]],
    // The largest static offset: relies on the guard region alone.
    ['loadFar', 1, true, [...get(0), 0x28, 0, ...u(0xffffffff)]],
    ['store', 2, false, [...get(0), ...get(1), 0x36, 0, 0]],
    ['fill', 3, false, [...get(0), ...get(1), ...get(2), 0xfc, 11, 0]],
    ['copy', 3, false, [...get(0), ...get(1), ...get(2), 0xfc, 10, 0, 0]],
    ['grow', 1, true, [...get(0), 0x40, 0]],
    // for (; p0 < p1; p0 += p2) *p0 = p3
    ['touch', 4, false, [0x03, 0x40, ...get(0), ...get(3), 0x36, 2, 0,
      ...get(0), ...get(2), 0x6a, 0x22, 0, ...get(1), 0x49, 0x0d, 0, 0x0b]],
    // for (; p0 < p1; p0 += p2) atomically *p0 += p3
    ['add', 4, false, [0x03, 0x40, ...get(0), ...get(3), 0xfe, 0x1e, 2, 0, 0x1a,
      ...get(0), ...get(2), 0x6a, 0x22, 0, ...get(1), 0x49, 0x0d, 0, 0x0b]]
  ];
  // With `shared`, the memory is imported as e.m.
  const bytes = ({ initial = 0, maximum, shared = false }) => new Uint8Array([
    0, 0x61, 0x73, 0x6d, 1, 0, 0, 0,
    ...section(1, functions.map(([, params, result]) => [0x60, ...vec(Array(params).fill([I32])), ...vec(result ? [[I32]] : [])])),
    ...(shared ? section(2, [[...str('e'), ...str('m'), 2, 3, ...u(initial), ...u(maximum)]]) : []),
    ...section(3, functions.map((_, i) => u(i))),
    ...(shared ? [] : section(5, [[1, ...u(initial), ...u(maximum)]])),
    ...section(7, [...functions.map(([name], i) => [...str(name), 0, ...u(i)]), [...str('memory'), 2, 0]]),
    ...section(10, functions.map(([, , , code]) => { const body = [0, ...code, 0x0b]; return [...u(body.length), ...body]; }))
  ]);
  const instantiate = (options, memory) =>
    new WebAssembly.Instance(new WebAssembly.Module(bytes(options)), memory ? { e: { m: memory } } : {}).exports;
  globalThis.wv3Module = { instantiate };
})();
