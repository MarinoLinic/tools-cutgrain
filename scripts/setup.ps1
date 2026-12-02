param([switch]$NoPath, [switch]$Update, [string]$PythonPath)
$ErrorActionPreference = 'Stop'
$videoProject = Split-Path -Parent $PSScriptRoot
$videoPython = Join-Path $videoProject '.venv/Scripts/python.exe'
if (!(Test-Path -LiteralPath $videoPython)) {
    if ($PythonPath) { & $PythonPath -m venv (Join-Path $videoProject '.venv') }
    else { & py -3.12 -m venv (Join-Path $videoProject '.venv') }
    if ($LASTEXITCODE) { throw 'Python 3.12 venv creation failed' }
}
if ($Update) { & $videoPython -m pip install --upgrade -r (Join-Path $videoProject 'requirements.txt') }
else { & $videoPython -m pip install -r (Join-Path $videoProject 'requirements.lock.txt') }
if ($LASTEXITCODE) { throw 'Dependency installation failed' }
if ($Update) { & $videoPython -m pip freeze | Set-Content -LiteralPath (Join-Path $videoProject 'requirements.lock.txt') -Encoding utf8 }
if (!$NoPath) {
    $videoBin = Join-Path $videoProject 'bin'
    $videoPrevious = [Environment]::GetEnvironmentVariable('Path', 'User')
    $videoParts = @($videoPrevious -split ';' | Where-Object { $_ })
    if ($videoBin.TrimEnd('\') -notin @($videoParts | ForEach-Object { $_.TrimEnd('\') })) {
        $videoSetup = Join-Path $videoProject '.setup'
        New-Item -ItemType Directory -Path $videoSetup -Force | Out-Null
        @{path=$videoPrevious; date=(Get-Date).ToString('o')} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $videoSetup ('path-before-' + (Get-Date -Format yyyyMMdd-HHmmss) + '.json')) -Encoding utf8
        [Environment]::SetEnvironmentVariable('Path', (($videoParts + $videoBin) -join ';'), 'User')
        Write-Host 'Added video_tools/bin to user PATH. Restart existing terminals to use vt.'
    }
}
& $videoPython -X utf8 (Join-Path $videoProject 'vt.py') doctor
if ($LASTEXITCODE) { throw 'Runtime check failed; see diagnostics above' }
