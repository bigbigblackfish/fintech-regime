<#
.SYNOPSIS
    Full backup: workspace snapshot + git history + MySQL / ClickHouse / MinIO export.

.DESCRIPTION
    Output layout:
        <BackupRoot>/quant-backup-<yyyy-MM-dd-HHmm>/
            source/     full workspace snapshot (regenerable dirs excluded)
            git/        git bundle + uncommitted patch
            data/       mysql / clickhouse / minio / runtime-inventory
            MANIFEST.csv, README.md, logs/backup.log

    This script must stay pure ASCII. Windows PowerShell 5.1 parses a BOM-less
    UTF-8 file as GBK, and a non-ASCII literal silently sends the script off
    the rails. Derive every path from $PSScriptRoot and never hardcode a
    non-ASCII path.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File tools\backup\backup-all.ps1
    powershell -ExecutionPolicy Bypass -File tools\backup\backup-all.ps1 -BackupRoot D:\Backup -SkipData
#>
[CmdletBinding()]
param(
    [string] $SourceRoot = '',
    [string] $BackupRoot = 'D:\Backup',
    [switch] $SkipData
)

$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'

$here = Split-Path -Parent $PSScriptRoot
$root = if ($SourceRoot) { $SourceRoot } else { Split-Path -Parent $here }
if (-not (Test-Path -LiteralPath $root)) { throw "SourceRoot not found: $root" }

$stamp = Get-Date -Format 'yyyy-MM-dd-HHmm'
$dest = Join-Path $BackupRoot ("quant-backup-" + $stamp)
$srcDir = Join-Path $dest 'source'
$dataDir = Join-Path $dest 'data'
$gitDir = Join-Path $dest 'git'
$logDir = Join-Path $dest 'logs'
$logFile = Join-Path $logDir 'backup.log'

New-Item -ItemType Directory -Force -Path $dest, $srcDir, $dataDir, $gitDir, $logDir | Out-Null

$script:fail = 0
function Log($m) {
    $line = ("[{0}] {1}" -f (Get-Date -Format 'HH:mm:ss'), $m)
    Write-Host $line
    Add-Content -LiteralPath $logFile -Value $line -Encoding UTF8
}
function Step($name, $block) {
    Log ("START " + $name)
    try { & $block; Log ("DONE  " + $name) }
    catch { $script:fail++; Log ("FAIL  " + $name + " :: " + $_.Exception.Message) }
}

Log ("backup root = " + $dest)
Log ("workspace   = " + $root)
Log ("host        = " + $env:COMPUTERNAME)

