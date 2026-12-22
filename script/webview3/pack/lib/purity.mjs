// Which modules may be evaluated later than the application wrote it?
//
// Only those whose loading nobody can observe. Two sources of evidence:
//   - the package says so ("sideEffects" in package.json, the same contract
//     every bundler relies on), for the module and everything it loads;
//   - probe.cjs loads it in a separate, sandboxed Node process and finds that
//     no object that existed before was touched, nothing was started and
//     nothing was written.
import { spawnSync } from 'node:child_process';
import path from 'node:path';

import { sideEffectFree } from './bundle.mjs';
import { reassigned } from './graph.mjs';
import { runsAtLoad } from './js.mjs';

const WRAPPERS =
  /^(__importDefault|__importStar|_interopRequireDefault|_interopRequireWildcard|__toESM|_interopDefault|_interopNamespaceDefault|_interopDefaultLegacy|_interopNamespace)$/;

export class Purity {
  constructor(graph, { probe }) {
    this.graph = graph;
    this.probe = probe;
    this.results = new Map();
    this.probed = [];
    this.envWrites = null;
  }

  // Everything evaluated by loading `abs`.
  loaded(abs) {
    const seen = new Set([abs]);
    for (const a of seen) {
      const m = this.graph.get(a);
      for (const r of [...m.requires, ...m.imports]) if (r.target?.abs && r.atLoad) seen.add(r.target.abs);
    }
    return seen;
  }

  isPure(abs) {
    let r = this.results.get(abs);
    if (r === undefined) {
      this.results.set(abs, (r = this.check(abs)));
      // Whatever a traceless load loaded is traceless too.
      if (r) for (const a of this.loaded(abs)) this.results.set(a, true);
    }
    return r;
  }

  check(abs) {
    const loaded = [...this.loaded(abs)].map((a) => this.graph.get(a));
    if (loaded.every((m) => m.kind === 'json' || sideEffectFree(m))) return true;
    if (
      !this.probe ||
      loaded.some(
        (m) =>
          m.kind === 'native' ||
          m.kind === 'other' ||
          m.pkg.native ||
          m.pkg.rel === '' ||
          [...m.requires, ...m.imports].some((r) => /^electron(\/|$)/.test(r.target?.builtin ?? ''))
      )
    ) {
      return false;
    }
    const { stdout } = spawnSync(
      process.execPath,
      ['--permission', '--allow-fs-read=*', '--no-warnings', path.join(import.meta.dirname, 'probe.cjs'), abs],
      { encoding: 'utf8', timeout: 30000, windowsHide: true }
    );
    let result;
    try {
      result = JSON.parse(stdout.trim().split('\n').pop());
    } catch {
      result = { changes: ['did not finish'] };
    }
    // Environment variables read while loading: fine unless the application
    // sets them itself, in which case the time of reading matters.
    const early = (result.env ?? []).filter((k) => this.writesEnv(k, loaded));
    if (early.length) result.changes.push('reads environment the application sets: ' + early.join(', '));
    this.probed.push({ file: this.graph.rel(abs), changes: result.changes.slice(0, 6) });
    return result.changes.length === 0;
  }

