// Parsing, scope analysis and text edits shared by the packer. Source text is
// never reprinted: every change is an edit at a parser-reported position, so
// whatever is not edited stays byte for byte what the app shipped.
import path from 'node:path';
import { pathToFileURL } from 'node:url';

let parser;
export let rolldown;

// rolldown is a dev dependency of the Electron repository itself.
export async function loadTools(dir) {
  const at = (file) => import(pathToFileURL(path.join(dir, 'dist', file)));
  parser = (await at('utils-index.mjs')).parseSync;
  rolldown = (await at('index.mjs')).rolldown;
}

// sourceType: 'commonjs' (top-level return, new.target), 'module' or 'script'.
export function parse(code, sourceType) {
  const r = parser(sourceType === 'module' ? 'a.mjs' : 'a.cjs', code, { sourceType, preserveParens: false });
  if (r.errors.length) return null;
  return { program: r.program, comments: r.comments, module: r.module };
}

export const isNode = (v) => v !== null && typeof v === 'object' && typeof v.type === 'string';

export function* children(node) {
  for (const [key, v] of Object.entries(node)) {
    if (Array.isArray(v)) {
      for (const e of v) if (isNode(e)) yield [e, key];
    } else if (isNode(v)) {
      yield [v, key];
    }
  }
}

export function walk(root, enter) {
  const visit = (node, parent, key) => {
    if (enter(node, parent, key) === false) return;
    for (const [c, k] of children(node)) visit(c, node, k);
  };
  visit(root, null, null);
}

const isFunction = (n) =>
  n.type === 'FunctionDeclaration' || n.type === 'FunctionExpression' || n.type === 'ArrowFunctionExpression';

class Scope {
  constructor(parent, node, isFunctionScope) {
    this.parent = parent;
    this.node = node;
    this.isFunctionScope = isFunctionScope;
    this.names = new Map();
  }

  declare(name, kind, node) {
    let b = this.names.get(name);
    if (!b) this.names.set(name, (b = { name, kind, node, refs: [], scope: this }));
    return b;
  }
}

function* patternNames(p) {
  if (!p) return;
  switch (p.type) {
    case 'Identifier':
      yield p;
      break;
    case 'ObjectPattern':
      for (const q of p.properties) yield* patternNames(q.type === 'RestElement' ? q.argument : q.value);
      break;
    case 'ArrayPattern':
      for (const q of p.elements) yield* patternNames(q);
      break;
    case 'AssignmentPattern':
      yield* patternNames(p.left);
      break;
    case 'RestElement':
      yield* patternNames(p.argument);
      break;
  }
}

