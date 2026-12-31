<#
.SYNOPSIS
    Restore a full backup into a fresh machine and verify it table by table.

.DESCRIPTION
    Runs the whole recovery path in the order a real disaster would force:

      1. code     - copy source/ into the target workspace
      2. deps     - npm ci for services/web (node_modules is not backed up)
      3. stack    - docker compose up -d and wait for the health checks
      4. mysql    - all-databases.sql back into the running server
      5. ch-schema- schema.sql (databases + tables)
      6. ch-data  - one .native per table, sliced INSERT
      7. ch-verify- per table row count + checksum against the backup
      8. minio    - bucket mirror upload
      9. worker   - ingestion-worker is started again at the very end

    Every file is moved into the container with `docker cp` and applied inside
    the container, so no shell quoting and no byte stream passes through the
    host shell. That keeps UTF-8 and binary payloads intact.

    The ingestion worker is stopped before the data is written and stays
    stopped until the end: it runs live ETL and rewrites tables, which would
    make the verification compare against a moving target.

    Pure ASCII, no BOM (Windows PowerShell 5.1 parses BOM-less UTF-8 as GBK
    and silently corrupts the script when a comment holds a non-ASCII byte).

.PARAMETER BackupRoot
    Backup directory produced by tools/backup/backup-all.ps1.

.PARAMETER Workspace
    Target directory for the restored code. Defaults to the repository root
    this script lives in.

.PARAMETER ContainerSuffix
    Suffix of the container names. Use '' for the real deployment names.

.PARAMETER OnlyTables
    Comma separated "db.table" list to limit the run to. Empty means all.

.PARAMETER ComposeFiles
    Extra compose files passed to `docker compose -f`, comma separated.
    Used for a shadow stack that must not touch the production volumes.

.PARAMETER NpmRegistry
    npm registry used for `npm ci`. The public registry is unreachable from
    some networks; the default is a mirror that is.

.PARAMETER SkipCode
    Do not copy source/ into the workspace.

.PARAMETER SkipDeps
    Do not run npm ci.

.PARAMETER SkipStack
    Do not run docker compose up (use an already running stack).

.PARAMETER SkipMySQL
.PARAMETER SkipClickHouse
.PARAMETER SkipMinIO
    Skip one of the three data sources.

.PARAMETER KeepWorkerRunning
    Do not stop the ingestion worker. Only sensible on a stack that is not
    supposed to run ETL.

.PARAMETER VerifyOnly
    Only re-verify the running stack against the backup. Nothing is copied,
    installed, started or written; the data is left as it is. Use it to check
    a restore that was interrupted, or to confirm a stack is still faithful to
    the backup.

.PARAMETER ReportDir
    Directory for verify-report.csv. Defaults to <workspace>\restore-report.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File tools\backup\restore-from-backup.ps1 `
      -BackupRoot D:\Backup\quant-ui-backup-2026-11-02-2324 `
      -Workspace D:\RestoreTest\quant
#>
[CmdletBinding()]
param(
    [string] $BackupRoot = 'D:\Backup\quant-ui-backup-2026-11-02-2324',
    [string] $Workspace = '',
    [string] $ContainerSuffix = '',
    [string] $OnlyTables = '',
    [string] $ComposeFiles = '',
    [string] $NpmRegistry = 'https://registry.npmmirror.com',
    [string] $ReportDir = '',
    [switch] $SkipCode,
    [switch] $SkipDeps,
    [switch] $SkipStack,
    [switch] $SkipMySQL,
    [switch] $SkipClickHouse,
    [switch] $SkipMinIO,
    [switch] $KeepWorkerRunning,
    [switch] $VerifyOnly
)

$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'

if (-not $Workspace) { $Workspace = Split-Path -Parent (Split-Path -Parent $PSScriptRoot) }
if (-not $ReportDir) { $ReportDir = Join-Path $Workspace 'restore-report' }

$only = @()
if ($OnlyTables) { $only = $OnlyTables.Split(',') | ForEach-Object { $_.Trim() } | Where-Object { $_ } }

