$ErrorActionPreference = 'Stop'
$videoProject = Split-Path -Parent $PSScriptRoot
$videoBin = (Join-Path $videoProject 'bin').TrimEnd('\')
$videoPrevious = [Environment]::GetEnvironmentVariable('Path', 'User')
$videoParts = @($videoPrevious -split ';' | Where-Object { $_ -and $_.TrimEnd('\') -ine $videoBin })
$videoSetup = Join-Path $videoProject '.setup'
New-Item -ItemType Directory -Path $videoSetup -Force | Out-Null
@{path=$videoPrevious; date=(Get-Date).ToString('o')} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $videoSetup ('path-before-removal-' + (Get-Date -Format yyyyMMdd-HHmmss) + '.json')) -Encoding utf8
[Environment]::SetEnvironmentVariable('Path', ($videoParts -join ';'), 'User')
Write-Host 'Removed only video_tools/bin from user PATH. Program and exports preserved.'
