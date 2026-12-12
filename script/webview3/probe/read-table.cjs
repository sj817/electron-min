// Install one read-only, window-scoped endpoint. The application owns the
// table and grants this local document access to its values, never to Node.
module.exports = function exposeTable (contents, url, table) {
  if (!(table instanceof Uint32Array)) throw new TypeError('Expected a Uint32Array');
  const read = id => {
    if (!Number.isInteger(id) || id < 0 || id >= table.length) throw new RangeError('Invalid row');
    return table[id];
  };
  contents.ipc.handle('read-table', (event, ids) => {
    if (event.senderFrame !== contents.mainFrame || event.senderFrame.url !== url) {
      throw new Error('Unexpected document');
    }
    if (typeof ids === 'number') return read(ids);
    if (!(ids instanceof Uint32Array) || ids.length > 16384) {
      throw new RangeError('Expected up to 16384 row IDs');
    }
    // One structured clone in each direction. Preserve duplicates and order.
    return ids.map(read);
  });
};