  // Does any other module assign this variable?
  writesEnv(key, loaded) {
    if (!this.envWrites) {
      this.envWrites = new Map();
      for (const m of this.graph.modules.values()) {
        const add = (k) => this.envWrites.set(k, [...(this.envWrites.get(k) ?? []), m]);
        for (const x of m.code.matchAll(
          /process\.env(?:\.(\w+)|\[\s*['"](\w+)['"]\s*\]|(\[[^\]\n]*\]))\s*(?:[|&?]{2}|\+)?=(?![=>])/g
        )) {
          add(x[1] ?? x[2] ?? '*');
        }
        if (/Object\.assign\(\s*process\.env\b|process\.env\s*=(?![=>])|loadEnvFile\(/.test(m.code)) add('*');
      }
    }
    return ['*', key].some((k) => this.envWrites.get(k)?.some((m) => !loaded.includes(m)));
  }
}

// Lazy bindings and re-exports for one bundled CommonJS module.
export function lazyParts(graph, m, purity, isBundled) {
  if (m.kind !== 'cjs' || m.scopes.hasDirectEval || m.scopes.hasWith) return null;
  const { parents, top } = m.scopes;
  const out = { bindings: [], stars: [] };
  const byNode = new Map(m.requires.map((r) => [r.node, r]));
  const eligible = (r) => r?.target?.abs && isBundled(r.target.abs) && graph.get(r.target.abs).kind === 'cjs';

  // Re-exports: getters that load the module when someone asks for a name.
  graph.exportsOf(m.abs);
  for (const s of m.stars ?? []) {
    const r = s.require;
    // Asking about the module itself covers all its re-exports at once.
    if (!eligible(r) || !purity.isPure(m.abs)) continue;
    const { names, exact } = graph.exportsOf(r.target.abs);
    if (!exact) continue;
    if (s.loop) {
      const binding = [...top.names.values()].find((b) => b.node?.init === r.node);
      const loop = parents.get(s.loop);
      if (!binding || loop.type !== 'ExpressionStatement' || !runsAtLoad(s.loop, parents) || reassigned(binding)) {
        continue;
      }
      const declaration = parents.get(binding.node);
      const only = binding.refs.every((x) => x.init || (x.node.start >= loop.start && x.node.end <= loop.end));
      if (!only || declaration.declarations.length !== 1) continue;
      out.stars.push({
        start: loop.start,
        onto: 'exports',
        end: loop.end,
        declaration,
        abs: r.target.abs,
        require: r,
        names: visible(names)
      });
    } else {
      const call = parents.get(r.node);
      const st = parents.get(call);
      if (
        call.type !== 'CallExpression' ||
        !/__exportStar\)?$/.test(m.code.slice(call.callee.start, call.callee.end)) ||
        st.type !== 'ExpressionStatement'
      ) {
        continue;
      }
      const onto = m.code.slice(call.arguments[1].start, call.arguments[1].end);
      out.stars.push({ start: st.start, end: st.end, onto, abs: r.target.abs, require: r, names: visible(names) });
    }
  }
  const done = new Set(out.stars.map((s) => s.require));

  // const x = [helper](require('y')) used only by functions that run later.
  for (const b of top.names.values()) {
    const d = b.node;
    if (
      !['const', 'let', 'var'].includes(b.kind) ||
      d?.type !== 'VariableDeclarator' ||
      d.id.type !== 'Identifier' ||
      !d.init
    ) {
      continue;
    }
    if (!m.program.body.includes(parents.get(d))) continue;
    let call = d.init;
    let wrap = '';
    if (!byNode.has(call)) {
      if (call.type !== 'CallExpression' || call.callee.type !== 'Identifier' || !WRAPPERS.test(call.callee.name)) {
        continue;
      }
      const [first, ...rest] = call.arguments;
      if (!byNode.has(first) || rest.some((a) => a.type !== 'Literal')) continue;
      wrap = rest.length
        ? `(m) => ${call.callee.name}(m, ${rest.map((a) => m.code.slice(a.start, a.end)).join(', ')})`
        : call.callee.name;
      call = first;
    }
    const r = byNode.get(call);
    // Inside a package the parts are mostly used together; a thunk each would
    // cost more than it saves.
    if (!eligible(r) || graph.get(r.target.abs).pkg === m.pkg) continue;
    if (done.has(r) || reassigned(b) || b.refs.filter((x) => x.init).length !== 1) continue;
    const refs = b.refs.filter((x) => !x.write);
    if (!refs.length || refs.some((x) => runsAtLoad(x.node, parents))) continue;
    if (!purity.isPure(r.target.abs)) continue;
    out.bindings.push({ init: d.init, wrap, abs: r.target.abs, require: r, refs });
  }
  return out.bindings.length || out.stars.length ? out : null;
}

const visible = (names) => [...names].filter((n) => n !== 'default' && n !== '__esModule');
