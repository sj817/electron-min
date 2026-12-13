# Verify an isolated install against every member of the pinned runtime ZIP.
param(
  [Parameter(Mandatory)][string]$Zip,
  [string]$Asar = "$PSScriptRoot/../../node_modules/@electron/asar/bin/asar.mjs",
  [string]$ReleaseManifest
)
$ErrorActionPreference = 'Stop'
if ($ReleaseManifest) {
  $source = @{ ReleaseManifest = $ReleaseManifest }
  $manifest = Get-Content -LiteralPath $ReleaseManifest -Raw | ConvertFrom-Json
  $pin = @{ version = $manifest.version; sha256 = $manifest.runtime.sha256 }
} else {
  $source = @{ Runtime = "$PSScriptRoot/nightly.json" }
  $pin = Get-Content -LiteralPath $source.Runtime -Raw | ConvertFrom-Json
}
if ((Get-FileHash -LiteralPath $Zip).Hash -ne $pin.sha256) { throw 'Unexpected runtime ZIP' }
$dir = [IO.Path]::GetFullPath("$PSScriptRoot/../../dist/webview3/compact-$([guid]::NewGuid().ToString('N'))")
$null = & "$PSScriptRoot/build.ps1" -App "$PSScriptRoot/host" -Out $dir @source -Asar $Asar -TestBuild -CompactRuntime
Copy-Item -LiteralPath $Zip -Destination "$dir/runtime.zip"
if (-not ('WebView3.FileSize' -as [type])) {
  Add-Type -TypeDefinition @'
using System.Runtime.InteropServices;
namespace WebView3 {
  public static class FileSize {
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    public static extern uint GetCompressedFileSizeW(string file, out uint high);
  }
}
'@
}
$previous = $env:WV3_TEST_CACHE
try {
  $env:WV3_TEST_CACHE = "$dir/cache"
  $runtime = "$dir/cache/$($pin.sha256)/runtime"
  $watch = [Diagnostics.Stopwatch]::StartNew()
  $install = Start-Process -FilePath "$dir/WebView3.exe" -ArgumentList '--prepare-only' -PassThru -WindowStyle Hidden -RedirectStandardError "$dir/install.err"
  if (!$install.WaitForExit(180000) -or $install.ExitCode) { throw "Install failed. See $dir/install.err" }
  $watch.Stop()
  $archive = [IO.Compression.ZipFile]::OpenRead("$dir/runtime.zip")
  $logical = 0L
  $stored = 0L
  $count = 0
  try {
    foreach ($item in $archive.Entries) {
      if (!$item.Name) { continue }
      $file = "$runtime/$($item.FullName)"
      $stream = $item.Open()
      try {
        if ((Get-FileHash -InputStream $stream).Hash -ne (Get-FileHash -LiteralPath $file).Hash) {
          throw "Incorrect runtime member $file"
        }
      } finally { $stream.Dispose() }
      [uint32]$high = 0
      $size = [WebView3.FileSize]::GetCompressedFileSizeW($file, [ref]$high)
      if ($size -eq [uint32]::MaxValue -or $high) { throw "Cannot measure $file" }
      $stored += $size
      $logical += $item.Length
      $count++
    }
  } finally { $archive.Dispose() }
  # An invalid archive makes an accidental reinstallation fail.
  Set-Content -LiteralPath "$dir/runtime.zip" -Value 'offline'
  $params = @('--wv3-smoke', ('--user-data-dir="' + $dir + '/profile"'))
  $process = Start-Process -FilePath "$dir/WebView3.exe" -ArgumentList $params -PassThru -WindowStyle Hidden -RedirectStandardError "$dir/run.err"
  if (!$process.WaitForExit(30000) -or $process.ExitCode) { throw "Launch failed. See $dir/run.err" }
  $deadline = [DateTime]::Now.AddSeconds(60)
  $result = "$dir/profile/wv3-smoke.json"
  while (!(Test-Path -LiteralPath $result) -and [DateTime]::Now -lt $deadline) { Start-Sleep -Milliseconds 200 }
  $report = Get-Content -LiteralPath $result -Raw | ConvertFrom-Json
  if (!$report.packaged -or !$report.retained -or !$report.evicted) { throw 'Smoke failed' }
  $stats = [pscustomobject]@{
    directory = $dir
    runtime = $pin.version
    checkedFiles = $count
    logicalBytes = $logical
    storedBytes = $stored
    compressed = $stored -lt $logical
    installMs = $watch.ElapsedMilliseconds
    smoke = $report
  }
  $stats | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath "$dir/result.json"
  $stats
} finally { $env:WV3_TEST_CACHE = $previous }
