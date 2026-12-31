# Windows 侧的公共检测：端口能否绑定、目录能否被 Docker 挂载。
# start-windows.ps1（仓库自用）与 import.ps1（离线包内给同学用）都从这里取，
# 两边各写一份会漂移。离线包会把这一个文件一起拷到 import.ps1 旁边。

# Windows 的 Hyper-V / WSL2 会动态预留一段 TCP 端口，落在段内的端口没人占用也绑不上，
# docker 报 "ports are not available ... forbidden by its access permissions"。
# 预留区会随重启移动，所以不能只挑一个端口写死，要每次启动前实测。
$script:WebPortCandidates = 4888, 4988, 5088, 5788, 5888, 8080, 8088, 9088, 3080, 3088, 6888

function Test-PortBindable([int]$port) {
    $listener = $null
    try {
        $listener = New-Object System.Net.Sockets.TcpListener ([System.Net.IPAddress]::Any), $port
        $listener.Server.ExclusiveAddressUse = $true
        $listener.Start()
        return $true
    } catch {
        return $false
    } finally {
        if ($null -ne $listener) {
            try { $listener.Stop() } catch { }
        }
    }
}

function Get-EnvWebPort([string]$envPath) {
    if (-not (Test-Path -LiteralPath $envPath)) { return 5173 }
    # 必须显式按 UTF-8 读。PowerShell 5.1 的 Get-Content 默认用系统 ANSI 代码页，
    # 在中文 Windows 上是 GBK：GBK 是双字节编码，行尾的 0x0A 会被当成上一个双字节
    # 字符的后半字节吞掉，于是相邻两行并成一行，.env 里的键会凭空消失。
    # .env 里有中文注释，恰好会触发这个坑。
    foreach ($line in [System.IO.File]::ReadAllLines($envPath, [System.Text.Encoding]::UTF8)) {
        if ($line -match '^\s*WEB_PORT\s*=\s*(\d+)\s*$') {
            return [int]$Matches[1]
        }
    }
    return 5173
}

function Set-EnvWebPort([string]$envPath, [int]$port) {
    $text = [System.IO.File]::ReadAllText($envPath)
    $updated = [regex]::Replace($text, '(?m)^([ \t]*WEB_PORT[ \t]*=[ \t]*)\d+([ \t]*)$', ('${1}' + $port + '${2}'))
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($envPath, $updated, $utf8NoBom)
}

# 返回一个当前能绑定的端口。优先用 $current，绑不上就在候选里挑。
# 返回 @($port, $changed) —— changed 表示是否换过端口。
function Find-BindableWebPort([int]$current) {
    if (Test-PortBindable $current) { return @($current, $false) }
    foreach ($candidate in $script:WebPortCandidates) {
        if (Test-PortBindable $candidate) { return @($candidate, $true) }
    }
    return @($current, $false)
}

# 完整流程：读 .env 里的 WEB_PORT，绑不上就换一个并回写 .env。
# 返回 @{ Port; Changed; Message }。Message 只在换过端口时有内容。
function Resolve-WebPortInEnv([string]$envPath) {
    $current = Get-EnvWebPort $envPath
    $r = Find-BindableWebPort $current
    $port = [int]$r[0]
    $changed = [bool]$r[1]
    $message = ""
    if ($changed) {
        Set-EnvWebPort $envPath $port
        $message = "端口 $current 绑不上（Windows 保留段占用或已被其他进程占用），已改用 $port，.env 中 WEB_PORT 已同步更新"
    }
    return @{ Port = $port; Changed = $changed; Message = $message }
}

# ============================================================
# 基础设施类宿主机端口的通用解析（2026-11-16 新增）
#
# 为什么需要：Windows 的 Hyper-V/WSL2 会动态预留一段 TCP 端口，
# 落在段内的端口没人占用也绑不上，docker 直接报
#   "ports are not available ... forbidden by its access permissions"
# 容器根本起不来。实测本机保留段落在 8589-9191，compose 原先写死的
# 9000 / 9001 / 9002 / 9092 全部在段内。
#
# 预留区会随重启移动，所以不能写死一个端口了事，必须每次启动前实测。
# 下面这张表就是「首选 + 兜底」候选，兜底值选在 19000/29000 段：
# 实测不在保留区内，且彼此不冲突。
#
# 关键细节：端口正被「本项目自己的容器」占用时不算冲突。
# 判断可用性必须排除这种情况，否则容器还在跑、端口正被 Docker 代理占用，
# 会被误判成「被别的进程占了」而白白换端口。
# ============================================================

$script:InfraPortSpec = @(
    @{ Key = 'CH_HTTP_PORT';       Default = 8123;  Candidates = @(8123, 18123, 28123) }
    @{ Key = 'CH_NATIVE_PORT';     Default = 19000; Candidates = @(19000, 19010, 19020, 29000) }
    @{ Key = 'KAFKA_PORT';         Default = 19092; Candidates = @(19092, 19093, 19094, 29092) }
    @{ Key = 'MINIO_CONSOLE_PORT'; Default = 19001; Candidates = @(19001, 19011, 19021, 29001) }
    @{ Key = 'MINIO_API_PORT';     Default = 19002; Candidates = @(19002, 19012, 19022, 29002) }
)

# 本项目 compose 已经发布到宿主机的端口集合。
# 容器还活着时这些端口本来就被 Docker 代理占着，不能算「被别人占用」。
function Get-ComposePublishedPorts {
    $ports = New-Object 'System.Collections.Generic.HashSet[int]'
    try {
        $lines = @(docker compose ps -a --format "{{.Ports}}" 2>$null)
        foreach ($line in $lines) {
            foreach ($m in [regex]::Matches([string]$line, ':(\d+)->')) {
                [void]$ports.Add([int]$m.Groups[1].Value)
            }
        }
    } catch {
        # docker 不可用时按空集合处理，退化成「只认 bindable」
    }
    return $ports
}

