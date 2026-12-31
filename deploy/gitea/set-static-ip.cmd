@echo off
REM Set a static IP for this machine and sync the address into Gitea.
REM Double-click to run. It asks for administrator rights by itself.
REM Paths are relative to this file, so it works from C:\ShTech\gitea and
REM from the repository copy (deploy\gitea) alike.
setlocal
set ROOT=%~dp0
if "%ROOT:~-1%"=="\" set ROOT=%ROOT:~0,-1%

net session >nul 2>&1
if %errorlevel% neq 0 (
  echo.
  echo   需要管理员权限，正在申请提权，请在弹出的窗口点"是"。
  echo.
  powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b 0
)

powershell -NoProfile -ExecutionPolicy Bypass -File "%ROOT%\set-static-ip.ps1" -GiteaRoot "%ROOT%"
echo.
echo   执行结束。详细报告见 set-static-ip-result.txt
echo.
pause
exit /b 0
