# Grant a registered student write access to the project repository.
#
# Pure ASCII on purpose: Windows PowerShell 5.1 reads .ps1 files as GBK unless
# they carry a UTF-8 BOM, so any non-ASCII literal here would be mangled into
# broken quoting.
#
# Workflow on the server:
#   1. the student registers at /user/sign_up (registration is enabled)
#   2. the student sends their username to the teacher
#   3. the teacher runs this script with that username
#   4. the student can now `git push`
#
# Pulling (clone / fetch / pull) needs no account at all - the repository is
# public inside the classroom LAN.
#
# Usage:
#   .\grant-student-access.ps1 -User zhangsan
#   .\grant-student-access.ps1 -User zhangsan -Repo al/ShangQuant -Mode write
#   .\grant-student-access.ps1 -User zhangsan -List      # show what they have

param(
    [Parameter(Mandatory = $true)][string]$User,
    [string]$Repo = 'al/ShangQuant',
    [ValidateSet('read', 'write', 'admin')][string]$Mode = 'write',
    # Admin token. Empty = read it from the install dir's admin-credentials.txt.
    [string]$Token = '',
    [string]$BaseUrl = '',
    [int]$Port = 3000,
    [switch]$List
)

$ErrorActionPreference = 'Continue'

function Note([string]$m) { Write-Host $m }

if (-not $BaseUrl) {
    # Prefer the address Gitea itself is configured with, so this script keeps
    # working after the machine's IP changes.
    $appIni = Join-Path $PSScriptRoot 'custom\conf\app.ini'
    $domain = ''
    if (Test-Path $appIni) {
        $ini = [System.IO.File]::ReadAllText($appIni)
        if ($ini -match '(?m)^\s*DOMAIN\s*=\s*(\S+)') { $domain = $Matches[1] }
    }
    if (-not $domain) {
        $route = Get-NetRoute -AddressFamily IPv4 -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue |
                 Where-Object { $_.NextHop -ne '0.0.0.0' } | Sort-Object RouteMetric | Select-Object -First 1
        if ($route) {
            $ip = Get-NetIPAddress -InterfaceIndex $route.InterfaceIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue |
                  Where-Object { $_.IPAddress -notlike '169.254*' } | Select-Object -First 1
            if ($ip) { $domain = $ip.IPAddress }
        }
    }
    if (-not $domain) { Note 'ERROR: cannot determine the Gitea address.'; exit 1 }
    $BaseUrl = "http://${domain}:${Port}"
}
Note ("Server : " + $BaseUrl)

if (-not $Token) {
    $credFile = Join-Path $PSScriptRoot 'admin-credentials.txt'
    if (-not (Test-Path $credFile)) {
        Note ("ERROR: no admin token. Pass -Token, or put admin-credentials.txt next to this script.")
        exit 1
    }
    $m = [regex]::Match([System.IO.File]::ReadAllText($credFile), '\b([0-9a-f]{40})\b')
    if (-not $m.Success) { Note 'ERROR: could not read the token from admin-credentials.txt.'; exit 1 }
    $Token = $m.Groups[1].Value
}

$headers = @{ Authorization = "token $Token" }

function Api([string]$method, [string]$path, $body) {
    try {
        $json = if ($null -ne $body) { $body | ConvertTo-Json -Depth 6 } else { $null }
        $resp = Invoke-RestMethod -Uri ($BaseUrl + '/api/v1' + $path) -Method $method `
                -Headers $headers -ContentType 'application/json' -Body $json -TimeoutSec 30
        return $resp
    } catch {
        $msg = $_.Exception.Message
        if ($_.Exception.Response) {
            try {
                $sr = New-Object System.IO.StreamReader($_.Exception.Response.GetResponseStream())
                $msg = $sr.ReadToEnd()
                $sr.Close()
            } catch { }
        }
        throw ("API {0} {1} failed: {2}" -f $method, $path, $msg)
    }
}

# ------------------------------------------------------------- target user ---
try {
    $target = Api 'GET' ("/users/{0}" -f [uri]::EscapeDataString($User)) $null
} catch {
    Note ("ERROR: no such user '{0}'." -f $User)
    Note 'Ask the student to register first at /user/sign_up, then re-run with their username.'
    exit 1
}
Note ("User    : {0}  (id={1}, admin={2}, restricted={3})" -f $target.login, $target.id, $target.is_admin, $target.is_restricted)

# ------------------------------------------------------------- repo state ---
# NOTE: do not name this $repo - PowerShell variable names are case
# insensitive, so $repo would overwrite the $Repo parameter above and the
# path would end up stringifying the whole repo object.
try {
    $repoInfo = Api 'GET' ("/repos/{0}" -f $Repo) $null
} catch {
    Note ("ERROR: cannot read repo {0}: {1}" -f $Repo, $_.Exception.Message)
    exit 1
}
Note ("Repo    : {0}  private={1}  default_branch={2}" -f $repoInfo.full_name, $repoInfo.private, $repoInfo.default_branch)

if ($List) {
    try {
        $collabs = Api 'GET' ("/repos/{0}/collaborators" -f $Repo) $null
        Note ''
        Note 'Current collaborators:'
        foreach ($c in $collabs) {
            # The collaborators list returns plain user objects with no
            # permission field. The per-user endpoint is the one that reports it.
            $perm = '?'
            try {
                $p = Api 'GET' ("/repos/{0}/collaborators/{1}/permission" -f $Repo, [uri]::EscapeDataString($c.login)) $null
                if ($p -and $p.permission) { $perm = $p.permission }
            } catch { $perm = '(read or none)' }
            Note ("   {0,-24} permission={1}" -f $c.login, $perm)
        }
    } catch {
        Note ("Cannot list collaborators: " + $_.Exception.Message)
    }
    exit 0
}

$modeMap = @{ 'read' = 'read'; 'write' = 'write'; 'admin' = 'admin' }
$payload = @{ permission = $modeMap[$Mode] }
try {
    $res = Api 'PUT' ("/repos/{0}/collaborators/{1}" -f $Repo, [uri]::EscapeDataString($User)) $payload
    Note ("OK: {0} now has '{1}' access to {2}." -f $User, $Mode, $Repo)
    Note ("They can push after running: git push    (on their own branch or main)")
} catch {
    Note ("ERROR: granting access failed: " + $_.Exception.Message)
    exit 1
}
