# Load the USB bundle into a local Docker engine and restore named volumes.
# Run from PowerShell on Windows. The repo must already be on disk.
# Example:
#   powershell -ExecutionPolicy Bypass -File D:\fintech-regime-offline\import.ps1 -Repo C:\src\regime
param(
  [string]$Bundle = "",
  [string]$Repo = "",
  [switch]$Force,
  [switch]$SkipUp,
  [switch]$SkipSeed
)

$ErrorActionPreference = "Stop"
# 离线包目录就是 import.ps1 自己所在的目录。不写 -Bundle 时默认取这里，
# 于是文档里那条只带 -Repo 的命令就能用。写错了也以脚本位置为准，
# 免得把包指到别处去还原出错的库。
if (-not $Bundle) { $Bundle = $PSScriptRoot }
if (-not $Repo) { $Repo = (Get-Location).Path }
$Repo = (Resolve-Path $Repo).Path
$Bundle = (Resolve-Path $Bundle).Path
if (-not (Test-Path (Join-Path $Repo "docker-compose.yml"))) {
  throw "Repo must be the project root that contains docker-compose.yml. Pass -Repo."
}
if (-not (Test-Path (Join-Path $Bundle "manifest.json"))) {
  throw "Bundle is missing manifest.json: $Bundle"
}

# 端口与挂载检测的公共实现，与仓库里的 start-windows.ps1 共用一份。
$LibPath = Join-Path $PSScriptRoot "lib-windows.ps1"
if (-not (Test-Path -LiteralPath $LibPath)) {
  throw "Bundle is missing lib-windows.ps1 next to import.ps1. Copy the whole bundle folder."
}
. $LibPath

function Assert-DockerOk($code, $what) {
  if ($code -ne 0) { throw "$what failed (exit $code)" }
}

function Run-Docker {
  # See verify-bundle.ps1: stderr from docker must not abort the script.
  param([switch]$Quiet)
  $old = $ErrorActionPreference
  $ErrorActionPreference = "Continue"
  if ($Quiet) {
    & docker @args 2>&1 | Out-Null
  } else {
    & docker @args 2>&1 | ForEach-Object { Write-Host "$_" }
  }
  $code = $LASTEXITCODE
  $ErrorActionPreference = $old
  return $code
}

# ============================================================
# 基础设施补齐：Kafka 主题 / MinIO 桶 / Flink 作业
# ============================================================
# 这三样都不会随数据卷还原：
#   Kafka 主题  broker 起来后要重新建，流式作业才有源可读；分区数按赛题「横向扩展」给到 3
#   MinIO 桶    regime-artifacts 从没建过（seed_infra.sh 未跑），备链路的证据链没地方放
#   Flink 作业  jar 在仓库里（deploy/flink/jobs/target，Git 已跟踪），但容器重建后作业不会自动恢复
#
# 全部用 docker exec 完成：不依赖 bash、不联网。
# MinIO 建桶走 ingestion-worker 镜像里已经装好的 minio SDK（7.2.x），
# 不用像 deploy/seed/seed_infra.sh 那样临时 docker run + pip install（离线机上装不了）。
#
# 失败只告警不中断：这三样都不影响工作台与交付审核，导入本身成功更要紧。

function Invoke-DockerCapture {
  # 跑一条 docker 命令，stdout+stderr 收成字符串，返回 @{ Code; Out }。
  # 参数用数组整体传入：docker 的子命令里有 --list、--topic 这类以 - 开头的词，
  # 散着传会被 PowerShell 当成函数参数去绑定而报错。
  param([string[]]$DockerArgs)
  $old = $ErrorActionPreference
  $ErrorActionPreference = "Continue"
  $text = (& docker @DockerArgs 2>&1 | Out-String)
  $code = $LASTEXITCODE
  $ErrorActionPreference = $old
  return @{ Code = $code; Out = $text }
}

