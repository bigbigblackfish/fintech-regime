# Windows 一键启动入口。在仓库根目录的 PowerShell 中执行：
#   powershell -ExecutionPolicy Bypass -File .\start.ps1
#   powershell -ExecutionPolicy Bypass -File .\start.ps1 check
# 脚本会寻找 Git Bash 或 WSL 里的 bash，再执行同目录的 start.sh。
# Docker Desktop 必须已经处于 Engine running。

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$ArgsForBash = @()
if ($args.Count -gt 0) { $ArgsForBash = $args }

function Find-GitBash {
    $candidates = @(
        "$env:ProgramFiles\Git\bin\bash.exe",
        ${env:ProgramFiles(x86)} + "\Git\bin\bash.exe",
        "$env:LocalAppData\Programs\Git\bin\bash.exe"
    )
    foreach ($path in $candidates) {
        if ($path -and (Test-Path -LiteralPath $path)) { return $path }
    }
    $cmd = Get-Command bash.exe -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source -match "Git") { return $cmd.Source }
    return $null
}

$bash = Find-GitBash
if ($bash) {
    Write-Host "使用 Git Bash: $bash"
    & $bash "$Root\start.sh" @ArgsForBash
    exit $LASTEXITCODE
}

$wsl = Get-Command wsl.exe -ErrorAction SilentlyContinue
if ($wsl) {
    Write-Host "未找到 Git Bash，改用 WSL"
    $wslPath = & wsl.exe wslpath -a $Root
    if (-not $wslPath) {
        Write-Error "WSL 无法转换路径 $Root。请安装 Git for Windows，或在 WSL 里进入仓库后执行 bash start.sh"
    }
    $joined = ""
    if ($ArgsForBash.Count -gt 0) { $joined = ($ArgsForBash -join " ") }
    & wsl.exe -e bash -lc "cd '$wslPath' && bash start.sh $joined"
    exit $LASTEXITCODE
}

Write-Error "没有可用的 bash。请安装 Git for Windows，或启用 WSL2 后再执行本脚本。"
