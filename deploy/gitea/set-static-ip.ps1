# Convert the Ethernet adapter from DHCP to a static IP, then sync the new
# address into Gitea, the delivery documents and both git remotes.
#
# Pure ASCII on purpose: Windows PowerShell 5.1 reads .ps1 files as GBK unless
# they carry a UTF-8 BOM, so any non-ASCII literal here would be mangled into
# broken quoting. The adapter is located by MAC address for the same reason -
# the interface display name is Chinese and must not be a literal.
#
# Paths are relative to this script's own directory ($PSScriptRoot), so the
# same file works both from the installed location (C:\ShTech\gitea) and from
# the repository copy (deploy\gitea).
#
# Default behaviour: lock down the address DHCP currently handed out, so
# routing and DNS stay exactly as they were. Pass -StaticIp to pick another
# one. The address is checked for conflicts first, because a stale address
# that has since been handed to another machine would break the network.
#
# After the NIC change, sync-gitea-address.ps1 rewrites app.ini (DOMAIN and
# ROOT_URL), the Gitea documents, the delivery documents and the git remotes,
# then restarts Gitea and verifies that git ls-remote still works.

param(
    [string]$StaticIp = '',
    [string]$Mask      = '255.255.255.0',
    [string]$Gateway   = '192.168.0.1',
    [string]$Dns1      = '116.228.111.118',
    [string]$Dns2      = '180.168.255.18',
    [string]$TargetMac = 'F0-4E-A4-3A-AE-D1',
    [int]$Port         = 3000,
    [string]$GiteaRoot = $PSScriptRoot,
    [string]$Report    = '',
    [switch]$DryRun
)

$ErrorActionPreference = 'Continue'

if (-not $Report) { $Report = Join-Path $PSScriptRoot 'set-static-ip-result.txt' }

$log = New-Object System.Collections.Generic.List[string]
function Note([string]$m) { $log.Add($m) | Out-Null; Write-Host $m }

function Save-Report {
    $log | Set-Content -Path $Report -Encoding UTF8
    Write-Host ''
    Write-Host ("Report written to " + $Report)
}

