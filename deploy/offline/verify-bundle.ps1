# Check an offline bundle without replacing the live fintech-regime volumes.
# Confirms hashes, docker load, archive extract, and that MySQL / ClickHouse
# data directories from the archive can start and answer a query.
param(
  [Parameter(Mandatory = $true)][string]$Bundle,
  [string]$Repo = "",
  [switch]$SkipImages
)

$ErrorActionPreference = "Stop"
if (-not $Repo) {
  $Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
}
$Repo = (Resolve-Path $Repo).Path
$Bundle = (Resolve-Path $Bundle).Path

function Say($msg) {
  Write-Host ("[{0}] {1}" -f (Get-Date -Format "HH:mm:ss"), $msg)
}
function Fail($msg) { throw $msg }
$script:LastDockerExit = 0
function Run-Docker {
  # Docker writes harmless text to stderr. With ErrorAction Stop, PowerShell
  # turns that into a terminating error even when the exit code is 0.
  param([switch]$AllowFail, [switch]$Quiet)
  $old = $ErrorActionPreference
  $ErrorActionPreference = "Continue"
  $out = & docker @args 2>&1
  $code = $LASTEXITCODE
  $ErrorActionPreference = $old
  $script:LastDockerExit = $code
  $lines = @($out | ForEach-Object { "$_" })
  if (-not $Quiet) {
    foreach ($line in $lines) { if ($line) { Write-Host $line } }
  }
  if (-not $AllowFail -and $code -ne 0) {
    $text = ($lines -join "`n").Trim()
    if ($text.Length -gt 400) { $text = $text.Substring(0, 400) }
    Fail "docker $($args[0]) failed (exit $code) $text"
  }
  return $lines
}

function Read-EnvFile($path) {
  $map = @{}
  # 显式按 UTF-8 读。Get-Content 默认用系统 ANSI 代码页，在中文 Windows 上是 GBK，
  # 会把 .env 里的中文注释和它后面那行并成一行，键就丢了。
  foreach ($line in [System.IO.File]::ReadAllLines($path, [System.Text.Encoding]::UTF8)) {
    $line = $line.Trim()
    if ($line -eq "" -or $line.StartsWith("#")) { continue }
    $i = $line.IndexOf("=")
    if ($i -lt 1) { continue }
    $k = $line.Substring(0, $i).Trim()
    $v = $line.Substring($i + 1)
    $map[$k] = $v
  }
  return $map
}

function Clear-Secrets {
  foreach ($name in @("MYSQL_ROOT_PASSWORD", "MYSQL_PWD", "CLICKHOUSE_USER", "CLICKHOUSE_PASSWORD", "CH_USER", "CH_PASSWORD")) {
    Remove-Item "Env:$name" -ErrorAction SilentlyContinue
  }
}

$tempVolumes = @()
$containers = @("offlinetest-mysql", "offlinetest-ch")

