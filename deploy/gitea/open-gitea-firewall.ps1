# Open Windows Firewall for the Gitea code server and make the LAN trusted.
#
# Why this exists: a student on another machine could not reach
# http://<server>:3000 even though Gitea answered locally. Two independent
# causes were found on the server:
#   1. No inbound allow rule existed for port 3000 at all.
#   2. The Ethernet connection was categorised as a PUBLIC network, and the
#      public profile defaults to blocking all inbound connections.
#
# This script needs administrator rights. Run open-gitea-firewall.cmd
# (double-click) - it re-launches itself elevated through UAC.
#
# Pure ASCII: Windows PowerShell 5.1 reads .ps1 as GBK without a BOM, and any
# non-ASCII literal would corrupt the quoting.

param(
    [int]$Port = 3000,
    [string]$GiteaExe = '',
    # Network adapter that hosts the classroom LAN. Empty = the adapter that
    # owns the default route.
    [string]$AdapterName = ''
)

$ErrorActionPreference = 'Continue'

function Say([string]$m) { Write-Host $m }

# ------------------------------------------------------------ elevation ----
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$admin = (New-Object Security.Principal.WindowsPrincipal $identity).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) {
    Say 'Administrator rights are required to change firewall rules.'
    Say 'Re-running elevated - approve the UAC prompt.'
    if ($GiteaExe) {
        Start-Process -FilePath 'powershell.exe' -Verb RunAs -ArgumentList @(
            '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"",
            '-Port', $Port, '-GiteaExe', "`"$GiteaExe`"")
    } else {
        Start-Process -FilePath 'powershell.exe' -Verb RunAs -ArgumentList @(
            '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"",
            '-Port', $Port)
    }
    exit $LASTEXITCODE
}

# ------------------------------------------------------------- locate ------
if (-not $GiteaExe) { $GiteaExe = Join-Path $PSScriptRoot 'gitea.exe' }

$target = "TCP port $Port"
if (Test-Path $GiteaExe) {
    $ruleParams = @{
        Name        = 'Gitea Code Server (TCP 3000)'
        DisplayName = 'Gitea Code Server (TCP 3000)'
        Direction   = 'Inbound'
        Action      = 'Allow'
        Program     = $GiteaExe
        Protocol    = 'TCP'
        LocalPort   = $Port
        Profile     = 'Any'
    }
    $target = "gitea.exe on TCP $Port"
} else {
    Say ('gitea.exe not found at ' + $GiteaExe + ' - creating a port rule instead.')
    $ruleParams = @{
        Name        = 'Gitea Code Server (TCP 3000)'
        DisplayName = 'Gitea Code Server (TCP 3000)'
        Direction   = 'Inbound'
        Action      = 'Allow'
        Protocol    = 'TCP'
        LocalPort   = $Port
        Profile     = 'Any'
    }
}

# ------------------------------------------------------------- firewall ----
$existing = Get-NetFirewallRule -Name 'Gitea Code Server (TCP 3000)' -ErrorAction SilentlyContinue
if ($existing) {
    Say ('Rule already exists (Enabled=' + $existing.Enabled + ') - updating it.')
    Set-NetFirewallRule @ruleParams -ErrorAction SilentlyContinue | Out-Null
    if (-not $existing.Enabled) { Enable-NetFirewallRule -Name $ruleParams.Name }
} else {
    New-NetFirewallRule @ruleParams | Out-Null
    if ($LASTEXITCODE -ne 0 -and -not (Get-NetFirewallRule -Name $ruleParams.Name -ErrorAction SilentlyContinue)) {
        Say 'FAILED to create the firewall rule.'
        exit 1
    }
    Say ('Created inbound allow rule for ' + $target)
}

# --------------------------------------------------- network category ------
# A LAN with no internet-facing services should be Private. On Public the
# firewall blocks inbound by default and every future app has to be opened
# one by one.
$idx = $null
if ($AdapterName) {
    $idx = (Get-NetAdapter -Name $AdapterName -ErrorAction SilentlyContinue).ifIndex
}
if (-not $idx) {
    $route = Get-NetRoute -AddressFamily IPv4 -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue |
             Where-Object { $_.NextHop -ne '0.0.0.0' } |
             Sort-Object RouteMetric | Select-Object -First 1
    if ($route) { $idx = $route.InterfaceIndex }
}
if ($idx) {
    $prof = Get-NetConnectionProfile -InterfaceIndex $idx -ErrorAction SilentlyContinue
    if ($prof) {
        if ($prof.NetworkCategory -ne 'Private') {
            Say ('Network "' + $prof.Name + '" is ' + $prof.NetworkCategory + ' - switching to Private.')
            Set-NetConnectionProfile -InterfaceIndex $idx -NetworkCategory Private -ErrorAction SilentlyContinue
        } else {
            Say ('Network "' + $prof.Name + '" is already Private.')
        }
    } else {
        Say 'No connection profile on the default-route adapter; skipping category change.'
    }
}

# ------------------------------------------------------------- verify ------
Say ''
Say 'Verification:'
$rule = Get-NetFirewallRule -Name $ruleParams.Name -ErrorAction SilentlyContinue
if ($rule) {
    $pf = Get-NetFirewallPortFilter -AssociatedNetFirewallRule $rule -ErrorAction SilentlyContinue
    Say ('  rule      : Enabled=' + $rule.Enabled + ' Action=' + $rule.Action +
         ' Profile=' + ($rule.Profile -join '+') + ' LocalPort=' + ($pf.LocalPort -join ','))
} else {
    Say '  rule      : MISSING'
}
foreach ($p in (Get-NetFirewallProfile)) {
    Say ('  profile   : ' + $p.Name + ' Enabled=' + $p.Enabled + ' DefaultInbound=' + $p.DefaultInboundAction)
}
if ($idx) {
    $prof2 = Get-NetConnectionProfile -InterfaceIndex $idx -ErrorAction SilentlyContinue
    if ($prof2) { Say ('  category  : ' + $prof2.Name + ' = ' + $prof2.NetworkCategory) }
}
$lan = ''
$route = Get-NetRoute -AddressFamily IPv4 -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue |
         Where-Object { $_.NextHop -ne '0.0.0.0' } | Sort-Object RouteMetric | Select-Object -First 1
if ($route) {
    $ip = Get-NetIPAddress -InterfaceIndex $route.InterfaceIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue |
          Where-Object { $_.IPAddress -notlike '169.254*' } | Select-Object -First 1
    if ($ip) { $lan = $ip.IPAddress }
}
if ($lan) {
    try {
        $r = Invoke-WebRequest ("http://${lan}:${Port}/api/v1/version") -UseBasicParsing -TimeoutSec 10
        Say ('  local HTTP: http://' + $lan + ':' + $Port + ' -> ' + $r.StatusCode + ' ' + $r.Content)
    } catch {
        Say ('  local HTTP: FAIL ' + $_.Exception.Message)
    }
    Say ''
    Say ('Students must use http://' + $lan + ':' + $Port + ' - tell them the exact address.')
}
Say 'Done. From a student machine re-test:  Test-NetConnection <address> -Port 3000'
exit 0
