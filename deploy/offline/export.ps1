# Export this machine's compose images and named volumes into a folder
# that can be copied onto a USB drive.
# Engine must be linux/amd64 (Windows Docker Desktop or Linux x86_64).
#
# Stages, so a long run can be resumed:
#   volumes  stop the stack, archive data volumes, start the stack again
#   images   docker save each image; skips a tar that already finished
#   finish   sha256 manifest
#   all      volumes, then images, then finish
param(
  [string]$Dest = "D:\fintech-regime-offline",
  [string]$Repo = "",
  [ValidateSet("all", "volumes", "images", "finish")]
  [string]$Stage = "all"
)

$ErrorActionPreference = "Stop"
if (-not $Repo) {
  $Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
}
Set-Location $Repo

function Fail($msg) { throw $msg }

function Assert-DockerOk($code, $what) {
  if ($code -ne 0) { Fail "$what failed (exit $code)" }
}

function Say($msg) {
  Write-Host ("[{0}] {1}" -f (Get-Date -Format "HH:mm:ss"), $msg)
}

$images = @(
  "alpine:latest",
  "python:3.11-slim",
  "node:20-alpine",
  "docker:27-cli",
  "redis:7.2-alpine",
  "mysql:8.0",
  "clickhouse/clickhouse-server:24.3",
  "apache/kafka:3.7.0",
  "minio/minio:latest",
  "flink:1.18-scala_2.12-java17",
  "fintech-regime-data-svc:latest",
  "fintech-regime-feature-svc:latest",
  "fintech-regime-alert-svc:latest",
  "fintech-regime-compliance-svc:latest",
  "fintech-regime-ingestion-worker:latest",
  "fintech-regime-web:latest"
)

$volumes = @(
  "fintech-regime_ch-data",
  "fintech-regime_mysql-data",
  "fintech-regime_kafka-data",
  "fintech-regime_minio-data-v2",
  "fintech-regime_flink-checkpoints",
  "fintech-regime_flink-savepoints"
)

function Image-TarName($img) {
  return ($img -replace '[\\/:]', '_') + ".tar"
}

function Ensure-Engine {
  $arch = (docker info --format "{{.Architecture}}").Trim()
  Assert-DockerOk $LASTEXITCODE "docker info"
  if ($arch -ne "x86_64") {
    Fail "Refusing to export: engine architecture is '$arch', bundle is linux/amd64 only."
  }
}

