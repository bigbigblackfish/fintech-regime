@echo off
REM Open Windows Firewall for the Gitea code server (double-click).
REM The PowerShell script re-launches itself elevated through UAC.
REM Only needed as insurance: as of 2026-11-22 the Windows Firewall on this
REM machine is switched OFF entirely (360 takes over), so Gitea is reachable
REM from the LAN without any rule. If Windows ever re-enables the firewall,
REM run this once.
setlocal
set ROOT=%~dp0
if "%ROOT:~-1%"=="\" set ROOT=%ROOT:~0,-1%
powershell -NoProfile -ExecutionPolicy Bypass -File "%ROOT%\open-gitea-firewall.ps1"
endlocal
pause
