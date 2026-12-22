// Main script of the staged copy started by compare.mjs: loads the packaged
// massCode next to it, then uses as much of it as can be driven without a
// user, and reports everything it saw. Nothing here knows whether the archive
// was rewritten.
'use strict';
require('./loopback.cjs');
const { app, ipcMain } = require('electron');
const fs = require('node:fs');
const path = require('node:path');
const { setTimeout: wait } = require('node:timers/promises');

const started = Date.now();
const profile = app.getPath('userData');
const port = JSON.parse(fs.readFileSync(path.join(profile, 'v2/preferences.json'))).apiPort;
const out = { steps: {}, errors: [], console: [] };
const say = (kind, text) => out.console.push(kind + ': ' + String(text).slice(0, 400));

app.on('web-contents-created', (_, wc) => {
  wc.on('console-message', (event, level, text) => {
    const l = event.level ?? ['verbose', 'info', 'warning', 'error'][level];
    if (l === 'warning' || l === 'error') say(l, event.message || text);
  });
  wc.on('preload-error', (_, file, e) => say('preload', e.message));
  wc.on('did-fail-load', (_, code, why) => say('load', code + ' ' + why));
  wc.on('render-process-gone', (_, d) => say('gone', d.reason));
  wc.session.webRequest.onErrorOccurred({ urls: ['file://*/*', 'http://127.0.0.1/*', 'http://localhost/*'] }, (e) => {
    if (e.error !== 'net::ERR_ABORTED') say('request', e.error + ' ' + e.url.split('/').pop());
  });
});
const stderr = process.stderr.write.bind(process.stderr);
process.stderr.write = (chunk, ...rest) => {
  say('stderr', chunk);
  return stderr(chunk, ...rest);
};
process.on('uncaughtException', (e) => out.errors.push('uncaught ' + e.stack));
process.on('unhandledRejection', (e) => out.errors.push('unhandled ' + (e?.stack ?? e)));

async function until(what, fn, ms = 15000) {
  for (const end = Date.now() + ms; Date.now() < end; ) {
    const v = await fn();
    if (v) return v;
    await wait(60);
  }
  throw new Error('timeout: ' + what);
}

const api = async (route, method = 'GET', body) => {
  const r = await fetch(`http://127.0.0.1:${port}${route}`, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: body && JSON.stringify(body),
    signal: AbortSignal.timeout(5000)
  });
  const text = await r.text();
  let value = text;
  try {
    value = JSON.parse(text);
  } catch {}
  return { status: r.status, type: r.headers.get('content-type'), value };
};