function Copy-BundleFiles {
  $imgDir = Join-Path $Dest "images"
  $volDir = Join-Path $Dest "volumes"
  New-Item -ItemType Directory -Force -Path $imgDir | Out-Null
  New-Item -ItemType Directory -Force -Path $volDir | Out-Null
  Copy-Item (Join-Path $PSScriptRoot "import.ps1") (Join-Path $Dest "import.ps1") -Force
  Copy-Item (Join-Path $PSScriptRoot "lib-windows.ps1") (Join-Path $Dest "lib-windows.ps1") -Force
  Copy-Item (Join-Path $PSScriptRoot "README.txt") (Join-Path $Dest "README.txt") -Force
  $envSrc = Join-Path $Repo ".env"
  if (-not (Test-Path $envSrc)) { Fail "Missing $envSrc" }
  Copy-Item $envSrc (Join-Path $Dest "machine.env") -Force

  $overlay = Join-Path $Dest "overlay"
  New-Item -ItemType Directory -Force -Path (Join-Path $overlay "deploy\flink\lib") | Out-Null
  $lib = Join-Path $Repo "deploy\flink\lib"
  if (Test-Path $lib) {
    Copy-Item (Join-Path $lib "*") (Join-Path $overlay "deploy\flink\lib") -Force
  }
  $real = Join-Path $Repo "deploy\seed\realdata"
  if (Test-Path $real) {
    & robocopy $real (Join-Path $overlay "deploy\seed\realdata") /E /NFL /NDL /NJH /NJS /NC /NS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { Fail "robocopy realdata failed (exit $LASTEXITCODE)" }
  }

  # ClickHouse 的内存约束配置（lowmem.xml）。编排把它挂进容器：
  #   ./deploy/clickhouse/lowmem.d/lowmem.xml:/etc/clickhouse-server/config.d/lowmem.xml:ro
  # 这份文件决定 max_server_memory_usage 与各级缓存水位，是"查询不炸服务器内存"的前提。
  # 虽然它在 Git 里（学生 clone 就能拿到），但包与仓库版本一旦漂移，学生机器上就会
  # 退回旧配置，主办方结论接口重新变成 500。随包再带一份，用 overlay 锁死版本。
  $lowmem = Join-Path $Repo "deploy\clickhouse\lowmem.d\lowmem.xml"
  if (Test-Path $lowmem) {
    New-Item -ItemType Directory -Force -Path (Join-Path $overlay "deploy\clickhouse\lowmem.d") | Out-Null
    Copy-Item $lowmem (Join-Path $overlay "deploy\clickhouse\lowmem.d\lowmem.xml") -Force
  } else {
    Say "WARNING: repo has no deploy/clickhouse/lowmem.d/lowmem.xml; the bundle will not pin the ClickHouse memory limits"
  }

  # MCP 网关配置：自 2026-11-22 起这两个文件已随仓库分发，
  # 但编排挂载的仍是工作区路径（./mcp.json、./configs/mcp_servers.json），照旧拷贝进 overlay。
  # 路径缺失时 Docker 会把它建成空目录挂进容器，网关配置就读不到。
  # 随包分发，学生拿到就能连上 MCP 网关，不用再手工配。
  $mcpJson = Join-Path $Repo "mcp.json"
  if (Test-Path $mcpJson) {
    Copy-Item $mcpJson (Join-Path $overlay "mcp.json") -Force
  } else {
    Say "WARNING: repo has no mcp.json; the bundle will not carry MCP gateway config"
  }
  $mcpCfg = Join-Path $Repo "configs\mcp_servers.json"
  if (Test-Path $mcpCfg) {
    New-Item -ItemType Directory -Force -Path (Join-Path $overlay "configs") | Out-Null
    Copy-Item $mcpCfg (Join-Path $overlay "configs\mcp_servers.json") -Force
  } else {
    Say "WARNING: repo has no configs/mcp_servers.json; the bundle will not carry MCP gateway config"
  }

  # 主办方只读源库 quartDB/ 有 2.3GB SQLite 与研报语料，不进离线包（另行交付）。
  # 但编排挂载 ./quartDB:/data/gyzq:ro，路径缺失 Docker 会建成空目录。
  # 这里只放已入库脚本与说明文档，让挂载点成立；运行期读的是已落库的 MySQL/ClickHouse，
  # 源库只在重新导入时才需要。
  $gzq = Join-Path $Repo "quartDB"
  if (Test-Path $gzq) {
    $gzqDst = Join-Path $overlay "quartDB"
    New-Item -ItemType Directory -Force -Path $gzqDst | Out-Null
    Copy-Item (Join-Path $gzq "*.md") $gzqDst -Force
    if (Test-Path (Join-Path $gzq "_etl")) {
      & robocopy (Join-Path $gzq "_etl") (Join-Path $gzqDst "_etl") /E /NFL /NDL /NJH /NJS /NC /NS /NP | Out-Null
      if ($LASTEXITCODE -ge 8) { Fail "robocopy quartDB/_etl failed (exit $LASTEXITCODE)" }
    }
  }
}

# 读 tar 里的 OCI index.json，取镜像的 manifest 摘要。
# 用来判断包里的 tar 是否还等于本机镜像。文件存在不代表内容是新的，
# 只按文件存在跳过会让重建过的镜像被旧 tar 顶掉，而且 manifest 照样算得通。
function Get-TarImageDigest([string]$tarPath) {
  if (-not (Get-Command tar -ErrorAction SilentlyContinue)) { return "" }
  $old = $ErrorActionPreference
  $ErrorActionPreference = "Continue"
  $out = & tar -xOf $tarPath index.json 2>&1 | Out-String
  $ErrorActionPreference = $old
  $line = ($out -split "`r?`n" | Where-Object { $_.Trim().StartsWith("{") } | Select-Object -First 1)
  if (-not $line) { return "" }
  try {
    $idx = $line | ConvertFrom-Json
    return (($idx.manifests[0].digest) -replace "^sha256:", "")
  } catch {
    return ""
  }
}

function Get-LocalImageDigest([string]$img) {
  $old = $ErrorActionPreference
  $ErrorActionPreference = "Continue"
  $out = & docker image inspect $img --format "{{.Id}}" 2>&1 | Out-String
  $ErrorActionPreference = $old
  # 输出形如 sha256:294b683cb724...，前缀要去掉再比
  $m = [regex]::Match($out, 'sha256:([0-9a-f]{32,})')
  if (-not $m.Success) { return "" }
  return $m.Groups[1].Value
}

