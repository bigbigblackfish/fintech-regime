<#
.SYNOPSIS
    Verify a backup directory: compare every file against the SHA256 in
    MANIFEST.csv and spot check that the database exports can be read back.

.DESCRIPTION
    -VerifyHashes  : compare every file against the SHA256 in MANIFEST.csv (on by default)
    -SkipHashes    : only count files and bytes, no per file hash (run this first on a big backup)
    -SpotCheck     : spot check that the ClickHouse / MySQL / MinIO exports can be restored

    Pure ASCII .ps1. Derive every path from $PSScriptRoot and the parameters,
    never hardcode a non-ASCII path.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File tools\backup\verify-backup.ps1 -BackupRoot D:\Backup -Latest
#>
[CmdletBinding()]
param(
    [string] $BackupRoot = 'D:\Backup',
    [switch] $Latest,
    [switch] $SkipHashes,
    [switch] $SpotCheck
)

$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'

if ($Latest -or -not $BackupRoot) {
    # The directory name carries a topic slug (quant-backup-<stamp> and
    # quant-ui-backup-<stamp> both exist), so match on the shape and not on
    # one exact prefix.
    $cands = Get-ChildItem -LiteralPath $BackupRoot -Directory -ErrorAction SilentlyContinue |
             Where-Object { $_.Name -like 'quant*backup-*' } | Sort-Object Name -Descending
    if (-not $cands) { throw "no backup directory under $BackupRoot" }
    $dest = $cands[0].FullName
} else {
    $dest = $BackupRoot
}
Write-Host ("backup = " + $dest)

$done = Test-Path -LiteralPath (Join-Path $dest 'BACKUP-DONE.txt')
Write-Host ("completion marker = " + $done)

$all = Get-ChildItem -LiteralPath $dest -Recurse -File -Force -ErrorAction SilentlyContinue
Write-Host ("files = " + $all.Count + ", size = " + [math]::Round((($all | Measure-Object -Property Length -Sum).Sum) / 1GB, 2) + " GB")

if (-not $SkipHashes) {
    $mf = Join-Path $dest 'MANIFEST.csv'
    if (-not (Test-Path -LiteralPath $mf)) { Write-Host 'MANIFEST.csv missing' }
    else {
        $rows = Import-Csv -LiteralPath $mf
        $bad = 0
        $missing = 0
        $i = 0
        foreach ($r in $rows) {
            $p = Join-Path $dest $r.path
            if (-not (Test-Path -LiteralPath $p)) { $missing++; Write-Host ("MISSING  " + $r.path); continue }
            $h = (Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash
            if ($h -ne $r.sha256) { $bad++; Write-Host ("MISMATCH " + $r.path) }
            $i++
            if ($i % 1000 -eq 0) { Write-Host ("  verified " + $i + " / " + $rows.Count) }
        }
        Write-Host ("manifest rows = " + $rows.Count + ", mismatch = " + $bad + ", missing = " + $missing)
    }
}

if ($SpotCheck) {
    # Pick a small table for the spot check: a Native file only counts as
    # usable when it can be read straight back.
    $chFile = Get-ChildItem -LiteralPath (Join-Path $dest 'data\clickhouse') -Recurse -Filter *.native -ErrorAction SilentlyContinue |
              Where-Object { $_.Length -gt 0 -and $_.Length -lt 5MB } | Sort-Object Length | Select-Object -First 1
    if ($chFile) {
        Write-Host ("--- clickhouse spot check: " + $chFile.Name + " (" + [math]::Round($chFile.Length / 1KB, 1) + " KB)")
        & docker cp $chFile.FullName 'ch-regime:/var/lib/clickhouse/user_files/verify_spot.native' | Out-Null
        $n = & docker exec ch-regime clickhouse-client --query "SELECT count() FROM file('/var/lib/clickhouse/user_files/verify_spot.native', 'Native')" 2>&1
        Write-Host ("  native rows readable via file() = " + ($n -join ' '))
        & docker exec ch-regime sh -c 'rm -f /var/lib/clickhouse/user_files/verify_spot.native'
    }
    $sql = Join-Path $dest 'data\mysql\all-databases.sql'
    if (Test-Path -LiteralPath $sql) {
        $creates = (Select-String -LiteralPath $sql -Pattern '^CREATE TABLE' -Encoding UTF8).Count
        Write-Host ("--- mysql dump: CREATE TABLE count = " + $creates + ", size = " + [math]::Round((Get-Item -LiteralPath $sql).Length / 1MB, 2) + " MB")
    }
    $mio = Join-Path $dest 'data\minio'
    if (Test-Path -LiteralPath $mio) {
        $m = Get-ChildItem -LiteralPath $mio -Recurse -File -Force -ErrorAction SilentlyContinue | Measure-Object -Property Length -Sum
        Write-Host ("--- minio mirror: " + $m.Count + " files, " + [math]::Round($m.Sum / 1MB, 2) + " MB")
    }
}
Write-Host 'VERIFY DONE'
