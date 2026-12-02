param(
    [string]$TargetDirectory,
    [switch]$Offline
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$manifest = Join-Path $root 'rust/Cargo.toml'
$destination = Join-Path $root '.local/rust'
if (!$TargetDirectory) { $TargetDirectory = Join-Path $root '.local/rust-build' }
$TargetDirectory = [IO.Path]::GetFullPath($TargetDirectory)

if (!(Get-Command cargo -ErrorAction SilentlyContinue)) {
    $env:Path = "$env:USERPROFILE\.cargo\bin;$env:Path"
}
if (Test-Path -LiteralPath 'C:\msys64\mingw64\bin') {
    $env:Path = "C:\msys64\mingw64\bin;$env:Path"
}
$build = @('build', '--locked', '--release', '--jobs', '3', '--manifest-path', $manifest, '--target-dir', $TargetDirectory)
if ($Offline) { $build += '--offline' }
& cargo @build
if ($LASTEXITCODE -ne 0) { throw 'Video Tools Rust core build failed.' }

New-Item -ItemType Directory -Force -Path $destination | Out-Null
foreach ($file in @('vt_core.dll', 'vt.exe')) {
    $compiled = Join-Path $TargetDirectory "release/$file"
    $installed = Join-Path $destination $file
    if (!(Test-Path -LiteralPath $installed) -or
        (Get-FileHash -LiteralPath $compiled).Hash -ne (Get-FileHash -LiteralPath $installed).Hash) {
        Copy-Item -LiteralPath $compiled -Destination $installed
    }
}
$commands = & (Join-Path $destination 'vt.exe') --native-commands
if ($LASTEXITCODE -ne 0) { throw 'The installed Rust command could not start.' }
Write-Host "Installed the Video Tools Rust core. Native commands: $commands"