ipcMain.once('system:renderer-ready', async (event) => {
  const wc = event.sender;
  wc.backgroundThrottling = false;
  out.readyMs = Date.now() - started;
  out.sinceProcessMs = Math.round(performance.timeOrigin ? Date.now() - performance.timeOrigin : 0);
  const js = (code) => wc.executeJavaScript(code);
  const step = async (name, fn) => {
    try {
      out.steps[name] = await fn();
    } catch (e) {
      out.errors.push(name + ': ' + e.stack);
    }
  };
  await until('API', () =>
    api('/snippets/').then(
      () => true,
      () => false
    )
  );
  out.apiMs = Date.now() - started;
  await until('library', () =>
    js(
      `!!document.querySelector('input[placeholder*="search" i]') && !document.querySelector('.bg-bg.absolute.inset-0.z-50')`
    )
  );
  out.usableMs = Date.now() - started;
  const cm = "document.querySelector('[data-editor-mount] .CodeMirror')?.CodeMirror";
  const tokens = () =>
    js(
      `[...document.querySelectorAll('.CodeMirror-line span[class*="cm-"]')].map((e) => e.className + ':' + e.textContent)`
    );

  // Preload: translations and settings, through the bridge the page uses.
  await step('translations', () =>
    js(`(() => { const t = window.electron.i18n.t; const out = {};
    for (const lng of ['en_US', 'zh_CN', 'ja_JP', 'ru_RU', 'fa_IR', 'de_DE'])
      out[lng] = ['ui:button.cancel', 'ui:action.duplicate', 'menu:file.label', 'preferences:language.label', 'devtools:label', 'missing.key'].map((k) => String(t(k, { lng })));
    return out; })()`)
  );
  await step('settings', () =>
    js(`(() => { const s = window.electron.store; const before = s.preferences.get('editor');
    s.preferences.set('editor.fontSize', 17); s.app.set('selection.snippetId', 0);
    return { before, after: s.preferences.get('editor'), language: s.preferences.get('language'), missing: s.app.get('nothing') }; })()`)
  );
  await step('settings file', () => JSON.parse(fs.readFileSync(path.join(profile, 'v2/preferences.json'))).editor);

  // HTTP API, main process.
  await step('folders', async () => {
    const a = await api('/folders/', 'POST', { name: 'Ünïcode フォルダ' });
    const b = await api('/folders/', 'POST', { name: 'Child', parentId: a.value.id });
    return [
      a,
      b,
      await api('/folders/tree'),
      await api('/folders/' + b.value.id, 'PATCH', { name: 'Renamed' }),
      await api('/folders/')
    ];
  });
  await step('tags', async () => [await api('/tags/', 'POST', { name: 'tag' }), await api('/tags/')]);
  await step('snippets', async () => {
    const log = [];
    const made = await api('/snippets/', 'POST', { name: 'Python one' });
    log.push(
      made,
      await api(`/snippets/${made.value.id}/contents`, 'POST', {
        label: 'main',
        language: 'python',
        value: 'def f(x):\n  return "→ ' + '日本"  # done\n'
      })
    );
    const js1 = await api('/snippets/', 'POST', { name: 'JS two' });
    await api(`/snippets/${js1.value.id}/contents`, 'POST', {
      label: 'main',
      language: 'javascript',
      value: 'const size = 1'
    });
    const md = await api('/snippets/', 'POST', { name: 'Markdown three' });
    await api(`/snippets/${md.value.id}/contents`, 'POST', {
      label: 'main',
      language: 'markdown',
      value:
        // oxlint-disable-next-line no-template-curly-in-string
        '# Title é\n\nText **bold** ~~x~~ :tada:\n\n$$\\int_0^1 x^2 \\le \\alpha$$\n\n```js\nconst a = `→${1}`;\n```\n\n```mermaid\ngraph TD; A-->B; B-->C;\n```\n\n| a | b |\n|---|---|\n| 1 | 2 |\n'
    });
    log.push(
      await api('/snippets/' + made.value.id, 'PATCH', { description: 'd', isFavorites: 1 }),
      await api('/snippets/'),
      await api('/snippets/counts'),
      await api('/snippets/?search=python'),
      await api('/snippets/', 'POST', { wrong: true }),
      await api('/snippets/999999', 'PATCH', { name: 'x' }),
      await api('/nowhere')
    );
    return log;
  });
  await step('api description', async () => (await api('/swagger/json')).value);
  await step('api page', async () => {
    const r = await api('/swagger');
    return { ...r, value: String(r.value).length };
  });

  // The library in the window.
  await step('ui list and search', async () => {
    await js(
      `(() => { const i = document.querySelector('input[placeholder*="search" i]'); i.value = 'JS two'; i.dispatchEvent(new Event('input', { bubbles: true })); })()`
    );
    await until('hit', () =>
      js(
        `(() => { const el = [...document.querySelectorAll('[data-snippet-item]')].find((e) => e.textContent.includes('JS two')); if (!el) return false; el.click(); return true; })()`
      )
    );
    await until('content', async () => (await js(cm + '?.getValue()')) === 'const size = 1');
    const list = await js(
      `[...document.querySelectorAll('[data-snippet-item]')].map((e) => e.textContent.trim().replace(/\\d+.*$/, ''))`
    );
    await until('highlight', async () => (await tokens()).length > 0);
    return { list, tokens: await tokens() };
  });
  await step('ui edit', async () => {
    await js(
      `(() => { const c = ${cm}; c.focus(); c.execCommand('selectAll'); c.replaceSelection('const text = \`→ \${size}\`; // é 日本\\nfunction f (a) { return /[a-zé]+/u.test(a) }', 'end', '+input'); })()`
    );
    const saved = await until('autosave', async () => {
      const r = await api('/snippets/?search=JS%20two');
      return r.value[0]?.contents[0]?.value.includes('日本') && r.value[0].contents[0].value;
    });
    await wait(500);
    return { saved, tokens: await tokens() };
  });
  await step('ui new snippet', async () => {
    await js(
      `(() => { const i = document.querySelector('input[placeholder*="search" i]'); i.value = ''; i.dispatchEvent(new Event('input', { bubbles: true })); })()`
    );
    await wait(400);
    const count = (await api('/snippets/')).value.length;
    wc.send('main-menu:new-snippet');
    await until('new snippet', async () => (await api('/snippets/')).value.length === count + 1);
    return (await api('/snippets/')).value.map((s) => s.name);
  });
  await step('ui markdown preview', async () => {
    await js(
      `(() => { const i = document.querySelector('input[placeholder*="search" i]'); i.value = 'Markdown three'; i.dispatchEvent(new Event('input', { bubbles: true })); })()`
    );
    await until('markdown', () =>
      js(
        `(() => { const el = [...document.querySelectorAll('[data-snippet-item]')].find((e) => e.textContent.includes('Markdown three')); if (!el) return false; el.click(); return true; })()`
      )
    );
    await until('markdown text', async () => (await js(cm + '?.getValue()'))?.startsWith('# Title'));
    await wait(600);
    const source = await tokens();
    wc.send('main-menu:preview-markdown');
    await until('preview', () =>
      js(`!!document.querySelector('.markdown-content, .markdown-body, [class*="markdown"]')`)
    );
    await until('diagram', () => js(`!!document.querySelector('.mermaid svg, svg[id^="mermaid"]')`)).catch(() =>
      out.console.push('no diagram')
    );
    await wait(1200);
    const page = await js(
      `(() => { const e = document.querySelector('.markdown-content, .markdown-body, [class*="markdown"]'); return { text: e.innerText, math: document.querySelectorAll('.katex').length, svg: document.querySelectorAll('.mermaid svg, svg[id^="mermaid"]').length }; })()`
    );
    wc.send('main-menu:preview-markdown');
    return { source, page };
  });

  // Every page, so that every lazily loaded script runs.
  await step('pages', async () => {
    const pages = {};
    for (const route of [
      'preferences/storage',
      'preferences/language',
      'preferences/appearance',
      'preferences/editor',
      'preferences/api',
      ...[
        'text/case-converter',
        'text/to-unicode',
        'text/to-ascii',
        'base64-converter',
        'json-to-yaml',
        'json-to-toml',
        'json-to-xml',
        'hash',
        'hmac',
        'password',
        'uuid',
        'url-parser',
        'slugify',
        'url-encoder',
        'color-converter',
        'json-generator',
        'lorem-ipsum-generator'
      ].flatMap((r) => ['devtools/' + r]),
      'math-notebook',
      'markdown-presentation',
      ''
    ]) {
      await js(`location.hash = '#/${route}'`);
      await wait(350);
      pages[route] = await js(`document.querySelector('#app').innerText`);
    }
    return pages;
  });
  await step('text to unicode', async () => {
    await js(`location.hash = '#/devtools/text/to-unicode'`);
    await until('box', () => js(`!!document.querySelector('textarea')`));
    await js(
      `(() => { const t = document.querySelector('textarea'); t.value = 'aé日😀'; t.dispatchEvent(new Event('input', { bubbles: true })); })()`
    );
    await wait(300);
    return js(`[...document.querySelectorAll('textarea, input')].map((t) => t.value)`);
  });

  // Main-process features behind IPC, including code loaded on first use.
  const invoke = (channel, data) =>
    js(
      `window.electron.ipc.invoke(${JSON.stringify(channel)}, ${JSON.stringify(data)}).then((v) => v === undefined ? null : v, (e) => 'failed: ' + e.message)`
    );
  await step('format', async () => {
    const r = {};
    for (const [parser, text] of [
      ['babel', 'const a  = {b:1,"c" : `→`}'],
      ['css', 'a{color:red;content:"→"}'],
      ['typescript', 'let a:number=1'],
      ['html', '<p>a<b>c</b></p>'],
      ['markdown', '*  a\n*  b'],
      ['yaml', 'a:   1'],
      ['babel', 'const = ;']
    ]) {
      r[parser + ' ' + text] = await invoke('prettier:format', { text, parser });
    }
    return r;
  });
  await step('backup', async () => {
    await invoke('db:backup', true);
    const list = await invoke('db:backup-list');
    return Array.isArray(list) ? list.map((b) => String(b.name ?? b).replace(/\d/g, '0')) : list;
  });
  await step('themes', () => invoke('theme:list', null));

  out.modules = Object.keys(require.cache).filter((f) => f.includes('.asar')).length;
  process.send(out, () => app.exit(0));
});

const deadline = setTimeout(() => {
  out.errors.push('gave up');
  process.send(out, () => app.exit(1));
}, 120000);
deadline.unref();
require('../masscode.asar/build/main/index.js');