try {
  if (-not (Test-Path (Join-Path $Repo "docker-compose.yml"))) {
    Fail "Repo is missing docker-compose.yml"
  }
  $composeName = (Select-String -Path (Join-Path $Repo "docker-compose.yml") -Pattern "^name:\s*(\S+)" | Select-Object -First 1).Matches.Groups[1].Value
  if ($composeName -ne "fintech-regime") {
    Fail "compose project name is '$composeName', expected fintech-regime"
  }

  $arch = (Run-Docker -Quiet info --format "{{.Architecture}}" | Select-Object -Last 1).Trim()
  if ($arch -ne "x86_64") { Fail "Engine architecture is '$arch', bundle requires x86_64" }

  $raw = Get-Content (Join-Path $Bundle "manifest.json") -Raw -Encoding UTF8
  if ($raw.Length -gt 0 -and [int]$raw[0] -eq 0xFEFF) { $raw = $raw.Substring(1) }
  $manifest = $raw | ConvertFrom-Json
  if ($manifest.compose_project -ne "fintech-regime") {
    Fail "manifest compose_project is '$($manifest.compose_project)'"
  }
  if ($manifest.engine_arch -ne "x86_64") {
    Fail "manifest engine_arch is '$($manifest.engine_arch)'"
  }

  Say "Checking archive size and sha256..."
  foreach ($item in $manifest.archives) {
    $path = Join-Path $Bundle ($item.file -replace "/", "\")
    if (-not (Test-Path $path)) { Fail "Missing $($item.file)" }
    $len = (Get-Item $path).Length
    if ([int64]$item.bytes -ne $len) {
      Fail "$($item.file) size $len != manifest $($item.bytes)"
    }
    if ($len -ge 4GB) {
      Fail "$($item.file) is >= 4GB and will not fit on a FAT32 USB stick"
    }
    $hash = (Get-FileHash $path -Algorithm SHA256).Hash.ToLower()
    if ($hash -ne $item.sha256) { Fail "$($item.file) sha256 mismatch" }
  }
  Say "Hashes match ($($manifest.archives.Count) archives)"

  $envBundle = Join-Path $Bundle "machine.env"
  $envRepo = Join-Path $Repo ".env"
  if (-not (Test-Path $envBundle)) { Fail "Bundle is missing machine.env" }
  if (-not (Test-Path $envRepo)) { Fail "Repo is missing .env" }
  $ha = (Get-FileHash $envBundle -Algorithm SHA256).Hash
  $hb = (Get-FileHash $envRepo -Algorithm SHA256).Hash
  if ($ha -ne $hb) {
    Fail "machine.env does not match repo .env. Re-run publish so passwords stay with this snapshot."
  }
  Say "machine.env matches repo .env"

  $jars = @(Get-ChildItem (Join-Path $Bundle "overlay\deploy\flink\lib\*.jar") -ErrorAction SilentlyContinue)
  if ($jars.Count -lt 1) { Fail "Bundle is missing Flink connector jars" }
  $realCount = @(Get-ChildItem (Join-Path $Bundle "overlay\deploy\seed\realdata") -Recurse -File -ErrorAction SilentlyContinue).Count
  if ($realCount -lt 1) { Fail "Bundle is missing deploy/seed/realdata" }
  Say "Overlay ok: $($jars.Count) jars, $realCount realdata files"

  # 编排挂载 ./mcp.json、./configs/mcp_servers.json 与 ./quartDB。
  # 这三个路径缺失时 Docker 会把它们建成空目录挂进容器，容器里读到的就是空内容，
  # 而且不报错。这里逐个查，缺一个就直接挡住发布。
  foreach ($mcp in @("mcp.json", "configs\mcp_servers.json", "quartDB")) {
    if (-not (Test-Path (Join-Path $Bundle "overlay\$mcp"))) {
      Fail "Bundle overlay is missing $mcp. The compose mount would resolve to an empty directory."
    }
  }
  Say "Overlay carries the MCP gateway config and the quartDB mount point"

  # ClickHouse 内存约束。缺了它，学生机器上会退回 ClickHouse 默认的
  # max_server_memory_usage（按物理内存的百分比算，32GB 机器上等于放开了 28GB），
  # 主办方结论接口会重新出现 "Memory limit (total) exceeded" 的 500。
  $lowmem = Join-Path $Bundle "overlay\deploy\clickhouse\lowmem.d\lowmem.xml"
  if (-not (Test-Path $lowmem)) {
    Fail "Bundle overlay is missing deploy/clickhouse/lowmem.d/lowmem.xml. The ClickHouse memory limits would not be pinned."
  }
  $lowmemText = Get-Content $lowmem -Raw -Encoding UTF8
  if ($lowmemText -notmatch "max_server_memory_usage") {
    Fail "The bundled lowmem.xml does not set max_server_memory_usage"
  }
  Say "Overlay pins the ClickHouse memory limits"

  if ($SkipImages) {
    foreach ($img in $manifest.images) {
      Run-Docker -Quiet image inspect $img | Out-Null
    }
    Say "Skip image load; required images are already present"
  } else {
  foreach ($img in $manifest.images) {
    $safe = ($img -replace "[\\/:]", "_") + ".tar"
    $tar = Join-Path $Bundle "images\$safe"
    Say "docker load $safe"
    Run-Docker load -i $tar | Out-Null
    Run-Docker -Quiet image inspect $img | Out-Null
  }
  Say "All images load"
  }

  $volMount = ((Join-Path $Bundle "volumes") -replace "\\", "/")
  foreach ($vol in $manifest.volumes) {
    if ($vol -notlike "fintech-regime_*") { Fail "Unexpected volume name $vol" }
    $temp = "offlinetest-" + ($vol -replace "^fintech-regime_", "")
    $tempVolumes += $temp
    $tgzName = "$vol.tgz"
    Say "Extract round-trip $vol -> $temp"
    Run-Docker -AllowFail -Quiet volume rm $temp | Out-Null
    Run-Docker -Quiet volume create $temp | Out-Null
    Run-Docker -Quiet run --rm -v "${temp}:/volume" -v "${volMount}:/backup" alpine:latest sh -c "find /volume -mindepth 1 -delete && tar xzf /backup/$tgzName -C /volume && find /volume -mindepth 1 -delete && tar xzf /backup/$tgzName -C /volume" | Out-Null
    $counts = Run-Docker -Quiet run --rm -v "${temp}:/volume" -v "${volMount}:/backup" alpine:latest sh -c "tar tzf /backup/$tgzName | wc -l; find /volume | wc -l"
    $lines = @($counts -split "`n" | ForEach-Object { $_.Trim() } | Where-Object { $_ -match "^\d+$" })
    if ($lines.Count -lt 2) { Fail "Could not count entries in $vol : $counts" }
    if ($lines[0] -ne $lines[1]) {
      Fail "$vol tar entries $($lines[0]) != extracted entries $($lines[1])"
    }
    Say "$vol entries $($lines[0])"
  }

  $secrets = Read-EnvFile $envRepo
  foreach ($key in @("MYSQL_ROOT_PASSWORD", "CH_USER", "CH_PASSWORD", "KAFKA_CLUSTER_ID")) {
    if (-not $secrets.ContainsKey($key) -or [string]::IsNullOrWhiteSpace($secrets[$key])) {
      Fail ".env is missing $key"
    }
  }
  $env:MYSQL_ROOT_PASSWORD = $secrets["MYSQL_ROOT_PASSWORD"]
  $env:MYSQL_PWD = $secrets["MYSQL_ROOT_PASSWORD"]
  $env:CLICKHOUSE_USER = $secrets["CH_USER"]
  $env:CLICKHOUSE_PASSWORD = $secrets["CH_PASSWORD"]

  Run-Docker -Quiet run --rm -v "offlinetest-kafka-data:/volume" alpine:latest sh -c "test -s /volume/meta.properties" | Out-Null
  if ($script:LastDockerExit -ne 0) { Fail "Kafka volume is missing meta.properties" }
  Say "Kafka meta.properties present"

  Say "Starting temporary MySQL on 127.0.0.1:3307"
  Run-Docker -AllowFail -Quiet rm -f offlinetest-mysql | Out-Null
  Run-Docker -Quiet run -d --name offlinetest-mysql --memory 640m -p 127.0.0.1:3307:3306 -e MYSQL_ROOT_PASSWORD -v offlinetest-mysql-data:/var/lib/mysql mysql:8.0 | Out-Null
  $mysqlOk = $false
  for ($i = 0; $i -lt 40; $i++) {
    Run-Docker -AllowFail -Quiet exec offlinetest-mysql mysqladmin ping -h 127.0.0.1 -uroot --silent | Out-Null
    if ($script:LastDockerExit -eq 0) { $mysqlOk = $true; break }
    Start-Sleep -Seconds 3
  }
  if (-not $mysqlOk) {
    Run-Docker -AllowFail logs offlinetest-mysql --tail 40 | Out-Null
    Fail "Temporary MySQL did not become ready"
  }
  $mysqlOut = Run-Docker -Quiet exec -e MYSQL_PWD offlinetest-mysql mysql -uroot -N -e "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='regime'"
  $mysqlTables = [string]($mysqlOut | ForEach-Object { "$_".Trim() } | Where-Object { $_ -match "^\d+$" } | Select-Object -Last 1)
  if (-not $mysqlTables) {
    $preview = (($mysqlOut | ForEach-Object { "$_" } | Select-Object -First 6) -join " | ")
    Fail "MySQL query returned no numeric count: $preview"
  }
  if ([int]$mysqlTables -lt 1) { Fail "Restored MySQL database regime has no tables" }
  Say "MySQL regime tables: $mysqlTables"

  Say "Starting temporary ClickHouse on 127.0.0.1:8124"
  Run-Docker -AllowFail -Quiet rm -f offlinetest-ch | Out-Null
  $lowmem = Join-Path $Repo "deploy\clickhouse\lowmem.d\lowmem.xml"
  Run-Docker -Quiet run -d --name offlinetest-ch --memory 1280m -p 127.0.0.1:8124:8123 -e CLICKHOUSE_DB=regime -e CLICKHOUSE_USER -e CLICKHOUSE_PASSWORD -v offlinetest-ch-data:/var/lib/clickhouse -v "${lowmem}:/etc/clickhouse-server/config.d/lowmem.xml:ro" clickhouse/clickhouse-server:24.3 | Out-Null
  $chOk = $false
  $chTables = ""
  $chQuery = "SELECT count() FROM system.tables WHERE database IN ('ods','dwd','dws','ads')"
  $qFile = Join-Path $env:TEMP "offlinetest-ch-query.sql"
  Set-Content -Path $qFile -Value $chQuery -Encoding ascii
  Run-Docker -Quiet cp $qFile "offlinetest-ch:/tmp/q.sql" | Out-Null
  for ($i = 0; $i -lt 40; $i++) {
    $chOut = Run-Docker -AllowFail -Quiet exec -e CLICKHOUSE_USER -e CLICKHOUSE_PASSWORD offlinetest-ch sh -c 'clickhouse-client --user "$CLICKHOUSE_USER" --password "$CLICKHOUSE_PASSWORD" --queries-file /tmp/q.sql'
    $chTables = [string]($chOut | ForEach-Object { "$_".Trim() } | Where-Object { $_ -match "^\d+$" } | Select-Object -Last 1)
    if ($script:LastDockerExit -eq 0 -and $chTables) { $chOk = $true; break }
    Start-Sleep -Seconds 3
  }
  if (-not $chOk) {
    Run-Docker -AllowFail logs offlinetest-ch --tail 40 | Out-Null
    Fail "Temporary ClickHouse did not answer"
  }
  if ([int]$chTables -lt 1) { Fail "Restored ClickHouse has no ods/dwd/dws/ads tables" }
  Say "ClickHouse ods/dwd/dws/ads tables: $chTables"

  Say "VERIFY_OK"
}
finally {
  foreach ($c in $containers) {
    Run-Docker -AllowFail -Quiet rm -f $c | Out-Null
  }
  foreach ($v in $tempVolumes) {
    if ($v -like "offlinetest-*") {
      Run-Docker -AllowFail -Quiet volume rm $v | Out-Null
    }
  }
  Clear-Secrets
}