// Resolves every identifier. Returns
//   parents: Map node -> parent node
//   top:     the outermost scope (what a CommonJS wrapper function would hold)
//   free:    Map name -> refs that no declaration in the file binds
// A ref is {node, write, scope}.
export function analyze(program) {
  const parents = new Map();
  const pending = [];
  const top = new Scope(null, program, true);
  let hasDirectEval = false;
  let hasWith = false;

  const functionScope = (s) => {
    while (!s.isFunctionScope) s = s.parent;
    return s;
  };
  const declareBlock = (body, scope) => {
    for (const st of body) {
      const d = st.type === 'ExportNamedDeclaration' || st.type === 'ExportDefaultDeclaration' ? st.declaration : st;
      if (!d) continue;
      if (d.type === 'VariableDeclaration' && d.kind !== 'var') {
        for (const x of d.declarations) for (const id of patternNames(x.id)) scope.declare(id.name, d.kind, x);
      } else if (d.type === 'ClassDeclaration' && d.id) {
        scope.declare(d.id.name, 'class', d);
      } else if (d.type === 'FunctionDeclaration' && d.id) {
        scope.declare(d.id.name, 'function', d);
        // Sloppy mode also binds block functions in the enclosing function.
        if (!scope.isFunctionScope) functionScope(scope).declare(d.id.name, 'function', d);
      } else if (d.type === 'ImportDeclaration') {
        for (const s of d.specifiers) scope.declare(s.local.name, 'import', s);
      }
    }
  };
  const ref = (node, scope, write) => pending.push({ node, scope, write });

  const pattern = (p, scope, write) => {
    if (!p) return;
    switch (p.type) {
      case 'Identifier':
        ref(p, scope, write);
        break;
      case 'ObjectPattern':
        for (const q of p.properties) {
          parents.set(q, p);
          if (q.type === 'RestElement') {
            parents.set(q.argument, q);
            pattern(q.argument, scope, write);
            continue;
          }
          parents.set(q.key, q);
          parents.set(q.value, q);
          if (q.computed) visit(q.key, scope);
          pattern(q.value, scope, write);
        }
        break;
      case 'ArrayPattern':
        for (const q of p.elements) {
          if (q) {
            parents.set(q, p);
            pattern(q, scope, write);
          }
        }
        break;
      case 'AssignmentPattern':
        parents.set(p.left, p);
        parents.set(p.right, p);
        pattern(p.left, scope, write);
        visit(p.right, scope);
        break;
      case 'RestElement':
        parents.set(p.argument, p);
        pattern(p.argument, scope, write);
        break;
      default:
        visit(p, scope);
    }
  };

  const func = (node, scope) => {
    const s = new Scope(scope, node, true);
    if (node.type === 'FunctionExpression' && node.id) s.declare(node.id.name, 'self', node);
    for (const p of node.params) {
      parents.set(p, node);
      for (const id of patternNames(p)) s.declare(id.name, 'param', p);
    }
    for (const p of node.params) pattern(p, s, true);
    if (node.type !== 'ArrowFunctionExpression') s.declare('arguments', 'arguments', node);
    parents.set(node.body, node);
    if (node.body.type === 'BlockStatement') {
      declareBlock(node.body.body, s);
      for (const st of node.body.body) {
        parents.set(st, node.body);
        visit(st, s);
      }
    } else {
      visit(node.body, s);
    }
  };

  const generic = (node, scope) => {
    for (const [c] of children(node)) {
      parents.set(c, node);
      visit(c, scope);
    }
  };

  const visit = (node, scope) => {
    if (isFunction(node)) return func(node, scope);
    switch (node.type) {
      case 'Identifier':
        ref(node, scope, false);
        return;
      case 'BlockStatement':
      case 'StaticBlock': {
        const s = new Scope(scope, node, node.type === 'StaticBlock');
        declareBlock(node.body, s);
        generic(node, s);
        return;
      }
      case 'SwitchStatement': {
        parents.set(node.discriminant, node);
        visit(node.discriminant, scope);
        const s = new Scope(scope, node, false);
        declareBlock(
          node.cases.flatMap((c) => c.consequent),
          s
        );
        for (const c of node.cases) {
          parents.set(c, node);
          generic(c, s);
        }
        return;
      }
      case 'ForStatement':
      case 'ForInStatement':
      case 'ForOfStatement': {
        const s = new Scope(scope, node, false);
        const head = node.type === 'ForStatement' ? node.init : node.left;
        if (head?.type === 'VariableDeclaration') {
          declareBlock([head], s);
          if (node.type !== 'ForStatement') {
            // The loop writes the declared names on every iteration.
            for (const id of patternNames(head.declarations[0].id)) ref(id, s, true);
          }
        } else if (head && node.type !== 'ForStatement') {
          parents.set(head, node);
          pattern(head, s, true);
          for (const [c, k] of children(node)) {
            if (k !== 'left') {
              parents.set(c, node);
              visit(c, s);
            }
          }
          return;
        }
        generic(node, s);
        return;
      }
      case 'CatchClause': {
        const s = new Scope(scope, node, false);
        if (node.param) {
          for (const id of patternNames(node.param)) s.declare(id.name, 'param', node);
          parents.set(node.param, node);
          pattern(node.param, s, true);
        }
        parents.set(node.body, node);
        visit(node.body, s);
        return;
      }
      case 'ClassDeclaration':
      case 'ClassExpression': {
        const s = new Scope(scope, node, false);
        if (node.id) s.declare(node.id.name, 'self', node);
        for (const [c, k] of children(node)) {
          if (k !== 'id') {
            parents.set(c, node);
            visit(c, s);
          }
        }
        return;
      }
      case 'VariableDeclaration':
        for (const d of node.declarations) {
          parents.set(d, node);
          parents.set(d.id, d);
          if (node.kind === 'var') for (const id of patternNames(d.id)) functionScope(scope).declare(id.name, 'var', d);
          // Only the first write of a declaration is initialisation; `init`
          // marks it so callers can tell it from reassignment.
          for (const id of patternNames(d.id)) if (d.init) pending.push({ node: id, scope, write: true, init: true });
          if (d.id.type !== 'Identifier') patternDefaults(d.id, scope);
          if (d.init) {
            parents.set(d.init, d);
            visit(d.init, scope);
          }
        }
        return;
      case 'AssignmentExpression':
        parents.set(node.left, node);
        parents.set(node.right, node);
        pattern(node.left, scope, true);
        if (node.operator !== '=' && node.left.type === 'Identifier') ref(node.left, scope, false);
        visit(node.right, scope);
        return;
      case 'UpdateExpression':
        parents.set(node.argument, node);
        pattern(node.argument, scope, true);
        return;
      case 'MemberExpression':
        parents.set(node.object, node);
        parents.set(node.property, node);
        visit(node.object, scope);
        if (node.computed) visit(node.property, scope);
        return;
      case 'Property':
      case 'MethodDefinition':
      case 'PropertyDefinition':
      case 'AccessorProperty':
        parents.set(node.key, node);
        if (node.computed) visit(node.key, scope);
        for (const d of node.decorators ?? []) {
          parents.set(d, node);
          visit(d, scope);
        }
        if (node.value) {
          parents.set(node.value, node);
          visit(node.value, scope);
        }
        return;
      case 'LabeledStatement':
        parents.set(node.body, node);
        visit(node.body, scope);
        break;
      // No references inside.
      case 'BreakStatement':
      case 'ContinueStatement':
      case 'MetaProperty':
      case 'ImportDeclaration':
      case 'ExportAllDeclaration':
        return;
      case 'ExportNamedDeclaration':
        if (node.declaration) {
          parents.set(node.declaration, node);
          visit(node.declaration, scope);
        } else if (!node.source) {
          for (const s of node.specifiers) {
            parents.set(s, node);
            if (s.local.type === 'Identifier') ref(s.local, scope, false);
          }
        }
        return;
      case 'WithStatement':
        hasWith = true;
        generic(node, scope);
        return;
      case 'CallExpression':
        if (node.callee.type === 'Identifier' && node.callee.name === 'eval') hasDirectEval = true;
        generic(node, scope);
        return;
      default:
        generic(node, scope);
    }
  };
  // Default values and computed keys inside a declaration's pattern.
  const patternDefaults = (p, scope) => {
    walk(p, (n, parent, key) => {
      if (parent) parents.set(n, parent);
      if (n.type === 'AssignmentPattern') {
        parents.set(n.left, n);
        parents.set(n.right, n);
        patternDefaults(n.left, scope);
        visit(n.right, scope);
        return false;
      }
      if (parent?.type === 'Property' && key === 'key') {
        if (parent.computed) visit(n, scope);
        return false;
      }
    });
  };

  declareBlock(program.body, top);
  for (const st of program.body) {
    parents.set(st, program);
    visit(st, top);
  }

  const free = new Map();
  for (const r of pending) {
    let s = r.scope;
    let b;
    while (s && !(b = s.names.get(r.node.name))) s = s.parent;
    if (b) {
      b.refs.push(r);
      r.binding = b;
    } else {
      if (!free.has(r.node.name)) free.set(r.node.name, []);
      free.get(r.node.name).push(r);
    }
  }
  return { parents, top, free, hasDirectEval, hasWith };
}