function Wait-Probe {
  # 反复执行 $Probe 直到它返回 $true，或超过 $TimeoutSec。
  param([scriptblock]$Probe, [int]$TimeoutSec = 180)
  $sw = [Diagnostics.Stopwatch]::StartNew()
  while ($sw.Elapsed.TotalSeconds -lt $TimeoutSec) {
    if (& $Probe) { return $true }
    Start-Sleep -Seconds 3
  }
  return $false
}

function Initialize-KafkaTopics {
  $topics = @(
    @{ Name = "market.bar.raw"; Partitions = 3 },
    @{ Name = "feature.daily";  Partitions = 3 },
    @{ Name = "regime.verdict"; Partitions = 1 },
    @{ Name = "alert.events";   Partitions = 1 }
  )
  $ready = Wait-Probe -TimeoutSec 180 -Probe {
    (Invoke-DockerCapture -DockerArgs @("exec", "kafka-regime",
      "/opt/kafka/bin/kafka-topics.sh", "--bootstrap-server", "localhost:9092", "--list")).Code -eq 0
  }
  if (-not $ready) {
    Write-Warning "Kafka broker 180 秒内没就绪，跳过主题创建。流式链路不可用，其余功能不受影响。"
    return
  }
  foreach ($t in $topics) {
    $describe = Invoke-DockerCapture -DockerArgs @("exec", "kafka-regime",
      "/opt/kafka/bin/kafka-topics.sh", "--bootstrap-server", "localhost:9092", "--describe", "--topic", $t.Name)
    if ($describe.Code -eq 0) {
      Write-Host "  Kafka 主题 $($t.Name) 已存在"
      continue
    }
    $create = Invoke-DockerCapture -DockerArgs @("exec", "kafka-regime",
      "/opt/kafka/bin/kafka-topics.sh", "--bootstrap-server", "localhost:9092", "--create",
      "--topic", $t.Name, "--partitions", "$($t.Partitions)", "--replication-factor", "1",
      "--config", "retention.ms=604800000")
    if ($create.Code -eq 0) {
      Write-Host "  Kafka 主题 $($t.Name) 已建（$($t.Partitions) 分区）"
    } else {
      Write-Warning "Kafka 主题 $($t.Name) 创建失败：$($create.Out.Trim())"
    }
  }
}

function Initialize-MinioBuckets {
  # 用 base64 传 Python 源码：多行脚本带引号，直接作为命令行参数传过去
  # 会被 PowerShell 与 Docker 两次转义，踩过的坑不要再踩。
  $py = @'
import os
from minio import Minio

endpoint = os.environ.get("MINIO_ENDPOINT", "minio:9000")
endpoint = endpoint.replace("http://", "").replace("https://", "")
client = Minio(endpoint,
               access_key=os.environ["MINIO_USER"],
               secret_key=os.environ["MINIO_PASSWORD"],
               secure=False)
for bucket in ("regime-artifacts", "regime-raw"):
    if client.bucket_exists(bucket):
        print("exists " + bucket)
    else:
        client.make_bucket(bucket)
        print("created " + bucket)
print("buckets " + ",".join(b.name for b in client.list_buckets()))
'@
  $b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($py))
  $ready = Wait-Probe -TimeoutSec 180 -Probe {
    (Invoke-DockerCapture -DockerArgs @("exec", "ingestion-worker", "python", "-c", "import minio")).Code -eq 0
  }
  if (-not $ready) {
    Write-Warning "ingestion-worker 180 秒内没就绪，跳过建桶。"
    return
  }
  $r = Invoke-DockerCapture -DockerArgs @("exec", "ingestion-worker", "python", "-c",
    "import base64,sys;exec(base64.b64decode(sys.argv[1]).decode('utf-8'))", $b64)
  if ($r.Code -eq 0) {
    foreach ($line in ($r.Out -split "`r?`n")) {
      if ($line.Trim()) { Write-Host "  MinIO $line" }
    }
  } else {
    Write-Warning "MinIO 建桶失败：$($r.Out.Trim())"
  }
}

