# 当前 Windows 环境的一键重启。
# 停掉本项目容器（数据卷保留），再用本机已有镜像拉起。
#
# 双击仓库根目录的 start-windows.bat。
# 或在 PowerShell 中执行：
#   powershell -ExecutionPolicy Bypass -File .\start-windows.ps1
#
# 不生成新口令，不删除数据卷，不重新构建镜像。
# 第一次在空机器上安装，仍用 Git Bash 执行 bash bootstrap.sh。

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $Root

function Say([string]$Message) {
    Write-Host ("[{0}] {1}" -f (Get-Date -Format "HH:mm:ss"), $Message)
}

function Invoke-Docker {
    param([switch]$AllowFail)
    $old = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    & docker @args 2>&1 | ForEach-Object { Write-Host "$_" }
    $code = $LASTEXITCODE
    $ErrorActionPreference = $old
    if (-not $AllowFail -and $code -ne 0) {
        throw "命令失败（退出码 $code）：docker $($args[0]) $($args[1])"
    }
    return $code
}

if (-not (Test-Path -LiteralPath (Join-Path $Root "docker-compose.yml"))) {
    throw "请在仓库根目录运行。当前目录没有 docker-compose.yml。"
}
if (-not (Test-Path -LiteralPath (Join-Path $Root ".env"))) {
    throw "没有 .env。已有数据卷时不要重新生成口令。空机器首次安装请用 Git Bash 执行 bash bootstrap.sh。"
}

function Test-DockerEngine {
    $old = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    & docker info --format "{{.ServerVersion}}" 1>$null 2>$null | Out-Null
    $code = $LASTEXITCODE
    $ErrorActionPreference = $old
    return ($code -eq 0)
}

function Start-DockerDesktop {
    $exe = Join-Path $env:ProgramFiles "Docker\Docker\Docker Desktop.exe"
    if (-not (Test-Path -LiteralPath $exe)) {
        throw "Docker 引擎没在运行，也没有找到 Docker Desktop。请先安装并打开它，等到 Engine running 后再双击。"
    }
    Say "Docker 引擎未运行，正在启动 Docker Desktop"
    Start-Process -FilePath $exe | Out-Null
    for ($i = 1; $i -le 48; $i++) {
        if (Test-DockerEngine) {
            Say "Docker 引擎已就绪"
            return
        }
        if ($i % 3 -eq 0) { Say "仍在等待引擎，已过 $($i * 5) 秒" }
        Start-Sleep -Seconds 5
    }
    throw "Docker Desktop 已打开，但 4 分钟内引擎仍未就绪。请看任务栏鲸鱼图标是否为 Engine running，然后再双击一次。"
}

# 工作台宿主机端口的检测逻辑放在 deploy/offline/lib-windows.ps1，
# 与离线包里的 import.ps1 共用一份，避免两边漂移。
$LibPath = Join-Path $Root "deploy\offline\lib-windows.ps1"
if (-not (Test-Path -LiteralPath $LibPath)) {
    throw "缺少 $LibPath。工作台端口检测依赖这个文件。"
}
. $LibPath

function Resolve-WorkbenchPort {
    # 端口解析已在主流程里统一做过（Resolve-PortsInEnv），
    # 这里只负责把最终端口读出来，供最后打印工作台地址。
    $r = Resolve-WebPortInEnv (Join-Path $Root ".env")
    if ($r.Changed) {
        Say $r.Message
    }
    return [int]$r.Port
}

# 解析所有要暴露到宿主机的端口（WEB_PORT + CH/Kafka/MinIO）。
# 返回 @{ Port; Messages }。
function Resolve-AllHostPorts {
    $envPath = Join-Path $Root ".env"
    $r = Resolve-PortsInEnv $envPath
    foreach ($m in $r.Messages) {
        Say $m
    }
    return @{ Port = [int](Get-EnvWebPort $envPath); Messages = $r.Messages }
}

