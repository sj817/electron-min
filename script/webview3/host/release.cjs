const { ViewHost } = require('./native-host.cjs');
const { start } = require('./workspaces.cjs');

if (typeof process.versions.electron !== 'string') throw new Error('WebView3 runtime required');
start((apps) => new ViewHost(apps));
