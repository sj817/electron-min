# From the repository root, run the full Windows integration and timing suite.
param(
  [Parameter(Mandatory)][string]$Zip,
  [int]$Count = 9,
  [string]$Asar = "$PSScriptRoot/../../node_modules/@electron/asar/bin/asar.mjs"
)
$ErrorActionPreference = 'Stop'
$Zip = (Resolve-Path -LiteralPath $Zip).Path
$Asar = (Resolve-Path -LiteralPath $Asar).Path
$prev = $env:WV3_PWSH
Push-Location "$PSScriptRoot/../.."
try {
  $env:WV3_PWSH = (Get-Process -Id $PID).Path
  $dir = Join-Path $PWD 'dist/webview3'
  $other = Join-Path $dir 'second-app'
  $null = New-Item -ItemType Directory -Force -Path $other
  Copy-Item -Path "$PSScriptRoot/probe/*" -Destination $other
  (Get-Content -Raw "$other/package.json").Replace('webview3-probe','webview3-second') |
    Set-Content "$other/package.json" -Encoding utf8
  & "$PSScriptRoot/build.ps1" -App "$PSScriptRoot/probe" -Out "$dir/a" -Asar $Asar -TestBuild
  & "$PSScriptRoot/build.ps1" -App $other -Out "$dir/b" -Asar $Asar -TestBuild
  & "$PSScriptRoot/build.ps1" -App "$PSScriptRoot/probe" -Out "$dir/release" -Asar $Asar
  node "$PSScriptRoot/verify.mjs" $Zip $Count
  if ($LASTEXITCODE) { throw 'WebView3 verification failed' }
} finally {
  $env:WV3_PWSH = $prev
  Pop-Location
}