# ------------------------------------------------------------------ 1. MySQL
if (-not $SkipData) {
Step 'mysql-dump' {
    $out = Join-Path $dataDir 'mysql'
    New-Item -ItemType Directory -Force -Path $out | Out-Null
    & docker exec mysql-regime sh -c 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysqldump -u root --all-databases --single-transaction --routines --events --triggers --hex-blob --set-gtid-purged=OFF --default-character-set=utf8mb4 --no-tablespaces > /tmp/regime_all.sql 2>/tmp/regime_all.err'
    if ($LASTEXITCODE -ne 0) { throw "mysqldump exit=$LASTEXITCODE" }
    & docker cp 'mysql-regime:/tmp/regime_all.sql' (Join-Path $out 'all-databases.sql') | Out-Null
    & docker cp 'mysql-regime:/tmp/regime_all.err' (Join-Path $out 'mysqldump.stderr.txt') | Out-Null
    $f = Join-Path $out 'all-databases.sql'
    if (-not (Test-Path -LiteralPath $f)) { throw 'dump file missing after docker cp' }
    $head = Get-Content -LiteralPath $f -TotalCount 40 -Encoding UTF8
    if (-not ($head -match 'CREATE DATABASE')) { throw 'dump does not look like a mysqldump output' }
    Log ("mysql dump = " + [math]::Round((Get-Item -LiteralPath $f).Length / 1MB, 2) + " MB")
}

# ----------------------------------------------------------- 2. ClickHouse
Step 'clickhouse-dump' {
    $out = Join-Path $dataDir 'clickhouse'
    New-Item -ItemType Directory -Force -Path $out | Out-Null
    $tables = & docker exec ch-regime clickhouse-client --query "SELECT concat(database,'.',name) FROM system.tables WHERE database NOT IN ('system','INFORMATION_SCHEMA','information_schema') ORDER BY database, name"
    $tables = @($tables | Where-Object { $_ -and $_.Trim() })
    Log ("clickhouse tables = " + $tables.Count)
    $ddl = New-Object System.Collections.Generic.List[string]
    foreach ($t in $tables) {
        $db = $t.Split('.')[0]
        $tb = $t.Split('.')[1]
        $dir = Join-Path $out $db
        New-Item -ItemType Directory -Force -Path $dir | Out-Null
        $remote = "backup/$t.native"
        & docker exec ch-regime clickhouse-client --query "INSERT INTO TABLE FUNCTION file('$remote', 'Native') SELECT * FROM $t"
        if ($LASTEXITCODE -ne 0) { Log ("  ch export failed: " + $t); $script:fail++; continue }
        & docker cp ("ch-regime:/var/lib/clickhouse/user_files/" + $remote) (Join-Path $dir ($tb + '.native')) | Out-Null
        $local = Join-Path $dir ($tb + '.native')
        if (-not (Test-Path -LiteralPath $local)) { Log ("  ch cp missing: " + $t); $script:fail++; continue }
        $raw = & docker exec ch-regime clickhouse-client --query "SELECT create_table_query FROM system.tables WHERE database='$db' AND name='$tb' FORMAT TSVRaw"
        if ($raw) {
            $ddl.Add('DROP TABLE IF EXISTS ' + $t + ';')
            $ddl.Add((($raw -join '').Replace("\'", "'")) + ';')
        }
        Log ("  " + $t + " = " + [math]::Round((Get-Item -LiteralPath $local).Length / 1KB, 1) + " KB")
        & docker exec ch-regime sh -c "rm -f /var/lib/clickhouse/user_files/$remote" 2>$null
    }
    $ddlFile = Join-Path $out 'schema.sql'
    [System.IO.File]::WriteAllLines($ddlFile, $ddl, (New-Object System.Text.UTF8Encoding($false)))
    Log ("clickhouse schema.sql = " + $ddl.Count + " statements")
}

# ---------------------------------------------------------------- 3. MinIO
Step 'minio-mirror' {
    $out = Join-Path $dataDir 'minio'
    New-Item -ItemType Directory -Force -Path $out | Out-Null
    & docker exec minio-regime sh -c 'mc alias set l http://127.0.0.1:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" --api S3v4 >/dev/null 2>&1; rm -rf /tmp/mio; mkdir -p /tmp/mio; mc mirror --overwrite --quiet l/regime-raw /tmp/mio/regime-raw; mc mirror --overwrite --quiet l/regime-artifacts /tmp/mio/regime-artifacts; ls -1 /tmp/mio'
    if ($LASTEXITCODE -ne 0) { throw "mc mirror exit=$LASTEXITCODE" }
    & docker cp 'minio-regime:/tmp/mio/regime-raw' (Join-Path $out 'regime-raw') | Out-Null
    & docker cp 'minio-regime:/tmp/mio/regime-artifacts' (Join-Path $out 'regime-artifacts') | Out-Null
    $m = Get-ChildItem -LiteralPath $out -Recurse -File -Force -ErrorAction SilentlyContinue | Measure-Object -Property Length -Sum
    Log ("minio copied = " + $m.Count + " files, " + [math]::Round($m.Sum / 1MB, 2) + " MB")
    if ($m.Count -lt 1) { throw 'minio mirror produced nothing' }
}

# ------------------------------------------------------- 4. runtime inventory
Step 'runtime-inventory' {
    $sb = New-Object System.Text.StringBuilder
    [void]$sb.AppendLine("=== docker ps -a ===")
    [void]$sb.AppendLine((& docker ps -a --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Ports}}' | Out-String))
    [void]$sb.AppendLine("=== docker volume ls ===")
    [void]$sb.AppendLine((& docker volume ls --format '{{.Name}}' | Out-String))
    [void]$sb.AppendLine("=== docker images ===")
    [void]$sb.AppendLine((& docker images --format 'table {{.Repository}}\t{{.Tag}}\t{{.ID}}\t{{.Size}}' | Out-String))
    [void]$sb.AppendLine("=== host os ===")
    [void]$sb.AppendLine((& cmd.exe /c 'ver' | Out-String))
    [void]$sb.AppendLine("=== git state ===")
    [void]$sb.AppendLine((& git -C $root log --oneline -5 | Out-String))
    [void]$sb.AppendLine((& git -C $root status --short | Out-String))
    [void]$sb.AppendLine("=== compose config (contains secrets) ===")
    [void]$sb.AppendLine((& docker compose -f (Join-Path $root 'docker-compose.yml') config 2>&1 | Out-String))
    [System.IO.File]::WriteAllText((Join-Path $dataDir 'runtime-inventory.txt'), $sb.ToString(), (New-Object System.Text.UTF8Encoding($false)))
    Log 'runtime-inventory.txt written'
}
}

