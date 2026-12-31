# 宿主机 demo-video agent 启停脚本（Windows）
#
# 用法：
#   .\start-windows.ps1 -Action install    # 注册计划任务（登录自动起）
#   .\start-windows.ps1 -Action start      # 立即拉起
#   .\start-windows.ps1 -Action status     # 查看状态
#   .\start-windows.ps1 -Action stop       # 停止
#   .\start-windows.ps1 -Action uninstall  # 注销计划任务
#
# 关键点：
#   1. 必须绑 0.0.0.0 —— 容器经 host.docker.internal:8099 访问，绑 127.0.0.1 容器连不上。
#   2. agent 自己读仓库根目录的 .env（LLM_CONFIG_SECRET / DV_AGENT_TOKEN），不要在这里另设环境变量。
#   3. .venv-test 默认没装 uvicorn，脚本会补装（走清华镜像）。
#   4. 用计划任务而不是 Start-Process：Start-Process 起的子进程会随宿主 shell 的
#      作业对象一起结束，终端一关进程就没了；计划任务由 Task Scheduler 托管，独立于会话。
#
# 编码：必须存为 UTF-8 with BOM。PowerShell 5.1 对无 BOM 的 .ps1 按 ANSI(GBK) 解码，
#      汉字的多字节序列会吃掉后面的引号，导致整份脚本解析失败。

param(
  [ValidateSet('install', 'start', 'stop', 'restart', 'status', 'uninstall')]
  [string]$Action = 'status'
)

$ErrorActionPreference = 'Stop'

$repoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$python   = Join-Path $repoRoot '.venv-test\Scripts\python.exe'
$agentDir = $PSScriptRoot
$logDir   = Join-Path $repoRoot 'logs'
$logFile  = Join-Path $logDir 'demo-video-agent.log'
$taskName = 'DemoVideoAgent'
$port     = 8099

function Write-Info([string]$msg) { Write-Host "[agent] $msg" }

function Test-PortBusy {
  return [bool](Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue)
}

function Get-TaskRunCommand {
  # 直接把 uvicorn 作为任务动作：任务实例本身就是 agent 进程，不会因父进程退出而被收走
  $py = $python
  $dir = $agentDir
  $log = $logFile
  $cmd = '"' + $py + '" -m uvicorn --app-dir "' + $dir + '" agent:app --host 0.0.0.0 --port ' + $port +
         ' >> "' + $log + '" 2>&1'
  return $cmd
}

function Ensure-Uvicorn {
  if (-not (Test-Path $python)) { throw "缺少虚拟环境：$python（仓库根目录 .venv-test）" }
  & $python -c "import uvicorn" 2>$null
  if ($LASTEXITCODE -ne 0) {
    Write-Info '补装 uvicorn ...'
    & $python -m pip install uvicorn --index-url https://pypi.tuna.tsinghua.edu.cn/simple/ | Out-Null
  }
}

function Install-Task {
  Ensure-Uvicorn
  New-Item -ItemType Directory -Force -Path $logDir | Out-Null
  $tr = Get-TaskRunCommand
  schtasks /Create /TN $taskName /SC ONLOGON /TR $tr /F | Out-Null
  Write-Info "已注册计划任务 $taskName（触发器：用户登录）"
}

function Start-Task {
  Install-Task
  schtasks /Run /TN $taskName | Out-Null
  Write-Info '已触发启动，等待端口就绪 ...'
  for ($i = 0; $i -lt 30; $i++) {
    if (Test-PortBusy) { Write-Info "端口 $port 已监听"; return }
    Start-Sleep -Seconds 1
  }
  Write-Info "等待超时，端口 $port 未监听，查看日志 $logFile"
}

function Stop-Task {
  schtasks /End /TN $taskName 2>$null | Out-Null
  Start-Sleep -Seconds 1
  Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue |
    ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
  Write-Info '已停止'
}

function Uninstall-Task {
  schtasks /Delete /TN $taskName /F 2>$null | Out-Null
  Stop-Task
  Write-Info "已注销计划任务 $taskName"
}

function Show-Status {
  $sched = schtasks /Query /TN $taskName 2>$null | Select-String -Pattern 'Status|状态' | Select-Object -First 1
  if ($sched) { Write-Info "计划任务: $sched" } else { Write-Info "计划任务: 未注册" }
  Write-Info "端口 $port 监听中: $(Test-PortBusy)"
}

switch ($Action) {
  'install'   { Install-Task }
  'start'     { Start-Task }
  'stop'      { Stop-Task }
  'restart'   { Stop-Task; Start-Sleep -Seconds 1; Start-Task }
  'status'    { Show-Status }
  'uninstall' { Uninstall-Task }
}
