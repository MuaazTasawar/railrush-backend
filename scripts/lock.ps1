<#
  Writes requirements/base.lock and requirements/dev.lock: exact versions with hashes, for Linux and Windows.
  The image and CI install from the lock files. Edit the version ranges in base.txt and dev.txt, then run this.
  Usage:  .\scripts\lock.ps1            apply edits to base.txt or dev.txt, change nothing else
          .\scripts\lock.ps1 -Upgrade   also move every package to its newest allowed version
  Needs uv (https://docs.astral.sh/uv/).
#>
param([switch]$Upgrade)

$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
$common = @("pip", "compile", "--quiet", "--universal", "--python-version", "3.13", "--generate-hashes",
    "--custom-compile-command", "scripts/lock.ps1")
if ($Upgrade) { $common += "--upgrade" }

& uv @common requirements/base.txt -o requirements/base.lock
if ($LASTEXITCODE -ne 0) { exit 1 }
# The base lock is a constraint, so tests always run with the versions that are deployed.
& uv @common requirements/dev.txt -c requirements/base.lock -o requirements/dev.lock
if ($LASTEXITCODE -ne 0) { exit 1 }
Write-Host "Lock files are up to date." -ForegroundColor Green
