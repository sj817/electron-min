// Checks the native asar index against the archive header parsed here in JS.
//
//   electron.exe <this dir> --  (env WV3_ASAR=<archive>, WV3_OUT=<result.json>)
//
// Walks the archive through the patched fs (readdir with types, stat,
// readFile) and compares every entry with the header read via original-fs:
// names, types, sizes, unpacked flags and the SHA-256 of every packed file.
const { app } = require('electron');
const crypto = require('node:crypto');
const ofs = require('original-fs');
const fs = require('node:fs');
const path = require('node:path');

function header(archive) {
  const fd = ofs.openSync(archive, 'r');
  const size = Buffer.alloc(16);
  ofs.readSync(fd, size, 0, 16, 0);
  const len = size.readUInt32LE(12);
  const json = Buffer.alloc(len);
  ofs.readSync(fd, json, 0, len, 16);
  ofs.closeSync(fd);
  return JSON.parse(json.toString('utf8'));
}

function run() {
  const archive = process.env.WV3_ASAR;
  const root = header(archive);
  const problems = [];
  const counts = { dirs: 0, files: 0, links: 0, hashed: 0, unpacked: 0 };
  const walk = (node, rel) => {
    const dir = path.join(archive, rel);
    const expected = Object.keys(node.files).sort();
    const got = fs.readdirSync(dir).sort();
    if (JSON.stringify(expected) !== JSON.stringify(got)) problems.push(['readdir', rel, expected.length, got.length]);
    const typed = new Map(fs.readdirSync(dir, { withFileTypes: true }).map((d) => [d.name, d]));
    for (const name of expected) {
      const child = node.files[name];
      const p = path.join(dir, name);
      const r = path.join(rel, name);
      const d = typed.get(name);
      if ('link' in child) {
        counts.links++;
        if (!d?.isSymbolicLink()) problems.push(['type-link', r]);
        continue;
      }
      if ('files' in child) {
        counts.dirs++;
        if (!d?.isDirectory() || !fs.statSync(p).isDirectory()) problems.push(['type-dir', r]);
        walk(child, r);
        continue;
      }
      counts.files++;
      if (!d?.isFile()) problems.push(['type-file', r]);
      const st = fs.statSync(p);
      if (st.size !== child.size) problems.push(['size', r, child.size, st.size]);
      if (child.unpacked) {
        counts.unpacked++;
        continue;
      }
      const buf = fs.readFileSync(p);
      const text = fs.readFileSync(p, 'utf8');
      if (text !== buf.toString('utf8')) problems.push(['utf8', r]);
      counts.text = (counts.text || 0) + 1;
      if (child.integrity) {
        const hash = crypto.createHash('sha256').update(buf).digest('hex');
        counts.hashed++;
        if (hash !== child.integrity.hash) problems.push(['hash', r]);
      }
    }
  };
  walk(root, '');
  for (const bad of ['does-not-exist', 'node_modules/does-not-exist/x.js']) {
    if (fs.existsSync(path.join(archive, bad))) problems.push(['exists', bad]);
  }
  return { counts, problems: problems.slice(0, 50), problemCount: problems.length };
}

app.whenReady().then(() => {
  let result;
  try { result = run(); } catch (e) { result = { error: e.stack }; }
  fs.writeFileSync(process.env.WV3_OUT, JSON.stringify(result, null, 2));
  app.exit(0);
});
