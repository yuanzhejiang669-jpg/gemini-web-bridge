@echo off
setlocal
powershell.exe -NoProfile -File "%~dp0install.ps1" -Action install %*
set "rc=%errorlevel%"
if not "%rc%"=="0" echo Check README.md for the Python fallback command.
if "%~1"=="" pause
exit /b %rc%
