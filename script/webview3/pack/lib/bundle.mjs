// Writes the bundles. CommonJS modules keep their exact text inside one
// function each, so strictness, `this`, evaluation order, cycles and
// Function.prototype.toString() stay what they were; only the arguments of
// static require()/import() calls change. ES modules are joined by rolldown.
import path from 'node:path';

import { Edits, analyze, isAscii, parse, rolldown } from './js.mjs';

const GROUP = 48;

const relative = (fromDir, to) => {
  const r = path.relative(fromDir, to).split(path.sep).join('/');
  return r.startsWith('.') ? r : './' + r;
};

// Globals a module may not expect to find: the names used around it.
export const RESERVED = /^\$(\d+|dir|native|cache|load|require|module|byFile|full|define|extra|files)$/;

// The loader inside each bundle. $define(id) returns a module's function;
// $extra(id) describes the few modules that look at more than module.exports.
const runtime = `
const $dir = __dirname;
const $native = require;
const $cache = [];
const $load = (id) => {
  const hit = $cache[id];
  if (hit !== undefined) return hit.exports;
  const x = $extra(id);
  const m = $cache[id] = x === undefined ? { exports: {} } : $module(x);
  let ok = false;
  try {
    if (x === undefined) $define(id).call(m.exports, m.exports, $require, m);
    else $define(id).call(m.exports, m.exports, x[1] & 1 ? $full(x) : $require, m, x.file, x.dir);
    m.loaded = ok = true;
  } finally {
    if (!ok) $cache[id] = undefined;
  }
  return m.exports;
};
const $require = (id) => typeof id === 'number' ? $load(id) : $native(id);
$require.$lazy = (id, wrap) => {
  let value;
  let done = false;
  return () => {
    if (!done) {
      value = wrap === undefined ? $load(id) : wrap($load(id));
      done = true;
    }
    return value;
  };
};
$require.$star = (exports, id, names) => {
  for (const name of names) {
    if (!(name in exports)) Object.defineProperty(exports, name, { enumerable: true, get: () => $load(id)[name] });
  }
};
$require.$from = (spec, rel) => typeof spec === 'string' && /^\\.{0,2}\\//.test(spec)
  ? new URL(spec, $native('node:url').pathToFileURL($native('node:path').join($dir, rel))).href : spec;
// x = [file relative to this one, flags: 1 full require, 2 full module, parent file]
const $module = (x) => {
  const { join, dirname } = $native('node:path');
  x.file = join($dir, x[0]);
  x.dir = dirname(x.file);
  if (!(x[1] & 2)) return { exports: {} };
  const Module = module.constructor;
  const create = (file, parent) => {
    const m = new Module(file, parent);
    m.filename = file;
    m.paths = Module._nodeModulePaths(dirname(file));
    return m;
  };
  return create(x.file, x[2] === undefined ? undefined : create(join($dir, x[2])));
};
let $byFile;
const $full = (x, base = module.constructor.createRequire(x.file)) => {
  const r = (id) => {
    if (typeof id === 'number') return $load(id);
    let file;
    try { file = base.resolve(id); } catch { return base(id); }
    if ($byFile === undefined) {
      const { join } = $native('node:path');
      $byFile = new Map($files().map(([rel, id]) => [join($dir, rel), id]));
    }
    const own = $byFile.get(file);
    return own === undefined ? base(id) : $load(own);
  };
  return Object.assign(r, { resolve: base.resolve, main: base.main, extensions: base.extensions, cache: base.cache,
    $lazy: $require.$lazy, $star: $require.$star, $from: $require.$from });
};
`;