// True when evaluating the module runs this node: no enclosing function, or
// only functions that are invoked right where they are written.
export function runsAtLoad(node, parents) {
  for (let n = node, p; (p = parents.get(n)); n = p) {
    if (!isFunction(p)) {
      // Instance fields run per construction, not at load.
      if (p.type === 'PropertyDefinition' && !p.static && p.value === n) return false;
      continue;
    }
    const call = parents.get(p);
    const invoked =
      call &&
      ((call.type === 'CallExpression' && call.callee === p) ||
        (call.type === 'MemberExpression' && call.object === p && ['call', 'apply'].includes(call.property.name)));
    if (!invoked) return false;
  }
  return true;
}

// The value of a string that is spelled out, in one piece or several.
export function stringValue(n) {
  if (n?.type === 'Literal') return typeof n.value === 'string' ? n.value : undefined;
  if (n?.type === 'TemplateLiteral') return n.expressions.length === 0 ? n.quasis[0].value.cooked : undefined;
  if (n?.type === 'BinaryExpression' && n.operator === '+') {
    const left = stringValue(n.left);
    const right = left === undefined ? undefined : stringValue(n.right);
    return right === undefined ? undefined : left + right;
  }
}

export class Edits {
  constructor(code) {
    this.code = code;
    this.list = [];
  }
  replace(start, end, text) {
    this.list.push([start, end, text, this.list.length]);
  }
  insert(at, text) {
    this.replace(at, at, text);
  }
  apply() {
    const list = this.list.sort((a, b) => a[0] - b[0] || a[1] - b[1] || a[3] - b[3]);
    let out = '';
    let at = 0;
    for (const [start, end, text] of list) {
      if (start < at) throw new Error('overlapping edits');
      out += this.code.slice(at, start) + text;
      at = end;
    }
    return out + this.code.slice(at);
  }
}