function Export-Volumes {
  foreach ($vol in $volumes) {
    docker volume inspect $vol 1>$null 2>$null
    Assert-DockerOk $LASTEXITCODE "volume inspect $vol"
  }
  $volDir = Join-Path $Dest "volumes"
  $volMount = ($volDir -replace '\\', '/')
  $stopped = $false
  try {
    Say "Stopping compose for a consistent volume snapshot..."
    docker compose stop
    Assert-DockerOk $LASTEXITCODE "docker compose stop"
    $stopped = $true
    foreach ($vol in $volumes) {
      $tgzName = "$vol.tgz"
      $final = Join-Path $volDir $tgzName
      $partial = "$final.partial"
      if (Test-Path $partial) { Remove-Item $partial -Force }
      Say "Archiving $vol"
      docker run --rm -v "${vol}:/volume:ro" -v "${volMount}:/backup" alpine:latest tar czf "/backup/$tgzName.partial" -C /volume .
      Assert-DockerOk $LASTEXITCODE "archive $vol"
      if (Test-Path $final) { Remove-Item $final -Force }
      Move-Item $partial $final
      Say ("Archived {0} ({1:N1} MB)" -f $vol, ((Get-Item $final).Length / 1MB))
    }
  }
  finally {
    if ($stopped) {
      Say "Starting compose again..."
      docker compose start
      if ($LASTEXITCODE -ne 0) {
        Write-Warning "docker compose start failed (exit $LASTEXITCODE). Start it manually from the repo root."
      }
    }
  }
  Say "VOLUMES_DONE"
}

function Export-Images {
  foreach ($img in $images) {
    docker image inspect $img 1>$null 2>$null
    Assert-DockerOk $LASTEXITCODE "image inspect $img"
  }
  $imgDir = Join-Path $Dest "images"
  New-Item -ItemType Directory -Force -Path $imgDir | Out-Null
  foreach ($img in $images) {
    $final = Join-Path $imgDir (Image-TarName $img)
    if ((Test-Path $final) -and (Get-Item $final).Length -gt 0) {
      # 只有包里的 tar 和本机镜像确实是同一个，才跳过。
      # 只看文件是否存在的话，重建过的镜像会被旧 tar 顶掉，而 manifest 照样算得通。
      $tarDigest = Get-TarImageDigest $final
      $localDigest = Get-LocalImageDigest $img
      if ($tarDigest -and $localDigest -and $tarDigest -eq $localDigest) {
        Say ("Skip existing {0} ({1:N1} MB, same image)" -f $img, ((Get-Item $final).Length / 1MB))
        continue
      }
      if (-not $tarDigest -or -not $localDigest) {
        Say ("Re-saving {0} (cannot compare digests; treating as stale)" -f $img)
      } else {
        Say ("Re-saving {0} (image changed since the last publish)" -f $img)
      }
    }
    $partial = "$final.partial"
    if (Test-Path $partial) { Remove-Item $partial -Force }
    Say "Saving $img"
    docker save -o $partial $img
    Assert-DockerOk $LASTEXITCODE "docker save $img"
    if (Test-Path $final) { Remove-Item $final -Force }
    Move-Item $partial $final
    Say ("Saved {0} ({1:N1} MB)" -f $img, ((Get-Item $final).Length / 1MB))
  }
  Say "IMAGES_DONE"
}

function Write-Manifest {
  $archives = @()
  foreach ($img in $images) {
    $name = Image-TarName $img
    $path = Join-Path $Dest "images\$name"
    if (-not (Test-Path $path)) { Fail "Missing image archive $name" }
    Say "Hashing $name"
    $archives += [ordered]@{
      file = "images/$name"
      bytes = (Get-Item $path).Length
      sha256 = (Get-FileHash $path -Algorithm SHA256).Hash.ToLower()
      image = $img
    }
  }
  foreach ($vol in $volumes) {
    $name = "$vol.tgz"
    $path = Join-Path $Dest "volumes\$name"
    if (-not (Test-Path $path)) { Fail "Missing volume archive $name" }
    Say "Hashing $name"
    $archives += [ordered]@{
      file = "volumes/$name"
      bytes = (Get-Item $path).Length
      sha256 = (Get-FileHash $path -Algorithm SHA256).Hash.ToLower()
      volume = $vol
    }
  }
  $manifest = [ordered]@{
    created = (Get-Date).ToString("yyyy-MM-ddTHH:mm:ssK")
    engine_arch = "x86_64"
    platform = "linux/amd64"
    compose_project = "fintech-regime"
    images = $images
    volumes = $volumes
    archives = $archives
  }
  $manifestPath = Join-Path $Dest "manifest.json"
  ($manifest | ConvertTo-Json -Depth 6) | Set-Content -Path $manifestPath -Encoding UTF8
  $bytes = (Get-ChildItem $Dest -Recurse -File | Measure-Object Length -Sum).Sum
  Say ("Bundle ready: {0}  ({1:N2} GB)" -f $Dest, ($bytes / 1GB))
  Say "FINISH_DONE"
}

Ensure-Engine
if ($Stage -eq "volumes" -or $Stage -eq "all") {
  Copy-BundleFiles
  Export-Volumes
}
if ($Stage -eq "images" -or $Stage -eq "all") {
  Export-Images
}
if ($Stage -eq "finish" -or $Stage -eq "all") {
  Write-Manifest
}
