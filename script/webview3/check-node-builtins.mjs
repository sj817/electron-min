// Compare Windows js2c output before and after WebView3's source packing.
// Run with node check-node-builtins.mjs baseline.cc node_javascript.cc
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { performance } from 'node:perf_hooks';
import { brotliDecompressSync, deflateRawSync } from 'node:zlib';

function read(file) {
  const text = fs.readFileSync(file, 'utf8');
  const entries = new Map();
  for (const match of text.matchAll(/static const uint(8|16)_t (\w+)_(raw|br)\[\] = \{([^}]+)\};/g)) {
    const [, bits, name, format, array] = match;
    const values = JSON.parse('[' + array.trim().replace(/,$/, '') + ']');
    const bytes = Buffer.from((bits === '8' ? Uint8Array : Uint16Array).from(values).buffer);
    assert(!entries.has(name), name);
    entries.set(name, { bytes, packed: format === 'br' });
  }
  const resources = [...text.matchAll(/static (?:PackedBuiltin<)?StaticExternal(One|Two)ByteResource>? (\w+)_resource\(.+?, (\d+)(?:, nullptr)?\);/g)];
  assert.equal(entries.size, resources.length);
  assert(entries.size > 0);
  for (const [, width, name, size] of resources) {
    const entry = entries.get(name);
    entry.width = width;
    entry.size = Number(size);
  }
  const registrations = text.split(/\r?\n/).filter((line) =>
    line.includes('BuiltinSource{') || line.includes('registry->Register('));
  for (const line of registrations) {
    const match = line.match(/BuiltinSource\{ "([^"]+)", UnionBytes\(&(\w+)_resource/);
    if (match) entries.get(match[2]).id = match[1];
  }
  return { entries, registrations };
}

const original = read(process.argv[2]);
const candidate = read(process.argv[3]);
const trim = process.argv.includes('--trim-tools');
const removed = new Map();
if (trim) {
  const excluded = /^(?:bench(?:\/|$)|test(?:\/|$)|internal\/(?:deps\/(?:amaro|v8\/tools)\/|(?:bench_runner|test_runner|test|debugger|inspector)\/|inspector_(?:async_hook|network_tracking)$|main\/(?:bench_runner|test_runner|inspect|prof_process)$|v8_prof_polyfill$))/;
  for (const [name, entry] of original.entries) {
    if (excluded.test(entry.id)) removed.set(name, entry);
  }
  assert(removed.size > 0);
  for (const { id } of candidate.entries.values()) assert(!excluded.test(id), id);
}
assert.deepEqual(original.registrations.filter((line) => {
  const match = line.match(/&(\w+)_resource/);
  return !match || !removed.has(match[1]);
}), candidate.registrations);
assert.deepEqual([...original.entries.keys()].filter((key) => !removed.has(key)), [...candidate.entries.keys()]);
const packed = [];
let before = [...removed.values()].reduce((sum, entry) => sum + entry.bytes.length, 0);
let after = 0;
for (const [name, entry] of candidate.entries) {
  const raw = original.entries.get(name);
  before += raw.bytes.length;
  after += entry.bytes.length;
  if (trim && name === 'config') {
    const config = JSON.parse(raw.bytes.toString());
    config.variables.node_use_amaro = false;
    config.variables.node_builtin_shareable_builtins =
      config.variables.node_builtin_shareable_builtins.filter((id) => !id.startsWith('deps/amaro/'));
    assert.deepEqual(JSON.parse(entry.bytes.toString()), config);
    continue;
  }
  const baseline = raw.packed ? brotliDecompressSync(raw.bytes) : raw.bytes;
  assert.equal(entry.width, raw.width, name);
  assert.equal(entry.size, raw.size, name);
  assert.equal(baseline.length, raw.size * (raw.width === 'One' ? 1 : 2), name);
  const decoded = entry.packed ? brotliDecompressSync(entry.bytes) : entry.bytes;
  assert(decoded.equals(baseline), name);
  if (entry.packed) packed.push({ name, entry, baseline });
}
assert(packed.length > 0 && after < before);
const timing = packed.map(({ name, entry }) => {
  const samples = [];
  for (let i = 0; i < 11; ++i) {
    const start = performance.now();
    brotliDecompressSync(entry.bytes);
    samples.push(performance.now() - start);
  }
  return { name, packedBytes: entry.bytes.length, medianDecodeMs: samples.sort((a, b) => a - b)[5] };
});
// Deflate is a proxy for the payload only, not a distribution ZIP measurement.
function deflated({ entries }) {
  const data = Buffer.concat([...entries.values()].map((entry) => entry.bytes));
  return deflateRawSync(data, { level: 9 }).length;
}

