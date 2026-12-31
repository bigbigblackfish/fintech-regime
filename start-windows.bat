@echo off
setlocal
cd /d "%~dp0"
title fintech-regime
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start-windows.ps1"
set "RC=%ERRORLEVEL%"
echo.
if not "%RC%"=="0" (
  echo Start failed. Exit code: %RC%
) else (
  echo Start finished. Press any key to close this window.
)
pause
exit /b %RC%
