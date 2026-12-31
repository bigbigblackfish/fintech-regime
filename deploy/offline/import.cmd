@echo off
setlocal
cd /d "%~dp0"
title 金融科技竞赛 - 离线包一键导入

rem 这个文件放在 U 盘根目录，双击即可导入。
rem 离线包目录名认两种：fintech-regime-offline（标准）和 offline（备选）。
set "BUNDLE=%~dp0fintech-regime-offline"
if not exist "%BUNDLE%\import.ps1" set "BUNDLE=%~dp0offline"
if not exist "%BUNDLE%\import.ps1" (
  echo 找不到离线包目录。请确认 U 盘里还有 fintech-regime-offline 文件夹。
  echo.
  pause
  exit /b 2
)
set "REPO=%~dp0fintech-regime-source"
if not exist "%REPO%\docker-compose.yml" set "REPO=%~dp0source"
if not exist "%REPO%\docker-compose.yml" (
  echo 找不到项目目录。请确认 U 盘里还有 fintech-regime-source 文件夹。
  echo.
  pause
  exit /b 2
)

echo.
echo 离线包: %BUNDLE%
echo 项目目录: %REPO%
echo.
echo 正在导入。这一步会载入镜像、还原数据库并启动全部服务，请等它跑完。
echo.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%BUNDLE%\import.ps1" -Repo "%REPO%"
set "RC=%ERRORLEVEL%"
echo.
if not "%RC%"=="0" (
  echo 导入失败，退出码 %RC%。请看上面的报错。
  echo 常见原因：包或项目目录所在的盘没有加入 Docker 共享盘。
) else (
  echo 导入完成。用上面打印的工作台地址打开浏览器登录。
)
echo.
pause
exit /b %RC%
