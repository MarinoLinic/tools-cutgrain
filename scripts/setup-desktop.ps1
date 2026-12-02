param(
    [string]$TargetDirectory,
    [string]$PythonPath,
    [switch]$Offline
)
$ErrorActionPreference = 'Stop'
if (-not (Get-Command cargo -ErrorAction SilentlyContinue)) {
    $env:Path = "$env:USERPROFILE\.cargo\bin;$env:Path"
}
if (Test-Path -LiteralPath 'C:\msys64\mingw64\bin') {
    $env:Path = "C:\msys64\mingw64\bin;$env:Path"
}
$root = Split-Path -Parent $PSScriptRoot
$desktop = Join-Path $root 'desktop'
$output = Join-Path $root '.local/desktop'
if (!$TargetDirectory) { $TargetDirectory = Join-Path $output 'build' }
$buildPath = [System.IO.Path]::GetFullPath($TargetDirectory)
if (!$PythonPath) {
    $savedPython = Join-Path $output 'python-path.txt'
    if (Test-Path -LiteralPath $savedPython) {
        $PythonPath = (Get-Content -LiteralPath $savedPython -Raw).Trim()
    } else {
        $PythonPath = Join-Path $root '.venv/Scripts/python.exe'
    }
}
if (!(Test-Path -LiteralPath $PythonPath -PathType Leaf)) {
    throw 'Set up the Python engine first with Setup.cmd. Use regular CPython on Windows.'
}
$PythonPath = (Resolve-Path -LiteralPath $PythonPath).Path
& $PythonPath -B -c "import sys, PIL; assert sys.version_info[:2] == (3, 12); assert 'windowsapps' not in sys._base_executable.lower(), 'Use regular CPython 3.12. The Store build cannot be attached to a Windows Job.'"
if ($LASTEXITCODE -ne 0) { throw 'The Windows editor needs regular CPython 3.12 with Video Tools dependencies.' }
$buildArgs = @('build', '--locked', '--release', '--jobs', '3', '--target-dir', $buildPath)
if ($Offline) { $buildArgs += '--offline' }
Push-Location -LiteralPath $desktop
try {
    & cargo @buildArgs
    if ($LASTEXITCODE -ne 0) { throw "Cargo build failed with exit code $LASTEXITCODE." }
    New-Item -ItemType Directory -Force -Path $output | Out-Null
    $releaseFolder = Join-Path $buildPath 'release'
    $binary = Join-Path $releaseFolder 'video-tools.exe'
    $binaryReader = [System.IO.BinaryReader]::new([System.IO.File]::OpenRead($binary))
    try {
        $null = $binaryReader.BaseStream.Seek(60, [System.IO.SeekOrigin]::Begin)
        $pe = $binaryReader.ReadUInt32()
        $null = $binaryReader.BaseStream.Seek($pe + 4, [System.IO.SeekOrigin]::Begin)
        $architecture = switch ($binaryReader.ReadUInt16()) {
            0x8664 { 'x64' }
            0x014c { 'x86' }
            0xaa64 { 'arm64' }
            default { throw 'Unsupported Windows binary architecture.' }
        }
    } finally {
        $binaryReader.Dispose()
    }
    $loaderRelative = "out\$architecture\WebView2Loader.dll"
    $loader = Get-ChildItem -LiteralPath (Join-Path $releaseFolder 'build') -Filter 'webview2-com-sys-*' -Directory |
        ForEach-Object { Join-Path $_.FullName $loaderRelative } |
        Where-Object { Test-Path -LiteralPath $_ } |
        Sort-Object { (Get-Item -LiteralPath $_).LastWriteTimeUtc } -Descending |
        Select-Object -First 1
    if (!$loader) { throw 'The matching WebView2 loader is missing from this build.' }
    $installedLoader = Join-Path $output 'WebView2Loader.dll'
    if (!(Test-Path -LiteralPath $installedLoader) -or
        (Get-FileHash -LiteralPath $installedLoader).Hash -ne (Get-FileHash -LiteralPath $loader).Hash) {
        Copy-Item -LiteralPath $loader -Destination $installedLoader
    }
    Copy-Item -LiteralPath $binary -Destination $output -ErrorAction Stop
    [System.IO.File]::WriteAllText((Join-Path $output 'python-path.txt'), $PythonPath)
    Write-Host "Installed $output\video-tools.exe"
} finally {
    Pop-Location
}

& (Join-Path $PSScriptRoot 'setup-rust-core.ps1') -Offline:$Offline