const report = {
  removed: [...removed.values()].map((entry) => entry.id),
  resources: candidate.entries.size, before, after, saved: before - after,
  deflateSaved: deflated(original) - deflated(candidate),
  decodedBytes: packed.reduce((sum, { baseline }) => sum + baseline.length, 0),
  timing
};

// Optional third argument: the WebView3 build directory containing node_mksnapshot.
if (process.argv[4] && process.argv[4] !== '--trim-tools') {
  const build = path.resolve(process.argv[4]);
  const expected = {};
  for (const { name, entry, baseline } of packed) {
    assert(entry.id, name);
    const encoding = entry.width === 'One' ? 'latin1' : 'utf16le';
    expected[entry.id] = baseline.toString(encoding);
  }
  const work = fs.mkdtempSync(path.join(build, 'check-builtins-'));
  try {
    fs.writeFileSync(path.join(work, 'expected.json'), JSON.stringify(expected));
    fs.writeFileSync(path.join(work, 'verify.js'), `
      const expected = JSON.parse(require('fs').readFileSync('expected.json', 'utf8'));
      for (let i = 0; i < 2; ++i) {
        const actual = process.binding('natives');
        for (const [id, source] of Object.entries(expected)) {
          if (actual[id] !== source) throw new Error('Source mismatch ' + id);
        }
      }
      console.log('Verified packed Node sources');
    `);
    const log = execFileSync(path.join(build, 'node_mksnapshot.exe'), [
      '--no-js-source-phase-imports', '--min-semi-space-size=32', '--max-semi-space-size=32',
      '--build-snapshot', 'verify.js', 'verify.cc',
      '--electron-v8-snapshot-blob=' + path.join(build, 'snapshot_blob.bin')
    ], { cwd: work, encoding: 'utf8', windowsHide: true });
    assert.match(log, /Verified packed Node sources/);
    report.snapshotVerified = true;
    if (trim) {
      // Exercise the new Node build in a separate process. Loading ESM adds a
      // context which cannot be serialized by the single-context snapshotter.
      const probe = `
        const assert = require('assert/strict');
        const Module = require('module');
        const path = require('path');
        const fs = require('fs');
        assert.equal(process.versions.amaro, undefined);
        assert.equal(process.features.typescript, false);
        assert.equal(process.features.inspector, false);
        assert.equal(Module.isBuiltin('node:test'), false);
        assert.equal(Module.isBuiltin('node:test/reporters'), false);
        assert.equal(Module.isBuiltin('node:bench'), false);
        assert.throws(() => Module.stripTypeScriptTypes('const a: number = 42;'), { code: 'ERR_NO_TYPESCRIPT' });
        assert.throws(() => require('node:test'), { code: 'MODULE_NOT_FOUND' });
        assert.throws(() => require('node:inspector'), { code: 'ERR_INSPECTOR_NOT_AVAILABLE' });
        require('internal/modules/esm/utils').initializeESM(false);
        const load = Module.createRequire(path.resolve('loader.js'));
        assert.equal(load('./sample.cjs'), 42);
        assert.equal(load('./sample.mjs').answer, 42);
        assert.equal(fs.readFileSync('sample.cjs', 'utf8').length > 0, true);
        assert.equal(require('url').pathToFileURL(path.resolve('sample.mjs')).protocol, 'file:');
        assert.equal(require('buffer').Buffer.from('OK').toString(), 'OK');
        console.log('Verified WebView3 runtime');
        process.exit(0);
      `;
      fs.writeFileSync(path.join(work, 'sample.cjs'), 'module.exports = 6 * 7;');
      fs.writeFileSync(path.join(work, 'sample.mjs'), 'export const answer = 6 * 7;');
      fs.writeFileSync(path.join(work, 'loader.js'), probe);
      const result = execFileSync(path.join(build, 'node_mksnapshot.exe'), [
        '--no-js-source-phase-imports', '--min-semi-space-size=32', '--max-semi-space-size=32',
        '--expose-internals', '--build-snapshot', 'loader.js', 'unused.cc',
        '--electron-v8-snapshot-blob=' + path.join(build, 'snapshot_blob.bin')
      ], { cwd: work, encoding: 'utf8', windowsHide: true, stdio: 'pipe' });
      assert.match(result, /Verified WebView3 runtime/);
      report.loaderVerified = true;
    }
  } finally {
    fs.rmSync(work, { recursive: true, force: true });
  }
}
console.log(JSON.stringify(report, null, 2));
