// The application's module graph, resolved with Node's own algorithm, plus the
// checks that decide whether a module may leave its file.
import fs from 'node:fs';
import { createRequire, isBuiltin } from 'node:module';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

import { RESERVED } from './bundle.mjs';
import { analyze, parse, runsAtLoad, stringValue, toAscii, walk } from './js.mjs';

const ELECTRON = new Set(['electron', 'electron/main', 'electron/common', 'electron/renderer', 'electron/utility']);
const isTop = (r) => r.write && !r.init;

export class Graph {
  // `files`: the archive's own names. Its lookups are case sensitive even where
  // the file system is not.
  constructor(root, files) {
    this.root = fs.realpathSync(root);
    this.files = files;
    this.modules = new Map();
    this.packages = new Map();
  }

  rel(abs) {
    return path.relative(this.root, abs).split(path.sep).join('/');
  }
  inside(abs) {
    const r = path.relative(this.root, abs);
    return !!r && !r.startsWith('..') && !path.isAbsolute(r);
  }

  has(abs) {
    return this.inside(abs) && this.files.has(this.rel(abs));
  }

  // Nearest package.json with a name; the application itself has rel ''.
  packageOf(abs) {
    let dir = path.dirname(abs);
    const seen = [];
    let pkg;
    for (;;) {
      if ((pkg = this.packages.get(dir))) break;
      seen.push(dir);
      let json;
      try {
        json = JSON.parse(fs.readFileSync(path.join(dir, 'package.json'), 'utf8'));
      } catch {}
      if (json?.name || dir === this.root || !this.inside(dir)) {
        pkg = { dir, rel: this.inside(dir) ? this.rel(dir) : '', json: json ?? {} };
        pkg.native = pkg.rel !== '' && (json?.gypfile === true || hasNative(dir));
        break;
      }
      dir = path.dirname(dir);
    }
    for (const d of seen) this.packages.set(d, pkg);
    return pkg;
  }

  // Node's "type" lookup uses the nearest package.json, named or not.
  typeOf(abs) {
    for (let dir = path.dirname(abs); this.inside(dir) || dir === this.root; dir = path.dirname(dir)) {
      try {
        return JSON.parse(fs.readFileSync(path.join(dir, 'package.json'), 'utf8')).type;
      } catch {}
    }
  }

  // -> { builtin } | { abs } | null
  resolve(spec, from, how) {
    if (isBuiltin(spec) || ELECTRON.has(spec)) return { builtin: spec };
    let abs;
    try {
      abs =
        how === 'import'
          ? fileURLToPath(import.meta.resolve(spec, pathToFileURL(from).href))
          : createRequire(from).resolve(spec);
    } catch {
      return null;
    }
    return this.has(abs) ? { abs } : null;
  }

  get(abs) {
    let m = this.modules.get(abs);
    if (!m) this.modules.set(abs, (m = this.load(abs)));
    return m;
  }

  load(abs) {
    const m = {
      abs,
      rel: this.rel(abs),
      pkg: this.packageOf(abs),
      kind: 'other',
      code: '',
      requires: [],
      imports: [],
      strings: [],
      paths: [],
      opaque: [],
      fail: null
    };
    const ext = path.extname(abs);
    if (ext === '.node') {
      m.kind = 'native';
      return m;
    }
    if (ext === '.json') {
      m.kind = 'json';
      m.code = fs.readFileSync(abs, 'utf8').replace(/^﻿/, '');
      return m;
    }
    if (!['.js', '.cjs', '.mjs'].includes(ext)) return m;
    const type = ext === '.js' ? this.typeOf(abs) : ext === '.mjs' ? 'module' : 'commonjs';
    m.source = fs.readFileSync(abs, 'utf8').replace(/^﻿/, '');
    let ast = parse(m.source, type === 'module' ? 'module' : 'commonjs');
    m.kind = type === 'module' ? 'esm' : 'cjs';
    if (!ast) {
      m.fail = 'does not parse as ' + m.kind;
      // Without a "type" Node retries as a module.
      if (type === undefined && (ast = parse(m.source, 'module'))) m.kind = 'esm';
      else return m;
    }
    m.code = toAscii(m.source, [m.kind === 'esm' ? 'module' : 'commonjs']);
    if (m.code === null) {
      m.fail ??= 'non-ASCII raw template text';
      m.code = m.source;
    } else if (m.code !== m.source) {
      ast = parse(m.code, m.kind === 'esm' ? 'module' : 'commonjs');
    }
    m.program = ast.program;
    m.comments = ast.comments;
    m.scopes = analyze(ast.program);
    if (m.kind === 'cjs') this.scanCommonJs(m);
    else this.scanModule(m, ast.module);
    this.scanCommon(m);
    if (m.pkg.native) m.fail ??= 'package has a native addon';
    // Unpacked for a reason, usually because another program opens it.
    if (this.files.get(m.rel).unpacked) m.fail ??= 'kept outside the archive';
    return m;
  }

