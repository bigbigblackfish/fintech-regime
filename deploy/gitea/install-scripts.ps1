# Deploy the Gitea scripts and documents from the repository into the
# install directory, so the two copies can never drift apart again.
#
# Why this exists: the installed copy under C:\ShTech\gitea and the versioned
# copy under deploy\gitea are the same files. Until now they were edited by
# hand, and they did drift - the install copy kept an old student guide that
# had no clone/pull instructions, while the repository copy kept an address
# that no longer existed. This script makes the repository the single source
# of truth and reports what it changed.
#
# Pure ASCII on purpose: Windows PowerShell 5.1 reads .ps1 files as GBK unless
# they carry a UTF-8 BOM, so any non-ASCII literal here would be mangled into
# broken quoting. Chinese file names are discovered by pattern, never written
# out literally.
#
# The install directory owns gitea.exe, data\, custom\conf\app.ini and
# admin-credentials.txt. This script never touches them.
#
# No administrator rights needed.

param(
    # Where Gitea is installed.
    [string]$InstallDir = 'C:\ShTech\gitea',
    # Repository root. Empty = located automatically via the bootstrap.sh marker.
    [string]$RepoRoot = '',
    # Report only, do not write anything. Exit code 1 when drift is found.
    [switch]$Check
)

$ErrorActionPreference = 'Continue'

function Say([string]$m) { Write-Host $m }

# ---------------------------------------------------------- locate repo -----
# Located by a marker file so that no non-ASCII path has to be written
# literally.
function Find-RepoRoot {
    $candidates = @()
    foreach ($base in @('C:\ShTech', 'D:\')) {
        if (-not (Test-Path $base)) { continue }
        $candidates += (Get-ChildItem -Path $base -Directory -ErrorAction SilentlyContinue)
    }
    foreach ($c in $candidates) {
        if (Test-Path (Join-Path $c.FullName 'bootstrap.sh')) { return $c.FullName }
        if (Test-Path (Join-Path $c.FullName 'deploy\gitea')) { return $c.FullName }
    }
    return ''
}

if (-not $RepoRoot) { $RepoRoot = Find-RepoRoot }
if (-not $RepoRoot) {
    Say 'Could not locate the repository root. Pass -RepoRoot explicitly.'
    exit 2
}
$RepoRoot = (Resolve-Path $RepoRoot).Path
$src = Join-Path $RepoRoot 'deploy\gitea'
if (-not (Test-Path $src)) {
    Say ('No deploy\gitea directory under ' + $RepoRoot)
    exit 2
}
if (-not (Test-Path $InstallDir)) {
    Say ('Install directory not found: ' + $InstallDir)
    exit 2
}

Say ('Repository copy : ' + $src)
Say ('Install dir     : ' + (Resolve-Path $InstallDir).Path)
Say ''

# ------------------------------------------------------------ helpers -------
# Convert line endings to the form git would check out for this path:
# CRLF for the command and script files, LF for everything else.
function Normalize-LineEndings([byte[]]$bytes, [string]$ext) {
    $hasBom = ($bytes.Length -ge 3 -and $bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF)
    $enc = New-Object System.Text.UTF8Encoding($hasBom)
    $text = $enc.GetString($bytes)
    $text = $text -replace "`r`n", "`n"
    if ($ext -in @('.cmd', '.bat', '.ps1')) { $text = $text -replace "`n", "`r`n" }
    return $enc.GetBytes($text)
}

# Normalized content hash, computed the same way git computes it: the text
# filters of .gitattributes are applied, so CRLF and LF compare equal.
# "--path" tells git which .gitattributes rules apply, which is why the file
# cannot be fed through stdin (PowerShell has no input redirection).
function Get-NormalizedHash([string]$repoRoot, [string]$relPath, [string]$absPath) {
    $out = & git -C $repoRoot hash-object --path=$relPath -- $absPath 2>$null
    if ($LASTEXITCODE -ne 0) { return '' }
    return ($out | Select-Object -First 1).Trim()
}

# -------------------------------------------------------------- deploy ------
$files = Get-ChildItem -Path $src -File -ErrorAction SilentlyContinue |
         Where-Object { $_.Name -notlike '*-result.txt' } |
         Sort-Object Name

$updated = 0
$unchanged = 0
$failed = 0
$rows = @()

foreach ($f in $files) {
    $ext = $f.Extension.ToLowerInvariant()
    $dst = Join-Path $InstallDir $f.Name

    $srcBytes = [System.IO.File]::ReadAllBytes($f.FullName)
    $newBytes = Normalize-LineEndings $srcBytes $ext

    $status = 'same'
    if (-not (Test-Path $dst)) {
        $status = 'new'
    } else {
        $dstBytes = [System.IO.File]::ReadAllBytes($dst)
        $identical = ($dstBytes.Length -eq $newBytes.Length)
        if ($identical) {
            for ($i = 0; $i -lt $newBytes.Length; $i++) {
                if ($dstBytes[$i] -ne $newBytes[$i]) { $identical = $false; break }
            }
        }
        if (-not $identical) { $status = 'drift' }
    }

    if ($status -eq 'same') {
        $unchanged++
    } else {
        if (-not $Check) {
            try {
                [System.IO.File]::WriteAllBytes($dst, $newBytes)
                $status = 'updated'
            } catch {
                Say ('  FAILED to write ' + $dst + ' : ' + $_.Exception.Message)
                $failed++
                $rows += ,@($f.Name, 'FAILED')
                continue
            }
        }
        $updated++
    }
    $rows += ,@($f.Name, $status)
}

foreach ($r in $rows) {
    Say ('  {0,-36} {1}' -f $r[0], $r[1])
}

# ------------------------------------------------------------- verify -------
Say ''
$bad = 0
foreach ($f in $files) {
    $rel = 'deploy/gitea/' + $f.Name
    $dst = Join-Path $InstallDir $f.Name
    if (-not (Test-Path $dst)) {
        Say ('  MISSING in install dir: ' + $f.Name)
        $bad++
        continue
    }
    $h1 = Get-NormalizedHash $RepoRoot $rel $f.FullName
    $h2 = Get-NormalizedHash $RepoRoot $rel $dst
    if ($h1 -and $h2 -and $h1 -ne $h2) {
        Say ('  CONTENT MISMATCH: ' + $f.Name + '  repo=' + $h1.Substring(0, 8) + ' install=' + $h2.Substring(0, 8))
        $bad++
    }
}

Say ''
Say ('Files handled : ' + $files.Count)
if ($Check) {
    Say ('Would change  : ' + $updated + '   (check-only mode: nothing was written)')
} else {
    Say ('Changed       : ' + $updated)
}
Say ('Already equal : ' + $unchanged)
if ($failed -gt 0) { Say ('Write failures : ' + $failed) }

if ($bad -gt 0) {
    Say ('VERIFY_FAILED: ' + $bad + ' file(s) do not match the repository.')
    exit 1
}
Say 'VERIFY_OK: the install directory matches the repository copy.'
exit 0
