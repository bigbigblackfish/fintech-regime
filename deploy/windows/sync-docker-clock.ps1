# 校正 Docker Desktop（WSL2）虚拟机时钟，消除休眠后常见漂移。
# 宿主机与容器统一按 UTC epoch 比较；业务时区仍由各服务 INGESTION_TZ / ZoneInfo 处理。
#
# 用法：
#   powershell -ExecutionPolicy Bypass -File .\deploy\windows\sync-docker-clock.ps1
#   powershell -ExecutionPolicy Bypass -File .\deploy\windows\sync-docker-clock.ps1 -MaxDriftSeconds 1
# start-windows.ps1 会在拉起栈前自动调用。

[CmdletBinding()]
param(
    [double]$MaxDriftSeconds = 2.0,
    [switch]$Force,
    [switch]$Quiet
)

$ErrorActionPreference = "Stop"

function Say([string]$Message) {
    if (-not $Quiet) {
        Write-Host ("[{0}] {1}" -f (Get-Date -Format "HH:mm:ss"), $Message)
    }
}

function Get-HostUtcEpoch {
    return [double][DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
}

function Invoke-WslQuiet {
    param(
        [Parameter(Mandatory = $true)][string[]]$WslArgs
    )
    $old = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    # WSL 常把「localhost 代理」提示打到 stderr，勿当成失败。
    $raw = & wsl.exe @WslArgs 2>&1
    $code = $LASTEXITCODE
    $ErrorActionPreference = $old
    $text = @(
        $raw | ForEach-Object {
            if ($_ -is [System.Management.Automation.ErrorRecord]) { $_.ToString() } else { "$_" }
        }
    ) -join "`n"
    return [pscustomobject]@{
        ExitCode = $code
        Text     = $text.Trim()
    }
}

function Test-DockerDesktopDistro {
    $r = Invoke-WslQuiet -WslArgs @("-l", "-q")
    if ($r.ExitCode -ne 0) { return $false }
    # wsl -l 在部分版本输出 UTF-16；用 -d 探测更稳。
    $probe = Invoke-WslQuiet -WslArgs @("-d", "docker-desktop", "-u", "root", "--", "true")
    return ($probe.ExitCode -eq 0)
}

function Get-DockerDesktopUtcEpoch {
    $r = Invoke-WslQuiet -WslArgs @(
        "-d", "docker-desktop", "-u", "root", "--",
        "date", "-u", "+%s"
    )
    if ($r.ExitCode -ne 0) {
        throw "无法读取 docker-desktop 时钟：$($r.Text)"
    }
    $line = ($r.Text -split "`n" | Where-Object { $_ -match '^\d+$' } | Select-Object -Last 1)
    if (-not $line) {
        throw "docker-desktop date 输出无法解析：$($r.Text)"
    }
    return [double]$line
}

function Sync-DockerDesktopClock {
    param([double]$HostEpoch)
    $epochInt = [int64][math]::Floor($HostEpoch)
    # BusyBox / GNU date 均支持 @epoch；-u 保证按 UTC 写入。
    $r = Invoke-WslQuiet -WslArgs @(
        "-d", "docker-desktop", "-u", "root", "--",
        "date", "-u", "-s", "@$epochInt"
    )
    if ($r.ExitCode -ne 0) {
        throw "写入 docker-desktop 时钟失败：$($r.Text)"
    }
    # 尽量把硬件钟也对齐（失败忽略）。
    $null = Invoke-WslQuiet -WslArgs @(
        "-d", "docker-desktop", "-u", "root", "--",
        "hwclock", "-w"
    )
}

function Try-ResyncHostTime {
    $old = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    & w32tm.exe /resync /force 1>$null 2>$null
    $code = $LASTEXITCODE
    $ErrorActionPreference = $old
    if ($code -eq 0) {
        Say "已尝试 w32tm /resync（宿主机）"
    }
}

# --- main ---

if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) {
    Say "未找到 wsl.exe，跳过容器时钟校正"
    exit 0
}

if (-not (Test-DockerDesktopDistro)) {
    Say "docker-desktop 发行版不可用，跳过时钟校正（引擎未起或非 WSL2 后端）"
    exit 0
}

Try-ResyncHostTime

$hostEpoch = Get-HostUtcEpoch
$vmEpoch = Get-DockerDesktopUtcEpoch
$drift = [math]::Abs($vmEpoch - $hostEpoch)
Say ("时钟检查：宿主机 UTC epoch={0:F0}，docker-desktop={1:F0}，漂移={2:F1}s" -f $hostEpoch, $vmEpoch, ($vmEpoch - $hostEpoch))

if (-not $Force -and $drift -le $MaxDriftSeconds) {
    Say ("漂移 ≤ {0}s，无需校正" -f $MaxDriftSeconds)
    exit 0
}

Say "正在将 docker-desktop 时钟对齐到宿主机 UTC"
Sync-DockerDesktopClock -HostEpoch (Get-HostUtcEpoch)

Start-Sleep -Milliseconds 200
$hostEpoch2 = Get-HostUtcEpoch
$vmEpoch2 = Get-DockerDesktopUtcEpoch
$drift2 = [math]::Abs($vmEpoch2 - $hostEpoch2)
Say ("校正后漂移={0:F1}s" -f ($vmEpoch2 - $hostEpoch2))

if ($drift2 -gt [math]::Max($MaxDriftSeconds, 5.0)) {
    Write-Error ("容器时钟仍偏离宿主机 {0:F1}s。可尝试：重启 Docker Desktop，或管理员执行 w32tm /resync。" -f $drift2)
    exit 1
}

Say "容器时钟已对齐"
exit 0
