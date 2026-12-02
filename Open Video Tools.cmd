@echo off
setlocal
set "VT_DESKTOP=%~dp0.local\desktop\video-tools.exe"
if not exist "%VT_DESKTOP%" (
  echo Run Setup Desktop.cmd to install the Windows editor. 1>&2
  exit /b 2
)
start "" "%VT_DESKTOP%" %*
