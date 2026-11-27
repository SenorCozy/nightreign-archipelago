@echo off
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0uninstall.ps1"
set nrap_result=%errorlevel%
pause
exit /b %nrap_result%
