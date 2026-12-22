// Rewrites a packaged Electron application so that it needs less memory, from
// the archive alone: no source, no configuration, no knowledge of the app.
//
//   node optimize.mjs IN_RESOURCES OUT_RESOURCES [options]
//
//   IN_RESOURCES   directory holding app.asar (and app.asar.unpacked)
//   OUT_RESOURCES  new directory; receives the same names
//
//   --no-probe       do not run packages in a sandboxed Node process to find
//                    out whether loading them later could be noticed
//   --prune          drop node_modules packages that nothing left in the
//                    archive names any more (licences stay)
//   --no-bundle, --no-ascii   leave those steps out
//   --rolldown=DIR   the rolldown package (default: this repository's)
//   --keep-work      keep the temporary directory and print its path
//
// See README.md for what each step guarantees. A report goes to
// OUT_RESOURCES/../optimize-report.json.
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { parseArgs } from 'node:util';

import { readAsar, writeAsar } from './lib/asar.mjs';
import { commonJsBundle, moduleBundle, preloadStub } from './lib/bundle.mjs';
import { Graph } from './lib/graph.mjs';
import { cssToAscii, isAscii, loadTools, parse, stringValue, toAscii, walk } from './lib/js.mjs';
import { Purity, lazyParts } from './lib/purity.mjs';

// Resolving like the ES module loader does, for any importer, needs this flag.
if (!process.execArgv.includes('--experimental-import-meta-resolve')) {
  const { status } = spawnSync(
    process.execPath,
    [
      '--experimental-import-meta-resolve',
      '--no-warnings',
      '--max-old-space-size=8192',
      import.meta.filename,
      ...process.argv.slice(2)
    ],
    { stdio: 'inherit' }
  );
  process.exit(status ?? 1);
}

const { values: opt, positionals } = parseArgs({
  allowPositionals: true,
  allowNegative: true,
  options: {
    probe: { type: 'boolean', default: true },
    prune: { type: 'boolean', default: false },
    bundle: { type: 'boolean', default: true },
    ascii: { type: 'boolean', default: true },
    'keep-work': { type: 'boolean', default: false },
    rolldown: { type: 'string' }
  }
});
assert.equal(positionals.length, 2, 'usage: node optimize.mjs IN_RESOURCES OUT_RESOURCES [options]');
const [input, output] = positionals.map((p) => path.resolve(p));
assert.ok(!fs.existsSync(path.join(output, 'app.asar')), output + ' already holds an app.asar');
const repo = path.resolve(import.meta.dirname, '../../..');
const tools = [
  opt.rolldown,
  path.join(repo, 'node_modules/rolldown'),
  path.join(repo, 'dist/cr161/src/electron/node_modules/rolldown')
].find((d) => d && fs.existsSync(path.join(d, 'dist/utils-index.mjs')));
assert.ok(tools, 'rolldown not found; pass --rolldown=DIR');
await loadTools(tools);

const report = {
  input,
  output,
  options: opt,
  bundles: [],
  left: [],
  ascii: {},
  lazy: {},
  probed: [],
  named: {},
  pruned: {},
  notes: []
};
const started = performance.now();

// ---- unpack ---------------------------------------------------------------
const asar = readAsar(path.join(input, 'app.asar'));
const work = fs.mkdtempSync(path.join(os.tmpdir(), 'wv3-pack-'));
const app = path.join(work, 'app');
for (const [rel] of asar.dirs) fs.mkdirSync(path.join(app, rel), { recursive: true });
for (const [rel, e] of asar.entries) {
  const data = e.data();
  if (data === null) {
    report.notes.push('link left alone: ' + rel);
    continue;
  }
  fs.mkdirSync(path.dirname(path.join(app, rel)), { recursive: true });
  fs.writeFileSync(path.join(app, rel), data);
}
const changed = new Map(); // rel -> Buffer
const graph = new Graph(app, asar.entries);
const manifest = JSON.parse(fs.readFileSync(path.join(app, 'package.json'), 'utf8'));

// ---- entries --------------------------------------------------------------
const resolveMain = () => {
  const spec = path.resolve(graph.root, manifest.main || 'index.js');
  for (const f of [spec, spec + '.js', spec + '.cjs', path.join(spec, 'index.js')]) {
    if (fs.statSync(f, { throwIfNoEntry: false })?.isFile()) return f;
  }
};
const mainEntry = resolveMain();
assert.ok(mainEntry, 'no main entry');
const executed = new Set(); // files that may run as themselves after the rewrite
const bundled = new Map(); // module -> entries that took it in
const purity = new Purity(graph, { probe: opt.probe });