# 端口是否可用：能被本项目容器发布，或者当前能独占绑定。
function Test-PortUsable([int]$port, $published) {
    if ($null -ne $published -and $published.Contains($port)) { return $true }
    return (Test-PortBindable $port)
}

# 读取 .env 里的整数型键，缺失或格式不对时返回 $default。
function Get-EnvInt([string]$envPath, [string]$key, [int]$default) {
    if (-not (Test-Path -LiteralPath $envPath)) { return $default }
    $pattern = '^\s*' + [regex]::Escape($key) + '\s*=\s*(\d+)\s*$'
    foreach ($line in [System.IO.File]::ReadAllLines($envPath, [System.Text.Encoding]::UTF8)) {
        if ($line -match $pattern) { return [int]$Matches[1] }
    }
    return $default
}

# 回写 .env 里的整数型键；键不存在时追加到文件末尾。
function Set-EnvInt([string]$envPath, [string]$key, [int]$value) {
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    if (-not (Test-Path -LiteralPath $envPath)) {
        [System.IO.File]::WriteAllText($envPath, "$key=$value`n", $utf8NoBom)
        return
    }
    $text = [System.IO.File]::ReadAllText($envPath)
    $pattern = '(?m)^([ \t]*' + [regex]::Escape($key) + '[ \t]*=[ \t]*)\d+([ \t]*)$'
    if ([regex]::IsMatch($text, $pattern)) {
        $updated = [regex]::Replace($text, $pattern, ('${1}' + $value + '${2}'))
    } else {
        $updated = $text.TrimEnd() + "`n$key=$value`n"
    }
    [System.IO.File]::WriteAllText($envPath, $updated, $utf8NoBom)
}

# 一次性解析所有要暴露到宿主机的端口（WEB_PORT + 基础设施端口）。
# 绑不上的自动换到候选表里的下一个可用端口并回写 .env。
# 返回 @{ Changed = $bool; Messages = @(string) }。
function Resolve-PortsInEnv([string]$envPath) {
    $published = Get-ComposePublishedPorts
    $messages = @()
    $changed = $false
    $taken = New-Object 'System.Collections.Generic.HashSet[int]'

    # WEB_PORT 沿用既有候选表
    $webCurrent = Get-EnvWebPort $envPath
    if (-not (Test-PortUsable $webCurrent $published) -or $taken.Contains($webCurrent)) {
        $picked = 0
        foreach ($c in $script:WebPortCandidates) {
            if ($taken.Contains($c)) { continue }
            if (Test-PortBindable $c) { $picked = $c; break }
        }
        if ($picked -eq 0) {
            throw "WEB_PORT 全部候选端口都不可用（当前 $webCurrent）。请手工指定一个未被 Windows 保留段占用的端口。"
        }
        Set-EnvWebPort $envPath $picked
        $changed = $true
        $messages += "WEB_PORT：$webCurrent 绑不上（Windows 保留段占用或已被其他进程占用），已改用 $picked"
        [void]$taken.Add($picked)
    } else {
        [void]$taken.Add($webCurrent)
    }

    foreach ($spec in $script:InfraPortSpec) {
        $current = Get-EnvInt $envPath $spec.Key $spec.Default
        if (Test-PortUsable $current $published) {
            [void]$taken.Add($current)
            continue
        }
        $picked = 0
        foreach ($c in $spec.Candidates) {
            if ($taken.Contains($c)) { continue }
            if (Test-PortBindable $c) { $picked = $c; break }
        }
        if ($picked -eq 0) {
            throw "$($spec.Key) 全部候选端口都不可用（当前 $current）。请手工指定一个未被 Windows 保留段占用的端口。"
        }
        Set-EnvInt $envPath $spec.Key $picked
        $changed = $true
        $messages += "$($spec.Key)：$current 绑不上（Windows 保留段占用或已被其他进程占用），已改用 $picked"
        [void]$taken.Add($picked)
    }

    return @{ Changed = $changed; Messages = $messages }
}

# 目录能不能被 Docker 挂载。Docker Desktop 默认只共享 C 盘，
# 别的盘（含 U 盘）要手工加进 Settings -> Resources -> File Sharing。
# 没共享时 docker 不报错，挂进去是个空目录，于是脚本会以很难懂的方式失败。
# 这里用一次真实挂载来判定，返回 @{ Ok = $bool; Detail = $string }。
function Test-DockerMountable([string]$path) {
    $probe = & docker run --rm -v "${path}:/probe" alpine:latest sh -c "ls -A /probe | wc -l" 2>&1
    $code = $LASTEXITCODE
    if ($code -ne 0) {
        $text = (($probe | ForEach-Object { "$_" }) -join " ").Trim()
        return @{ Ok = $false; Detail = "挂载失败：$text" }
    }
    $line = ($probe | ForEach-Object { "$_" } | Where-Object { $_.Trim() -match '^\d+$' } | Select-Object -Last 1)
    if (-not $line) {
        return @{ Ok = $false; Detail = "容器没有返回目录条目数" }
    }
    $count = [int]$line.Trim()
    if ($count -lt 1) {
        return @{ Ok = $false; Detail = "容器里看到的是空目录" }
    }
    return @{ Ok = $true; Detail = "$count 个条目" }
}

function Get-SharedDrivesHint {
    return "Docker Desktop -> Settings -> Resources -> File Sharing，把这个盘勾上并点 Apply & restart"
}
