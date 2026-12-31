# Sync the Gitea service address everywhere it is hard-coded.
#
# Pure ASCII on purpose: Windows PowerShell 5.1 reads .ps1 files as GBK unless
# they carry a UTF-8 BOM, so any non-ASCII literal here would be mangled into
# broken quoting. File names that contain Chinese are discovered by pattern
# instead of being written out literally.
#
# Paths are relative to this script's own directory ($PSScriptRoot), so the
# same file works both from the installed location (C:\ShTech\gitea) and from
# the repository copy (deploy\gitea).
#
# This script needs NO administrator rights. It only rewrites text files and
# restarts the Gitea process. The NIC change itself lives in set-static-ip.ps1,
# which does need elevation.
#
# When run from the repository copy it finds no gitea.exe and no app.ini; in
# that case it still rewrites the documents and the git remotes, and reports
# that the server side was skipped instead of failing.

param(
    # Target address. Empty = auto-detect the address this machine has NOW.
    [string]$Address = '',
    # Port Gitea listens on.
    [int]$Port = 3000,
    # Repository owner/name used for the origin URL.
    [string]$RepoPath = 'al/ShangQuant',
    [string]$GiteaRoot = $PSScriptRoot,
    # Write the report here.
    [string]$Report = '',
    # File listing every address this server has been reachable under.
    # Empty = look for known-addresses.txt next to this script and in the
    # Gitea install directory.
    [string]$KnownAddressFile = '',
    # Documents that must keep the address that was true when they were
    # written (dated round reports). Glob patterns, relative to the repo root.
    [string[]]$SkipFilePatterns = @('docs\33-*')
)

$ErrorActionPreference = 'Continue'

if (-not $Report) { $Report = Join-Path $PSScriptRoot 'sync-address-result.txt' }

$log = New-Object System.Collections.Generic.List[string]
function Note([string]$m) { $log.Add($m) | Out-Null; Write-Host $m }

function Read-TextFile([string]$p) {
    try {
        $raw = [System.IO.File]::ReadAllBytes($p)
        $enc = New-Object System.Text.UTF8Encoding($false)
        if ($raw.Length -ge 3 -and $raw[0] -eq 0xEF -and $raw[1] -eq 0xBB -and $raw[2] -eq 0xBF) {
            $enc = New-Object System.Text.UTF8Encoding($true)
        }
        return $enc.GetString($raw)
    } catch { return $null }
}

function Write-TextFile([string]$p, [string]$s, [bool]$hadBom) {
    $enc = New-Object System.Text.UTF8Encoding($hadBom)
    [System.IO.File]::WriteAllBytes($p, $enc.GetBytes($s))
}

function Has-Bom([string]$p) {
    try {
        $b = [System.IO.File]::ReadAllBytes($p)
        return ($b.Length -ge 3 -and $b[0] -eq 0xEF)
    } catch { return $false }
}

# Replace every known server address with the target one.
# Only addresses listed in known-addresses.txt (plus the DOMAIN currently in
# app.ini) are rewritten. A blanket "rewrite every 192.168.0.x" rule would
# also rewrite the router gateway (192.168.0.1) and break set-static-ip.ps1.
function Replace-KnownAddresses([string[]]$paths, [string[]]$known, [string]$target) {
    $changed = @()
    # Longest first, so a shorter address can never be a prefix of a longer
    # one that is also on the list (192.168.0.10 vs 192.168.0.104).
    $ordered = @($known | Sort-Object -Property Length -Descending)
    foreach ($p in $paths) {
        if (-not (Test-Path $p)) { continue }
        $s = Read-TextFile $p
        if ($null -eq $s) { continue }
        $orig = $s
        foreach ($k in $ordered) {
            if ($k -eq $target) { continue }
            if ($s.IndexOf($k) -lt 0) { continue }
            $s = $s.Replace($k, $target)
        }
        if ($s -ne $orig) {
            Write-TextFile $p $s (Has-Bom $p)
            $changed += $p
        }
    }
    return $changed
}

