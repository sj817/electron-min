// Minimal asar reader and writer. Unlike a plain extract + pack it keeps every
// entry's own flags (unpacked, executable, links, integrity), so untouched
// files come out exactly as they went in.
import { createHash } from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';

const BLOCK = 4 * 1024 * 1024;

// Map 'dir/file' -> { data() , unpacked, executable, link, integrity, size }
export function readAsar(file) {
  const fd = fs.openSync(file, 'r');
  const head = Buffer.alloc(16);
  fs.readSync(fd, head, 0, 16, 0);
  const headerSize = head.readUInt32LE(4);
  const json = Buffer.alloc(head.readUInt32LE(12));
  fs.readSync(fd, json, 0, json.length, 16);
  const base = 8 + headerSize;
  const entries = new Map();
  const dirs = [];
  const visit = (node, prefix) => {
    for (const [name, e] of Object.entries(node.files)) {
      const rel = prefix + name;
      if (e.files) {
        dirs.push([rel, !!e.unpacked]);
        visit(e, rel + '/');
        continue;
      }
      entries.set(rel, {
        size: e.size,
        unpacked: !!e.unpacked,
        executable: !!e.executable,
        link: e.link,
        integrity: e.integrity,
        data() {
          if (e.link !== undefined) return null;
          if (e.unpacked) return fs.readFileSync(path.join(file + '.unpacked', rel));
          const b = Buffer.alloc(e.size);
          if (e.size) fs.readSync(fd, b, 0, e.size, base + Number(e.offset));
          return b;
        }
      });
    }
  };
  visit(JSON.parse(json.toString('utf8')), '');
  return { entries, dirs, close: () => fs.closeSync(fd) };
}

function integrityOf(data) {
  const hash = (b) => createHash('sha256').update(b).digest('hex');
  const blocks = [];
  for (let i = 0; i < data.length || i === 0; i += BLOCK) blocks.push(hash(data.subarray(i, i + BLOCK)));
  return { algorithm: 'SHA256', hash: hash(data), blockSize: BLOCK, blocks };
}

// entries: iterable of [rel, { data: Buffer | null, unpacked, executable, link,
// size, integrity }]. Unpacked files are described, not written. Returns the
// header's SHA-256, which an executable with ASAR integrity checking embeds.
export function writeAsar(file, entries, dirs, withIntegrity) {
  const files = () => ({ files: Object.create(null) }); // a directory may be called "constructor"
  const root = files();
  const dirNode = (rel) => {
    let n = root;
    if (rel) for (const part of rel.split('/')) n = n.files[part] ??= files();
    return n;
  };
  for (const [rel, unpacked] of dirs) {
    const n = dirNode(rel);
    if (unpacked) n.unpacked = true;
  }
  const bodies = [];
  let offset = 0;
  for (const [rel, e] of entries) {
    const at = rel.lastIndexOf('/');
    const out = {};
    if (e.link !== undefined) {
      out.link = e.link;
    } else {
      out.size = e.data ? e.data.length : e.size;
      if (e.unpacked) out.unpacked = true;
      if (withIntegrity) out.integrity = e.data ? integrityOf(e.data) : e.integrity;
      if (!e.unpacked) {
        out.offset = String(offset);
        if (e.executable) out.executable = true;
        offset += e.data.length;
        bodies.push(e.data);
      }
    }
    dirNode(at < 0 ? '' : rel.slice(0, at)).files[rel.slice(at + 1)] = out;
  }
  const json = Buffer.from(JSON.stringify(root));
  const padded = (json.length + 3) & ~3;
  const head = Buffer.alloc(16 + padded);
  head.writeUInt32LE(4, 0);
  head.writeUInt32LE(8 + padded, 4);
  head.writeUInt32LE(4 + padded, 8);
  head.writeUInt32LE(json.length, 12);
  json.copy(head, 16);
  const fd = fs.openSync(file, 'w');
  fs.writeSync(fd, head);
  for (const b of bodies) for (let at = 0; at < b.length; ) at += fs.writeSync(fd, b, at);
  fs.closeSync(fd);
  return createHash('sha256').update(json).digest('hex');
}
