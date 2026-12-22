# Package an existing Windows x64 build. The shared runtime is also usable
# with build.ps1 as runtime.zip alongside a pinned WebView3 launcher.
param(
  [string]$Build = "$PSScriptRoot/../../dist/cr161/src/out/WebView3Release",
  [string]$Out = "$PSScriptRoot/../../dist/webview3/Release-x64",
  [string]$Asar,
  [string]$Python
)
$ErrorActionPreference = 'Stop'
$Build = (Resolve-Path -LiteralPath $Build).Path
$src = (Resolve-Path -LiteralPath "$Build/../..").Path
if (!$Asar) { $Asar = "$src/electron/node_modules/@electron/asar/bin/asar.mjs" }
if (!$Python) { $Python = "$src/third_party/cpython3/host/bin/python3.exe" }
$Out = [IO.Path]::GetFullPath($Out)
$version = (Get-Content -LiteralPath "$Build/version" -Raw).Trim()
if ($version -cnotmatch '^\d+\.\d+\.\d+-webview3\.\d+$') { throw 'Expected a WebView3 build' }
if (Test-Path -LiteralPath $Out) { throw "Choose a new output directory: $Out" }
$null = New-Item -ItemType Directory -Path $Out
$runtime = Join-Path $Out 'runtime'
$image = Join-Path $Out 'win-x64'
$app = Join-Path $Out 'app'

function Write-VerifiedArchive([string]$Source, [string]$Name) {
  $archive = Join-Path $Out $Name
  # Use the checked-out Chromium tool. Deflate works with Explorer and tar.
  Push-Location -LiteralPath $Source
  try {
    & "$src/third_party/lzma_sdk/bin/win64/7za.exe" a -tzip -mm=Deflate -mx=9 -mmt=8 -bd $archive '.\*' | Out-Null
    if ($LASTEXITCODE) { throw "ZIP compression failed: $Name" }
  } finally { Pop-Location }
  $zip = [IO.Compression.ZipFile]::OpenRead($archive)
  try {
    $files = @(Get-ChildItem -LiteralPath $Source -Recurse -File)
    if (@($zip.Entries | Where-Object Name).Count -ne $files.Count) { throw "ZIP entry count: $Name" }
    foreach ($file in $files) {
      $relative = [IO.Path]::GetRelativePath($Source, $file.FullName).Replace('\', '/')
      $entry = $zip.GetEntry($relative)
      if (!$entry -or $entry.Length -ne $file.Length) { throw "Missing or truncated: $relative" }
      $stream = $entry.Open()
      try { $digest = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($stream)) }
      finally { $stream.Dispose() }
      if ($digest -ne (Get-FileHash -LiteralPath $file.FullName).Hash) { throw "Bad entry: $relative" }
    }
    return [ordered]@{
      file = $Name
      files = $files.Count
      logicalBytes = ($files | Measure-Object Length -Sum).Sum
      zipBytes = (Get-Item -LiteralPath $archive).Length
      sha256 = (Get-FileHash -LiteralPath $archive).Hash.ToLowerInvariant()
    }
  } finally { $zip.Dispose() }
}

# Only stage files from the upstream distribution. Leave the developer
# entry point in the build tree, where the standalone validation runs.
$sourceZip = [IO.Compression.ZipFile]::OpenRead("$Build/dist.zip")
try {
  $null = New-Item -ItemType Directory -Path "$runtime/resources" -Force
  foreach ($entry in $sourceZip.Entries) {
    $name = $entry.FullName.Replace('\', '/')
    if (!$entry.Name -or $name -eq 'resources/default_app.asar') { continue }
    if ($name -cnotmatch '^(?:[a-zA-Z0-9_.-]+|locales/[a-zA-Z0-9_-]+\.pak)$' -or $name -in '.', '..') {
      throw "Unexpected distribution path: $name"
    }
    $target = Join-Path $runtime $name
    $null = [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($target))
    [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $target)
  }
} finally { $sourceZip.Dispose() }
foreach ($name in 'electron.exe','version','LICENSE','LICENSES.chromium.html','resources.pak','locales/zh-CN.pak') {
  if ((Get-FileHash -LiteralPath "$runtime/$name").Hash -ne (Get-FileHash -LiteralPath "$Build/$name").Hash) {
    throw "Stale distribution: $name"
  }
}
if ((Get-Item "$runtime/LICENSES.chromium.html").Length -lt 1000000) { throw 'Missing Chromium credits' }

# Run the final binaries once to record the read-only heaps of the main process
# and of renderers, which every process then maps instead of building its own.
$dump = Join-Path $Out 'read-only-heap'
$null = New-Item -ItemType Directory -Path $dump
$env:WEBVIEW3_DUMP_READ_ONLY_HEAP = $dump
try {
  $process = Start-Process -FilePath "$Build/electron.exe" -PassThru -WindowStyle Hidden -ArgumentList @(
    "`"$PSScriptRoot/read-only-heap`"", '--no-sandbox', "`"--user-data-dir=$dump/profile`"")
  if (!$process.WaitForExit(60000)) { $process.Kill($true); throw 'Recording the read-only heap timed out' }
  if ($process.ExitCode) { throw "Recording the read-only heap failed: $($process.ExitCode)" }
} finally { Remove-Item Env:WEBVIEW3_DUMP_READ_ONLY_HEAP }
$heaps = @(Get-ChildItem -LiteralPath $dump -Filter '*.bin' | Group-Object { (Get-FileHash -LiteralPath $_.FullName).Hash })
if ($heaps.Count -ne 2) { throw "Expected two different read-only heaps, got $($heaps.Count)" }
$file = [IO.File]::Create((Join-Path $runtime 'v8_read_only_heap.bin'))
try {
  foreach ($heap in $heaps) {
    $bytes = [IO.File]::ReadAllBytes($heap.Group[0].FullName)
    $file.Write($bytes, 0, $bytes.Length)
  }
} finally { $file.Dispose() }
Remove-Item -LiteralPath $dump -Recurse -Force

$checks = & $Python "$PSScriptRoot/check-release.py" $Build $runtime
if ($LASTEXITCODE) { throw 'Release checks failed' }
$engine = Write-VerifiedArchive $runtime "electron-v$version-win32-x64.zip"

# The desktop package uses the same engine and a native-only workspace host.
Copy-Item -LiteralPath $runtime -Destination $image -Recurse
Rename-Item -LiteralPath "$image/electron.exe" -NewName 'WebView3.exe'
$null = New-Item -ItemType Directory -Path $app
foreach ($name in 'release.cjs','native-host.cjs','workspaces.cjs','desk-preload.cjs','desk.html','desk.css','desk.js') {
  Copy-Item -LiteralPath "$PSScriptRoot/host/$name" -Destination $app
}
@{ name='webview3'; productName='WebView3'; version=$version; main='release.cjs' } |
  ConvertTo-Json | Set-Content -LiteralPath "$app/package.json" -Encoding utf8NoBOM
node $Asar pack $app "$image/resources/app.asar"
if ($LASTEXITCODE) { throw 'ASAR packaging failed' }
$desktop = Write-VerifiedArchive $image "WebView3-$version-win-x64.zip"
[ordered]@{
  version = $version
  checks = ($checks | ConvertFrom-Json)
  engineSha256 = (Get-FileHash -LiteralPath "$image/WebView3.exe").Hash.ToLowerInvariant()
  runtime = $engine
  desktop = $desktop
} | ConvertTo-Json -Depth 5 | Tee-Object -FilePath "$Out/manifest.json"
