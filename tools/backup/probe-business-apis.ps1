<#
.SYNOPSIS
    Probe the business APIs of a running stack and report which ones answer.

.DESCRIPTION
    Logs in with the admin account of the stack and calls every endpoint the
    17 E2E views depend on. Used to prove that a restored stack returns real
    conclusions computed from the restored data, not empty shells.

.PARAMETER OutDir
    When set, the full JSON of every endpoint is written to this directory as
    one file per endpoint. Two dumps can then be diffed to compare a restored
    stack against a live one.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File tools\backup\probe-business-apis.ps1 `
        -OutDir D:\RestoreTest\api-restored
#>
[CmdletBinding()]
param(
    [string] $OutDir = ''
)

$ErrorActionPreference = 'Continue'
# ASCII-only source: PowerShell 5.1 parses this file as GBK, a non-ASCII byte
# inside a comment silently corrupts the parse. Keep this file pure ASCII.
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch { }

# .env of the stack under test. Defaults to the restore copy, falls back to
# the workspace.
$root = 'D:\RestoreTest\quant'
if (-not (Test-Path -LiteralPath (Join-Path $root '.env'))) {
    $root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
}
$envFile = Join-Path $root '.env'
if (-not (Test-Path -LiteralPath $envFile)) { Write-Host "no .env at $root"; exit 1 }
$envMap = @{}
foreach ($line in [System.IO.File]::ReadAllLines($envFile, [Text.Encoding]::UTF8)) {
    if (-not $line -or $line.Trim().StartsWith('#')) { continue }
    $i = $line.IndexOf('=')
    if ($i -lt 0) { continue }
    $envMap[$line.Substring(0, $i).Trim()] = $line.Substring($i + 1).Trim()
}
$user = 'admin'
$pass = $envMap['ADMIN_PASSWORD']
if (-not $pass) { Write-Host 'no ADMIN_PASSWORD'; exit 1 }

$base = 'http://127.0.0.1:4888'
Write-Host ("web base = " + $base)

try {
    $login = Invoke-RestMethod -Uri "$base/feat/api/v1/auth/login" -Method Post -ContentType 'application/json' -Body (@{ username = $user; password = $pass } | ConvertTo-Json) -TimeoutSec 20
    $token = $login.access_token
    Write-Host ("login OK, role = " + $login.role_label)
} catch {
    Write-Host ("login FAILED: " + $_.Exception.Message)
    exit 1
}
$hdr = @{ Authorization = "Bearer $token" }

# Endpoints that back the 17 E2E views. Paths mirror services/web/src/*.jsx.
$eps = @(
    '/feat/api/v1/model/allocation',
    '/feat/api/v1/model/asset-states',
    '/feat/api/v1/model/invest-board',
    '/feat/api/v1/model/lite-board',
    '/feat/api/v1/model/regime/latest',
    '/feat/api/v1/model/regimes?frm=2026-08-03&to=2026-11-03&limit=500',
    '/feat/api/v1/model/compare?frm=2026-08-03&to=2026-11-03',
    '/feat/api/v1/model/changepoints?series=vol_20d',
    '/feat/api/v1/model/factor-scores?trade_date=2026-11-03',
    '/feat/api/v1/model/pca',
    '/feat/api/v1/model/anomalies',
    '/feat/api/v1/model/metrics',
    '/feat/api/v1/regime/history?frm=2026-08-03&to=2026-11-03',
    '/feat/api/v1/features/hot?symbol=600519.SH',
    '/feat/api/v1/point-in-time/leakage-check',
    '/feat/api/v1/gyzq/conclusions',
    '/feat/api/v1/models/catalog',
    '/feat/api/v1/demo/model'
)

$fail = 0
if ($OutDir) { New-Item -ItemType Directory -Force -Path $OutDir | Out-Null }
foreach ($ep in $eps) {
    try {
        $r = Invoke-RestMethod -Uri ($base + $ep) -Headers $hdr -TimeoutSec 60
        $json = $r | ConvertTo-Json -Depth 8 -Compress
        if ($OutDir) {
            $name = ($ep -replace '[^A-Za-z0-9]', '_')
            [System.IO.File]::WriteAllText((Join-Path $OutDir ($name + '.json')), $json, (New-Object System.Text.UTF8Encoding($false)))
        }
        $size = $json.Length
        if ($size -gt 400) { $json = $json.Substring(0, 400) + ' ...' }
        Write-Host ("OK   [" + $size.ToString().PadLeft(7) + "] " + $ep)
        Write-Host ("      " + $json)
    } catch {
        $fail = $fail + 1
        Write-Host ("ERR  " + $ep + " :: " + $_.Exception.Message)
    }
}
Write-Host ("probed = " + $eps.Count + "  failed = " + $fail)
if ($fail -gt 0) { exit 2 }
exit 0