function Initialize-FlinkJob {
  $jobName = "regime-market-bar-ingest"
  $jm = "http://127.0.0.1:8081"
  $ready = Wait-Probe -TimeoutSec 180 -Probe {
    try {
      (Invoke-WebRequest -Uri "$jm/overview" -UseBasicParsing -TimeoutSec 5).StatusCode -eq 200
    } catch { $false }
  }
  if (-not $ready) {
    Write-Warning "Flink JobManager 180 秒内没就绪，跳过作业提交。容器健康检查仍会通过。"
    return
  }
  $running = $false
  try {
    $jobs = (Invoke-RestMethod -Uri "$jm/jobs/overview" -TimeoutSec 10).jobs
    foreach ($j in @($jobs)) {
      if ($j.name -eq $jobName -and $j.state -eq "RUNNING") { $running = $true }
    }
  } catch { }
  if ($running) {
    Write-Host "  Flink 作业 $jobName 已在运行"
    return
  }
  $r = Invoke-DockerCapture -DockerArgs @("exec", "flink-jm", "flink", "run", "-d",
    "-c", "com.fintech.regime.flink.MarketBarJob",
    "/opt/flink/jobs/market-bar-job.jar",
    "--parallelism", "2", "--batch-size", "200", "--flush-interval-ms", "5000")
  if ($r.Out -match "Job has been submitted") {
    Write-Host "  Flink 作业 $jobName 已提交"
  } else {
    Write-Warning "Flink 作业提交未成功（不影响工作台与交付审核）：$($r.Out.Trim())"
  }
}

function Initialize-Infra {
  Write-Host "Seeding Kafka topics, MinIO buckets and the Flink job..."
  Write-Host "  (no network needed; safe to skip with -SkipSeed)"
  Initialize-KafkaTopics
  Initialize-MinioBuckets
  Initialize-FlinkJob
}

$oldEa = $ErrorActionPreference
$ErrorActionPreference = "Continue"
$arch = (& docker info --format "{{.Architecture}}" | Select-Object -Last 1).ToString().Trim()
$archCode = $LASTEXITCODE
$ErrorActionPreference = $oldEa
if ($archCode -ne 0 -or $arch -ne "x86_64") {
  throw "This bundle is linux/amd64. Current engine architecture is '$arch'. Apple Silicon cannot run these images."
}

$rawManifest = Get-Content (Join-Path $Bundle "manifest.json") -Raw -Encoding UTF8
if ($rawManifest.Length -gt 0 -and [int]$rawManifest[0] -eq 0xFEFF) {
  $rawManifest = $rawManifest.Substring(1)
}
$manifest = $rawManifest | ConvertFrom-Json

