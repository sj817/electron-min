// Loads one module in a throw-away Node process and reports whether anybody
// could have noticed:
//   node --permission --allow-fs-read=* probe.cjs FILE
// prints {"changes": [...], "env": [...]} as its last line. The permission
// model makes writing files and starting processes, workers or addons fail.
'use strict';
const Module = require('node:module');
const { pathToFileURL } = require('node:url');

const file = process.argv[2];
const changes = [];
const env = new Set();
const print = process.stdout.write.bind(process.stdout);

// Load every public builtin first: their own lazy initialisation is not the
// module's doing.
const builtins = [];
for (const id of Module.builtinModules) {
  if (id.startsWith('_') || /^(node:)?(wasi|sys|punycode|test|sea|sqlite)/.test(id)) continue;
  try {
    builtins.push(require(id));
  } catch {}
}

// Caches of the module loader change with every load.
const volatile = new Set([Module._cache, Module._pathCache, process.moduleLoadList]);
const skip = (o, key) => (o === Module && (key === '_cache' || key === '_pathCache')) || volatile.has(o);

function snapshot() {
  const seen = new Map();
  const queue = [globalThis, process, Module.prototype, ...builtins];
  while (queue.length) {
    const o = queue.pop();
    if (o === null || (typeof o !== 'object' && typeof o !== 'function') || seen.has(o) || volatile.has(o)) continue;
    if (ArrayBuffer.isView(o) || o instanceof Module) continue;
    const props = new Map();
    seen.set(o, {
      props,
      proto: Object.getPrototypeOf(o),
      extensible: Object.isExtensible(o),
      size: o instanceof Map || o instanceof Set ? o.size : -1
    });
    queue.push(Object.getPrototypeOf(o));
    for (const key of Reflect.ownKeys(o)) {
      if (skip(o, key)) continue;
      const d = Reflect.getOwnPropertyDescriptor(o, key);
      props.set(key, d);
      if ('value' in d) queue.push(d.value);
      else queue.push(d.get, d.set);
    }
  }
  return seen;
}

function compare(before) {
  for (const [o, was] of before) {
    const name =
      typeof o === 'function'
        ? 'function ' + o.name
        : Object.prototype.toString.call(o) + ' ' + Reflect.ownKeys(o).slice(0, 4).map(String).join();
    if (Object.getPrototypeOf(o) !== was.proto || Object.isExtensible(o) !== was.extensible) {
      changes.push('shape of ' + name);
    }
    if (was.size >= 0 && o.size !== was.size) changes.push('contents of ' + name);
    const keys = new Set([...Reflect.ownKeys(o), ...was.props.keys()]);
    for (const key of keys) {
      if (skip(o, key)) continue;
      const a = was.props.get(key);
      const b = Reflect.getOwnPropertyDescriptor(o, key);
      if (!a || !b || a.get !== b.get || a.set !== b.set || !Object.is(a.value, b.value) || a.writable !== b.writable) {
        // Counters and clocks of Node itself are numbers on internal objects.
        if (a && b && typeof a.value === 'number' && typeof b.value === 'number' && typeof key === 'symbol') continue;
        // An accessor of Node that replaced itself with its value on first use.
        if (a && b && a.get && 'value' in b && /^\s*(get|function|\(\)|[\w$]+\s*\()/.test(String(a.get)) && a.set) {
          continue;
        }
        changes.push(`${String(key)} on ${name}`);
      }
    }
  }
}

(async () => {
  await import('node:fs');
  for (const touch of [() => globalThis.fetch, () => globalThis.WebSocket, () => process.stdin]) touch();
  // What changes on its own is not the module's doing either.
  const idle = snapshot();
  await new Promise((resolve) => setTimeout(resolve, 50));
  compare(idle);
  const noise = new Set(changes.splice(0));
  const realEnv = process.env;
  const envProxy = new Proxy(realEnv, {
    get(t, k) {
      if (typeof k === 'string') env.add(k);
      return t[k];
    },
    has(t, k) {
      if (typeof k === 'string') env.add(k);
      return k in t;
    },
    ownKeys(t) {
      env.add('*');
      return Reflect.ownKeys(t);
    },
    set(t, k, v) {
      changes.push('sets process.env.' + String(k));
      t[k] = v;
      return true;
    },
    deleteProperty(t, k) {
      changes.push('deletes process.env.' + String(k));
      return delete t[k];
    }
  });
  Object.defineProperty(process, 'env', { value: envProxy, configurable: true, enumerable: true, writable: true });
  for (const s of [process.stdout, process.stderr]) {
    s.write = () => {
      changes.push('prints');
      return true;
    };
  }
  const resources = () => process.getActiveResourcesInfo().filter((r) => r !== 'Timeout' && r !== 'Immediate').length;
  const listeners = () =>
    process
      .eventNames()
      .map((n) => String(n) + process.listenerCount(n))
      .join();
  process.on('unhandledRejection', (e) => {
    changes.push('rejects: ' + e?.message);
  });
  process.on('uncaughtException', (e) => {
    changes.push('throws later: ' + e?.message);
  });
  const cwd = process.cwd();
  const before = snapshot();
  const active = resources();
  const heard = listeners();
  env.clear();
  let timers = 0;
  const { setTimeout: st, setInterval: si } = globalThis;
  try {
    if (/\.mjs$/.test(file)) await import(pathToFileURL(file).href);
    else require(file);
  } catch (e) {
    changes.push('throws: ' + e?.message);
  }
  timers = process.getActiveResourcesInfo().filter((r) => r === 'Timeout' || r === 'Immediate').length;
  if (timers) changes.push('starts a timer');
  if (globalThis.setTimeout !== st || globalThis.setInterval !== si) changes.push('replaces timers');
  // import() started while loading gets time to finish.
  await new Promise((resolve) => st(resolve, 400));
  if (process.cwd() !== cwd) changes.push('changes the working directory');
  if (listeners() !== heard) changes.push('adds process listeners');
  if (resources() > active) changes.push('keeps something open: ' + process.getActiveResourcesInfo().join());
  const read = [...env];
  compare(before);
  print('\n' + JSON.stringify({ changes: [...new Set(changes)].filter((c) => !noise.has(c)), env: read }) + '\n', () =>
    process.reallyExit(0)
  );
})();