  scanCommonJs(m) {
    const { free, parents, hasDirectEval, hasWith } = m.scopes;
    const inside = (n) => parents.get(n);
    const fail = (why) => {
      m.fail ??= why;
    };
    for (const { node, write } of free.get('require') ?? []) {
      const p = inside(node);
      if (write) fail('assigns require');
      else if (p.type === 'CallExpression' && p.callee === node) {
        const spec = p.arguments.length === 1 ? stringValue(p.arguments[0]) : undefined;
        if (spec === undefined) {
          m.fullRequire = true;
          m.opaque.push({ how: 'require', node: p });
          continue;
        }
        const target = this.resolve(spec, m.abs, 'require');
        // Left to a require() created for the original file, so a missing
        // optional dependency fails (or appears later) exactly as before.
        if (!target) m.fullRequire = true;
        m.requires.push({ node: p, arg: p.arguments[0], spec, target, atLoad: runsAtLoad(p, parents) });
      } else if (p.type === 'UnaryExpression') {
        continue;
      } else {
        m.fullRequire = true;
        const prop = p.type === 'MemberExpression' && p.object === node && !p.computed ? p.property.name : null;
        if (prop === 'resolve' && inside(p).type === 'CallExpression') {
          const spec = stringValue(inside(p).arguments[0]);
          const target = spec !== undefined && this.resolve(spec, m.abs, 'require');
          if (target?.abs) m.paths.push({ node: inside(p), abs: target.abs });
          if (spec === undefined) m.opaque.push({ how: 'require', node: p });
        } else if (prop === 'cache') {
          const key = inside(p).type === 'MemberExpression' && inside(p).object === p ? inside(p).property : null;
          const self = key && m.code.slice(key.start, key.end);
          if (
            inside(inside(p)).type === 'UnaryExpression' &&
            ['__filename', 'module.id', 'module.filename'].includes(self)
          ) {
            m.reloads = true;
          } else if (inside(inside(p)).type === 'UnaryExpression' || !key) fail('manipulates require.cache');
        } else if (prop === 'extensions') {
          fail('uses require.extensions');
        } else if (prop !== 'main') {
          m.opaque.push({ how: 'require', node: p });
        }
      }
    }
    for (const { node, write } of free.get('module') ?? []) {
      const p = inside(node);
      if (write) {
        fail('assigns module');
        continue;
      }
      if (p.type === 'UnaryExpression') continue;
      if (p.type === 'MemberExpression' && p.object === node) {
        const prop = p.computed ? stringValue(p.property) : p.property.name;
        if (prop === 'exports') continue;
        m.fullModule = true;
        if (prop === 'require') {
          m.fullRequire = true;
          m.opaque.push({ how: 'require', node: p });
        }
        if (prop === 'parent') m.usesParent = true;
        if (prop === 'children' || prop === 'paths' || prop === undefined) fail('uses module.' + (prop ?? '[...]'));
      } else {
        m.fullModule = true;
      }
    }
    if (free.has('__filename') || free.has('__dirname')) m.usesPath = true;
    if (free.has('arguments')) fail("uses the wrapper's arguments");
    if (hasDirectEval && !m.scopes.top.names.has('eval')) {
      m.fullRequire = m.fullModule = m.usesPath = true;
      m.opaque.push({ how: 'require' }, { how: 'import' });
    }
    if (hasWith) fail('uses with');
    for (const name of free.keys()) if (RESERVED.test(name)) fail('uses the global ' + name);
    // Code that replaces parts of Node's loader expects every load to pass
    // through it.
    if (
      m.requires.some((r) => /^(node:)?module$/.test(r.spec)) &&
      /\b_(load|resolveFilename|extensions|compile|findPath|nodeModulePaths|initPaths)\b|\bregister(Hooks)?\s*\(|Module\.(wrap|prototype)/.test(
        m.code
      )
    ) {
      m.patchesLoader = true;
    }
  }

  scanModule(m, record) {
    const add = (request) => {
      const spec = request.value;
      m.requires.push({ request, spec, target: this.resolve(spec, m.abs, 'import'), atLoad: true });
    };
    m.staticImports = record.staticImports;
    m.staticExports = record.staticExports;
    const seen = new Set();
    for (const i of record.staticImports) {
      if (!seen.has(i.start)) {
        seen.add(i.start);
        add(i.moduleRequest);
      }
    }
    for (const e of record.staticExports) {
      const r = e.entries.find((x) => x.moduleRequest)?.moduleRequest;
      if (r && !seen.has(e.start)) {
        seen.add(e.start);
        add(r);
      }
    }
    walk(m.program, (n) => {
      if (
        (n.type === 'AwaitExpression' || (n.type === 'ForOfStatement' && n.await)) &&
        runsAtLoad(n, m.scopes.parents)
      ) {
        m.awaits = true;
      }
      if (n.type === 'MetaProperty' && n.meta.name === 'import') {
        const p = m.scopes.parents.get(n);
        const prop = p.type === 'MemberExpression' && !p.computed ? p.property.name : null;
        if (!['url', 'dirname', 'filename'].includes(prop)) m.fail ??= 'uses import.meta' + (prop ? '.' + prop : '');
        (m.metas ??= []).push({ node: p, prop });
      }
    });
  }

  // Dynamic loading, text that could name a file, and stack inspection.
  scanCommon(m) {
    const { parents } = m.scopes;
    const taken = new Set(m.requires.map((r) => r.arg).filter(Boolean));
    walk(m.program, (n, parent, key) => {
      if (n.type === 'ImportExpression') {
        const spec = stringValue(n.source);
        if (spec === undefined) m.opaque.push({ how: 'import', node: n });
        else {
          taken.add(n.source);
          m.imports.push({
            node: n,
            spec,
            target: this.resolve(spec, m.abs, 'import'),
            atLoad: runsAtLoad(n, parents)
          });
        }
      } else if (
        (n.type === 'CallExpression' || n.type === 'NewExpression') &&
        (n.callee.name === 'Function' || n.callee.name === 'eval')
      ) {
        for (const a of n.arguments) {
          const s = m.code.slice(a.start, a.end);
          if (/\bimport\s*\(/.test(s)) {
            m.functionImport = true;
            m.opaque.push({ how: 'import', node: n });
          }
          if (/\brequire\b/.test(s)) {
            m.functionImport = true;
            m.opaque.push({ how: 'require', node: n });
          }
        }
      } else if (n.type === 'Identifier' && n.name === 'createRequire') {
        m.createsRequire = true;
      }
      const s = stringValue(n);
      if (
        s !== undefined &&
        !taken.has(n) &&
        !(parent.type === 'ImportDeclaration' || key === 'key') &&
        s.length < 300 &&
        !/[\s<>(){}]/.test(s)
      ) {
        m.strings.push({ node: n, value: s });
      }
      const file = this.pathValue(n, m);
      if (file !== undefined && this.has(file)) m.paths.push({ node: n, abs: file });
    });
    if (/prepareStackTrace|\.getFileName\s*\(|getCallSites?\b|\bcallsites?\b/.test(m.code)) {
      m.stackAware = true;
      m.fail ??= "inspects its callers' file names";
    }
  }

  // join(__dirname, 'x'), `${__dirname}/x`, __dirname + '/x', new URL('x', import.meta.url)
  pathValue(n, m) {
    const isDir = (e) =>
      (e.type === 'Identifier' && e.name === '__dirname') ||
      (e.type === 'MemberExpression' && e.object.type === 'MetaProperty' && e.property.name === 'dirname');
    const dir = path.dirname(m.abs);
    if (
      n.type === 'CallExpression' &&
      n.arguments.length > 1 &&
      n.arguments[0].type !== 'SpreadElement' &&
      isDir(n.arguments[0])
    ) {
      const rest = n.arguments.slice(1).map(stringValue);
      if (rest.every((s) => s !== undefined)) return path.join(dir, ...rest);
    } else if (
      n.type === 'TemplateLiteral' &&
      n.expressions.length === 1 &&
      n.quasis[0].value.cooked === '' &&
      isDir(n.expressions[0])
    ) {
      return path.join(dir, n.quasis[1].value.cooked);
    } else if (
      n.type === 'BinaryExpression' &&
      n.operator === '+' &&
      isDir(n.left) &&
      stringValue(n.right) !== undefined
    ) {
      return path.join(dir, stringValue(n.right));
    } else if (
      n.type === 'NewExpression' &&
      n.callee.name === 'URL' &&
      n.arguments.length === 2 &&
      stringValue(n.arguments[0]) !== undefined &&
      m.code.slice(n.arguments[1].start, n.arguments[1].end) === 'import.meta.url' &&
      !/^[a-z]+:/i.test(stringValue(n.arguments[0]))
    ) {
      return path.join(dir, stringValue(n.arguments[0]));
    }
  }

  // node_modules directories a bare specifier can be found in.
  chain(abs) {
    const out = [];
    for (let d = path.dirname(abs); ; d = path.dirname(d)) {
      if (path.basename(d) !== 'node_modules' && fs.existsSync(path.join(d, 'node_modules'))) out.push(d);
      if (d === this.root || !this.inside(d)) return out.join('|');
    }
  }

  // Everything loaded through static edges from `roots`.
  closure(roots) {
    const seen = new Set(roots);
    for (const abs of seen) {
      for (const r of this.get(abs).requires) if (r.target?.abs) seen.add(r.target.abs);
    }
    return seen;
  }

  // Exported names of a CommonJS module, from its syntax alone. `exact` means
  // the module cannot have other enumerable names.
  exportsOf(abs, busy = new Set()) {
    const m = this.get(abs);
    if (m.exportNames) return m.exportNames;
    const out = { names: new Set(), exact: m.kind === 'cjs' };
    if (m.kind !== 'cjs' || busy.has(abs)) return { names: out.names, exact: false };
    busy.add(abs);
    const { parents, free, top } = m.scopes;
    const up = (n) => parents.get(n);
    const requireOf = (n) => {
      if (n?.type === 'Identifier') {
        const b = top.names.get(n.name);
        if (b?.kind === 'var' || b?.kind === 'const' || b?.kind === 'let') n = b.node.init;
      }
      if (
        n?.type === 'CallExpression' &&
        n.callee.type === 'Identifier' &&
        n.arguments.length &&
        n.callee.name !== 'require'
      ) {
        n = n.arguments[0];
      }
      return m.requires.find((r) => r.node === n);
    };
    const star = (n) => {
      const r = requireOf(n);
      if (!r?.target?.abs) {
        out.exact = false;
        return;
      }
      const inner = this.exportsOf(r.target.abs, busy);
      for (const x of inner.names) if (x !== 'default' && x !== '__esModule') out.names.add(x);
      out.exact &&= inner.exact;
      (m.stars ??= []).push({ node: n, require: r });
    };
    const object = (o) => {
      for (const p of o.properties) {
        if (p.type === 'SpreadElement') star(p.argument);
        else if (!p.computed && (p.key.name ?? p.key.value) !== undefined) {
          out.names.add(String(p.key.name ?? p.key.value));
        } else out.exact = false;
      }
    };
    // `e` is `exports` or `module.exports`.
    const use = (e) => {
      const p = up(e);
      if (p.type === 'MemberExpression' && p.object === e && !p.computed) {
        out.names.add(p.property.name);
        return;
      }
      if (p.type === 'MemberExpression' && p.object === e && stringValue(p.property) !== undefined) {
        out.names.add(stringValue(p.property));
        return;
      }
      if (p.type === 'AssignmentExpression' && p.left === e) {
        if (p.right.type === 'ObjectExpression') object(p.right);
        else if (p.right.type === 'CallExpression' && p.right.callee.name === '__toCommonJS') {
          return;
        } // names follow in `0 && (...)`
        else out.exact = false;
        return;
      }
      if (p.type === 'CallExpression' && p.arguments.includes(e)) {
        const callee = m.code.slice(p.callee.start, p.callee.end);
        if (/(^|\.)defineProperty$/.test(callee) && stringValue(p.arguments[1]) !== undefined) {
          const flags = p.arguments[2];
          if (
            stringValue(p.arguments[1]) === '__esModule' &&
            !/enumerable/.test(m.code.slice(flags.start, flags.end))
          ) {
            return;
          }
          // Babel's `export *` loop: names come from the enclosing forEach.
          out.names.add(stringValue(p.arguments[1]));
          return;
        }
        if (/__exportStar\)?$/.test(callee)) return star(p.arguments[0]);
        if (/__reExport\)?$/.test(callee)) return star(p.arguments[1]);
        if (/defineProperty$/.test(callee) && babelStar(p)) return;
        if (/hasOwnProperty\.call$/.test(callee)) return;
      }
      if (p.type === 'BinaryExpression' && p.operator === 'in') return;
      if (p.type === 'MemberExpression' && babelStar(p)) return;
      out.exact = false;
    };
    // Object.keys(_x).forEach(function (key) { ... })
    const babelStar = (n) => {
      for (let f = n; (f = up(f)); ) {
        if (f.type !== 'FunctionExpression') continue;
        const call = up(f);
        const o =
          call.type === 'CallExpression' &&
          call.callee.type === 'MemberExpression' &&
          call.callee.property.name === 'forEach' &&
          call.callee.object;
        if (!o || o.type !== 'CallExpression' || m.code.slice(o.callee.start, o.callee.end) !== 'Object.keys') {
          return false;
        }
        if (!(m.stars ?? []).some((s) => s.loop === call)) {
          star(o.arguments[0]);
          if (m.stars) m.stars.at(-1).loop = call;
        }
        return true;
      }
      return false;
    };
    for (const { node, write } of free.get('exports') ?? []) {
      if (write) out.exact = false;
      else use(node);
    }
    for (const { node } of free.get('module') ?? []) {
      const p = up(node);
      if (p.type === 'MemberExpression' && !p.computed && p.property.name === 'exports') use(p);
      else if (p.type !== 'UnaryExpression') out.exact = false;
    }
    if (m.scopes.hasDirectEval) out.exact = false;
    return (m.exportNames = out);
  }
}

function hasNative(dir) {
  if (fs.existsSync(path.join(dir, 'binding.gyp'))) return true;
  const visit = (d, depth) =>
    fs
      .readdirSync(d, { withFileTypes: true })
      .some((e) =>
        e.isDirectory()
          ? e.name !== 'node_modules' && depth < 6 && visit(path.join(d, e.name), depth + 1)
          : e.name.endsWith('.node')
      );
  return visit(dir, 0);
}

export const reassigned = (b) => b.refs.some(isTop);