// Scripts of pages with Node integration share a process, and with it the
// module cache, with the preload script. Start from the HTML files and follow
// every script name.
const textFiles = [...asar.entries].filter(([, e]) => e.link === undefined && !e.unpacked).map(([rel]) => rel);
const pages = textFiles.filter((rel) => /\.html?$/.test(rel) && !rel.startsWith('node_modules/'));
const pageFiles = new Set(pages);
const pageScripts = []; // what those scripts require()
for (const rel of pageFiles) {
  const text = fs.readFileSync(path.join(app, rel), 'utf8');
  for (const x of text.matchAll(/["'`]([\w@./-]+\.[cm]?js)["'`]/g)) {
    for (const base of [rel, ...pages]) {
      const to = path.posix.join(path.posix.dirname(base), x[1]);
      if (asar.entries.has(to) && !to.startsWith('node_modules/')) pageFiles.add(to);
    }
  }
  for (const x of text.matchAll(/\brequire\(\s*(["'`])([^"'`\n]{1,200})\1\s*\)/g)) {
    const t = graph.resolve(x[2], path.join(graph.root, rel), 'require');
    if (!t?.abs || !/\.[cm]?js$/.test(t.abs) || pageScripts.includes(t.abs)) continue;
    pageScripts.push(t.abs);
    report.named[graph.rel(t.abs)] ??= `required by the page script ${rel}`;
  }
}

// What a path or string literal in `m` is used for.
function useOf(m, node) {
  const { parents } = m.scopes;
  for (let n = node, p, i = 0; (p = parents.get(n)) && i < 5; n = p, i++) {
    if (p.type === 'Property' && ['preload', 'filePath'].includes(p.key.name ?? p.key.value)) return 'preload';
    if ((p.type === 'CallExpression' || p.type === 'NewExpression') && p.callee !== n) {
      const name = p.callee.name ?? p.callee.property?.name;
      if (name === 'fork' || /Worker$/.test(name ?? '')) return 'process';
      if (name === 'setPreloads' || name === 'registerPreloadScript') return 'preload';
      if (p.type === 'NewExpression' && name === 'URL') continue;
      if (/^(join|resolve|normalize|toString|fileURLToPath|pathToFileURL)$/.test(name ?? '')) continue;
      return 'other';
    }
  }
  return 'other';
}

// Can the function called in `f('literal')` hand its argument to a loader?
// Returns the loaders its body uses, or both when the callee is unknown.
function loadersBehind(m, node) {
  const both = ['import', 'require'];
  const call = m.scopes.parents.get(node);
  if (call?.type !== 'CallExpression' || call.callee === node) return both;
  let callee = call.callee;
  if (callee.type === 'SequenceExpression') callee = callee.expressions.at(-1);
  let target = m;
  let name = callee.name;
  if (callee.type === 'MemberExpression' && callee.object.type === 'Identifier' && !callee.computed) {
    const init = m.scopes.top.names.get(callee.object.name)?.node?.init;
    const r = init && m.requires.find((x) => x.node === init || (init.arguments ?? []).includes(x.node));
    if (!r?.target?.abs) return both;
    target = graph.get(r.target.abs);
    name = callee.property.name;
  }
  const fn = target.scopes?.top.names.get(name)?.node;
  if (fn?.type !== 'FunctionDeclaration') return both;
  const inside = target.opaque
    .filter((o) => o.node && o.node.start >= fn.start && o.node.end <= fn.end)
    .map((o) => o.how);
  return inside.length ? [...new Set(inside)] : both;
}

// `function load(x) { return import(x) }` whose every use, anywhere, is a call
// with a literal: what it loads is known, because literals are followed.
function onlyLiterals(m, o, modules) {
  const { parents, top } = m.scopes;
  let fn = o.node;
  while (fn && fn.type !== 'FunctionDeclaration') fn = parents.get(fn);
  if (!fn?.id || top.names.get(fn.id.name)?.node !== fn) return false;
  // import(x), require(x) or new Function('s', 'return import(s)')(x)
  let argument = o.node.source ?? o.node.arguments?.[0];
  if (argument && stringValue(argument) !== undefined) argument = parents.get(o.node).arguments?.[0];
  if (argument?.type !== 'Identifier' || !fn.params.some((p) => p.type === 'Identifier' && p.name === argument.name)) {
    return false;
  }
  const literalCall = (of, node) => {
    let p = of.scopes.parents.get(node);
    if (p.type === 'SequenceExpression' && p.expressions.at(-1) === node) {
      node = p;
      p = of.scopes.parents.get(p);
    }
    return p.type === 'CallExpression' && p.callee === node && stringValue(p.arguments[0]) !== undefined;
  };
  const name = fn.id.name;
  for (const { node } of top.names.get(name).refs) {
    const p = parents.get(node);
    const exported =
      p.type === 'AssignmentExpression' &&
      p.right === node &&
      m.code.slice(p.left.start, p.left.end) === 'exports.' + name;
    if (!exported && !literalCall(m, node)) return false;
  }
  for (const abs of modules) {
    const user = graph.get(abs);
    for (const r of user.requires) {
      if (r.target?.abs !== m.abs) continue;
      const d = user.kind === 'cjs' && user.scopes.parents.get(r.node);
      if (!d || d.type !== 'VariableDeclarator' || d.id.type !== 'Identifier') return false;
      for (const { node, init } of user.scopes.top.names.get(d.id.name)?.refs ?? []) {
        if (init) continue;
        const p = user.scopes.parents.get(node);
        if (p.type !== 'MemberExpression' || p.object !== node || p.computed) return false;
        if (p.property.name === name && !literalCall(user, p)) return false;
      }
    }
  }
  return true;
}

// The files a loader with a computed argument may mean: those below a fixed
// beginning ('./plugins/' + name), else every script of the same package.
function reachOf(m, o) {
  const argument = o.node?.source ?? o.node?.arguments?.[0];
  let prefix =
    argument?.type === 'TemplateLiteral'
      ? argument.quasis[0].value.cooked
      : argument?.type === 'BinaryExpression'
        ? stringValue(argument.left)
        : undefined;
  prefix = /^\.{1,2}\//.test(prefix ?? '')
    ? path.posix.join(path.posix.dirname(m.rel), prefix.replace(/[^/]*$/, ''))
    : null;
  const base = prefix ?? (m.pkg.rel && m.pkg.rel + '/');
  const files = textFiles
    .filter(
      (rel) =>
        rel.startsWith(base) &&
        /\.[cm]?js$/.test(rel) &&
        !rel.slice(m.pkg.rel ? m.pkg.rel.length : 0).includes('node_modules/') &&
        (prefix || !pageFiles.has(rel))
    )
    .map((rel) => path.join(graph.root, rel));
  return { fixed: prefix !== null, files };
}

// Files that code in `modules` can load in its own process other than through
// static edges, and entries it names for other processes. `known`: modules of
// the same process looked at before.
function namedFiles(modules, known = new Set()) {
  const own = new Set();
  const preloads = new Set();
  const processes = new Set();
  const opaque = new Set();
  for (const abs of modules) for (const o of graph.get(abs).opaque) opaque.add(o.how);
  for (const abs of modules) {
    const m = graph.get(abs);
    for (const i of m.imports) if (i.target?.abs) own.add(i.target.abs);
    for (const p of m.paths) {
      if (!/\.[cm]?js$/.test(p.abs)) continue;
      const use = useOf(m, p.node);
      (use === 'preload' ? preloads : use === 'process' ? processes : own).add(p.abs);
    }
    // Text handed to a loader somewhere: only worth following from the
    // application's own code and from modules that contain a loader.
    if (m.pkg.rel !== '' && !m.opaque.length) continue;
    for (const { node, value } of m.strings) {
      if (/^([a-z]+:\/\/.*|\.\.?\/?)$/i.test(value) || !opaque.size) continue;
      const relative = /^\.{1,2}\//.test(value);
      if (!relative && !/^(@[\w.-]+\/)?[\w.-]+(\/[\w./-]+)?$/.test(value)) continue;
      const how = loadersBehind(m, node).filter((h) => opaque.has(h));
      for (const h of how) {
        const t = graph.resolve(value, m.abs, h);
        if (!t?.abs || !/\.[cm]?js$/.test(t.abs) || own.has(t.abs)) continue;
        own.add(t.abs);
        report.named[graph.rel(t.abs)] ??= `"${value}" in ${m.rel}, by ${h}`;
      }
    }
  }
  // What a computed name could load later must not find a second copy of
  // anything a bundle holds.
  for (const abs of modules) {
    const m = graph.get(abs);
    if (m.pkg.native || known.has(abs)) continue;
    for (const o of m.opaque) {
      if (!o.node || onlyLiterals(m, o, modules)) continue;
      const { fixed, files } = reachOf(m, o);
      for (const x of files) {
        // One that is loaded anyway is not what an unknown name stands for,
        // and require() of a bundled file finds the bundle's instance.
        if (
          own.has(x) ||
          preloads.has(x) ||
          processes.has(x) ||
          x === abs ||
          ((modules.has(x) || known.has(x)) && (!fixed || o.how === 'require'))
        ) {
          continue;
        }
        own.add(x);
        report.named[graph.rel(x)] ??= `a computed name in ${m.rel}, by ${o.how}`;
      }
    }
  }
  return { own, preloads, processes };
}

// ---- bundling -------------------------------------------------------------
// Everything each of `own` loads, and what that names in turn: Map root -> files.
function reachable(own, named, all) {
  const reaches = new Map();
  const roots = new Set(own);
  const known = new Set(all);
  for (const root of roots) {
    const reach = graph.closure([root]);
    const more = namedFiles(reach, known);
    for (const x of reach) known.add(x);
    for (const x of more.own) roots.add(x);
    for (const x of more.preloads) named.preloads.add(x);
    for (const x of more.processes) named.processes.add(x);
    reaches.set(root, reach);
  }
  return reaches;
}

// Puts what moduleBundle() made of `root` into the archive.
function placeModules(root, { code, stub, file, members }) {
  changed.set(graph.rel(root), Buffer.from(stub ?? toAscii(code) ?? code));
  if (file) changed.set(graph.rel(file), Buffer.from(toAscii(code, ['commonjs']) ?? code));
  for (const a of members) if (a !== root) bundled.set(a, [...(bundled.get(a) ?? []), graph.rel(root)]);
  report.bundles.push({ file: graph.rel(root), modules: members.size, KiB: Math.round(code.length / 1024) });
}

// An ES module entry: its ES modules become one file, CommonJS ones stay.
async function moduleEntry(entry, skip) {
  const all = graph.closure([entry]);
  for (const abs of all) {
    if (graph.get(abs).patchesLoader) return skip(graph.get(abs).rel + ' replaces parts of the module loader');
  }
  const named = namedFiles(all);
  const others = new Set([...reachable(named.own, named, all).values()].flatMap((reach) => [...reach]));
  if (others.has(entry)) return skip('is loaded again by something it names');
  // CommonJS code may load ES modules with require().
  const byRequire = graph.closure([...all].filter((a) => graph.get(a).kind !== 'esm'));
  const b = await moduleBundle(graph, entry, new Set([...others, ...byRequire]));
  if (b.problems) return skip(b.problems[0]);
  placeModules(entry, b);
  for (const a of [...all, ...others]) if (!b.members.has(a)) executed.add(a);
  return { named, all, others };
}

// Puts what `entry` always loads into its file. `others` are entries that can
// live in the same process: whatever they share with this one stays a file of
// its own, so that both keep seeing one instance.
async function bundleEntry(entry, others = [], preload = false) {
  const e = graph.get(entry);
  const skip = (why) => {
    report.left.push({ file: e.rel, why });
    executed.add(entry);
    for (const a of graph.closure([entry])) executed.add(a);
    return null;
  };
  if (e.kind === 'esm' && !preload) return moduleEntry(entry, skip);
  if (e.kind !== 'cjs') return skip(e.kind === 'esm' ? 'ES module preload' : 'not JavaScript');
  if (e.fail) return skip(e.fail);
  const all = graph.closure([entry]);
  for (const abs of all) {
    if (graph.get(abs).patchesLoader) return skip(graph.get(abs).rel + ' replaces parts of the module loader');
  }

  const importers = new Map();
  for (const abs of all) {
    for (const r of graph.get(abs).requires) {
      if (r.target?.abs) importers.set(r.target.abs, [...new Set([...(importers.get(r.target.abs) ?? []), abs])]);
    }
  }
  const refuse = new Map();
  const no = (abs, why) => {
    if (!refuse.has(abs)) refuse.set(abs, why);
  };
  const chain = graph.chain(entry);
  for (const abs of all) {
    const m = graph.get(abs);
    if (m.kind !== 'cjs' && m.kind !== 'json') {
      no(abs, m.kind === 'esm' ? 'ES module loaded by require' : m.kind);
      continue;
    }
    if (m.fail) no(abs, m.fail);
    if (m.stackAware) for (const i of importers.get(abs) ?? []) no(i, 'is identified by file name from ' + m.rel);
    const count = importers.get(abs)?.length ?? 0;
    if (m.reloads && count > 1) no(abs, 'reloads itself for each importer');
    if (m.usesParent && count > 1) no(abs, 'uses module.parent and has several importers');
    if ((m.functionImport || m.opaque.some((o) => o.how === 'import')) && graph.chain(abs) !== chain) {
      no(abs, 'import() with other package directories');
    }
  }

  // Named files and everything they load, transitively.
  const named = namedFiles(all);
  const reaches = reachable([...others, ...named.own], named, all);
  const outside = new Set([...reaches.values()].flatMap((reach) => [...reach]));
  if (outside.has(entry)) return skip('is loaded again by something it names');
  const files = graph.closure([...refuse.keys(), ...[...all].filter((a) => outside.has(a))]);
  if (files.has(entry)) return skip('is needed by ' + [...refuse.keys()].map((a) => graph.rel(a)).join(', '));

  // Leaves first, one package after the other, the entry last.
  const members = [...all]
    .filter((a) => !files.has(a) && a !== entry)
    .sort((a, b) => graph.get(a).pkg.rel.localeCompare(graph.get(b).pkg.rel) || a.localeCompare(b));
  if (!members.length) {
    executed.add(entry);
    for (const a of [...all, ...outside]) executed.add(a);
    report.left.push({
      file: e.rel,
      why: all.size > 1 ? 'everything it loads is also loaded separately' : 'a single file already'
    });
    return { named, all, others: outside };
  }
  const ids = new Map([...members, entry].map((abs, i) => [abs, i]));
  for (const abs of all) {
    if (files.has(abs) && !refuse.has(abs) && outside.has(abs)) no(abs, 'shared with a file loaded separately');
  }
  for (const a of files) executed.add(a);

  // ES modules that only this process loads by name, each group in one file.
  for (const [root, reach] of reaches) {
    if (others.includes(root) || graph.get(root).kind !== 'esm') {
      for (const a of reach) executed.add(a);
      continue;
    }
    const shared = new Set([...reaches].filter(([r]) => r !== root).flatMap(([, x]) => [...x]));
    const b = await moduleBundle(
      graph,
      root,
      new Set([...reach].filter((a) => a !== root && (shared.has(a) || all.has(a))))
    );
    if (!b.problems) placeModules(root, b);
    else report.left.push({ file: graph.rel(root), why: b.problems[0] });
    for (const a of reach) if (!b.members?.has(a)) executed.add(a);
  }

  const lazy = new Map();
  for (const abs of ids.keys()) {
    const parts = lazyParts(graph, graph.get(abs), purity, (a) => ids.has(a));
    if (parts) {
      lazy.set(abs, parts);
      report.lazy[graph.rel(abs)] = {
        later: parts.bindings.map((b) => graph.rel(b.abs)),
        reexports: parts.stars.length
      };
    }
  }

  const code = commonJsBundle(graph, { entry, ids, lazy, importers });
  assert.ok(isAscii(code));
  if (preload) {
    changed.set(e.rel + '.wv3.cjs', Buffer.from(code));
    changed.set(e.rel, Buffer.from(preloadStub(entry)));
  } else {
    changed.set(e.rel, Buffer.from(code));
  }
  for (const abs of ids.keys()) bundled.set(abs, [...(bundled.get(abs) ?? []), e.rel]);
  const reasons = {};
  for (const [abs, why] of refuse) (reasons[why] ??= []).push(graph.rel(abs));
  report.bundles.push({
    file: e.rel,
    modules: ids.size,
    KiB: Math.round(code.length / 1024),
    keptAsFiles: [...files].length,
    reasons
  });
  return { named, all, others: outside };
}

if (opt.bundle) {
  const first = await bundleEntry(mainEntry);
  const named = first?.named ?? namedFiles(graph.closure([mainEntry]));
  for (const abs of graph.closure(pageScripts)) executed.add(abs);
  const seen = new Set([mainEntry]);
  for (const list of [named.preloads, named.processes]) {
    for (const entry of list) {
      if (seen.has(entry)) continue;
      seen.add(entry);
      if (first?.others.has(entry)) {
        report.left.push({ file: graph.rel(entry), why: 'the main process can load it too' });
        continue;
      }
      if (bundled.has(entry)) {
        report.left.push({ file: graph.rel(entry), why: 'part of another entry' });
        continue;
      }
      const r = await bundleEntry(entry, list === named.preloads ? pageScripts : [], list === named.preloads);
      for (const k of ['preloads', 'processes']) for (const x of r?.named[k] ?? []) named[k].add(x);
    }
  }
}
report.probed = purity.probed;

// ---- one byte per character -----------------------------------------------
if (opt.ascii) {
  const a = (report.ascii = { files: 0, characters: 0, leftAlone: [] });
  for (const rel of textFiles) {
    if (changed.has(rel) || !/\.(m?js|cjs|css)$/.test(rel)) continue;
    // Modules that only run from a bundle now are not worth touching.
    const abs = path.join(graph.root, rel);
    if (rel.startsWith('node_modules/') && !executed.has(abs)) continue;
    const text = fs.readFileSync(abs, 'utf8');
    if (isAscii(text) || text.includes('\ufffd')) continue;
    const out = rel.endsWith('.css')
      ? cssToAscii(text)
      : toAscii(text, rel.endsWith('.cjs') ? ['commonjs'] : ['module', 'commonjs']);
    if (out === null) {
      a.leftAlone.push(rel);
      continue;
    }
    changed.set(rel, Buffer.from(out));
    a.files++;
    a.characters += out.length;
  }
}

// ---- prune ----------------------------------------------------------------
const dropped = new Set();
if (opt.prune) {
  // Every string in code that can still run and in the application's own data,
  // by file. A require() that became a bundle reference names nothing.
  const texts = new Map();
  const read = (rel, gone) => {
    const text = fs.readFileSync(path.join(graph.root, rel), 'utf8');
    if (/\.(json|html?)$/.test(rel)) texts.set(rel, text);
    else if (/\.[cm]?js$/.test(rel)) texts.set(rel, literals(text, gone));
  };
  const isBundled = (abs) => bundled.has(abs) && !executed.has(abs);
  const live = new Set([...executed, ...bundled.keys()].map((abs) => graph.rel(abs)));
  for (const rel of new Set([...textFiles, ...live])) {
    if (rel === 'package.json' || (rel.startsWith('node_modules/') && !live.has(rel))) continue;
    const abs = path.join(graph.root, rel);
    const m = live.has(rel) && isBundled(abs) ? graph.get(abs) : null;
    read(rel, new Set(m && [...m.requires, ...m.imports].filter((r) => bundled.has(r.target?.abs)).map((r) => r.spec)));
  }
  const candidates = new Map(); // package -> its files
  for (const rel of asar.entries.keys()) {
    const name = /^node_modules\/((?:@[^/]+\/)?[^/]+)\//.exec(rel)?.[1];
    if (name) candidates.set(name, [...(candidates.get(name) ?? []), rel]);
  }
  for (const [name, files] of candidates) {
    const own = files.map((rel) => path.join(graph.root, rel));
    if (
      own.some((abs, i) => executed.has(abs) || changed.has(files[i])) ||
      files.some((rel) => asar.entries.get(rel).unpacked)
    ) {
      candidates.delete(name);
    }
    // Its own code may look for its other files.
    else if (
      own.some(
        (abs) =>
          bundled.has(abs) && (graph.get(abs).opaque.length || graph.get(abs).usesPath || graph.get(abs).paths.length)
      )
    ) {
      report.notes.push('kept, looks for files itself: ' + name);
      candidates.delete(name);
    }
  }
  // A package that is still named may run, and then what it names stays too.
  for (let again = true; again; ) {
    again = false;
    for (const [name, files] of candidates) {
      // As a specifier ('x', 'x/y', also quoted inside generated code or JSON)
      // or as a path. A mention in a sentence or a web address loads nothing.
      const named = new RegExp(
        '(^|["\'`]|node_modules[\\\\/]+)' + name.replace(/[.*+?^${}()|[\]\\/]/g, '\\$&') + '($|["\'`]|[\\\\/])',
        'm'
      );
      const by = [...texts].find(([rel, text]) => !rel.startsWith(`node_modules/${name}/`) && named.test(text));
      if (!by) continue;
      report.notes.push(`kept, named by ${by[0]}: ${name}`);
      candidates.delete(name);
      for (const rel of files) if (!texts.has(rel) || live.has(rel)) read(rel);
      again = true;
    }
  }
  for (const [name, files] of candidates) {
    const gone = files.filter(
      (rel) => !/^(licen[cs]e|copying|notice)/i.test(path.basename(rel)) && rel !== `node_modules/${name}/package.json`
    );
    for (const rel of gone) dropped.add(rel);
    report.pruned[name] = gone.length;
  }
}

// The text of every string and template in a script; the script itself when it
// does not parse. `except`: specifiers that are resolved already. Keys of a
// version table ({"some-package": "^1.2.3"}) do not count either.
function literals(code, except = new Set()) {
  const ast = parse(code, 'commonjs') ?? parse(code, 'module');
  if (!ast) return code;
  const out = [];
  walk(ast.program, (n, parent, key) => {
    if (n.type === 'TemplateLiteral') return;
    const s = n.type === 'TemplateElement' ? n.value.cooked : stringValue(n);
    if (!s || except.has(s)) return;
    if (key === 'key' && /^([~^]|[<>]=?)?\d+\./.test(stringValue(parent.value) ?? '')) return;
    out.push(s);
  });
  return out.join('\n');
}

// ---- write ----------------------------------------------------------------
fs.mkdirSync(output, { recursive: true });
const withIntegrity = [...asar.entries.values()].some((e) => e.integrity);
const list = [];
for (const [rel, e] of asar.entries) {
  if (dropped.has(rel)) continue;
  list.push([rel, { ...e, data: e.unpacked ? null : (changed.get(rel) ?? e.data()), link: e.link }]);
}
for (const [rel, data] of changed) if (!asar.entries.has(rel)) list.push([rel, { data }]);
const parentsOf = (rel) => {
  const out = [];
  for (let d = path.posix.dirname(rel); d !== '.'; d = path.posix.dirname(d)) out.push(d);
  return out;
};
const used = new Set(list.flatMap(([rel]) => parentsOf(rel)));
const filled = new Set([...asar.entries.keys()].flatMap(parentsOf));
// Directories emptied by pruning go; directories that were empty stay.
report.headerSha256 = writeAsar(
  path.join(output, 'app.asar'),
  list,
  asar.dirs.filter(([d]) => used.has(d) || !filled.has(d)),
  withIntegrity
);
if (fs.existsSync(path.join(input, 'app.asar.unpacked'))) {
  fs.cpSync(path.join(input, 'app.asar.unpacked'), path.join(output, 'app.asar.unpacked'), { recursive: true });
}
asar.close();
report.files = { before: asar.entries.size, after: list.length };
report.bytes = {
  before: fs.statSync(path.join(input, 'app.asar')).size,
  after: fs.statSync(path.join(output, 'app.asar')).size
};
report.seconds = +((performance.now() - started) / 1000).toFixed(1);
fs.writeFileSync(path.join(output, '../optimize-report.json'), JSON.stringify(report, null, 2) + '\n');
if (opt['keep-work']) console.log('work directory:', work);
else fs.rmSync(work, { recursive: true, force: true });

for (const b of report.bundles) {
  console.log(
    `bundled   ${b.file}: ${b.modules} modules, ${b.KiB} KiB` +
      (b.keptAsFiles ? `, ${b.keptAsFiles} left as files` : '')
  );
}
for (const l of report.left) console.log(`untouched ${l.file}: ${l.why}`);
const later = Object.values(report.lazy).flatMap((l) => l.later);
if (later.length) console.log(`on demand ${[...new Set(later)].join(', ')}`);
if (opt.ascii) {
  console.log(
    `one byte  ${report.ascii.files} files, ${(report.ascii.characters / 1e6).toFixed(1)} M characters` +
      (report.ascii.leftAlone.length ? `; not possible for ${report.ascii.leftAlone.join(', ')}` : '')
  );
}
if (opt.prune) console.log(`pruned    ${dropped.size} files of ${Object.keys(report.pruned).length} packages`);
console.log(
  `files ${report.files.before} -> ${report.files.after}, archive ${(report.bytes.before / 1048576).toFixed(1)} -> ${(report.bytes.after / 1048576).toFixed(1)} MiB, ${report.seconds} s`
);
