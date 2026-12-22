// Every case returns a function that must give the same results before and
// after the code behind it was discarded and compiled again. Shared by the main
// process, a page, a page in an isolated world, a worker thread and a vm context.
globalThis.idleHeapCases = () => {
  const warm = (f, n = 20000) => { let r; for (let i = 0; i < n; i++) r = f(i); return r; };
  const cases = {};

  cases.closures = () => {
    const make = (a) => { let n = 0; const inner = (x) => { n += x; return () => n * a; }; return inner; };
    const list = [make(2), make(3), make(5)];
    warm((i) => list[i % 3](i & 1)());
    let calls = 0;
    return () => { calls++; const before = list.map((f) => f(0)()); return JSON.stringify(list.map((f, i) => f(1)() - before[i])) + (calls > 0); };
  };

  cases.optimized = () => {
    const add = (o, i) => o.x + o.y * i;
    const sum = (list) => { let s = 0; for (let i = 0; i < list.length; i++) s += add(list[i], i); return s; };
    const points = Array.from({ length: 50 }, (_, i) => ({ x: i, y: i / 2 }));
    warm(() => sum(points), 30000);
    return () => sum(points);
  };

  cases.generators = () => {
    const make = function * (n) { let got = 0; try { while (true) got += (yield got + n) ?? 1; } finally { n = -1; } };
    warm((i) => { const g = make(i); g.next(); g.next(2); return g.return(3).value; }, 3000);
    const suspended = make(100); suspended.next();
    let last = 100;
    return () => { const v = suspended.next(7).value; const step = v - last; last = v; const fresh = make(1); return [step, fresh.next().value, fresh.next(4).value, fresh.return(9).value].join(); };
  };

  // The outer functions run all the time and keep their code. No closure of the
  // inner ones is left, so their code goes, and then they are created again. How
  // often they were called decides which kind of code they had.
  cases.closuresOfRunningCode = () => {
    const outers = [];
    for (const calls of [1, 10, 40, 100, 200, 400, 800, 1600, 5000]) {
      const outer = new Function('calls', `
        if (!calls) return 0;
        const square = (x) => { if (x < 0) return new Error('stack').stack.length > 0; let r = 0; for (const y of [x, 2]) r += y * x; return r; };
        const box = function (v) { this.v = v; };
        let sum = 0;
        for (let i = 0; i < calls; i++) sum += square(i & 7) + new box(i).v;
        return sum + ':' + square(-1);`);
      outers.push([outer, calls]);
      outer(calls);
    }
    setInterval(() => { for (const [outer] of outers) outer(0); }, 100);
    return () => outers.map(([outer, calls]) => outer(calls)).join();
  };

  cases.async = () => {
    let release = null;
    const waiter = async (x) => { let r = 0; for (;;) { r = x + await new Promise((resolve) => { release = resolve; }); seen.push(r); } };
    const seen = [];
    waiter(10);
    const work = async (x) => { try { await null; if (x === 3) throw new Error('three'); return x * 2; } catch (e) { return e.message; } };
    return async () => {
      seen.length = 0; release(5); await null; await null; await null;
      return seen.join() + '|' + (await Promise.all([1, 2, 3].map(work))).join();
    };
  };

  cases.asyncGenerators = () => {
    const make = async function * () { for (let i = 0; i < 4; i++) { await null; yield i * i; } };
    return async () => { const out = []; for await (const v of make()) out.push(v); return out.join(); };
  };

  cases.classes = () => {
    class Base { static count = 0; #secret = 41; constructor() { Base.count++; } get secret() { return this.#secret; } static { this.tag = 'T'; } bump() { return ++this.#secret; } static has(o) { return #secret in o; } }
    class Derived extends Base { field = super.secret + 1; ['computed' + 1]() { return super.bump() + this.field; } get [Symbol.toStringTag]() { return 'D'; } }
    warm(() => new Derived().computed1(), 5000);
    return () => { const d = new Derived(); return [d.computed1(), d.field, Base.tag, Base.has(d), Base.has({}), String(d), Derived.name, Derived.length].join(); };
  };

  cases.dynamic = () => {
    const made = new Function('a', 'b', 'return ((c) => a * b + c)(1)');
    const evaluated = (0, eval)('(function outer(x) { function inner(y) { return x + y } return inner })');
    const local = 7; const direct = eval('(z) => z + local');
    warm((i) => made(i, 2) + evaluated(i)(1) + direct(i), 5000);
    return () => [made(3, 4), evaluated(1)(2), direct(1), made.toString().length, evaluated.toString().length].join();
  };

  cases.regexps = () => {
    const re = /(\w+)@(\w+)\.com/g; const sticky = /a+/y; const named = /(?<y>\d{4})-(?<m>\d\d)/u; const back = /(['"])(.*?)\1/;
    const text = 'x@y.com, foo@bar.com 中 a@b.com';
    warm(() => text.replace(re, '$2'), 3000);
    return () => { sticky.lastIndex = 1; return [text.replace(re, '$2'), [...text.matchAll(re)].length, sticky.exec('baab')?.[0], '2026-12'.match(named).groups.m, back.exec('say "hi"')[2], re.test('q@w.com'), re.lastIndex, (re.lastIndex = 0)].join(); };
  };

  cases.arrays = () => {
    const smi = []; const doubles = []; const holey = []; const mixed = [1, 'a', {}]; const empty = []; const literal = () => [1, 2, 3];
    for (let i = 0; i < 100; i++) { smi.push(i); doubles.push(i + 0.5); holey[i * 2] = i; mixed.push(i); }
    for (let i = 0; i < 40; i++) { empty.push(i); } empty.length = 0;
    let n = 0;
    return () => {
      n++;
      for (const list of [smi, doubles, holey, mixed, empty]) list.push(n);
      const r = [smi.length - n, doubles.length - n, holey.length - n, mixed.length - n, empty.length - n, smi[99], doubles[99], holey[198], holey[197], mixed[50], smi.at(-1) - n, empty.at(-1) - n, literal().concat(4).join('')].join();
      smi.unshift(smi.shift()); smi.splice(50, 0); return r;
    };
  };

  cases.recursion = () => {
    const fib = (n) => n < 2 ? n : fib(n - 1) + fib(n - 2);
    const deep = function f(n) { return n === 0 ? 0 : 1 + f(n - 1); };
    fib(20);
    return () => fib(18) + deep(2000);
  };

  cases.errors = () => {
    function thrower() { throw new RangeError('boom'); }
    const nested = () => { try { thrower(); } catch (e) { return e.stack.split('\n').slice(0, 3).map((l) => l.replace(/\(.*[\\/]/, '(').trim()).join(';'); } };
    warm(nested, 200);
    return () => nested();
  };

  cases.literals = () => {
    const tag = (strings, ...values) => ({ strings, text: strings.raw.join('-') + values.join() });
    const site = (v) => tag`a${v}b\n${v}`;
    const first = site(1).strings;
    const boilerplate = () => ({ a: [1, 2, { b: [3.5, 4] }], c: /x/g, d: 1n });
    return () => [site(2).text, Array.isArray(first) && Object.isFrozen(site(3).strings), boilerplate().a[2].b.push(5), String(boilerplate().d + 1n)].join();
  };

  cases.accessorsAndProxies = () => {
    const target = { v: 1, get w() { return this.v * 2; }, set w(x) { this.v = x; } };
    const proxy = new Proxy(target, { get: (t, k, r) => k === 'z' ? 'trap' : Reflect.get(t, k, r) });
    const bound = function (a, b) { return [this.v, a, b].join(); }.bind(proxy, 1);
    warm(() => proxy.w + bound(2).length, 3000);
    return () => { proxy.w = 4; const r = [proxy.w, proxy.z, bound(3), Reflect.construct(Date, [0]).getTime()].join(); target.v = 1; return r; };
  };

  cases.wasm = () => {
    // (func (export "add") (param i32 i32) (result i32) ...) and an imported call.
    const bytes = new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0, 1, 12, 2, 96, 2, 127, 127, 1, 127, 96, 1, 127, 1, 127, 2, 7, 1, 1, 109, 1, 102, 0, 1, 3, 2, 1, 0, 7, 7, 1, 3, 97, 100, 100, 0, 1, 10, 11, 1, 9, 0, 32, 0, 16, 0, 32, 1, 106, 11]);
    const { exports } = new WebAssembly.Instance(new WebAssembly.Module(bytes), { m: { f: (x) => x * 10 } });
    warm((i) => exports.add(i, 1), 5000);
    return () => exports.add(4, 2);
  };

  // --wasm-idle-packing: a large memory is compressed while the isolate is idle
  // and has to come back unchanged, whoever accesses it. Compared with a copy
  // after every idle period, then changed and sometimes grown.
  cases.wasmMemory = () => {
    const memory = new WebAssembly.Memory({ initial: 128, maximum: 1024 });
    // (import "m" "mem" (memory 128 1024)) (func (export "r") (param i32) (result i32) (i32.load8_u (local.get 0)))
    const { exports: { r } } = new WebAssembly.Instance(new WebAssembly.Module(new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0,
      1, 6, 1, 96, 1, 127, 1, 127, 2, 13, 1, 1, 109, 3, 109, 101, 109, 2, 1, 128, 1, 128, 8,
      3, 2, 1, 0, 7, 5, 1, 1, 114, 0, 0, 10, 9, 1, 7, 0, 32, 0, 45, 0, 0, 11])), { m: { mem: memory } });
    let copy = new Uint8Array(memory.buffer.byteLength);
    let seed = 1;
    const random = () => (seed = seed * 48271 % 2147483647);
    // By chunk of 64 KiB: compressible, all zero, or random.
    const fill = (from, to) => {
      for (let i = from; i < to; i++) {
        const kind = (i >> 16) % 3;
        if (kind !== 1) copy[i] = kind === 0 ? i >> 9 : random();
      }
      new Uint8Array(memory.buffer).set(copy.subarray(from, to), from);
    };
    fill(0, copy.length);
    let round = 0;
    return async () => {
      round++;
      // The first access comes from different code each time.
      const at = random() % copy.length;
      if (round % 3 === 0 && r(at) !== copy[at]) return `load at ${at}`;
      if (round % 3 === 1 && new DataView(memory.buffer).getUint8(at) !== copy[at]) return `view at ${at}`;
      const bytes = new Uint8Array(memory.buffer);
      if (round % 3 === 2) bytes.copyWithin(at & ~7, 0, 8), copy.copyWithin(at & ~7, 0, 8);
      const subtle = globalThis.crypto?.subtle;
      if (subtle) {
        const [a, b] = await Promise.all([bytes, copy].map((x) => subtle.digest('SHA-256', x)));
        if (String(new Uint8Array(a)) !== String(new Uint8Array(b))) return 'digest';
      }
      for (let i = 0; i < copy.length; i++) if (bytes[i] !== copy[i]) return `byte ${i} of ${copy.length}`;
      for (let i = 0; i < 100; i++) { const k = random() % copy.length; bytes[k] = copy[k] = random(); }
      if (round % 2 === 0) {
        const old = copy;
        memory.grow(16);
        copy = new Uint8Array(memory.buffer.byteLength);
        copy.set(old);
        fill(old.length, copy.length);
      }
      return 'same';
    };
  };

  cases.numbersToStrings = () => () => { let n = 0; for (let i = 0; i < 3000; i++) n += String(i).length + String(i / 7).length; return n; };

  const checks = Object.entries(cases).map(([name, setup]) => [name, setup()]);
  return async () => Object.fromEntries(await Promise.all(checks.map(async ([name, run]) => [name, String(await run())])));
};
