// Performance scenarios for the massCode test image (WV3_PERF=1).
// Runs after the probe reached a usable editor. Shows the window (inactive)
// so painting and compositing are real, then measures:
//   typing   - real input events from the browser process into CodeMirror,
//              latency from keydown timestamp to the frame after handling
//   scroll   - 240 frames scrolling a 6,000-line document, frame intervals
//   api      - main-process throughput through massCode's local API + SQLite
//   gc       - main-process GC entries (perf_hooks), renderer long tasks
//   cpu      - cumulative CPU seconds per process over the scenarios
const { app } = require('electron');
const { PerformanceObserver } = require('node:perf_hooks');
const { setTimeout: wait } = require('node:timers/promises');

const pct = (arr, p) => {
  if (!arr.length) return null;
  const s = [...arr].sort((a, b) => a - b);
  return s[Math.min(s.length - 1, Math.floor((p / 100) * s.length))];
};
const stats = (arr) => ({
  n: arr.length,
  mean: arr.length ? arr.reduce((a, b) => a + b, 0) / arr.length : null,
  p50: pct(arr, 50), p95: pct(arr, 95), p99: pct(arr, 99), max: arr.length ? Math.max(...arr) : null
});

function cpu () {
  const out = {};
  for (const m of app.getAppMetrics()) {
    const key = m.serviceName || m.type;
    out[key] = (out[key] || 0) + (m.cpu.cumulativeCPUUsage ?? 0);
  }
  return out;
}

async function run (wc, win, request) {
  const js = (code) => wc.executeJavaScript(code);
  const editor = "document.querySelector('[data-editor-mount] .CodeMirror').CodeMirror";

  const gc = [];
  const obs = new PerformanceObserver((list) => {
    for (const e of list.getEntries()) gc.push(e.duration);
  });
  obs.observe({ entryTypes: ['gc'] });
  await js(`window.__wv3LongTasks = []; new PerformanceObserver((l) => {
    for (const e of l.getEntries()) window.__wv3LongTasks.push(e.duration);
  }).observe({ entryTypes: ['longtask'] }); 0`);

  // Cold first touches, before anything else wakes the processes up (after
  // WV3_PERF_DELAY these may have been trimmed): working set, one API call
  // (main process), one renderer round trip.
  const cold = {};
  cold.workingSetKiB = app.getAppMetrics().reduce((s, m) => s + m.memory.workingSetSize, 0);
  let c0 = performance.now();
  await request('?search=WV3Cold');
  cold.firstApiMs = performance.now() - c0;
  c0 = performance.now();
  await js('1');
  cold.firstJsMs = performance.now() - c0;

  win.setSize(1280, 860);
  win.showInactive();
  await wait(500);
  const cpu0 = cpu();
  const result = { cold };

  // Typing: 300 characters at 30 ms intervals through the real input path.
  await js(`(() => {
    const cm = ${editor};
    cm.focus();
    cm.setCursor(cm.lineCount(), 0);
    window.__wv3Lat = [];
    const onKey = (e) => {
      const t0 = e.timeStamp;
      requestAnimationFrame(() => setTimeout(() => window.__wv3Lat.push(performance.now() - t0), 0));
    };
    window.__wv3OnKey = onKey;
    document.addEventListener('keydown', onKey, true);
  })()`);
  wc.focus();
  const text = 'const value = items.map((item) => item.id * 2);\n';
  const t0 = performance.now();
  for (let i = 0; i < 300; i++) {
    const ch = text[i % text.length];
    if (ch === '\n') {
      wc.sendInputEvent({ type: 'keyDown', keyCode: 'Return' });
      wc.sendInputEvent({ type: 'char', keyCode: '\r' });
      wc.sendInputEvent({ type: 'keyUp', keyCode: 'Return' });
    } else {
      wc.sendInputEvent({ type: 'keyDown', keyCode: ch });
      wc.sendInputEvent({ type: 'char', keyCode: ch });
      wc.sendInputEvent({ type: 'keyUp', keyCode: ch });
    }
    await wait(30);
  }
  await wait(500);
  const typed = await js(`(() => {
    document.removeEventListener('keydown', window.__wv3OnKey, true);
    return { lat: window.__wv3Lat, length: ${editor}.getValue().length };
  })()`);
  result.typing = { ...stats(typed.lat), wallMs: performance.now() - t0, docLength: typed.length,
    first: typed.lat[0], firstMax5: Math.max(...typed.lat.slice(0, 5)) };

  // Scroll: 6,000-line document, 240 frames, 45 px per frame.
  result.scroll = await js(`new Promise((resolve) => {
    const cm = ${editor};
    const lines = [];
    for (let i = 0; i < 6000; i++) lines.push('// line ' + i + ' ' + 'lorem ipsum dolor sit amet '.repeat(3) + 'const x' + i + ' = ' + i + ';');
    cm.setValue(lines.join('\\n'));
    cm.scrollTo(0, 0);
    const frames = [];
    let last = 0, y = 0, n = 0;
    const step = (ts) => {
      if (last) frames.push(ts - last);
      last = ts;
      y += 45;
      cm.scrollTo(null, y);
      if (++n < 240) requestAnimationFrame(step);
      else {
        const s = [...frames].sort((a, b) => a - b);
        const q = (p) => s[Math.min(s.length - 1, Math.floor(p / 100 * s.length))];
        resolve({ n: frames.length, mean: frames.reduce((a, b) => a + b, 0) / frames.length,
          p50: q(50), p95: q(95), p99: q(99), max: s[s.length - 1],
          firstMax10: Math.max(...frames.slice(0, 10)),
          // Relative jank (display here is 320 Hz) plus fixed 120/60 Hz budgets.
          jank: frames.filter((f) => f > 1.5 * q(50)).length,
          over8: frames.filter((f) => f > 8.34).length, over16: frames.filter((f) => f > 16.7).length });
      }
    };
    requestAnimationFrame(step);
  })`);

  // Main-process API throughput: create 150 snippets, then 100 searches.
  const a0 = performance.now();
  for (let i = 0; i < 150; i++) {
    const { id } = await request('', { name: 'WV3Perf' + i });
    await request(id + '/contents', { label: 'main', language: 'javascript', value: 'const n = ' + i });
  }
  const create = performance.now() - a0;
  const s0 = performance.now();
  for (let i = 0; i < 100; i++) await request('?search=WV3Perf' + (i % 150));
  result.api = { createMs: create, searchMs: performance.now() - s0 };

  await wait(1000);
  const cpu1 = cpu();
  result.cpuSeconds = Object.fromEntries(Object.keys(cpu1).map((k) => [k, cpu1[k] - (cpu0[k] || 0)]));
  obs.disconnect();
  result.mainGc = { ...stats(gc), totalMs: gc.reduce((a, b) => a + b, 0) };
  const lt = await js('window.__wv3LongTasks');
  result.rendererLongTasks = { n: lt.length, totalMs: lt.reduce((a, b) => a + b, 0), max: lt.length ? Math.max(...lt) : 0 };
  result.privateKiB = app.getAppMetrics().reduce((s, m) => s + m.memory.privateBytes, 0);
  win.hide();
  return result;
}

module.exports = { run };