# ------------------------------------------------------------- 5. git bundle
Step 'git-bundle' {
    & git -C $root bundle create (Join-Path $gitDir 'workspace.bundle') --all
    if ($LASTEXITCODE -ne 0) { throw "git bundle exit=$LASTEXITCODE" }
    & git -C $root diff HEAD | Out-File -LiteralPath (Join-Path $gitDir 'uncommitted.patch') -Encoding utf8
    & git -C $root status --short | Out-File -LiteralPath (Join-Path $gitDir 'status.txt') -Encoding utf8
    & git -C $root log --oneline -100 | Out-File -LiteralPath (Join-Path $gitDir 'recent-commits.txt') -Encoding utf8
    Log ("git bundle = " + [math]::Round((Get-Item -LiteralPath (Join-Path $gitDir 'workspace.bundle')).Length / 1MB, 2) + " MB")
}

# -------------------------------------------------------- 6. workspace source
Step 'workspace-copy' {
    $excl = @('.venv-test', '.pytest_cache', '__pycache__', 'node_modules')
    $files = Get-ChildItem -LiteralPath $root -Recurse -File -Force -ErrorAction SilentlyContinue |
             Where-Object {
                 $p = $_.FullName
                 $skip = $false
                 foreach ($e in $excl) { if ($p -like ('*\' + $e + '\*')) { $skip = $true; break } }
                 -not $skip
             }
    Log ("source files = " + $files.Count + ", " + [math]::Round((($files | Measure-Object -Property Length -Sum).Sum) / 1GB, 2) + " GB")
    $i = 0
    foreach ($f in $files) {
        $rel = $f.FullName.Substring($root.Length).TrimStart('\')
        $target = Join-Path $srcDir $rel
        $tdir = Split-Path -Parent $target
        if (-not (Test-Path -LiteralPath $tdir)) { New-Item -ItemType Directory -Force -Path $tdir | Out-Null }
        Copy-Item -LiteralPath $f.FullName -Destination $target -Force
        $i++
        if ($i % 500 -eq 0) { Log ("  copied " + $i + " / " + $files.Count) }
    }
    Log ("source copied = " + $i + " files")
}

# --------------------------------------------------------------- 7. manifest
Step 'manifest' {
    $rows = New-Object System.Collections.Generic.List[string]
    $rows.Add('path,size_bytes,last_write_utc,sha256')
    $all = Get-ChildItem -LiteralPath $dest -Recurse -File -Force -ErrorAction SilentlyContinue |
           Where-Object { $_.FullName -notlike ($logFile + '*') -and $_.Name -ne 'MANIFEST.csv' -and $_.Name -ne 'README.md' }
    $i = 0
    foreach ($f in $all) {
        $rel = $f.FullName.Substring($dest.Length).TrimStart('\')
        $hash = ''
        try { $hash = (Get-FileHash -LiteralPath $f.FullName -Algorithm SHA256).Hash } catch { $hash = 'ERR' }
        $rows.Add(('"{0}",{1},"{2}",{3}' -f $rel.Replace('"', '""'), $f.Length, $f.LastWriteTimeUtc.ToString('yyyy-MM-ddTHH:mm:ssZ'), $hash))
        $i++
        if ($i % 1000 -eq 0) { Log ("  hashed " + $i + " / " + $all.Count) }
    }
    [System.IO.File]::WriteAllLines((Join-Path $dest 'MANIFEST.csv'), $rows, (New-Object System.Text.UTF8Encoding($true)))
    Log ("manifest rows = " + $rows.Count)
}

$tot = Get-ChildItem -LiteralPath $dest -Recurse -File -Force -ErrorAction SilentlyContinue | Measure-Object -Property Length -Sum
Log ("BACKUP COMPLETE: " + $dest)
Log ("files = " + $tot.Count + ", size = " + [math]::Round($tot.Sum / 1GB, 2) + " GB")
Log ("step failures = " + $script:fail)
Set-Content -LiteralPath (Join-Path $dest 'BACKUP-DONE.txt') -Value ("done " + (Get-Date -Format 's')) -Encoding ASCII
Write-Output $dest
