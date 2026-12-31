@echo off
REM Stop the Gitea code server. Double-click to run.
REM Paths are relative to this file, so it works from C:\ShTech\gitea and
REM from the repository copy (deploy\gitea) alike.
setlocal

tasklist /fi "imagename eq gitea.exe" | find /i "gitea.exe" >nul
if errorlevel 1 goto already

taskkill /f /im gitea.exe >nul 2>&1
timeout /t 2 /nobreak >nul

echo.
echo   Gitea 已停止。学生将无法访问代码服务器。
echo.
pause
exit /b 0

:already
echo.
echo   Gitea 本来就没有在运行。
echo.
pause
exit /b 0
