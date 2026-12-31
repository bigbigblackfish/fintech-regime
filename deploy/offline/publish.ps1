# Fixed republish path: snapshot volumes, save images, write the manifest,
# then verify the folder. Copy the destination folder to a USB stick only
# after this script prints PUBLISH_OK.
param(
  [string]$Dest = "D:\fintech-regime-offline",
  [string]$Repo = ""
)

$ErrorActionPreference = "Stop"
if (-not $Repo) {
  $Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
}

Write-Host "Publishing offline bundle to $Dest"
& (Join-Path $PSScriptRoot "export.ps1") -Dest $Dest -Repo $Repo -Stage all
& (Join-Path $PSScriptRoot "verify-bundle.ps1") -Bundle $Dest -Repo $Repo
Write-Host "PUBLISH_OK $Dest"
Write-Host "Copy this whole folder to the USB stick. Do not commit it."