# VerifyOnly narrows the run down to the verification step. The ingestion
# worker is still paused, because it rewrites tables and would make the
# comparison hit a moving target.
$skipInsert = $false
if ($VerifyOnly) {
    $SkipCode = $true; $SkipDeps = $true; $SkipStack = $true
    $SkipMySQL = $true; $SkipMinIO = $true
    $skipInsert = $true
}

$ch = 'ch-regime' + $ContainerSuffix
$my = 'mysql-regime' + $ContainerSuffix
$mi = 'minio-regime' + $ContainerSuffix
$wk = 'ingestion-worker'
$tmp = Join-Path $env:TEMP ('restore-' + [Guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Force -Path $tmp | Out-Null

$script:fail = 0
function Log($m) { Write-Host ("[{0}] {1}" -f (Get-Date -Format 'HH:mm:ss'), $m) }
function Step($name, $block) {
    Log ("START " + $name)
    try { & $block; Log ("DONE  " + $name) }
    catch { $script:fail++; Log ("FAIL  " + $name + " :: " + $_.Exception.Message) }
}

Log ("backup   = " + $BackupRoot)
Log ("workspace= " + $Workspace)
Log ("target   = " + $ch + " / " + $my + " / " + $mi)
if ($only.Count -gt 0) { Log ("only     = " + ($only -join ', ')) }

# --------------------------------------------------------------- compose
# Build the `docker compose` argument list once. Extra -f files come first so
# the base file stays the project definition.
$composeArgs = @()
if ($ComposeFiles) {
    foreach ($f in $ComposeFiles.Split(',')) {
        $f = $f.Trim()
        if ($f) { $composeArgs += @('-f', $f) }
    }
}
$composeArgs += @('-f', (Join-Path $Workspace 'docker-compose.yml'))

function ComposeExec($argsList) {
    & docker compose @composeArgs @argsList
}

# ------------------------------------------------------------- 1. code
if (-not $SkipCode) {
    Step 'code-restore' {
        $src = Join-Path $BackupRoot 'source'
        if (-not (Test-Path -LiteralPath $src)) { throw "source/ not found: $src" }
        New-Item -ItemType Directory -Force -Path $Workspace | Out-Null
        # /XD drops the directories that are regenerable and would only slow
        # the copy down. The backup already excluded them, this is a safety
        # net for a workspace that was used before the restore.
        $args = @($src, $Workspace, '/E', '/R:1', '/W:1', '/NFL', '/NDL', '/NJH', '/NJS',
                  '/XD', 'node_modules', '.venv-test', '.pytest_cache', '__pycache__')
        $rc = Start-Process -FilePath 'robocopy.exe' -ArgumentList $args -Wait -PassThru -NoNewWindow
        # robocopy uses 0-7 for success, >=8 for failure.
        if ($rc.ExitCode -ge 8) { throw "robocopy exit=$($rc.ExitCode)" }
        Log ("copied, robocopy exit=" + $rc.ExitCode)
    }
}

# ------------------------------------------------------------- 2. deps
# node_modules is deliberately not part of the backup: it is large and fully
# regenerable from package-lock.json. A restore therefore has to install it,
# and that step needs a registry this machine may not reach directly.
if (-not $SkipDeps) {
    Step 'web-deps' {
        $web = Join-Path $Workspace 'services\web'
        if (-not (Test-Path -LiteralPath (Join-Path $web 'package.json'))) {
            Log "no services/web/package.json, skipping"
            return
        }
        Push-Location $web
        try {
            & npm ci --registry $NpmRegistry --no-audit --no-fund 2>&1 |
                Select-Object -Last 6 | ForEach-Object { Log ("  " + $_) }
            if ($LASTEXITCODE -ne 0) { throw "npm ci exit=$LASTEXITCODE" }
        } finally { Pop-Location }
    }
}

# ------------------------------------------------------------ 3. stack
if (-not $SkipStack) {
    Step 'stack-up' {
        Push-Location $Workspace
        try {
            ComposeExec @('up', '-d') 2>&1 | Select-Object -Last 6 | ForEach-Object { Log ("  " + $_) }
            if ($LASTEXITCODE -ne 0) { throw "compose up exit=$LASTEXITCODE" }
        } finally { Pop-Location }
    }
    Step 'stack-health' {
        $names = @('mysql-regime', 'ch-regime', 'kafka-regime', 'redis-regime', 'minio-regime',
                   'data-svc', 'feature-svc', 'alert-svc', 'compliance-svc', 'web-regime')
        $deadline = (Get-Date).AddMinutes(6)
        while ((Get-Date) -lt $deadline) {
            $pending = @()
            foreach ($n in $names) {
                $n = $n + $ContainerSuffix
                $st = & docker inspect -f '{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{end}}' $n 2>$null
                if (-not $st) { $pending += ($n + '=missing') }
                elseif ($st -match '\|(starting|unhealthy)$') { $pending += ($n + '=' + ($st -split '\|')[1]) }
            }
            if ($pending.Count -eq 0) { Log "all services healthy"; break }
            Log ("waiting: " + ($pending -join ', '))
            Start-Sleep -Seconds 10
        }
    }
}

# ------------------------------------------------------------ pause ETL
if (-not $KeepWorkerRunning) {
    Step 'stop-ingestion-worker' {
        $st = & docker inspect -f '{{.State.Running}}' $wk 2>$null
        if ($st -eq 'true') {
            & docker stop $wk | Out-Null
            Log "ingestion-worker stopped (it rewrites tables during verification)"
        } else {
            Log "ingestion-worker already stopped"
        }
    }
}

# ---------------------------------------------------------------- MySQL
if (-not $SkipMySQL) {
    Step 'mysql-restore' {
        $sql = Join-Path $BackupRoot 'data\mysql\all-databases.sql'
        if (-not (Test-Path -LiteralPath $sql)) { throw "dump not found: $sql" }
        & docker cp $sql ($my + ':/tmp/restore.sql') | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "docker cp failed" }
        & docker exec $my sh -c 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql -uroot --force --default-character-set=utf8mb4 < /tmp/restore.sql' 2>&1 |
            Select-Object -Last 4 | ForEach-Object { Log ("  " + $_) }
        & docker exec $my sh -c 'rm -f /tmp/restore.sql'
        $check = @'
SELECT CONCAT('tables=', COUNT(*)) FROM information_schema.tables WHERE table_schema='regime';
SELECT CONCAT('iam_menu=', (SELECT COUNT(*) FROM regime.iam_menu), ' iam_role_menu=', (SELECT COUNT(*) FROM regime.iam_role_menu), ' ingestion_job=', (SELECT COUNT(*) FROM regime.ingestion_job));
'@
        $cf = Join-Path $tmp 'mysql-check.sql'
        [System.IO.File]::WriteAllText($cf, $check, (New-Object System.Text.UTF8Encoding($false)))
        & docker cp $cf ($my + ':/tmp/check.sql') | Out-Null
        & docker exec $my sh -c 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql -uroot -N -B < /tmp/check.sql' 2>&1 |
            ForEach-Object { Log ("  " + $_) }
        & docker exec $my sh -c 'rm -f /tmp/check.sql'
    }
}

# ----------------------------------------------------------- ClickHouse
if (-not $SkipClickHouse -and -not $skipInsert) {
    Step 'clickhouse-schema' {
        $schema = Join-Path $BackupRoot 'data\clickhouse\schema.sql'
        if (-not (Test-Path -LiteralPath $schema)) { throw "schema.sql not found: $schema" }
        & docker cp $schema ($ch + ':/tmp/schema.sql') | Out-Null
        & docker exec $ch sh -c 'clickhouse-client --multiquery < /tmp/schema.sql' 2>&1 |
            Select-Object -First 5 | ForEach-Object { Log ("  " + $_) }
        if ($LASTEXITCODE -ne 0) { throw "schema apply exit=$LASTEXITCODE" }
        $n = & docker exec $ch clickhouse-client --query "SELECT count() FROM system.tables WHERE database NOT IN ('system','INFORMATION_SCHEMA','information_schema')"
        Log ("tables after schema = " + (($n | Where-Object { $_ -match '^\d+$' }) -join ','))
    }
}

if (-not $SkipClickHouse -and -not $skipInsert) {
    Step 'clickhouse-data' {
        $root = Join-Path $BackupRoot 'data\clickhouse'
        $tables = @()
        foreach ($dbDir in (Get-ChildItem -LiteralPath $root -Directory)) {
            foreach ($f in (Get-ChildItem -LiteralPath $dbDir.FullName -Filter *.native -File)) {
                $tables += ($dbDir.Name + '.' + $f.BaseName)
            }
        }
        Log ("native files = " + $tables.Count)
        $userFiles = '/var/lib/clickhouse/user_files'
        $i = 0
        # Stop merges while loading. A partitioned table turns every slice into
        # one part per partition, and the server only has four background merge
        # threads (see lowmem.xml), so the queue becomes the bottleneck: the same
        # slice that takes 0.4s alone takes minutes once merges pile up.
        & docker exec $ch clickhouse-client --query "SYSTEM STOP MERGES" 2>$null
        foreach ($t in $tables) {
            if ($only.Count -gt 0 -and ($only -notcontains $t)) { continue }
            $db = $t.Split('.')[0]
            $tb = $t.Split('.')[1]
            $local = Join-Path (Join-Path $root $db) ($tb + '.native')
            # Unique file name per table. Overwriting one shared path is not atomic
            # with respect to a reader, and a stale file makes ClickHouse report the
            # previous table's row count and checksum.
            $remote = $userFiles + '/' + $db + '.' + $tb + '.native'
            & docker cp $local ($ch + ':' + $remote) | Out-Null
            if ($LASTEXITCODE -ne 0) { Log ("  cp failed: " + $t); $script:fail++; continue }
            # An empty source table is exported as a zero byte file. INSERT of an
            # empty Native stream fails with NO_DATA_TO_INSERT.
            if ((Get-Item -LiteralPath $local).Length -eq 0) {
                Log ("  skip (empty source): " + $t)
                & docker exec $ch clickhouse-client --query ("TRUNCATE TABLE IF EXISTS " + $db + "." + $tb) 2>$null
                continue
            }
            $cnt = & docker exec $ch clickhouse-client --query ("SELECT count() FROM file('" + $remote + "','Native')") 2>$null
            $srcRows = (($cnt | Where-Object { $_ -match '^\d+$' }) | Select-Object -First 1)
            if (-not $srcRows) { Log ("  unreadable source: " + $t); $script:fail++; continue }
            if ([int64]$srcRows -eq 0) { Log ("  skip (empty): " + $t); continue }
            # Sliced insert. A whole-table INSERT has to materialise the source
            # block, and the native file was written with the server default block
            # size, so one block can be ~500MB of text (news_corpus) and blow past
            # max_server_memory_usage (953MiB in lowmem.xml). Reading the file with
            # LIMIT/OFFSET keeps the working set small, and ClickHouse skips blocks
            # efficiently, so even a late slice costs about a second.
            # The slice size matches the value documented in
            # deploy/clickhouse/lowmem.d/lowmem.xml.
            # The SET has to travel with every slice: max_partitions_per_insert_block
            # is a query level setting, and one native file spans many months, so a
            # single block touches far more than the default 100 partitions. The
            # live stack never hits this because it writes daily.
            $slice = 100000
            $offset = 0
            $done = $true
            & docker exec $ch clickhouse-client --query ("TRUNCATE TABLE IF EXISTS " + $db + "." + $tb) 2>$null
            while ($offset -lt [int64]$srcRows) {
                $q = "SET max_partitions_per_insert_block = 0; INSERT INTO " + $db + "." + $tb +
                     " SELECT * FROM file('" + $remote + "','Native') LIMIT " + $slice + " OFFSET " + $offset
                $out = & docker exec $ch clickhouse-client --multiquery --query $q 2>&1
                if ($LASTEXITCODE -ne 0) {
                    Log ("  slice failed: " + $t + " offset=" + $offset + " :: " + (($out | Select-Object -First 1) -join ''))
                    $done = $false
                    break
                }
                $offset += $slice
            }
            if (-not $done) {
                # Retry from scratch with a smaller slice: a failed attempt may have
                # inserted part of its slice.
                $slice = [int]($slice / 4)
                if ($slice -lt 1000) { Log ("  insert failed: " + $t); $script:fail++; continue }
                Log ("  retry " + $t + " with slice=" + $slice)
                & docker exec $ch clickhouse-client --query ("TRUNCATE TABLE IF EXISTS " + $db + "." + $tb) 2>$null
                $offset = 0
                $done = $true
                while ($offset -lt [int64]$srcRows) {
                    $q = "SET max_partitions_per_insert_block = 0; INSERT INTO " + $db + "." + $tb +
                         " SELECT * FROM file('" + $remote + "','Native') LIMIT " + $slice + " OFFSET " + $offset
                    $out = & docker exec $ch clickhouse-client --multiquery --query $q 2>&1
                    if ($LASTEXITCODE -ne 0) {
                        Log ("  insert failed: " + $t + " slice=" + $slice)
                        $done = $false
                        break
                    }
                    $offset += $slice
                }
                if (-not $done) { $script:fail++; continue }
            }
            $i++
            if ($i % 5 -eq 0) { Log ("  inserted " + $i + " tables") }
        }
        Log ("inserted " + $i + " tables")
        & docker exec $ch clickhouse-client --query "SYSTEM START MERGES" 2>$null
        Log "merges restarted"
    }
}

if (-not $SkipClickHouse) {
    Step 'clickhouse-verify' {
        $root = Join-Path $BackupRoot 'data\clickhouse'
        $userFiles = '/var/lib/clickhouse/user_files'

        # Engine and sorting key of every business table. ReplacingMergeTree
        # needs a different comparison rule, see below.
        $meta = @{}
        $m = & docker exec $ch clickhouse-client --query "SELECT concat(database,'.',name), engine, sorting_key FROM system.tables WHERE database NOT IN ('system','INFORMATION_SCHEMA','information_schema') FORMAT TSV" 2>$null
        foreach ($line in $m) {
            if (-not $line) { continue }
            $p = $line -split "`t"
            if ($p.Count -ge 3) { $meta[$p[0]] = @{ engine = $p[1]; key = $p[2] } }
        }

        # Row checksum expression, built per table from the column list.
        #
        # The obvious form, cityHash64(toString(tuple(*))), is wrong on both
        # ends. It cannot read a Nullable column directly ("Method getDataAt is
        # not supported for Nullable(...)"), and 12 of the 39 tables carry
        # Nullable columns. But toString(tuple(*)) first materialises the whole
        # row as one string, and for gyzq_ods.news_corpus that string is a
        # 256MiB chunk of body_html, which alone exceeds the 953MiB server
        # budget of lowmem.xml.
        #
        # Hashing column by column fixes both problems: assumeNotNull unwraps
        # the Nullable columns, and cityHash64 consumes the arguments one by
        # one instead of building a giant intermediate string.
        $byTable = @{}
        $mc = & docker exec $ch clickhouse-client --query "SELECT concat(database,'.',table), name FROM system.columns WHERE database NOT IN ('system','INFORMATION_SCHEMA','information_schema') ORDER BY database, table, position FORMAT TSV" 2>$null
        foreach ($line in $mc) {
            if (-not $line) { continue }
            $p = $line -split "`t"
            if ($p.Count -lt 2) { continue }
            if (-not $byTable.ContainsKey($p[0])) { $byTable[$p[0]] = New-Object System.Collections.Generic.List[string] }
            $byTable[$p[0]].Add($p[1])
        }
        $rowHash = @{}
        foreach ($k in $byTable.Keys) {
            $parts = $byTable[$k] | ForEach-Object { 'assumeNotNull(`' + $_ + '`)' }
            $rowHash[$k] = 'cityHash64(' + ($parts -join ', ') + ')'
        }

        $rows = New-Object System.Collections.Generic.List[string]
        $rows.Add('table,engine,src_rows,dst_rows,src_hash,dst_hash,src_keys,dst_final_rows,src_key_hash,dst_key_hash,verdict')
        $bad = 0
        foreach ($dbDir in (Get-ChildItem -LiteralPath $root -Directory)) {
            foreach ($f in (Get-ChildItem -LiteralPath $dbDir.FullName -Filter *.native -File)) {
                $db = $dbDir.Name
                $tb = $f.BaseName
                $t = $db + '.' + $tb
                if ($only.Count -gt 0 -and ($only -notcontains $t)) { continue }
                $local = Join-Path $dbDir.FullName $f.Name
                $remote = $userFiles + '/' + $db + '.' + $tb + '.native'
                $engine = ''
                $sortKey = ''
                $expr = ''
                if ($meta.ContainsKey($t)) { $engine = $meta[$t].engine; $sortKey = $meta[$t].key }
                if ($rowHash.ContainsKey($t)) { $expr = $rowHash[$t] }

                if ((Get-Item -LiteralPath $local).Length -eq 0) {
                    $srcRows = '0'; $srcHash = '0'
                    $dstRows = & docker exec $ch clickhouse-client --query ("SELECT count() FROM " + $db + "." + $tb) 2>$null
                    $dstRows = (($dstRows | Where-Object { $_ -match '^\d+$' }) | Select-Object -First 1)
                    $dstHash = & docker exec $ch clickhouse-client --query ("SELECT sum(" + $expr + ") FROM " + $db + "." + $tb) 2>$null
                    $dstHash = (($dstHash | Where-Object { $_ -match '^-?\d+$' }) | Select-Object -First 1)
                } else {
                    & docker cp $local ($ch + ':' + $remote) | Out-Null
                    # One query per side instead of one query with four scalar
                    # subqueries. The subqueries of a single statement share
                    # the memory tracker, and news_corpus alone needs a 256MiB
                    # chunk, so the combined form ran into the server budget.
                    $qSrc = "SELECT count(), sum(" + $expr + ") FROM file('" + $remote + "','Native')"
                    $qDst = "SELECT count(), sum(" + $expr + ") FROM " + $db + "." + $tb
                    $o1 = & docker exec $ch clickhouse-client --query $qSrc 2>$null
                    $o2 = & docker exec $ch clickhouse-client --query $qDst 2>$null
                    $l1 = ($o1 | Where-Object { $_ -match '\S' } | Select-Object -First 1)
                    $l2 = ($o2 | Where-Object { $_ -match '\S' } | Select-Object -First 1)
                    if (-not ($l1 -and $l2)) {
                        $bad++
                        $rows.Add($t + ',' + $engine + ',ERROR,ERROR,ERROR,ERROR,,,,,ERROR')
                        Log ("  unreadable: " + $t)
                        continue
                    }
                    $a = $l1 -split '\t'; $b = $l2 -split '\t'
                    $srcRows = $a[0]; $srcHash = $a[1]; $dstRows = $b[0]; $dstHash = $b[1]
                }

                $srcKeys = ''; $dstFinal = ''; $srcKeyHash = ''; $dstKeyHash = ''
                $verdict = 'MISMATCH'

                # A ReplacingMergeTree folds rows that share the sorting key
                # when the parts merge. The backup holds the raw parts, so the
                # raw row count of the source is larger than the row count of
                # the restored table and the row hashes differ by design.
                # Comparing raw rows against each other would report a false
                # mismatch, so those tables are compared by their key set
                # instead.
                #
                # The key set is compared through cityHash64 of the sorting
                # key, not through the key columns themselves. A DISTINCT over
                # the raw LowCardinality(String) key of ods.market_bar needs
                # ~270MB for the hash table and dies on the 953MiB server
                # budget; hashing the key first shrinks the set to a UInt64
                # per key and the same query then runs in a fraction of the
                # memory. The hash is order independent, so equal sums mean
                # equal key sets, not just equal counts.
                if ("$srcRows" -eq "$dstRows" -and "$srcHash" -eq "$dstHash") {
                    # No duplicate keys, the merge changed nothing.
                    $verdict = 'exact'
                } elseif ($engine -like '*ReplacingMergeTree*' -and $sortKey) {
                    # assumeNotNull per key column, same reason as the row hash.
                    $keyParts = @()
                    foreach ($kc in ($sortKey -split ',')) {
                        $kc = $kc.Trim()
                        if (-not $kc) { continue }
                        if ($kc -match '[()]') { $keyParts += $kc }
                        else { $keyParts += ('assumeNotNull(`' + $kc + '`)') }
                    }
                    $keyHashExpr = 'cityHash64(' + ($keyParts -join ', ') + ')'
                    $qSrc = "SELECT count(), sum(h) FROM (SELECT DISTINCT " + $keyHashExpr + " AS h FROM file('" + $remote + "','Native'))"
                    $qDst = "SELECT count(), sum(h) FROM (SELECT DISTINCT " + $keyHashExpr + " AS h FROM " + $db + "." + $tb + " FINAL)"
                    $o1 = & docker exec $ch clickhouse-client --query $qSrc 2>$null
                    $o2 = & docker exec $ch clickhouse-client --query $qDst 2>$null
                    $l1 = ($o1 | Where-Object { $_ -match '\S' } | Select-Object -First 1)
                    $l2 = ($o2 | Where-Object { $_ -match '\S' } | Select-Object -First 1)
                    if ($l1 -and $l2) {
                        $a = $l1 -split '\t'; $b = $l2 -split '\t'
                        $srcKeys = $a[0]; $srcKeyHash = $a[1]
                        $dstFinal = $b[0]; $dstKeyHash = $b[1]
                        if ("$srcKeys" -eq "$dstFinal" -and "$srcKeyHash" -eq "$dstKeyHash") {
                            $verdict = 'keyset'
                        }
                    }
                }

                if ($verdict -eq 'MISMATCH') { $bad++ }
                $rows.Add($t + ',' + $engine + ',' + $srcRows + ',' + $dstRows + ',' + $srcHash + ',' + $dstHash +
                          ',' + $srcKeys + ',' + $dstFinal + ',' + $srcKeyHash + ',' + $dstKeyHash + ',' + $verdict)
                if ($verdict -eq 'MISMATCH') {
                    Log ("  MISMATCH " + $t + " -> rows " + $srcRows + "/" + $dstRows + " hash " + $srcHash + "/" + $dstHash +
                         " keys " + $srcKeys + "/" + $dstFinal)
                }
            }
        }
        New-Item -ItemType Directory -Force -Path $ReportDir | Out-Null
        $report = Join-Path $ReportDir 'verify-report.csv'
        [System.IO.File]::WriteAllLines($report, $rows, (New-Object System.Text.UTF8Encoding($true)))
        Log ("verify report: " + $report)
        Log ("tables verified = " + ($rows.Count - 1) + ", mismatches = " + $bad)
        if ($bad -gt 0) { throw "$bad tables mismatched" }
    }
}

# --------------------------------------------------------------- MinIO
if (-not $SkipMinIO) {
    Step 'minio-restore' {
        $src = Join-Path $BackupRoot 'data\minio'
        & docker exec $mi sh -c 'rm -rf /tmp/mio && mkdir -p /tmp/mio'
        foreach ($bucket in @('regime-raw', 'regime-artifacts')) {
            $from = Join-Path $src $bucket
            if (-not (Test-Path -LiteralPath $from)) { Log ("  bucket source missing: " + $bucket); continue }
            & docker cp $from ($mi + ':/tmp/mio/' + $bucket) | Out-Null
        }
        & docker exec $mi sh -c 'mc alias set l http://127.0.0.1:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" --api S3v4 >/dev/null 2>&1; mc mb --ignore-existing l/regime-raw l/regime-artifacts; mc mirror --overwrite --quiet /tmp/mio/regime-raw l/regime-raw; mc mirror --overwrite --quiet /tmp/mio/regime-artifacts l/regime-artifacts; echo RAW=$(mc ls --recursive l/regime-raw | wc -l); echo ART=$(mc ls --recursive l/regime-artifacts | wc -l)'
        & docker exec $mi sh -c 'rm -rf /tmp/mio'
    }
}

# ----------------------------------------------------------- resume ETL
if (-not $KeepWorkerRunning) {
    Step 'start-ingestion-worker' {
        $st = & docker inspect -f '{{.State.Running}}' $wk 2>$null
        if ($st -ne 'true') {
            & docker start $wk | Out-Null
            Log "ingestion-worker started again"
        } else {
            Log "ingestion-worker already running"
        }
    }
}

Log ("failures = " + $script:fail)
Log 'RESTORE DONE'
if ($script:fail -gt 0) { exit 1 }
exit 0