# 启动后核对宿主机端口是否真的可达。
# 容器健康 ≠ 宿主机端口能连：Docker 端口转发层是独立的一层。
function Test-HostPortsReachable([int]$webPort) {
    $targets = @(
        @{ Name = 'ClickHouse HTTP'; Port = (Get-EnvInt (Join-Path $Root ".env") 'CH_HTTP_PORT' 8123) }
        @{ Name = 'MySQL';           Port = 3306 }
        @{ Name = 'Redis';           Port = 6379 }
        @{ Name = 'Kafka';           Port = (Get-EnvInt (Join-Path $Root ".env") 'KAFKA_PORT' 19092) }
        @{ Name = 'Flink JobManager'; Port = 8081 }
        @{ Name = '工作台';           Port = $webPort }
    )
    $ok = 0
    foreach ($t in $targets) {
        $client = New-Object System.Net.Sockets.TcpClient
        try {
            $task = $client.BeginConnect('127.0.0.1', $t.Port, $null, $null)
            $connected = $task.AsyncWaitHandle.WaitOne(2000, $false) -and $client.Connected
        } catch {
            $connected = $false
        } finally {
            $client.Close()
        }
        if ($connected) {
            $ok++
            Say ("  {0,-18} {1} 可达" -f $t.Name, $t.Port)
        } else {
            Say ("  {0,-18} {1} 不可达" -f $t.Name, $t.Port)
        }
    }
    return $ok
}

Say "检查 Docker 引擎"
if (-not (Test-DockerEngine)) {
    Start-DockerDesktop
} else {
    Say "Docker 引擎已在运行"
}

# 休眠后 WSL2/Docker Desktop 虚拟机时钟常落后宿主机；先对齐再拉栈，
# 避免 MySQL/ClickHouse/作业时间戳与 A 股日历错位。
$SyncClock = Join-Path $Root "deploy\windows\sync-docker-clock.ps1"
if (Test-Path -LiteralPath $SyncClock) {
    Say "校正 Docker 虚拟机时钟"
    $old = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $SyncClock
    $syncCode = $LASTEXITCODE
    $ErrorActionPreference = $old
    if ($syncCode -ne 0) {
        Say "时钟校正未完全成功（退出码 $syncCode），继续启动；可稍后手动执行 deploy\windows\sync-docker-clock.ps1"
    }
} else {
    Say "缺少 $SyncClock，跳过时钟校正"
}

Say "检查宿主机端口（避开 Windows 保留段）"
# ★ 端口解析必须排在 compose down 之前。
#   Windows 的 Hyper-V/WSL2 会动态预留一段 TCP 端口（实测落在 8589-9191），
#   落在段内的端口绑不上，docker 报 "ports are not available"。
#   2026-11-15 22:40 那次事故就是：down 之后端口校验抛错、脚本直接退出，
#   全栈被留在「已下线」状态，第二天也没人拉起来。
#   先解析再停机，任何端口冲突都在停机前就改好 .env。
$portInfo = Resolve-AllHostPorts
$webPort = $portInfo.Port

Say "停止本项目容器（保留数据卷）"
$null = Invoke-Docker compose down

Say "启动应用"
$null = Invoke-Docker compose up -d --no-build

Say "等待健康检查，最多 180 秒"
$healthy = 0
for ($i = 1; $i -le 36; $i++) {
    $old = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    $lines = @(docker compose ps --format "{{.Service}} {{.Health}}" 2>&1)
    $ErrorActionPreference = $old
    $healthy = @($lines | Where-Object { "$_" -match "healthy" }).Count
    if ($healthy -ge 8) { break }
    if ($i % 6 -eq 0) { Say "已就绪 $healthy 个" }
    Start-Sleep -Seconds 5
}

$old = $ErrorActionPreference
$ErrorActionPreference = "Continue"
docker compose ps --format "table {{.Service}}`t{{.Status}}"
$ErrorActionPreference = $old

if ($healthy -lt 8) {
    throw "180 秒后只有 $healthy 个服务健康。查看日志：docker compose logs --tail=50"
}

Say "核对宿主机端口可达性"
$reachable = Test-HostPortsReachable $webPort
if ($reachable -lt 6) {
    Say "注意：$reachable/6 个宿主机端口可达。容器健康但端口转发层可能异常，重启 Docker Desktop 可恢复。"
}

Say "应用已启动。工作台 http://localhost:$webPort/"