# Replace known server addresses that appear inside a URL.
# Used for documents that mix live URLs with historical notes: only the URL
# is rewritten, a bare address in a dated sentence stays as it was written.
function Replace-KnownUrls([string[]]$paths, [string[]]$known, [string]$target) {
    $changed = @()
    $ordered = @($known | Sort-Object -Property Length -Descending)
    foreach ($p in $paths) {
        if (-not (Test-Path $p)) { continue }
        $s = Read-TextFile $p
        if ($null -eq $s) { continue }
        $orig = $s
        foreach ($k in $ordered) {
            if ($k -eq $target) { continue }
            $pattern = 'http://' + [regex]::Escape($k) + '(?![0-9.])'
            $s = [regex]::Replace($s, $pattern, 'http://' + $target)
        }
        if ($s -ne $orig) {
            Write-TextFile $p $s (Has-Bom $p)
            $changed += $p
        }
    }
    return $changed
}

# Path of a file relative to a base directory, for pattern matching.
function Get-RelPath([string]$base, [string]$path) {
    if (-not $base) { return $path }
    $b = $base.TrimEnd('\') + '\'
    if ($path.StartsWith($b, [System.StringComparison]::OrdinalIgnoreCase)) {
        return $path.Substring($b.Length)
    }
    return $path
}

# True when a repo-relative path matches one of the skip patterns.
function Test-SkipFile([string]$relPath, [string[]]$patterns) {
    foreach ($pat in $patterns) {
        if (-not $pat) { continue }
        if ($relPath -like $pat) { return $true }
    }
    return $false
}

# Find the real LAN address.
# Do NOT take "the first non-loopback IPv4": WSL2 / Hyper-V virtual adapters
# (e.g. 172.27.x.x) would be picked up and the origin would be written to the
# virtual adapter instead of the LAN address. Prefer the interface that owns
# the default route; fall back to a physical adapter only.
function Get-LanIPv4 {
    $route = Get-NetRoute -AddressFamily IPv4 -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue |
             Where-Object { $_.NextHop -ne '0.0.0.0' } |
             Sort-Object RouteMetric | Select-Object -First 1
    if ($route) {
        $ip = Get-NetIPAddress -InterfaceIndex $route.InterfaceIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue |
              Where-Object { $_.IPAddress -notlike '169.254*' } | Select-Object -First 1
        if ($ip) { return $ip.IPAddress }
    }
    $phys = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
            Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254*' } |
            Where-Object {
                $ad = Get-NetAdapter -InterfaceIndex $_.InterfaceIndex -ErrorAction SilentlyContinue
                $ad -and $ad.HardwareInterface
            } | Select-Object -First 1
    if ($phys) { return $phys.IPAddress }
    return ''
}

Note ("Script dir : " + $PSScriptRoot)
Note ("Gitea root : " + $GiteaRoot)

$appIni = Join-Path $GiteaRoot 'custom\conf\app.ini'
$haveIni = Test-Path $appIni

$oldAddress = ''
$iniText = ''
if ($haveIni) {
    $iniText = Read-TextFile $appIni
    if ($iniText -match '(?m)^\s*DOMAIN\s*=\s*(\S+)') { $oldAddress = $Matches[1] }
    Note ("Current DOMAIN in app.ini : " + $oldAddress)
} else {
    Note ('app.ini not found under ' + $GiteaRoot + ' - server side will be skipped.')
}

# Every address this server has been reachable under. The list lives in
# known-addresses.txt and is maintained by hand; the DOMAIN currently in
# app.ini is added on top, so a drift that has not been recorded yet is still
# cleaned up.
function Get-KnownAddresses([string]$oldDom) {
    $set = New-Object System.Collections.Generic.List[string]
    $files = @()
    if ($KnownAddressFile) {
        $files += $KnownAddressFile
    } else {
        $files += (Join-Path $PSScriptRoot 'known-addresses.txt')
        $files += (Join-Path $GiteaRoot 'known-addresses.txt')
    }
    foreach ($f in $files) {
        if (-not (Test-Path $f)) { continue }
        $t = Read-TextFile $f
        if ($null -eq $t) { continue }
        foreach ($line in ($t -split "`r?`n")) {
            $v = $line.Trim()
            if ($v -eq '' -or $v.StartsWith('#')) { continue }
            if ($v -match '^\d{1,3}(\.\d{1,3}){3}$' -and ($set -notcontains $v)) {
                $set.Add($v) | Out-Null
            }
        }
    }
    if ($oldDom -and ($set -notcontains $oldDom)) { $set.Add($oldDom) | Out-Null }
    return @($set)
}

if ([string]::IsNullOrWhiteSpace($Address)) {
    # Auto-detect the address this machine actually has NOW. The whole point of
    # this script is to survive DHCP drift, and after a drift the DOMAIN in
    # app.ini is exactly the stale value we want to replace - so it must not
    # be used as the target. Fall back to it only when detection fails.
    $detected = Get-LanIPv4
    if ($detected) {
        $Address = $detected
        Note ('Address auto-detected from the LAN interface (default route).')
    } else {
        $Address = $oldAddress
        Note 'Could not detect the LAN address; keeping the DOMAIN from app.ini.'
    }
}
if ([string]::IsNullOrWhiteSpace($Address)) {
    Note 'ABORTED: no target address could be determined.'
    $log | Set-Content -Path $Report -Encoding UTF8
    exit 1
}
Note ("Target address           : " + $Address)

# ---------------------------------------------------------------- app.ini ---
if ($haveIni) {
    $iniNew = $iniText
    $iniNew = [regex]::Replace($iniNew, '(?m)^(\s*DOMAIN\s*=\s*)\S+',   ('${1}' + $Address))
    # Rebuild ROOT_URL outright: rewriting only the host would drop the ":3000"
    # suffix, and Gitea then generates clone URLs without the port.
    $iniNew = [regex]::Replace($iniNew, '(?m)^(\s*ROOT_URL\s*=\s*)\S+\s*$', ('${1}' + "http://${Address}:${Port}/"))
    if ($iniNew -ne $iniText) {
        Write-TextFile $appIni $iniNew (Has-Bom $appIni)
        Note 'app.ini updated (DOMAIN + ROOT_URL).'
    } else {
        Note 'app.ini already correct.'
    }
}

# ----------------------------------------------- project repositories ------
# Located by marker file so no non-ASCII path has to be written literally.
# Computed BEFORE the text-file sweep, because the sweep needs to know every
# repository copy of these documents.
$repoRoots = @()
$candidates = @()
foreach ($base in @('C:\ShTech', 'D:\')) {
    if (Test-Path $base) { $candidates += (Get-ChildItem -Path $base -Directory -ErrorAction SilentlyContinue) }
}
# Also consider the repository this script itself lives in.
$here = (Resolve-Path $PSScriptRoot).Path
for ($i = 0; $i -lt 4 -and $here; $i++) {
    $candidates += (Get-Item $here)
    $parent = Split-Path $here -Parent
    if (-not $parent -or $parent -eq $here) { break }
    $here = $parent
}
foreach ($cand in $candidates) {
    if (-not $cand) { continue }
    $root = if ($cand.PSIsContainer) { $cand.FullName } else { $cand.DirectoryName }
    if (-not $root) { continue }
    if (Test-Path (Join-Path $root 'bootstrap.sh')) {
        if ($repoRoots -notcontains $root) { $repoRoots += $root }
    }
}
Note ("Project repo roots found  : " + ($repoRoots -join ' | '))

# ------------------------------------------------- Gitea side text files ---
# Update the installed copy AND the repository copy (deploy/gitea). Keeping
# only one of them in sync is how the two copies drift apart in the first
# place: the install dir gets the live address, the repo copy keeps the old
# one, and a student reading the repo copy is told the wrong URL.
$giteaRoots = @($GiteaRoot)
foreach ($r in $repoRoots) {
    $repoCopy = Join-Path $r 'deploy\gitea'
    if ((Test-Path $repoCopy) -and ($giteaRoots -notcontains $repoCopy)) {
        $giteaRoots += $repoCopy
    }
}
Note ('Text file roots          : ' + ($giteaRoots -join ' | '))

# Known addresses: every address this server has been reachable under.
$known = Get-KnownAddresses $oldAddress
Note ('Known server addresses   : ' + ($known -join ', '))
$stale = @($known | Where-Object { $_ -ne $Address })
if ($stale.Count -gt 0) {
    Note ('Stale addresses to heal  : ' + ($stale -join ', '))
} else {
    Note 'Stale addresses to heal  : (none)'
}

# Files that must never be rewritten by the address sweep.
$excludedNames = @('known-addresses.txt')

# The script and document copies under deploy\gitea and in the install
# directory only ever mention live addresses, so every known address is
# rewritten there, bare ones included.
foreach ($root in $giteaRoots) {
    $files = Get-ChildItem -Path $root -File -ErrorAction SilentlyContinue |
        Where-Object { $_.Extension -in @('.md', '.txt', '.cmd', '.ps1') } |
        Where-Object { $_.FullName -ne $Report -and $excludedNames -notcontains $_.Name } |
        Where-Object { $_.Name -notlike '*-result.txt' } |
        Select-Object -ExpandProperty FullName
    foreach ($c in (Replace-KnownAddresses $files $known $Address)) { Note ("  updated: " + $c) }
}

# ------------------------------------------------------- git remotes --------
$origin = "http://${Address}:${Port}/${RepoPath}"
foreach ($r in $repoRoots) {
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) { Note 'git not found; skipping origin update.'; break }
    $out = & git -C $r remote set-url origin $origin 2>&1
    if ($LASTEXITCODE -eq 0) {
        Note ("  origin -> " + $origin + "   (" + $r + ")")
    } else {
        Note ("  origin FAILED on " + $r + " : " + ($out -join ' '))
    }
}

# Delivery documents and live manuals inside each repository.
# Dated round reports (docs\NN-*) keep the address that was true when they
# were written, so they are skipped.
foreach ($r in $repoRoots) {
    $files = @()
    foreach ($sub in @('delivery', 'docs')) {
        $dir = Join-Path $r $sub
        if (-not (Test-Path $dir)) { continue }
        $files += Get-ChildItem -Path $dir -File -Filter '*.md' -ErrorAction SilentlyContinue |
                  Where-Object { -not (Test-SkipFile (Get-RelPath $r $_.FullName) $SkipFilePatterns) } |
                  Select-Object -ExpandProperty FullName
    }
    $files += Get-ChildItem -Path $r -File -Filter '*.md' -ErrorAction SilentlyContinue |
              Select-Object -ExpandProperty FullName
    foreach ($c in (Replace-KnownUrls $files $known $Address)) { Note ("  updated: " + $c) }
}

# ------------------------------------------------------- restart Gitea ------
$exe = Join-Path $GiteaRoot 'gitea.exe'
if (-not (Test-Path $exe)) {
    Note ('gitea.exe not found under ' + $GiteaRoot + ' - server restart skipped.')
} else {
    $running = Get-Process gitea -ErrorAction SilentlyContinue
    if ($running) {
        Note ('Stopping Gitea PID ' + ($running.Id -join ','))
        $running | Stop-Process -Force
        Start-Sleep -Seconds 3
    }
    Note 'Starting Gitea with the updated app.ini.'
    $env:GITEA_WORK_DIR = Join-Path $GiteaRoot 'data'
    Start-Process -FilePath $exe `
                  -ArgumentList '--config', $appIni, 'web' `
                  -WorkingDirectory $GiteaRoot `
                  -WindowStyle Minimized | Out-Null

    $up = $false
    for ($i = 0; $i -lt 30; $i++) {
        Start-Sleep -Seconds 2
        try {
            $null = Invoke-WebRequest ("http://${Address}:${Port}/api/v1/version") -UseBasicParsing -TimeoutSec 5
            $up = $true
            break
        } catch { }
    }
    if ($up) {
        Note ("Gitea is serving on http://${Address}:${Port}")
    } else {
        Note 'WARNING: Gitea did not answer on the target address within 60s.'
    }
}

# ------------------------------------------------------------ verify -------
try {
    $r = Invoke-WebRequest ("http://${Address}:${Port}/api/v1/version") -UseBasicParsing -TimeoutSec 10
    Note ('  /api/v1/version -> HTTP ' + $r.StatusCode + ' ' + $r.Content)
} catch {
    Note ('  /api/v1/version -> FAIL ' + $_.Exception.Message)
}

foreach ($r in $repoRoots) {
    $out = & git -C $r ls-remote origin 2>&1
    $refs = @($out | Where-Object { $_ -match '^[0-9a-f]{40}' })
    if ($LASTEXITCODE -eq 0) {
        Note ('  ls-remote OK, ' + $refs.Count + ' refs   (' + $r + ')')
    } else {
        Note ('  ls-remote FAIL (' + $r + ') : ' + ($out -join ' '))
    }
}

Note ''
Note ('Report written to ' + $Report)
$log | Set-Content -Path $Report -Encoding UTF8
