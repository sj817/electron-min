// A small application made of awkward cases, packed, rewritten and run in plain
// Node before and after: both runs must print the same.
//
//   node fixture.mjs [--keep]
import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

import { readAsar, writeAsar } from '../lib/asar.mjs';

const pkg = (name, more = {}) => JSON.stringify({ name, version: '1.0.0', ...more });
const files = {
  'package.json': pkg('app', { main: 'src/main.js' }),
  // --- the application -----------------------------------------------------
  'src/main.js': `#!/usr/bin/env node
'use strict';
const path = require('node:path');
const { log } = require('./log');
log('main', require.main === module, path.basename(__filename), typeof module.parent, this === module.exports);
const helper = require('./sub/helper');           // __dirname, relative data
log('helper', helper.where, helper.data, helper.self);
log('sloppy', require('./sloppy').run());
log('strict', require('./strict').run());
log('cycle', require('./cycle-a').value, require('./cycle-b').value);
log('json', require('./data.json').text, require('./data.json') === require('./data.json'));
log('optional', require('./optional'));
const plugin = 'plugin-' + 'a';
log('dynamic', require('./plugins/' + plugin).name, require('./plugins/plugin-a').count(), require('./plugins/' + plugin).count());
log('resolve', path.basename(require.resolve('./plugins/plugin-a')), path.basename(require.resolve('never-used')));
const { missing } = (() => { try { return require('./thr' + 'ows'); } catch (e) { return { missing: e.message }; } })();
log('throws', missing);
try { require('./throws-static'); } catch (e) { log('first', e.message); }
try { require('./throws-static'); } catch (e) { log('again', e.message); }
log('parent', require('reads-parent'));
log('escapes', '→ é 日本 😀', \`tpl \${1 + 1} 日\\u00e9\`, /[日-月]+/u.exec('x日月')[0], { é: 1 }.é, 'a\\é');
const lazy = require('./lazy-user');
log('lazy', lazy.order());
log('lazy result', lazy.use(), lazy.make().tag, lazy.short(), lazy.order());
log('native', require('has-addon').kind);
log('stack', require('./asks-stack')());
log('text', require('./text-of')());
log('constructor', require('./constructor/index.js'));
const { fork } = require('node:child_process');
const { Worker } = require('node:worker_threads');
log('outside', require('./outside').here);
const importIt = (s) => new Function('s', 'return import(s)')(s);
(async () => {
  const esm = await import('./esm/entry.mjs');
  log('esm', esm.default, esm.named, esm.where, esm.hasRequire, await esm.later());
  const again = await import('./esm/entry.mjs');
  log('esm same', again === esm);
  const dual = await importIt('dual-user');
  log('both variants', dual.label, dual.fromDual());
  const live = await importIt('esm-only');
  live.bump();
  log('live binding', live.n, live.waited);
  const which = 'entry';
  log('import expression', (await import(\`./esm/\${which}.mjs\`)) === esm);
  log('plugins', (await Promise.all(['one', 'two'].map(helper.plugin))).join());
  log('shared with plugins', require('./counter').next());
  log('from sub', await helper.load('./peer.mjs'));
  await new Promise((resolve) => new Worker(path.join(__dirname, 'worker.js')).on('message', (m) => log('worker', m)).on('exit', resolve));
  await new Promise((resolve) => fork(path.join(__dirname, 'child.js'), { silent: true }).on('message', (m) => log('child', m)).on('exit', resolve));
})();
//# sourceMappingURL=main.js.map`,
  'src/outside.js': `exports.here = require('path').basename(__filename) + require('./counter').next();`,
  'src/log.js': `exports.log = (...a) => console.log(a.map((x) => typeof x === 'string' ? x : JSON.stringify(x)).join(' | '));`,
  'src/sub/helper.js': `const fs = require('fs'), path = require('path');
module.exports = { where: path.basename(__dirname), data: fs.readFileSync(path.join(__dirname, 'data.txt'), 'utf8').trim(), self: path.basename(__filename),
  load: async (s) => (await import(s)).peer,
  plugin: (name) => require('../late/' + name).value };`,
  'src/late/one.js': `exports.value = 'one' + require('../counter').next();`,
  'src/late/two.js': `exports.value = 'two' + require('../counter').next();`,
  'src/counter.js': `let n = 0; exports.next = () => ++n;`,
  'src/sub/data.txt': 'read at run time\n',
  'src/sub/peer.mjs': `export const peer = 'peer next to helper';`,
  'src/sloppy.js': `exports.run = function () { undeclaredGlobal = 5; var r = (function () { return this === globalThis; })(); delete globalThis.undeclaredGlobal; return [r, 010, arguments.length]; };`,
  'src/strict.js': `/* a comment first */ 'use strict';\nexports.run = function () { try { undeclared2 = 1; return 'sloppy'; } catch (e) { return e.name + (function () { return this === undefined; })(); } };`,
  'src/cycle-a.js': `exports.value = 'a0'; const b = require('./cycle-b'); exports.value = 'a sees ' + b.value;`,
  'src/cycle-b.js': `const a = require('./cycle-a'); exports.value = 'b sees ' + a.value;`,
  'src/data.json': '{"text": "é \\u2028 日", "__proto__": 1}',
  'src/optional.js': `try { module.exports = require('not-installed'); } catch (e) { module.exports = e.code; }`,
  'src/plugins/plugin-a.js': `let n = 0; exports.name = 'a'; exports.count = () => ++n;`,
  'src/throws.js': `throw new Error('from throws');`,
  'src/throws-static.js': `globalThis.tries = (globalThis.tries || 0) + 1; throw new Error('attempt ' + globalThis.tries);`,
  'src/lazy-user.js': `const barrel_1 = require('barrel'); const one = require('barrel/one'); const Thing = require('thing'); const noisy = require('noisy');
exports.order = () => (globalThis.order ?? []).join();
exports.use = () => { exports.barrelKeys = Object.keys(barrel_1).sort().join(); return exports.barrelKeys + barrel_1.two() + one.one(); };
exports.make = () => new Thing.Thing(noisy.n);
exports.short = () => { const o = { one }; return o.one.one(); };`,
  'src/asks-stack.js': `module.exports = () => require('path').basename(require('stack-user')());`,
  'src/text-of.js': `function sample(a) { /* keep me */ return a  +  1 }\nmodule.exports = () => sample.toString();`,
  'src/constructor/index.js': `module.exports = 'a directory called constructor';`,
  'src/esm/entry.mjs': `import { part } from './part.mjs'; import cjs, { value } from './from-esm.cjs'; import path from 'node:path'; import { fileURLToPath } from 'node:url';
export default 'default ' + part; export const named = cjs.value + value; export const where = path.basename(fileURLToPath(import.meta.url)) + path.basename(import.meta.dirname);
export const hasRequire = typeof require; export const later = async () => (await import('./later.mjs')).x;`,
  'src/esm/part.mjs': `export const part = 'part' + [typeof module, this === undefined];`,
  'src/esm/from-esm.cjs': `exports.value = 'cjs';`,
  'src/esm/later.mjs': `export const x = 'later';`,
  'src/worker.js': `const { parentPort } = require('worker_threads'); parentPort.postMessage(require('./shared-by-worker').text + require('./plugins/plugin-a').count());`,
  'src/shared-by-worker.js': `exports.text = 'in worker ' + require('./sub/helper').where;`,
  'src/child.js': `process.send([require.main === module, require('./shared-by-worker').text]);`,
  // --- packages --------------------------------------------------------------
  'node_modules/barrel/package.json': pkg('barrel', { sideEffects: false, main: 'index.js' }),
  'node_modules/barrel/index.js': `"use strict";\nObject.defineProperty(exports, "__esModule", { value: true });
var _one = require("./one.js");
Object.keys(_one).forEach(function (key) {
  if (key === "default" || key === "__esModule") return;
  if (key in exports && exports[key] === _one[key]) return;
  Object.defineProperty(exports, key, { enumerable: true, get: function () { return _one[key]; } });
});
var __createBinding = (this && this.__createBinding) || (function(o, m, k) { Object.defineProperty(o, k, { enumerable: true, get: function() { return m[k]; } }); });
var __exportStar = (this && this.__exportStar) || function(m, exports) { for (var p in m) if (p !== "default" && !Object.prototype.hasOwnProperty.call(exports, p)) __createBinding(exports, m, p); };
__exportStar(require("./two"), exports);`,
  'node_modules/barrel/one.js': `exports.one = () => 'one';`,
  'node_modules/barrel/two.js': `exports.__esModule = true; exports.two = two; exports.unused = void 0; function two() { return 'two'; }`,
  'node_modules/thing/package.json': pkg('thing'),
  'node_modules/thing/index.js': `class Thing { constructor(n) { this.tag = 'thing' + n; } }\nmodule.exports = { Thing };`,
  'node_modules/noisy/package.json': pkg('noisy'),
  'node_modules/noisy/index.js': `(globalThis.order ??= []).push('noisy'); exports.n = 1;`,
  'node_modules/reads-parent/package.json': pkg('reads-parent'),
  'node_modules/reads-parent/index.js': `delete require.cache[__filename]; module.exports = require('path').basename(module.parent.filename) + (require.main === module);`,
  'node_modules/has-addon/package.json': pkg('has-addon'),
  'node_modules/has-addon/index.js': `exports.kind = 'loaded from ' + (Object.keys(require.cache).includes(__filename) ? 'its own file' : 'a bundle');`,
  'node_modules/has-addon/build/x.node': 'not really',
  'node_modules/stack-user/package.json': pkg('stack-user'),
  'node_modules/stack-user/index.js': `module.exports = () => { const old = Error.prepareStackTrace; Error.prepareStackTrace = (_, s) => s; const s = new Error().stack; Error.prepareStackTrace = old; return s[1].getFileName(); };`,
  'node_modules/dual/package.json': pkg('dual', { exports: { import: './index.mjs', require: './index.cjs' } }),
  'node_modules/dual/index.mjs': `export const kind = 'instance'; export default 'd';`,
  'node_modules/dual/index.cjs': `Object.defineProperty(exports, '__esModule', { value: true }); exports.kind = 'instance'; exports.default = 'd';`,
  'node_modules/dual-user/package.json': pkg('dual-user', { type: 'module', exports: './index.js' }),
  'node_modules/dual-user/index.js': `import d, { kind } from 'dual'; import { label } from './label.js'; export { label }; export const fromDual = () => kind + d;`,
  'node_modules/dual-user/label.js': `export const label = 'dual user';`,
  'node_modules/esm-only/package.json': pkg('esm-only', { type: 'module', exports: './index.js' }),
  'node_modules/esm-only/index.js': `import { wait } from './wait.js'; export let n = 0; export const bump = () => { n++; }; export const waited = await wait();`,
  'node_modules/esm-only/wait.js': `export const wait = async () => 'waited';`,
  'node_modules/never-used/package.json': pkg('never-used'),
  'node_modules/never-used/index.js': `module.exports = 1;`,
  'node_modules/never-used/LICENSE': 'text'
};
// Both variants of a package in one process stay two instances.
files['src/main.js'] = files['src/main.js'].replace(
  'const importIt',
  "log('one variant', require('dual').kind);\nconst importIt"
);

