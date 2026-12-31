# Gitea command line environment.
#
# Pure ASCII on purpose: Windows PowerShell 5.1 reads .ps1 files as GBK unless
# they carry a UTF-8 BOM, so any non-ASCII literal here would be mangled into
# broken quoting.
#
# Usage:  . .\env.ps1
# GITEA_WORK_DIR must be set and --config must be passed explicitly, otherwise
# gitea looks for a config path that does not exist.
#
# Paths are relative to this script's own directory, so the same file works
# from C:\ShTech\gitea and from the repository copy (deploy\gitea).

$root = $PSScriptRoot
$env:GITEA_WORK_DIR = Join-Path $root 'data'
$cfg = Join-Path $root 'custom\conf\app.ini'
$g   = Join-Path $root 'gitea.exe'