Write-Host "Checking archive hashes..."
foreach ($item in $manifest.archives) {
  $path = Join-Path $Bundle ($item.file -replace '/', '\')
  if (-not (Test-Path $path)) { throw "Missing $($item.file)" }
  $len = (Get-Item $path).Length
  if ([int64]$item.bytes -ne $len) {
    throw "$($item.file) size is $len, manifest says $($item.bytes). Copy the folder again."
  }
  $hash = (Get-FileHash $path -Algorithm SHA256).Hash.ToLower()
  if ($hash -ne $item.sha256) {
    throw "$($item.file) sha256 mismatch. Copy the folder again."
  }
}

$imgDir = Join-Path $Bundle "images"
foreach ($tar in (Get-ChildItem $imgDir -Filter *.tar | Sort-Object Name)) {
  Write-Host "Loading $($tar.Name)"
  Assert-DockerOk (Run-Docker load -i $tar.FullName) "docker load $($tar.Name)"
}

# Docker Desktop 默认只共享 C 盘。包和项目目录放在别的盘（U 盘直接跑，或 D 盘没勾共享）
# 时，容器挂进去是空目录，卷还原会报很难懂的错，编排里的 ./deploy/... 挂载也会全部落空。
# 这里各挂一次，把问题挡在动手改数据之前。
$volDir = Join-Path $Bundle "volumes"
foreach ($probe in @(@{ Path = $volDir; What = "离线包目录" }, @{ Path = $Repo; What = "项目目录" })) {
  $res = Test-DockerMountable $probe.Path
  if (-not $res.Ok) {
    throw ("{0} 无法被 Docker 挂载：{1}（{2}）。`n" -f $probe.What, $probe.Path, $res.Detail) +
           "请把该盘加入 Docker 共享盘后重试：$(Get-SharedDrivesHint)。`n" +
           "也可以把整个文件夹移到 C 盘再导入。"
  }
  Write-Host "Mountable: $($probe.What) ($($res.Detail))"
}

# .env 必须先落地。编排里有 ${MYSQL_AUDIT_PASSWORD:?必须通过 .env 提供} 这类必填变量，
# 没有 .env 时连 docker compose stop 都会因为插不出值而直接退出。
$envSrc = Join-Path $Bundle "machine.env"
$envDst = Join-Path $Repo ".env"
if (-not (Test-Path $envSrc)) { throw "Bundle is missing machine.env" }
if ((Test-Path $envDst) -and -not $Force) {
  $a = (Get-FileHash $envDst -Algorithm SHA256).Hash
  $b = (Get-FileHash $envSrc -Algorithm SHA256).Hash
  if ($a -ne $b) {
    throw ".env already exists and does not match machine.env. Passwords must match the restored databases. Re-run with -Force to replace .env."
  }
  Write-Host ".env already matches the bundle."
} else {
  Copy-Item $envSrc $envDst -Force
  Write-Host "Wrote .env from machine.env"
}

$volMount = ($volDir -replace '\\', '/')
Set-Location $Repo
Write-Host "Stopping compose before replacing volumes..."
Assert-DockerOk (Run-Docker compose stop) "docker compose stop"

foreach ($vol in $manifest.volumes) {
  $tgzName = "$vol.tgz"
  Write-Host "Restoring $vol"
  Assert-DockerOk (Run-Docker -Quiet volume create $vol) "docker volume create $vol"
  Assert-DockerOk (Run-Docker run --rm -v "${vol}:/volume" -v "${volMount}:/backup" alpine:latest sh -c "find /volume -mindepth 1 -delete && tar xzf /backup/$tgzName -C /volume") "restore $vol"
}

$overlay = Join-Path $Bundle "overlay"
if (Test-Path $overlay) {
  Write-Host "Copying Flink jars and seed files that Git does not track..."
  & robocopy $overlay $Repo /E /NFL /NDL /NJH /NJS /NC /NS /NP | Out-Null
  if ($LASTEXITCODE -ge 8) { throw "robocopy overlay failed (exit $LASTEXITCODE)" }
}

# 工作台端口。Windows 的 Hyper-V / WSL2 会动态预留一段端口，落在段内的端口
# 即使没人占用也绑不上，docker compose up 会报 ports are not available。
# 包里的 machine.env 写死了一个端口，换机器就可能撞上，所以这里实测后再启动。
$envPath = Join-Path $Repo ".env"
$portResult = Resolve-WebPortInEnv $envPath
if ($portResult.Changed) {
  Write-Host $portResult.Message
}
$webPort = $portResult.Port

if ($SkipUp) {
  Write-Host "Volumes restored. Start with: docker compose up -d --pull never"
  return
}

Write-Host "Starting stack without pulling images..."
Assert-DockerOk (Run-Docker compose up -d --pull never) "docker compose up"

if (-not $SkipSeed) {
  Initialize-Infra
}

Write-Host "Stack is up. Workbench: http://localhost:$webPort/"
Write-Host "Optional check, in Git Bash from the repo root: bash bootstrap.sh verify"