// The same, started by an ES module.
const asModule = {
  ...files,
  'package.json': pkg('app', { main: 'src/start.mjs' }),
  'src/start.mjs': `import { basename } from 'node:path'; import { fileURLToPath } from 'node:url'; import { part } from './esm/part.mjs'; import cjs from './esm/from-esm.cjs';
import { bump, n, waited } from 'esm-only'; import { fromDual } from 'dual-user'; import { own } from './own/a.mjs';
bump(); console.log(own(), part, cjs.value, n, waited, fromDual(), basename(fileURLToPath(import.meta.url)), typeof require);
const late = await import('./esm/later.mjs'); console.log(late.x); await import('./main.js');`,
  'src/own/a.mjs': `import { b } from './b.mjs'; import { dirname, basename } from 'node:path'; export const own = () => b + basename(dirname(import.meta.filename));`,
  'src/own/b.mjs': `export let b = 'b'; b += 'c';`
};

const work = fs.mkdtempSync(path.join(os.tmpdir(), 'wv3-fixture-'));

const run = (resources, name) => {
  const dir = path.join(work, name);
  const asar = readAsar(path.join(resources, 'app.asar'));
  for (const [rel, e] of asar.entries) {
    fs.mkdirSync(path.dirname(path.join(dir, rel)), { recursive: true });
    fs.writeFileSync(path.join(dir, rel), e.data());
  }
  asar.close();
  const { main } = JSON.parse(fs.readFileSync(path.join(dir, 'package.json')));
  const r = spawnSync(process.execPath, [path.join(dir, main)], { encoding: 'utf8' });
  return (r.stdout + r.stderr).replaceAll(dir, 'DIR');
};

