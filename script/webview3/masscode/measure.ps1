# Called by bench.mjs on its freshly copied benchmark image.
param([Parameter(Mandatory)][string]$Image)
$ErrorActionPreference = 'Stop'
$parent = [IO.Path]::GetFullPath("$PSScriptRoot/../../../dist/webview3")
$root = (Resolve-Path -LiteralPath $Image).Path
if ([IO.Path]::GetRelativePath($parent,$root) -notmatch '^masscode-[a-zA-Z0-9_-]+\\test-[a-zA-Z0-9_-]+\\(native|stock|testing)$') {
  throw 'Expected an isolated benchmark directory'
}
Add-Type -TypeDefinition @'
using System.Runtime.InteropServices;
public static class ImageSize {
  [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
  public static extern uint GetCompressedFileSizeW(string file, out uint high);
}
'@
$files = Get-ChildItem -LiteralPath $root -File -Recurse -Force
$hashes = @{}
$bytes = 0L
$stored = 0L
foreach ($file in $files) {
  $hashes[$file.FullName] = (Get-FileHash -LiteralPath $file.FullName).Hash
  $bytes += $file.Length
}
Push-Location -LiteralPath $root
try {
  & "$env:SystemRoot/System32/compact.exe" /C /EXE:LZX /S /Q /I '*' | Out-Null
  if ($LASTEXITCODE) { throw 'Compression failed' }
} finally { Pop-Location }
foreach ($file in $files) {
  if ($hashes[$file.FullName] -ne (Get-FileHash -LiteralPath $file.FullName).Hash) { throw "Changed file $file" }
  [uint32]$high = 0
  $size = [ImageSize]::GetCompressedFileSizeW($file.FullName, [ref]$high)
  if ($size -eq [uint32]::MaxValue -or $high) { throw "Cannot measure $file" }
  $stored += $size
}
if ($stored -ge $bytes) { throw 'No space saved on this volume' }
@{ files=$files.Count; logicalBytes=$bytes; storedBytes=$stored } | ConvertTo-Json -Compress
