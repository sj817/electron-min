# Run in a fresh dist/webview3 workspace after preparing the two runtimes.
param([string]$Python = 'python')
$ErrorActionPreference = 'Stop'
$root = [IO.Path]::GetFullPath("$PSScriptRoot/../../../dist/webview3")
$src = "$root/masscode-src"
$stage = "$root/mc-stage"
$headers = "$root/mc-headers"
$version = '47.0.0-nightly.20261211'
$url = "https://artifacts.electronjs.org/headers/dist/v$version"
$gyp = Join-Path (Split-Path (Get-Command npm.cmd).Source) 'node_modules/npm/node_modules/node-gyp/bin/node-gyp.js'
foreach ($file in @("$root/native/runtime/electron.exe", "$root/v47/runtime/electron.exe", $gyp)) {
  if (!(Test-Path -LiteralPath $file)) { throw "Required file missing: $file" }
}
if (Test-Path -LiteralPath $stage) { throw "Use a fresh staging directory. Existing files retained in $stage" }
if (!(Test-Path -LiteralPath $src)) {
  git clone --branch v4.7.1 --depth 1 https://github.com/massCodeIO/massCode.git $src
  if ($LASTEXITCODE) { throw 'massCode clone failed' }
}
if ((git -C $src rev-parse HEAD) -ne '034f6c267b153d75305851293b09562bc512aa6b') { throw 'Unexpected source revision' }
Push-Location $src
try {
  pnpm install --ignore-scripts --frozen-lockfile
  if ($LASTEXITCODE) { throw 'Source install failed' }
  & ./node_modules/.bin/vite.cmd build
  if ($LASTEXITCODE) { throw 'Renderer build failed' }
  pnpm run build:main
  if ($LASTEXITCODE) { throw 'Main build failed' }
} finally { Pop-Location }

$null = New-Item -ItemType Directory -Path $stage
Copy-Item -LiteralPath "$src/package.json","$src/pnpm-lock.yaml" -Destination $stage
Push-Location $stage
try {
  node -e "const fs=require('fs'),p=require('./package.json');p.dependencies['better-sqlite3']='13.2.0';fs.writeFileSync('package.json',JSON.stringify(p,null,2))"
  if ($LASTEXITCODE) { throw 'Staging failed' }
  pnpm install --prod --ignore-scripts --config.node-linker=hoisted --no-frozen-lockfile
  if ($LASTEXITCODE) { throw 'Production dependencies failed' }
} finally { Pop-Location }

function Get-WebView3HeaderAsset([string]$Asset, [string]$Destination, [string]$Hash) {
  curl.exe -q -fsSL --proto '=https' --proto-redir '=https' --retry 2 "$url/$Asset" -o $Destination
  if ($LASTEXITCODE -or (Get-FileHash -LiteralPath $Destination).Hash -ne $Hash) { throw "Invalid $Asset" }
}
$null = New-Item -ItemType Directory -Path "$headers/Release" -Force
Get-WebView3HeaderAsset "node-v$version-headers.tar.gz" "$headers/headers.tar.gz" '1bc9734dda850da92a69b017435818a62719588da3a5f3e022dbfcd14dbfa70c'
Get-WebView3HeaderAsset 'win-x64/node.lib' "$headers/Release/node.lib" '0b7a18985ca30e81b020ceee4da791bca352c18cdbb1f1bbffa155ac299b94e3'
tar.exe -xf "$headers/headers.tar.gz" -C $headers --strip-components=1
if ($LASTEXITCODE) { throw 'Extraction failed' }
Push-Location "$stage/node_modules/better-sqlite3"
try {
  node $gyp rebuild --release "--nodedir=$headers" "--target=$version" "--python=$Python" --arch=x64 --jobs=2 --msvs_version=2026 -- -Dforce_build=1
  if ($LASTEXITCODE -or !(Test-Path build/Release/better_sqlite3.node)) { throw 'SQLite build failed' }
} finally { Pop-Location }
Push-Location "$PSScriptRoot/../../.."
try {
  node "$PSScriptRoot/pack.mjs"
  if ($LASTEXITCODE) { throw 'Packaging failed' }
} finally { Pop-Location }