// Rewrites one module's source for its place in the bundle.
function moduleText(graph, m, plan, outDir) {
  const e = new Edits(m.code);
  const idOf = (abs) => plan.ids.get(abs);
  const lazy = plan.lazy.get(m.abs);
  const starred = new Set();
  for (const s of lazy?.stars ?? []) {
    e.replace(s.start, s.end, `require.$star(${s.onto}, ${idOf(s.abs)}, ${JSON.stringify(s.names)})`);
    starred.add(s.require);
    if (s.declaration) e.replace(s.declaration.start, s.declaration.end, '');
  }
  for (const b of lazy?.bindings ?? []) {
    // const x = helper(require('y')) -> const x = require.$lazy(12, helper); x.z -> x().z
    e.replace(b.init.start, b.init.end, `require.$lazy(${idOf(b.abs)}${b.wrap ? ', ' + b.wrap : ''})`);
    starred.add(b.require);
    for (const r of b.refs) {
      const p = m.scopes.parents.get(r.node);
      if (p.type === 'Property' && p.shorthand) e.insert(r.node.end, `: ${r.node.name}()`);
      else if (insideNewCallee(r.node, m.scopes.parents)) {
        e.insert(r.node.start, '(');
        e.insert(r.node.end, '())');
      } else e.insert(r.node.end, '()');
    }
  }
  for (const r of m.requires) {
    if (starred.has(r) || !r.target || r.target.builtin) continue;
    const id = idOf(r.target.abs);
    e.replace(r.arg.start, r.arg.end, id !== undefined ? String(id) : JSON.stringify(relative(outDir, r.target.abs)));
  }
  for (const i of m.imports) {
    if (i.target?.abs) {
      e.replace(i.node.source.start, i.node.source.end, JSON.stringify(relative(outDir, i.target.abs)));
    }
  }
  for (const o of m.opaque) {
    if (o.how === 'import' && o.node?.type === 'ImportExpression' && path.dirname(m.abs) !== outDir) {
      e.insert(o.node.source.start, 'require.$from(');
      e.insert(o.node.source.end, `, ${JSON.stringify(relative(outDir, m.abs))})`);
    }
  }
  for (const c of m.comments) {
    // Only the last such comment of a script counts, and it is not ours.
    if (/^[#@]\s*source(Mapping)?URL=/.test(c.value)) e.replace(c.start + 2, c.start + 3, ' ');
  }
  if (m.program.hashbang) e.replace(m.program.hashbang.start, m.program.hashbang.start + 2, '//');
  return e.apply();
}

function insideNewCallee(node, parents) {
  for (let n = node, p; (p = parents.get(n)); n = p) {
    if (p.type === 'NewExpression') return p.callee === n;
    if (p.type !== 'MemberExpression' || p.object !== n) return false;
  }
  return false;
}

// plan: { entry, ids: Map abs -> id (entry last), lazy, importers }
export function commonJsBundle(graph, plan) {
  const { entry, ids } = plan;
  const outDir = path.dirname(entry);
  const parts = [];
  const extra = [];
  const groups = [];
  let needFiles = false;
  let group;
  for (const [abs, id] of ids) {
    const m = graph.get(abs);
    // Modules of one package are used together, so they are compiled together.
    if (!group || group.pkg !== m.pkg || group.count === GROUP) {
      groups.push((group = { pkg: m.pkg, first: id, count: 0, text: '' }));
    }
    group.count++;
    let params = 'exports, require, module';
    let body;
    if (m.kind === 'json') {
      body = `module.exports = JSON.parse(${asciiJson(m.code)});`;
    } else {
      body = moduleText(graph, m, plan, outDir);
      if (m.usesPath || m.fullRequire || m.fullModule) {
        if (m.usesPath) params += ', __filename, __dirname';
        const row = [relative(outDir, abs), (m.fullRequire ? 1 : 0) | (m.fullModule ? 2 : 0)];
        const parent = plan.importers.get(abs);
        if (m.fullModule && parent?.length) row.push(relative(outDir, parent[0]));
        if (abs !== entry) extra.push(`case ${id}: return ${JSON.stringify(row)};`);
      }
      if (m.fullRequire) needFiles = true;
    }
    // The text follows the brace directly: a directive must stay the first statement.
    group.text += `// ${isAscii(m.rel) ? m.rel : ''}\ncase ${id}: return function (${params}) {${body}\n};\n`;
  }
  groups.forEach((g, i) => {
    parts.push(`function $${i}(id) {\nswitch (id) {\n${g.text}}\n}\n`);
  });
  const pick =
    groups
      .slice(0, -1)
      .map((g, i) => `id < ${groups[i + 1].first} ? $${i} : `)
      .join('') +
    '$' +
    (groups.length - 1);
  const m = graph.get(entry);
  const main = ids.get(entry);
  const head = `// Generated by webview3/pack/optimize.mjs from ${ids.size} modules.\n`;
  return (
    head +
    parts.join('') +
    `const $define = (id) => (${pick})(id);\n` +
    `const $extra = (id) => {\nswitch (id) {\n${extra.join('\n')}\n}\n};\n` +
    `const $files = () => ${needFiles ? JSON.stringify([...ids].map(([abs, id]) => [relative(outDir, abs), id])) : '[]'};\n` +
    runtime +
    `$cache[${main}] = module;\n` +
    `$define(${main}).call(exports, exports, ${m.fullRequire ? '$full({ file: __filename }, require)' : '$require'}, module, __filename, __dirname);\n`
  );
}

// Electron wraps every module of a renderer in extra text, which copies its
// source into the heap. Compiled from a function's parameters instead, the
// bundle's text stays in the mapped archive.
export const preloadStub = (entry) => `// Generated by webview3/pack/optimize.mjs.
const $vm = require('node:vm');
const $file = require('node:path').join(__dirname, ${JSON.stringify(path.basename(entry) + '.wv3.cjs')});
$vm.compileFunction(require('node:fs').readFileSync($file, 'utf8'),
  ['exports', 'require', 'module', '__filename', '__dirname', 'process', 'global', 'Buffer'],
  { filename: $file, importModuleDynamically: $vm.constants.USE_MAIN_CONTEXT_DEFAULT_LOADER })
  .call(exports, exports, require, module, __filename, __dirname, process, global, Buffer);
`;

const asciiJson = (text) =>
  JSON.stringify(JSON.stringify(JSON.parse(text))).replace(
    /[\u007f-\uffff]/g,
    (c) => '\\u' + c.charCodeAt(0).toString(16).padStart(4, '0')
  );

// Joins the ES modules reachable from `root` into one file. Preferably that is
// a CommonJS file next to `root`, which the runtime can map instead of
// copying, with a small ES module to stand in for `root`; where that would
// show (top-level await, exports that change, ES modules kept as files) it is
// an ES module in the place of `root`. ES modules in `keep` stay files.
export async function moduleBundle(graph, root, keep) {
  const outDir = path.dirname(root);
  const relativeTo = (abs) => JSON.stringify(relative(outDir, abs));
  const problems = [];
  const members = new Set();
  let asModule = false;
  const plugin = {
    name: 'webview3-pack',
    resolveId(spec, importer, options) {
      // rolldown's own helper module.
      if (!importer || importer.includes('\0rolldown') || spec.includes('\0rolldown')) return null;
      const m = graph.get(path.resolve(importer));
      const known = (options.kind === 'dynamic-import' ? m.imports : m.requires).find((x) => x.spec === spec);
      if (options.kind === 'dynamic-import') {
        return { id: known?.target?.abs ? relative(outDir, known.target.abs) : spec, external: true };
      }
      if (!known?.target) {
        problems.push('unresolved ' + spec);
        return { id: spec, external: true };
      }
      const { builtin, abs } = known.target;
      if (builtin) return { id: spec, external: true };
      if (graph.get(abs).kind === 'esm' && !keep.has(abs)) return abs;
      if (graph.get(abs).kind === 'esm') asModule = true;
      return { id: relative(outDir, abs), external: true };
    },
    load(id) {
      if (id.includes('\0')) return null;
      const m = graph.get(path.resolve(id));
      members.add(m.abs);
      if (m.fail) problems.push(m.rel + ': ' + m.fail);
      if (m.awaits) asModule = true;
      const e = new Edits(m.code);
      // Helpers defined in front of the bundle: `require` may be the module's own.
      for (const { node, prop } of m.metas ?? []) e.replace(node.start, node.end, `$wv3${prop}(${relativeTo(m.abs)})`);
      // Not defined in ES modules, so they must stay undefined here.
      for (const name of ['require', 'module', 'exports', '__filename', '__dirname']) {
        for (const { node } of m.scopes.free.get(name) ?? []) e.replace(node.start, node.end, '$wv3esm_' + name);
      }
      return { code: e.apply(), moduleSideEffects: !sideEffectFree(m) };
    }
  };
  const build = await rolldown({
    input: root,
    cwd: graph.root,
    platform: 'node',
    plugins: [plugin],
    logLevel: 'silent'
  });
  const generate = async (format) =>
    (
      await build.generate({
        format,
        comments: { legal: true, annotation: false, jsdoc: false },
        codeSplitting: false,
        ...(format === 'cjs' ? { exports: 'named' } : {})
      })
    ).output[0].code;
  let code;
  try {
    code = await generate('esm');
  } catch (e) {
    return { problems: ['rolldown: ' + e.message.split('\n').find((l) => l.trim())] };
  }
  if (problems.length || members.size < 2) return { problems: problems.length ? problems : ['a single file already'] };
  const names = exportedNames(graph, root, new Set());
  if (asModule || !names || exportsChange(parse(code, 'module'))) {
    return {
      members,
      code:
        `import { fileURLToPath as $wv3toPath } from 'node:url';\n` +
        `import { dirname as $wv3parent, join as $wv3join } from 'node:path';\n` +
        `const $wv3filename = (rel) => $wv3join($wv3toPath(import.meta.url), '..', rel);\nconst $wv3dirname = (rel) => $wv3parent($wv3filename(rel));\n` +
        `const $wv3url = (rel) => new URL(rel, import.meta.url).href;\n` +
        code
    };
  }
  code = await generate('cjs');
  code =
    `"use strict";\nconst $wv3require = require;\n` +
    `const $wv3filename = (rel) => $wv3require('node:path').join(__dirname, rel);\nconst $wv3dirname = (rel) => $wv3require('node:path').dirname($wv3filename(rel));\n` +
    `const $wv3url = (rel) => $wv3require('node:url').pathToFileURL($wv3filename(rel)).href;\n` +
    code;
  const file = path.basename(root) + '.wv3.cjs';
  const stub =
    `import { createRequire as $r } from 'node:module';\nconst $m = $r(import.meta.url)(${JSON.stringify('./' + file)});\n` +
    [...names]
      .map((n, i) =>
        n === 'default'
          ? 'export default $m.default;'
          : `const $${i} = $m[${JSON.stringify(n)}];\nexport { $${i} as ${/^[\w$]+$/.test(n) ? n : JSON.stringify(n)} };`
      )
      .join('\n') +
    '\n';
  return { code, stub, file: path.join(outDir, file), members };
}

export function sideEffectFree(m) {
  const s = m.pkg.json.sideEffects;
  if (s === false) return true;
  if (!Array.isArray(s)) return false;
  const rel = path.relative(m.pkg.dir, m.abs).split(path.sep).join('/');
  return !s.some((g) => {
    g = g.replace(/^\.\//, '');
    return path.posix.matchesGlob(rel, g) || (!g.includes('/') && path.posix.matchesGlob(path.posix.basename(rel), g));
  });
}

export function exportedNames(graph, abs, busy) {
  const m = graph.get(abs);
  if (busy.has(abs)) return new Set();
  busy.add(abs);
  if (m.kind !== 'esm' || !m.staticExports) return null;
  const names = new Set();
  for (const s of m.staticExports) {
    for (const e of s.entries) {
      if (e.exportName.kind === 'Name') names.add(e.exportName.name);
      else if (e.exportName.kind === 'Default') names.add('default');
      else {
        const t = m.requires.find((r) => r.spec === e.moduleRequest.value)?.target;
        const inner = t?.abs && exportedNames(graph, t.abs, busy);
        if (!inner) return null;
        for (const n of inner) if (n !== 'default') names.add(n);
      }
    }
  }
  return names;
}

// The stand-in copies export values once, so none may change later: every
// name in the joined module's export list must be written only where declared.
function exportsChange(ast) {
  if (!ast) return true;
  const { top } = analyze(ast.program);
  for (const n of ast.program.body) {
    if (n.type === 'ExportAllDeclaration') return true;
    if (n.type === 'ExportNamedDeclaration') {
      if (n.source || n.declaration) return true;
      for (const s of n.specifiers) {
        const b = top.names.get(s.local.name);
        // An imported name may be a live binding of a file that stays.
        if (!b || b.kind === 'import' || b.refs.some((r) => r.write && !r.init)) return true;
      }
    }
  }
  return false;
}
