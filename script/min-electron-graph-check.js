/*
 * Validates that min-electron's final target does not accidentally regain an
 * explicitly removed product subsystem. This is intentionally a graph check,
 * not a source-name or .pak-size heuristic.
 *
 * Usage:
 *   node script/min-electron-graph-check.js --outDir=MinElectron
 */

const cp = require('node:child_process');
const minimist = require('minimist');

const { getDepotToolsEnv, getOutDir } = require('./lib/utils');

const args = minimist(process.argv.slice(2), {
  string: ['outDir', 'target'],
  default: { target: '//electron:min_electron' }
});

const outDir = getOutDir({ outDir: args.outDir });
if (!outDir) {
  throw new Error('No viable output directory. Pass --outDir=MinElectron.');
}

const result = cp.spawnSync(
  'gn',
  ['desc', `../out/${outDir}`, args.target, 'deps', '--all'],
  {
    cwd: __dirname + '/..',
    encoding: 'utf8',
    env: {
      DEPOT_TOOLS_WIN_TOOLCHAIN: '0',
      ...getDepotToolsEnv()
    }
  }
);

if (result.error) throw result.error;
if (result.status !== 0) {
  process.stderr.write(result.stderr);
  process.exit(result.status);
}

const forbiddenPrefixes = [
  '//extensions',
  '//pdf',
  '//printing',
  '//media',
  '//third_party/webrtc',
  '//third_party/webrtc_overrides',
  '//device/bluetooth',
  '//device/fido',
  '//services/device',
  '//services/video_capture',
  '//components/autofill',
  '//components/compose',
  '//components/translate',
  '//components/sync',
  '//components/password_manager',
  '//components/signin',
  '//components/segmentation_platform',
  '//components/webapps',
  '//components/webapk',
  '//components/web_package',
  '//components/optimization_guide',
  '//components/permissions',
  '//third_party/dawn'
];

const dependencies = result.stdout
  .split(/\r?\n/)
  .map((line) => line.trim())
  .filter((line) => line.startsWith('//'));

const violations = dependencies.filter((dependency) =>
  forbiddenPrefixes.some((prefix) =>
    dependency === prefix || dependency.startsWith(`${prefix}:`) ||
      dependency.startsWith(`${prefix}/`)
  )
);

if (violations.length > 0) {
  console.error('min-electron graph contains forbidden product dependencies:');
  for (const violation of violations) console.error(`  ${violation}`);
  process.exit(1);
}

console.log(
  `min-electron graph check passed: ${dependencies.length} dependency labels inspected.`
);
