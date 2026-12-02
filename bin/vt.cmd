@echo off
setlocal
set "VT_PROJECT=%~dp0.."
if not exist "%VT_PROJECT%\.venv\Scripts\python.exe" (
  echo Video Tools is not set up. Run "%VT_PROJECT%\Setup.cmd" first. 1>&2
  exit /b 2
)
"%VT_PROJECT%\.venv\Scripts\python.exe" -X utf8 "%VT_PROJECT%\vt.py" %*
exit /b %ERRORLEVEL%