let bad = 0;
const all = process.argv.includes('--keep');
for (const [kind, app] of [
  ['CommonJS', files],
  ['ES module', asModule]
]) {
  const input = path.join(work, kind, 'in');
  fs.mkdirSync(input, { recursive: true });
  writeAsar(
    path.join(input, 'app.asar'),
    Object.entries(app).map(([rel, text]) =>
      rel === 'src/outside.js'
        ? [rel, { data: null, unpacked: true, size: Buffer.byteLength(text) }]
        : [rel, { data: Buffer.from(text) }]
    ),
    [],
    true
  );
  const outside = path.join(input, 'app.asar.unpacked/src/outside.js');
  fs.mkdirSync(path.dirname(outside), { recursive: true });
  fs.writeFileSync(outside, app['src/outside.js']);
  const before = run(input, kind + '-before');
  assert.ok(
    before.split('\n').length > 25 && !/Error: |^\s+at /m.test(before.replace(/ReferenceErrortrue/, '')),
    before
  );
  if (all) console.log(before);
  for (const flags of [[], ['--prune'], ['--no-probe'], ['--no-bundle']]) {
    const name = kind + '-after' + flags.join('');
    const out = path.join(work, name + '-resources');
    const log = execFileSync(
      process.execPath,
      [path.join(import.meta.dirname, '../optimize.mjs'), input, path.join(out, 'resources'), ...flags],
      { encoding: 'utf8' }
    );
    const after = run(path.join(out, 'resources'), name);
    const [a, b] = [before.split('\n'), after.split('\n')];
    const differs = a.map((l, i) => [l, b[i]]).filter(([x, y]) => x !== y);
    // Being right by doing nothing does not count.
    const idle =
      !flags.includes('--no-bundle') && !new RegExp('^bundled +' + JSON.parse(app['package.json']).main, 'm').test(log);
    const failed = differs.length > 0 || a.length !== b.length || idle;
    console.log(failed ? 'FAIL' : 'ok  ', kind, flags.join(' ') || '(defaults)', `${a.length - 1} lines`);
    for (const [x, y] of differs) console.log('  before:', x, '\n  after: ', y);
    if (failed || all) console.log(log.replace(/^/gm, '    '));
    if (failed) bad++;
  }
}
if (all) console.log(work);
else fs.rmSync(work, { recursive: true, force: true });
process.exitCode = bad ? 1 : 0;
