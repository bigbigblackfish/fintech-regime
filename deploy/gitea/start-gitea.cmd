@echo off
REM Start the Gitea code server. Double-click to run.
REM Paths are relative to this file, so it works from C:\ShTech\gitea and
REM from the repository copy (deploy\gitea) alike.
setlocal
set ROOT=%~dp0
if "%ROOT:~-1%"=="\" set ROOT=%ROOT:~0,-1%
set GITEA_WORK_DIR=%ROOT%\data

if not exist "%ROOT%\data\logs\.keep" mkdir "%ROOT%\data\logs"
if not exist "%ROOT%\gitea.exe" (
  echo.
  echo   没有找到 %ROOT%\gitea.exe
  echo   这个脚本要放在 Gitea 的安装目录里运行，不是仓库里的副本。
  echo.
  pause
  exit /b 1
)

REM Read the address from app.ini instead of hard-coding it. DHCP drift
REM changes the address of this machine, and a stale URL here points the
REM teacher at a different computer. app.ini is the single source of truth;
REM sync-gitea-address.ps1 keeps it up to date.
set "ADDR="
for /f "usebackq tokens=*" %%A in (`findstr /i /r /c:"^ *DOMAIN *=" "%ROOT%\custom\conf\app.ini" 2^>nul`) do (
    for /f "tokens=1,* delims==" %%B in ("%%A") do set "ADDR=%%C"
)
for /f "tokens=*" %%A in ("%ADDR%") do set "ADDR=%%A"
if not defined ADDR set "ADDR=192.168.0.104"

start "Gitea Code Server" /min "%ROOT%\gitea.exe" --config "%ROOT%\custom\conf\app.ini" web

REM 等待端口就绪
set /a tries=0
:wait
timeout /t 2 /nobreak >nul
set /a tries+=1
netstat -ano | findstr "LISTENING" | findstr ":3000 " >nul
if not errorlevel 1 goto ready
if %tries% lss 30 goto slow
goto wait

:ready
echo.
echo   Gitea 已启动: http://%ADDR%:3000
echo   浏览器打开上面这个地址即可。
echo.
pause
exit /b 0

:slow
echo.
echo   启动较慢，请稍等片刻后手动访问 http://%ADDR%:3000
echo.
pause
exit /b 1