$admin = ([Security.Principal.WindowsPrincipal] `
          [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
          [Security.Principal.WindowsBuiltInRole]::Administrator)
Note ("Elevated (admin) = " + $admin)
if (-not $admin) {
    Note 'ABORTED: must run as administrator.'
    Save-Report
    exit 1
}

$adapter = Get-NetAdapter | Where-Object { $_.MacAddress -eq $TargetMac }
if (-not $adapter) {
    Note ("ABORTED: no adapter with MAC " + $TargetMac)
    Save-Report
    exit 1
}
$ifName = $adapter.Name
Note ("Adapter    : " + $ifName)
Note ("MAC        : " + $adapter.MacAddress)

$current = Get-NetIPAddress -InterfaceAlias $ifName -AddressFamily IPv4 -ErrorAction SilentlyContinue |
           Where-Object { $_.IPAddress -notlike '169.254*' } |
           Select-Object -First 1
if (-not $current) {
    Note 'ABORTED: the adapter has no usable IPv4 address.'
    Save-Report
    exit 1
}
$currentIp = $current.IPAddress
Note ("Current IP : " + $currentIp + "  (source=" + $current.PrefixOrigin + ")")

if ([string]::IsNullOrWhiteSpace($StaticIp)) { $StaticIp = $currentIp }
Note ("Target IP  : " + $StaticIp)

# ---------------------------------------------------------- conflict check ---
# The address we are about to take must not already be in use by a different
# device on the LAN. A neighbour entry with a foreign MAC means it is.
$conflict = $false
if ($StaticIp -ne $currentIp) {
    $nbr = Get-NetNeighbor -InterfaceAlias $ifName -AddressFamily IPv4 -IPAddress $StaticIp -ErrorAction SilentlyContinue |
           Where-Object { $_.State -in @('Reachable', 'Stale', 'Delay', 'Probe', 'Permanent') -and $_.LinkLayerAddress }
    foreach ($n in $nbr) {
        if ($n.LinkLayerAddress -ne $TargetMac) {
            Note ("CONFLICT: " + $StaticIp + " is already held by MAC " + $n.LinkLayerAddress + " (state=" + $n.State + ")")
            $conflict = $true
        }
    }
    if (-not $conflict) {
        $reply = Test-Connection -ComputerName $StaticIp -Count 1 -Quiet -ErrorAction SilentlyContinue
        if ($reply) {
            $arp = (arp -a $StaticIp 2>&1 | Select-String -Pattern '([0-9a-fA-F]{2}-){5}[0-9a-fA-F]{2}' | Select-Object -First 1)
            if ($arp) {
                Note ("CONFLICT: " + $StaticIp + " answers ping, ARP says " + $arp.Matches[0].Value)
                $conflict = $true
            } else {
                Note ("CONFLICT: " + $StaticIp + " answers ping but ARP gave no MAC; refusing to take it.")
                $conflict = $true
            }
        }
    }
    if (-not $conflict) {
        Note ("No conflict found for " + $StaticIp)
    }
} else {
    Note 'Target equals the address already in use; no conflict check needed.'
}

if ($conflict) {
    Note 'ABORTED: pick a free address (or let the script lock the current one) and run again.'
    Save-Report
    exit 2
}

if ($DryRun) {
    Note 'DRY RUN: stopping before the network change.'
    Save-Report
    exit 0
}

Note ''
Note '--- BEFORE ---'
Get-NetIPAddress -InterfaceAlias $ifName -AddressFamily IPv4 |
    ForEach-Object { Note ("  IP  " + $_.IPAddress + "/" + $_.PrefixLength + "  source=" + $_.PrefixOrigin) }
Get-NetIPInterface -InterfaceAlias $ifName -AddressFamily IPv4 |
    ForEach-Object { Note ("  DHCP = " + $_.Dhcp) }

Note ''
Note '--- DISABLE DHCP ---'
Set-NetIPInterface -InterfaceAlias $ifName -AddressFamily IPv4 -Dhcp Disabled
Note '  done'

Note ''
Note '--- SET STATIC ADDRESS ---'
$out = & netsh interface ipv4 set address name="$ifName" static $StaticIp $Mask $Gateway 2>&1
Note ('  ' + ($out -join ' '))

Note ''
Note '--- SET DNS ---'
$out = & netsh interface ipv4 set dnsservers name="$ifName" source=static address=$Dns1 primary 2>&1
Note ('  primary   ' + ($out -join ' '))
$out = & netsh interface ipv4 add dnsservers name="$ifName" address=$Dns2 index=2 2>&1
Note ('  secondary ' + ($out -join ' '))

Start-Sleep -Seconds 4

Note ''
Note '--- AFTER ---'
Get-NetIPAddress -InterfaceAlias $ifName -AddressFamily IPv4 |
    ForEach-Object { Note ("  IP  " + $_.IPAddress + "/" + $_.PrefixLength + "  source=" + $_.PrefixOrigin) }
Get-NetIPInterface -InterfaceAlias $ifName -AddressFamily IPv4 |
    ForEach-Object { Note ("  DHCP = " + $_.Dhcp) }

Note ''
Note '--- CONNECTIVITY ---'
if (Test-Connection -ComputerName $Gateway -Count 2 -Quiet) {
    Note ("  ping gateway " + $Gateway + " : OK")
} else {
    Note ("  ping gateway " + $Gateway + " : FAIL")
}
if (Test-Connection -ComputerName $StaticIp -Count 2 -Quiet) {
    Note ("  ping self " + $StaticIp + " : OK")
} else {
    Note ("  ping self " + $StaticIp + " : FAIL")
}
try {
    $r = Invoke-WebRequest ("http://" + $StaticIp + ":" + $Port + "/") -UseBasicParsing -TimeoutSec 10
    Note ("  gitea http  : " + $r.StatusCode)
} catch {
    Note ("  gitea http  : FAIL " + $_.Exception.Message)
}
try {
    $null = Resolve-DnsName -Name 'www.baidu.com' -Type A -ErrorAction Stop
    Note '  dns resolve : OK'
} catch {
    Note ('  dns resolve : FAIL ' + $_.Exception.Message)
}

# ------------------------------------------------- sync the new address -----
Note ''
Note '--- SYNC ADDRESS EVERYWHERE ---'
$sync = Join-Path $PSScriptRoot 'sync-gitea-address.ps1'
if (Test-Path $sync) {
    & $sync -Address $StaticIp -Port $Port -GiteaRoot $GiteaRoot
    Note ('sync-gitea-address.ps1 exit=' + $LASTEXITCODE)
} else {
    Note ('WARNING: sync script not found at ' + $sync)
}

Save-Report
