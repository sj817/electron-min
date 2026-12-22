// Optional benchmark instrumentation, copied only into a private test image.
const { app } = require('electron');
const { execFileSync } = require('node:child_process');
const assert = require('node:assert/strict');

const readProcesses = () => app.getAppMetrics().map(({ pid, type, serviceName, memory }) => ({
  pid, type, serviceName,
  commitKiB: memory.privateBytes, residentKiB: memory.workingSetSize, peakResidentKiB: memory.peakWorkingSetSize
}));

function readHeap() {
  const { heapTotal, heapUsed, external, arrayBuffers } = process.memoryUsage();
  return { heapTotal, heapUsed, external, arrayBuffers, heap: process.getHeapStatistics(),
    blink: process.type === 'renderer' ? process.getBlinkMemoryInfo() : undefined };
}

async function snapshot(wc) {
  const rows = readProcesses();
  const rendererPid = wc.getOSProcessId();
  const main = readHeap();
  const { contextIsolation } = wc.getLastWebPreferences();
  const src = '(' + readHeap.toString() + ')()';
  const renderer = contextIsolation
    ? await wc.executeJavaScriptInIsolatedWorld(999, [{ code: src }])
    : await wc.executeJavaScript(src);
  const page = await wc.executeJavaScript('({elements:document.getElementsByTagName("*").length, frames:window.frames.length})');
  const resident = JSON.parse(execFileSync('python', ['-c',
    'import json,psutil,sys; print(json.dumps({pid:psutil.Process(int(pid)).memory_full_info().uss//1024 for pid in sys.argv[1:]}))',
    ...rows.map(({ pid }) => String(pid))], { windowsHide: true, encoding: 'utf8', timeout: 30000 }));
  for (const row of rows) {
    row.ussKiB = resident[row.pid];
    assert.ok(Number.isFinite(row.ussKiB) && row.ussKiB >= 0);
    if (row.pid === process.pid) row.v8 = main;
    if (row.pid === rendererPid) row.v8 = renderer;
  }
  assert.ok(rows.some((r) => r.pid === rendererPid && r.v8?.heapUsed));
  return { rows, page };
}
async function detail(wc) {
  const idle = await snapshot(wc);
  idle.gpu = app.getGPUFeatureStatus();
  const mode = process.env.WV3_EXPERIMENT;
  if (mode === 'gc' || mode === 'control') {
    if (mode === 'gc') await wc.executeJavaScript('window.gc()');
    await new Promise((resolve) => setTimeout(resolve, 2000));
    idle.followup = await snapshot(wc);
  }
  return idle;
}

module.exports = { readProcesses, detail };
