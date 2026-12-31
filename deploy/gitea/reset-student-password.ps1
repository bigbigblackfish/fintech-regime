# Reset a student's Gitea password as site administrator.
#
# Why: self-registered student accounts usually have no working email, so
# the "forgot password" page can never help them. The admin reset path does
# NOT require an email. Verified end-to-end on Gitea 28.1.0 (2026-11-22):
#   PATCH /api/v1/admin/users/{user} with {"password": "..."} returns 200,
#   the old password stops working (401), the new one authenticates over
#   the API and over git-http immediately, no forced-change gate is added.
#
# Usage:
#   .\reset-student-password.ps1 -User someuser
#       -> generates a temp password and prints it once. Give it to the
#          student over chat, not in a public channel.
#   .\reset-student-password.ps1 -User someuser -Password 'TheNewPass'
#   .\reset-student-password.ps1 -User someuser -MustChange
#       -> forces the student to change it at next web login. Note: while
#          that flag is set, API/git logins are blocked with 403 until the
#          change is done in the web UI.
#
# Reads the admin login from admin-credentials.txt next to this script
# (label lines are located via unicode escapes so this file stays ASCII).
# No administrator rights needed for the OS, only the Gitea site-admin
# account.

param(
    [Parameter(Mandatory = $true)][string]$User,
    [string]$Password = '',
    # Force a password change at next web login (blocks git until done).
    [switch]$MustChange,
    [string]$GiteaRoot = $PSScriptRoot,
    [string]$BaseUrl = ''
)

$ErrorActionPreference = 'Stop'

function Die([string]$m) { Write-Host ('ERROR: ' + $m) -ForegroundColor Red; exit 1 }
function Say([string]$m) { Write-Host $m }

# ---------------------------------------------------------------- config ---
$credFile = Join-Path $GiteaRoot 'admin-credentials.txt'
if (-not (Test-Path $credFile)) { Die ('admin credentials not found: ' + $credFile) }

$lines = [System.IO.File]::ReadAllLines($credFile, [System.Text.Encoding]::UTF8)
# Labels are Chinese; build them from code points to keep this file ASCII.
$lblUser  = [regex]::Unescape('\u7528\u6237\u540d')              # username label
$lblPass  = [regex]::Unescape('\u521d\u59cb\u5bc6\u7801')        # initial password label
$lblUrl   = [regex]::Unescape('\u670d\u52a1\u5730\u5740')        # service address label

function Get-CredValue([string]$label) {
    foreach ($l in $lines) {
        $t = $l.Trim()
        if ($t.StartsWith($label)) {
            $i = $t.IndexOf(':'); if ($i -lt 0) { $i = $t.IndexOf([char]0xFF1A) }
            if ($i -ge 0) { return $t.Substring($i + 1).Trim() }
        }
    }
    return ''
}

$adminUser = Get-CredValue $lblUser
$adminPass = Get-CredValue $lblPass
if (-not $adminUser -or -not $adminPass) { Die 'could not parse admin user/password from admin-credentials.txt' }

if (-not $BaseUrl) {
    $addr = Get-CredValue $lblUrl
    if ($addr -match '^(https?://[^\s]+)') { $BaseUrl = $Matches[1].TrimEnd('/') }
}
# Last resort: read DOMAIN from app.ini.
if (-not $BaseUrl) {
    $ini = Join-Path $GiteaRoot 'custom\conf\app.ini'
    if (Test-Path $ini) {
        $dom = ''
        foreach ($l in [System.IO.File]::ReadAllLines($ini, [System.Text.Encoding]::UTF8)) {
            if ($l -match '^\s*DOMAIN\s*=\s*(\S+)') { $dom = $Matches[1] }
        }
        if ($dom) { $BaseUrl = 'http://' + $dom + ':3000' }
    }
}
if (-not $BaseUrl) { Die 'Gitea base URL unknown; pass -BaseUrl http://<ip>:3000' }

# ------------------------------------------------------------- password ---
if (-not $Password) {
    # Machine-readable temp password: unambiguous alphabet, meets typical
    # Gitea complexity (upper, lower, digit, punctuation).
    $alpha = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz23456789'
    $rand  = -join ((1..12) | ForEach-Object { $alpha[(Get-Random -Maximum $alpha.Length)] })
    $Password = 'Gt-' + $rand + '-7x'
}

# ---------------------------------------------------------------- reset ---
$pair  = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes("${adminUser}:${adminPass}"))
$hdr   = @{ Authorization = "Basic $pair" }
$body  = @{ password = $Password }
if ($MustChange) { $body['must_change_password'] = $true }
$json  = $body | ConvertTo-Json

$target = "$BaseUrl/api/v1/admin/users/$([uri]::EscapeDataString($User))"
try {
    Invoke-RestMethod -Method Patch -Uri $target -Headers $hdr `
        -ContentType 'application/json' -Body ([System.Text.Encoding]::UTF8.GetBytes($json)) | Out-Null
} catch {
    $msg = $_.ErrorDetails.Message
    if (-not $msg) { $msg = $_.Exception.Message }
    Die ("reset failed: " + $msg)
}
Say ("Password reset OK for user '" + $User + "' at " + $BaseUrl)

# ------------------------------------------------------------ verify log ---
$pair2 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes("${User}:${Password}"))
try {
    $me = Invoke-RestMethod "$BaseUrl/api/v1/user" -Headers @{ Authorization = "Basic $pair2" }
    Say ("verify: user login works (id=" + $me.id + "), git push/pull ready to use")
    if ($MustChange) { Say 'NOTE: must-change flag is set - the student must change it in the web UI before git will work.' }
} catch {
    Say 'verify: login probe failed (may be normal with -MustChange set).'
}

Say ''
Say ('Give the student this password ONCE (private chat, not the class group):')
Say ('  user: ' + $User)
Say ('  pass: ' + $Password)