/* oxlint-disable no-control-regex */
const NON_ASCII = /[^\x00-\x7f]/;
export const isAscii = (s) => !NON_ASCII.test(s);
const unit = (c) => '\\u' + c.toString(16).padStart(4, '0');

// Rewrites `code` so that it is pure ASCII and means the same: strings,
// templates, regular expressions and identifiers get escapes; comments are
// escaped as text; exotic white space becomes a plain space or newline.
// Returns null when that is impossible (raw text of a tagged template) or the
// file does not parse.
export function toAscii(code, sourceTypes = ['module', 'commonjs']) {
  if (isAscii(code)) return code;
  let ast, sourceType;
  for (sourceType of sourceTypes) if ((ast = parse(code, sourceType))) break;
  if (!ast) return null;
  const spans = ast.comments.map((c) => [c.start, c.end, 'comment']);
  if (ast.program.hashbang) spans.push([ast.program.hashbang.start, ast.program.hashbang.end, 'comment']);
  walk(ast.program, (n, parent) => {
    if (n.type === 'Literal') {
      if (n.regex) spans.push([n.start, n.end, 'text']);
      else if (typeof n.value === 'string') spans.push([n.start, n.end, 'text']);
    } else if (n.type === 'TemplateElement') {
      spans.push([n.start, n.end, parent.tagged ? 'raw' : 'text']);
    } else if (n.type === 'TaggedTemplateExpression') {
      n.quasi.tagged = true;
    } else if (n.type === 'Identifier' || n.type === 'PrivateIdentifier') {
      spans.push([n.start, n.end, 'name']);
    }
  });
  spans.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  let out = '';
  let done = 0;
  let k = 0;
  const re = /[^\x00-\x7f]+/g;
  for (let m; (m = re.exec(code)); ) {
    for (let i = m.index; i < re.lastIndex; i++) {
      while (k < spans.length && spans[k][1] <= i) k++;
      const kind = k < spans.length && spans[k][0] <= i ? spans[k][2] : 'space';
      const c = code.charCodeAt(i);
      const lineEnd = c === 0x2028 || c === 0x2029;
      let text;
      let from = i;
      if (kind === 'raw') return null;
      if (kind === 'space') {
        if (!/\s/.test(code[i])) return null;
        text = lineEnd ? '\n' : ' ';
      } else if (kind === 'comment') {
        text = lineEnd ? '\n' : unit(c);
      } else if (kind === 'name') {
        const cp = code.codePointAt(i);
        text = cp > 0xffff ? `\\u{${cp.toString(16)}}` : unit(c);
        if (cp > 0xffff) {
          out += code.slice(done, i) + text;
          done = i + 2;
          i++;
          continue;
        }
      } else {
        let slashes = 0;
        while (code[i - 1 - slashes] === '\\') slashes++;
        if (slashes % 2) {
          if (lineEnd) return null; // an escaped line terminator is a line continuation
          from = i - 1; // "\é" is "é"
        }
        text = unit(c);
      }
      out += code.slice(done, from) + text;
      done = i + 1;
    }
  }
  out += code.slice(done);
  return sameProgram(ast.program, parse(out, sourceType)?.program) ? out : null;
}

