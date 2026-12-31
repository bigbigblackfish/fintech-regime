<#
.SYNOPSIS
    Shadow-stack prepare: copy backup source/ to an isolated restore dir and
    generate the compose override that remaps the named volumes.

.DESCRIPTION
    Outputs:
        <RestoreRoot>\quant\                          restored workspace copy
        <RestoreRoot>\quant\restore-test.override.yml  isolation override

    Why copy instead of running the stack straight from the backup directory:
    docker-compose.yml mounts `.:/workspace:rw` into ingestion-worker, and
    data-svc mounts configs/crossasset_targets.json as rw. Bringing the stack
    up inside the backup directory would write into the backup itself.

    The override only remaps the named volumes. Container names, published
    ports, service names and networks stay exactly as the real deployment, so
    the test answers "can this be brought up the real way".

    NOTE: this file must stay pure ASCII (no BOM). Windows PowerShell 5.1
    parses BOM-less UTF-8 as GBK, and mangled Chinese comments break parsing
    in ways that point at the wrong line.
#>
[CmdletBinding()]
param(
    [string] $BackupRoot = 'D:\Backup\quant-ui-backup-2026-11-02-2324',
    [string] $RestoreRoot = 'D:\RestoreTest'
)

$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'

$src = Join-Path $BackupRoot 'source'
$dest = Join-Path $RestoreRoot 'quant'
if (-not (Test-Path -LiteralPath $src)) { throw "backup source not found: $src" }

Write-Host ("copying " + $src + " -> " + $dest)
New-Item -ItemType Directory -Force -Path $dest | Out-Null

$files = @(Get-ChildItem -LiteralPath $src -Recurse -File -Force -ErrorAction SilentlyContinue)
$bytes = ($files | Measure-Object -Property Length -Sum).Sum
Write-Host ("files = " + $files.Count + ", size = " + [math]::Round($bytes / 1GB, 2) + " GB")

$i = 0
foreach ($f in $files) {
    $rel = $f.FullName.Substring($src.Length).TrimStart('\')
    $target = Join-Path $dest $rel
    $tdir = Split-Path -Parent $target
    if (-not (Test-Path -LiteralPath $tdir)) { New-Item -ItemType Directory -Force -Path $tdir | Out-Null }
    Copy-Item -LiteralPath $f.FullName -Destination $target -Force
    $i++
    if ($i % 1000 -eq 0) { Write-Host ("  copied " + $i + " / " + $files.Count) }
}
Write-Host ("copied " + $i + " files")

# Isolation override: named volumes only.
# compose merges service.volumes by the container-side mount target, so an
# override entry with the same target replaces the original.
$override = @'
# Shadow-stack isolation override
# Only named volumes are remapped. Container names / ports / service names /
# networks stay identical to the real deployment.
services:
  clickhouse:
    volumes:
      - ch-data-restore:/var/lib/clickhouse
  mysql:
    volumes:
      - mysql-data-restore:/var/lib/mysql
  minio:
    volumes:
      - minio-data-v2-restore:/data
  kafka:
    volumes:
      - kafka-data-restore:/var/lib/kafka/data
  flink-jobmanager:
    volumes:
      - flink-checkpoints-restore:/tmp/checkpoints
      - flink-savepoints-restore:/tmp/savepoints
  flink-taskmanager:
    volumes:
      - flink-checkpoints-restore:/tmp/checkpoints
      - flink-savepoints-restore:/tmp/savepoints

volumes:
  ch-data-restore:
  mysql-data-restore:
  kafka-data-restore:
  minio-data-v2-restore:
  flink-checkpoints-restore:
  flink-savepoints-restore:
'@
$overridePath = Join-Path $dest 'restore-test.override.yml'
[System.IO.File]::WriteAllText($overridePath, $override, (New-Object System.Text.UTF8Encoding($false)))
Write-Host ("override written: " + $overridePath)

# Parse check: compose must be able to merge both files.
Push-Location $dest
& docker compose -p restore-test -f docker-compose.yml -f restore-test.override.yml config --services 2>&1 | ForEach-Object { Write-Host ("  svc: " + $_) }
$cfgRc = $LASTEXITCODE
Pop-Location
Write-Host ("compose config exit = " + $cfgRc)
Write-Host 'PREPARE DONE'
