param()
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $python)) { throw 'Run Setup.cmd first.' }
& $python -m pip install --no-cache-dir -r (Join-Path $projectRoot 'requirements-matting.txt')
if ($LASTEXITCODE -ne 0) { throw 'Optional dependency installation failed.' }
& $python -X utf8 (Join-Path $PSScriptRoot 'setup-matting.py')
if ($LASTEXITCODE -ne 0) { throw 'Model setup failed.' }