// Structural equality of two programs, comparing evaluated literal values and
// ignoring positions and the raw spelling.
function sameProgram(a, b) {
  if (!b) return false;
  const text = (s) =>
    s
      .replace(/\\u\{([0-9a-f]+)\}|\\u([0-9a-f]{4})/gi, (_, x, y) => String.fromCodePoint(parseInt(x ?? y, 16)))
      .replace(/\\([^\x00-\x7f])/g, '$1');
  const same = (x, y) => {
    if (x === y) return true;
    if (Array.isArray(x)) return Array.isArray(y) && x.length === y.length && x.every((e, i) => same(e, y[i]));
    if (typeof x === 'bigint' || x === null || y === null || typeof x !== 'object' || typeof y !== 'object') {
      return Object.is(x, y);
    }
    if (x instanceof RegExp || y instanceof RegExp) return true; // compared through `regex`
    if (x.type === 'Literal' && x.regex) {
      return !!y.regex && x.regex.flags === y.regex.flags && text(x.regex.pattern) === text(y.regex.pattern);
    }
    if (x.type === 'TemplateElement') return y.type === 'TemplateElement' && x.value.cooked === y.value.cooked;
    if (x.type === 'Hashbang') return y.type === 'Hashbang';
    for (const key of Object.keys(x)) {
      if (key === 'start' || key === 'end' || key === 'raw' || key === 'tagged' || key === 'directive') continue;
      if (!same(x[key], y[key])) return false;
    }
    return true;
  };
  return same(a, b);
}

// Non-ASCII characters inside CSS strings and comments. Anything else (custom
// property values keep their source text, for example) leaves the file alone.
export function cssToAscii(code) {
  if (isAscii(code)) return code;
  let ok = true;
  const out = code.replace(/\/\*[^]*?\*\/|"(?:[^"\\\n]|\\[^])*"|'(?:[^'\\\n]|\\[^])*'|[^\x00-\x7f]/g, (t, at) => {
    if (t[0] === '/') return t.replace(/[^\x00-\x7f]/g, '?');
    if (t[0] !== '"' && t[0] !== "'") {
      ok = false;
      return t;
    }
    if (/^\s*@charset/i.test(code.slice(Math.max(0, at - 10), at))) return t;
    return t.replace(
      /(\\?)([^\x00-\x7f])(\s?)/gu,
      (_, slash, ch, ws) =>
        // Six digits end the escape; one following space would still be eaten.
        '\\' + ch.codePointAt(0).toString(16).padStart(6, '0') + (ws && ws + ws)
    );
  });
  return ok ? out : null;
}
