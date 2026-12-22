// Keeps servers of the app under test on the loopback interface. massCode's API
// listens on all interfaces, and the tests start it from a new directory each
// time, so Windows Firewall would ask for permission on every run.
const net = require('node:net');

const { listen } = net.Server.prototype;
const everywhere = (host) => !host || host === '0.0.0.0' || host === '::';
net.Server.prototype.listen = function (...args) {
  const [first, second] = args;
  if (first !== null && typeof first === 'object') {
    // { port, host } but not { path }, { fd } or another server's handle.
    if (first.port !== undefined && everywhere(first.host)) args[0] = { ...first, host: '127.0.0.1' };
  } else if (/^\d+$/.test(String(first))) {
    if (typeof second !== 'string') args.splice(1, second === undefined || second === null ? 1 : 0, '127.0.0.1');
    else if (everywhere(second)) args[1] = '127.0.0.1';
  }
  return listen.apply(this, args);
};
