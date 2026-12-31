# demo-video agent 启动器（供 run-agent.ps1 / 计划任务 / 开机自启调用）
#
# 由 WMI（Win32_Process.Create）或「启动」文件夹调用，使 agent 进程独立于
# 当前终端会话存活。日志追加到仓库根目录 logs/demo-video-agent.log。
#
# 编码：必须存为 UTF-8 with BOM（PowerShell 5.1 对无 BOM 的 .ps1 按 ANSI 解码，
#      汉字多字节序列会吃掉后续引号，导致解析失败）。

$ErrorActionPreference = 'Stop'

$repoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$python   = Join-Path $repoRoot '.venv-test\Scripts\python.exe'
$logDir   = Join-Path $repoRoot 'logs'
$logFile  = Join-Path $logDir 'demo-video-agent.log'

if (-not (Test-Path $python)) {
  throw "missing venv: $python"
}

New-Item -ItemType Directory -Force -Path $logDir | Out-Null

# uvicorn 是 agent 硬依赖，.venv-test 默认不带
& $python -c "import uvicorn" 2>$null
if ($LASTEXITCODE -ne 0) {
  & $python -m pip install uvicorn --index-url https://pypi.tuna.tsinghua.edu.cn/simple/ | Out-Null
}

Set-Location $PSScriptRoot

# uvicorn 的运行日志走 stderr：必须把 ErrorActionPreference 降为 Continue，
# 否则 PowerShell 会把原生 stderr 当成终止错误，脚本立刻退出、agent 一起死掉。
$ErrorActionPreference = 'Continue'

& $python -m uvicorn --app-dir $PSScriptRoot agent:app --host 0.0.0.0 --port 8099 *>> $logFile
