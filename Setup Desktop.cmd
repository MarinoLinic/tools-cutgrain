@echo off
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\setup-desktop.ps1" %*
exit /b %ERRORLEVEL%
