# Build a Windows x64 launcher for a self-contained Electron application.
[CmdletBinding(DefaultParameterSetName='GitHub')]
param(
  [Parameter(Mandatory)][string]$App,
  [Parameter(Mandatory)][string]$Out,
  [Parameter(ParameterSetName='GitHub')]
  [string]$Runtime = "$PSScriptRoot/runtime.json",
  [Parameter(Mandatory,ParameterSetName='Local')][string]$ReleaseManifest,
  [string]$Asar = "$PSScriptRoot/../../node_modules/@electron/asar/bin/asar.mjs",
  [switch]$TestBuild,
  [switch]$CompactRuntime
)
$ErrorActionPreference = 'Stop'
if ($PSCmdlet.ParameterSetName -eq 'Local') {
  # An unpublished engine can only come from runtime.zip or the local cache.
  $manifest = Get-Content -LiteralPath $ReleaseManifest -Raw | ConvertFrom-Json
  $pin = @{
    version = $manifest.version
    size = $manifest.runtime.zipBytes
    sha256 = $manifest.runtime.sha256
  }
  $url = ''
} else {
  $pin = Get-Content -LiteralPath $Runtime -Raw | ConvertFrom-Json
  if ($pin.repository -cnotmatch '^[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+$') { throw 'Invalid GitHub repository' }
  $asset = "electron-v$($pin.version)-win32-x64.zip"
  $url = "https://github.com/$($pin.repository)/releases/download/v$($pin.version)/$asset"
}
if ($pin.version -cnotmatch '^\d+\.\d+\.\d+(-[a-zA-Z0-9.-]+)?$' -or
    $pin.sha256 -cnotmatch '^[0-9a-f]{64}$' -or [long]$pin.size -le 0) {
  throw 'Invalid runtime pin'
}
$App = (Resolve-Path -LiteralPath $App).Path
$Out = [IO.Path]::GetFullPath($Out)
if (($Out + '\').StartsWith(($App + '\'), [StringComparison]::OrdinalIgnoreCase)) {
  throw 'Output must be outside the app source'
}
if (!(Test-Path -LiteralPath "$App/package.json")) { throw 'Missing app/package.json' }
$null = New-Item -ItemType Directory -Force -Path $Out
$asarFile = "$Out/app.asar"
node $Asar pack $App $asarFile
if ($LASTEXITCODE) { throw 'ASAR packaging failed' }
$hash = (Get-FileHash -LiteralPath $asarFile -Algorithm SHA256).Hash.ToLowerInvariant()
$build = Join-Path $Out 'obj'
$null = New-Item -ItemType Directory -Force -Path $build
@"
constexpr wchar_t kUrl[] = L"$url";
constexpr wchar_t kRuntime[] = L"$($pin.sha256)";
constexpr wchar_t kApp[] = L"$hash";
constexpr uint64_t kZipSize = $([long]$pin.size);
constexpr uint64_t kAppSize = $((Get-Item -LiteralPath $asarFile).Length);
constexpr bool kTest = $($TestBuild.IsPresent.ToString().ToLowerInvariant());
constexpr bool kCompactRuntime = $($CompactRuntime.IsPresent.ToString().ToLowerInvariant());
"@ | Set-Content -LiteralPath "$build/pin.h" -Encoding ascii
$vswhere = Join-Path ([Environment]::GetFolderPath('ProgramFilesX86')) 'Microsoft Visual Studio/Installer/vswhere.exe'
$vs = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if (!$vs) { throw 'Install the Visual Studio x64 C++ tools' }
Push-Location $build
try {
  $setup = Join-Path $vs 'VC/Auxiliary/Build/vcvars64.bat'
  $compile = 'cl /nologo /std:c++20 /EHsc /W4 /WX /O1 /GL /MT /utf-8 /DUNICODE /D_UNICODE /I. "' + $PSScriptRoot + '\launcher.cc" /Fe:..\WebView3.exe /link /LTCG /OPT:REF /OPT:ICF /SUBSYSTEM:WINDOWS /DYNAMICBASE /NXCOMPAT bcrypt.lib shell32.lib user32.lib ole32.lib'
  & $env:ComSpec /d /c ('call "' + $setup + '" >nul && ' + $compile)
  if ($LASTEXITCODE) { throw 'Launcher compilation failed' }
} finally {
  Pop-Location
}
Compress-Archive -LiteralPath "$Out/WebView3.exe",$asarFile -DestinationPath "$Out/bundle.zip" -Force
Get-Item "$Out/bundle.zip" | Select-Object FullName,Length
